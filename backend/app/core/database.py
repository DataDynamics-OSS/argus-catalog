# SPDX-License-Identifier: Apache-2.0
"""데이터베이스 연결 및 세션 관리.

SQLAlchemy 비동기 엔진을 통해 PostgreSQL 과 MariaDB/MySQL 을 지원한다.
"""

import logging

from sqlalchemy import BigInteger, Integer, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """모든 ORM 모델의 공통 선언 베이스."""
    pass


# 계속 쌓이는 기록 표(호출 원장·훅 이벤트·MCP 감사)의 PK 타입 — 32비트 번호는 초당 수백 건이면 몇 달 만에 바닥난다
# (DEF-AGT-005). SQLite(테스트)는 INTEGER PRIMARY KEY 여야 자동 증가하므로 그쪽만 Integer.
BIG_ID = BigInteger().with_variant(Integer, "sqlite")


def _build_database_url() -> str:
    """설정으로 SQLAlchemy 비동기 DB URL 을 만든다(비밀번호 포함 — 로그에 그대로 남기지 말 것).

    Raises:
        ValueError: db_type 이 postgresql / mariadb / mysql 이 아닐 때.
    """
    db_type = settings.db_type.lower()
    host = settings.db_host
    port = settings.db_port
    name = settings.db_name
    user = settings.db_username
    password = settings.db_password

    if db_type == "postgresql":
        return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{name}"
    elif db_type in ("mariadb", "mysql"):
        return f"mysql+aiomysql://{user}:{password}@{host}:{port}/{name}?charset=utf8mb4"
    else:
        raise ValueError(f"Unsupported database type: {db_type}. Use 'postgresql' or 'mariadb'.")


def _create_engine():
    """현재 ``settings`` 로 비동기 엔진을 만든다(연결은 첫 사용 때 맺는다)."""
    return create_async_engine(
        _build_database_url(),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_pool_max_overflow,
        pool_timeout=settings.db_pool_timeout,
        pool_recycle=settings.db_pool_recycle,
        echo=settings.db_echo,
    )


engine = _create_engine()

async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def rebuild_engine() -> None:
    """설정을 다시 읽은 뒤(``init_settings``) 엔진을 새 설정으로 다시 만든다.

    엔진은 모듈을 import 할 때 기본 설정 위치로 만들어지므로, ``--config-yaml``·``--config-properties`` 로
    넘긴 DB 접속 정보는 여기서 반영된다. ``async_session`` 은 같은 객체를 유지한 채 새 엔진에 다시 묶으므로
    ``from app.core.database import async_session`` 으로 미리 가져간 참조에도 반영된다. 옛 엔진은 아직 연결을
    맺지 않았으므로(기동 전) 버리기만 한다.
    """
    global engine
    engine = _create_engine()
    async_session.configure(bind=engine)
    logger.debug("DB 엔진을 새 설정으로 다시 만듦: pool=%d+%d", settings.db_pool_size, settings.db_pool_max_overflow)


async def get_session() -> AsyncSession:
    """FastAPI 의존성: 요청 단위 비동기 세션을 열고 응답 후 닫는다(커밋은 핸들러 책임)."""
    async with async_session() as session:
        yield session


async def init_database() -> None:
    """기동 시 DB 연결을 확인한다(``SELECT 1``). 로그의 URL 은 비밀번호를 마스킹한다."""
    db_url = _build_database_url()
    masked = db_url
    if settings.db_password:
        masked = db_url.replace(f":{settings.db_password}@", ":****@")
    logger.info("데이터베이스 연결: %s", masked)

    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    logger.info("데이터베이스 연결 확인 완료")


async def migrate_platform_to_datasource() -> None:
    """레거시 platform→datasource 마이그레이션 훅 (현재 no-op).

    스키마 생성·변경은 SQL DDL(``packaging/config/argus-catalog-*.sql``)이 전담한다.
    런타임에서 스키마를 건드리던 로직은 제거했으며, 향후 스키마 관련 후처리가
    필요해지면 이 자리에 추가한다. 기동 시퀀스(``app/main.py``)는 이 훅을 그대로 호출한다.
    """
    return


async def reconcile_schema() -> None:
    """스키마 보정 훅 (현재 no-op).

    ``create_all`` 이 메우지 못하던 컬럼/제약 보정을 런타임에 수행하던 함수였으나,
    스키마 일원화 정책에 따라 비웠다. 스키마는 SQL DDL 에서만 관리한다.
    향후 버전업으로 스키마 후처리가 필요하면 이 자리에 idempotent 하게 추가한다.
    """
    return


async def close_database() -> None:
    """종료 시 엔진 연결 풀을 정리한다."""
    await engine.dispose()
    logger.info("데이터베이스 연결 풀 종료")
