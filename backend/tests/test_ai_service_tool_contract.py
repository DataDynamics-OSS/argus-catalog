# SPDX-License-Identifier: Apache-2.0
"""AI 서비스(ai-service)가 기대하는 백엔드 응답 · 요청 모양 (TODO-042) — 계약 테스트.

ai-service 의 어시스턴트 도구는 ``ai-service/tests/fixtures/backend_responses.json`` 의 응답 견본으로 매핑을
테스트한다. 여기서는 그 견본이 백엔드의 실제 모양과 같은지 본다 — 백엔드 응답 필드가 바뀌거나 빠지면 여기가 깨진다.

- 응답 모델이 있는 경로: 견본의 모든 키가 응답 모델(중첩 모델 포함)의 필드다.
- dict 를 돌려주는 경로(ERD · 리니지 · 규칙 추천): 실제 함수를 in-memory SQLite 로 돌려, 견본 키가 실제 응답에 있다.
- SQL 참조 대조(``POST /ai/sql/references``, TODO-038): validate_sql 도구에 실제 대조 결과를 넣으면 없는 테이블이 나온다.
- 실제 왕복: 데이터셋 상세를 실제 라우터로 받아 ai-service 도구에 넣으면 컬럼 개인정보 유형이 나온다(DEF-AST-001).
- enrich 작업(suggest · PII)이 반입하는 항목을 실제 반입 · 적용 함수에 넣으면 데이터셋에 반영된다.

ai-service 디렉터리가 없는 배포본(공개 저장소 등)에서는 건너뛴다.

실행:
    cd backend
    pytest tests/test_ai_service_tool_contract.py
"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
import types
import typing
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm

AI_DIR = Path(__file__).resolve().parents[2] / "ai-service"
FIXTURE = AI_DIR / "tests" / "fixtures" / "backend_responses.json"
pytestmark = pytest.mark.skipif(not FIXTURE.exists(), reason="ai-service 가 없는 배포본")


def _fixtures() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _ai_module(name: str):
    """ai-service 패키지(표준 라이브러리만 씀)를 경로에 넣어 불러온다."""
    if str(AI_DIR) not in sys.path:
        sys.path.insert(0, str(AI_DIR))
    return importlib.import_module(f"argus_catalog_ai.{name}")


# ---------------------------------------------------------------------------
# 응답 모델이 있는 경로 — 견본 키가 모델 필드인지
# ---------------------------------------------------------------------------

def _model_of(annotation):
    """주석에서 Pydantic 모델(또는 모델 목록의 원소 모델)을 찾는다. 없으면 None."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType, list):
        for arg in typing.get_args(annotation):
            m = _model_of(arg)
            if m is not None:
                return m
    return None


def _unknown_keys(value, model: type[BaseModel], where: str) -> list[str]:
    """견본 ``value`` 에서 ``model`` 에 없는 키(경로) 목록 — 중첩 모델까지."""
    if isinstance(value, list):
        return [k for i, v in enumerate(value) for k in _unknown_keys(v, model, f"{where}[{i}]")]
    out = []
    for key, v in value.items():
        field = model.model_fields.get(key)
        if field is None:
            out.append(f"{where}.{key}")
            continue
        sub = _model_of(field.annotation)
        if sub is not None and isinstance(v, (dict, list)):
            out += _unknown_keys(v, sub, f"{where}.{key}")
    return out


def _response_models() -> dict[str, type[BaseModel]]:
    from app.ai.schemas import SqlReferenceCheckResponse
    from app.alert.schemas import PaginatedAlerts
    from app.catalog.schemas import DatasetResponse, GlossaryTermResponse
    from app.change_mgmt.schemas import ChangeRequestResponse
    from app.quality.schemas import QualityResultResponse, QualityScoreResponse
    from app.search.schemas import UnifiedSearchResponse
    from app.standard.schemas import DatasetTermMapping, DictionaryResponse
    return {
        "GET /changes": ChangeRequestResponse,
        "GET /alerts": PaginatedAlerts,
        "POST /ai/sql/references": SqlReferenceCheckResponse,
        "GET /catalog/search/unified": UnifiedSearchResponse,
        "GET /catalog/datasets/{id}": DatasetResponse,
        "GET /quality/datasets/{id}/score": QualityScoreResponse,
        "GET /quality/datasets/{id}/results": QualityResultResponse,
        "GET /catalog/glossary": GlossaryTermResponse,
        "GET /standards/dictionaries": DictionaryResponse,
        "GET /standards/mappings/dataset": DatasetTermMapping,
    }


def test_fixture_keys_exist_in_response_models():
    fx = _fixtures()
    for key, model in _response_models().items():
        assert key in fx, key
        assert _unknown_keys(fx[key], model, key) == [], "백엔드 응답 모델에 없는 필드를 ai-service 가 기대합니다"


def test_response_models_are_the_routes_models():
    """위 대응표가 실제 라우터의 response_model 과 같은지 — 라우터가 모델을 바꾸면 대응표도 고친다."""
    from app.ai.router import router as ai_router
    from app.alert.router import router as alert_router
    from app.catalog.router import router as catalog_router
    from app.change_mgmt.router import router as change_router
    from app.quality.router import router as quality_router
    from app.search.router import router as search_router
    from app.standard.router import router as standard_router

    routes = {}
    for prefix, r in (("/catalog", catalog_router), ("/quality", quality_router),
                      ("/catalog/search", search_router), ("/standards", standard_router),
                      ("/changes", change_router), ("/alerts", alert_router), ("/ai", ai_router)):
        for route in r.routes:
            for method in getattr(route, "methods", set()) & {"GET", "POST"}:
                path = (prefix + route.path.removeprefix(r.prefix)).replace("{dataset_id}", "{id}")
                routes[f"{method} {path}"] = _model_of(route.response_model) if route.response_model else None
    for key, model in _response_models().items():
        assert routes.get(key) is model, (key, routes.get(key), model)


# ---------------------------------------------------------------------------
# dict 를 돌려주는 경로 — 실제 함수 결과와 대조
# ---------------------------------------------------------------------------

_TABLES = ["catalog_datasources", "catalog_datasets", "catalog_dataset_schemas", "catalog_tags",
           "catalog_dataset_tags", "catalog_owners", "argus_data_pipeline", "argus_dataset_lineage",
           "argus_dataset_column_mapping", "catalog_dataset_properties", "catalog_glossary_terms",
           "catalog_dataset_glossary_terms", "catalog_catalogs", "catalog_catalog_connections"]


@pytest.fixture
def db():
    from app.ai.models import AIGenerationLog
    from app.permissions.models import Permission
    from app.quality.models import DataProfile, QualityRule

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _init():
        async with engine.begin() as conn:
            for t in _TABLES:
                await conn.run_sync(lambda sc, t=t: cm.Base.metadata.tables[t].create(sc, checkfirst=True))
            for m in (DataProfile, QualityRule, AIGenerationLog, Permission):
                await conn.run_sync(lambda sc, m=m: m.__table__.create(sc, checkfirst=True))
            await conn.execute(text(
                "CREATE TABLE argus_query_lineage (id INTEGER PRIMARY KEY, datasource_id TEXT NOT NULL DEFAULT '',"
                " source_catalog TEXT NOT NULL DEFAULT '', source_table TEXT, target_catalog TEXT NOT NULL DEFAULT '',"
                " target_table TEXT, source_dataset_id INT, target_dataset_id INT, query_count INT DEFAULT 1,"
                " last_seen_at TIMESTAMP, query_hash TEXT)"))
            await conn.execute(text(
                "CREATE TABLE argus_column_lineage (id INTEGER PRIMARY KEY, query_lineage_id INT,"
                " source_column TEXT, target_column TEXT, transform_type TEXT)"))
        async with factory() as s:
            src = cm.Datasource(datasource_id="mysql-1", name="주문 DB", type="mysql", origin="PROD")
            s.add(src)
            await s.flush()
            orders = cm.Dataset(urn="mysql-1.sales.orders.PROD", name="sales.orders", qualified_name="sales.orders",
                                datasource_id=src.id, origin="PROD", status="active",
                                ddl="CREATE TABLE orders (order_id bigint, customer_id bigint, PRIMARY KEY (order_id), "
                                    "CONSTRAINT fk_orders_customer FOREIGN KEY (customer_id) REFERENCES customers (id))")
            customers = cm.Dataset(urn="mysql-1.sales.customers.PROD", name="sales.customers",
                                   qualified_name="sales.customers", datasource_id=src.id, origin="PROD",
                                   status="active", ddl="CREATE TABLE customers (id bigint, PRIMARY KEY (id))")
            mart = cm.Dataset(urn="mysql-1.mart.daily.PROD", name="mart.daily", qualified_name="mart.daily",
                              datasource_id=src.id, origin="PROD", status="active")
            s.add_all([orders, customers, mart])
            await s.flush()
            s.add_all([
                cm.DatasetSchema(dataset_id=orders.id, field_path="order_id", field_type="NUMBER", native_type="bigint",
                                 is_primary_key="true", nullable="false", ordinal=0),
                cm.DatasetSchema(dataset_id=orders.id, field_path="buyer_phone", field_type="STRING",
                                 native_type="varchar(20)", ordinal=1),
                cm.DatasetSchema(dataset_id=orders.id, field_path="customer_id", field_type="NUMBER", ordinal=2),
                cm.DatasetSchema(dataset_id=customers.id, field_path="id", field_type="NUMBER", is_primary_key="true",
                                 ordinal=0),
                cm.DatasetLineage(source_dataset_id=orders.id, target_dataset_id=mart.id, relation_type="ETL",
                                  lineage_source="MANUAL"),
                DataProfile(dataset_id=orders.id, row_count=20, profile_json=json.dumps([
                    {"column_name": "order_id", "column_type": "bigint", "total_count": 20, "null_count": 0,
                     "unique_count": 20, "min_value": "1", "max_value": "20"}])),
            ])
            await s.commit()
            return {"orders": orders.id, "customers": customers.id, "mart": mart.id}

    ids = asyncio.run(_init())
    yield factory, ids
    asyncio.run(engine.dispose())


def _keys(items) -> set[str]:
    return {k for it in items for k in it}


def test_erd_fixture_matches_build_erd(db):
    from app.catalog.erd import build_erd
    factory, ids = db

    async def _go():
        async with factory() as s:
            return await build_erd(s, ids["orders"])

    real = asyncio.run(_go())
    fx = _fixtures()["GET /catalog/datasets/{id}/erd"]
    assert set(fx) <= set(real)
    assert real["relations"], real
    assert _keys(fx["relations"]) <= _keys(real["relations"])
    assert _keys(fx["tables"]) <= _keys(real["tables"])


def test_lineage_fixture_matches_router(db):
    from app.catalog.router import router as catalog_router
    from app.core.database import get_session
    factory, ids = db
    app = FastAPI()
    app.include_router(catalog_router, prefix="/api/v1")

    async def _session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_session] = _session
    r = TestClient(app).get(f"/api/v1/catalog/datasets/{ids['orders']}/lineage?depth=1")
    assert r.status_code == 200, r.text
    real = r.json()
    fx = _fixtures()["GET /catalog/datasets/{id}/lineage"]
    assert real["edges"], real
    assert _keys(fx["nodes"]) <= _keys(real["nodes"])
    # 데이터셋 단위 리니지 엣지(견본 첫 엣지)의 키 — 쿼리 집계 엣지는 relationType 이 없다(도구가 빈 문자열로 받는다)
    assert set(fx["edges"][0]) <= _keys(real["edges"])


def test_recommendations_fixture_matches_service(db):
    from app.quality.service import recommend_rules
    factory, ids = db

    async def _go():
        async with factory() as s:
            return await recommend_rules(s, ids["orders"])

    real = asyncio.run(_go())
    assert real, "프로파일로 추천 후보가 나와야 한다"
    assert _keys(_fixtures()["GET /quality/datasets/{id}/rules/recommendations"]) <= _keys(real)


def test_dataset_dictionary_fixture_matches_router():
    import inspect

    from app.standard.router import get_dataset_dictionary
    assert '{"dictionary_id":' in inspect.getsource(get_dataset_dictionary)
    assert set(_fixtures()["GET /standards/datasets/{id}/dictionary"]) == {"dictionary_id"}


# ---------------------------------------------------------------------------
# 실제 왕복 — 백엔드 응답 → ai-service 도구, enrich 항목 → 백엔드 반입 · 적용
# ---------------------------------------------------------------------------

def test_dataset_detail_tool_reads_real_response_pii(db):
    """데이터셋 상세 응답에 컬럼 개인정보 유형이 있어야 어시스턴트가 개인정보 컬럼을 안다(DEF-AST-001)."""
    from app.catalog.router import router as catalog_router
    from app.core.auth import get_optional_user
    from app.core.database import get_session
    factory, ids = db

    async def _mark():
        async with factory() as s:
            col = (await s.execute(select(cm.DatasetSchema).where(cm.DatasetSchema.field_path == "buyer_phone"))).scalar_one()
            col.pii_type = "PHONE"
            await s.commit()
    asyncio.run(_mark())

    app = FastAPI()
    app.include_router(catalog_router, prefix="/api/v1")

    async def _session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_optional_user] = lambda: None
    client = TestClient(app)
    tools = _ai_module("tools")

    class Ctx(tools.ToolContext):
        def get(self, path):
            r = client.get("/api/v1" + path)
            assert r.status_code == 200, r.text
            return r.json()

    out = tools.get_dataset_detail(Ctx("http://x", "t"), ids["orders"])
    cols = {c["name"]: c for c in out["columns"]}
    assert cols["buyer_phone"]["pii"] == "PHONE" and cols["order_id"]["pii"] is None
    assert cols["order_id"]["pk"] is True and cols["order_id"]["type"] == "bigint"


def test_validate_sql_tool_reads_real_reference_check(db):
    """validate_sql 도구가 백엔드 SQL 참조 대조 결과로 없는 테이블을 알린다(TODO-038). 컬럼은 sqlglot 이 있을 때만."""
    from app.ai.sql_references import check_references
    factory, _ids = db
    tools = _ai_module("tools")

    class Ctx(tools.ToolContext):
        def post(self, path, payload):
            assert path == "/ai/sql/references"

            async def _go():
                async with factory() as s:
                    return await check_references(s, payload["sql"])
            return json.loads(json.dumps(asyncio.run(_go())))

    out = tools.validate_sql(Ctx("http://x", "t"),
                             "SELECT o.order_id FROM sales.orders o JOIN sales.ghost g ON g.id = o.customer_id")
    assert out["valid"] is False and out["missing_tables"] == ["sales.ghost"]
    assert out["tables"][0]["name"] == "sales.orders" and out["tables"][0]["dataset_id"]
    ok = tools.validate_sql(Ctx("http://x", "t"), "SELECT c.id FROM sales.customers c")
    assert ok["valid"] is True and ok["catalog_checked"] is True


def test_enrich_items_import_and_apply(db):
    """enrich 작업이 만든 제안(컬럼 설명 · 태그 · PII)을 실제 반입 · 적용하면 데이터셋에 반영된다."""
    from app.ai import service as ai_service
    from app.ai.models import AIGenerationLog
    tasks = _ai_module("tasks")
    factory, ids = db

    class Catalog:
        def __init__(self, dataset):
            self.dataset = dataset
            self.items: list[dict] = []

        def get_sample_rows(self, _i):
            return None

        def get_glossary_terms(self):
            return []

        def import_suggestions(self, _dataset_id, items, provider, model):
            self.items += items

        def update_dataset(self, *_a):
            raise AssertionError("PII · 컬럼 · 태그는 직접 수정하지 않는다")

    class LLM:
        def __init__(self, parsed):
            self.parsed = parsed

        def generate_json(self, *_a):
            return self.parsed, {"text": "", "prompt_tokens": 1, "completion_tokens": 1}

    async def _go():
        async with factory() as s:
            fields = (await s.execute(select(cm.DatasetSchema).where(cm.DatasetSchema.dataset_id == ids["orders"]))).scalars().all()
            dataset = {"id": ids["orders"], "name": "sales.orders",
                       "schema_fields": [{"id": f.id, "field_path": f.field_path, "field_type": f.field_type} for f in fields]}
            cat = Catalog(dataset)
            cfg = types.SimpleNamespace(mode="apply", model="m")
            tasks.run_columns(cat, LLM([{"name": "buyer_phone", "description": "구매자 전화번호"}]), cfg, dataset)
            tasks.run_tags(cat, LLM(["주문"]), cfg, dataset)
            tasks.run_pii(cat, LLM([{"name": "buyer_phone", "pii_type": "PHONE", "confidence": 0.9}]), cfg, dataset)
            res = await ai_service.import_suggestions(s, ids["orders"], cat.items, provider="agent", model="m")
            assert res["created"] == 3, res
            logs = (await s.execute(select(AIGenerationLog))).scalars().all()
            for log in logs:
                assert (await ai_service.apply_suggestion(s, log.id))["applied"] is True
            s.expire_all()
            phone = (await s.execute(select(cm.DatasetSchema).where(cm.DatasetSchema.field_path == "buyer_phone"))).scalar_one()
            assert phone.pii_type == "PHONE" and phone.description == "구매자 전화번호"
            tag_names = (await s.execute(select(cm.Tag.name).join(cm.DatasetTag, cm.DatasetTag.tag_id == cm.Tag.id)
                                         .where(cm.DatasetTag.dataset_id == ids["orders"]))).scalars().all()
            assert tag_names == ["주문"]

    asyncio.run(_go())
