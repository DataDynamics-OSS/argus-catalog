# SPDX-License-Identifier: Apache-2.0
"""SQLAlchemy 기반 sync 서비스 자체 DB(쿼리 이력·lineage 저장) 엔진·세션 관리."""

import logging

from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """수집기 ORM 모델(query history 등)의 공통 선언 베이스."""


_engine = None
_SessionLocal = None


def get_or_create(session, model, defaults=None, **filters):
    """``filters`` 로 조회하고 없으면 생성한다 (멱등 insert).

    UNIQUE 제약 충돌(동시 삽입/재전송)은 savepoint 롤백 후 기존 행을 재조회해
    흡수하므로, 같은 키의 이벤트가 다시 들어와도 중복 행이 쌓이지 않는다.

    Returns:
        (instance, created): created 는 신규 생성 여부.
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
        logger.debug("get_or_create UNIQUE 충돌 흡수 — 기존 행 재조회: model=%s", model.__name__)
        # with 블록이 savepoint 를 이미 롤백했다 — 동시 삽입된 기존 행을 재조회
        return session.query(model).filter_by(**filters).first(), False


def init_db(settings) -> None:
    """DB 엔진과 세션 팩토리를 초기화한다(모듈 전역 ``_engine``/``_SessionLocal`` 설정).

    스키마(collector/lineage 테이블 포함)는 SQL DDL(``argus-catalog-*.sql``)이
    전담한다. 이 함수는 더 이상 테이블을 생성하지 않으며, 엔진/세션만 구성한다.

    Args:
        settings: ``database_url``·``db_type``·``db_pool_*``·``db_echo`` 등을 가진 Settings.
    """
    global _engine, _SessionLocal

    # ORM 매퍼 등록용 import (스키마 생성용 아님 — 생성은 SQL DDL 전담)
    import sync.datasources.hive.models  # noqa: F401
    import sync.datasources.impala.models  # noqa: F401
    import sync.datasources.trino.models  # noqa: F401
    import sync.datasources.starrocks.models  # noqa: F401

    engine_kwargs = {"echo": settings.db_echo}
    if settings.db_type in ("postgresql", "mariadb", "mysql"):
        engine_kwargs["pool_size"] = settings.db_pool_size
        engine_kwargs["max_overflow"] = settings.db_pool_max_overflow
        engine_kwargs["pool_recycle"] = settings.db_pool_recycle

    _engine = create_engine(settings.database_url, **engine_kwargs)
    _SessionLocal = sessionmaker(bind=_engine)

    logger.info("Database initialized: %s@%s:%s/%s",
                settings.db_username, settings.db_host, settings.db_port, settings.db_name)


def get_session() -> Session:
    """새 DB 세션을 만든다. 호출부가 닫아야 한다.

    Raises:
        RuntimeError: ``init_db()`` 이전에 호출된 경우.
    """
    if _SessionLocal is None:
        raise RuntimeError("Database not initialized. Call init_db() first.")
    return _SessionLocal()
