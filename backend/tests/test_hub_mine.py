"""마이페이지 — 관심 데이터 · 내가 소유한 데이터(TODO-UI-008)."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
from app.access.models import AccessRequest, DatasetGrant
from app.agents.models import AIAgent
from app.apis.models import CatalogApi
from app.change_mgmt.models import Consumer
from app.comments.models import Comment
from app.core.auth import TokenUser, get_current_user, get_optional_user
from app.core.database import get_session
from app.hub import router as hub_router_mod
from app.hub.models import UserFavorite
from app.models.models import RegisteredModel
from app.permissions import router as perm_router
from app.permissions.models import Permission
from app.quality.models import QualityScore
from app.ratings.models import DatasetRating

V1 = "/api/v1/hub"
ALICE = TokenUser(sub="alice", username="alice", roles=["argus-user"])
BOB = TokenUser(sub="bob", username="bob", roles=["argus-user"])
APIKEY = TokenUser(sub="k", username="apikey#1", roles=["argus-user"], api_key_id=1)
TABLES = ("catalog_organizations", "catalog_systems", "catalog_datasources", "catalog_datasets", "catalog_owners")


@pytest.fixture
def env():
    perm_router._menu_cache.clear()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _init() -> dict:
        async with engine.begin() as conn:
            for t in TABLES:
                await conn.run_sync(lambda sc, t=t: cm.Base.metadata.tables[t].create(sc, checkfirst=True))
            for m in (Consumer, UserFavorite, CatalogApi, RegisteredModel, AIAgent, Permission, AccessRequest, DatasetGrant, Comment,
                      QualityScore, DatasetRating):
                await conn.run_sync(lambda sc, m=m: m.__table__.create(sc, checkfirst=True))
        async with factory() as db:
            src = cm.Datasource(datasource_id="h", name="dw", type="hive", origin="PROD")
            db.add(src)
            await db.flush()
            ids = {}
            for key, by in (("sales", "alice"), ("stock", "bob"), ("gone", "alice")):
                d = cm.Dataset(urn=f"h.{key}", name=key, display_name=f"{key} 표시", datasource_id=src.id, origin="PROD",
                               status="removed" if key == "gone" else "active", created_by=by)
                db.add(d)
                await db.flush()
                ids[key] = d.id
            db.add(cm.Owner(dataset_id=ids["stock"], owner_name="앨리스 (alice)"))   # 소유자 목록으로도 소유
            db.add_all([
                CatalogApi(name="sales-api", urn="api:sales", version="1", status="published", protocol="REST", display_name="매출 API"),
                RegisteredModel(name="demand", urn="m:demand", status="active"),
                RegisteredModel(name="old", urn="m:old", status="deleted"),
                AIAgent(name="helper", urn="agent:helper", status="active"),
            ])
            # 소유 데이터 표의 재료
            db.add_all([QualityScore(dataset_id=ids["sales"], score=70, total_rules=10, passed_rules=7, failed_rules=3),
                        QualityScore(dataset_id=ids["sales"], score=96, total_rules=25, passed_rules=24, failed_rules=1)])
            for who, st in (("x", "ACTIVE"), ("y", "ACTIVE"), ("x", "ACTIVE"), ("z", "REVOKED")):
                db.add(DatasetGrant(dataset_id=ids["sales"], grantee=who, access_level="READ", valid_from=date(2026, 1, 1),
                                    valid_until=date(2027, 1, 1), status=st))
            for i in range(3):
                db.add(AccessRequest(req_code=f"AR-{i}", dataset_id=ids["sales"], requester="x", access_level="READ", purpose="p",
                                     usage="ANALYSIS", status="SUBMITTED", valid_from=date(2026, 1, 1), valid_until=date(2026, 6, 1)))
            for cat, st in (("bug", "OPEN"), ("suggestion", "IN_PROGRESS"), ("bug", "RESOLVED"), ("general", None)):
                db.add(Comment(entity_type="dataset", entity_id=str(ids["sales"]), content="c", category=cat, author_name="x",
                               status=st))
            db.add(DatasetRating(dataset_id=ids["sales"], username="x", rating=4))
            await db.commit()
            return ids

    ids = asyncio.run(_init())
    box = {"user": ALICE}

    async def _session():
        async with factory() as s:
            yield s

    app = FastAPI()
    app.include_router(hub_router_mod.router, prefix="/api/v1")
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_current_user] = lambda: box["user"]
    app.dependency_overrides[get_optional_user] = lambda: box["user"]

    def run(fn):
        async def _r():
            async with factory() as s:
                out = await fn(s)
                await s.commit()
                return out
        return asyncio.run(_r())

    yield TestClient(app), box, ids, run
    asyncio.run(engine.dispose())


def test_favorites_add_list_remove(env) -> None:
    client, box, ids, run = env
    sid = ids["sales"]
    assert client.get(f"{V1}/me/favorites/dataset/{sid}").json() == {"favorite": False}
    for kind, key in (("dataset", sid), ("api", "sales-api"), ("model", "demand"), ("agent", "helper")):
        r = client.put(f"{V1}/me/favorites/{kind}/{key}")
        assert r.status_code == 200 and r.json() == {"favorite": True}, r.text
    assert client.put(f"{V1}/me/favorites/dataset/{sid}").status_code == 200        # 두 번 담아도 하나
    # 없는 대상 · 지워진 대상 · 모르는 종류
    assert client.put(f"{V1}/me/favorites/dataset/{ids['gone']}").status_code == 404
    assert client.put(f"{V1}/me/favorites/model/old").status_code == 404
    assert client.put(f"{V1}/me/favorites/dataset/abc").status_code == 404
    assert client.put(f"{V1}/me/favorites/table/x").status_code == 422

    items = client.get(f"{V1}/me/favorites").json()
    assert [(i["target_type"], i["name"]) for i in items][::-1] == [
        ("dataset", "sales 표시"), ("api", "매출 API"), ("model", "demand"), ("agent", "helper")]
    assert client.get(f"{V1}/me/favorites/dataset/{sid}").json() == {"favorite": True}

    # 다른 사람 목록과 섞이지 않는다
    box["user"] = BOB
    assert client.get(f"{V1}/me/favorites").json() == []
    box["user"] = ALICE

    # 대상이 지워지면 읽을 때 함께 지운다
    run(lambda s: s.execute(update(cm.Dataset).where(cm.Dataset.id == sid).values(status="removed")))
    assert [i["target_type"] for i in client.get(f"{V1}/me/favorites").json()] == ["agent", "model", "api"]
    left = run(lambda s: s.execute(select(UserFavorite.target_type).where(UserFavorite.username == "alice")))
    assert "dataset" not in str(left.scalars().all())

    assert client.delete(f"{V1}/me/favorites/api/sales-api").json() == {"favorite": False}
    assert [i["target_type"] for i in client.get(f"{V1}/me/favorites").json()] == ["agent", "model"]


def test_favorites_respect_menu_and_api_keys(env) -> None:
    client, box, ids, run = env
    client.put(f"{V1}/me/favorites/api/sales-api")
    client.put(f"{V1}/me/favorites/dataset/{ids['sales']}")
    # apis 메뉴를 다른 역할에만 허용하면 담기도 막히고 목록에서도 감춰진다(지우지는 않음)
    run(lambda s: s.execute(Permission.__table__.insert().values(kind="MENU", perm_key="apis", role_id="argus-superuser")))
    perm_router._menu_cache.clear()
    assert [i["target_type"] for i in client.get(f"{V1}/me/favorites").json()] == ["dataset"]
    assert client.put(f"{V1}/me/favorites/api/sales-api").status_code == 403
    assert run(lambda s: s.execute(select(UserFavorite.id))).all().__len__() == 2
    perm_router._menu_cache.clear()
    box["user"] = APIKEY
    assert client.get(f"{V1}/me/favorites").status_code == 403
    assert client.get(f"{V1}/me/datasets").status_code == 403


def test_owned_datasets(env) -> None:
    client, box, ids, _run = env
    page = client.get(f"{V1}/me/datasets").json()
    assert page["total"] == 2                                   # 생성(sales) + 소유자 목록(stock), 지워진 gone 은 빠짐
    by = {i["name"]: i for i in page["items"]}
    s = by["sales"]
    assert (s["quality_score"], s["quality_failed"]) == (96.0, 1)     # 가장 최근 점수
    assert s["holders"] == 2                                            # ACTIVE 보유자(중복 제거)
    assert (s["open_reports"], s["week_requests"]) == (2, 3)
    assert (s["rating_avg"], s["rating_count"]) == (4.0, 1)
    assert by["stock"]["quality_score"] is None and by["stock"]["holders"] == 0
    assert client.get(f"{V1}/me/datasets/count").json() == {"count": 2}
    box["user"] = BOB
    assert [i["name"] for i in client.get(f"{V1}/me/datasets").json()["items"]] == ["stock"]
    box["user"] = TokenUser(sub="n", username="nobody", roles=["argus-user"])
    assert client.get(f"{V1}/me/datasets").json() == {"items": [], "total": 0}


def test_week_requests_window(env) -> None:
    client, _box, ids, run = env
    run(lambda s: s.execute(update(AccessRequest).where(AccessRequest.req_code == "AR-0")
                            .values(created_at=datetime.now(UTC) - timedelta(days=8))))
    by = {i["name"]: i for i in client.get(f"{V1}/me/datasets").json()["items"]}
    assert by["sales"]["week_requests"] == 2
