# SPDX-License-Identifier: Apache-2.0
"""에이전트 호출 미터링 — 수집은 더하기만, 집계는 일 단위 누적 표에서.

예전에는 호출 기록 한 건을 받을 때마다 그 에이전트의 원장 전체를 읽어 p50/p95·오류율·평균 토큰을 다시 계산했다.
원장이 쌓일수록 수집이 느려지고(100만 건에서 건당 3~4초), 정렬·합산이 이벤트 루프를 막아 정책 조회까지 멈췄다.

지금 구조
- 수집(``record_invocation``): 원장 INSERT + 일 단위 누적 행(``catalog_ai_agent_invocation_daily``)과
  지연 히스토그램 행(``catalog_ai_agent_invocation_latency``)에 더하기(UPSERT). 원장 크기와 무관하다.
- 미터링 조회(``metering_for_agent``): 누적 표에서 바로 계산 — 수집 직후에도 정확하다(p50/p95 만 근사).
- 에이전트 관측 캐시 컬럼(usage_count·latency_p50/p95·error_rate·avg_token_usage·reputation_score·last_invoked_at):
  백그라운드 작업(``metering_loop``)이 ``refresh_seconds`` 마다 바뀐 에이전트만 갱신한다. 그만큼 늦게 반영된다.
- 옛 원장 일괄 집계(``backfill_step``): 업그레이드 때 DDL 이 기록한 원장 위치까지 한 번 누적 표로 옮긴다.
- 보존 기간(``purge_expired_logs``): 에이전트의 ``log_retention_days``(없으면 설정 ``agents.log_retention_days``)가 지난
  원장 행을 지운다(누적 표는 남는다). 같은 회차에 집행 훅 이벤트도 같은 기준으로 지운다(``service.purge_expired_hook_events``).

관측 캐시 갱신은 ``updated_at`` 을 건드리지 않는다 — ``updated_at`` 은 정책 버전(``policy_version``)이라 호출 기록이
들어올 때마다 정책 버전·ETag 가 바뀌던 문제도 함께 없앴다.
"""

from __future__ import annotations

import asyncio
import bisect
import datetime as _dt
import logging
import math
import random
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import (
    AIAgent,
    AIAgentEval,
    AIAgentInvocationDaily,
    AIAgentInvocationLatency,
    AIAgentInvocationLog,
    AIAgentMeteringState,
)

logger = logging.getLogger(__name__)

# 평판 산출에 쓰는 "성공형" 평가 유형 (0~1 정규화 가정)
SUCCESS_EVAL_TYPES = ("accuracy", "task_success", "safety", "user_rating")

# 관측 캐시 컬럼만 바꾸는 UPDATE 표시 — 정책 세대(policy_cache)를 올리지 않는다
SKIP_POLICY_EPOCH = {"argus_skip_policy_epoch": True}

STATE_BACKFILL_UPTO = "backfill_upto"
STATE_BACKFILL_DONE = "backfill_done"
STATE_REFRESH_WATERMARK = "refresh_watermark"


def _latency_bounds() -> list[int]:
    """지연 구간 상한(ms, 포함) — 1ms 부터 약 10% 씩 늘려 1시간까지. 저장된 구간 번호가 이 표를 따르므로 바꾸지 않는다."""
    bounds: list[int] = []
    v = 1.0
    while v < 3_600_000:
        iv = int(math.ceil(v))
        if not bounds or iv > bounds[-1]:
            bounds.append(iv)
        v *= 1.1
    bounds.append(3_600_000)
    return bounds


LATENCY_BOUNDS: list[int] = _latency_bounds()
# 마지막 상한을 넘는 지연은 이 구간(넘침)
OVERFLOW_BUCKET = len(LATENCY_BOUNDS)


def latency_bucket(ms: int) -> int:
    """지연(ms)이 들어갈 구간 번호."""
    if ms <= LATENCY_BOUNDS[0]:
        return 0
    return bisect.bisect_left(LATENCY_BOUNDS, ms)


def percentile_from_histogram(hist: dict[int, int], pct: float) -> int | None:
    """구간 히스토그램에서 백분위수를 근사한다(nearest-rank 순위를 구간 안에서 선형 보간). 비었으면 None."""
    n = sum(hist.values())
    if n <= 0:
        return None
    rank = max(1, min(n, round(pct / 100 * n + 0.5)))
    cum = 0
    for b in sorted(hist):
        c = hist[b]
        if c <= 0:
            continue
        if cum + c >= rank:
            if b >= OVERFLOW_BUCKET:
                return LATENCY_BOUNDS[-1]
            upper = LATENCY_BOUNDS[b]
            lower = LATENCY_BOUNDS[b - 1] if b > 0 else 0
            if upper - lower <= 1:
                return upper
            return int(round(lower + (upper - lower) * (rank - cum) / c))
        cum += c
    return LATENCY_BOUNDS[-1]


# ---------------------------------------------------------------------------
# UPSERT (PostgreSQL · SQLite: ON CONFLICT, MariaDB/MySQL: ON DUPLICATE KEY)
# ---------------------------------------------------------------------------


def _dialect(session: AsyncSession) -> str:
    bind = session.get_bind()
    return bind.dialect.name if bind is not None else ""


def _add_upsert(dialect: str, table, keys: list[str], add_cols: list[str], set_cols: list[str]):
    """``keys`` 가 같은 행이 있으면 ``add_cols`` 는 더하고 ``set_cols`` 는 새 값으로 바꾸는 INSERT 문(값은 실행 때 넘김)."""
    if dialect in ("mysql", "mariadb"):
        from sqlalchemy.dialects.mysql import insert as my_insert

        stmt = my_insert(table)
        values = {c: table.c[c] + stmt.inserted[c] for c in add_cols}
        values.update({c: stmt.inserted[c] for c in set_cols})
        return stmt.on_duplicate_key_update(values)
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as lite_insert

        stmt = lite_insert(table)
    else:
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        stmt = pg_insert(table)
    values = {c: table.c[c] + stmt.excluded[c] for c in add_cols}
    values.update({c: stmt.excluded[c] for c in set_cols})
    return stmt.on_conflict_do_update(index_elements=keys, set_=values)


_DAILY = AIAgentInvocationDaily.__table__
_LATENCY = AIAgentInvocationLatency.__table__
_DAILY_KEYS = ["agent_id", "day", "consumer", "shard"]
_DAILY_ADD = ["total_count", "success_count", "input_tokens", "output_tokens", "cost", "latency_count", "latency_sum"]
_DAILY_SET = ["last_invoked_at", "updated_at"]
_LATENCY_KEYS = ["agent_id", "day", "bucket", "shard"]
# 누적 행을 나누는 칸 수 — 같은 에이전트·소비자로 몰리는 동시 수집이 한 행 잠금에 줄 서지 않게 한다
SHARDS = 16


def _utc_day(ts: _dt.datetime) -> _dt.date:
    if ts.tzinfo is None:  # SQLite 는 시간대 없이 돌려준다 — 저장은 UTC
        return ts.date()
    return ts.astimezone(_dt.timezone.utc).date()


async def _apply_rollup(session: AsyncSession, daily_rows: list[dict], latency_rows: list[dict]) -> None:
    """누적 행에 더한다. 행 잠금은 커밋까지 쥐므로 호출한 쪽은 이 뒤에 다른 일 없이 바로 커밋한다."""
    dialect = _dialect(session)
    if latency_rows:
        await session.execute(_add_upsert(dialect, _LATENCY, _LATENCY_KEYS, ["count"], []), latency_rows)
    if daily_rows:
        await session.execute(_add_upsert(dialect, _DAILY, _DAILY_KEYS, _DAILY_ADD, _DAILY_SET), daily_rows)


# ---------------------------------------------------------------------------
# 수집
# ---------------------------------------------------------------------------


async def record_invocations(session: AsyncSession, agent_id: int, items: list) -> int:
    """호출 기록 여러 건을 원장에 넣고 누적 표에 더한다(커밋은 호출한 쪽). 넣은 건수를 돌려준다.

    ``items`` 는 ``AIAgentInvocationIngest`` 목록. 같은 (일, 소비자)·(일, 구간)은 미리 합쳐 한 번만 더한다.
    """
    if not items:
        return 0
    now = _dt.datetime.now(_dt.timezone.utc)
    day = now.date()
    shard = random.randrange(SHARDS)
    logs = []
    daily: dict[str, dict] = {}
    latency: dict[int, int] = defaultdict(int)
    for req in items:
        data = req.model_dump()
        logs.append({**data, "agent_id": agent_id, "invoked_at": now})
        consumer = (req.consumer or "")[:200]
        row = daily.get(consumer)
        if row is None:
            row = daily[consumer] = {
                "agent_id": agent_id, "day": day, "consumer": consumer, "shard": shard, "total_count": 0, "success_count": 0,
                "input_tokens": 0, "output_tokens": 0, "cost": 0.0, "latency_count": 0, "latency_sum": 0,
                "last_invoked_at": now, "updated_at": now,
            }
        row["total_count"] += 1
        row["success_count"] += 1 if req.status == "success" else 0
        row["input_tokens"] += req.input_tokens or 0
        row["output_tokens"] += req.output_tokens or 0
        row["cost"] += float(req.cost or 0)
        if req.latency_ms is not None:
            row["latency_count"] += 1
            row["latency_sum"] += req.latency_ms
            latency[latency_bucket(req.latency_ms)] += 1
    await session.execute(AIAgentInvocationLog.__table__.insert(), logs)
    await _apply_rollup(
        session,
        list(daily.values()),
        [{"agent_id": agent_id, "day": day, "bucket": b, "shard": shard, "count": c} for b, c in sorted(latency.items())],
    )
    return len(logs)


# ---------------------------------------------------------------------------
# 집계 조회
# ---------------------------------------------------------------------------


@dataclass
class AgentTotals:
    total: int = 0
    success: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0
    latency_count: int = 0
    latency_sum: int = 0
    last_invoked_at: _dt.datetime | None = None
    histogram: dict[int, int] = field(default_factory=dict)

    @property
    def errors(self) -> int:
        return self.total - self.success


async def totals_for_agents(session: AsyncSession, agent_ids: list[int]) -> dict[int, AgentTotals]:
    """에이전트별 전체 기간 누적(누적 표 기준)."""
    out: dict[int, AgentTotals] = {}
    if not agent_ids:
        return out
    d = AIAgentInvocationDaily
    rows = (await session.execute(
        select(
            d.agent_id, func.sum(d.total_count), func.sum(d.success_count), func.sum(d.input_tokens),
            func.sum(d.output_tokens), func.sum(d.cost), func.sum(d.latency_count), func.sum(d.latency_sum),
            func.max(d.last_invoked_at),
        ).where(d.agent_id.in_(agent_ids)).group_by(d.agent_id)
    )).all()
    for aid, total, success, it, ot, cost, lc, ls, last in rows:
        out[aid] = AgentTotals(
            total=int(total or 0), success=int(success or 0), input_tokens=int(it or 0), output_tokens=int(ot or 0),
            cost=float(cost or 0), latency_count=int(lc or 0), latency_sum=int(ls or 0), last_invoked_at=last,
        )
    lat = AIAgentInvocationLatency
    for aid, bucket, count in (await session.execute(
        select(lat.agent_id, lat.bucket, func.sum(lat.count))
        .where(lat.agent_id.in_(agent_ids)).group_by(lat.agent_id, lat.bucket)
    )).all():
        out.setdefault(aid, AgentTotals()).histogram[int(bucket)] = int(count or 0)
    return out


async def eval_averages(session: AsyncSession, agent_ids: list[int]) -> dict[int, float]:
    """에이전트별 성공형 평가 점수 평균(0~1)."""
    if not agent_ids:
        return {}
    rows = (await session.execute(
        select(AIAgentEval.agent_id, func.avg(AIAgentEval.metric_value))
        .where(AIAgentEval.agent_id.in_(agent_ids), AIAgentEval.eval_type.in_(SUCCESS_EVAL_TYPES))
        .group_by(AIAgentEval.agent_id)
    )).all()
    return {aid: float(v) for aid, v in rows if v is not None}


def reputation(totals: AgentTotals | None, eval_avg: float | None) -> float | None:
    """reputation = (0.5 * success_rate + 0.5 * eval_avg) * 100 — 한쪽 신호만 있으면 그 신호만."""
    success_rate = (totals.success / totals.total) if totals and totals.total else None
    signals = [s for s in (success_rate, eval_avg) if s is not None]
    return round(sum(signals) / len(signals) * 100, 2) if signals else None


async def daily_and_consumers(session: AsyncSession, agent_id: int) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    """(일별 호출 수, 소비자별 호출 수 — 많은 순)."""
    d = AIAgentInvocationDaily
    daily = (await session.execute(
        select(d.day, func.sum(d.total_count)).where(d.agent_id == agent_id).group_by(d.day).order_by(d.day)
    )).all()
    consumers = (await session.execute(
        select(d.consumer, func.sum(d.total_count))
        .where(d.agent_id == agent_id, d.consumer != "").group_by(d.consumer)
    )).all()
    by_consumer = sorted(((c, int(n or 0)) for c, n in consumers), key=lambda x: x[1], reverse=True)
    return [(str(day), int(n or 0)) for day, n in daily], by_consumer


# ---------------------------------------------------------------------------
# 관측 캐시 컬럼 갱신
# ---------------------------------------------------------------------------


def _observed_values(totals: AgentTotals | None, eval_avg: float | None) -> dict:
    t = totals or AgentTotals()
    values = {
        "usage_count": t.total,
        "latency_p50": percentile_from_histogram(t.histogram, 50),
        "latency_p95": percentile_from_histogram(t.histogram, 95),
        "error_rate": round(t.errors / t.total, 4) if t.total else None,
        "avg_token_usage": int((t.input_tokens + t.output_tokens) / t.total) if t.total else None,
    }
    if t.last_invoked_at is not None:
        values["last_invoked_at"] = t.last_invoked_at
    rep = reputation(totals, eval_avg)
    if rep is not None:
        values["reputation_score"] = rep
    return values


async def refresh_observed(session: AsyncSession, agent_ids: list[int]) -> int:
    """에이전트 관측 캐시 컬럼을 누적 표·평가로 다시 계산한다(커밋은 호출한 쪽). 갱신한 에이전트 수.

    ``updated_at``(= 정책 버전)은 그대로 둔다.
    """
    agent_ids = sorted(set(agent_ids))
    done = 0
    for i in range(0, len(agent_ids), 500):
        chunk = agent_ids[i:i + 500]
        totals = await totals_for_agents(session, chunk)
        evals = await eval_averages(session, chunk)
        for aid in chunk:
            values = _observed_values(totals.get(aid), evals.get(aid))
            await session.execute(
                update(AIAgent).where(AIAgent.id == aid).values(**values, updated_at=AIAgent.updated_at)
                .execution_options(**SKIP_POLICY_EPOCH, synchronize_session=False)
            )
            done += 1
    return done


async def _get_state(session: AsyncSession, name: str) -> int | None:
    return await session.scalar(select(AIAgentMeteringState.value).where(AIAgentMeteringState.name == name))


async def _set_state(session: AsyncSession, name: str, value: int) -> None:
    now = _dt.datetime.now(_dt.timezone.utc)
    res = await session.execute(
        update(AIAgentMeteringState).where(AIAgentMeteringState.name == name).values(value=value, updated_at=now)
    )
    if not res.rowcount:
        session.add(AIAgentMeteringState(name=name, value=value, updated_at=now))


async def refresh_changed(session: AsyncSession, *, lag_seconds: int = 60) -> int:
    """지난 갱신 뒤 누적 표가 바뀐 에이전트의 관측 캐시를 갱신하고 커밋한다. 갱신한 에이전트 수.

    기준 시각을 ``lag_seconds`` 앞으로 남겨 두어, 갱신하는 동안 커밋된 수집분도 다음 회차에 다시 본다(같은 값을 다시
    계산할 뿐이라 안전하다).
    """
    started = _dt.datetime.now(_dt.timezone.utc)
    mark = await _get_state(session, STATE_REFRESH_WATERMARK)
    since = _dt.datetime.fromtimestamp(mark, _dt.timezone.utc) if mark else None
    q = select(AIAgentInvocationDaily.agent_id).distinct()
    if since is not None:
        q = q.where(AIAgentInvocationDaily.updated_at >= since)
    agent_ids = list((await session.execute(q)).scalars().all())
    n = await refresh_observed(session, agent_ids) if agent_ids else 0
    await _set_state(session, STATE_REFRESH_WATERMARK, int(started.timestamp()) - lag_seconds)
    await session.commit()
    if n:
        logger.debug("에이전트 관측 캐시 갱신: %d개", n)
    return n


# ---------------------------------------------------------------------------
# 옛 원장 일괄 집계 · 보존 기간 정리
# ---------------------------------------------------------------------------


async def backfill_step(session: AsyncSession, batch: int = 20000) -> bool:
    """업그레이드 전에 쌓인 원장을 ``batch`` 건씩 누적 표로 옮긴다(한 번 호출에 한 묶음, 커밋 포함).

    DDL 이 처음 적용될 때 ``backfill_upto`` 에 원장의 마지막 id 를 남긴다. 그 뒤로 들어온 기록은 수집 때 이미
    누적되었으므로 그 id 까지만 옮긴다. 진행 위치(``backfill_done``)를 같은 트랜잭션에서 올려 중단돼도 이어서 한다.
    남은 것이 있으면 True.
    """
    upto = await _get_state(session, STATE_BACKFILL_UPTO)
    if not upto:
        return False
    done = await _get_state(session, STATE_BACKFILL_DONE) or 0
    if done >= upto:
        return False
    end = min(done + batch, upto)
    log = AIAgentInvocationLog
    rows = (await session.execute(
        select(log.agent_id, log.invoked_at, log.consumer, log.status, log.latency_ms, log.input_tokens,
               log.output_tokens, log.cost)
        .where(log.id > done, log.id <= end)
    )).all()
    daily: dict[tuple, dict] = {}
    latency: dict[tuple, int] = defaultdict(int)
    for agent_id, invoked_at, consumer, status, lat, it, ot, cost in rows:
        ts = invoked_at or _dt.datetime.now(_dt.timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=_dt.timezone.utc)
        day = _utc_day(ts)
        key = (agent_id, day, (consumer or "")[:200])
        row = daily.get(key)
        if row is None:
            row = daily[key] = {
                "agent_id": agent_id, "day": day, "consumer": key[2], "shard": 0, "total_count": 0, "success_count": 0,
                "input_tokens": 0, "output_tokens": 0, "cost": 0.0, "latency_count": 0, "latency_sum": 0,
                "last_invoked_at": ts, "updated_at": _dt.datetime.now(_dt.timezone.utc),
            }
        row["total_count"] += 1
        row["success_count"] += 1 if status == "success" else 0
        row["input_tokens"] += it or 0
        row["output_tokens"] += ot or 0
        row["cost"] += float(cost or 0)
        if lat is not None:
            row["latency_count"] += 1
            row["latency_sum"] += lat
            latency[(agent_id, day, latency_bucket(lat))] += 1
        if ts > row["last_invoked_at"]:
            row["last_invoked_at"] = ts
    # 같은 날 이미 수집분이 있으면 last_invoked_at 이 옛 값으로 덮인다 — 관측 캐시는 max 로 읽고, 같은 날 수집이
    # 이어지면 다시 최신으로 바뀐다. 업그레이드 당일 한 번뿐이라 감수한다.
    await _apply_rollup(
        session, list(daily.values()),
        [{"agent_id": a, "day": d, "bucket": b, "shard": 0, "count": c} for (a, d, b), c in sorted(latency.items())],
    )
    await _set_state(session, STATE_BACKFILL_DONE, end)
    await session.commit()
    logger.info("옛 호출 기록 누적 표로 옮김: id %d~%d (%d건, 남은 범위 %d)", done + 1, end, len(rows), upto - end)
    return end < upto


async def backfill_pending(session: AsyncSession) -> bool:
    """옛 원장 일괄 집계가 남아 있으면 True."""
    upto = await _get_state(session, STATE_BACKFILL_UPTO)
    if not upto:
        return False
    return (await _get_state(session, STATE_BACKFILL_DONE) or 0) < upto


def default_retention_days() -> int:
    """보존 기간을 정하지 않은 에이전트에 쓰는 기본값(설정 ``agents.log_retention_days``, 0 이면 지우지 않는다)."""
    from app.core.config import settings

    return max(0, int(getattr(settings, "agent_log_retention_days", 0) or 0))


async def purge_expired_rows(session: AsyncSession, model, time_col, batch: int = 5000,
                             default_days: int | None = None) -> int:
    """에이전트별 기록 표(``model`` — ``agent_id`` · ``id`` 와 시각 컬럼 ``time_col``)에서 보존 기간이 지난 행을 지운다.

    에이전트에 ``log_retention_days`` 가 있으면 그 값, 없으면 ``default_days``(None 이면 설정값)를 쓴다. 기본값이 0 이면
    값이 없는 에이전트의 기록은 지우지 않는다. ``batch`` 건씩 지우고 묶음마다 커밋한다(잠금을 짧게). 지운 건수.
    """
    if default_days is None:
        default_days = default_retention_days()
    now = _dt.datetime.now(_dt.timezone.utc)
    removed = 0

    async def _drain(*conds) -> None:
        nonlocal removed
        while True:
            ids = list((await session.execute(select(model.id).where(*conds).limit(batch))).scalars().all())
            if not ids:
                return
            await session.execute(delete(model).where(model.id.in_(ids)))
            await session.commit()
            removed += len(ids)
            await asyncio.sleep(0)

    agents = (await session.execute(
        select(AIAgent.id, AIAgent.log_retention_days).where(AIAgent.log_retention_days > 0)
    )).all()
    for agent_id, days in agents:
        await _drain(model.agent_id == agent_id, time_col < now - _dt.timedelta(days=int(days)))
    if default_days > 0:
        # 값이 없는 에이전트는 한꺼번에 — 에이전트 수만큼 쿼리를 내지 않는다
        unset = select(AIAgent.id).where((AIAgent.log_retention_days.is_(None)) | (AIAgent.log_retention_days <= 0))
        await _drain(time_col < now - _dt.timedelta(days=default_days), model.agent_id.in_(unset))
    return removed


async def purge_expired_logs(session: AsyncSession, batch: int = 5000, default_days: int | None = None) -> int:
    """보존 기간이 지난 원장 행을 지운다(누적 표는 남긴다). 지운 건수. 커밋 포함.

    기간은 에이전트의 ``log_retention_days``, 없으면 설정 ``agents.log_retention_days``(기본 365일, 0 = 지우지 않음).
    일괄 집계가 남아 있으면 지우지 않는다(아직 옮기지 않은 행을 잃지 않게).
    """
    if await backfill_pending(session):
        return 0
    removed = await purge_expired_rows(session, AIAgentInvocationLog, AIAgentInvocationLog.invoked_at, batch, default_days)
    if removed:
        logger.info("보존 기간이 지난 호출 기록 삭제: %d건", removed)
    return removed


# ---------------------------------------------------------------------------
# 백그라운드 루프
# ---------------------------------------------------------------------------

PURGE_INTERVAL_SECONDS = 3600


async def run_once(session_factory=None, *, do_purge: bool = False) -> None:
    """한 회차: 일괄 집계(남았으면 한 묶음) → 관측 캐시 갱신 → (필요하면) 보존 기간 정리. 잠금은 호출한 쪽."""
    if session_factory is None:
        from app.core.database import async_session as session_factory
    async with session_factory() as session:
        # 일괄 집계는 한 묶음씩 — 다음 묶음 전에 이벤트 루프를 양보한다
        while await backfill_step(session):
            await asyncio.sleep(0)
        await refresh_changed(session)
        if do_purge:
            await purge_expired_logs(session)
            # 집행 훅 이벤트도 같은 보존 기간으로(TODO-AGT-002)
            from app.agents.service import purge_expired_hook_events

            await purge_expired_hook_events(session)


async def metering_loop() -> None:
    """lifespan(역할 all·worker)에서 기동 — ``agents.metering.refresh_seconds`` 마다 한 회차. 프로세스가 여럿이면 잠금을 잡은 하나만."""
    from app.core.config import settings
    from app.core.job_lock import job_lock

    interval = max(1, settings.agent_metering_refresh_seconds)
    logger.info("에이전트 미터링 갱신 루프 시작 (간격 %ds)", interval)
    loop = asyncio.get_running_loop()
    last_purge: float | None = None
    while True:
        try:
            async with job_lock("agent_metering") as got:
                if got:
                    now = loop.time()
                    purge = last_purge is None or now - last_purge >= PURGE_INTERVAL_SECONDS
                    await run_once(do_purge=purge)
                    if purge:
                        last_purge = now
        except asyncio.CancelledError:
            logger.info("에이전트 미터링 갱신 루프 중지됨")
            raise
        except Exception as e:  # noqa: BLE001 — 루프 보호(표가 아직 없는 설치 등)
            logger.warning("에이전트 미터링 갱신 실패: %r", e)
        await asyncio.sleep(interval)
