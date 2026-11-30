# SPDX-License-Identifier: Apache-2.0
"""3차 리뷰 Low 회귀.

- RUNNING 행 정체 판정(start_time 없음)은 DB 시계로 계산한 ``recv_stale`` 를 쓴다 — MariaDB
  TIMESTAMP(naive, 세션 TZ)를 UTC 로 간주해 KST 서버에서 9시간 어려 보이던 문제.
  (실 MariaDB +09:00 검증은 review3/qs/realdb.sh T4)
- MariaDB 접두 UNIQUE(source_table(200), target_table(200)) 충돌로 재조회가 None 이면 엣지 유실을
  WARNING 로그 + 배치 결과 ``skipped_edges`` 로 드러낸다. sqlite 의 식 인덱스로 접두 UNIQUE 를 흉내 낸다.
- ``SELECT *`` / ``count(*)`` 가 가짜 컬럼 lineage(``* → _col0``)로 저장되지 않는다.
"""

import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

import query_service.lineage.batch as batch_mod
from query_service.collectors.hive import HiveQueryEvent, save_query_event
from query_service.collectors.models import ColumnLineage, QueryLineage
from query_service.config import settings
from query_service.database import get_session
from query_service.lineage.batch import get_or_create_query_lineage, run_lineage_batch


def _exec(sql, **kw):
    s = get_session()
    try:
        s.execute(text(sql), kw)
        s.commit()
    finally:
        s.close()


def _edges():
    s = get_session()
    try:
        return {(r.source_table, r.target_table) for r in s.query(QueryLineage).all()}
    finally:
        s.close()


# ---------------------------------------------------------------------------
# #5 RUNNING 정체 판정 — DB 시계
# ---------------------------------------------------------------------------

def test_is_stale_prefers_db_computed_flag_over_naive_received_at():
    now = datetime.now(timezone.utc)
    # MariaDB +09:00 세션: 2시간 전 행이 naive KST 로 돌아오면 UTC 간주 시 "7시간 뒤" 로 보인다
    naive_kst = (now + timedelta(hours=9) - timedelta(hours=2)).replace(tzinfo=None)
    row = SimpleNamespace(start_time=None, received_at=naive_kst, recv_stale=1)
    assert batch_mod._is_stale(row, now, 3600) is True
    row = SimpleNamespace(start_time=None, received_at=naive_kst, recv_stale=0)
    assert batch_mod._is_stale(row, now, 3600) is False
    # received_at NULL → 판정 불가(대기)
    assert batch_mod._is_stale(SimpleNamespace(start_time=None, received_at=None, recv_stale=None),
                               now, 3600) is False
    # hook 시작시각(epoch ms)이 있으면 그것이 우선(TZ 무관)
    old_ms = int((now - timedelta(hours=2)).timestamp() * 1000)
    assert batch_mod._is_stale(SimpleNamespace(start_time=old_ms, received_at=None, recv_stale=0),
                               now, 3600) is True


@pytest.mark.parametrize("dialect,frag", [
    ("mysql", "CURRENT_TIMESTAMP - INTERVAL :rgrace SECOND"),
    ("mariadb", "CURRENT_TIMESTAMP - INTERVAL :rgrace SECOND"),
    ("postgresql", "CURRENT_TIMESTAMP - (:rgrace * INTERVAL '1 second')"),
    ("sqlite", "datetime('now', '-' || :rgrace || ' seconds')"),
])
def test_select_cols_compute_staleness_in_sql(dialect, frag):
    cols = batch_mod._select_cols("hive", "hive_tables", "query", dialect)
    assert "AS recv_stale" in cols and frag in cols
    # 진행 중 상태가 없는 플랫폼은 시각 컬럼을 읽지 않는다
    assert "recv_stale" not in batch_mod._select_cols("impala", None, "statement", dialect)


def test_running_row_without_start_time_uses_db_clock():
    save_query_event(HiveQueryEvent(
        queryId="lf3-run-old", status="RUNNING",
        query="INSERT INTO lf3.t1 SELECT x FROM lf3.s1", inputs=["lf3.s1"], outputs=["lf3.t1"]))
    save_query_event(HiveQueryEvent(
        queryId="lf3-after", status="SUCCESS",
        query="INSERT INTO lf3.t2 SELECT x FROM lf3.s2", inputs=["lf3.s2"], outputs=["lf3.t2"]))
    _exec("UPDATE argus_collector_hive_query_history SET start_time = NULL WHERE query_id LIKE 'lf3-%'")
    # 수신 30분 전 — grace(1h) 이내라 대기
    _exec("UPDATE argus_collector_hive_query_history SET received_at = datetime('now', '-1800 seconds') "
          "WHERE query_id LIKE 'lf3-%'")
    r = run_lineage_batch(settings, running_grace_sec=3600)
    assert r["per_platform"]["hive"]["waiting"] is True
    assert ("lf3.s2", "lf3.t2") not in _edges()
    # 수신 2시간 전 — grace 초과로 건너뛰고 뒤 행 처리
    _exec("UPDATE argus_collector_hive_query_history SET received_at = datetime('now', '-7200 seconds') "
          "WHERE query_id LIKE 'lf3-%'")
    r = run_lineage_batch(settings, running_grace_sec=3600)
    assert r["per_platform"]["hive"]["waiting"] is False
    edges = _edges()
    assert ("lf3.s2", "lf3.t2") in edges and ("lf3.s1", "lf3.t1") not in edges


# ---------------------------------------------------------------------------
# #6 접두 UNIQUE 충돌 — 경고 + skipped_edges
# ---------------------------------------------------------------------------

# MariaDB uq_query_lineage_edge_v2 흉내 — 엔진·카탈로그 + 테이블명 앞 200자
_PREFIX_IDX = ("CREATE UNIQUE INDEX lf3_prefix_uq ON argus_query_lineage "
               "(datasource_id, source_catalog, target_catalog, "
               "substr(source_table, 1, 200), substr(target_table, 1, 200))")


@pytest.fixture
def prefix_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'lf3.db'}")
    QueryLineage.__table__.create(eng)
    ColumnLineage.__table__.create(eng)
    with eng.begin() as c:
        c.execute(text(_PREFIX_IDX))
    yield eng
    eng.dispose()


def test_prefix_collision_returns_none_and_counts(prefix_engine, caplog):
    pre = "db." + "x" * 205
    session = Session(prefix_engine)
    try:
        assert get_or_create_query_lineage(session, 1, pre + "_one", "db.t") is not None
        with caplog.at_level(logging.WARNING, logger=batch_mod.logger.name):
            assert get_or_create_query_lineage(session, 2, pre + "_two", "db.t") is None
        assert session.info[batch_mod._SKIPPED_EDGES_KEY] == 1
        assert "unique key collision without exact match" in caplog.text
        session.commit()
        assert session.query(QueryLineage).count() == 1
    finally:
        session.close()


def test_batch_reports_skipped_edges_on_prefix_collision(caplog):
    pre = "db." + "y" * 205
    _exec(_PREFIX_IDX.replace("lf3_prefix_uq", "lf3_batch_prefix_uq"))
    try:
        for qid, suffix in (("lf3-pfx-1", "_one"), ("lf3-pfx-2", "_two")):
            save_query_event(HiveQueryEvent(
                queryId=qid, status="SUCCESS", query="INSERT INTO pfx.t SELECT a FROM s",
                inputs=[pre + suffix], outputs=["pfx.t"]))
        with caplog.at_level(logging.WARNING, logger=batch_mod.logger.name):
            r = run_lineage_batch(settings)
    finally:
        _exec("DROP INDEX lf3_batch_prefix_uq")
    hive = r["per_platform"]["hive"]
    assert hive["skipped_edges"] == 1 and r["skipped_edges"] == 1
    assert hive["failed"] == 0
    assert sum(1 for s, t in _edges() if t == "pfx.t") == 1
    assert "unique key collision" in caplog.text


def test_overlong_table_name_counted_as_skipped():
    save_query_event(HiveQueryEvent(
        queryId="lf3-long-tbl", status="SUCCESS", query="INSERT INTO lt.t SELECT a FROM s",
        inputs=["db." + "z" * 600], outputs=["lt.t"]))
    r = run_lineage_batch(settings)
    assert r["per_platform"]["hive"]["skipped_edges"] == 1


# ---------------------------------------------------------------------------
# #4 가짜 컬럼 lineage(* → _col0, count(*) → _col1) 미저장
# ---------------------------------------------------------------------------

def test_star_and_count_star_not_saved_as_column_lineage():
    save_query_event(HiveQueryEvent(
        queryId="lf3-star", status="SUCCESS", query="INSERT INTO st.t1 SELECT * FROM st.s1",
        inputs=["st.s1"], outputs=["st.t1"]))
    save_query_event(HiveQueryEvent(
        queryId="lf3-cnt", status="SUCCESS",
        query="INSERT INTO st.t2 SELECT s.k, count(*) FROM st.s2 s GROUP BY s.k",
        inputs=["st.s2"], outputs=["st.t2"]))
    run_lineage_batch(settings)
    s = get_session()
    try:
        out = {}
        for ql in s.query(QueryLineage).filter(QueryLineage.target_table.in_(["st.t1", "st.t2"])):
            out[ql.target_table] = {(c.source_column, c.target_column)
                                    for c in s.query(ColumnLineage).filter_by(query_lineage_id=ql.id)}
    finally:
        s.close()
    assert out == {"st.t1": set(), "st.t2": {("st.s2.k", "k")}}
