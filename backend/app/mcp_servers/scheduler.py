# SPDX-License-Identifier: Apache-2.0
"""MCP 배포 주기 작업 스케줄러 (Phase 2).

배포마다 ``collect_interval_minutes`` (0/NULL = 주기 수집 끔) 가 지나면 수집하고,
주기 수집을 켠 배포는 매 tick 헬스 체크도 한다(연속 실패 → ``unhealthy`` finding).
하루 한 번 감사 이벤트 보존 기간 정리 · 실행 이력 정리 · finding 전체 재계산(감사 위반 7일 창 만료 반영)을 한다.

- tick: 5분 (TICK_SECONDS) — 실행은 최대 그만큼 늦을 수 있다.
- ``ARGUS_MCP_SCHEDULER=off`` 로 끌 수 있다.
- 배포 단위로 세션·예외를 격리한다. 수집·헬스 체크는 최대 ``CONCURRENCY`` 개를 함께 돌리고, 배포 하나에
  ``DEPLOYMENT_TIMEOUT`` 초 상한을 둔다(DEF-MCP-005 — 장애 배포가 많아도 한 바퀴가 길어지지 않게).
- 일일 작업의 finding 재계산은 배포의 ``findings_evaluated_at`` 으로 하루 한 번만 한다 — 재기동해도 다시 하지 않는다.
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

logger = logging.getLogger(__name__)

TICK_SECONDS = 300
DAILY = timedelta(days=1)
# 수집·헬스 체크 동시 실행 수, 배포 하나(수집 + 실패 시 헬스 체크)의 전체 시간 상한(초)
CONCURRENCY = 8
DEPLOYMENT_TIMEOUT = 60.0
# 실행 이력(catalog_mcp_sync_log) 보존 기간
SYNC_LOG_RETENTION_DAYS = 30
# 보존 정리 한 묶음(묶음마다 커밋)
PURGE_BATCH = 5000
# 마지막 일일 작업 시각(프로세스 메모리). 재기동하면 첫 tick 에 다시 돌지만 보존 정리는 지울 것이 없으면 쿼리 몇 개로
# 끝나고, finding 재계산은 배포의 findings_evaluated_at 이 하루 안이면 건너뛴다.
_last_daily: datetime | None = None


def enabled() -> bool:
    """``ARGUS_MCP_SCHEDULER`` 가 off/false/0 이 아니면 스케줄러 사용(기본 on)."""
    return os.environ.get("ARGUS_MCP_SCHEDULER", "on").lower() not in ("off", "false", "0")


def _aware(dt: datetime | None) -> datetime | None:
    """시간대 없는 datetime 을 UTC 로 간주해 aware 로 맞춘다."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def _due() -> tuple[list[str], list[str]]:
    """(수집 대상, 헬스 체크 대상) 배포 이름.

    주기 수집이 켜진(>0) blocked/retired 아닌 배포 중 stdio·접속 정보 없는 것은 제외한다.
    수집 주기가 지났으면 수집 대상, 아니면 MCP endpoint 가 있을 때만 헬스 체크 대상.
    """
    from app.core.database import async_session
    from app.mcp_servers.models import McpDeployment

    now = datetime.now(timezone.utc)
    collect, health = [], []
    async with async_session() as session:
        rows = (await session.execute(
            select(McpDeployment.name, McpDeployment.collect_interval_minutes, McpDeployment.last_observed_at,
                   McpDeployment.transport, McpDeployment.endpoint, McpDeployment.rest_api_base)
            .where(McpDeployment.status.not_in(("retired", "blocked")),
                   McpDeployment.collect_interval_minutes > 0)
        )).all()
    for name, interval, last, transport, endpoint, rest in rows:
        if transport == "stdio" or not (endpoint or rest):
            continue
        last = _aware(last)
        if last is None or now - last >= timedelta(minutes=interval):
            collect.append(name)
        elif endpoint:
            health.append(name)
    logger.debug("MCP 스케줄러 대상 산출: candidates=%d collect=%d health=%d", len(rows), len(collect), len(health))
    return collect, health


async def run_collect(name: str) -> None:
    """배포 한 건 주기 수집(전용 세션·예외 격리). 수집이 실패하면 헬스 체크도 돌려 실패 횟수에 반영한다."""
    from app.core.database import async_session
    from app.mcp_servers.schemas import CollectRequest
    from app.mcp_servers.service import collect_deployment

    async with async_session() as session:
        try:
            r = await collect_deployment(session, name, CollectRequest(), by="scheduler")
            if r and not r.ok:
                # 수집 실패도 헬스 실패로 센다
                logger.debug("MCP 주기 수집 결과 실패 — 헬스 체크로 확인: deployment=%s message=%s", name, r.message)
                await run_health(name)
        except Exception as e:  # noqa: BLE001 — 격리
            await session.rollback()
            logger.warning("MCP 주기 수집 실패: %s, %s", name, e)


async def run_health(name: str) -> None:
    """배포 한 건 주기 헬스 체크(전용 세션·예외 격리). 결과 요약은 만들지 않는다(DEF-MCP-005)."""
    from app.core.database import async_session
    from app.mcp_servers.service import health_check

    async with async_session() as session:
        try:
            await health_check(session, name, by="scheduler", summary=False)
        except Exception as e:  # noqa: BLE001
            await session.rollback()
            logger.warning("MCP 주기 헬스 체크 실패: %s, %s", name, e)


async def run_daily() -> dict:
    """감사 이벤트 보존 정리 · 실행 이력 정리 · finding 전체 재계산(retired 제외, 배포 단위로 커밋·롤백).

    - 보존 정리는 ``PURGE_BATCH`` 건씩 나눠 지우고 묶음마다 커밋한다(DEF-MCP-004).
    - 재계산은 ``findings_evaluated_at`` 이 하루 안인 배포는 건너뛴다(수집·정책 저장 때 이미 했거나, 재기동 직후).
    반환: ``{"evaluated": 재계산한 배포 수, "purged": 삭제한 감사 이벤트 수, "sync_log_purged": 삭제한 실행 이력 수}``.
    """
    logger.info("MCP 일일 작업 시작")
    from app.core.database import async_session
    from app.mcp_servers.audit import purge_expired
    from app.mcp_servers.models import McpDeployment
    from app.mcp_servers.policy import evaluate_findings
    from app.mcp_servers.service import purge_sync_log

    purged = evaluated = sync_purged = 0
    now = datetime.now(timezone.utc)
    async with async_session() as session:
        deps = (await session.execute(
            select(McpDeployment.id, McpDeployment.name, McpDeployment.audit_retention_days,
                   McpDeployment.findings_evaluated_at)
            .where(McpDeployment.status != "retired")
        )).all()
    for dep_id, name, retention, evaluated_at in deps:
        async with async_session() as session:
            try:
                purged += await purge_expired(session, dep_id, now - timedelta(days=retention or 180),
                                              batch=PURGE_BATCH)
                last = _aware(evaluated_at)
                if last is None or now - last >= DAILY - timedelta(minutes=10):
                    dep = await session.get(McpDeployment, dep_id)
                    await evaluate_findings(session, dep)
                    await session.commit()
                    evaluated += 1
            except Exception as e:  # noqa: BLE001
                await session.rollback()
                logger.warning("MCP 일일 작업 실패: %s, %s", name, e)
    async with async_session() as session:
        try:
            sync_purged = await purge_sync_log(session, now - timedelta(days=SYNC_LOG_RETENTION_DAYS),
                                               batch=PURGE_BATCH)
        except Exception as e:  # noqa: BLE001
            await session.rollback()
            logger.warning("MCP 실행 이력 정리 실패: %s", e)
    logger.info("MCP 일일 작업: 배포 %d개 finding 재계산, 감사 이벤트 %d건 · 실행 이력 %d건 정리",
                evaluated, purged, sync_purged)
    return {"evaluated": evaluated, "purged": purged, "sync_log_purged": sync_purged}


async def run_enforce_check() -> int:
    """enforce 배포의 정책 번들 적용 상태(policy_not_applied)만 재계산 — pull 이 멈춘 것은 시간이 지나야 드러난다.

    전체 finding 재계산은 하지 않는다(DEF-MCP-003). ETag 는 번들 캐시로 얻는다.
    """
    from app.core.database import async_session
    from app.mcp_servers.models import McpDeployment
    from app.mcp_servers.policy import evaluate_policy_applied

    n = 0
    async with async_session() as session:
        deps = (await session.execute(
            select(McpDeployment).where(McpDeployment.policy_mode == "enforce", McpDeployment.status != "retired")
        )).scalars().all()
        for dep in deps:
            try:
                await evaluate_policy_applied(session, dep)
                await session.commit()
                n += 1
            except Exception as e:  # noqa: BLE001
                await session.rollback()
                logger.warning("MCP enforce 상태 점검 실패: %s, %s", dep.name, e)
    logger.debug("MCP enforce 상태 점검 완료: deployments=%d evaluated=%d", len(deps), n)
    return n


async def _bounded(sem: asyncio.Semaphore, kind: str, name: str, func) -> None:
    """동시 실행 수 제한 + 배포 하나의 전체 시간 상한. 시간이 넘으면 취소하고 경고만 남긴다."""
    async with sem:
        try:
            async with asyncio.timeout(DEPLOYMENT_TIMEOUT):
                await func(name)
        except TimeoutError:
            logger.warning("MCP 주기 %s 시간 초과(%ss) — 취소: %s", kind, DEPLOYMENT_TIMEOUT, name)
        except Exception as e:  # noqa: BLE001 — run_collect/run_health 가 격리하지만 방어
            logger.warning("MCP 주기 %s 실패: %s, %s", kind, name, e)


async def tick() -> None:
    """한 주기 작업 — 수집·헬스 체크(제한된 병렬), enforce 점검, 하루 한 번 일일 작업."""
    global _last_daily
    collect, health = await _due()
    if collect:
        logger.info("MCP 스케줄러: 주기 수집 %d건", len(collect))
    if health:
        logger.debug("MCP 스케줄러: 헬스 체크 %d건", len(health))
    sem = asyncio.Semaphore(CONCURRENCY)
    await asyncio.gather(
        *(_bounded(sem, "수집", name, run_collect) for name in collect),
        *(_bounded(sem, "헬스 체크", name, run_health) for name in health),
    )
    await run_enforce_check()
    now = datetime.now(timezone.utc)
    if _last_daily is None or now - _last_daily >= DAILY:
        _last_daily = now
        await run_daily()


async def mcp_scheduler_loop() -> None:
    """lifespan 에서 기동되는 메인 루프."""
    from app.core.job_lock import run_locked

    logger.info("MCP 스케줄러 시작 (tick=%ds)", TICK_SECONDS)
    # 기동 직후 한꺼번에 몰리지 않도록 60초 쉬고 시작
    await asyncio.sleep(60)
    while True:
        try:
            # 프로세스가 여럿이면 잠금을 잡은 하나만 이 회차를 돈다(수집·헬스 체크·정리를 두 번 하지 않게)
            await run_locked("mcp_scheduler", tick)
        except asyncio.CancelledError:
            logger.info("MCP 스케줄러 중지됨")
            raise
        except Exception as e:  # noqa: BLE001 — 루프 보호
            logger.warning("MCP 스케줄러 tick 실패: %s", e)
        await asyncio.sleep(TICK_SECONDS)
