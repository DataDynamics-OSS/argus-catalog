# SPDX-License-Identifier: Apache-2.0
"""대량 에이전트 접속 대비 — 미터링 누적 표 · 정책 번들 캐시 · 텔레메트리 속도 제한 · 설정 재적용.

실행:
    cd backend
    pytest tests/test_agent_scale.py
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import func, select, update

from app.agents import metering, policy_cache, service
from app.agents import schemas as s
from app.agents.models import (
    AIAgent,
    AIAgentInvocationDaily,
    AIAgentInvocationLog,
    AIAgentMeteringState,
    PolicyEpoch,
)
from app.core.database import Base
from app.core.rate_limit import TokenBucketLimiter
from tests.test_agent_manifest import Api, _make_factory, agent_doc


async def _factory_with_epoch():
    factory = await _make_factory()
    async with factory() as db:
        conn = await db.connection()
        await conn.run_sync(lambda c: Base.metadata.tables["catalog_policy_epoch"].create(c, checkfirst=True))
        db.add(PolicyEpoch(id=1, epoch=0))
        await db.commit()
    return factory


@pytest.fixture
async def api():
    policy_cache.clear()
    a = Api(await _factory_with_epoch())
    assert (await a.apply(agent_doc("cs.refund"))).json()["summary"]["created"] == 1
    yield a
    await a.client.aclose()
    policy_cache.clear()


def _inv(status="success", latency=100, consumer="team-a", it=10, ot=5, cost=0.01):
    return s.AIAgentInvocationIngest(status=status, latency_ms=latency, consumer=consumer,
                                     input_tokens=it, output_tokens=ot, cost=cost)


async def _epoch(factory) -> int:
    async with factory() as db:
        return await db.scalar(select(PolicyEpoch.epoch).where(PolicyEpoch.id == 1))


# ---------------------------------------------------------------------------
# 지연 히스토그램
# ---------------------------------------------------------------------------


def test_latency_bounds_fixed_and_percentile_close():
    # 구간 표는 저장된 데이터의 뜻이라 바뀌면 안 된다
    assert metering.LATENCY_BOUNDS[:12] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    assert metering.LATENCY_BOUNDS[-1] == 3_600_000
    assert metering.latency_bucket(0) == 0 and metering.latency_bucket(1) == 0
    assert metering.latency_bucket(3_600_001) == metering.OVERFLOW_BUCKET
    values = list(range(1, 2001))  # 1..2000ms 균등
    hist: dict[int, int] = {}
    for v in values:
        b = metering.latency_bucket(v)
        hist[b] = hist.get(b, 0) + 1
    p50 = metering.percentile_from_histogram(hist, 50)
    p95 = metering.percentile_from_histogram(hist, 95)
    assert abs(p50 - 1000) / 1000 < 0.05
    assert abs(p95 - 1900) / 1900 < 0.05
    assert metering.percentile_from_histogram({}, 95) is None


# ---------------------------------------------------------------------------
# 수집 · 미터링 · 관측 캐시
# ---------------------------------------------------------------------------


async def test_ingest_rollup_matches_raw_and_keeps_policy_version(api):
    async with api.factory() as db:
        db.expire_all()
        before = (await service.get_policy_bundle(db, "cs.refund")).policy_version
        epoch0 = await db.scalar(select(PolicyEpoch.epoch))
        for i in range(30):
            await service.ingest_invocation(db, "cs.refund", _inv(
                status="error" if i % 10 == 0 else "success", latency=50 + i * 10,
                consumer="team-b" if i % 3 == 0 else "team-a"))
        assert await service.ingest_invocations(db, "cs.refund", [_inv(consumer=None, latency=None)] * 5) == 5
        assert await service.ingest_invocations(db, "no.such", [_inv()]) is None

        m = await service.get_metering(db, "cs.refund")
        assert m.total_invocations == 35 and m.error_count == 3 and m.success_count == 32
        assert m.total_input_tokens == 350 and m.total_output_tokens == 175
        assert m.total_cost == pytest.approx(0.35)
        assert m.avg_latency_ms == pytest.approx(sum(50 + i * 10 for i in range(30)) / 30)
        assert [(c.name, c.count) for c in m.by_consumer] == [("team-a", 20), ("team-b", 10)]
        assert sum(p.count for p in m.daily_invocations) == 35
        assert abs(m.latency_p95 - 330) <= 33  # 정확값 330 의 10% 안

        # 원장은 그대로 쌓인다
        assert await db.scalar(select(func.count(AIAgentInvocationLog.id))) == 35
        # 호출 기록은 정책 버전 · 정책 세대를 바꾸지 않는다
        await service.refresh_observed_metrics(db)
        db.expire_all()
        after = (await service.get_policy_bundle(db, "cs.refund")).policy_version
        assert after == before
        assert await db.scalar(select(PolicyEpoch.epoch)) == epoch0

        agent = (await db.execute(select(AIAgent).where(AIAgent.name == "cs.refund"))).scalar_one()
        await db.refresh(agent)
        assert agent.usage_count == 35 and float(agent.error_rate) == pytest.approx(3 / 35, abs=1e-4)
        assert agent.avg_token_usage == 15 and agent.last_invoked_at is not None
        assert float(agent.reputation_score) == pytest.approx(round(32 / 35 * 100, 2))


async def test_eval_updates_reputation_without_policy_change(api):
    async with api.factory() as db:
        db.expire_all()
        before = (await service.get_policy_bundle(db, "cs.refund")).policy_version
        await service.ingest_invocations(db, "cs.refund", [_inv(), _inv(status="error")])
        await service.add_eval(db, "cs.refund", s.AIAgentEvalCreate(eval_type="accuracy", metric_key="em", metric_value=0.9))
        agent = (await db.execute(select(AIAgent).where(AIAgent.name == "cs.refund"))).scalar_one()
        await db.refresh(agent)
        assert float(agent.reputation_score) == 70.0  # (0.5 + 0.9) / 2
        db.expire_all()
        assert (await service.get_policy_bundle(db, "cs.refund")).policy_version == before


async def test_refresh_changed_only_touches_changed_agents(api):
    async with api.factory() as db:
        assert await metering.refresh_changed(db) == 0
        await service.ingest_invocations(db, "cs.refund", [_inv()])
        assert await metering.refresh_changed(db) == 1
        agent = (await db.execute(select(AIAgent).where(AIAgent.name == "cs.refund"))).scalar_one()
        await db.refresh(agent)
        assert agent.usage_count == 1


async def test_backfill_moves_old_log_once(api):
    async with api.factory() as db:
        agent_id = await db.scalar(select(AIAgent.id).where(AIAgent.name == "cs.refund"))
        old = dt.datetime(2026, 1, 2, 3, 4, tzinfo=dt.timezone.utc)
        db.add_all([AIAgentInvocationLog(agent_id=agent_id, invoked_at=old, status="success" if i % 2 else "error",
                                         latency_ms=100, input_tokens=1, output_tokens=1, consumer="legacy")
                    for i in range(7)])
        await db.commit()
        upto = await db.scalar(select(func.max(AIAgentInvocationLog.id)))
        db.add_all([AIAgentMeteringState(name="backfill_upto", value=upto),
                    AIAgentMeteringState(name="backfill_done", value=0)])
        await db.commit()
        # 업그레이드 뒤 새로 들어온 기록은 수집 때 이미 누적된다
        await service.ingest_invocations(db, "cs.refund", [_inv()])

        assert await metering.backfill_pending(db)
        while await metering.backfill_step(db, batch=3):
            pass
        assert not await metering.backfill_pending(db)
        assert not await metering.backfill_step(db)  # 다시 돌려도 더하지 않는다

        m = await service.get_metering(db, "cs.refund")
        assert m.total_invocations == 8 and m.error_count == 4
        days = {p.date: p.count for p in m.daily_invocations}
        assert days["2026-01-02"] == 7
        rows = (await db.execute(select(AIAgentInvocationDaily.consumer, AIAgentInvocationDaily.total_count)
                                 .where(AIAgentInvocationDaily.day == dt.date(2026, 1, 2)))).all()
        assert rows == [("legacy", 7)]


async def test_purge_respects_retention_and_keeps_rollup(api):
    async with api.factory() as db:
        agent = (await db.execute(select(AIAgent).where(AIAgent.name == "cs.refund"))).scalar_one()
        await service.ingest_invocations(db, "cs.refund", [_inv(), _inv()])
        old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=40)
        await db.execute(update(AIAgentInvocationLog).values(invoked_at=old))
        await db.commit()
        assert await metering.purge_expired_logs(db) == 0  # 보존 기간 미설정 — 기본값(365일) 안이라 지우지 않는다
        await db.execute(update(AIAgent).where(AIAgent.id == agent.id).values(log_retention_days=30))
        await db.commit()
        assert await metering.purge_expired_logs(db) == 2
        assert (await service.get_metering(db, "cs.refund")).total_invocations == 2


# ---------------------------------------------------------------------------
# 정책 번들 캐시
# ---------------------------------------------------------------------------


async def test_policy_cache_hits_and_invalidates(api, monkeypatch):
    calls = {"n": 0}
    real = service.get_policy_bundle

    async def counting(session, name):
        calls["n"] += 1
        return await real(session, name)

    monkeypatch.setattr(service, "get_policy_bundle", counting)
    url = "/api/v1/ai-agents/cs.refund/policy"
    r1 = await api.client.get(url)
    etag = r1.headers["etag"]
    for _ in range(5):
        r = await api.client.get(url, headers={"If-None-Match": etag})
        assert r.status_code == 304
    assert calls["n"] == 1  # 처음 한 번만 조립

    # 호출 기록 · 관측 캐시 갱신은 세대를 올리지 않는다
    e0 = await _epoch(api.factory)
    assert (await api.client.post("/api/v1/ai-agents/cs.refund/invocations", json={"status": "success"})).status_code == 200
    async with api.factory() as db:
        await service.refresh_observed_metrics(db)
    assert await _epoch(api.factory) == e0
    assert (await api.client.get(url, headers={"If-None-Match": etag})).status_code == 304
    assert calls["n"] == 1

    # 도구를 더하면(정책 변경) 세대가 오르고 다시 조립해 새 ETag
    r = await api.client.post("/api/v1/ai-agents/cs.refund/tools", json={"name": "new_tool", "tool_type": "function"})
    assert r.status_code in (200, 201), r.text
    assert await _epoch(api.factory) > e0
    r2 = await api.client.get(url, headers={"If-None-Match": etag})
    assert r2.status_code == 200 and r2.headers["etag"] != etag
    assert "new_tool" in r2.text
    assert calls["n"] == 2


async def test_policy_cache_bulk_statement_invalidates(api):
    url = "/api/v1/ai-agents/cs.refund/policy"
    etag = (await api.client.get(url)).headers["etag"]
    e0 = await _epoch(api.factory)
    async with api.factory() as db:
        # ORM 일괄 UPDATE 도 감지한다
        await db.execute(update(AIAgent).where(AIAgent.name == "cs.refund").values(max_steps=77))
        await db.commit()
    assert await _epoch(api.factory) == e0 + 1
    r = await api.client.get(url, headers={"If-None-Match": etag})
    assert r.status_code == 200 and r.json()["max_steps"] == 77


async def test_policy_cache_rolled_back_change_does_not_bump(api):
    e0 = await _epoch(api.factory)
    async with api.factory() as db:
        await db.execute(update(AIAgent).where(AIAgent.name == "cs.refund").values(max_steps=5))
        await db.rollback()
    assert await _epoch(api.factory) == e0


async def test_policy_cache_safety_net_expires(api, monkeypatch):
    url = "/api/v1/ai-agents/cs.refund/policy"
    await api.client.get(url)
    async with api.factory() as db:
        # 이벤트를 거치지 않는 변경(세대가 안 오름) — 캐시 수명이 지나면 반영된다
        await db.execute(update(AIAgent).where(AIAgent.name == "cs.refund").values(max_steps=9)
                         .execution_options(argus_skip_policy_epoch=True))
        await db.commit()
    assert (await api.client.get(url)).json()["max_steps"] != 9
    monkeypatch.setattr(policy_cache, "MAX_AGE_SECONDS", 0.0)
    assert (await api.client.get(url)).json()["max_steps"] == 9


async def test_policy_unknown_agent_404_with_cache(api):
    assert (await api.client.get("/api/v1/ai-agents/nope/policy")).status_code == 404


async def test_batch_endpoint(api):
    body = {"items": [{"status": "success", "latency_ms": 10}, {"status": "error", "latency_ms": 20}]}
    r = await api.client.post("/api/v1/ai-agents/cs.refund/invocations/batch", json=body)
    assert r.status_code == 200 and r.json() == {"status": "ok", "count": 2}
    assert (await api.client.post("/api/v1/ai-agents/cs.refund/invocations/batch", json={"items": []})).status_code == 422
    assert (await api.client.post("/api/v1/ai-agents/nope/invocations/batch", json=body)).status_code == 404
    m = (await api.client.get("/api/v1/ai-agents/cs.refund/metering")).json()
    assert m["total_invocations"] == 2 and m["error_count"] == 1


# ---------------------------------------------------------------------------
# 속도 제한 · 설정 재적용 · 작업 잠금
# ---------------------------------------------------------------------------


def test_token_bucket(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("app.core.rate_limit.time.monotonic", lambda: now[0])
    off = TokenBucketLimiter(0, 0)
    assert all(off.try_acquire("k") == 0 for _ in range(1000))
    lim = TokenBucketLimiter(10, 5)
    assert [lim.try_acquire("k") for _ in range(5)] == [0, 0, 0, 0, 0]
    assert lim.try_acquire("k") > 0          # 순간 허용량을 넘음
    assert lim.try_acquire("other") == 0      # 호출자별로 따로
    now[0] += 0.2                             # 0.2초 → 2건 회복
    assert lim.try_acquire("k") == 0 and lim.try_acquire("k") == 0
    assert lim.try_acquire("k") > 0
    now[0] += 10
    assert lim.try_acquire("k", cost=50) == 0  # 큰 묶음은 가득 찬 버킷이면 통과(빚)
    assert lim.try_acquire("k") > 0


async def test_telemetry_rate_limit_returns_429(api, monkeypatch):
    from app.core import rate_limit

    monkeypatch.setattr(rate_limit, "_telemetry", TokenBucketLimiter(1, 2))
    url = "/api/v1/ai-agents/cs.refund/invocations"
    codes = [(await api.client.post(url, json={"status": "success"})).status_code for _ in range(4)]
    assert codes[:2] == [200, 200] and 429 in codes[2:]
    r = await api.client.post(url, json={"status": "success"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    # 정책 받기는 제한하지 않는다
    assert (await api.client.get("/api/v1/ai-agents/cs.refund/policy")).status_code == 200


def test_init_settings_rebuilds_engine(tmp_path, monkeypatch):
    from app.core import config, database

    (tmp_path / "config.yml").write_text(
        "database:\n  type: postgresql\n  host: db.example\n  port: 6543\n  name: other_db\n"
        "  username: u\n  password: p\n  pool:\n    size: 7\n    max_overflow: 3\n")
    (tmp_path / "config.properties").write_text("")
    old_engine = database.engine
    old_raw, old_yaml, old_props = config._raw, config._yaml_path, config._properties_path
    try:
        config.init_settings(yaml_path=str(tmp_path / "config.yml"), properties_path=str(tmp_path / "config.properties"))
        assert database.engine is not old_engine
        assert database.engine.url.host == "db.example" and database.engine.url.database == "other_db"
        assert database.engine.pool.size() == 7
        # 미리 가져간 세션 팩토리도 새 엔진을 쓴다
        assert database.async_session.kw["bind"] is database.engine
    finally:
        config._raw, config._yaml_path, config._properties_path = old_raw, old_yaml, old_props
        config.settings.__init__()
        database.engine = old_engine
        database.async_session.configure(bind=old_engine)


async def test_job_lock_sqlite_always_acquires():
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.job_lock import job_lock

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with job_lock("x", engine) as got:
        assert got is True
    await engine.dispose()
