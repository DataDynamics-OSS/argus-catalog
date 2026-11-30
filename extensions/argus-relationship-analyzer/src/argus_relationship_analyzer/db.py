# SPDX-License-Identifier: Apache-2.0
"""analyzer 전용 DB 세션 — query_history(읽기) + observations/relationship(쓰기).

ensure_db 는 멱등(여러 번 호출돼도 1회만 엔진 생성). CLI·임베드 호출 모두 안전.
"""

from __future__ import annotations

import logging

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

logger = logging.getLogger(__name__)

_engine = None
_Session: sessionmaker | None = None


def ensure_db(settings) -> None:
    """엔진·세션 팩토리를 프로세스당 1회 만든다(이미 있으면 그대로 — 이후 settings 는 무시).

    sqlite URL 이면 pool_size/max_overflow 를 넘기지 않는다 — 인메모리 sqlite(``sqlite://``)의
    풀(StaticPool/SingletonThreadPool)은 이 인자를 받지 않아 TypeError 가 난다.
    """
    global _engine, _Session
    if _Session is not None:
        return
    url = str(settings.database_url)
    pool_kwargs = {} if url.startswith("sqlite") else {"pool_size": 5, "max_overflow": 5}
    _engine = create_engine(url, pool_pre_ping=True, **pool_kwargs)
    _Session = sessionmaker(bind=_engine, expire_on_commit=False)
    # URL 에 비밀번호가 있으므로 드라이버 이름만 남긴다
    logger.info("relationship analyzer DB 엔진 생성: dialect=%s", _engine.dialect.name)


def get_session() -> Session:
    """새 세션 — 닫기는 호출자 책임. ensure_db() 전이면 RuntimeError."""
    if _Session is None:
        raise RuntimeError("DB not initialized — call ensure_db(settings) first.")
    return _Session()
