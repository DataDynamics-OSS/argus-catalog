"""사용자 포털 데이터 목록 검색 · 검색 조건 · 조회수(TODO-UI-003)."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
from app.access.models import AccessRequest
from app.agents.models import AIAgent
from app.apis.models import CatalogApi
from app.core.auth import TokenUser, get_optional_user
from app.core.config import settings
from app.core.database import get_session
from app.hub import router as hub_router_mod
from app.hub import service
from app.mcp_servers.models import McpServer
from app.models.models import RegisteredModel
from app.oci_hub.models import OciModel
from app.permissions.models import Permission
from app.ratings.models import DatasetRating

V1 = "/api/v1"

TABLES = (
    "catalog_organizations", "catalog_systems", "catalog_datasources", "catalog_datasets", "catalog_owners",
    "catalog_dataset_schemas", "catalog_tags", "catalog_dataset_tags", "catalog_taxonomies", "catalog_categories",
    "catalog_dataset_categories",
)


def _admin() -> TokenUser:
    return TokenUser(sub="root", username="root", roles=[settings.auth_keycloak_admin_role])


# ---------------------------------------------------------------------------
# 순수 로직
# ---------------------------------------------------------------------------

def test_filter_from_query_and_allows() -> None:
    f = service.HubFilter.from_query(" 매출 ", "dataset,api,bogus", "1, x,2", "MySQL", "table,rest", "3", False)
    assert f.q == "매출" and f.types == {"dataset", "api"} and f.categories == {1, 2}
    assert f.platforms == {"mysql"} and f.formats == {"TABLE", "REST"} and f.orgs == {3}
    assert f.dataset_formats == {"TABLE"} and f.api_formats == {"REST"}

    # 데이터셋 전용 조건을 고르면 다른 종류는 빠진다
    cat = service.HubFilter(categories=frozenset({1}))
    assert cat.allows("dataset") and not cat.allows("api") and not cat.allows("agent")
    # 형식: API 형식만 고르면 데이터셋은 빠지고, 모델 · 에이전트는 형식이 없어 빠진다
    rest = service.HubFilter(formats=frozenset({"REST"}))
    assert rest.allows("api") and not rest.allows("dataset") and not rest.allows("model")
    # 소유 부서: 모델에는 부서가 없다
    org = service.HubFilter(orgs=frozenset({1}))
    assert org.allows("dataset") and org.allows("api") and org.allows("agent") and not org.allows("model")
    # 자산 유형
    assert not service.HubFilter(types=frozenset({"api"})).allows("dataset")


def test_view_dedupe() -> None:
    service._recent_views.clear()
    assert service.should_count_view("alice", 1, 100.0)
    assert not service.should_count_view("alice", 1, 100.0 + 60)
    assert service.should_count_view("bob", 1, 160.0)
    assert service.should_count_view("alice", 1, 100.0 + service.VIEW_DEDUPE_SECONDS + 1)


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _init() -> dict:
        async with engine.begin() as conn:
            for t in TABLES:
                await conn.run_sync(lambda sc, t=t: cm.Base.metadata.tables[t].create(sc, checkfirst=True))
            for m in (AccessRequest, DatasetRating, CatalogApi, RegisteredModel, OciModel, AIAgent, McpServer, Permission):
                await conn.run_sync(lambda sc, m=m: m.__table__.create(sc, checkfirst=True))
        async with factory() as db:
            sales = cm.Organization(name="영업기획팀")
            crm = cm.Organization(name="CRM팀")
            db.add_all([sales, crm])
            await db.flush()
            sys_sales = cm.System(name="영업 DW", org_id=sales.id)
            db.add(sys_sales)
            await db.flush()
            hive = cm.Datasource(datasource_id="h", name="sales_dw", type="hive", origin="PROD", system_id=sys_sales.id)
            my = cm.Datasource(datasource_id="m", name="crm", type="MySQL", origin="PROD")
            db.add_all([hive, my])
            await db.flush()
            tax = cm.Taxonomy(name="업무 도메인")
            db.add(tax)
            await db.flush()
            c_sales = cm.Category(taxonomy_id=tax.id, name="영업 · 매출")
            db.add(c_sales)
            await db.flush()
            c_daily = cm.Category(taxonomy_id=tax.id, name="일 매출", parent_id=c_sales.id)
            db.add(c_daily)
            await db.flush()
            ids = {}
            for key, src, ttype, fmt, views in (
                ("monthly_sales", hive, "TABLE", None, 5),
                ("daily_sales", hive, "TABLE", "parquet", 50),
                ("customer", my, "VIEW", None, 0),
                ("gone", my, "TABLE", None, 999),
            ):
                d = cm.Dataset(urn=f"urn:argus:dataset:{src.datasource_id}:{key}", name=key, datasource_id=src.id, origin="PROD",
                               status="removed" if key == "gone" else "active", table_type=ttype, data_format=fmt,
                               view_count=views, description=f"{key} 설명")
                db.add(d)
                await db.flush()
                ids[key] = d.id
            db.add(cm.DatasetCategory(dataset_id=ids["monthly_sales"], category_id=c_sales.id))
            db.add(cm.DatasetCategory(dataset_id=ids["daily_sales"], category_id=c_daily.id))
            tag = cm.Tag(name="매출")
            db.add(tag)
            await db.flush()
            db.add(cm.DatasetTag(dataset_id=ids["daily_sales"], tag_id=tag.id))
            db.add_all([
                DatasetRating(dataset_id=ids["customer"], username="a", rating=5),
                DatasetRating(dataset_id=ids["customer"], username="b", rating=4),
                DatasetRating(dataset_id=ids["monthly_sales"], username="a", rating=3),
            ])
            for status in ("SUBMITTED", "APPROVED", "CANCELLED"):
                db.add(AccessRequest(req_code=f"AR-{status}", dataset_id=ids["daily_sales"], requester="a",
                                     access_level="READ", purpose="x", usage="ANALYSIS", status=status,
                                     valid_from=date(2026, 1, 1), valid_until=date(2026, 12, 31)))
            db.add_all([
                CatalogApi(name="sales-api", urn="api:sales", version="1", status="published", protocol="REST",
                           department="영업기획팀", description="매출 조회"),
                CatalogApi(name="crm-gql", urn="api:crm", version="1", status="deprecated", protocol="GraphQL",
                           department="CRM팀"),
                CatalogApi(name="draft-api", urn="api:draft", version="1", status="draft", protocol="REST"),
                RegisteredModel(name="demand", urn="m:demand", status="active", description="매출 예측"),
                OciModel(name="vision", status="production"),
                OciModel(name="wip", status="draft"),
                AIAgent(name="helper", urn="agent:helper", status="active", department="CRM팀"),
                McpServer(name="tools", urn="mcp:tools", status="active"),
                McpServer(name="old", urn="mcp:old", status="draft"),
            ])
            await db.commit()
            return ids

    ids = asyncio.run(_init())

    async def _no_provider():
        return None

    from app.search import service as search_service
    monkeypatch.setattr(search_service, "get_provider", _no_provider)
    monkeypatch.setattr(hub_router_mod, "get_provider", _no_provider)

    # AI-Ready 판정은 따로 시험한다 — 여기서는 매출 일별만 충족으로
    async def _ai_ready(session, ds_ids):
        return {i: i == ids["daily_sales"] for i in ds_ids}
    monkeypatch.setattr(service, "_ai_ready_map", _ai_ready)
    service._recent_views.clear()

    app = FastAPI()
    app.include_router(hub_router_mod.router, prefix=V1)

    async def _session():
        async with factory() as db:
            yield db

    who: dict = {"user": _admin()}
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_optional_user] = lambda: who["user"]
    yield TestClient(app), who, ids, factory
    asyncio.run(engine.dispose())


def _search(c: TestClient, **params) -> dict:
    r = c.get(f"{V1}/hub/search", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_all_tab_counts_and_visibility(env) -> None:
    c, _who, ids, _f = env
    body = _search(c)
    # 지운 데이터셋 · 초안 API · 초안 모델 · 초안 MCP 는 보이지 않는다
    assert body["counts"] == {"dataset": 3, "api": 2, "model": 2, "agent": 2, "all": 9}
    ds = {d["name"]: d for d in body["datasets"]["items"]}
    assert set(ds) == {"monthly_sales", "daily_sales", "customer"}
    daily = ds["daily_sales"]
    assert daily["format"] == "Parquet" and daily["categories"] == ["일 매출"] and daily["org_name"] == "영업기획팀"
    # 분류는 체계 이름과 최상위부터의 경로로도 온다
    ref = daily["category_refs"][0]
    assert ref["taxonomy"] == "업무 도메인" and ref["path"] == ["영업 · 매출", "일 매출"] and len(ref["path_ids"]) == 2
    assert ds["customer"]["category_refs"] == []
    assert daily["tags"] == ["매출"] and daily["request_count"] == 2 and daily["ai_ready"] is True
    assert ds["customer"]["format"] == "뷰" and ds["customer"]["rating_avg"] == 4.5 and ds["customer"]["rating_count"] == 2
    assert {a["kind"] for a in body["models"]["items"]} == {"mlflow", "oci"}
    assert {a["kind"] for a in body["agents"]["items"]} == {"agent", "mcp"}


def test_filters(env) -> None:
    c, _who, ids, factory = env

    async def _cat_id(name: str) -> int:
        async with factory() as db:
            return (await db.execute(select(cm.Category.id).where(cm.Category.name == name))).scalar_one()

    parent = asyncio.run(_cat_id("영업 · 매출"))
    # 분류는 하위 분류까지, 다른 종류는 0건
    body = _search(c, category=str(parent))
    assert {d["name"] for d in body["datasets"]["items"]} == {"monthly_sales", "daily_sales"}
    assert body["counts"]["api"] == 0 and body["counts"]["model"] == 0
    # 미분류(none) — 분류가 없는 데이터셋, 분류와 함께 고르면 또는
    assert {d["name"] for d in _search(c, category="none")["datasets"]["items"]} == {"customer"}
    assert _search(c, category=f"none,{parent}")["counts"]["dataset"] == 3
    assert _search(c, category="none")["counts"]["api"] == 0

    assert _search(c, platform="mysql")["counts"]["dataset"] == 1
    # 형식 — 데이터셋(뷰) 과 API(REST) 를 함께
    body = _search(c, format="VIEW,REST")
    assert body["counts"]["dataset"] == 1 and body["counts"]["api"] == 1 and body["counts"]["agent"] == 0
    assert _search(c, ai_ready="true")["counts"] == {"dataset": 1, "api": 0, "model": 0, "agent": 0, "all": 1}
    assert _search(c, types="api,agent")["counts"]["dataset"] == 0


def test_org_filter(env) -> None:
    c, _who, _ids, factory = env

    async def _org(name: str) -> int:
        async with factory() as db:
            return (await db.execute(select(cm.Organization.id).where(cm.Organization.name == name))).scalar_one()

    body = _search(c, org=str(asyncio.run(_org("영업기획팀"))))
    assert body["counts"]["dataset"] == 2 and body["counts"]["api"] == 1 and body["counts"]["model"] == 0
    body = _search(c, org=str(asyncio.run(_org("CRM팀"))))
    assert body["counts"]["dataset"] == 0 and body["counts"]["api"] == 1 and body["counts"]["agent"] == 1


def test_keyword_sort_and_paging(env) -> None:
    c, _who, _ids, _f = env
    body = _search(c, q="sales", tab="dataset")
    assert body["counts"]["dataset"] == 2
    assert all(d["score"] is not None for d in body["datasets"]["items"])
    # API 는 이름 · 설명으로 찾는다("매출 조회")
    assert _search(c, q="매출")["counts"]["api"] == 1

    names = lambda b: [d["name"] for d in b["datasets"]["items"]]  # noqa: E731
    assert names(_search(c, tab="dataset", sort="views")) == ["daily_sales", "monthly_sales", "customer"]
    assert names(_search(c, tab="dataset", sort="rating"))[0] == "customer"
    # 종류 탭은 쪽 단위로, 다른 종류는 건수만
    p2 = _search(c, tab="dataset", sort="views", page=2, page_size=2)
    assert names(p2) == ["customer"] and p2["apis"]["items"] == [] and p2["counts"]["api"] == 2


def test_menu_permission_hides_kind(env) -> None:
    c, who, _ids, factory = env

    # API 메뉴를 관리자 전용(__none__)으로 — 일반 사용자에게는 API 가 0건
    async def _deny_apis():
        async with factory() as db:
            db.add(Permission(kind="MENU", perm_key="apis", role_id="__none__"))
            await db.commit()
    asyncio.run(_deny_apis())
    from app.permissions import router as perm_router
    perm_router._menu_cache.clear()
    who["user"] = TokenUser(sub="alice", username="alice", roles=["argus-user"])
    assert _search(c)["counts"]["api"] == 0


def test_facets(env) -> None:
    c, _who, _ids, _f = env
    r = c.get(f"{V1}/hub/search/facets")
    assert r.status_code == 200, r.text
    body = r.json()
    cats = {x["name"]: x["count"] for x in body["taxonomies"][0]["categories"]}
    # 상위 분류 건수는 하위 분류까지 합친다(겹치면 한 번)
    assert cats == {"영업 · 매출": 2, "일 매출": 1}
    assert body["uncategorized"] == 1 and body["dataset_total"] == 3
    assert {p["value"]: (p["label"], p["count"]) for p in body["platforms"]} == {"hive": ("Hive", 2), "mysql": ("MySQL", 1)}
    fmts = {f["value"]: f["count"] for f in body["formats"]}
    assert fmts == {"TABLE": 1, "PARQUET": 1, "VIEW": 1, "REST": 1, "GRAPHQL": 1}
    assert [o["name"] for o in body["orgs"]] == ["CRM팀", "영업기획팀"]


def test_view_count(env) -> None:
    c, who, ids, factory = env
    ds = ids["customer"]

    async def _row():
        async with factory() as db:
            d = (await db.execute(select(cm.Dataset).where(cm.Dataset.id == ds))).scalar_one()
            return d.view_count, d.updated_at
    _before, updated = asyncio.run(_row())

    assert c.post(f"{V1}/hub/datasets/{ds}/view").json() == {"counted": True, "view_count": 1}
    # 같은 사람이 곧바로 다시 열면 세지 않는다
    assert c.post(f"{V1}/hub/datasets/{ds}/view").json() == {"counted": False}
    who["user"] = TokenUser(sub="bob", username="bob", roles=["argus-user"])
    assert c.post(f"{V1}/hub/datasets/{ds}/view").json()["view_count"] == 2
    # 수정일은 바뀌지 않는다
    assert asyncio.run(_row()) == (2, updated)
    # 지운 · 없는 데이터셋
    who["user"] = TokenUser(sub="carol", username="carol", roles=["argus-user"])
    assert c.post(f"{V1}/hub/datasets/{ids['gone']}/view").status_code == 404
    assert c.post(f"{V1}/hub/datasets/99999/view").status_code == 404
