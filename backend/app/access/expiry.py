# SPDX-License-Identifier: Apache-2.0
"""이용 권한 만료 점검 루프(TODO-083 1-b) — 1시간마다 만료 처리와 만료 예정(D-7 · D-1) 알림.

설계 §9 는 Temporal Schedule 이었으나, Temporal 없이도 만료가 돌도록 다른 주기 점검(AI-Ready 알림 등)과 같은
백엔드 루프로 했다. 백엔드 프로세스가 여럿이면 DB 잠금을 잡은 하나만 돈다. 같은 날 여러 번 돌아도 알림은 한 번
(``DatasetGrant.expiry_notice``).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from sqlalchemy import text

from app.access import service
from app.access.policy import load_policy

logger = logging.getLogger(__name__)

CHECK_SECONDS = 3600
FIRST_CHECK_DELAY = 180
LOCK_KEY = 0x41434353            # PostgreSQL advisory lock 키('ACCS')
LOCK_NAME = "argus_access_expiry"  # MariaDB GET_LOCK 이름


@contextlib.asynccontextmanager
async def _run_lock(engine):
    """이 프로세스가 잠금을 잡았으면 True — SQLite 등 단일 프로세스 DB 는 늘 True(``ai_ready_alerts`` 와 같은 방식)."""
    dialect = engine.dialect.name
    if dialect not in ("postgresql", "mysql", "mariadb"):
        yield True
        return
    async with engine.connect() as conn:
        if dialect == "postgresql":
            got = bool(await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}))
        else:
            got = (await conn.scalar(text("SELECT GET_LOCK(:n, 0)"), {"n": LOCK_NAME})) == 1
        try:
            yield got
        finally:
            if got:
                try:
                    if dialect == "postgresql":
                        await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
                    else:
                        await conn.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": LOCK_NAME})
                except Exception as e:  # noqa: BLE001 — 연결을 닫으면 어차피 풀린다
                    logger.warning("이용 권한 만료 점검 잠금 해제 실패: %s", e)


async def run_once(engine=None, session_factory=None) -> dict[str, int] | None:
    """잠금을 잡고 한 회차. 다른 프로세스가 돌고 있으면 None."""
    if engine is None or session_factory is None:
        from app.core.database import async_session
        from app.core.database import engine as default_engine

        engine = engine or default_engine
        session_factory = session_factory or async_session
    async with _run_lock(engine) as got:
        if not got:
            return None
        async with session_factory() as session:
            result = await service.expire_and_notify(session, await load_policy(session))
            await session.commit()
    if result["expired"]:
        from app.audit.service import record

        await record(None, "system", "access", "ACCESS_GRANT_EXPIRE", summary=f"이용 권한 {result['expired']}건 만료",
                     detail=result)
    if any(result.values()):
        logger.info("이용 권한 만료 점검: %s", result)
    return result


async def expiry_loop() -> None:
    """lifespan 에서 기동."""
    logger.info("이용 권한 만료 점검 루프 시작 (간격 %ds)", CHECK_SECONDS)
    await asyncio.sleep(FIRST_CHECK_DELAY)
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            logger.info("이용 권한 만료 점검 루프 중지됨")
            raise
        except Exception as e:  # noqa: BLE001 — 루프 보호(표가 아직 없는 설치 등)
            logger.warning("이용 권한 만료 점검 실패: %s", e)
        await asyncio.sleep(CHECK_SECONDS)
