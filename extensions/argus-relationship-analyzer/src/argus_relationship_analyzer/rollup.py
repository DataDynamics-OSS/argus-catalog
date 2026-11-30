# SPDX-License-Identifier: Apache-2.0
"""Stage 2 — 관측치를 해석·집계해 catalog_column_relationship 을 재구축한다.

datasource/dataset/field 스냅샷을 캐시해 로컬에서 이름→id 를 해석한다(카탈로그 HTTP 불필요).
집계: join_count, explicit/implicit_count, distinct_users(고유 사용자), first/last_seen_at
(관측치의 observed_at MIN/MAX — 기존 관계의 first_seen_at 은 더 이른 값이 유지된다).
관측치가 source of truth 이고 rollup 은 전체 재구축(authoritative)이라 멱등하다.

스케일 대응:
- 관측치 보존(``observation_retention_days``) — 오래된 관측치를 rollup 시작 시 삭제.
- 관측치는 DB 에서 GROUP BY(datasource, 테이블·컬럼 이름쌍, 사용자)로 미리 집계해 읽는다
  (원시 관측 행 수가 아니라 "고유 이름쌍×사용자" 수만큼만 메모리에 올라온다).
- 카탈로그 스냅샷은 관측치가 참조하는 데이터소스의 데이터셋, 해석된 데이터셋의 스키마만 읽는다.
남은 한계: 매 rollup 은 보존 기간 내 관측치 전체를 재집계하고 관계 테이블을 재구축한다(증분 아님).

해석 규칙은 catalog 의 ingest_join_keys 와 동일: qualified_name 정확/접미 매칭 → 이름(마지막
세그먼트) 유일 매칭, field_path 대소문자 무시.
"""

from __future__ import annotations

import logging
from collections import defaultdict

from sqlalchemy import bindparam, text

from argus_relationship_analyzer.db import ensure_db, get_session

logger = logging.getLogger(__name__)

_IN_CHUNK = 1000


def _clean(name) -> str:
    """식별자 정규화 — 앞뒤 공백·백틱/큰따옴표 제거 후 소문자."""
    return (name or "").strip().strip('`"').lower()


def _chunks(seq, n=_IN_CHUNK):
    """IN 절 바인딩 크기 제한용 — ``n`` 개씩 잘라 반환."""
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _earlier(a, b):
    """None 안전 min. 드라이버별 타입 혼재(aware/naive, str) 시 비교 불가하면 기존 값(a) 우선."""
    if a is None:
        return b
    if b is None:
        return a
    try:
        return b if b < a else a
    except TypeError:
        return a


def _later(a, b):
    """None 안전 max. 비교 불가(타입 혼재)하면 기존 값(a) 우선."""
    if a is None:
        return b
    if b is None:
        return a
    try:
        return b if b > a else a
    except TypeError:
        return a


def _purge_old_observations(session, days: int) -> int:
    """observed_at 이 ``days`` 일보다 오래된 관측치 삭제. 컷오프는 DB 시계로 계산한다
    (observed_at 기본값이 DB 의 CURRENT_TIMESTAMP 라 앱 서버 타임존과 무관하게 일관)."""
    if days <= 0:
        return 0
    dialect = session.get_bind().dialect.name
    if dialect in ("mysql", "mariadb"):
        cutoff = "CURRENT_TIMESTAMP - INTERVAL :days DAY"
    elif dialect == "sqlite":
        cutoff = "datetime('now', '-' || :days || ' days')"
    else:
        cutoff = "now() - make_interval(days => :days)"
    res = session.execute(text(
        f"DELETE FROM relationship_observations WHERE observed_at < {cutoff}"
    ), {"days": int(days)})
    return res.rowcount or 0


def run_rollup(settings) -> dict:
    """관측치 → catalog_column_relationship 전체 재구축(한 트랜잭션).

    보존 기간 지난 관측치 삭제 → 그룹 집계 → 데이터셋·컬럼 해석 → 관계 테이블의 JOIN_KEY 행 DELETE 후 재INSERT.
    실패 시 롤백 후 예외를 다시 던진다. 반환: ``{"observations", "purged_observations",
    "relationships", "unresolved_tables"}``.
    """
    ensure_db(settings)
    session = get_session()
    try:
        # 0) 보존 기간이 지난 관측치 삭제 ---------------------------------------
        retention = int(getattr(settings, "observation_retention_days", 0) or 0)
        purged = _purge_old_observations(session, retention)
        logger.debug("관측치 보존 정리: retention_days=%d purged=%d", retention, purged)

        # 1) 관측치 — DB 측 GROUP BY 로 사전 집계 ---------------------------------
        groups = session.execute(text("""
            SELECT datasource_id, a_table, a_col, b_table, b_col, query_user,
                   COUNT(*) AS n,
                   SUM(CASE WHEN kind = 'implicit' THEN 1 ELSE 0 END) AS n_imp,
                   MIN(observed_at) AS min_at, MAX(observed_at) AS max_at
            FROM relationship_observations
            GROUP BY datasource_id, a_table, a_col, b_table, b_col, query_user
        """)).fetchall()
        obs_count = sum(int(g.n) for g in groups)
        logger.debug("관측치 그룹 집계: groups=%d observations=%d", len(groups), obs_count)

        # 2) 스냅샷 로드(필요한 범위만) --------------------------------------------
        # datasource_id/type → 내부 int id (datasource_id 우선).
        ds_by_ref: dict[str, int] = {}
        ids_by_type: dict[str, list[int]] = defaultdict(list)
        for r in session.execute(text(
            "SELECT id, datasource_id, type FROM catalog_datasources"
        )).fetchall():
            ds_by_ref.setdefault(str(r.datasource_id), r.id)
            ids_by_type[str(r.type)].append(r.id)
        # type 폴백은 datasource_id 로 못 찾을 때만, 그리고 그 type 의 데이터소스가 유일할 때만
        # (같은 type 이 여럿이면 임의 선택이 되어 엉뚱한 데이터소스로 해석되므로 미해석 처리).
        for t, ids in ids_by_type.items():
            if len(ids) == 1:
                ds_by_ref.setdefault(t, ids[0])

        needed_ds = {ds_by_ref[str(g.datasource_id)] for g in groups
                     if str(g.datasource_id) in ds_by_ref}
        dsets_by_ds: dict[int, list] = defaultdict(list)
        q_dsets = text(
            "SELECT id, datasource_id, lower(qualified_name) AS qn, lower(name) AS nm "
            "FROM catalog_datasets WHERE datasource_id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))
        for chunk in _chunks(sorted(needed_ds)):
            for r in session.execute(q_dsets, {"ids": chunk}).fetchall():
                dsets_by_ds[r.datasource_id].append(r)
        logger.debug("데이터셋 스냅샷 로드: datasources=%d", len(needed_ds))

        resolver_cache: dict[int, object] = {}

        def table_resolver(ds_int: int):
            all_rows = dsets_by_ds.get(ds_int, [])
            rows = [r for r in all_rows if r.qn]       # qualified_name NULL 행은 qn 매칭에서 제외
            by_qn = {r.qn: r.id for r in rows}
            by_name: dict[str, list] = defaultdict(list)
            for r in all_rows:
                if r.nm:
                    by_name[r.nm].append(r.id)

            # 접미 인덱스 — qn 의 각 '.' 뒤 부분 문자열(``a.b.c`` → ``b.c``, ``c``) → 데이터셋 id 집합.
            # ``qn.endswith("." + t)`` 와 동치. 그룹마다 데이터셋 전체를 훑던 O(그룹×데이터셋) 제거.
            by_suffix: dict[str, set] = defaultdict(set)
            for r in rows:
                qn = r.qn
                i = qn.find(".")
                while i != -1:
                    by_suffix[qn[i + 1:]].add(r.id)
                    i = qn.find(".", i + 1)
            memo: dict[str, int | None] = {}

            def _resolve(t: str) -> int | None:
                # qualified_name 정확 일치 → 유일한 접미 일치 → 유일한 마지막 세그먼트(name) 일치 순
                if t in by_qn:
                    return by_qn[t]
                suffix = by_suffix.get(t, ())
                if len(suffix) == 1:
                    return next(iter(suffix))
                last = t.split(".")[-1]
                if len(by_name.get(last, [])) == 1:
                    return by_name[last][0]
                return None

            def resolve(tn) -> int | None:
                t = _clean(tn)
                if not t:
                    return None
                if t not in memo:
                    memo[t] = _resolve(t)
                return memo[t]
            return resolve

        # 3) 테이블 해석 → 필요한 데이터셋의 스키마만 로드 -----------------------------
        unresolved: set[str] = set()
        resolved_groups = []                         # (group, da, db)
        for g in groups:
            ds_int = ds_by_ref.get(str(g.datasource_id))
            if ds_int is None:
                continue
            rt = resolver_cache.get(ds_int)
            if rt is None:
                rt = table_resolver(ds_int)
                resolver_cache[ds_int] = rt
            da = rt(g.a_table)
            db = rt(g.b_table)
            if da is None or db is None:
                if da is None:
                    unresolved.add(_clean(g.a_table))
                if db is None:
                    unresolved.add(_clean(g.b_table))
                continue
            resolved_groups.append((g, da, db))

        fields_by_dataset: dict[int, dict[str, str]] = defaultdict(dict)
        q_fields = text(
            "SELECT dataset_id, field_path FROM catalog_dataset_schemas WHERE dataset_id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))
        needed_dsets = {x for _, da, db in resolved_groups for x in (da, db)}
        for chunk in _chunks(sorted(needed_dsets)):
            for r in session.execute(q_fields, {"ids": chunk}).fetchall():
                fields_by_dataset[r.dataset_id][r.field_path.lower()] = r.field_path

        def resolve_field(dataset_id: int, col) -> str | None:
            c = _clean(col)
            return fields_by_dataset.get(dataset_id, {}).get(c) if c else None

        # 4) 해석된 키로 병합 ------------------------------------------------------
        agg: dict[tuple, dict] = {}
        for g, da, db in resolved_groups:
            fa = resolve_field(da, g.a_col)
            fb = resolve_field(db, g.b_col)
            if fa is None or fb is None:
                continue
            if (da, fa) > (db, fb):                 # 무방향 정규화
                da, fa, db, fb = db, fb, da, fa
            if da == db and fa == fb:               # self 관계 무의미
                continue
            key = (da, fa, db, fb)
            a = agg.get(key)
            if a is None:
                a = {"join": 0, "imp": 0, "users": set(), "min": None, "max": None}
                agg[key] = a
            n = int(g.n)
            imp = int(g.n_imp or 0)
            a["join"] += n
            a["imp"] += imp
            if g.query_user:
                a["users"].add(g.query_user)
            a["min"] = _earlier(a["min"], g.min_at)
            a["max"] = _later(a["max"], g.max_at)

        # 5) JOIN_KEY 관계 전체 재구축(authoritative) ------------------------------
        # 이 rollup 이 만드는 JOIN_KEY 행만 지우고 다시 넣는다 — 다른 relation_type 행은 건드리지 않는다.
        # 기존 관계의 first_seen_at 은 관측치 최소값보다 이르면 유지(보존 기간으로 오래된 관측치가
        # 삭제돼도 최초 관측 시각이 앞당겨지지 않음), last_seen_at 은 더 늦은 값을 유지한다.
        existing: dict[tuple, tuple] = {}
        for r in session.execute(text(
            "SELECT dataset_a_id, field_a, dataset_b_id, field_b, relation_type, "
            "first_seen_at, last_seen_at FROM catalog_column_relationship "
            "WHERE relation_type = 'JOIN_KEY'"
        )).fetchall():
            existing[(r.dataset_a_id, r.field_a, r.dataset_b_id, r.field_b, r.relation_type)] = \
                (r.first_seen_at, r.last_seen_at)
        session.execute(text("DELETE FROM catalog_column_relationship WHERE relation_type = 'JOIN_KEY'"))
        if agg:
            ins = []
            for k, v in agg.items():
                old_fs, old_ls = existing.get((k[0], k[1], k[2], k[3], "JOIN_KEY"), (None, None))
                ins.append({
                    "da": k[0], "fa": k[1], "db": k[2], "fb": k[3],
                    "jc": v["join"], "exp": v["join"] - v["imp"], "imp": v["imp"],
                    "du": len(v["users"]),
                    "fs": _earlier(old_fs, v["min"]),
                    "ls": _later(old_ls, v["max"]),
                })
            session.execute(text("""
                INSERT INTO catalog_column_relationship
                  (dataset_a_id, field_a, dataset_b_id, field_b, relation_type,
                   join_count, explicit_count, implicit_count, distinct_users,
                   first_seen_at, last_seen_at)
                VALUES (:da, :fa, :db, :fb, 'JOIN_KEY', :jc, :exp, :imp, :du,
                        COALESCE(:fs, CURRENT_TIMESTAMP), COALESCE(:ls, CURRENT_TIMESTAMP))
            """), ins)
        session.commit()
        logger.info("Relationship rollup done: observations=%d (groups=%d, purged=%d) "
                    "relationships=%d unresolved=%d",
                    obs_count, len(groups), purged, len(agg), len(unresolved))
        return {
            "observations": obs_count,
            "purged_observations": purged,
            "relationships": len(agg),
            "unresolved_tables": sorted(unresolved),
        }
    except Exception:
        session.rollback()
        logger.exception("rollup failed")
        raise
    finally:
        session.close()
