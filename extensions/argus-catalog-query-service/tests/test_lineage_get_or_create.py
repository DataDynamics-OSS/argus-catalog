# SPDX-License-Identifier: Apache-2.0
"""lineage get_or_create 동시 삽입 흡수 회귀.

첫 SELECT 이후 INSERT 직전에 다른 커넥션이 같은 엣지를 커밋한 경합에서, UNIQUE 충돌이
savepoint 롤백 + 재조회로 흡수돼야 한다. (구 코드는 ``session.add()`` 후 ``begin_nested()`` 를
열어, begin_nested 의 autoflush 에서 IntegrityError 가 try 밖으로 새었다.)
"""

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session

from query_service.collectors.models import ColumnLineage, QueryLineage
from query_service.lineage.batch import (
    get_or_create_column_lineage,
    get_or_create_query_lineage,
)


@pytest.fixture
def engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'lin_goc.db'}")
    QueryLineage.__table__.create(eng)
    ColumnLineage.__table__.create(eng)
    yield eng
    eng.dispose()


def _race_once(session, other, sql):
    fired = []

    def _race(sess, ctx, instances):
        if not fired:
            fired.append(True)
            other.execute(text(sql))
            other.commit()

    event.listen(session, "before_flush", _race)
    return fired


def test_query_lineage_concurrent_duplicate_is_absorbed(engine):
    other = engine.connect()
    session = Session(engine)
    try:
        fired = _race_once(session, other, (
            "INSERT INTO argus_query_lineage (query_hist_id, source_table, target_table, created_at) "
            "VALUES (7, 'db.s', 'db.t', CURRENT_TIMESTAMP)"
        ))
        rec = get_or_create_query_lineage(session, 1, "db.s", "db.t")
        assert fired
        assert rec is not None and rec.query_hist_id == 7  # 다른 커넥션이 만든 행을 재조회
        session.commit()
        assert session.query(QueryLineage).count() == 1
    finally:
        session.close()
        other.close()


def test_column_lineage_concurrent_duplicate_is_absorbed(engine):
    other = engine.connect()
    session = Session(engine)
    try:
        fired = _race_once(session, other, (
            "INSERT INTO argus_column_lineage "
            "(query_lineage_id, source_column, target_column, transform_type) "
            "VALUES (1, 'db.s.c', 'c', 'DIRECT')"
        ))
        rec = get_or_create_column_lineage(session, 1, "db.s.c", "c", "DIRECT")
        assert fired
        assert rec is not None
        session.commit()
        assert session.query(ColumnLineage).count() == 1
    finally:
        session.close()
        other.close()
