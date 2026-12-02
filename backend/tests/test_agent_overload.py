# SPDX-License-Identifier: Apache-2.0
"""부하 시험에서 나온 문제 — 기록 표 id 크기 · 보존 기간 기본값 · 과부하 때 정책 받기 보호 · 모르는 필드 알림.

DEF-AGT-005(32비트 id) · TODO-AGT-003(보존 기간 기본값) · DEF-AGT-006(과부하) · DEF-AGT-007(모르는 필드).

실행:
    cd backend
    pytest tests/test_agent_overload.py
"""

from __future__ import annotations

import asyncio
import datetime as dt
import pathlib
import re

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.dialects import mysql, postgresql
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.schema import CreateTable

from app.agents import metering, policy_cache, service
from app.agents import schemas as s
from app.agents.models import AIAgent, AIAgentHookEvent, AIAgentInvocationLog
from app.core import rate_limit
from app.core.rate_limit import ConcurrencyGate
from app.mcp_servers.models import McpAuditEvent
from tests.test_agent_manifest import Api, agent_doc
from tests.test_agent_scale import _factory_with_epoch, _inv

UTC = dt.timezone.utc
CONFIG = pathlib.Path(__file__).resolve().parents[1] / "packaging" / "config"
LOG_TABLES = ("catalog_ai_agent_invocation_log", "catalog_ai_agent_hook_events", "catalog_mcp_audit_events")


@pytest.fixture
async def api():
    policy_cache.clear()
    rate_limit.reset_telemetry_gate()
    a = Api(await _factory_with_epoch())
    assert (await a.apply(agent_doc("cs.refund"))).json()["summary"]["created"] == 1
    yield a
    await a.client.aclose()
    policy_cache.clear()
    rate_limit.reset_telemetry_gate()


# ---------------------------------------------------------------------------
# 기록 표 id 는 64비트 (DEF-AGT-005)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("model", [AIAgentInvocationLog, AIAgentHookEvent, McpAuditEvent])
def test_log_table_ids_are_bigint(model):
    pg = str(CreateTable(model.__table__).compile(dialect=postgresql.dialect()))
    my = str(CreateTable(model.__table__).compile(dialect=mysql.dialect()))
    assert re.search(r"\bid BIGSERIAL\b", pg), pg
    assert re.search(r"\bid BIGINT NOT NULL AUTO_INCREMENT\b", my), my


@pytest.mark.parametrize("table", LOG_TABLES)
def test_ddl_creates_and_upgrades_bigint_ids(table):
    pg = (CONFIG / "argus-catalog-postgresql.sql").read_text()
    my = (CONFIG / "argus-catalog-mariadb.sql").read_text()
    assert f"CREATE TABLE IF NOT EXISTS {table} (\n    id BIGSERIAL PRIMARY KEY," in pg
    assert f"ALTER TABLE {table} ALTER COLUMN id TYPE BIGINT;" in pg
    assert f"ALTER SEQUENCE IF EXISTS {table}_id_seq AS BIGINT;" in pg
    assert f"CREATE TABLE IF NOT EXISTS {table} (\n    id BIGINT AUTO_INCREMENT PRIMARY KEY" in my
    assert f"ALTER TABLE {table} MODIFY COLUMN id BIGINT NOT NULL AUTO_INCREMENT" in my


# ---------------------------------------------------------------------------
# 보존 기간 기본값 (TODO-AGT-003)
# ---------------------------------------------------------------------------


async def _seed_old_rows(api, days_old: int) -> int:
    """cs.refund(보존 기간 없음)에 ``days_old`` 일 전 호출 2건 · 훅 3건."""
    async with api.factory() as db:
        agent_id = await db.scalar(select(AIAgent.id).where(AIAgent.name == "cs.refund"))
        await service.ingest_invocations(db, "cs.refund", [_inv(), _inv()])
        old = dt.datetime.now(UTC) - dt.timedelta(days=days_old)
        await db.execute(update(AIAgentInvocationLog).values(invoked_at=old))
        for _ in range(3):
            db.add(AIAgentHookEvent(agent_id=agent_id, stage="access", decision="allow", occurred_at=old))
        await db.commit()
        return agent_id


async def _counts(api) -> tuple[int, int]:
    async with api.factory() as db:
        return (await db.scalar(select(func.count()).select_from(AIAgentInvocationLog)),
                await db.scalar(select(func.count()).select_from(AIAgentHookEvent)))


def test_default_retention_setting_is_one_year():
    from app.core.config import settings

    assert settings.agent_log_retention_days == 365
    assert metering.default_retention_days() == 365


async def test_default_retention_purges_agents_without_own_value(api):
    await _seed_old_rows(api, 400)
    async with api.factory() as db:
        assert await metering.purge_expired_logs(db) == 2
        assert await service.purge_expired_hook_events(db) == 3
        # 누적 표는 남는다
        assert (await service.get_metering(db, "cs.refund")).total_invocations == 2
    assert await _counts(api) == (0, 0)


async def test_default_retention_keeps_rows_inside_period(api):
    await _seed_old_rows(api, 300)
    async with api.factory() as db:
        assert await metering.purge_expired_logs(db) == 0
        assert await service.purge_expired_hook_events(db) == 0
    assert await _counts(api) == (2, 3)


async def test_default_retention_zero_keeps_forever(api, monkeypatch):
    from app.core.config import settings

    await _seed_old_rows(api, 4000)
    monkeypatch.setattr(settings, "agent_log_retention_days", 0)
    async with api.factory() as db:
        assert await metering.purge_expired_logs(db) == 0
        assert await service.purge_expired_hook_events(db) == 0
    assert await _counts(api) == (2, 3)


async def test_agent_retention_overrides_default(api):
    agent_id = await _seed_old_rows(api, 400)
    async with api.factory() as db:
        # 에이전트가 더 길게 정했으면 기본값(365일)이 지나도 남긴다
        await db.execute(update(AIAgent).where(AIAgent.id == agent_id).values(log_retention_days=730))
        await db.commit()
        assert await metering.purge_expired_logs(db) == 0
        assert await service.purge_expired_hook_events(db) == 0
        # 더 짧게 정했으면 그 값으로
        await db.execute(update(AIAgent).where(AIAgent.id == agent_id).values(log_retention_days=30))
        await db.commit()
        assert await metering.purge_expired_logs(db, batch=1) == 2
        assert await service.purge_expired_hook_events(db, batch=2) == 3


# ---------------------------------------------------------------------------
# 과부하 때 정책 받기 보호 (DEF-AGT-006)
# ---------------------------------------------------------------------------


async def test_gate_limits_and_hands_over_in_order():
    gate = ConcurrencyGate(2, timeout=5)
    assert await gate.acquire() and await gate.acquire()
    order: list[str] = []

    async def waiter(tag: str):
        assert await gate.acquire()
        order.append(tag)

    t1, t2 = asyncio.ensure_future(waiter("a")), asyncio.ensure_future(waiter("b"))
    await asyncio.sleep(0)
    assert gate.active == 2 and gate.waiting == 2
    gate.release()
    await t1
    gate.release()
    await t2
    assert order == ["a", "b"] and gate.active == 2 and gate.waiting == 0
    gate.release()
    gate.release()
    assert gate.active == 0


async def test_gate_times_out_without_leaking_a_slot():
    gate = ConcurrencyGate(1, timeout=0.05)
    assert await gate.acquire()
    assert await gate.acquire() is False
    assert gate.waiting == 0 and gate.active == 1
    gate.release()
    assert gate.active == 0 and await gate.acquire()


async def test_gate_cancelled_waiter_does_not_leak():
    gate = ConcurrencyGate(1, timeout=5)
    assert await gate.acquire()
    t = asyncio.ensure_future(gate.acquire())
    await asyncio.sleep(0)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert gate.waiting == 0
    gate.release()
    assert gate.active == 0


async def test_gate_zero_timeout_rejects_immediately():
    gate = ConcurrencyGate(1, timeout=0)
    assert await gate.acquire()
    assert await gate.acquire() is False


def test_gate_default_is_three_quarters_of_pool(monkeypatch):
    from app.core.config import settings

    rate_limit.reset_telemetry_gate()
    monkeypatch.setattr(settings, "db_pool_size", 20)
    monkeypatch.setattr(settings, "db_pool_max_overflow", 20)
    monkeypatch.setattr(settings, "agent_telemetry_max_concurrent", 0)
    assert rate_limit.telemetry_gate().limit == 30
    rate_limit.reset_telemetry_gate()
    monkeypatch.setattr(settings, "agent_telemetry_max_concurrent", 7)
    assert rate_limit.telemetry_gate().limit == 7
    rate_limit.reset_telemetry_gate()
    monkeypatch.setattr(settings, "agent_telemetry_max_concurrent", -1)
    assert rate_limit.telemetry_gate() is None
    rate_limit.reset_telemetry_gate()


async def test_full_gate_rejects_telemetry_with_503_but_policy_still_served(api, monkeypatch):
    gate = ConcurrencyGate(1, timeout=0.05)
    monkeypatch.setattr(rate_limit, "_gate", gate)
    monkeypatch.setattr(rate_limit, "_gate_ready", True)
    base = "/api/v1/ai-agents/cs.refund"
    hook = {"stage": "pre_exec", "decision": "allow"}
    assert (await api.client.post(base + "/hook-events", json=hook)).status_code == 200
    assert gate.active == 0  # 응답 뒤 자리를 돌려준다

    assert await gate.acquire()  # 다른 수집 요청이 자리를 다 쓴 상태
    for path, body in (("/hook-events", hook), ("/invocations", {"status": "success"}),
                       ("/invocations/batch", {"items": [{"status": "success"}]})):
        r = await api.client.post(base + path, json=body)
        assert r.status_code == 503 and r.headers["Retry-After"] == "1", (path, r.status_code)
    # 통제 경로는 문을 거치지 않는다
    assert (await api.client.get(base + "/policy")).status_code == 200
    assert (await api.client.get(base + "/hook-events")).status_code == 200
    gate.release()
    assert (await api.client.post(base + "/invocations", json={"status": "success"})).status_code == 200
    assert gate.active == 0 and gate.waiting == 0


async def test_policy_served_from_cache_when_epoch_read_fails(api, monkeypatch):
    url = "/api/v1/ai-agents/cs.refund/policy"
    first = await api.client.get(url)
    assert first.status_code == 200

    async def _no_epoch(session):
        return None  # DB 과부하 — 세대를 읽지 못함

    async def _must_not_build(*a, **k):
        raise AssertionError("캐시가 있는데 다시 조립함")

    monkeypatch.setattr(policy_cache, "current_epoch", _no_epoch)
    monkeypatch.setattr(policy_cache, "_build", _must_not_build)
    again = await api.client.get(url)
    assert again.status_code == 200 and again.headers["ETag"] == first.headers["ETag"]
    assert (await api.client.get(url, headers={"If-None-Match": first.headers["ETag"]})).status_code == 304


async def test_current_epoch_survives_pool_timeout():
    class _Session:
        async def scalar(self, *_a, **_k):
            raise PoolTimeoutError("QueuePool limit of size 20 overflow 20 reached")

        async def rollback(self):
            raise PoolTimeoutError("no connection")

    assert await policy_cache.current_epoch(_Session()) is None


async def test_pool_timeout_becomes_503_with_retry_after():
    import httpx

    from app.main import app, pool_timeout_handler

    assert app.exception_handlers[PoolTimeoutError] is pool_timeout_handler
    scope = {"type": "http", "method": "POST", "path": "/api/v1/ai-agents/x/hook-events", "headers": [],
             "query_string": b""}
    from starlette.requests import Request

    resp = await pool_timeout_handler(Request(scope), PoolTimeoutError("QueuePool limit reached"))
    assert resp.status_code == 503 and resp.headers["Retry-After"] == "1"
    assert httpx.codes.SERVICE_UNAVAILABLE == resp.status_code


# ---------------------------------------------------------------------------
# 모르는 필드는 응답으로 알린다 (DEF-AGT-007)
# ---------------------------------------------------------------------------


def test_ingest_schema_collects_unknown_field_names():
    inv = s.AIAgentInvocationIngest.model_validate(
        {"status": "success", "consumer": "user:u1", "trace_id": "t", "end_user": "u1", "ignored_fields": ["x"]})
    assert inv.ignored_fields == ["end_user", "trace_id"]
    assert "ignored_fields" not in inv.model_dump() and "trace_id" not in inv.model_dump()
    assert s.AIAgentInvocationIngest(status="success").ignored_fields == []
    hook = s.HookEventIngest.model_validate({"stage": "access", "decision": "allow", "metadata": {"a": 1}, "span": "z"})
    assert hook.ignored_fields == ["span"] and hook.metadata == {"a": 1}
    many = s.AIAgentInvocationIngest.model_validate({f"k{i:03d}": i for i in range(80)} | {"x" * 300: 1})
    assert len(many.ignored_fields) == 50 and max(map(len, many.ignored_fields)) <= 100


async def test_invocation_response_reports_ignored_fields(api):
    url = "/api/v1/ai-agents/cs.refund/invocations"
    assert (await api.client.post(url, json={"status": "success", "latency_ms": 5})).json() == {"status": "ok"}
    r = await api.client.post(url, json={"status": "success", "end_user": "u00001", "trace_id": "abc"})
    assert r.status_code == 200 and r.json() == {"status": "ok", "ignored_fields": ["end_user", "trace_id"]}
    r = await api.client.post(url + "/batch", json={"items": [
        {"status": "success", "department": "d1"}, {"status": "error", "trace_id": "t"}, {"status": "success"}]})
    assert r.json() == {"status": "ok", "count": 3, "ignored_fields": ["department", "trace_id"]}
    m = (await api.client.get("/api/v1/ai-agents/cs.refund/metering")).json()
    assert m["total_invocations"] == 5  # 모르는 필드가 있어도 수집은 된다


async def test_hook_event_response_reports_ignored_fields(api):
    url = "/api/v1/ai-agents/cs.refund/hook-events"
    plain = (await api.client.post(url, json={"stage": "pre_exec", "decision": "allow", "target": "t"})).json()
    assert "ignored_fields" not in plain and plain["target"] == "t" and plain["reason"] is None
    r = await api.client.post(url, json={"stage": "pre_exec", "decision": "deny", "end_user": "u1",
                                         "metadata": {"end_user": "u1"}})
    body = r.json()
    assert r.status_code == 200 and body["ignored_fields"] == ["end_user"]
    # 응답의 메타데이터 키는 예전과 같이 event_metadata
    assert body["event_metadata"] == {"end_user": "u1"} and body["decision"] == "deny"
    listed = (await api.client.get(url)).json()
    assert len(listed) == 2 and all("ignored_fields" not in e for e in listed)
    # 정해진 값 밖의 stage 는 여전히 422
    assert (await api.client.post(url, json={"stage": "nope", "decision": "allow"})).status_code == 422
