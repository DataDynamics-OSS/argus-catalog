"""사용자 포털 AI 모델·에이전트 목록 — 종류별 카드 · 숫자 · 필터 · 건수 · 메뉴 권한(TODO-UI-006)."""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.agents.models import AIAgent, AIAgentDataAccess, AIAgentTool
from app.core.auth import TokenUser, get_optional_user
from app.core.config import settings
from app.core.database import get_session
from app.hub import ai_service
from app.hub import router as hub_router_mod
from app.hub.schemas import HubAiCard
from app.mcp_servers.models import McpServer, McpServerResource, McpServerTool
from app.models.models import ModelCard, ModelDownloadLog, ModelVersion, RegisteredModel
from app.oci_hub.models import OciModel, OciModelDownloadLog, OciModelVersion
from app.permissions import router as perm_router
from app.permissions.models import Permission
from app.usermgr.models import ArgusUser

URL = "/api/v1/hub/ai/search"


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw):  # sqlite 테스트 DB 용 — OCI 버전 메타데이터 칸
    return "JSON"

ADMIN = TokenUser(sub="a", username="admin", roles=[settings.auth_keycloak_admin_role])
USER = TokenUser(sub="u", username="user", roles=["argus-user"])

TABLES = (RegisteredModel, ModelVersion, ModelCard, ModelDownloadLog, OciModel, OciModelVersion, OciModelDownloadLog,
          AIAgent, AIAgentTool, AIAgentDataAccess, McpServer, McpServerTool, McpServerResource, ArgusUser, Permission)


@pytest.fixture
def env():
    perm_router._menu_cache.clear()   # 앞 테스트(test_hub_search 등)가 채운 메뉴 권한 캐시가 남지 않게
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _init():
        async with engine.begin() as conn:
            for m in TABLES:
                await conn.run_sync(lambda sc, m=m: m.__table__.create(sc, checkfirst=True))
        async with factory() as db:
            db.add(ArgusUser(username="kim", email="kim@x", first_name="", last_name="kim", password_hash="x",
                             department="데이터사이언스팀", role_id=1))
            demand = RegisteredModel(name="demand", urn="urn:registeredmodel:demand", description="주간 수요 예측", owner="kim", status="active")
            churn = RegisteredModel(name="churn", urn="urn:registeredmodel:churn", description="이탈 예측", owner="nobody", status="active")
            gone = RegisteredModel(name="gone", urn="urn:registeredmodel:gone", status="deleted")
            db.add_all([demand, churn, gone])
            await db.flush()
            db.add_all([
                ModelVersion(model_id=demand.id, version=1, stage="ARCHIVED", status="READY"),
                ModelVersion(model_id=demand.id, version=2, stage="PRODUCTION", status="READY"),
                ModelVersion(model_id=churn.id, version=1, stage="STAGING", status="READY"),
                ModelCard(model_id=demand.id, framework="XGBoost", license="사내 전용"),
                ModelDownloadLog(model_name="demand", version=2, download_type="sdk"),
                ModelDownloadLog(model_name="demand", version=2, download_type="sdk"),
            ])
            oci = OciModel(name="img-cls", display_name="상품 이미지 분류기", task="image-classification",
                           framework="PyTorch", license="Apache-2.0", owner="kim", version_count=3, download_count=7,
                           status="production")
            draft = OciModel(name="wip", status="draft")
            db.add_all([oci, draft])
            await db.flush()
            db.add(OciModelVersion(model_id=oci.id, version=3, content_digest="sha256:x"))
            agent = AIAgent(name="sql-helper", urn="urn:aiagent:sql-helper", display_name="데이터 질의 도우미", department="AI랩", category="분석",
                            framework="LangGraph", risk_tier="limited", autonomy_level="advisory", status="active",
                            tags=["sql"])
            retired = AIAgent(name="old", urn="urn:aiagent:old", status="retired")
            mcp = McpServer(name="catalog-mcp", urn="urn:mcpserver:catalog-mcp", display_name="데이터 카탈로그 MCP", department="데이터플랫폼팀",
                            category="분석", license="MIT", supported_transports=["stdio", "streamable-http"],
                            status="deprecated")
            db.add_all([agent, retired, mcp])
            await db.flush()
            db.add_all([
                AIAgentTool(agent_id=agent.id, name="run_sql"), AIAgentTool(agent_id=agent.id, name="search"),
                AIAgentDataAccess(agent_id=agent.id, dataset_id=1, access="read"),
                McpServerTool(mcp_server_id=mcp.id, name="search"), McpServerTool(mcp_server_id=mcp.id, name="lineage"),
                McpServerTool(mcp_server_id=mcp.id, name="removed", removed_at=__import__("datetime").datetime(2026, 1, 1)),
                McpServerResource(mcp_server_id=mcp.id, uri="catalog://datasets"),
            ])
            await db.commit()

    asyncio.run(_init())
    box = {"user": ADMIN}

    async def _session():
        async with factory() as s:
            yield s

    app = FastAPI()
    app.include_router(hub_router_mod.router, prefix="/api/v1")
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_optional_user] = lambda: box["user"]

    def deny_menu(key: str):
        async def _d():
            async with factory() as s:
                s.add(Permission(kind="MENU", perm_key=key, role_id="__none__"))
                await s.commit()
        asyncio.run(_d())

    yield TestClient(app), box, deny_menu
    asyncio.run(engine.dispose())


def _by_name(body: dict) -> dict[str, dict]:
    return {c["name"]: c for c in body["items"]}


def test_cards_counts_and_numbers(env) -> None:
    client, _box, _deny = env
    body = client.get(URL).json()
    assert body["counts"] == {"all": 5, "mlflow": 2, "oci": 1, "agent": 1, "mcp": 1}       # 삭제 · 초안 · 폐기는 빠짐
    cards = _by_name(body)
    d = cards["demand"]
    assert (d["stage"], d["latest_version"], d["versions"], d["downloads"]) == ("PRODUCTION", "2", 2, 2)
    assert (d["framework"], d["license"], d["department"]) == ("XGBoost", "사내 전용", "데이터사이언스팀")
    assert cards["churn"]["department"] is None and cards["churn"]["stage"] == "STAGING"
    o = cards["img-cls"]
    assert (o["category"], o["latest_version"], o["versions"], o["downloads"]) == ("image-classification", "3", 3, 7)
    a = cards["sql-helper"]
    assert (a["tools"], a["data_access"], a["risk_tier"], a["autonomy_level"]) == (2, 1, "limited", "advisory")
    m = cards["catalog-mcp"]
    assert (m["tools"], m["resources"], m["transports"]) == (2, 1, ["stdio", "streamable-http"])


def test_tab_filters_and_facets(env) -> None:
    client, _box, _deny = env
    mlflow = client.get(URL, params={"tab": "mlflow"}).json()
    # MLflow 에 뜻 있는 필터만, 값이 하나도 없는 필터(분류)는 빠진다
    assert mlflow["total"] == 2 and set(mlflow["facets"]) == {"dept", "stage", "framework", "license"}
    assert {v["value"]: v["count"] for v in mlflow["facets"]["stage"]} == {"PRODUCTION": 1, "STAGING": 1}

    prod = client.get(URL, params={"tab": "mlflow", "stage": "PRODUCTION"}).json()
    assert [c["name"] for c in prod["items"]] == ["demand"]
    # 자기 필터는 빼고 센다 — 단계를 골라도 단계 값 건수는 그대로
    assert {v["value"]: v["count"] for v in prod["facets"]["stage"]} == {"PRODUCTION": 1, "STAGING": 1}

    # 한 종류 전용 필터를 고르면 다른 종류는 빠진다(전체 탭에서도)
    risky = client.get(URL, params={"risk": "limited"}).json()
    assert risky["counts"]["all"] == 1 and [c["kind"] for c in risky["items"]] == ["agent"]

    # 분류 · 부서는 여러 종류 공통
    assert client.get(URL, params={"category": "분석"}).json()["counts"]["all"] == 2
    assert client.get(URL, params={"dept": "데이터사이언스팀"}).json()["counts"] == {
        "all": 2, "mlflow": 1, "oci": 1, "agent": 0, "mcp": 0}
    # 검색어 — 이름 · 표시 이름 · 설명 · 부서
    assert [c["name"] for c in client.get(URL, params={"q": "질의"}).json()["items"]] == ["sql-helper"]


def test_sort_and_paging(env) -> None:
    client, _box, _deny = env
    by_dl = client.get(URL, params={"sort": "downloads"}).json()["items"]
    assert [c["name"] for c in by_dl[:2]] == ["img-cls", "demand"]
    labels = [c["display_name"] or c["name"] for c in client.get(URL, params={"sort": "name"}).json()["items"]]
    assert labels == sorted(labels, key=str.lower)   # 보이는 이름(표시 이름 우선) 순
    page2 = client.get(URL, params={"page_size": 2, "page": 3}).json()
    assert page2["total"] == 5 and len(page2["items"]) == 1


def test_menu_permissions_hide_kinds(env) -> None:
    client, box, deny = env
    deny("ai-agents")
    deny("models")
    box["user"] = USER
    body = client.get(URL, params={"tab": "agent"}).json()
    assert body["kinds"] == ["oci", "mcp"] and body["tab"] == "all"
    assert body["counts"] == {"all": 2, "oci": 1, "mcp": 1}


def test_filter_parsing_ignores_unknown() -> None:
    f = ai_service.AiFilter.from_query(" x ", stage="PRODUCTION, ,STAGING", bogus="1", dept="")
    assert f.q == "x" and f.picked == {"stage": frozenset({"PRODUCTION", "STAGING"})}
    card = HubAiCard(kind="agent", id=1, name="a", status="active")
    assert not ai_service._passes(card, f)          # 단계는 MLflow 전용 — 다른 종류는 빠진다
