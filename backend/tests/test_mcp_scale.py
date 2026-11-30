# SPDX-License-Identifier: Apache-2.0
"""MCP Server 카탈로그 성능 결함 회귀 테스트 (DEF-MCP-001 ~ 006).

- 001: 헬스 체크 · 정책 받기 기록은 배포 ``updated_at`` 과 연결 에이전트 정책 버전 · ETag 를 바꾸지 않는다
- 002: 정책 번들 캐시(세대가 그대로면 조립 없이 같은 본문 · ETag), 연결 수와 무관한 쿼리 수
- 003: 감사 수집은 위반 키만 finding 에 더하고(전체 재계산 없음), 새 finding INSERT 는 겹쳐도 실패하지 않는다
- 004: 수집 건수 상한, 보존 정리는 일일 작업에서 묶음으로
- 005: 스케줄러 병렬 · 시간 상한, 실행 이력 보존 정리, 일일 재계산은 하루 한 번
- 006: 전체 감사 이벤트 목록 total 상한
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import delete, event, select, update

import app.agents.models as am
import app.mcp_servers.models as mm
from app.agents import policy_cache
from app.agents import schemas as agent_schemas
from app.agents import service as agent_service
from app.mcp_servers import audit, bundle, policy, scheduler, service
from app.mcp_servers import schemas as s
from tests.test_mcp_servers import (
    KAFKA_MANIFEST,
    _bundle_app,
    _health_transport,
    _make_session,
    _manifest_transport,
    _ts,
)


@pytest.fixture(autouse=True)
def _clear_caches():
    bundle.clear_cache()
    policy_cache.clear()
    yield
    bundle.clear_cache()
    policy_cache.clear()


async def _factory(with_epoch: bool = True):
    factory = await _make_session()
    if with_epoch:
        async with factory() as db:
            conn = await db.connection()
            await conn.run_sync(lambda c: am.Base.metadata.tables["catalog_policy_epoch"].create(c, checkfirst=True))
            db.add(am.PolicyEpoch(id=1, epoch=0))
            await db.commit()
    return factory


async def _setup(factory, *, enforce: bool = True) -> str:
    """kafka-mcp-prod 배포 + 수집 + 승인 정책 + 에이전트 연결. 서비스 토큰을 돌려준다."""
    async with factory() as db:
        await service.seed_forge(db, by="admin")
        await service.create_deployment(db, s.DeploymentCreate(
            name="kafka-mcp-prod", server_name="kafka-mcp", environment="PROD", status="active",
            endpoint="http://kafka-mcp.example.com:8794/mcp"), created_by="alice")
        res = await service.collect_deployment(db, "kafka-mcp-prod", s.CollectRequest(),
                                               transport=_manifest_transport(KAFKA_MANIFEST))
        assert res.ok
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        tok = (await audit.issue_token(db, dep, by="alice")).token
        await policy.save_policy(db, "kafka-mcp-prod", s.PolicyUpdate(
            tools={"delete_topic": s.PolicyToolIn(blocked=True)},
            scopes=[s.ResourceScopeCreate(resource_type="topic", action="write", effect="allow", patterns=["app-*"])],
            policy_mode="enforce" if enforce else "observe"), by="alice")
        await agent_service.create_agent(db, agent_schemas.AIAgentCreate(name="cs.bot"))
        await agent_service.add_mcp_server(db, "cs.bot", agent_schemas.AIAgentMcpServerCreate(
            mcp_deployment_name="kafka-mcp-prod", allowed_groups=["read", "topics"]))
    return tok


async def _dep_updated_at(factory):
    async with factory() as db:
        return await db.scalar(select(mm.McpDeployment.updated_at).where(mm.McpDeployment.name == "kafka-mcp-prod"))


async def _agent_policy(factory):
    async with factory() as db:
        b = await policy_cache.get_bundle(db, "cs.bot")
        return b.policy_version, b.etag


async def _epoch(factory) -> int:
    async with factory() as db:
        return await db.scalar(select(am.PolicyEpoch.epoch).where(am.PolicyEpoch.id == 1))


# ---------------------------------------------------------------------------
# DEF-MCP-001
# ---------------------------------------------------------------------------


async def test_health_check_and_pull_keep_agent_policy_version():
    factory = await _factory()
    tok = await _setup(factory)
    before_updated = await _dep_updated_at(factory)
    before_version, before_etag = await _agent_policy(factory)
    before_epoch = await _epoch(factory)
    # SQLite CURRENT_TIMESTAMP 는 초 단위 — onupdate 가 돌았다면 값이 바뀌도록 1초 넘게 기다린다
    await asyncio.sleep(1.1)

    async with factory() as db:
        for _ in range(3):
            await service.health_check(db, "kafka-mcp-prod", transport=_health_transport(503))
    transport = httpx.ASGITransport(app=_bundle_app(factory))
    async with httpx.AsyncClient(transport=transport, base_url="http://catalog") as client:
        r = await client.get("/api/v1/mcp-deployments/kafka-mcp-prod/policy-bundle",
                             headers={"X-Argus-Ingest-Token": tok, "X-Argus-Instance-Id": "inst-1"})
        assert r.status_code == 200

    async with factory() as db:
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        assert dep.health_fail_count == 3 and dep.policy_pull_instance == "inst-1"
        kinds = {f.kind for f in (await policy.list_findings(db, deployment_name="kafka-mcp-prod",
                                                             status="unresolved")).items}
        assert "unhealthy" in kinds
    assert await _dep_updated_at(factory) == before_updated
    policy_cache.clear()  # 캐시가 아니라 다시 조립한 값으로 비교
    assert await _agent_policy(factory) == (before_version, before_etag)
    assert await _epoch(factory) == before_epoch


async def test_policy_change_still_moves_updated_at():
    factory = await _factory()
    await _setup(factory)
    before = await _dep_updated_at(factory)
    await asyncio.sleep(1.1)
    async with factory() as db:
        await service.update_deployment(db, "kafka-mcp-prod", s.DeploymentUpdate(endpoint="http://kafka-mcp.example.com:9999/mcp"))
    assert await _dep_updated_at(factory) != before


async def test_record_pull_throttled():
    factory = await _factory(with_epoch=False)
    await _setup(factory)
    async with factory() as db:
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        assert bundle.record_pull(dep, etag='"abc"', instance_id="i1")
        await db.commit()
        # 같은 버전 · 인스턴스를 1분 안에 다시 받으면 기록하지 않는다
        assert not bundle.record_pull(dep, etag='"abc"', instance_id="i1")
        assert bundle.record_pull(dep, etag='"abd"', instance_id="i1")
        assert bundle.record_pull(dep, etag='"abd"', instance_id="i2")


# ---------------------------------------------------------------------------
# DEF-MCP-002
# ---------------------------------------------------------------------------


def _count_selects(engine) -> list[str]:
    seen: list[str] = []

    def before(conn, cursor, statement, params, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            seen.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", before)
    return seen


async def test_policy_bundle_cached_until_epoch_changes():
    factory = await _factory()
    tok = await _setup(factory)
    url = "/api/v1/mcp-deployments/kafka-mcp-prod/policy-bundle"
    transport = httpx.ASGITransport(app=_bundle_app(factory))
    async with httpx.AsyncClient(transport=transport, base_url="http://catalog") as client:
        r = await client.get(url, headers={"X-Argus-Ingest-Token": tok})
        etag = r.headers["etag"]
        body = r.content
        async with factory() as db:
            dep = await service._get_deployment(db, "kafka-mcp-prod")
            assert bundle.bundle_etag(await bundle.build_bundle(db, dep)) == etag  # 캐시 본문 = 새로 조립한 본문
        selects = _count_selects(factory.kw["bind"])
        r304 = await client.get(url, headers={"X-Argus-Ingest-Token": tok, "If-None-Match": etag})
        assert r304.status_code == 304 and r304.headers["etag"] == etag
        # 배포 조회 + 세대 조회만 (번들 조립 쿼리 없음, pull 기록은 1분 안이라 생략)
        assert len(selects) <= 3, selects
        r2 = await client.get(url, headers={"X-Argus-Ingest-Token": tok})
        assert r2.content == body and r2.headers["etag"] == etag

        # 에이전트 허용 범위가 바뀌면(세대 증가) 새 번들
        async with factory() as db:
            link = (await db.execute(select(am.AIAgentMcpServer))).scalars().first()
            await agent_service.update_mcp_server(db, "cs.bot", link.id, agent_schemas.AIAgentMcpServerUpdate(
                allowed_groups=["read"]))
        r3 = await client.get(url, headers={"X-Argus-Ingest-Token": tok, "If-None-Match": etag})
        assert r3.status_code == 200 and r3.headers["etag"] != etag
        assert r3.json()["agents"]["cs.bot"]["allowed_groups"] == ["read"]

        # 에이전트 리소스 범위(catalog_mcp_resource_scopes)도 세대를 올린다
        async with factory() as db:
            await service.put_agent_scopes(db, "kafka-mcp-prod", link.id, [
                s.ResourceScopeCreate(resource_type="topic", action="read", effect="deny", patterns=["secret-*"])])
        r4 = await client.get(url, headers={"X-Argus-Ingest-Token": tok})
        assert r4.json()["agents"]["cs.bot"]["resource_scopes"][0]["patterns"] == ["secret-*"]


async def test_uncommitted_policy_change_bypasses_cache():
    factory = await _factory()
    await _setup(factory)
    async with factory() as db:
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        _, etag = await bundle.cached_bundle(db, dep)
        dep.approved_version = "9.9.9"
        await db.flush()
        body, etag2 = await bundle.cached_bundle(db, dep)
        assert body["approved_version"] == "9.9.9" and etag2 != etag
        await db.rollback()
    async with factory() as db:
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        assert (await bundle.cached_bundle(db, dep))[1] == etag


async def test_agent_links_query_count_independent_of_link_count():
    factory = await _factory(with_epoch=False)
    await _setup(factory)
    async with factory() as db:
        for i in range(2):
            await service.create_deployment(db, s.DeploymentCreate(
                name=f"kafka-mcp-dev{i}", server_name="kafka-mcp", environment="DEV", status="active"))
        for i in range(2):
            await agent_service.add_mcp_server(db, "cs.bot", agent_schemas.AIAgentMcpServerCreate(
                mcp_deployment_name=f"kafka-mcp-dev{i}"))
    async with factory() as db:
        links = list((await db.execute(select(am.AIAgentMcpServer).order_by(am.AIAgentMcpServer.id))).scalars().all())
        one = await service.effective_tools_for_links(db, links[:1])
        selects = _count_selects(factory.kw["bind"])
        many = await service.effective_tools_for_links(db, links)
        n_many = len(selects)
        selects.clear()
        await service.effective_tools_for_links(db, links[:1])
        assert n_many == len(selects), (n_many, len(selects))
        assert [e.name for e, _ in many[links[0].id]] == [e.name for e, _ in one[links[0].id]]
        assert all(row is not None for _, row in many[links[0].id])
        enriched = await service.enrich_agent_links(db, links)
        assert enriched[0]["effective_tool_count"] == len(many[links[0].id])
        b = await agent_service.get_policy_bundle(db, "cs.bot")
        assert {m.deployment for m in b.allowed_mcp_servers} == {"kafka-mcp-prod", "kafka-mcp-dev0", "kafka-mcp-dev1"}


# ---------------------------------------------------------------------------
# DEF-MCP-003 / 004
# ---------------------------------------------------------------------------


def _line(minute: int, tool: str, topic: str, **extra) -> dict:
    return {"ts": _ts(minute), "session": "s1", "tool": tool, "user": "u", "args": {"topic": topic}, "ok": True,
            **extra}


async def test_ingest_increments_violation_findings_without_full_reevaluation(monkeypatch):
    factory = await _factory(with_epoch=False)
    await _setup(factory, enforce=False)

    async def _no_full(*a, **k):
        raise AssertionError("ingest 가 전체 finding 재계산을 불렀다")

    async with factory() as db:
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        monkeypatch.setattr(policy, "compute_findings", _no_full)
        r = await audit.ingest(db, dep, s.AuditIngestRequest(events=[
            _line(0, "create_topic", "payments"), _line(1, "create_topic", "orders-x"),
            _line(2, "delete_topic", "app-a"), _line(3, "create_topic", "app-ok"),
        ]), via="token")
        assert (r.inserted, r.violations, r.purged) == (4, 3, 0), r
        r = await audit.ingest(db, dep, s.AuditIngestRequest(events=[_line(4, "create_topic", "payments2")]),
                               via="token")
        assert r.violations == 1
        monkeypatch.undo()
        found = {f.subject: f for f in (await policy.list_findings(
            db, deployment_name="kafka-mcp-prod", kind="audit_policy_violation")).items}
        assert found["create_topic:deny"].detail["count"] == 3
        assert found["delete_topic:blocked"].detail["count"] == 1 and found["delete_topic:blocked"].severity == "critical"
        assert "3건" in found["create_topic:deny"].title
        # 전체 재계산은 같은 건수를 낸다
        await policy.evaluate_findings(db, dep)
        await db.commit()
        found2 = {f.subject: f for f in (await policy.list_findings(
            db, deployment_name="kafka-mcp-prod", kind="audit_policy_violation")).items}
        assert found2["create_topic:deny"].detail["count"] == 3 and found2["create_topic:deny"].status == "open"


async def test_finding_insert_tolerates_existing_row():
    factory = await _factory(with_epoch=False)
    await _setup(factory, enforce=False)
    async with factory() as db:
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        f = policy._finding("unhealthy", "health", "medium", "x", {"fail_count": 3})
        fp = next(iter(f))
        now = datetime.now(timezone.utc)
        row, inserted = await policy._open_new(db, dep, fp, f[fp], now)
        assert inserted and row is not None
        # 다른 요청이 먼저 넣은 상황 — 겹쳐도 예외 없이 기존 행
        row2, inserted2 = await policy._open_new(db, dep, fp, f[fp], now)
        assert not inserted2 and row2.id == row.id


async def test_concurrent_ingest_same_events():
    factory = await _factory(with_epoch=False)
    await _setup(factory, enforce=False)
    lines = [_line(i, "create_topic", f"x-{i}") for i in range(30)]
    async with factory() as db:
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        r1 = await audit.ingest(db, dep, s.AuditIngestRequest(events=lines[:20]), via="token")
        # 중복 확인 뒤에 다른 요청이 같은 행을 넣은 경우를 흉내 — 해시 조회를 비워 INSERT 단계 충돌을 만든다
        orig = db.execute

        async def _no_existing(stmt, *a, **k):
            text = str(stmt)
            if "event_hash" in text and text.lstrip().upper().startswith("SELECT"):
                return await orig(select(mm.McpAuditEvent.event_hash).where(mm.McpAuditEvent.id < 0))
            return await orig(stmt, *a, **k)

        db.execute = _no_existing
        try:
            r2 = await audit.ingest(db, dep, s.AuditIngestRequest(events=lines), via="token")
        finally:
            db.execute = orig
        assert r1.inserted == 20 and r2.inserted == 10 and r2.duplicates == 20, r2
        total = (await audit.list_events(db, dep, page_size=200)).total
        assert total == 30


async def test_ingest_rejects_over_max_events():
    factory = await _factory(with_epoch=False)
    await _setup(factory, enforce=False)
    async with factory() as db:
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        jsonl = "\n".join(json.dumps(_line(0, "create_topic", f"t{i}")) for i in range(audit.MAX_EVENTS + 1))
        with pytest.raises(ValueError):
            await audit.ingest(db, dep, s.AuditIngestRequest(jsonl=jsonl), via="token")


async def test_daily_purges_in_batches_and_skips_recent_reevaluation(monkeypatch):
    factory = await _factory(with_epoch=False)
    await _setup(factory, enforce=False)
    monkeypatch.setattr("app.core.database.async_session", factory)
    old = datetime.now(timezone.utc) - timedelta(days=400)
    async with factory() as db:
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        # 실행 이력은 id 순서 = 기록 순서 — 오래된 이력 7건 뒤에 최근 이력 1건
        await db.execute(delete(mm.McpSyncLog))
        for i in range(7):
            db.add(mm.McpAuditEvent(deployment_id=dep.id, ts=old, tool_name="create_topic", event_hash=f"h{i}",
                                    ok=True))
            db.add(mm.McpSyncLog(mcp_server_id=dep.mcp_server_id, deployment_id=dep.id, kind="health", ok=True,
                                 created_at=old))
            await db.flush()
        db.add(mm.McpSyncLog(mcp_server_id=dep.mcp_server_id, deployment_id=dep.id, kind="health", ok=True))
        await db.commit()
        server_id = dep.mcp_server_id
    monkeypatch.setattr(scheduler, "PURGE_BATCH", 3)
    # 방금 재계산한 배포(_setup 의 정책 저장)는 건너뛴다
    r = await scheduler.run_daily()
    assert r["purged"] == 7 and r["evaluated"] == 0 and r["sync_log_purged"] == 7, r
    async with factory() as db:
        left = (await db.execute(select(mm.McpSyncLog).where(mm.McpSyncLog.mcp_server_id == server_id))).scalars().all()
        assert len(left) == 1  # 보존 기간 안의 이력은 남는다
        await db.execute(update(mm.McpDeployment).values(
            findings_evaluated_at=datetime.now(timezone.utc) - timedelta(days=2)))
        await db.commit()
    r = await scheduler.run_daily()
    assert r["evaluated"] == 1 and r["purged"] == 0
    r = await scheduler.run_daily()
    assert r["evaluated"] == 0


# ---------------------------------------------------------------------------
# DEF-MCP-005
# ---------------------------------------------------------------------------


async def test_tick_runs_bounded_parallel_with_timeout(monkeypatch):
    running = 0
    peak = 0
    done: list[str] = []

    async def fake(name: str) -> None:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        try:
            await asyncio.sleep(5 if name == "slow" else 0.05)
            done.append(name)
        finally:
            running -= 1

    async def due():
        return ["slow"], [f"d{i}" for i in range(20)]

    async def nothing(*a, **k):
        return 0

    monkeypatch.setattr(scheduler, "_due", due)
    monkeypatch.setattr(scheduler, "run_collect", fake)
    monkeypatch.setattr(scheduler, "run_health", fake)
    monkeypatch.setattr(scheduler, "run_enforce_check", nothing)
    monkeypatch.setattr(scheduler, "_last_daily", datetime.now(timezone.utc))
    monkeypatch.setattr(scheduler, "CONCURRENCY", 4)
    monkeypatch.setattr(scheduler, "DEPLOYMENT_TIMEOUT", 0.3)
    started = asyncio.get_running_loop().time()
    await scheduler.tick()
    elapsed = asyncio.get_running_loop().time() - started
    assert peak == 4 and "slow" not in done and len(done) == 20
    assert elapsed < 2.0


# ---------------------------------------------------------------------------
# DEF-MCP-006
# ---------------------------------------------------------------------------


async def test_global_audit_list_total_capped(monkeypatch):
    factory = await _factory(with_epoch=False)
    await _setup(factory, enforce=False)
    async with factory() as db:
        dep = await service._get_deployment(db, "kafka-mcp-prod")
        await audit.ingest(db, dep, s.AuditIngestRequest(events=[_line(i, "create_topic", f"t{i}") for i in range(12)]),
                           via="token")
        monkeypatch.setattr(audit, "GLOBAL_COUNT_CAP", 10)
        g = await audit.list_events(db, None, page_size=5)
        assert g.total == 10 and g.total_capped and len(g.items) == 5
        d = await audit.list_events(db, dep, page_size=5)
        assert d.total == 12 and not d.total_capped
        ov = await service.get_control_overview(db)
        assert len(ov.recent_calls) == 12


def test_observed_columns_match_policy_cache():
    """배포 관측 컬럼 목록은 정책 세대(policy_cache)와 updated_at 유지(models)가 같아야 한다."""
    assert policy_cache.OBSERVED_COLUMNS["catalog_mcp_deployments"] == mm.DEPLOYMENT_OBSERVED_COLUMNS
    assert "catalog_mcp_resource_scopes" in policy_cache.WATCHED_TABLES
