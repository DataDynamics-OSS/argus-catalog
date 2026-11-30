# SPDX-License-Identifier: Apache-2.0
"""백그라운드 작업의 중복 실행 방지 잠금.

백엔드 프로세스가 여럿이면(``server.workers`` > 1, 여러 인스턴스, API 와 worker 를 함께 띄운 경우) 같은 주기 작업이
프로세스마다 돈다. 회차마다 이 잠금을 잡은 프로세스 하나만 실행하고 나머지는 그 회차를 건너뛴다.

- PostgreSQL: ``pg_try_advisory_lock`` (작업 이름의 CRC32 를 키로)
- MariaDB/MySQL: ``GET_LOCK(name, 0)``
- 그 밖(SQLite 등 단일 프로세스 DB): 늘 잡힌 것으로 본다

잠금은 전용 연결에 건 세션 잠금이라, 프로세스가 죽어 연결이 끊기면 DB 가 풀어 준다.
``app.access.expiry`` · ``app.catalog.ai_ready_alerts`` 의 잠금과 같은 방식이다.
"""

import contextlib
import logging
import zlib

from sqlalchemy import text

logger = logging.getLogger(__name__)

# PostgreSQL advisory lock 키 공간을 다른 잠금(ACCS·ARDY 등 4바이트 상수)과 나누려는 상위 비트
_PG_KEY_BASE = 0x4A0B << 32


def _pg_key(name: str) -> int:
    return _PG_KEY_BASE | zlib.crc32(name.encode("utf-8"))


@contextlib.asynccontextmanager
async def job_lock(name: str, engine=None, *, wait: bool = False):
    """``name`` 작업 잠금을 시도한다. 잡았으면 True, 다른 프로세스가 잡고 있으면 False 를 yield 한다.

    ``wait`` 면 잡힐 때까지 기다린다(MariaDB 는 최대 5분) — 기동 시드처럼 건너뛰면 안 되고 차례로 해야 하는 일.
    """
    if engine is None:
        from app.core import database

        engine = database.engine
    dialect = engine.dialect.name
    if dialect not in ("postgresql", "mysql", "mariadb"):
        yield True
        return
    lock_name = f"argus_job_{name}"
    async with engine.connect() as conn:
        if dialect == "postgresql":
            if wait:
                await conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _pg_key(name)})
                got = True
            else:
                got = bool(await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": _pg_key(name)}))
        else:
            got = (await conn.scalar(text("SELECT GET_LOCK(:n, :t)"), {"n": lock_name, "t": 300 if wait else 0})) == 1
        # 잠금 확인 쿼리가 연 트랜잭션을 닫아 둔다 — 작업 동안 이 연결이 idle in transaction 으로 남지 않게
        await conn.commit()
        if not got:
            logger.debug("작업 잠금을 다른 프로세스가 잡고 있어 이번 회차를 건너뜀: %s", name)
        try:
            yield got
        finally:
            if got:
                try:
                    if dialect == "postgresql":
                        await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _pg_key(name)})
                    else:
                        await conn.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": lock_name})
                    await conn.commit()
                except Exception as e:  # noqa: BLE001 — 연결을 닫으면 어차피 풀린다
                    logger.warning("작업 잠금 해제 실패: %s: %s", name, e)


async def run_locked(name: str, func, *args, **kwargs):
    """잠금을 잡으면 ``await func(*args, **kwargs)`` 결과를, 못 잡으면 None 을 돌려준다."""
    async with job_lock(name) as got:
        if not got:
            return None
        return await func(*args, **kwargs)
