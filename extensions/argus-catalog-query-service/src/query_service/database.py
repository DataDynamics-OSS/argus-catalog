# SPDX-License-Identifier: Apache-2.0
"""DB 연결/세션 관리 (SQLAlchemy).

스키마(collector/lineage/relationship 테이블)는 외부 SQL DDL(``argus-catalog-*.sql``)이
전담한다. 이 모듈은 엔진/세션만 구성하며 테이블을 생성하지 않는다(메타데이터-sync 와 동일 관례).
metadata-sync 와 같은 ``database_url`` 을 보지만 자체 엔진을 쓴다(세션 공유 없음).
"""

from __future__ import annotations

import logging

from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal: sessionmaker | None = None


def get_or_create(session, model, defaults=None, **filters):
    """``filters`` 로 조회하고 없으면 생성한다 (멱등 insert).

    UNIQUE 제약 충돌(동시 삽입/재전송)은 savepoint 롤백 후 기존 행을 재조회해 흡수한다.
    Returns (instance, created).
    """
    obj = session.query(model).filter_by(**filters).first()
    if obj is not None:
        return obj, False
    # savepoint 를 먼저 연 뒤 그 안에서 add/flush 해야 한다. add 후 begin_nested() 를 부르면
    # autoflush 로 INSERT 가 savepoint 밖에서 실행돼 충돌 IntegrityError 가 except 밖에서 터지고
    # (요청 500), Postgres 에선 바깥 트랜잭션까지 abort 된다.
    try:
        with session.begin_nested():
            obj = model(**filters, **(defaults or {}))
            session.add(obj)
            session.flush()
        return obj, True
    except IntegrityError:
        # with 블록이 savepoint 를 이미 롤백했다 — 동시 삽입된 기존 행을 재조회
        return session.query(model).filter_by(**filters).first(), False


def init_db(settings, create_all: bool = False) -> None:
    """엔진/세션 구성. ORM 매퍼 등록용으로 모델을 import 한다.

    ``create_all=True`` 는 테스트(sqlite 등)에서만 사용 — 운영 스키마는 SQL DDL 전담.
    """
    global _engine, _SessionLocal

    import query_service.collectors.models  # noqa: F401  매퍼 등록

    engine_kwargs = {"echo": settings.db_echo}
    if settings.db_type in ("postgresql", "mariadb", "mysql"):
        engine_kwargs["pool_size"] = settings.db_pool_size
        engine_kwargs["max_overflow"] = settings.db_pool_max_overflow
        engine_kwargs["pool_recycle"] = settings.db_pool_recycle

    _engine = create_engine(settings.database_url, **engine_kwargs)
    _SessionLocal = sessionmaker(bind=_engine)
    logger.debug("DB 엔진 구성: db_type=%s pool=%s", settings.db_type,
                 {k: v for k, v in engine_kwargs.items() if k != "echo"})

    if create_all:
        logger.info("ORM 메타데이터로 테이블 생성(create_all) — 테스트 전용 경로")
        Base.metadata.create_all(_engine)

    logger.info("Query-service DB initialized: %s", settings.db_type)


def get_session() -> Session:
    """새 세션을 연다 — 닫기는 호출자 책임. init_db() 전이면 RuntimeError."""
    if _SessionLocal is None:
        raise RuntimeError("Database not initialized. Call init_db() first.")
    return _SessionLocal()
