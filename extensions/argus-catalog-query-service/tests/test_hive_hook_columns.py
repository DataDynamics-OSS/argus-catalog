# SPDX-License-Identifier: Apache-2.0
"""Hive hook 이벤트의 리니지 정확도 (25-extensions EXT-T23 결함 D3·D4).

- D3: ``INSERT … VALUES`` 의 hook 입력 ``_dummy_database._dummy_table`` 로 가짜 테이블 리니지를 만들지 않는다
- D4: 컬럼 목록 없는 ``INSERT … SELECT`` 는 hook ``outputColumns``(대상 컬럼 순서)로 위치 매핑한다
"""

import json

from query_service.collectors.hive import HiveQueryEvent, save_query_event
from query_service.collectors.models import ColumnLineage, HiveQueryHistory, QueryLineage
from query_service.config import settings
from query_service.database import get_session
from query_service.lineage.batch import run_lineage_batch


def _lineage(target):
    s = get_session()
    try:
        out = {}
        for ql in s.query(QueryLineage).filter_by(target_table=target):
            out[ql.source_table] = {(c.source_column, c.target_column, c.transform_type)
                                    for c in s.query(ColumnLineage).filter_by(query_lineage_id=ql.id)}
        return out
    finally:
        s.close()


def test_insert_values_dummy_input_makes_no_lineage():
    save_query_event(HiveQueryEvent(
        queryId="hc-values", status="SUCCESS",
        query="INSERT INTO hc.orders VALUES (1, 10, 100.0)",
        inputs=["_dummy_database._dummy_table"], outputs=["hc.orders"]))
    run_lineage_batch(settings)
    assert _lineage("hc.orders") == {}


def test_output_columns_stored_and_used_for_positional_mapping():
    cols = {"hc.summary": ["customer_name", "total"]}
    save_query_event(HiveQueryEvent(
        queryId="hc-sum", status="SUCCESS",
        query=("INSERT INTO hc.summary SELECT c.name, sum(o.amount) FROM hc.orders o "
               "JOIN hc.customers c ON o.customer_id = c.id GROUP BY c.name"),
        inputs=["hc.orders", "hc.customers"], outputs=["hc.summary"], outputColumns=cols))
    s = get_session()
    try:
        row = s.query(HiveQueryHistory).filter_by(query_id="hc-sum").one()
        assert json.loads(row.output_columns_json) == cols
    finally:
        s.close()
    run_lineage_batch(settings)
    m = _lineage("hc.summary")
    assert ("hc.customers.name", "customer_name", "DIRECT") in m["hc.customers"]
    assert ("hc.orders.amount", "total", "AGGREGATION") in m["hc.orders"]
    assert not any(t == "name" for edges in m.values() for _, t, _ in edges)
