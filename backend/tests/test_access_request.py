# SPDX-License-Identifier: Apache-2.0
"""데이터셋 이용 신청 1-a(TODO-083) — 결재선 결정 · 신청 · 결재 · 취소 · 자동 승인. 자기완결형, in-memory SQLite.

Temporal 은 가짜 클라이언트로 바꾸고, 워크플로우가 부르는 액티비티를 테스트가 직접 불러 흐름을 재현한다.

실행:
    cd backend
    pytest tests/test_access_request.py
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
from app.access import activities, approvers, models, service
from app.access import router as access_router_mod
from app.access.policy import AccessPolicy, parse_policy
from app.audit import service as audit_service
from app.audit.models import AdminAuditLog
from app.change_mgmt import temporal_client
from app.change_mgmt.models import Consumer
from app.core.auth import TokenUser, get_current_user
from app.core.config import settings
from app.core.database import get_session
from app.notifications.models import UserNotification
from app.permissions.models import Permission
from app.settings.models import CatalogConfiguration
from app.usermgr.models import ArgusRole, ArgusUser

V1 = "/api/v1"


# ---------------------------------------------------------------------------
# 순수 로직
# ---------------------------------------------------------------------------

def test_required_roles() -> None:
    auto = {"PUBLIC"}
    assert approvers.required_roles("PUBLIC", False, "READ", auto) == []
    assert approvers.required_roles("PUBLIC", True, "READ", auto) == ["OWNER", "STEWARD", "SECURITY"]
    assert approvers.required_roles("PUBLIC", False, "EXPORT", auto) == ["OWNER", "STEWARD", "SECURITY"]
    assert approvers.required_roles("INTERNAL", False, "READ", auto) == ["OWNER"]
    assert approvers.required_roles("CONFIDENTIAL", False, "READ_MASKED", auto) == ["OWNER", "STEWARD"]
    assert approvers.required_roles("RESTRICTED", False, "READ", auto) == ["OWNER", "STEWARD", "SECURITY"]
    assert approvers.required_roles("PUBLIC", False, "READ", set()) == ["OWNER"]   # 자동 승인 끔


def test_build_chain_self_and_fallback() -> None:
    steps, excluded = approvers.build_chain(
        ["OWNER", "STEWARD", "SECURITY"],
        {"OWNER": ["kim", "lee", "kim"], "STEWARD": ["alice"], "SECURITY": []},
        requester="alice", admins=["root", "alice"])
    # 소유자 중복 제거, 스튜어드는 신청자뿐이라 건너뜀, 보안 담당은 후보가 없어 관리자 대결(신청자 제외)
    assert [(s.role, s.candidates, s.substitute_for) for s in steps] == [
        ("OWNER", ["kim", "lee"], None), ("ADMIN", ["root"], "SECURITY")]
    assert excluded == [{"name": "alice", "reason": "데이터 스튜어드 단계의 신청자 본인(자기 결재 금지)"}]
    # 관리자도 없으면 그 단계는 빠진다
    steps, _ = approvers.build_chain(["OWNER"], {"OWNER": []}, requester="alice", admins=[])
    assert steps == []


def test_pii_scope() -> None:
    cols = approvers.pii_columns([("email", "EMAIL"), ("amt", None)], '["phone"]')
    assert cols == {"email", "phone"}
    assert approvers.pii_in_scope("false", cols, None) is True          # 전체 범위 — 개인정보 컬럼이 있다
    assert approvers.pii_in_scope("false", set(), None) is False
    assert approvers.pii_in_scope("true", set(), None) is True
    assert approvers.pii_in_scope("true", cols, ["amt"]) is False        # 고른 컬럼에 개인정보 없음
    assert approvers.pii_in_scope("false", cols, ["amt", "email"]) is True


def test_parse_policy() -> None:
    p = parse_policy({})
    assert p.default_sensitivity == "INTERNAL" and p.auto_approve_sensitivities == {"PUBLIC"}
    assert p.max_valid_days("RESTRICTED", False) == 90 and p.max_valid_days("INTERNAL", True) == 90
    assert p.max_valid_days("CONFIDENTIAL", False) == 180 and p.step_due_days == 7 and p.fulfillment_required
    p = parse_policy({"access_default_sensitivity": "confidential", "access_auto_approve_sensitivities": "",
                      "access_security_approvers": "sec1, sec2", "access_max_days_by_sensitivity": "INTERNAL:30,BAD:1,RESTRICTED:x",
                      "access_step_due_days": "3", "access_fulfillment_required": "false"})
    assert p.default_sensitivity == "CONFIDENTIAL" and p.auto_approve_sensitivities == set()
    assert p.security_approvers == ["sec1", "sec2"] and p.max_days["INTERNAL"] == 30 and p.max_days["RESTRICTED"] == 90
    assert p.step_due_days == 3 and p.fulfillment_required is False
    assert p.effective_sensitivity(None) == "CONFIDENTIAL" and p.effective_sensitivity("public") == "PUBLIC"


def test_validate_period_and_conditions() -> None:
    today = date(2026, 11, 23)
    assert service.validate_period(None, None, 365, today) == (today, today + timedelta(days=90))
    assert service.validate_period(None, None, 30, today) == (today, today + timedelta(days=30))
    for args, msg in [((today - timedelta(days=1), None, 90), "오늘 이후"),
                      ((today, today, 90), "시작일보다 뒤"),
                      ((today, today + timedelta(days=91), 90), "최대 90일")]:
        with pytest.raises(service.AccessError) as ei:
            service.validate_period(*args, today=today)
        assert msg in ei.value.detail and ei.value.status == 422

    req = models.AccessRequest(valid_from=today, valid_until=today + timedelta(days=90), access_level="READ")
    from app.access.schemas import Conditions
    assert service.check_conditions(req, Conditions(valid_until=today + timedelta(days=30), access_level="READ_MASKED")) == {
        "valid_until": "2026-12-23", "access_level": "READ_MASKED"}
    for cond in (None, Conditions(), Conditions(valid_until=today + timedelta(days=120)), Conditions(access_level="EXPORT")):
        with pytest.raises(service.AccessError):
            service.check_conditions(req, cond)
    service.apply_conditions(req, {"valid_until": "2026-12-23", "access_level": "READ_MASKED"})
    assert req.valid_until == date(2026, 12, 23) and req.access_level == "READ_MASKED"


def test_grant_state() -> None:
    today = date(2026, 11, 23)
    g = models.DatasetGrant(status="ACTIVE", valid_until=today + timedelta(days=30))
    assert service.grant_state(g, today) == "ACTIVE"
    g.valid_until = today + timedelta(days=7)
    assert service.grant_state(g, today) == "EXPIRING"
    g.valid_until = today - timedelta(days=1)
    assert service.grant_state(g, today) == "NONE"
    assert service.grant_state(models.DatasetGrant(status="PENDING_FULFILLMENT", valid_until=today), today) == "PENDING"
    assert service.grant_state(None, today) == "NONE"


# ---------------------------------------------------------------------------
# HTTP + 액티비티 흐름
# ---------------------------------------------------------------------------

class FakeHandle:
    def __init__(self, client, wid):
        self.client, self.wid = client, wid

    async def signal(self, name, arg=None):
        self.client.signals.append((self.wid, name, arg))


class FakeTemporal:
    def __init__(self):
        self.started: list = []
        self.signals: list = []
        self.fail_start = False

    async def start_workflow(self, fn, inp, id, task_queue):
        if self.fail_start:
            from temporalio.service import RPCError, RPCStatusCode
            raise RPCError("down", RPCStatusCode.UNAVAILABLE, b"")
        self.started.append((id, inp))

    def get_workflow_handle(self, wid):
        return FakeHandle(self, wid)


def _tu(name: str, admin: bool = False) -> TokenUser:
    return TokenUser(sub=name, username=name, roles=[settings.auth_keycloak_admin_role] if admin else ["argus-user"])


@pytest.fixture
def env(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _init() -> dict:
        async with engine.begin() as conn:
            for t in ("catalog_datasources", "catalog_datasets", "catalog_owners", "catalog_dataset_schemas"):
                await conn.run_sync(lambda sc, t=t: cm.Base.metadata.tables[t].create(sc, checkfirst=True))
            for m in (Consumer, models.AccessRequest, models.AccessApprovalStep, models.DatasetGrant, UserNotification,
                      Permission, CatalogConfiguration, AdminAuditLog, ArgusRole, ArgusUser):
                await conn.run_sync(lambda sc, m=m: m.__table__.create(sc, checkfirst=True))
        async with factory() as db:
            role = ArgusRole(role_id="argus-user", name="User")
            admin_role = ArgusRole(role_id=settings.auth_keycloak_admin_role, name="Admin")
            db.add_all([role, admin_role])
            await db.flush()
            for name, r, dept in (("alice", role, "마케팅팀"), ("owner1", role, "영업기획팀"), ("stew", role, None),
                                  ("root", admin_role, None), ("sec1", role, None)):
                db.add(ArgusUser(username=name, email=f"{name}@x", first_name=name, last_name=name, password_hash="x",
                                 status="active", role_id=r.id, department=dept))
            src = cm.Datasource(datasource_id="d1", name="dw", type="hive", origin="PROD")
            db.add(src)
            await db.flush()
            ids = {}
            for key, sens, pii in (("internal", "INTERNAL", None), ("public", "PUBLIC", None),
                                   ("restricted", "RESTRICTED", None), ("unset", None, None)):
                d = cm.Dataset(urn=f"urn:argus:dataset:d1:{key}", name=key, datasource_id=src.id, origin="PROD", status="active",
                               sensitivity=sens, contains_pii=pii, created_by="creator")
                db.add(d)
                await db.flush()
                ids[key] = d.id
                db.add(cm.Owner(dataset_id=d.id, owner_name="홍길동 (owner1)", owner_type="BUSINESS_OWNER"))
                db.add(cm.DatasetSchema(dataset_id=d.id, field_path="amt", field_type="DECIMAL", nullable="true", ordinal=0))
                db.add(cm.DatasetSchema(dataset_id=d.id, field_path="email", field_type="STRING", nullable="true", ordinal=1,
                                        pii_type="EMAIL"))
            db.add(CatalogConfiguration(category="access", config_key="access_security_approvers", config_value="sec1"))
            await db.commit()
            return ids

    ids = asyncio.run(_init())
    fake = FakeTemporal()
    up = {"ok": True}

    async def _ensure():
        return up["ok"]

    monkeypatch.setattr(temporal_client, "ensure_connected", _ensure)
    monkeypatch.setattr(temporal_client, "get_client", lambda: fake)
    monkeypatch.setattr(activities, "async_session_factory", factory)
    monkeypatch.setattr(audit_service, "audit_session_factory", factory)
    monkeypatch.setattr(settings, "auth_type", "local")

    app = FastAPI()
    app.include_router(access_router_mod.router, prefix=V1)

    async def _session():
        async with factory() as db:
            yield db

    who: dict = {"user": _tu("alice")}
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_current_user] = lambda: who["user"]
    yield TestClient(app), who, ids, factory, fake, up
    asyncio.run(engine.dispose())


def _body(ds_id: int, **kw) -> dict:
    return {"dataset_id": ds_id, "purpose": "월간 매출 리포트 자동화에 씁니다", "usage": "REPORTING", **kw}


def test_request_approve_flow(env) -> None:
    c, who, ids, factory, fake, _up = env
    ds = ids["internal"]

    pol = c.get(f"{V1}/access/datasets/{ds}/policy", params={"columns": "amt"}).json()
    assert pol["my_status"] == "NONE" and pol["sensitivity"] == "INTERNAL" and not pol["auto_approve"]
    assert [(s["role"], s["candidates"]) for s in pol["chain"]] == [("OWNER", ["owner1"])]

    r = c.post(f"{V1}/access/requests", json=_body(ds, columns=["amt"]))
    assert r.status_code == 201, r.text
    req = r.json()
    assert req["status"] == "SUBMITTED" and req["req_code"].startswith("AR-") and req["requester_department"] == "마케팅팀"
    assert [s["candidates"] for s in req["steps"]] == [["owner1"]]
    wid, inp = fake.started[-1]
    assert wid == f"access-{req['req_code']}" and inp.step_orders == [1] and inp.due_days == 7

    # 진행 중 신청이 있으면 다시 신청할 수 없다
    assert c.post(f"{V1}/access/requests", json=_body(ds)).status_code == 409

    asyncio.run(activities.access_open_step(req["id"], 1, 7))
    who["user"] = _tu("owner1")
    inbox = c.get(f"{V1}/access/inbox").json()
    assert [i["id"] for i in inbox] == [req["id"]] and inbox[0]["current_step"] == 1
    assert c.get(f"{V1}/access/inbox/count").json() == {"count": 1}

    # 신청자 · 다른 사람은 결재할 수 없고, 반려는 사유가 필요하고, 조건부 승인은 줄이기만
    who["user"] = _tu("alice")
    assert c.post(f"{V1}/access/requests/{req['id']}/decision", json={"decision": "APPROVED"}).status_code == 403
    who["user"] = _tu("owner1")
    assert c.post(f"{V1}/access/requests/{req['id']}/decision", json={"decision": "REJECTED"}).status_code == 422
    assert c.post(f"{V1}/access/requests/{req['id']}/decision",
                  json={"decision": "CONDITIONAL", "conditions": {"access_level": "EXPORT"}}).status_code == 422
    until = (date.fromisoformat(req["valid_until"]) - timedelta(days=30)).isoformat()
    r = c.post(f"{V1}/access/requests/{req['id']}/decision",
               json={"decision": "CONDITIONAL", "comment": "기간 단축", "conditions": {"valid_until": until}})
    assert r.status_code == 202, r.text
    _wid, name, sig = fake.signals[-1]
    assert name == "submit_decision" and sig.step_order == 1 and sig.decided_by == "owner1"
    assert json.loads(sig.conditions_json) == {"valid_until": until}

    # 워크플로우가 하는 일을 재현: 결정 기록 → 승인 마무리
    asyncio.run(activities.access_record_decision(req["id"], 1, "CONDITIONAL", "기간 단축", "owner1", sig.conditions_json))
    asyncio.run(activities.access_finish(req["id"], "APPROVED"))

    who["user"] = _tu("alice")
    done = c.get(f"{V1}/access/requests/{req['id']}").json()
    assert done["status"] == "APPROVED" and done["valid_until"] == until and done["steps"][0]["decision"] == "CONDITIONAL"
    assert done["grant"]["status"] == "PENDING_FULFILLMENT" and done["grant"]["columns"] == ["amt"]
    mine = c.get(f"{V1}/access/grants").json()
    assert [(g["dataset_name"], g["status"]) for g in mine] == [("internal", "PENDING_FULFILLMENT")]
    assert c.get(f"{V1}/access/datasets/status", params={"ids": f"{ds},{ids['public']}"}).json() == {
        str(ds): "PENDING", str(ids["public"]): "NONE"}

    async def _notes():
        async with factory() as db:
            return [(n.recipient, n.link) for n in (await db.execute(select(UserNotification))).scalars()]
    notes = asyncio.run(_notes())
    assert ("owner1", service.APPROVER_LINK) in notes and ("alice", f"/portal/my/requests/{req['id']}") in notes

    # 남은 볼 수 없음: 관계없는 사람에게는 404
    who["user"] = _tu("stranger")
    assert c.get(f"{V1}/access/requests/{req['id']}").status_code == 404


def test_auto_approve_and_owner(env) -> None:
    c, who, ids, _f, fake, _up = env
    # PUBLIC · 개인정보 컬럼 밖 · 조회 → 결재 없이 승인
    r = c.post(f"{V1}/access/requests", json=_body(ids["public"], columns=["amt"]))
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "APPROVED" and r.json()["steps"] == [] and r.json()["grant"]["status"] == "PENDING_FULFILLMENT"
    assert fake.started == []
    # 같은 수준 이상 권한이 있으면 409(연장 신청으로)
    assert c.post(f"{V1}/access/requests", json=_body(ids["public"], columns=["amt"])).status_code == 409
    # 전체 범위면 개인정보 컬럼이 들어가 3단계
    pol = c.get(f"{V1}/access/datasets/{ids['public']}/policy").json()
    assert pol["pii_in_scope"] and [s["role"] for s in pol["chain"]] == ["OWNER", "ADMIN", "SECURITY"]
    # 소유자는 신청하지 않는다
    who["user"] = _tu("owner1")
    assert c.post(f"{V1}/access/requests", json=_body(ids["internal"])).status_code == 409


def test_restricted_chain_and_period(env) -> None:
    c, _who, ids, _f, _fake, _up = env
    pol = c.get(f"{V1}/access/datasets/{ids['restricted']}/policy", params={"columns": "amt"}).json()
    # 스튜어드가 없어 관리자 대결, 보안 담당은 설정 값
    assert [(s["role"], s["candidates"], s["substitute_for"]) for s in pol["chain"]] == [
        ("OWNER", ["owner1"], None), ("ADMIN", ["root"], "STEWARD"), ("SECURITY", ["sec1"], None)]
    assert pol["max_valid_days"] == 90
    far = (date.today() + timedelta(days=120)).isoformat()
    r = c.post(f"{V1}/access/requests", json=_body(ids["restricted"], columns=["amt"], valid_until=far))
    assert r.status_code == 422 and "최대 90일" in r.json()["detail"]
    assert c.post(f"{V1}/access/requests", json=_body(ids["restricted"], columns=["nope"])).status_code == 422
    # 민감도 미지정은 INTERNAL 로
    pol = c.get(f"{V1}/access/datasets/{ids['unset']}/policy", params={"columns": "amt"}).json()
    assert pol["sensitivity"] == "INTERNAL" and pol["sensitivity_defaulted"] is True


def test_cancel_and_temporal_down(env) -> None:
    c, who, ids, factory, fake, up = env
    req = c.post(f"{V1}/access/requests", json=_body(ids["internal"], columns=["amt"])).json()
    who["user"] = _tu("owner1")
    assert c.post(f"{V1}/access/requests/{req['id']}/cancel").status_code == 404   # 신청자 · 관리자만
    who["user"] = _tu("alice")
    assert c.post(f"{V1}/access/requests/{req['id']}/cancel", json={"reason": "필요 없어짐"}).status_code == 202
    assert fake.signals[-1][1] == "cancel"
    asyncio.run(activities.access_finish(req["id"], "CANCELLED"))
    assert c.get(f"{V1}/access/requests/{req['id']}").json()["status"] == "CANCELLED"
    assert c.post(f"{V1}/access/requests/{req['id']}/cancel").status_code == 409

    # Temporal 이 내려가 있으면 503 이고 신청이 남지 않는다
    up["ok"] = False
    r = c.post(f"{V1}/access/requests", json=_body(ids["internal"], columns=["amt"]))
    assert r.status_code == 503
    up["ok"] = True
    fake.fail_start = True
    assert c.post(f"{V1}/access/requests", json=_body(ids["internal"], columns=["amt"])).status_code == 503

    async def _count():
        async with factory() as db:
            return len((await db.execute(select(models.AccessRequest))).scalars().all())
    assert asyncio.run(_count()) == 1      # 취소한 첫 신청만
    mine = c.get(f"{V1}/access/requests").json()
    assert [m["status"] for m in mine] == ["CANCELLED"]
    assert c.get(f"{V1}/access/requests", params={"mine": "false"}).status_code == 403


# ---------------------------------------------------------------------------
# 워크플로우 — Temporal 테스트 서버(시간 건너뛰기), 액티비티는 기록만 하는 가짜
# ---------------------------------------------------------------------------

def _workflow_case(signals, step_orders=(1, 2), due_days=7):
    """신호를 보내며 워크플로우를 돌리고 (결과, 액티비티 호출 기록) 을 돌려준다. 서버를 못 띄우면 skip."""
    from temporalio import activity
    from temporalio.worker import Worker

    from app.access.workflow import AccessDecisionSignal, AccessRequestWorkflow, AccessWorkflowInput

    calls: list = []

    @activity.defn(name="access_open_step")
    async def open_step(request_id: int, step_order: int, due: int) -> None:
        calls.append(("open", step_order))

    @activity.defn(name="access_record_decision")
    async def record(request_id, step_order, decision, comment, decided_by, conditions_json) -> None:
        calls.append(("record", step_order, decision))

    @activity.defn(name="access_finish")
    async def finish(request_id, outcome, reason=None) -> None:
        calls.append(("finish", outcome, reason))

    async def run():
        from temporalio.testing import WorkflowEnvironment

        try:
            env = await WorkflowEnvironment.start_time_skipping()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"Temporal 테스트 서버 사용 불가: {e}")
        async with env:
            async with Worker(env.client, task_queue="tq", workflows=[AccessRequestWorkflow],
                              activities=[open_step, record, finish]):
                h = await env.client.start_workflow(
                    AccessRequestWorkflow.run, AccessWorkflowInput(request_id=1, step_orders=list(step_orders), due_days=due_days),
                    id="access-test", task_queue="tq")
                for s in signals:
                    if s == "cancel":
                        await h.signal("cancel")
                    else:
                        await h.signal("submit_decision", AccessDecisionSignal(step_order=s[0], decision=s[1], decided_by="x"))
                return await h.result()

    return asyncio.run(run()), calls


def test_workflow_approve_all() -> None:
    result, calls = _workflow_case([(1, "APPROVED"), (2, "CONDITIONAL")])
    assert result == "APPROVED"
    assert calls == [("open", 1), ("record", 1, "APPROVED"), ("open", 2), ("record", 2, "CONDITIONAL"),
                     ("finish", "APPROVED", None)]


def test_workflow_reject_timeout_cancel() -> None:
    result, calls = _workflow_case([(1, "REJECTED")])
    assert result == "REJECTED" and calls[-1][:2] == ("finish", "REJECTED") and ("open", 2) not in calls
    result, calls = _workflow_case([], step_orders=(1,), due_days=1)      # 아무도 결재하지 않음 → 기한 초과
    assert result == "TIMEOUT" and calls == [("open", 1), ("record", 1, "TIMEOUT"), ("finish", "REJECTED", "결재 기한 초과")]
    result, calls = _workflow_case(["cancel"])
    assert result == "CANCELLED" and calls[-1] == ("finish", "CANCELLED", None)


# ---------------------------------------------------------------------------
# 1-b — 이행 · 회수 · 소비자 · 만료 · 대장 · 정책 설정
# ---------------------------------------------------------------------------

def _approved_grant(c, who, ids, system: str | None = None) -> dict:
    """internal 데이터셋을 alice 가 신청 → owner1 승인까지 마친 권한."""
    who["user"] = _tu("alice")
    body = _body(ids["internal"], columns=["amt"])
    if system:
        body["consumer_system"] = system
    req = c.post(f"{V1}/access/requests", json=body).json()
    asyncio.run(activities.access_open_step(req["id"], 1, 7))
    asyncio.run(activities.access_finish(req["id"], "APPROVED"))
    return c.get(f"{V1}/access/requests/{req['id']}").json()["grant"]


def _consumers(factory) -> list[tuple[str, str]]:
    async def run():
        async with factory() as db:
            return [(x.consumer_name, x.consumer_type) for x in (await db.execute(select(Consumer))).scalars()]
    return asyncio.run(run())


def test_fulfill_revoke_and_consumer(env) -> None:
    c, who, ids, factory, _fake, _up = env
    g = _approved_grant(c, who, ids, system="마케팅 대시보드")
    assert g["status"] == "PENDING_FULFILLMENT"
    assert _consumers(factory) == [("마케팅 대시보드", "SYSTEM")]

    # 이행 대기 목록 — 소유자는 자기 데이터셋, 남은 403 · 빈 목록
    who["user"] = _tu("owner1")
    assert [x["id"] for x in c.get(f"{V1}/access/managed-grants", params={"view": "queue"}).json()] == [g["id"]]
    who["user"] = _tu("stew")
    assert c.get(f"{V1}/access/managed-grants").json() == []
    assert c.post(f"{V1}/access/grants/{g['id']}/fulfill", json={}).status_code == 403
    assert c.post(f"{V1}/access/grants/{g['id']}/revoke", json={"reason": "x"}).status_code == 403

    who["user"] = _tu("owner1")
    r = c.post(f"{V1}/access/grants/{g['id']}/fulfill", json={"note": "Trino role analyst_mkt 부여"})
    assert r.status_code == 200 and r.json()["status"] == "ACTIVE" and r.json()["fulfilled_by"] == "owner1"
    assert c.post(f"{V1}/access/grants/{g['id']}/fulfill", json={}).status_code == 409
    assert c.post(f"{V1}/access/grants/{g['id']}/confirm-revoked").status_code == 409   # 아직 이용 중
    holders = c.get(f"{V1}/access/managed-grants", params={"view": "holders"}).json()
    assert [(x["grantee"], x["status"]) for x in holders] == [("alice", "ACTIVE")]

    # 회수 — 사유 필수, 소비자 정리, 원천 권한 회수 확인 대기로
    assert c.post(f"{V1}/access/grants/{g['id']}/revoke", json={"reason": " "}).status_code == 422
    r = c.post(f"{V1}/access/grants/{g['id']}/revoke", json={"reason": "프로젝트 종료"})
    assert r.status_code == 200 and r.json()["status"] == "REVOKED" and r.json()["revoke_confirmed_at"] is None
    assert _consumers(factory) == []
    assert [x["id"] for x in c.get(f"{V1}/access/managed-grants").json()] == [g["id"]]
    r = c.post(f"{V1}/access/grants/{g['id']}/confirm-revoked")
    assert r.status_code == 200 and r.json()["revoke_confirmed_by"] == "owner1"
    assert c.get(f"{V1}/access/managed-grants").json() == []


def test_fulfill_feature_for_non_owner(env) -> None:
    c, who, ids, factory, _fake, _up = env
    g = _approved_grant(c, who, ids)
    assert _consumers(factory) == [("user:alice", "USER")]

    async def grant_feature():
        async with factory() as db:
            db.add(Permission(kind="FEATURE", perm_key="access.fulfill", role_id="argus-user"))
            await db.commit()
    asyncio.run(grant_feature())
    who["user"] = _tu("sec1")       # 소유자 아님, access.fulfill 받음 → 이행 가능 · 회수는 불가
    assert [x["id"] for x in c.get(f"{V1}/access/managed-grants").json()] == [g["id"]]
    assert c.post(f"{V1}/access/grants/{g['id']}/fulfill", json={}).status_code == 200
    assert c.post(f"{V1}/access/grants/{g['id']}/revoke", json={"reason": "x"}).status_code == 403


def test_expiry_and_notices(env) -> None:
    c, who, ids, factory, _fake, _up = env
    g = _approved_grant(c, who, ids)
    who["user"] = _tu("owner1")
    c.post(f"{V1}/access/grants/{g['id']}/fulfill", json={})
    until = date.fromisoformat(g["valid_until"])
    policy = AccessPolicy(fulfillers=["sec1"])

    async def run(day):
        async with factory() as db:
            out = await service.expire_and_notify(db, policy, today=day)
            await db.commit()
            return out

    async def notes(name):
        async with factory() as db:
            return [n.title for n in (await db.execute(select(UserNotification).where(UserNotification.recipient == name))).scalars()]

    assert asyncio.run(run(until - timedelta(days=30))) == {"expired": 0, "d7": 0, "d1": 0}
    assert asyncio.run(run(until - timedelta(days=7))) == {"expired": 0, "d7": 1, "d1": 0}
    assert asyncio.run(run(until - timedelta(days=6))) == {"expired": 0, "d7": 0, "d1": 0}     # 같은 단계는 한 번
    assert asyncio.run(run(until - timedelta(days=1))) == {"expired": 0, "d7": 0, "d1": 1}
    assert asyncio.run(run(until)) == {"expired": 0, "d7": 0, "d1": 0}                          # 마지막 날은 아직 이용 중
    assert asyncio.run(run(until + timedelta(days=1))) == {"expired": 1, "d7": 0, "d1": 0}
    assert asyncio.run(run(until + timedelta(days=2)))["expired"] == 0
    assert any("D-7" in t for t in asyncio.run(notes("alice"))) and any("만료되었습니다" in t for t in asyncio.run(notes("alice")))
    assert any("원천 시스템 권한을 거둬" in t for t in asyncio.run(notes("sec1")))
    who["user"] = _tu("alice")
    assert c.get(f"{V1}/access/grants").json()[0]["status"] == "EXPIRED"
    assert _consumers(factory) == []


def test_ledger_and_settings(env) -> None:
    c, who, ids, _factory, _fake, _up = env
    _approved_grant(c, who, ids)
    who["user"] = _tu("alice")
    assert c.get(f"{V1}/access/ledger").status_code == 403
    assert c.get(f"{V1}/access/settings").status_code == 403
    who["user"] = _tu("root", admin=True)
    rows = c.get(f"{V1}/access/ledger", params={"status": "PENDING_FULFILLMENT"}).json()
    assert [(r["grantee"], r["dataset_name"]) for r in rows] == [("alice", "internal")]
    assert c.get(f"{V1}/access/ledger", params={"grantee": "nobody"}).json() == []
    r = c.get(f"{V1}/access/ledger", params={"format": "csv"})
    assert r.status_code == 200 and r.text.startswith("﻿id,dataset_id,dataset_name") and "alice" in r.text

    s = c.get(f"{V1}/access/settings").json()
    assert s["security_approvers"] == ["sec1"] and s["fulfillment_required"] is True
    bad = c.put(f"{V1}/access/settings", json={**s, "auto_approve_sensitivities": ["SECRET"]})
    assert bad.status_code == 422
    r = c.put(f"{V1}/access/settings", json={**s, "fulfillment_required": False, "fulfillers": [" sec1 ", "sec1"],
                                             "max_days": {"INTERNAL": 30}, "step_due_days": 3})
    assert r.status_code == 200, r.text
    assert r.json()["fulfillers"] == ["sec1"] and r.json()["max_days"]["INTERNAL"] == 30 and r.json()["step_due_days"] == 3
    # 바뀐 정책이 다음 신청에 적용 — 이행 없이 바로 이용 중, 기간 상한 30일
    who["user"] = _tu("alice")
    pol = c.get(f"{V1}/access/datasets/{ids['unset']}/policy", params={"columns": "amt"}).json()
    assert pol["max_valid_days"] == 30 and pol["fulfillment_required"] is False and pol["step_due_days"] == 3
    who["user"] = _tu("sec1")
    assert c.put(f"{V1}/access/settings", json=s).status_code == 403
