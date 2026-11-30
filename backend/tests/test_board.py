"""사용자 포털 정보공유 — 공지사항 · 활용 사례 · 자주 묻는 질문(TODO-UI-004), 관리 콘솔 포털 운영의 상태 필터(TODO-UI-024)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
from app.board import router as board_router_mod
from app.board import service
from app.board.models import Faq, Notice, UseCase, UseCaseAsset
from app.comments.models import Comment
from app.core.auth import TokenUser, get_current_user
from app.core.config import settings
from app.core.database import get_session
from app.hub import service as hub_service
from app.notifications.models import UserNotification
from app.permissions.models import Permission
from app.usermgr.models import ArgusUser

V1 = "/api/v1/board"

ADMIN = TokenUser(sub="a", username="admin", roles=[settings.auth_keycloak_admin_role])
ALICE = TokenUser(sub="alice", username="alice", roles=["argus-user"])
BOB = TokenUser(sub="bob", username="bob", roles=["argus-user"])

CATALOG_TABLES = ("catalog_organizations", "catalog_systems", "catalog_datasources", "catalog_datasets",
                  "catalog_taxonomies", "catalog_categories")


@pytest.fixture
def env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _init() -> dict:
        async with engine.begin() as conn:
            for t in CATALOG_TABLES:
                await conn.run_sync(lambda sc, t=t: cm.Base.metadata.tables[t].create(sc, checkfirst=True))
            for m in (Notice, UseCase, UseCaseAsset, Faq, Permission, UserNotification, ArgusUser, Comment):
                await conn.run_sync(lambda sc, m=m: m.__table__.create(sc, checkfirst=True))
        async with factory() as db:
            ds = cm.Datasource(datasource_id="h", name="dw", type="hive", origin="PROD")
            db.add(ds)
            await db.flush()
            live = cm.Dataset(urn="h.sales", name="sales", datasource_id=ds.id, origin="PROD", status="active")
            gone = cm.Dataset(urn="h.gone", name="gone", datasource_id=ds.id, origin="PROD", status="removed")
            tax = cm.Taxonomy(name="업무 분야", sort_order=0)
            other = cm.Taxonomy(name="보안 등급", sort_order=5)
            db.add_all([live, gone, tax, other])
            await db.flush()
            sales = cm.Category(taxonomy_id=tax.id, name="영업 · 매출")
            hr = cm.Category(taxonomy_id=tax.id, name="인사")
            db.add_all([sales, hr])
            await db.flush()
            daily = cm.Category(taxonomy_id=tax.id, name="일 매출", parent_id=sales.id)
            db.add(daily)
            for name, status in (("alice", "active"), ("bob", "active"), ("gone", "inactive")):
                db.add(ArgusUser(username=name, email=f"{name}@x", first_name="", last_name=name, password_hash="x",
                                 status=status, role_id=1))
            await db.commit()
            return {"live": live.id, "gone": gone.id, "sales": sales.id, "hr": hr.id, "daily": daily.id}

    ids = asyncio.run(_init())
    box = {"user": ADMIN}

    async def _session():
        async with factory() as s:
            yield s

    app = FastAPI()
    app.include_router(board_router_mod.router, prefix="/api/v1")
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_current_user] = lambda: box["user"]
    hub_service._recent_views.clear()

    def query(stmt):
        async def _q():
            async with factory() as s:
                return (await s.execute(stmt)).all()
        return asyncio.run(_q())

    def grant(key: str, role: str = "argus-user"):
        async def _g():
            async with factory() as s:
                s.add(Permission(kind="FEATURE", perm_key=key, role_id=role))
                await s.commit()
        asyncio.run(_g())

    yield TestClient(app), box, ids, query, grant
    asyncio.run(engine.dispose())


def _notice(**kw) -> dict:
    body = {"category": "NOTICE", "title": "데이터 허브 이용 수칙", "content": "<p>본문 <script>x</script>내용</p>"}
    body.update(kw)
    return body


# ---------------------------------------------------------------------------
# 공지사항
# ---------------------------------------------------------------------------

def test_notice_write_is_admin_only_by_default_and_can_be_granted(env) -> None:
    client, box, _ids, _q, grant = env
    box["user"] = ALICE
    assert client.get(f"{V1}/abilities").json() == {
        "notices_write": False, "faq_write": False, "usecases_write": True, "usecases_manage": False}
    assert client.post(f"{V1}/notices", json=_notice()).status_code == 403
    grant("notices.write")
    assert client.get(f"{V1}/abilities").json()["notices_write"] is True
    r = client.post(f"{V1}/notices", json=_notice())
    assert r.status_code == 201, r.text
    body = r.json()
    assert "<script>" not in body["content"] and body["author"] == "alice" and body["published_at"]


def test_notice_list_pins_drafts_search_and_neighbors(env) -> None:
    client, box, _ids, _q, _g = env
    ids = [client.post(f"{V1}/notices", json=_notice(title=f"안내 {i}", category="INFO")).json()["id"] for i in range(3)]
    pin = client.post(f"{V1}/notices", json=_notice(title="고정 공지", pinned=True)).json()["id"]
    draft = client.post(f"{V1}/notices", json=_notice(title="초안", status="DRAFT")).json()["id"]

    page = client.get(f"{V1}/notices", params={"page_size": 2}).json()
    assert [n["id"] for n in page["pinned"]] == [pin]
    assert page["total"] == 3 and len(page["items"]) == 2          # 고정 · 초안은 쪽 수에서 빠진다
    assert page["counts"] == {"INFO": 3, "NOTICE": 1}
    assert client.get(f"{V1}/notices", params={"category": "INFO", "q": "안내 1"}).json()["total"] == 1

    # 초안은 쓰기 권한이 있을 때 include_drafts 로만, 일반 사용자에겐 404
    assert draft in [n["id"] for n in client.get(f"{V1}/notices", params={"include_drafts": True}).json()["items"]]
    box["user"] = ALICE
    assert draft not in [n["id"] for n in client.get(f"{V1}/notices", params={"include_drafts": True}).json()["items"]]
    assert client.get(f"{V1}/notices/{draft}").status_code == 404

    mid = client.get(f"{V1}/notices/{ids[1]}").json()
    assert mid["prev"]["id"] == ids[0] and mid["next"]["id"] == ids[2]
    # 조회수 — 같은 사람이 다시 열면 세지 않는다
    assert mid["view_count"] == 1
    assert client.get(f"{V1}/notices/{ids[1]}").json()["view_count"] == 1
    box["user"] = BOB
    assert client.get(f"{V1}/notices/{ids[1]}").json()["view_count"] == 2


def test_important_notice_notifies_active_users_once(env) -> None:
    client, _box, _ids, query, _g = env
    nid = client.post(f"{V1}/notices", json=_notice(important=True, status="DRAFT")).json()["id"]
    assert query(select(func.count()).select_from(UserNotification))[0][0] == 0     # 초안은 보내지 않는다
    body = client.put(f"{V1}/notices/{nid}", json=_notice(important=True)).json()
    assert body["notified_at"]
    rows = query(select(UserNotification.recipient, UserNotification.kind, UserNotification.link))
    assert sorted(r[0] for r in rows) == ["alice", "bob"]                           # 비활성 계정은 빼고
    assert {(r[1], r[2]) for r in rows} == {("NOTICE", f"/portal/notices/{nid}")}
    client.put(f"{V1}/notices/{nid}", json=_notice(important=True, title="고침"))
    assert query(select(func.count()).select_from(UserNotification))[0][0] == 2     # 다시 보내지 않는다


def test_maintenance_banner_and_validation(env) -> None:
    client, _box, _ids, _q, _g = env
    now = datetime.now(timezone.utc)
    bad = client.post(f"{V1}/notices", json=_notice(category="MAINT", maint_start=now.isoformat(),
                                                    maint_end=(now - timedelta(hours=1)).isoformat()))
    assert bad.status_code == 422
    client.post(f"{V1}/notices", json=_notice(title="지금 점검", category="MAINT",
                                              maint_start=(now - timedelta(hours=1)).isoformat(),
                                              maint_end=(now + timedelta(hours=1)).isoformat()))
    client.post(f"{V1}/notices", json=_notice(title="지난 점검", category="MAINT",
                                              maint_start=(now - timedelta(days=2)).isoformat(),
                                              maint_end=(now - timedelta(days=1)).isoformat()))
    # 점검이 아닌 구분은 기간을 버린다
    other = client.post(f"{V1}/notices", json=_notice(maint_start=now.isoformat())).json()
    assert other["maint_start"] is None
    assert [n["title"] for n in client.get(f"{V1}/notices/banner").json()] == ["지금 점검"]


# ---------------------------------------------------------------------------
# 활용 사례
# ---------------------------------------------------------------------------

def _case(ids: dict, **kw) -> dict:
    body = {"title": "주간 매출 리포트 자동화", "summary": "매주 자동 배포", "case_type": "REPORT",
            "category_id": ids["daily"], "team": "영업기획팀", "link_url": "https://bi.example/weekly",
            "assets": [{"kind": "dataset", "ref": str(ids["live"]), "label": "sales"},
                       {"kind": "dataset", "ref": str(ids["gone"]), "label": "gone"},
                       {"kind": "api", "ref": "exchange-rate", "label": "환율 API"},
                       {"kind": "api", "ref": "exchange-rate"}]}
    body.update(kw)
    return body


def test_use_case_crud_ownership_and_facets(env) -> None:
    client, box, ids, _q, grant = env
    box["user"] = ALICE
    r = client.post(f"{V1}/use-cases", json=_case(ids))
    assert r.status_code == 201, r.text
    case = r.json()
    assert case["category"]["path"] == "영업 · 매출 › 일 매출"
    assert [(a["kind"], a["ref"], a["exists"]) for a in case["assets"]] == [
        ("dataset", str(ids["live"]), True), ("dataset", str(ids["gone"]), False), ("api", "exchange-rate", True)]
    client.post(f"{V1}/use-cases", json=_case(ids, title="인사 대시보드", case_type="SERVICE", category_id=ids["hr"],
                                              assets=[]))

    page = client.get(f"{V1}/use-cases").json()
    assert page["total"] == 2 and page["type_counts"] == {"REPORT": 1, "SERVICE": 1}
    assert page["taxonomy"] == "업무 분야"
    assert {f["name"]: f["count"] for f in page["categories"]} == {"영업 · 매출": 1, "인사": 1}
    # 상위 분류로 고르면 하위 분류 사례도 나온다
    assert client.get(f"{V1}/use-cases", params={"category": ids["sales"]}).json()["total"] == 1
    assert client.get(f"{V1}/use-cases", params={"dataset_id": ids["live"]}).json()["total"] == 1
    assert client.get(f"{V1}/use-cases", params={"type": "SERVICE", "q": "인사"}).json()["total"] == 1

    # 남의 사례는 못 고친다 — 관리 권한을 받으면 된다
    box["user"] = BOB
    assert client.put(f"{V1}/use-cases/{case['id']}", json=_case(ids, title="x")).status_code == 403
    assert client.delete(f"{V1}/use-cases/{case['id']}").status_code == 403
    grant("usecases.manage")
    assert client.put(f"{V1}/use-cases/{case['id']}/status", json={"status": "HIDDEN"}).status_code == 200

    # 숨긴 사례 — 작성자 · 관리 권한만 보인다
    box["user"] = TokenUser(sub="c", username="carl", roles=["argus-superuser"])
    assert client.get(f"{V1}/use-cases/{case['id']}").status_code == 404
    assert client.get(f"{V1}/use-cases").json()["total"] == 1
    box["user"] = ALICE
    assert client.get(f"{V1}/use-cases/{case['id']}").status_code == 200
    assert client.get(f"{V1}/use-cases", params={"mine": True}).json()["total"] == 2
    assert client.delete(f"{V1}/use-cases/{case['id']}").status_code == 200


def test_status_filter_and_counts_for_portal_ops(env) -> None:
    """포털 운영 화면(TODO-UI-024) — 게시 · 초안 / 게시 · 숨김으로 좁히고 상태별 건수를 받는다. 못 보는 글은 세지도 않는다."""
    client, box, ids, _q, _g = env
    client.post(f"{V1}/notices", json=_notice(title="게시 1"))
    client.post(f"{V1}/notices", json=_notice(title="고정", pinned=True))
    client.post(f"{V1}/notices", json=_notice(title="초안", status="DRAFT"))
    page = client.get(f"{V1}/notices", params={"include_drafts": True, "status": "DRAFT"}).json()
    assert [n["title"] for n in page["items"]] == ["초안"] and page["pinned"] == []
    assert page["status_counts"] == {"PUBLISHED": 2, "DRAFT": 1}
    page = client.get(f"{V1}/notices", params={"include_drafts": True, "status": "PUBLISHED"}).json()
    assert [n["title"] for n in page["pinned"]] == ["고정"] and [n["title"] for n in page["items"]] == ["게시 1"]
    assert client.get(f"{V1}/notices", params={"status": "BAD"}).status_code == 422

    box["user"] = ALICE   # 쓰기 권한이 없으면 초안은 보이지도 세지도 않는다
    page = client.get(f"{V1}/notices", params={"include_drafts": True, "status": "DRAFT"}).json()
    assert page["items"] == [] and page["status_counts"] == {"PUBLISHED": 2}

    shown = client.post(f"{V1}/use-cases", json=_case(ids, title="보이는 사례")).json()["id"]
    hidden = client.post(f"{V1}/use-cases", json=_case(ids, title="숨길 사례")).json()["id"]
    box["user"] = ADMIN
    assert client.put(f"{V1}/use-cases/{hidden}/status", json={"status": "HIDDEN"}).status_code == 200
    page = client.get(f"{V1}/use-cases", params={"status": "HIDDEN"}).json()
    assert [u["id"] for u in page["items"]] == [hidden] and page["status_counts"] == {"PUBLISHED": 1, "HIDDEN": 1}
    assert [u["id"] for u in client.get(f"{V1}/use-cases", params={"status": "PUBLISHED"}).json()["items"]] == [shown]
    box["user"] = BOB     # 관리 권한 없는 남 — 숨긴 사례는 빠진다
    page = client.get(f"{V1}/use-cases", params={"status": "HIDDEN"}).json()
    assert page["items"] == [] and page["status_counts"] == {"PUBLISHED": 1}


def test_bulk_actions_and_faq_reorder(env) -> None:
    """포털 운영 2단계(TODO-UI-024) — 여러 건 처리 · FAQ 순서. 같은 기능 키로 막고, 없는 id 는 건너뛴다."""
    client, box, ids, query, grant = env
    a = client.post(f"{V1}/notices", json=_notice(title="초안 중요", status="DRAFT", important=True)).json()["id"]
    b = client.post(f"{V1}/notices", json=_notice(title="게시")).json()["id"]
    r = client.post(f"{V1}/notices/bulk", json={"ids": [a, b, 999], "action": "publish"}).json()
    assert r == {"done": 2, "missing": [999], "notified": 1}       # 중요 공지 초안을 게시하면 알림 한 번
    assert len(query(select(UserNotification.id))) == 2              # 활성 사용자 alice · bob
    assert client.post(f"{V1}/notices/bulk", json={"ids": [a], "action": "draft"}).json()["done"] == 1
    assert client.post(f"{V1}/notices/bulk", json={"ids": [a], "action": "publish"}).json()["notified"] == 0  # 다시 보내지 않음
    client.post(f"{V1}/notices/bulk", json={"ids": [a, b], "action": "pin"})
    page = client.get(f"{V1}/notices").json()
    assert {n["id"] for n in page["pinned"]} == {a, b}
    assert client.post(f"{V1}/notices/bulk", json={"ids": [a], "action": "nope"}).status_code == 422
    assert client.post(f"{V1}/notices/bulk", json={"ids": [], "action": "pin"}).status_code == 422
    box["user"] = ALICE
    assert client.post(f"{V1}/notices/bulk", json={"ids": [a], "action": "delete"}).status_code == 403
    box["user"] = ADMIN
    assert client.post(f"{V1}/notices/bulk", json={"ids": [a, b], "action": "delete"}).json()["done"] == 2
    assert client.get(f"{V1}/notices", params={"include_drafts": True}).json()["total"] == 0

    # 활용 사례 — 남의 사례도 다루므로 작성자라도 관리 권한이 있어야 한다
    box["user"] = ALICE
    c1 = client.post(f"{V1}/use-cases", json=_case(ids, title="사례 1")).json()["id"]
    c2 = client.post(f"{V1}/use-cases", json=_case(ids, title="사례 2")).json()["id"]
    assert client.post(f"{V1}/use-cases/bulk", json={"ids": [c1], "action": "hide"}).status_code == 403
    grant("usecases.manage")
    assert client.post(f"{V1}/use-cases/bulk", json={"ids": [c1, c2], "action": "hide"}).json()["done"] == 2
    assert client.get(f"{V1}/use-cases", params={"status": "HIDDEN"}).json()["total"] == 2
    client.post(f"{V1}/use-cases/bulk", json={"ids": [c2], "action": "publish"})
    assert client.post(f"{V1}/use-cases/bulk", json={"ids": [c1], "action": "delete"}).json()["done"] == 1
    assert [u["id"] for u in client.get(f"{V1}/use-cases").json()["items"]] == [c2]

    # FAQ — 여러 건 · 순서
    box["user"] = ADMIN
    f = [client.post(f"{V1}/faq", json={"category": cat, "question": f"질문 {i}", "answer": "<p>답</p>", "sort_order": i}).json()["id"]
         for i, cat in enumerate(("이용", "이용", "API"), start=1)]
    assert client.post(f"{V1}/faq/bulk", json={"ids": [f[0], f[1]], "action": "unpublish"}).json()["done"] == 2
    assert [x["published"] for x in client.get(f"{V1}/faq").json()["items"]] == [False, False, True]
    r = client.post(f"{V1}/faq/reorder", json={"ids": [f[2], f[0], 999]}).json()
    assert r == {"done": 2, "missing": [999], "notified": 0}
    items = client.get(f"{V1}/faq").json()["items"]
    assert [(x["id"], x["sort_order"]) for x in items] == [(f[2], 1), (f[0], 2), (f[1], 3)]   # 빠진 질문은 뒤로
    assert client.post(f"{V1}/faq/reorder", json={"ids": [f[0], f[0]]}).status_code == 422
    box["user"] = ALICE
    assert client.post(f"{V1}/faq/reorder", json={"ids": f}).status_code == 403
    assert client.post(f"{V1}/faq/bulk", json={"ids": f, "action": "delete"}).status_code == 403


def test_use_case_validation(env) -> None:
    client, _box, ids, _q, grant = env
    assert client.post(f"{V1}/use-cases", json=_case(ids, link_url="javascript:alert(1)")).status_code == 422
    assert client.post(f"{V1}/use-cases", json=_case(ids, category_id=9999)).status_code == 400
    assert client.post(f"{V1}/use-cases", json=_case(ids, assets=[{"kind": "dataset", "ref": "sales"}])).status_code == 400
    # 등록 권한을 역할에서 막을 수 있다(기본 허용)
    grant("usecases.write", role="argus-superuser")
    _box["user"] = ALICE
    assert client.post(f"{V1}/use-cases", json=_case(ids)).status_code == 403


# ---------------------------------------------------------------------------
# 자주 묻는 질문
# ---------------------------------------------------------------------------

def test_faq_crud_counts_and_unpublished(env) -> None:
    client, box, _ids, _q, _g = env
    for cat, q, pub in (("오픈 API", "API 키는 어디서 발급하나요?", True), ("오픈 API", "401 오류가 나요", True),
                        ("계정·권한", "퇴사자 권한은?", True), ("계정·권한", "숨긴 질문", False)):
        r = client.post(f"{V1}/faq", json={"category": cat, "question": q, "answer": f"<p>{q} 답</p>", "published": pub})
        assert r.status_code == 201, r.text
    admin_view = client.get(f"{V1}/faq").json()
    assert len(admin_view["items"]) == 4 and admin_view["counts"] == {"오픈 API": 2, "계정·권한": 2}

    box["user"] = ALICE
    view = client.get(f"{V1}/faq").json()
    assert len(view["items"]) == 3 and view["counts"] == {"오픈 API": 2, "계정·권한": 1}
    assert len(client.get(f"{V1}/faq", params={"category": "오픈 API", "q": "401"}).json()["items"]) == 1
    assert len(client.get(f"{V1}/faq", params={"q": "발급"}).json()["items"]) == 1
    assert client.post(f"{V1}/faq", json={"category": "x", "question": "y", "answer": "z"}).status_code == 403
    fid = view["items"][0]["id"]
    assert client.delete(f"{V1}/faq/{fid}").status_code == 403
    box["user"] = ADMIN
    assert client.post(f"{V1}/faq", json={"category": "x", "question": "y", "answer": "<script>z</script>"}).status_code == 422
    assert client.delete(f"{V1}/faq/{fid}").status_code == 200


def test_api_key_cannot_write(env) -> None:
    client, box, ids, _q, _g = env
    box["user"] = TokenUser(sub="apikey:1", username="apikey#1", roles=[settings.auth_keycloak_admin_role], api_key_id=1)
    assert client.post(f"{V1}/notices", json=_notice()).status_code == 403
    assert client.post(f"{V1}/use-cases", json=_case(ids)).status_code == 403


def test_plain_text_is_stored_for_search() -> None:
    assert service._plain("<p>가<br>나</p>") == "가\n나"
    assert service._plain(None) is None
