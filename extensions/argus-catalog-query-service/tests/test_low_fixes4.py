# SPDX-License-Identifier: Apache-2.0
"""4차 리뷰 Low 회귀.

- Trino native ``columnLineage`` 경로: ``inputs`` 처리에서 이미 건너뛴(예: 512자 초과) 소스 엣지를
  columnLineage 의 컬럼마다 다시 get_or_create 하며 ``skipped_edges`` 를 중복 집계하던 문제
  (컬럼 3개 → 4로 보고). 실패한 소스는 None 으로 캐시해 1회만 센다.
"""

import query_service.lineage.batch as batch_mod
from query_service.collectors.models import ColumnLineage, QueryLineage
from query_service.collectors.trino import save_trino_query_event
from query_service.config import settings
from query_service.database import get_session
from query_service.lineage.batch import run_lineage_batch


def _rows():
    s = get_session()
    try:
        edges = {(r.id, r.source_table, r.target_table) for r in s.query(QueryLineage).all()}
        cols = {(c.query_lineage_id, c.source_column, c.target_column)
                for c in s.query(ColumnLineage).all()}
        return edges, cols
    finally:
        s.close()


def _event(qid, inputs, col_lineage):
    return {"queryId": qid, "queryState": "FINISHED", "query": "INSERT INTO lf4.tt SELECT 1",
            "inputs": inputs,
            "output": {"catalog": "hive", "schema": "lf4", "table": "tt", "columnLineage": col_lineage}}


def test_trino_native_column_lineage_counts_overlong_source_once():
    long_t = "y" * 600
    cols = ["a", "b", "c"]
    save_trino_query_event(_event(
        "lf4-trino-long",
        [{"catalog": "hive", "schema": "lf4", "table": "ok", "columns": ["k"]},
         {"catalog": "hive", "schema": "lf4", "table": long_t, "columns": cols}],
        [{"column": c, "sources": [{"catalog": "hive", "schema": "lf4", "table": long_t, "column": c}]}
         for c in cols]))
    r = run_lineage_batch(settings)
    trino = r["per_platform"]["trino"]
    assert trino["skipped_edges"] == 1, trino
    assert trino["failed"] == 0
    edges, _ = _rows()
    assert {(s, t) for _, s, t in edges if t == "lf4.tt"} == {("lf4.ok", "lf4.tt")}


def test_trino_native_planner_only_source_failure_not_retried(monkeypatch):
    """inputs 에 없는(플래너만 아는) 소스가 실패해도 컬럼마다 재시도하지 않는다."""
    calls = []
    real = batch_mod.get_or_create_query_lineage

    def spy(session, hist_id, source_table, target_table, *args):
        calls.append(source_table)
        return real(session, hist_id, source_table, target_table, *args)

    monkeypatch.setattr(batch_mod, "get_or_create_query_lineage", spy)
    long_t = "w" * 600
    save_trino_query_event(_event(
        "lf4-trino-planner",
        [{"catalog": "hive", "schema": "lf4", "table": "src2", "columns": ["k"]}],
        [{"column": c, "sources": [{"catalog": "hive", "schema": "lf4", "table": long_t, "column": c},
                                   {"catalog": "hive", "schema": "lf4", "table": "src2", "column": "k"}]}
         for c in ("p", "q")]))
    r = run_lineage_batch(settings)
    assert r["per_platform"]["trino"]["skipped_edges"] == 1
    assert calls.count("lf4." + long_t) == 1
    assert calls.count("lf4.src2") == 1
    edges, cols = _rows()
    ql_id = next(i for i, s, t in edges if (s, t) == ("lf4.src2", "lf4.tt"))
    assert {(c, t) for q, c, t in cols if q == ql_id} >= {("lf4.src2.k", "p"), ("lf4.src2.k", "q")}
