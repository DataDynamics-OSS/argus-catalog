# SPDX-License-Identifier: Apache-2.0
"""AI 에이전트 목록 · 통계 · 리니지 · 훅 이벤트 · 미등록 에이전트 기록의 대용량 대비(DEF-AGT-004, TODO-AGT-002).

실행:
    cd backend
    pytest tests/test_agent_catalog_scale.py
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import func, select

from app.agents import discovery, governance, metering, policy_cache, service
from app.agents import schemas as s
from app.agents.models import (
    AIAgent,
    AIAgentDiscovery,
    AIAgentEval,
    AIAgentHookEvent,
    AIAgentLineage,
    AIAgentTool,
    PolicyEpoch,
)
from app.core.database import Base
from app.usermgr.models import ArgusRole, ArgusUser
from tests.test_agent_manifest import _make_factory

UTC = dt.timezone.utc


async def _factory(with_epoch: bool = False):
    factory = await _make_factory()
    async with factory() as db:
        if with_epoch:
            conn = await db.connection()
            await conn.run_sync(lambda c: Base.metadata.tables["catalog_policy_epoch"].create(c, checkfirst=True))
            db.add(PolicyEpoch(id=1, epoch=0))
        role = ArgusRole(role_id="argus-user", name="사용자")
        db.add(role)
        await db.flush()
        for username, status in (("alice", "active"), ("carol", "inactive")):
            db.add(ArgusUser(username=username, email=f"{username}@corp.example", first_name=username, last_name="k",
                             password_hash="x", status=status, role_id=role.id))
        await db.commit()
    return factory


@pytest.fixture(autouse=True)
def _clear_caches():
    governance.clear_cache()
    policy_cache.clear()
    yield
    governance.clear_cache()
    policy_cache.clear()


def _agent(i: int, **kw) -> AIAgent:
    base = dict(
        name=f"ag-{i:03d}", urn=f"ag-{i:03d}.agent", status="active" if i % 2 else "draft",
        owner_email="alice@corp.example" if i % 3 else "carol@corp.example", department=f"d{i % 3}",
        category="chat", usage_count=(i * 7) % 5, framework="langgraph" if i % 2 else None,
        updated_at=dt.datetime(2026, 1, 1, tzinfo=UTC) + dt.timedelta(minutes=(i * 13) % 17),
        last_invoked_at=None if i % 4 == 0 else dt.datetime(2026, 2, 1, tzinfo=UTC) + dt.timedelta(hours=i % 6),
    )
    base.update(kw)
    return AIAgent(**base)


async def _seed(factory, n: int = 23) -> None:
    async with factory() as db:
        for i in range(n):
            db.add(_agent(i))
        await db.flush()
        ids = (await db.execute(select(AIAgent.id).order_by(AIAgent.id))).scalars().all()
        for k, aid in enumerate(ids):
            if k % 5 == 0:
                db.add(AIAgentTool(agent_id=aid, name="t", risk="high" if k % 10 == 0 else None, requires_approval=False))
        await db.commit()


async def _reference(factory, sort: str | None) -> list[str]:
    """예전 방식(전체를 읽어 Python 에서 정렬)의 결과 — SQL 정렬과 같아야 한다."""
    async with factory() as db:
        agents = list((await db.execute(select(AIAgent))).scalars().all())
        facts = await governance.facts_for(db, agents)
        return [a.name for a in governance.filter_and_sort(agents, facts, sort=sort)]


# ---------------------------------------------------------------------------
# 목록
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("sort", [None, "updated", "-updated", "name", "-name", "usage", "-usage",
                                  "last_invoked", "-last_invoked", "bogus"])
async def test_sql_sorted_pages_match_python_order(sort):
    factory = await _factory()
    await _seed(factory)
    expected = await _reference(factory, sort)
    assert not governance.needs_facts(sort=sort)
    got: list[str] = []
    async with factory() as db:
        for page in (1, 2, 3):
            res = await service.list_agents(db, page=page, page_size=10, sort=sort)
            assert res.total == 23
            got += [a.name for a in res.items]
            assert all(a.completeness is not None and a.owner_state for a in res.items)
    assert got == expected


@pytest.mark.parametrize("query", [
    dict(sort="completeness"), dict(sort="-risk"), dict(risk="high"), dict(owner_state="attention"),
    dict(incomplete=True, sort="name"), dict(owner_state="inactive", sort="usage"),
])
async def test_fact_filters_use_cached_facts_and_page(query):
    factory = await _factory(with_epoch=True)
    await _seed(factory)
    async with factory() as db:
        agents = list((await db.execute(select(AIAgent))).scalars().all())
        facts = await governance.facts_for(db, agents)
        expected = [a.name for a in governance.filter_and_sort(agents, facts, **query)]
    assert governance.needs_facts(**query)
    async with factory() as db:
        first = await service.list_agents(db, page=1, page_size=5, **query)
        second = await service.list_agents(db, page=2, page_size=5, **query)
    assert first.total == len(expected)
    assert [a.name for a in first.items + second.items] == expected[:10]


async def test_fact_cache_invalidated_by_policy_eval_and_user_changes():
    factory = await _factory(with_epoch=True)
    async with factory() as db:
        db.add(_agent(1, description="충분히 긴 설명 문장입니다 정말로요 그렇습니다"))
        await db.commit()

    async def facts():
        async with factory() as db:
            return (await governance.all_facts(db))

    f = await facts()
    (aid,) = f
    assert f[aid][0].max_risk is None and "evaluation" in f[aid][0].missing and f[aid][0].owner_state == "ok"
    assert await facts() is f  # 그대로면 캐시

    async with factory() as db:  # 도구 추가 → 정책 세대가 올라 다시 계산
        await service.add_tool(db, "ag-001", s.AIAgentToolCreate(name="rm", risk="critical"))
    f = await facts()
    assert f[aid][0].max_risk == "critical"

    async with factory() as db:  # 평가 추가 → 서명(평가 최대 id)이 바뀜
        db.add(AIAgentEval(agent_id=aid, eval_type="accuracy", metric_key="acc", metric_value=0.9))
        await db.commit()
    f = await facts()
    assert "evaluation" not in f[aid][0].missing

    async with factory() as db:  # 소유자 비활성화 → 서명(활성 사용자 수)이 바뀜
        u = (await db.execute(select(ArgusUser).where(ArgusUser.username == "alice"))).scalars().one()
        u.status = "inactive"
        await db.commit()
    assert (await facts())[aid][0].owner_state == "inactive"


async def test_new_agent_after_cache_is_still_listed():
    factory = await _factory(with_epoch=True)
    await _seed(factory, 3)
    async with factory() as db:
        assert (await service.list_agents(db, sort="completeness")).total == 3
    # 세대를 올리지 않는 경로(원시 INSERT)로 생긴 에이전트도 목록에 계산 결과와 함께 나온다
    async with factory() as db:
        await db.execute(AIAgent.__table__.insert().values(
            name="raw", urn="raw.agent", status="draft", version="0.1.0", usage_count=0, is_multi_agent=False,
            streaming=False, hitl_required=False, on_behalf_of=False, managed_by="ui"))
        await db.commit()
        res = await service.list_agents(db, sort="completeness", page_size=50)
    assert res.total == 4 and "raw" in [a.name for a in res.items]


# ---------------------------------------------------------------------------
# 통계
# ---------------------------------------------------------------------------


async def test_stats_counts_and_groups():
    factory = await _factory()
    await _seed(factory, 10)
    async with factory() as db:
        st = await service.get_stats(db)
        agents = list((await db.execute(select(AIAgent))).scalars().all())
    assert st.total_agents == 10
    assert st.active_agents == sum(1 for a in agents if a.status == "active")
    assert st.total_invocations == sum(a.usage_count for a in agents)
    assert {n.name: n.count for n in st.by_status} == {"active": 5, "draft": 5}
    assert {n.name: n.count for n in st.by_framework} == {"langgraph": 5}  # NULL 그룹 제외
    assert {n.name: n.count for n in st.by_category} == {"chat": 10}
    assert st.by_risk_tier == []
    assert st.unassessed_risk_count == 10
    assert st.risky_tool_agents == 1  # 첫 에이전트만 high 도구(승인 불필요)
    assert st.owner_attention_count == sum(1 for a in agents if a.owner_email.startswith("carol"))
    assert sum(r.agents for r in st.by_department) == 10


# ---------------------------------------------------------------------------
# 리니지
# ---------------------------------------------------------------------------


async def test_lineage_resolved_in_batches():
    factory = await _factory()
    await _seed(factory, 3)
    async with factory() as db:
        a0 = await db.scalar(select(AIAgent.id).where(AIAgent.name == "ag-000"))
        a1 = await db.scalar(select(AIAgent.id).where(AIAgent.name == "ag-001"))
        for ttype, ref in (("agent", "ag-001"), ("agent", "nope"), ("model", "m"), ("dataset", "ds"), ("api", "x"),
                           ("agent", "ag-001")):
            db.add(AIAgentLineage(agent_id=a0, target_type=ttype, target_ref=ref, relation="depends_on"))
        await db.commit()
        rows = (await db.execute(select(AIAgentLineage).order_by(AIAgentLineage.id))).scalars().all()
        out = await service._resolve_lineage(db, rows)
    assert [o.target_id for o in out] == [a1, None, None, None, None, a1]


# ---------------------------------------------------------------------------
# 훅 이벤트
# ---------------------------------------------------------------------------


def test_hook_event_composite_index_in_model():
    idx = {i.name: [c.name for c in i.columns] for i in AIAgentHookEvent.__table__.indexes}
    assert idx["idx_ai_agent_hook_agent_time"] == ["agent_id", "occurred_at"]


async def test_hook_event_ingest_and_retention_purge():
    factory = await _factory()
    async with factory() as db:
        db.add(_agent(1, log_retention_days=30))
        db.add(_agent(2))  # 보존 기간 없음 — 기본값(365일) 안이라 지우지 않는다
        await db.commit()
        ev = await service.ingest_hook_event(db, "ag-001", s.HookEventIngest(stage="access", decision="deny"))
        assert ev.id and ev.occurred_at and ev.decision == "deny"
        assert await service.ingest_hook_event(db, "missing", s.HookEventIngest(stage="access", decision="allow")) is None
        ids = dict((await db.execute(select(AIAgent.name, AIAgent.id))).all())
        old = dt.datetime.now(UTC) - dt.timedelta(days=40)
        for name in ("ag-001", "ag-002"):
            for _ in range(3):
                db.add(AIAgentHookEvent(agent_id=ids[name], stage="access", decision="allow", occurred_at=old))
        await db.commit()

    await metering.run_once(factory, do_purge=True)

    async with factory() as db:
        left = dict((await db.execute(
            select(AIAgentHookEvent.agent_id, func.count()).group_by(AIAgentHookEvent.agent_id))).all())
        assert left == {ids["ag-001"]: 1, ids["ag-002"]: 3}
        events = await service.list_hook_events(db, "ag-001")
        assert [e.id for e in events] == [ev.id]
        assert await service.purge_expired_hook_events(db) == 0


# ---------------------------------------------------------------------------
# 미등록 에이전트 기록
# ---------------------------------------------------------------------------


async def test_discovery_counts_are_atomic_upserts():
    factory = await _factory()
    async with factory() as db:
        assert await discovery.record(db, "shadow", "invocation", "svc", "web")
        assert await discovery.record(db, "shadow", "hook_event", "svc2", None)
    # 다른 요청이 먼저 같은 이름을 넣은 경우(동시 첫 기록) — INSERT … ON CONFLICT 가 더한다
    async with factory() as db:
        stmt = discovery._insert_or_count(metering._dialect(db), dict(
            name="shadow", first_seen_at=dt.datetime.now(UTC), last_seen_at=dt.datetime.now(UTC), seen_count=1,
            invocation_count=1, hook_event_count=0, reported_by="svc3", last_consumer=None, status="new"))
        await db.execute(stmt)
        await db.commit()
        row = (await db.execute(select(AIAgentDiscovery).where(AIAgentDiscovery.name == "shadow"))).scalars().one()
    assert (row.seen_count, row.invocation_count, row.hook_event_count) == (3, 2, 1)
    assert row.reported_by == "svc3" and row.last_consumer == "web"


def test_discovery_first_seen_index_in_model():
    assert AIAgentDiscovery.__table__.c.first_seen_at.index
