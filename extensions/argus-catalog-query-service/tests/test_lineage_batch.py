# SPDX-License-Identifier: Apache-2.0
"""write-lineage 배치 검증 — 인라인→배치 전환의 핵심 동작.

- write 쿼리만 lineage 생성, 읽기 쿼리는 무시
- 컬럼 lineage 에 JOIN_KEY/IMPLICIT_JOIN(관계) 제외 — 오염 해소
- Hive hook 권위 inputs/outputs 우선, Trino native io 우선
- 워터마크 멱등(재실행 시 새 이벤트 0)
"""

from query_service.collectors.hive import HiveQueryEvent, save_query_event
from query_service.collectors.models import ColumnLineage, QueryLineage
from query_service.collectors.trino import save_trino_query_event
from query_service.config import settings
from query_service.database import get_session
from query_service.lineage.batch import run_lineage_batch


def _edges():
    s = get_session()
    try:
        return {(r.source_table, r.target_table) for r in s.query(QueryLineage).all()}
    finally:
        s.close()


def test_write_query_lineage_excludes_join_keys():
    save_query_event(HiveQueryEvent(
        queryId="lin-hive-1", status="SUCCESS",
        query="INSERT INTO lab.tgt SELECT a.id, b.name FROM lab.a a JOIN lab.b b ON a.id=b.a_id",
        inputs=["lab.a", "lab.b"], outputs=["lab.tgt"],
    ))
    run_lineage_batch(settings)

    edges = _edges()
    # hook 권위 io 로 테이블 엣지
    assert ("lab.a", "lab.tgt") in edges
    assert ("lab.b", "lab.tgt") in edges

    s = get_session()
    try:
        # 컬럼 lineage 에 조인키(JOIN_KEY/IMPLICIT_JOIN) 가 없어야 함 (오염 해소)
        bad = (
            s.query(ColumnLineage)
            .filter(ColumnLineage.transform_type.in_(["JOIN_KEY", "IMPLICIT_JOIN"]))
            .count()
        )
        # 순수 데이터흐름(DIRECT) 컬럼 lineage 는 존재해야
        direct = s.query(ColumnLineage).filter_by(transform_type="DIRECT").count()
    finally:
        s.close()
    assert bad == 0
    assert direct >= 1


def test_read_query_produces_no_lineage():
    save_query_event(HiveQueryEvent(
        queryId="lin-hive-read", status="SUCCESS",
        query="SELECT a.id FROM lab.ronly a JOIN lab.sonly b ON a.id=b.a_id",
    ))
    run_lineage_batch(settings)
    edges = _edges()
    # 읽기 전용 쿼리는 어떤 lineage 엣지도 만들지 않는다
    assert not any("lab.ronly" in (src, tgt) for src, tgt in edges)
    assert not any("lab.sonly" in (src, tgt) for src, tgt in edges)


def test_trino_native_io_lineage():
    save_trino_query_event({
        "queryId": "lin-trino-1", "queryState": "FINISHED",
        "query": "INSERT INTO s.dst SELECT c1 FROM s.src",
        "inputs": [{"schema": "s", "table": "src", "columns": ["c1"]}],
        "output": {"schema": "s", "table": "dst"},
    })
    run_lineage_batch(settings)
    assert ("s.src", "s.dst") in _edges()


# ---------------------------------------------------------------------------
# 리뷰 회귀: 컬럼 매핑 엣지 귀속 / CTE 유령 엣지 / 실패 쿼리 / RUNNING 워터마크
# ---------------------------------------------------------------------------

def _col_map():
    """{(source_table, target_table): {(source_column, target_column)}}"""
    s = get_session()
    try:
        out: dict = {}
        for ql in s.query(QueryLineage).all():
            cols = s.query(ColumnLineage).filter_by(query_lineage_id=ql.id).all()
            out[(ql.source_table, ql.target_table)] = {
                (c.source_column, c.target_column) for c in cols
            }
        return out
    finally:
        s.close()


def test_join_columns_attach_to_their_own_source_edge():
    # hook io 없음 → SQL 파싱. B 의 컬럼이 첫 엣지(A→T)로 몰리면 안 된다.
    save_query_event(HiveQueryEvent(
        queryId="lin-hive-join-attach", status="SUCCESS",
        query="INSERT INTO att.t SELECT a.id, b.name FROM att.a a JOIN att.b b ON a.id = b.a_id",
    ))
    run_lineage_batch(settings)
    m = _col_map()
    assert m[("att.a", "att.t")] == {("att.a.id", "id")}
    assert m[("att.b", "att.t")] == {("att.b.name", "name")}


def test_cte_alias_is_not_a_lineage_source():
    save_query_event(HiveQueryEvent(
        queryId="lin-hive-cte", status="SUCCESS",
        query="WITH c AS (SELECT id, amt FROM cte.src) INSERT INTO cte.tgt SELECT c.id, c.amt FROM c",
    ))
    run_lineage_batch(settings)
    edges = _edges()
    assert ("cte.src", "cte.tgt") in edges
    assert not any(src == "c" for src, _ in edges)
    assert _col_map()[("cte.src", "cte.tgt")] == {("cte.src.id", "id"), ("cte.src.amt", "amt")}


def test_trino_native_column_lineage_uses_output_sources():
    # 리스너 columnLineage(출력 컬럼별 소스) 사용 — 별칭 반영, WHERE 전용 컬럼(b)은 매핑 없음
    save_trino_query_event({
        "queryId": "lin-trino-cl", "queryState": "FINISHED",
        "query": "INSERT INTO tcl.tt SELECT a AS x FROM tcl.s WHERE b > 0",
        "inputs": [{"catalog": "hive", "schema": "tcl", "table": "s", "columns": ["a", "b"]}],
        "output": {"catalog": "hive", "schema": "tcl", "table": "tt", "columns": ["x"],
                   "columnLineage": [{"column": "x", "sources": [
                       {"catalog": "hive", "schema": "tcl", "table": "s", "column": "a"}]}]},
    })
    run_lineage_batch(settings)
    assert _col_map()[("tcl.s", "tcl.tt")] == {("tcl.s.a", "x")}


def test_trino_legacy_listener_uses_parser_column_lineage():
    # columnLineage 없는 구 리스너 — 읽은 컬럼으로 a→a, b→b 를 지어내지 않고 파서 결과(a→x) 사용
    save_trino_query_event({
        "queryId": "lin-trino-legacy", "queryState": "FINISHED",
        "query": "INSERT INTO tlg.tt SELECT a AS x FROM tlg.s WHERE b > 0",
        "inputs": [{"catalog": "hive", "schema": "tlg", "table": "s", "columns": ["a", "b"]}],
        "output": {"catalog": "hive", "schema": "tlg", "table": "tt", "columns": ["x"]},
    })
    run_lineage_batch(settings)
    assert _col_map()[("tlg.s", "tlg.tt")] == {("tlg.s.a", "x")}


def test_trino_legacy_unparsable_sql_keeps_table_edge_only():
    save_trino_query_event({
        "queryId": "lin-trino-noparse", "queryState": "FINISHED",
        "query": "THIS IS NOT SQL ((",
        "inputs": [{"schema": "tnp", "table": "s", "columns": ["a"]}],
        "output": {"schema": "tnp", "table": "tt"},
    })
    run_lineage_batch(settings)
    assert _col_map()[("tnp.s", "tnp.tt")] == set()


def test_failed_queries_produce_no_lineage():
    from query_service.collectors.models import ImpalaQueryHistory, StarRocksQueryHistory

    save_query_event(HiveQueryEvent(
        queryId="lin-fail-hive", status="FAILED",
        query="INSERT INTO fail.hive_t SELECT x FROM fail.hive_s",
        inputs=["fail.hive_s"], outputs=["fail.hive_t"],
    ))
    save_trino_query_event({
        "queryId": "lin-fail-trino", "queryState": "FAILED",
        "query": "INSERT INTO fail.trino_t SELECT c1 FROM fail.trino_s",
        "inputs": [{"schema": "fail", "table": "trino_s", "columns": ["c1"]}],
        "output": {"schema": "fail", "table": "trino_t"},
    })
    s = get_session()
    try:
        s.add(ImpalaQueryHistory(query_id="lin-fail-impala", query_state="EXCEPTION",
                                 statement="INSERT INTO fail.impala_t SELECT x FROM fail.impala_s"))
        s.add(StarRocksQueryHistory(query_id="lin-fail-sr", state="ERR",
                                    statement="INSERT INTO fail.sr_t SELECT x FROM fail.sr_s"))
        # 성공 대조군 — 같은 플랫폼의 성공 상태는 lineage 생성
        s.add(ImpalaQueryHistory(query_id="lin-ok-impala", query_state="FINISHED",
                                 statement="INSERT INTO ok.impala_t SELECT x FROM ok.impala_s"))
        s.add(StarRocksQueryHistory(query_id="lin-ok-sr", state="OK",
                                    statement="INSERT INTO ok.sr_t SELECT x FROM ok.sr_s"))
        s.commit()
    finally:
        s.close()
    run_lineage_batch(settings)
    edges = _edges()
    assert not any(src.startswith("fail.") or tgt.startswith("fail.") for src, tgt in edges)
    assert ("ok.impala_s", "ok.impala_t") in edges
    assert ("ok.sr_s", "ok.sr_t") in edges


def test_impala_agent_planned_row_still_produces_lineage():
    # Java Agent 는 계획 단계 캡처라 PLANNED 로 저장 — Agent 단독 운영에서도 종전처럼 lineage 생성
    from query_service.collectors.impala import ImpalaQueryEvent, save_impala_query_event

    rec = save_impala_query_event(ImpalaQueryEvent(
        timestamp=1767225600000, query="INSERT INTO pl.impala_t SELECT x FROM pl.impala_s",
        effectiveUser="u1", datasourceId="imp-1"))
    assert rec.query_state == "PLANNED"
    run_lineage_batch(settings)
    assert ("pl.impala_s", "pl.impala_t") in _edges()


def test_running_hive_row_holds_watermark_until_finished():
    import time

    now_ms = str(int(time.time() * 1000))
    save_query_event(HiveQueryEvent(
        queryId="lin-run-1", status="RUNNING", startTime=now_ms,
        query="INSERT INTO run.t1 SELECT x FROM run.s1", inputs=["run.s1"], outputs=["run.t1"],
    ))
    save_query_event(HiveQueryEvent(
        queryId="lin-run-2", status="SUCCESS", startTime=now_ms,
        query="INSERT INTO run.t2 SELECT x FROM run.s2", inputs=["run.s2"], outputs=["run.t2"],
    ))
    r = run_lineage_batch(settings)
    assert r["per_platform"]["hive"]["waiting"] is True
    edges = _edges()
    # RUNNING 행에서 워터마크가 멈춘다 — 뒤 행도 아직 처리 안 됨(다음 실행에서 처리)
    assert ("run.s1", "run.t1") not in edges
    assert ("run.s2", "run.t2") not in edges

    # 같은 query_id 로 SUCCESS 병합 → 다음 배치에서 둘 다 lineage 생성(영구 누락 없음)
    save_query_event(HiveQueryEvent(
        queryId="lin-run-1", status="SUCCESS", startTime=now_ms,
        query="INSERT INTO run.t1 SELECT x FROM run.s1", inputs=["run.s1"], outputs=["run.t1"],
    ))
    r = run_lineage_batch(settings)
    assert r["per_platform"]["hive"]["waiting"] is False
    edges = _edges()
    assert ("run.s1", "run.t1") in edges
    assert ("run.s2", "run.t2") in edges


def test_stale_running_row_does_not_block_forever():
    save_query_event(HiveQueryEvent(
        queryId="lin-stale-run", status="RUNNING", startTime="1000",  # 1970 — 종료 이벤트 유실
        query="INSERT INTO stale.t SELECT x FROM stale.s", inputs=["stale.s"], outputs=["stale.t"],
    ))
    save_query_event(HiveQueryEvent(
        queryId="lin-after-stale", status="SUCCESS",
        query="INSERT INTO stale.t2 SELECT x FROM stale.s2", inputs=["stale.s2"], outputs=["stale.t2"],
    ))
    r = run_lineage_batch(settings)
    assert r["per_platform"]["hive"]["waiting"] is False
    edges = _edges()
    assert ("stale.s", "stale.t") not in edges     # 진행 중 상태로는 lineage 없음
    assert ("stale.s2", "stale.t2") in edges       # 뒤 행은 막히지 않음


def test_watermark_idempotent():
    run_lineage_batch(settings)              # 남은 것 모두 소비
    r2 = run_lineage_batch(settings)         # 새 이벤트 없음
    assert r2["events"] == 0


def test_fresh_rows_wait_for_ingest_grace():
    """수집 직후 행은 grace 동안 처리하지 않는다 — 더 작은 id 의 미커밋 행이 커밋될 시간을 준다."""
    from sqlalchemy import text as _text

    save_query_event(HiveQueryEvent(
        queryId="lin-grace-1", status="SUCCESS",
        query="INSERT INTO grace.t SELECT x FROM grace.s", inputs=["grace.s"], outputs=["grace.t"],
    ))
    r = run_lineage_batch(settings, ingest_grace_sec=3600)
    assert r["per_platform"]["hive"]["waiting"] is True
    assert ("grace.s", "grace.t") not in _edges()   # 워터마크도 이 행 앞에서 멈춤

    s = get_session()
    try:  # grace 경과를 흉내 — 수신 시각을 과거로
        s.execute(_text("UPDATE argus_collector_hive_query_history SET received_at = '2000-01-01 00:00:00' "
                        "WHERE query_id = 'lin-grace-1'"))
        s.commit()
    finally:
        s.close()
    r = run_lineage_batch(settings, ingest_grace_sec=3600)
    assert ("grace.s", "grace.t") in _edges()


# ---------------------------------------------------------------------------
# 리뷰 Low: 과길이 컬럼 매핑은 개별 스킵(행 전체 롤백 금지) / 실패 행 수 집계
# ---------------------------------------------------------------------------

def test_overlong_column_mapping_skipped_without_losing_row():
    long_col = "c" * 300                     # argus_column_lineage.source/target_column = VARCHAR(256)
    save_query_event(HiveQueryEvent(
        queryId="lin-long-col", status="SUCCESS",
        query=f"INSERT INTO lng.t SELECT a.{long_col} AS short_name, a.ok FROM lng.a a",
        inputs=["lng.a"], outputs=["lng.t"],
    ))
    r = run_lineage_batch(settings)
    assert r["failed"] == 0
    # 테이블 엣지와 정상 매핑은 남고, 과길이 매핑만 빠진다
    assert _col_map()[("lng.a", "lng.t")] == {("lng.a.ok", "ok")}


def test_failed_rows_are_counted(monkeypatch):
    import query_service.lineage.batch as batch_mod

    real = batch_mod._process_row

    def boom(session, platform, dialect, io_kind, row):
        if "cnt.bad" in (row.sql_text or ""):
            raise RuntimeError("boom")
        return real(session, platform, dialect, io_kind, row)

    monkeypatch.setattr(batch_mod, "_process_row", boom)
    save_query_event(HiveQueryEvent(
        queryId="lin-cnt-bad", status="SUCCESS",
        query="INSERT INTO cnt.bad SELECT x FROM cnt.s", inputs=["cnt.s"], outputs=["cnt.bad"],
    ))
    save_query_event(HiveQueryEvent(
        queryId="lin-cnt-ok", status="SUCCESS",
        query="INSERT INTO cnt.ok SELECT x FROM cnt.s", inputs=["cnt.s"], outputs=["cnt.ok"],
    ))
    r = run_lineage_batch(settings)
    assert r["failed"] == 1 and r["per_platform"]["hive"]["failed"] == 1
    assert r["per_platform"]["trino"]["failed"] == 0
    edges = _edges()
    assert ("cnt.s", "cnt.ok") in edges and ("cnt.s", "cnt.bad") not in edges


def test_overlong_mapping_on_strict_db_does_not_raise():
    """PG(엄격 길이)에서 과길이 매핑이 DataError 로 행 savepoint 를 깨지 않는지 — ARGUS_TEST_PG_URL 필요."""
    import os

    import pytest
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from query_service.lineage.batch import get_or_create_column_lineage, get_or_create_query_lineage

    url = os.environ.get("ARGUS_TEST_PG_URL")
    if not url:
        pytest.skip("ARGUS_TEST_PG_URL 미설정")
    eng = create_engine(url)
    tables = [QueryLineage.__table__, ColumnLineage.__table__]
    for t in reversed(tables):
        t.drop(eng, checkfirst=True)
    for t in tables:
        t.create(eng)
    try:
        with Session(eng) as s:
            assert get_or_create_query_lineage(s, None, "x." + "t" * 600, "x.t") is None
            ql = get_or_create_query_lineage(s, None, "x.s", "x.t")
            assert get_or_create_column_lineage(s, ql.id, "x.s." + "c" * 300, "c", "DIRECT") is None
            assert get_or_create_column_lineage(s, ql.id, "x.s.ok", "ok", "DIRECT") is not None
            s.commit()
            assert s.query(ColumnLineage).count() == 1
    finally:
        for t in reversed(tables):
            t.drop(eng, checkfirst=True)
        eng.dispose()
