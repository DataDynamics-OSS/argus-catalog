# SPDX-License-Identifier: Apache-2.0
"""Stage 1 — 쿼리 이벤트를 파싱해 관계 관측치를 적재한다.

무상태·멱등(관측치 UNIQUE = query_id+컬럼쌍). 파티션(플랫폼)별 워터마크로 증분 처리하므로
워커를 늘려 수평 확장할 수 있다(파티션/SKIP LOCKED). 집계는 하지 않는다 — rollup 담당.
"""

from __future__ import annotations

import logging

from sqlalchemy import text

from argus_sql_parse import extract_join_key_pairs

from argus_relationship_analyzer.db import ensure_db, get_session
from argus_relationship_analyzer.event_source import (
    DEFAULT_GRACE_SECONDS,
    DEFAULT_RUNNING_GRACE_SECONDS,
    EventSource,
    QueryEvent,
    QueryHistoryEventSource,
)

logger = logging.getLogger(__name__)


def _get_offset(session, partition: str) -> int:
    """파티션 워터마크(``relationship_ingest_offset.last_event_id``) — 없으면 0."""
    row = session.execute(text(
        "SELECT last_event_id FROM relationship_ingest_offset WHERE partition_key = :p"
    ), {"p": partition}).fetchone()
    return int(row[0]) if row else 0


def _is_mysql(session) -> bool:
    """MariaDB/MySQL 여부. 그 외(PostgreSQL·SQLite)는 표준 ``ON CONFLICT`` 를 쓴다."""
    return session.get_bind().dialect.name in ("mysql", "mariadb")


def _set_offset(session, partition: str, last_id: int) -> None:
    """파티션 워터마크 upsert — MariaDB 는 ON DUPLICATE KEY, 그 외는 ON CONFLICT. 커밋은 호출자 몫."""
    if _is_mysql(session):
        sql = """
            INSERT INTO relationship_ingest_offset (partition_key, last_event_id, updated_at)
            VALUES (:p, :i, CURRENT_TIMESTAMP)
            ON DUPLICATE KEY UPDATE last_event_id = VALUES(last_event_id), updated_at = CURRENT_TIMESTAMP
        """
    else:
        sql = """
            INSERT INTO relationship_ingest_offset (partition_key, last_event_id, updated_at)
            VALUES (:p, :i, CURRENT_TIMESTAMP)
            ON CONFLICT (partition_key) DO UPDATE SET last_event_id = :i, updated_at = CURRENT_TIMESTAMP
        """
    session.execute(text(sql), {"p": partition, "i": last_id})


_INSERT_OBS = """
    INSERT INTO relationship_observations
      (query_id, datasource_id, a_table, a_col, b_table, b_col, kind, query_user)
    VALUES (:query_id, :datasource_id, :a_table, :a_col, :b_table, :b_col, :kind, :query_user)
"""


def _insert_observations(session, rows: list[dict]) -> None:
    """관측치 멱등 적재(UNIQUE 충돌은 무시). MariaDB 는 ``INSERT IGNORE`` 대신 no-op 갱신을 써서
    중복 외의 오류(데이터 잘림 등)는 그대로 드러나게 한다."""
    if _is_mysql(session):
        sql = _INSERT_OBS + " ON DUPLICATE KEY UPDATE query_id = query_id"
    else:
        sql = _INSERT_OBS + " ON CONFLICT (query_id, a_table, a_col, b_table, b_col) DO NOTHING"
    session.execute(text(sql), rows)


# relationship_observations 컬럼 길이(DDL). 초과 값은 DB 오류(엄격 모드)로 배치 전체를 실패시켜
# 파티션 워터마크를 영원히 막으므로(poison) 적재 전에 걸러낸다.
_MAX_QUERY_ID = 256
_MAX_DATASOURCE_ID = 100
_MAX_IDENT = 512
_MAX_USER = 256


def _event_rows(e: QueryEvent, partition: str) -> list[dict]:
    """이벤트 1건 → 관측치 행. 파싱/형식 문제는 이 이벤트만 건너뛴다(로그) — 한 건의 poison
    이벤트가 파티션 전체를 영구히 막지 않도록. DB 오류는 여기서 다루지 않는다(파티션 실패로 표면화).
    성공 종료하지 않은 쿼리(실패·정체 RUNNING)는 관측치를 만들지 않는다(DEF-006)."""
    if not e.succeeded:
        return []
    try:
        pairs = extract_join_key_pairs(e.sql, partition)
    except Exception as ex:  # 파서 내부 예외 — 이 이벤트만 스킵
        logger.warning("skip event %s/%s (query_id=%s): parse error %s: %s",
                       partition, e.event_id, e.query_id, type(ex).__name__, ex)
        return []
    if not pairs:
        return []
    ds = str(e.datasource_id or partition)
    if not e.query_id or len(str(e.query_id)) > _MAX_QUERY_ID or len(ds) > _MAX_DATASOURCE_ID:
        logger.warning("skip event %s/%s: query_id/datasource_id missing or too long",
                       partition, e.event_id)
        return []
    user = e.query_user if e.query_user and len(e.query_user) <= _MAX_USER else None
    rows = []
    for p in pairs:
        if any(len(str(p[k])) > _MAX_IDENT for k in ("a_table", "a_col", "b_table", "b_col")):
            logger.warning("skip join pair in event %s/%s (query_id=%s): identifier too long",
                           partition, e.event_id, e.query_id)
            continue
        rows.append({
            "query_id": e.query_id,
            "datasource_id": ds,
            "a_table": p["a_table"], "a_col": p["a_col"],
            "b_table": p["b_table"], "b_col": p["b_col"],
            "kind": p.get("kind", "explicit"),
            "query_user": user,
        })
    return rows


def run_analyze(
    settings, source: EventSource | None = None, batch: int = 2000, max_batches: int = 100000,
) -> dict:
    """워터마크 이후의 query_history 를 파싱해 relationship_observations 에 적재.

    파티션마다 ``batch`` 건씩 읽어 관측치 적재 + 워터마크 갱신을 한 트랜잭션으로 커밋한다.
    한 파티션의 DB 오류는 그 파티션만 롤백하고 ``failed_partitions`` 에 남긴 뒤 다음 파티션을 계속한다.
    성공 종료한 쿼리만 관측치를 만들고(실패는 ``skipped`` 로 세고 워터마크만 넘김), 진행 중 쿼리 앞에서는
    워터마크를 멈춘다(DEF-006, ``event_source._STATUS``).
    반환: ``{"events", "observations", "skipped", "per_partition", "failed_partitions"}``.
    """
    ensure_db(settings)
    source = source or QueryHistoryEventSource(
        grace_seconds=getattr(settings, "ingest_grace_seconds", DEFAULT_GRACE_SECONDS),
        running_grace_seconds=getattr(settings, "running_grace_seconds", DEFAULT_RUNNING_GRACE_SECONDS))
    per_partition: dict[str, dict] = {}
    failed: list[str] = []

    for partition in source.partitions():
        events = 0
        observations = 0
        skipped = 0
        error: str | None = None
        session = get_session()
        try:
            offset = _get_offset(session, partition)
            logger.debug("관계 analyze 파티션 시작: partition=%s offset=%d", partition, offset)
            for _ in range(max_batches):
                evs = source.fetch(session, partition, offset, batch)
                if not evs:
                    break
                rows = []
                for e in evs:
                    rows.extend(_event_rows(e, partition))
                    events += 1
                    skipped += not e.succeeded
                if rows:
                    # MariaDB uq_relobs 는 키 길이 초과로 long-unique(HASH) 인덱스가 되어 접두가 같아도
                    # 서로 다른 행은 모두 저장된다 — 접두 충돌 보정을 하지 않는다(실측: MariaDB 11.8).
                    _insert_observations(session, rows)
                    observations += len(rows)
                offset = evs[-1].event_id
                _set_offset(session, partition, offset)
                session.commit()
        except Exception as e:
            session.rollback()
            # 다른 파티션은 계속 처리하되, 실패는 결과에 남겨 호출자(CLI 종료코드·API 응답)가 알 수 있게 한다.
            error = f"{type(e).__name__}: {e}"
            failed.append(partition)
            logger.error("analyze failed (%s): %s", partition, error)
        finally:
            session.close()
        per_partition[partition] = {"events": events, "observations": observations, "skipped": skipped}
        logger.debug("관계 analyze 파티션 완료: partition=%s events=%d observations=%d skipped=%d",
                     partition, events, observations, skipped)
        if error:
            per_partition[partition]["error"] = error

    total_ev = sum(s["events"] for s in per_partition.values())
    total_obs = sum(s["observations"] for s in per_partition.values())
    total_skip = sum(s["skipped"] for s in per_partition.values())
    logger.info("Relationship analyze done: events=%d observations=%d skipped=%d failed=%s",
                total_ev, total_obs, total_skip, failed or "-")
    return {"events": total_ev, "observations": total_obs, "skipped": total_skip, "per_partition": per_partition,
            "failed_partitions": failed}
