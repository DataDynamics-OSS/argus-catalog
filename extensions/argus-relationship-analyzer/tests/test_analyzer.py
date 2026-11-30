# SPDX-License-Identifier: Apache-2.0
"""analyze/rollup 회귀 테스트 (SQLite — 실 DB 검증은 MariaDB/PostgreSQL 통합 스크립트로 별도).

- grace 지연: 너무 새로운 행은 건너뛰지 않고 "보류"되며 워터마크가 그 앞에서 멈춘다.
- poison 이벤트(파서 예외·과길이 식별자)는 이벤트 단위로 스킵, 파티션은 계속 전진.
- 쿼리 상태(DEF-006): 실패 쿼리는 관측치 없이 워터마크만 넘기고, 진행 중(Hive RUNNING) 쿼리 앞에서는 멈춘다.
- rollup: first_seen_at 유지, qualified_name NULL 안전, type 폴백은 유일할 때만.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

_EXT = Path(__file__).resolve().parents[2]
for _p in ("argus-relationship-analyzer/src", "argus-sql-parse/src", "argus-catalog-sqlglot-impala/src"):
    sys.path.insert(0, str(_EXT / _p))

import argus_relationship_analyzer.analyzer as analyzer_mod  # noqa: E402
import argus_relationship_analyzer.db as rdb  # noqa: E402
from argus_relationship_analyzer import AnalyzerSettings, run_analyze, run_rollup  # noqa: E402
from argus_relationship_analyzer.event_source import QueryHistoryEventSource  # noqa: E402

JOIN_SQL = "SELECT o.id FROM db.orders o JOIN db.customers c ON o.customer_id = c.id"

_DDL = [
    """CREATE TABLE argus_collector_hive_query_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, query_id TEXT, query TEXT, datasource_id TEXT,
        username TEXT, status TEXT, start_time INTEGER,
        received_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE relationship_ingest_offset (
        partition_key TEXT PRIMARY KEY, last_event_id INTEGER, updated_at TIMESTAMP)""",
    """CREATE TABLE relationship_observations (
        id INTEGER PRIMARY KEY AUTOINCREMENT, query_id TEXT NOT NULL, datasource_id TEXT NOT NULL,
        a_table TEXT NOT NULL, a_col TEXT NOT NULL, b_table TEXT NOT NULL, b_col TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'explicit', query_user TEXT,
        observed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (query_id, a_table, a_col, b_table, b_col))""",
    """CREATE TABLE catalog_datasources (id INTEGER PRIMARY KEY, datasource_id TEXT, type TEXT)""",
    """CREATE TABLE catalog_datasets (id INTEGER PRIMARY KEY, datasource_id INTEGER,
        qualified_name TEXT, name TEXT)""",
    """CREATE TABLE catalog_dataset_schemas (dataset_id INTEGER, field_path TEXT)""",
    """CREATE TABLE catalog_column_relationship (
        id INTEGER PRIMARY KEY AUTOINCREMENT, dataset_a_id INTEGER, field_a TEXT,
        dataset_b_id INTEGER, field_b TEXT, relation_type TEXT DEFAULT 'JOIN_KEY',
        join_count INTEGER, explicit_count INTEGER, implicit_count INTEGER, distinct_users INTEGER,
        first_seen_at TIMESTAMP, last_seen_at TIMESTAMP,
        UNIQUE (dataset_a_id, field_a, dataset_b_id, field_b, relation_type))""",
]


class _HiveOnly(QueryHistoryEventSource):
    def partitions(self):
        return ["hive"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'rel.db'}"
    eng = create_engine(url)
    with eng.begin() as c:
        for ddl in _DDL:
            c.execute(text(ddl))
    monkeypatch.setattr(rdb, "_Session", None)
    monkeypatch.setattr(rdb, "_engine", None)
    yield eng, AnalyzerSettings(database_url=url)
    eng.dispose()


def _add_query(c, qid, sql=JOIN_SQL, age_sec=600, user="alice", status=None, start_ms=None):
    c.execute(text(
        "INSERT INTO argus_collector_hive_query_history "
        "(query_id, query, datasource_id, username, status, start_time, received_at) "
        "VALUES (:q, :s, 'hive-1', :u, :st, :sm, datetime('now', :age))"
    ), {"q": qid, "s": sql, "u": user, "st": status, "sm": start_ms, "age": f"-{age_sec} seconds"})


def _observed(eng):
    with eng.connect() as c:
        return {x[0] for x in c.execute(text("SELECT query_id FROM relationship_observations"))}


def test_failed_query_skipped_running_query_waits(env):
    """DEF-006 — 실패 쿼리의 조인은 관측치가 아니고, RUNNING 행은 완료(같은 행 병합)까지 기다린다."""
    eng, settings = env
    with eng.begin() as c:
        _add_query(c, "ok1", status="SUCCESS")
        _add_query(c, "bad", status="FAILED")
        _add_query(c, "run", status="RUNNING", start_ms=int(time.time() * 1000) - 60_000)
        _add_query(c, "ok2", status="SUCCESS")
    r = run_analyze(settings, source=_HiveOnly(grace_seconds=0))
    assert r["events"] == 2 and r["skipped"] == 1
    assert _observed(eng) == {"ok1"}
    assert _offset(eng) == 2                  # RUNNING(id 3) 앞에서 멈춤 — 지나치면 완료 후 다시 읽히지 않는다

    with eng.begin() as c:                    # hook 의 완료 이벤트가 같은 행에 병합된 상황
        c.execute(text("UPDATE argus_collector_hive_query_history SET status = 'SUCCESS' WHERE query_id = 'run'"))
    r = run_analyze(settings, source=_HiveOnly(grace_seconds=0))
    assert r["events"] == 2 and r["skipped"] == 0
    assert _observed(eng) == {"ok1", "run", "ok2"}
    assert _offset(eng) == 4


def test_stale_running_query_is_skipped(env):
    """종료 이벤트가 유실돼 running grace 를 넘긴 RUNNING 행은 건너뛰어 파티션을 막지 않는다."""
    eng, settings = env
    with eng.begin() as c:
        _add_query(c, "stuck", status="RUNNING", start_ms=int(time.time() * 1000) - 7200_000)
        _add_query(c, "stuck-no-start", status="RUNNING", age_sec=7200)   # 시작 시각 없음 → 수신 시각
        _add_query(c, "ok", status="SUCCESS")
    r = run_analyze(settings, source=_HiveOnly(grace_seconds=0, running_grace_seconds=3600))
    assert r["events"] == 3 and r["skipped"] == 2
    assert _observed(eng) == {"ok"}
    assert _offset(eng) == 3


def test_classify_platform_status_rules():
    from datetime import datetime, timezone

    from argus_relationship_analyzer.event_source import classify
    now = datetime.now(timezone.utc)
    cases = {
        ("starrocks", "EOF"): "process", ("starrocks", "OK"): "process", ("starrocks", "ERR"): "skip",
        ("trino", "FINISHED"): "process", ("trino", "FAILED"): "skip",
        ("impala", "FINISHED"): "process", ("impala", "PLANNED"): "process", ("impala", "EXCEPTION"): "skip",
        ("hive", "success"): "process", ("hive", None): "process", ("trino", ""): "process",
    }
    for (platform, status), want in cases.items():
        assert classify(platform, status, None, None, now, 3600) == want, (platform, status)
    assert classify("hive", "RUNNING", None, None, now, 3600) == "wait"   # 판정 근거 없음 → 기다림


def test_settings_running_grace_from_env(monkeypatch):
    monkeypatch.setenv("ARGUS_RELATIONSHIP_RUNNING_GRACE_SECONDS", "60")
    assert AnalyzerSettings(database_url="sqlite://").running_grace_seconds == 60


def _offset(eng):
    with eng.connect() as c:
        return c.execute(text("SELECT last_event_id FROM relationship_ingest_offset")).scalar()


def test_too_new_row_is_deferred_not_skipped(env):
    eng, settings = env
    with eng.begin() as c:
        _add_query(c, "q1", age_sec=600)
        _add_query(c, "q2", age_sec=0)        # 아직 grace 안 — 보류
        _add_query(c, "q3", age_sec=600)      # 더 큰 id 지만 오래됨 — q2 를 건너뛰고 읽으면 안 됨
    r = run_analyze(settings, source=_HiveOnly(grace_seconds=120))
    assert r["events"] == 1
    assert _offset(eng) == 1                  # q2 앞에서 멈춤

    with eng.begin() as c:                    # q2 가 grace 를 지난 상황
        c.execute(text("UPDATE argus_collector_hive_query_history "
                       "SET received_at = datetime('now', '-600 seconds') WHERE query_id = 'q2'"))
    r = run_analyze(settings, source=_HiveOnly(grace_seconds=120))
    assert r["events"] == 2
    assert _offset(eng) == 3
    with eng.connect() as c:
        qids = {x[0] for x in c.execute(text("SELECT query_id FROM relationship_observations"))}
    assert qids == {"q1", "q2", "q3"}


def test_settings_grace_from_env(monkeypatch):
    monkeypatch.setenv("ARGUS_RELATIONSHIP_INGEST_GRACE_SECONDS", "7")
    assert AnalyzerSettings(database_url="sqlite://").ingest_grace_seconds == 7


def test_poison_event_skipped_partition_advances(env, monkeypatch):
    eng, settings = env
    with eng.begin() as c:
        _add_query(c, "q1", sql="BOOM")
        _add_query(c, "q2", sql="SELECT a.x FROM db." + "t" * 600 + " a JOIN db.u b ON a.x = b.x")
        _add_query(c, "q3")

    real = analyzer_mod.extract_join_key_pairs

    def flaky(sql, platform):
        if sql == "BOOM":
            raise RuntimeError("parser bug")
        return real(sql, platform)

    monkeypatch.setattr(analyzer_mod, "extract_join_key_pairs", flaky)
    r = run_analyze(settings, source=_HiveOnly(grace_seconds=0))
    assert r["failed_partitions"] == []
    assert r["events"] == 3
    assert _offset(eng) == 3
    with eng.connect() as c:
        qids = {x[0] for x in c.execute(text("SELECT query_id FROM relationship_observations"))}
    assert qids == {"q3"}


def _seed_catalog(c, extra_hive_ds=False, null_qn=False):
    c.execute(text("INSERT INTO catalog_datasources VALUES (1, 'hive-1', 'hive')"))
    if extra_hive_ds:
        c.execute(text("INSERT INTO catalog_datasources VALUES (2, 'hive-2', 'hive')"))
    c.execute(text("INSERT INTO catalog_datasets VALUES (10, 1, 'hive-1.db.orders', 'orders')"))
    c.execute(text("INSERT INTO catalog_datasets VALUES (11, 1, 'hive-1.db.customers', 'customers')"))
    if null_qn:
        c.execute(text("INSERT INTO catalog_datasets VALUES (12, 1, NULL, 'legacy')"))
    for d, f in [(10, "id"), (10, "customer_id"), (11, "id")]:
        c.execute(text("INSERT INTO catalog_dataset_schemas VALUES (:d, :f)"), {"d": d, "f": f})


def _obs(c, qid, ds="hive-1"):
    c.execute(text(
        "INSERT INTO relationship_observations (query_id, datasource_id, a_table, a_col, b_table, b_col) "
        "VALUES (:q, :ds, 'db.orders', 'customer_id', 'db.customers', 'id')"), {"q": qid, "ds": ds})


def test_rollup_preserves_first_seen_and_handles_null_qn(env):
    eng, settings = env
    with eng.begin() as c:
        _seed_catalog(c, null_qn=True)
        _obs(c, "q1")
    assert run_rollup(settings)["relationships"] == 1
    with eng.begin() as c:
        c.execute(text("UPDATE catalog_column_relationship SET first_seen_at = '2020-01-01 00:00:00'"))
        _obs(c, "q2")
    run_rollup(settings)
    with eng.connect() as c:
        fs, jc = c.execute(text("SELECT first_seen_at, join_count FROM catalog_column_relationship")).one()
    assert str(fs).startswith("2020-01-01") and jc == 2


def test_rollup_type_fallback_only_when_unique(env):
    eng, settings = env
    with eng.begin() as c:
        _seed_catalog(c)
        _obs(c, "q1", ds="hive")              # datasource_id 대신 플랫폼명(type)으로 남은 관측치
    assert run_rollup(settings)["relationships"] == 1
    with eng.begin() as c:
        c.execute(text("INSERT INTO catalog_datasources VALUES (2, 'hive-2', 'hive')"))
    assert run_rollup(settings)["relationships"] == 0   # hive 가 둘 → 임의 선택하지 않음


def _obs_at(c, qid, at, user=None, kind="explicit"):
    c.execute(text(
        "INSERT INTO relationship_observations "
        "(query_id, datasource_id, a_table, a_col, b_table, b_col, kind, query_user, observed_at) "
        "VALUES (:q, 'hive-1', 'db.orders', 'customer_id', 'db.customers', 'id', :k, :u, :at)"),
        {"q": qid, "k": kind, "u": user, "at": at})


def test_rollup_seen_times_come_from_observations(env):
    """first/last_seen_at 은 rollup 시각이 아니라 관측치 observed_at MIN/MAX — 재실행해도 불변."""
    eng, settings = env
    settings.observation_retention_days = 0
    with eng.begin() as c:
        _seed_catalog(c)
        _obs_at(c, "q1", "2021-03-01 10:00:00", user="alice")
        _obs_at(c, "q2", "2021-03-05 12:00:00", user="bob", kind="implicit")
        _obs_at(c, "q3", "2021-03-03 08:00:00", user="alice")
    r = run_rollup(settings)
    assert r["observations"] == 3 and r["relationships"] == 1
    q = ("SELECT first_seen_at, last_seen_at, join_count, explicit_count, implicit_count, "
         "distinct_users FROM catalog_column_relationship")
    with eng.connect() as c:
        row1 = tuple(c.execute(text(q)).one())
    assert str(row1[0]).startswith("2021-03-01 10:00:00")
    assert str(row1[1]).startswith("2021-03-05 12:00:00")
    assert row1[2:] == (3, 2, 1, 2)
    run_rollup(settings)                       # 신규 관측 없음 → last_seen 이 now 로 갱신되면 안 됨
    with eng.connect() as c:
        assert tuple(c.execute(text(q)).one()) == row1
    with eng.begin() as c:                     # 기존 first_seen 이 더 이르면 유지, 새 관측은 last 갱신
        c.execute(text("UPDATE catalog_column_relationship SET first_seen_at = '2019-01-01 00:00:00'"))
        _obs_at(c, "q4", "2021-04-01 00:00:00")
    run_rollup(settings)
    with eng.connect() as c:
        fs, ls = c.execute(text("SELECT first_seen_at, last_seen_at FROM catalog_column_relationship")).one()
    assert str(fs).startswith("2019-01-01") and str(ls).startswith("2021-04-01")


def test_rollup_purges_observations_past_retention(env, monkeypatch):
    eng, settings = env
    monkeypatch.setenv("ARGUS_RELATIONSHIP_OBSERVATION_RETENTION_DAYS", "30")
    assert AnalyzerSettings(database_url="sqlite://").observation_retention_days == 30
    settings.observation_retention_days = 30
    with eng.begin() as c:
        _seed_catalog(c)
        c.execute(text(
            "INSERT INTO relationship_observations (query_id, datasource_id, a_table, a_col, b_table, b_col, "
            "observed_at) VALUES ('old', 'hive-1', 'db.orders', 'customer_id', 'db.customers', 'id', "
            "datetime('now', '-40 days'))"))
        _obs(c, "new")
    r = run_rollup(settings)
    assert r["purged_observations"] == 1 and r["observations"] == 1 and r["relationships"] == 1
    with eng.connect() as c:
        assert [x[0] for x in c.execute(text("SELECT query_id FROM relationship_observations"))] == ["new"]
        assert c.execute(text("SELECT join_count FROM catalog_column_relationship")).scalar() == 1
    settings.observation_retention_days = 0     # 0 = 비활성
    with eng.begin() as c:
        c.execute(text("UPDATE relationship_observations SET observed_at = datetime('now', '-4000 days')"))
    assert run_rollup(settings)["purged_observations"] == 0


# ---------------------------------------------------------------------------
# 3차 리뷰 Low — rollup 해석 인덱스/메모이즈, MariaDB 접두 UNIQUE 충돌 경고
# ---------------------------------------------------------------------------


def _ds3(c, i, qn, name):
    c.execute(text("INSERT INTO catalog_datasets VALUES (:i, 1, :q, :n)"), {"i": i, "q": qn, "n": name})
    c.execute(text("INSERT INTO catalog_dataset_schemas VALUES (:i, 'id')"), {"i": i})


def _obs3(c, qid, a, b):
    c.execute(text(
        "INSERT INTO relationship_observations (query_id, datasource_id, a_table, a_col, b_table, b_col) "
        "VALUES (:q, 'hive-1', :a, 'id', :b, 'id')"), {"q": qid, "a": a, "b": b})


def _pairs3(eng):
    with eng.connect() as c:
        return {(r[0], r[1]) for r in c.execute(text(
            "SELECT dataset_a_id, dataset_b_id FROM catalog_column_relationship"))}


def test_rollup_suffix_resolution_semantics(env):
    eng, settings = env
    with eng.begin() as c:
        c.execute(text("INSERT INTO catalog_datasources VALUES (1, 'hive-1', 'hive')"))
        _ds3(c, 1, "hive-1.sales.orders", "orders")
        _ds3(c, 2, "hive-1.sales.items", "items")
        _ds3(c, 3, "hive-1.ops.items", "items")     # 'items' 접미/이름 모호
        _ds3(c, 4, "hive-1.ops.ledger", "ledger")
        _obs3(c, "q1", "sales.orders", "SALES.ITEMS")   # 다중 세그먼트 접미(대소문자 무시) → 1, 2
        _obs3(c, "q2", "`orders`", "ops.items")          # 단일 접미 유일 → 1, 3
        _obs3(c, "q3", "orders", "items")                # items 모호 → 미해석
        # 정확 일치(4) / 'les.items' 는 'sales.items' 의 세그먼트 경계 접미가 아님 + 이름 모호 → 미해석
        _obs3(c, "q4", "hive-1.ops.ledger", "les.items")
        _obs3(c, "q5", "hive-1.ops.ledger", "les.orders")  # 접미 불일치지만 이름 'orders' 유일 → 1
    r = run_rollup(settings)
    assert _pairs3(eng) == {(1, 2), (1, 3), (1, 4)}
    assert r["relationships"] == 3


def test_rollup_resolution_scales_linearly(env):
    eng, settings = env
    n, g = 20000, 5000
    with eng.begin() as c:
        c.execute(text("INSERT INTO catalog_datasources VALUES (1, 'hive-1', 'hive')"))
        c.execute(text("INSERT INTO catalog_datasets VALUES (:i, 1, :q, :n)"),
                  [{"i": i, "q": f"hive-1.db.t{i}", "n": f"t{i}"} for i in range(1, n + 1)])
        c.execute(text("INSERT INTO catalog_dataset_schemas VALUES (:i, 'id')"),
                  [{"i": i} for i in range(1, n + 1)])
        c.execute(text(
            "INSERT INTO relationship_observations (query_id, datasource_id, a_table, a_col, b_table, b_col) "
            "VALUES (:q, 'hive-1', :a, 'id', :b, 'id')"),
            [{"q": f"q{k}", "a": f"db.t{k % n + 1}", "b": f"db.t{(k * 7) % n + 1}"} for k in range(g)])
    t = time.time()
    r = run_rollup(settings)
    elapsed = time.time() - t
    expected = {tuple(sorted((k % n + 1, (k * 7) % n + 1))) for k in range(g)}
    assert r["relationships"] == len({p for p in expected if p[0] != p[1]})
    # 종전(그룹마다 데이터셋 전수 접미 스캔)은 이 규모에서 ~55초, 인덱스 후 ~0.4초 — 느린 CI 여유를 둔 기준
    assert elapsed < 15.0, elapsed


def test_rollup_keeps_other_relation_types(env):
    """C68: rollup 은 JOIN_KEY 행만 재구축하고 다른 relation_type 행은 지우지 않는다."""
    eng, settings = env
    with eng.begin() as c:
        _seed_catalog(c)
        _obs(c, "q1")
        c.execute(text(
            "INSERT INTO catalog_column_relationship (dataset_a_id, field_a, dataset_b_id, field_b, "
            "relation_type, join_count) VALUES (10, 'id', 11, 'id', 'FK', 0)"))
    run_rollup(settings)
    with eng.connect() as c:
        types = sorted(r[0] for r in c.execute(text(
            "SELECT relation_type FROM catalog_column_relationship")).fetchall())
    assert types == ["FK", "JOIN_KEY"]


def test_ensure_db_accepts_in_memory_sqlite(monkeypatch):
    """C69: 인메모리 sqlite URL 에서도 pool 인자로 TypeError 가 나지 않는다."""
    monkeypatch.setattr(rdb, "_Session", None)
    monkeypatch.setattr(rdb, "_engine", None)
    rdb.ensure_db(AnalyzerSettings(database_url="sqlite://"))
    s = rdb.get_session()
    try:
        assert s.execute(text("SELECT 1")).scalar() == 1
    finally:
        s.close()
        rdb._engine.dispose()
