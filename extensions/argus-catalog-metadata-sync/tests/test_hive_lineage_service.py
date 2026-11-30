# SPDX-License-Identifier: Apache-2.0
"""hive lineage_service 회귀.

- 컬럼 매핑은 그 컬럼의 실제 소스 테이블 엣지에 붙는다(``A JOIN B → T`` 의 B 컬럼이 A→T 로 가지 않음)
- CTE 별칭은 소스 테이블/엣지가 아니다
- get_or_create 동시 삽입 경합에서 IntegrityError 가 새지 않는다(begin_nested 를 add 보다 먼저)
"""

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session

from argus_sql_parse import HiveLineageParser
from sync.datasources.hive.lineage_service import (
    _save_column_lineage,
    _save_query_lineage,
    get_or_create_query_lineage,
)
from sync.datasources.hive.models import ColumnLineage, QueryLineage


@pytest.fixture
def engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'lin.db'}")
    QueryLineage.__table__.create(eng)
    ColumnLineage.__table__.create(eng)
    yield eng
    eng.dispose()


def _save(session, sql):
    parsed = HiveLineageParser().parse(sql)
    recs = _save_query_lineage(session, 1, parsed.source_tables, parsed.target_tables)
    _save_column_lineage(session, recs, parsed)
    session.commit()
    out = {}
    for ql in session.query(QueryLineage).all():
        out[(ql.source_table, ql.target_table)] = {
            (c.source_column, c.target_column)
            for c in session.query(ColumnLineage).filter_by(query_lineage_id=ql.id)
        }
    return out


def test_columns_attach_to_their_own_source_edge(engine):
    with Session(engine) as s:
        m = _save(s, "INSERT INTO db.t SELECT a.id, b.name FROM db.a a JOIN db.b b ON a.id = b.a_id")
    assert m[("db.a", "db.t")] == {("db.a.id", "id")}
    assert m[("db.b", "db.t")] == {("db.b.name", "name")}  # 조인키 엔트리도 엉뚱한 엣지에 붙지 않음


def test_cte_alias_is_not_an_edge(engine):
    with Session(engine) as s:
        m = _save(s, "WITH c AS (SELECT id FROM db.src) INSERT INTO db.tgt SELECT c.id FROM c")
    assert set(m) == {("db.src", "db.tgt")}
    assert m[("db.src", "db.tgt")] == {("db.src.id", "id")}


def test_query_lineage_concurrent_duplicate_is_absorbed(engine):
    other = engine.connect()
    session = Session(engine)
    fired = []

    def _race(sess, ctx, instances):
        if not fired:
            fired.append(True)
            other.execute(text(
                "INSERT INTO argus_query_lineage (query_hist_id, source_table, target_table, created_at) "
                "VALUES (7, 'db.s', 'db.t', CURRENT_TIMESTAMP)"
            ))
            other.commit()

    try:
        event.listen(session, "before_flush", _race)
        rec = get_or_create_query_lineage(session, 1, "db.s", "db.t")
        assert fired
        assert rec is not None and rec.query_hist_id == 7
        session.commit()
        assert session.query(QueryLineage).count() == 1
    finally:
        session.close()
        other.close()
