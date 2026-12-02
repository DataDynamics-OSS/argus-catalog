"""텔레메트리 수집 성능 개선 1단계(TODO-AGT-005) — 수집 권한 캐시, 에이전트 조회 한 번, 호출 많은 경로 우선.

측정 결과는 design/perf-improvement-phase1.md. 여기서는 동작이 그대로인지와 캐시가 권한 변경 · 삭제를 놓치지 않는지 본다.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import event
from starlette.routing import Match

from app.agents import policy_cache, sender_cache
from app.core import rate_limit
from app.core.config import settings
from tests.test_agent_manifest import ADMIN, ALICE, BOB, Api, agent_doc
from tests.test_agent_scale import _factory_with_epoch

BASE = "/api/v1/ai-agents/cs.refund"
HOOK = {"stage": "pre_exec", "decision": "allow"}


@pytest.fixture
async def api():
    policy_cache.clear()
    sender_cache.clear()
    rate_limit.reset_telemetry_gate()
    a = Api(await _factory_with_epoch())
    assert (await a.as_(ALICE).apply(agent_doc("cs.refund"))).json()["summary"]["created"] == 1
    yield a
    await a.client.aclose()
    policy_cache.clear()
    sender_cache.clear()
    rate_limit.reset_telemetry_gate()


def _count_agent_selects(api: Api) -> list[str]:
    """이 뒤로 실행되는 ``catalog_ai_agents`` SELECT 문을 모은다."""
    seen: list[str] = []
    engine = api.factory.kw["bind"].sync_engine

    @event.listens_for(engine, "before_cursor_execute")
    def _on(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT") and "catalog_ai_agents" in statement:
            seen.append(statement)

    return seen


async def test_hook_and_invocation_read_the_agent_once_then_not_at_all(api):
    seen = _count_agent_selects(api)
    assert (await api.client.post(BASE + "/hook-events", json=HOOK)).status_code == 200
    assert len(seen) == 1, seen  # 권한 확인용 한 번 — 저장 함수는 다시 읽지 않는다
    assert "owner_email" in seen[0] and "description" not in seen[0]  # 행 전체가 아니라 필요한 컬럼만
    assert (await api.client.post(BASE + "/hook-events", json=HOOK)).status_code == 200
    assert (await api.client.post(BASE + "/invocations", json={"status": "success"})).status_code == 200
    assert (await api.client.post(BASE + "/invocations/batch", json={"items": [{"status": "success"}]})).status_code == 200
    assert len(seen) == 1, seen  # 캐시된 뒤로는 읽지 않는다
    events = (await api.client.get(BASE + "/hook-events")).json()
    assert len(events) == 2
    assert (await api.client.get(BASE + "/metering")).json()["total_invocations"] == 2


async def test_cache_off_reads_the_agent_once_per_request(api, monkeypatch):
    monkeypatch.setattr(settings, "agent_telemetry_sender_cache_seconds", 0)
    seen = _count_agent_selects(api)
    for _ in range(2):
        assert (await api.client.post(BASE + "/hook-events", json=HOOK)).status_code == 200
    assert len(seen) == 2, seen
    assert sender_cache.get("cs.refund") is None


async def test_cached_sender_still_enforces_owner_only(api):
    assert (await api.client.post(BASE + "/hook-events", json=HOOK)).status_code == 200  # ALICE(등록자) — 캐시에 들어감
    assert sender_cache.get("cs.refund") is not None
    for path, body in (("/hook-events", HOOK), ("/invocations", {"status": "success"})):
        assert (await api.as_(BOB).client.post(BASE + path, json=body)).status_code == 403  # 남의 에이전트
    assert (await api.as_(ADMIN).client.post(BASE + "/hook-events", json=HOOK)).status_code == 200


async def test_unknown_agent_is_not_cached_and_stays_404(api):
    for _ in range(2):
        r = await api.client.post("/api/v1/ai-agents/ghost/hook-events", json=HOOK)
        assert r.status_code == 404
    assert sender_cache.get("ghost") is None
    found = (await api.as_(ADMIN).client.get("/api/v1/ai-agents/discoveries")).json()
    rows = found["items"]
    assert any(d["name"] == "ghost" and d["hook_event_count"] == 2 for d in rows), rows


async def test_delete_and_recreate_in_this_process_is_seen_immediately(api):
    assert (await api.client.post(BASE + "/hook-events", json=HOOK)).status_code == 200
    assert sender_cache.get("cs.refund").created_by == "alice"
    assert (await api.as_(ADMIN).client.delete(BASE)).status_code == 200
    assert sender_cache.get("cs.refund") is None  # 에이전트가 바뀐 커밋 뒤 비운다
    assert (await api.client.post(BASE + "/hook-events", json=HOOK)).status_code == 404
    # 같은 이름으로 다른 사람이 다시 등록 — 캐시에 예전 등록자가 남아 있지 않다
    assert (await api.as_(BOB).apply(agent_doc("cs.refund"))).json()["summary"]["created"] == 1
    assert (await api.as_(BOB).client.post(BASE + "/hook-events", json=HOOK)).status_code == 200
    assert sender_cache.get("cs.refund").created_by == "bob"


async def test_metering_refresh_does_not_drop_the_cache(api):
    """관측 값 갱신(백그라운드 작업이 15초마다)은 정책 변경이 아니다 — 캐시를 비우면 캐시가 소용없다."""
    from app.agents import service

    assert (await api.client.post(BASE + "/invocations", json={"status": "success", "latency_ms": 10})).status_code == 200
    assert sender_cache.get("cs.refund") is not None
    async with api.factory() as db:
        await service.refresh_observed_metrics(db, "cs.refund")
    assert sender_cache.get("cs.refund") is not None


def test_hot_routes_come_first_and_nothing_else_matches_them():
    from app.main import HOT_ROUTES, app

    routes = app.router.routes
    for i, (method, path) in enumerate(HOT_ROUTES):
        assert routes[i].path == path and method in routes[i].methods, (i, routes[i].path)
        scope = {"type": "http", "method": method, "path": path.replace("{name}", "cs.refund-1"), "root_path": "",
                 "headers": [], "query_string": b""}
        full = [r for r in routes if r.matches(scope)[0] == Match.FULL]
        assert full == [routes[i]], [getattr(r, "path", r) for r in full]  # 순서를 바꿔도 같은 라우트가 받는다


def test_pool_defaults_have_no_overflow():
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[1]
    yml = (root / "packaging" / "config" / "config.yml").read_text()
    assert re.search(r"size: \$\{db\.pool\.size:40\}", yml) and re.search(r"max_overflow: \$\{db\.pool\.max_overflow:0\}", yml)
    src = (root / "app" / "core" / "config.py").read_text()
    assert '"pool", "size", 40)' in src and '"pool", "max_overflow", 0)' in src


# ---------------------------------------------------------------------------
# 수집 동시 처리 상한을 요청 처리 맨 앞에서 (1-B)
# ---------------------------------------------------------------------------


def _full_gate(monkeypatch, limit: int = 1, timeout: float = 0.05) -> rate_limit.ConcurrencyGate:
    gate = rate_limit.ConcurrencyGate(limit, timeout=timeout)
    monkeypatch.setattr(rate_limit, "_gate", gate)
    monkeypatch.setattr(rate_limit, "_gate_ready", True)
    return gate


def _with_admission(api: Api) -> tuple[httpx.AsyncClient, list[str]]:
    """수집 상한 미들웨어를 앞에 둔 클라이언트와, 안쪽 앱까지 들어간 요청 경로 목록."""
    inner = api.client._transport.app
    reached: list[str] = []

    async def spy(scope, receive, send):
        if scope["type"] == "http":
            reached.append(scope["path"])
        await inner(scope, receive, send)

    app = rate_limit.TelemetryAdmissionMiddleware(spy)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test"), reached


def test_ingest_path_matcher():
    yes = [("POST", "/api/v1/ai-agents/cs.refund/hook-events"), ("POST", "/api/v1/ai-agents/a-1/invocations"),
           ("POST", "/api/v1/ai-agents/a/invocations/batch")]
    no = [("GET", "/api/v1/ai-agents/a/hook-events"), ("GET", "/api/v1/ai-agents/a/policy"), ("POST", "/api/v1/ai-agents/apply"),
          ("POST", "/api/v1/ai-agents//hook-events"), ("POST", "/api/v1/ai-agents/a/invocations/batch/x"),
          ("POST", "/api/v1/apis/a/invocations"), ("POST", "/api/v1/ai-agents/a/evals")]
    assert all(rate_limit.is_telemetry_ingest(m, p) for m, p in yes)
    assert not any(rate_limit.is_telemetry_ingest(m, p) for m, p in no)


async def test_admission_middleware_rejects_before_the_app_when_full(api, monkeypatch):
    gate = _full_gate(monkeypatch)
    client, reached = _with_admission(api)
    try:
        assert (await client.post(BASE + "/hook-events", json=HOOK)).status_code == 200
        assert gate.active == 0 and reached == [BASE + "/hook-events"]  # 미들웨어와 의존성이 자리를 두 번 잡지 않는다
        reached.clear()
        assert await gate.acquire()  # 다른 수집 요청이 자리를 다 쓴 상태
        for path, body in (("/hook-events", HOOK), ("/invocations", {"status": "success"}),
                           ("/invocations/batch", {"items": [{"status": "success"}]})):
            r = await client.post(BASE + path, json=body)
            assert r.status_code == 503 and r.headers["Retry-After"] == "1" and "detail" in r.json(), (path, r.text)
        assert reached == []  # 안쪽 앱(인증 · 라우팅)까지 가지 않는다
        # 인증보다 앞 — 인증되지 않은 수집 요청도 밀려 있을 때는 503
        api.as_(None)
        assert (await client.post(BASE + "/hook-events", json=HOOK)).status_code == 503
        api.as_(ALICE)
        # 통제 경로와 다른 쓰기는 문을 거치지 않는다
        assert (await client.get(BASE + "/policy")).status_code == 200
        assert (await client.get(BASE + "/hook-events")).status_code == 200
        gate.release()
        assert (await client.post(BASE + "/invocations", json={"status": "success"})).status_code == 200
        api.as_(None)
        assert (await client.post(BASE + "/hook-events", json=HOOK)).status_code == 401  # 자리가 있으면 평소처럼 401
        assert gate.active == 0 and gate.waiting == 0
    finally:
        await client.aclose()


async def test_admission_middleware_releases_the_slot_when_the_app_fails(api, monkeypatch):
    gate = _full_gate(monkeypatch)

    async def boom(scope, receive, send):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await rate_limit.TelemetryAdmissionMiddleware(boom)(
            {"type": "http", "method": "POST", "path": BASE + "/hook-events"}, None, None)
    assert gate.active == 0


def test_admission_middleware_sits_outside_the_login_gate():
    from app.core.auth_gate import ApiAuthGateMiddleware
    from app.core.security import SecurityHeadersMiddleware
    from app.main import app

    order = [m.cls for m in app.user_middleware]  # 바깥 → 안
    adm = order.index(rate_limit.TelemetryAdmissionMiddleware)
    assert order.index(SecurityHeadersMiddleware) < adm < order.index(ApiAuthGateMiddleware)
