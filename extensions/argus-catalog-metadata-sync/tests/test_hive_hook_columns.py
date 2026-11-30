# SPDX-License-Identifier: Apache-2.0
"""Hive hook 이벤트의 리니지 정확도 (25-extensions EXT-T23 결함 D3·D4).

- D3: ``INSERT … VALUES`` 의 hook 입력 ``_dummy_database._dummy_table`` 로 가짜 테이블 리니지를 만들지 않는다
- D4: 컬럼 목록 없는 ``INSERT … SELECT`` 는 hook ``outputColumns``(대상 컬럼 순서)로 위치 매핑하고 저장한다
"""

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from sync.datasources.hive import lineage_service, query_history
from sync.datasources.hive.models import ColumnLineage, HiveQueryHistory, QueryLineage


@pytest.fixture
def factory(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'hook.db'}")
    for t in (HiveQueryHistory, QueryLineage, ColumnLineage):
        t.__table__.create(eng)
    f = sessionmaker(bind=eng, expire_on_commit=False)
    monkeypatch.setattr(lineage_service, "get_session", f)
    monkeypatch.setattr(query_history, "get_session", f)
    yield f
    eng.dispose()


def _cols(f, target):
    s = f()
    try:
        return {(c.source_column, c.target_column, c.transform_type)
                for ql in s.query(QueryLineage).filter_by(target_table=target)
                for c in s.query(ColumnLineage).filter_by(query_lineage_id=ql.id)}
    finally:
        s.close()


def test_insert_values_dummy_input_makes_no_lineage(factory):
    recs = lineage_service.process_query_lineage(
        1, "q-values", "INSERT INTO db.orders VALUES (1, 10, 100.0)",
        hook_inputs=["_dummy_database._dummy_table"], hook_outputs=["db.orders"])
    assert recs == []
    s = factory()
    assert s.query(QueryLineage).count() == 0
    s.close()


def test_output_columns_positional_mapping(factory):
    sql = ("INSERT INTO db.summary SELECT c.name, sum(o.amount) FROM db.orders o "
           "JOIN db.customers c ON o.customer_id = c.id GROUP BY c.name")
    lineage_service.process_query_lineage(
        2, "q-sum", sql, hook_inputs=["db.orders", "db.customers"], hook_outputs=["db.summary"],
        output_columns={"db.summary": ["customer_name", "total"]})
    cols = _cols(factory, "db.summary")
    assert ("db.customers.name", "customer_name", "DIRECT") in cols
    assert ("db.orders.amount", "total", "AGGREGATION") in cols
    assert not any(t == "name" for _, t, _ in cols)


def test_output_columns_saved_on_history(factory):
    cols = {"db.summary": ["customer_name", "total"]}
    query_history.save_query_event(query_history.HiveQueryEvent(
        queryId="q-store", status="SUCCESS", outputs=["db.summary"], outputColumns=cols))
    s = factory()
    row = s.query(HiveQueryHistory).filter_by(query_id="q-store").one()
    assert json.loads(row.output_columns_json) == cols
    s.close()
