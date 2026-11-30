# SPDX-License-Identifier: Apache-2.0
"""get_or_create 동시 삽입 흡수 회귀 테스트.

첫 SELECT 는 놓쳤지만 INSERT 직전에 다른 커넥션이 같은 키를 커밋한 상황(경합)을 재현한다.
UNIQUE 충돌은 savepoint 롤백 + 재조회로 흡수돼야 하며, 예외가 새거나 바깥 트랜잭션이 깨지면 안 된다.
``ARGUS_TEST_PG_URL`` 이 있으면 Postgres 에서도 같은 시나리오를 검증한다.
"""

import os

import pytest
from sqlalchemy import Column, Integer, String, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session

from query_service.database import get_or_create


class _Base(DeclarativeBase):
    pass


class _Item(_Base):
    __tablename__ = "goc_race_item"
    id = Column(Integer, primary_key=True, autoincrement=True)
    k = Column(String(50), nullable=False, unique=True)
    v = Column(String(50))


@pytest.fixture(params=["sqlite", "pg"])
def engine(request, tmp_path):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path / 'goc.db'}"
    else:
        url = os.environ.get("ARGUS_TEST_PG_URL")
        if not url:
            pytest.skip("ARGUS_TEST_PG_URL 미설정")
    eng = create_engine(url)
    _Base.metadata.drop_all(eng)
    _Base.metadata.create_all(eng)
    yield eng
    _Base.metadata.drop_all(eng)
    eng.dispose()


def test_concurrent_duplicate_is_absorbed(engine):
    other = engine.connect()
    session = Session(engine)
    fired = []

    def _race(sess, ctx, instances):
        # SELECT 는 이미 놓친 뒤 — INSERT 직전에 다른 커넥션이 같은 키를 커밋
        if not fired:
            fired.append(True)
            other.execute(text("INSERT INTO goc_race_item (k, v) VALUES ('a', 'other')"))
            other.commit()

    try:
        # 바깥 트랜잭션에 선행 작업이 있어도 경합 후 계속 쓸 수 있어야 한다.
        # (sqlite 는 단일 writer 라 선행 쓰기가 있으면 다른 커넥션이 막히므로 PG 에서만)
        has_pre = engine.dialect.name != "sqlite"
        if has_pre:
            session.add(_Item(k="pre", v="x"))
            session.flush()
        event.listen(session, "before_flush", _race)

        obj, created = get_or_create(session, _Item, defaults={"v": "mine"}, k="a")
        assert fired
        assert created is False
        assert obj is not None and obj.v == "other"

        session.commit()  # 바깥 트랜잭션이 abort 되지 않았어야 함
        assert session.query(_Item).filter_by(k="a").count() == 1
        if has_pre:
            assert session.query(_Item).filter_by(k="pre").count() == 1
    finally:
        session.close()
        other.close()


def test_creates_when_absent(engine):
    with Session(engine) as session:
        obj, created = get_or_create(session, _Item, defaults={"v": "1"}, k="b")
        assert created is True and obj.id is not None
        session.commit()
        obj2, created2 = get_or_create(session, _Item, k="b")
        assert created2 is False and obj2.id == obj.id
