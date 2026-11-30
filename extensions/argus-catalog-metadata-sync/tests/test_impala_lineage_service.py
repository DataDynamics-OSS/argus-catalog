# SPDX-License-Identifier: Apache-2.0
"""impala lineage_service 회귀 — 컬럼 매핑이 첫 엣지가 아니라 자기 소스 테이블 엣지에 붙는다."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from sync.datasources.hive.models import ColumnLineage, QueryLineage
from sync.datasources.impala import lineage_service as svc


@pytest.fixture
def session_factory(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'imp.db'}")
    QueryLineage.__table__.create(eng)
    ColumnLineage.__table__.create(eng)
    factory = sessionmaker(bind=eng)
    monkeypatch.setattr(svc, "get_session", factory)
    yield factory
    eng.dispose()


def _rec(sql, state="FINISHED", qtype="DML"):
    return SimpleNamespace(id=1, query_id="q1", statement=sql, query_state=state, query_type=qtype)


def test_join_columns_attach_to_own_source_edge(session_factory):
    n = svc.process_impala_query_lineage(_rec(
        "INSERT INTO db.t SELECT a.id, b.name FROM db.a a JOIN db.b b ON a.id = b.a_id"
    ))
    assert n == 2
    s = session_factory()
    m = {
        (ql.source_table, ql.target_table): {
            (c.source_column, c.target_column)
            for c in s.query(ColumnLineage).filter_by(query_lineage_id=ql.id)
        }
        for ql in s.query(QueryLineage).all()
    }
    assert m[("db.a", "db.t")] == {("db.a.id", "id")}
    assert m[("db.b", "db.t")] == {("db.b.name", "name")}


def test_unfinished_query_is_skipped(session_factory):
    assert svc.process_impala_query_lineage(_rec("INSERT INTO db.t SELECT * FROM db.a", state="EXCEPTION")) == 0
