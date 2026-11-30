"""데이터 요청 지원센터 — 데이터 제공 요청 접수 · 담당 지정 · 처리 · 재검토 · 권한 · 알림(TODO-UI-007)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
from app.core.auth import TokenUser, get_current_user
from app.core.config import settings
from app.core.database import get_session
from app.notifications.models import UserNotification
from app.permissions.models import Permission
from app.support import router as support_router_mod
from app.support.models import DataRequest, DataRequestEvent
from app.usermgr.models import ArgusRole, ArgusUser

V1 = "/api/v1/support"

ADMIN = TokenUser(sub="a", username="admin", roles=[settings.auth_keycloak_admin_role])
ALICE = TokenUser(sub="alice", username="alice", roles=["argus-user"], department="영업기획팀")   # 신청자
OWEN = TokenUser(sub="owen", username="owen", roles=["argus-user"])                              # 담당으로 지정될 사람
MGR = TokenUser(sub="mgr", username="mgr", roles=["argus-user"], custom_role="data-desk")  # requests.manage 를 받은 역할
BOB = TokenUser(sub="bob", username="bob", roles=["argus-user"])                                 # 제3자
APIKEY = TokenUser(sub="k", username="apikey#1", roles=["argus-user"], api_key_id=1)

CATALOG_TABLES = ("catalog_organizations", "catalog_systems", "catalog_datasources", "catalog_datasets")


@pytest.fixture
def env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _init() -> dict:
        async with engine.begin() as conn:
            for t in CATALOG_TABLES:
                await conn.run_sync(lambda sc, t=t: cm.Base.metadata.tables[t].create(sc, checkfirst=True))
            for m in (DataRequest, DataRequestEvent, Permission, UserNotification, ArgusRole, ArgusUser):
                await conn.run_sync(lambda sc, m=m: m.__table__.create(sc, checkfirst=True))
        async with factory() as db:
            ds = cm.Datasource(datasource_id="h", name="dw", type="hive", origin="PROD")
            db.add(ds)
            await db.flush()
            sales = cm.Dataset(urn="h.weather_sales", name="weather_sales", display_name="날씨 · 매출 결합", datasource_id=ds.id,
                               origin="PROD", status="active")
            user_role = ArgusRole(role_id="argus-user", name="User")
            desk_role = ArgusRole(role_id="data-desk", name="데이터 데스크")
            db.add_all([sales, user_role, desk_role])
            await db.flush()
            for name, role in (("alice", user_role), ("owen", user_role), ("bob", user_role), ("mgr", desk_role)):
                db.add(ArgusUser(username=name, email=f"{name}@x", first_name="", last_name=name, password_hash="x",
                                 status="active", role_id=role.id))
            db.add(Permission(kind="FEATURE", perm_key="requests.manage", role_id="data-desk"))
            await db.commit()
            return {"sales": sales.id}

    ids = asyncio.run(_init())
    box = {"user": ALICE}

    async def _session():
        async with factory() as s:
            yield s

    app = FastAPI()
    app.include_router(support_router_mod.router, prefix="/api/v1")
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_current_user] = lambda: box["user"]

    def run(fn):
        async def _r():
            async with factory() as s:
                out = await fn(s)
                await s.commit()
                return out
        return asyncio.run(_r())

    yield TestClient(app), box, ids, run
    asyncio.run(engine.dispose())


def _req(**over) -> dict:
    return {"req_type": "NEW", "title": "지역별 날씨 · 매출 결합", "content": "<p>일 단위로 필요합니다</p>", "purpose": "ANALYSIS",
            "owner_dept": " 영업기획팀 ", "period_from": "2026-12-01", "period_to": "2027-05-31", **over}


def _notes(run, who: str) -> list[str]:
    async def q(s):
        return list((await s.execute(select(UserNotification.title).where(UserNotification.recipient == who))).scalars())
    return run(q)


def test_submit_assign_handle_flow(env) -> None:
    client, box, ids, run = env
    r = client.post(f"{V1}/requests", json=_req())
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["req_code"] == f"REQ-{datetime.now(UTC).year}-{d['id']:05d}"
    assert (d["owner_dept"], d["requester_dept"], d["status"]) == ("영업기획팀", "영업기획팀", "SUBMITTED")
    assert d["can_cancel"] and not d["can_handle"] and not d["can_assign"]
    # 접수 알림은 요청 관리자(requests.manage 받은 역할)에게
    assert _notes(run, "mgr") == ["[데이터 제공 요청] 지역별 날씨 · 매출 결합 접수"]
    rid = d["id"]

    # 제3자는 볼 수도 손댈 수도 없다
    box["user"] = BOB
    assert client.get(f"{V1}/requests/{rid}").status_code == 404
    assert client.post(f"{V1}/requests/{rid}/status", json={"status": "IN_REVIEW"}).status_code == 403
    assert client.post(f"{V1}/requests/{rid}/assign", json={"assignee": "bob"}).status_code == 403

    # 요청 관리자가 담당 지정 → 지정된 사람에게 알림
    box["user"] = MGR
    assert client.get(f"{V1}/abilities").json() == {"manage": True}
    assert client.get(f"{V1}/requests", params={"scope": "inbox"}).json()["total"] == 1
    assert client.post(f"{V1}/requests/{rid}/assign", json={"assignee": "nobody"}).status_code == 422
    d = client.post(f"{V1}/requests/{rid}/assign", json={"assignee": "owen"}).json()
    assert d["assignee"] == "owen" and d["can_assign"]
    assert _notes(run, "owen") == ["[데이터 제공 요청] 지역별 날씨 · 매출 결합 담당 지정"]

    # 담당자의 받은 요청 · 처리
    box["user"] = OWEN
    assert client.get(f"{V1}/requests/inbox/count").json() == {"count": 1}
    d = client.get(f"{V1}/requests/{rid}").json()
    assert d["can_handle"] and not d["can_assign"]
    assert client.post(f"{V1}/requests/{rid}/status", json={"status": "DONE"}).status_code == 422           # 답변 필수
    assert client.post(f"{V1}/requests/{rid}/status",
                       json={"status": "IN_PROGRESS", "result_dataset_id": ids["sales"]}).status_code == 422  # 연결은 완료 때만
    assert client.post(f"{V1}/requests/{rid}/status",
                       json={"status": "DONE", "body": "<p>x</p>", "result_dataset_id": 999}).status_code == 404
    d = client.post(f"{V1}/requests/{rid}/status",
                    json={"status": "DONE", "body": "<p>등록했습니다</p>", "result_dataset_id": ids["sales"]}).json()
    assert (d["status"], d["result_dataset_name"]) == ("DONE", "날씨 · 매출 결합")
    assert "[데이터 제공 요청] 지역별 날씨 · 매출 결합 — 제공 완료" in _notes(run, "alice")
    assert client.get(f"{V1}/requests/inbox/count").json() == {"count": 0}
    assert client.post(f"{V1}/requests/{rid}/status", json={"status": "IN_REVIEW"}).status_code == 409
    assert [e["kind"] for e in d["events"]] == ["SUBMIT", "ASSIGN", "STATUS"]


def test_first_manager_to_act_becomes_assignee(env) -> None:
    client, box, _ids, _run = env
    rid = client.post(f"{V1}/requests", json=_req()).json()["id"]
    box["user"] = ADMIN
    d = client.post(f"{V1}/requests/{rid}/status", json={"status": "IN_REVIEW", "body": "<p>보고 있습니다</p>"}).json()
    assert d["assignee"] == "admin" and d["status"] == "IN_REVIEW"


def test_comments_reopen_and_cancel(env) -> None:
    client, box, _ids, run = env
    rid = client.post(f"{V1}/requests", json=_req()).json()["id"]
    r = client.post(f"{V1}/requests/{rid}/comments", json={"body": "<p>컬럼 목록 첨부<script>x</script></p>"})
    assert r.status_code == 200 and "<script>" not in r.json()["events"][-1]["body"]
    assert any("새 의견" in t for t in _notes(run, "mgr"))            # 담당이 없으면 요청 관리자에게

    box["user"] = MGR
    client.post(f"{V1}/requests/{rid}/status", json={"status": "REJECTED", "body": "<p>원천에 없는 데이터입니다</p>"})
    box["user"] = ALICE
    d = client.get(f"{V1}/requests/{rid}").json()
    assert d["can_reopen"] and d["reopen_until"]
    d = client.post(f"{V1}/requests/{rid}/reopen", json={"body": "<p>원천 위치를 찾았습니다</p>"}).json()
    assert d["status"] == "SUBMITTED" and d["closed_at"] is None
    assert any("재검토 요청" in t for t in _notes(run, "mgr"))         # 담당(mgr)에게

    # 14일이 지나면 재검토 요청 불가
    box["user"] = MGR
    client.post(f"{V1}/requests/{rid}/status", json={"status": "REJECTED", "body": "<p>다시 봐도 어렵습니다</p>"})
    run(lambda s: s.execute(update(DataRequest).where(DataRequest.id == rid)
                            .values(closed_at=datetime.now(UTC) - timedelta(days=15))))
    box["user"] = ALICE
    assert not client.get(f"{V1}/requests/{rid}").json()["can_reopen"]
    assert client.post(f"{V1}/requests/{rid}/reopen", json={"body": "<p>x</p>"}).status_code == 409
    assert client.post(f"{V1}/requests/{rid}/cancel").status_code == 409     # 끝난 요청은 취소하지 않음

    rid2 = client.post(f"{V1}/requests", json=_req(title="두 번째")).json()["id"]
    box["user"] = BOB
    assert client.post(f"{V1}/requests/{rid2}/cancel").status_code == 403
    box["user"] = ALICE
    d = client.post(f"{V1}/requests/{rid2}/cancel").json()
    assert d["status"] == "CANCELLED" and not d["can_comment"]
    assert client.post(f"{V1}/requests/{rid2}/comments", json={"body": "<p>x</p>"}).status_code == 409
    box["user"] = MGR
    assert client.get(f"{V1}/requests", params={"scope": "inbox"}).json()["total"] == 1   # 취소는 받은 요청에서 빠짐


def test_validation_and_lists(env) -> None:
    client, box, _ids, _run = env
    assert client.post(f"{V1}/requests", json=_req(req_type="VALUE")).status_code == 422
    assert client.post(f"{V1}/requests", json=_req(purpose="REPORT")).status_code == 422
    assert client.post(f"{V1}/requests", json=_req(period_from="2027-01-01", period_to="2026-01-01")).status_code == 422
    assert client.post(f"{V1}/requests", json=_req(content="<p> </p>")).status_code == 422
    box["user"] = APIKEY
    assert client.post(f"{V1}/requests", json=_req()).status_code == 403
    box["user"] = ALICE
    client.post(f"{V1}/requests", json=_req(title="날씨 데이터"))
    client.post(f"{V1}/requests", json=_req(title="납기 준수율"))
    mine = client.get(f"{V1}/requests", params={"scope": "mine", "status": "OPEN", "q": "날씨"}).json()
    assert mine["total"] == 1 and mine["items"][0]["title"] == "날씨 데이터"
    assert client.get(f"{V1}/requests", params={"scope": "inbox"}).json()["total"] == 0   # 일반 사용자는 담당한 것만
    assert client.get(f"{V1}/requests", params={"scope": "bogus"}).status_code == 422
