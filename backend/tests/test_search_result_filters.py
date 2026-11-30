# SPDX-License-Identifier: Apache-2.0
"""통합 검색 결과 좁히기 — 데이터 소스 · 환경 · 태그 필터와 정렬 (TODO-078).

- 키워드 경로 ``keyword_search_ids`` 가 필터 조건을 거는지 (in-memory SQLite)
- 시맨틱 경로(pgvector 원문 SQL)에 붙는 조건과 바인드 값
- ``sort_dataset_results`` 정렬
- ``/catalog/search/unified`` 가 필터를 데이터셋 검색에만 넘기고, 정렬 · 잘못된 정렬 값을 처리하는지
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.catalog.models as cm
from app.catalog import service as catalog_service
from app.catalog.schemas import DatasetSummary, DatasourceCreate
from app.core.auth import TokenUser, get_optional_user
from app.core.database import Base, get_session
from app.permissions import router as perm
from app.permissions.models import Permission
from app.search import router as search_router
from app.search import service as search_service
from app.search.schemas import SemanticSearchResult
from app.search.service import (
    DatasetFilter,
    _dataset_filter_sql,
    keyword_search_ids,
    sort_dataset_results,
)
from tests.test_datasource_stage2 import _make_session

# ---------------------------------------------------------------------------
# DatasetFilter
# ---------------------------------------------------------------------------

def test_filter_from_query_parses_csv_and_blank():
    f = DatasetFilter.from_query(" ds-a , ds-b,", "PROD,DEV", "  pii ")
    assert f.datasources == ("ds-a", "ds-b")
    assert f.origins == ("PROD", "DEV")
    assert f.tag == "pii"
    assert not f.empty
    assert DatasetFilter.from_query(None, "", "  ").empty


def test_filter_sql_for_semantic_path():
    assert _dataset_filter_sql(None) == ("", {})
    assert _dataset_filter_sql(DatasetFilter()) == ("", {})
    sql, params = _dataset_filter_sql(DatasetFilter(datasources=("ds-a",), origins=("PROD",), tag="pii"))
    assert "s.datasource_id = ANY(:f_ds)" in sql
    assert "d.origin = ANY(:f_origins)" in sql
    assert "t.name = :f_tag" in sql
    # 값은 바인드로만 — SQL 문자열에 들어가지 않는다
    assert "ds-a" not in sql and "pii" not in sql
    assert params == {"f_ds": ["ds-a"], "f_origins": ["PROD"], "f_tag": "pii"}


# ---------------------------------------------------------------------------
# 키워드 경로
# ---------------------------------------------------------------------------

async def test_keyword_search_applies_dataset_filter():
    make_db = await _make_session()
    async with make_db() as db:
        conn = await db.connection()
        await conn.run_sync(lambda sc: [m.__table__.create(sc, checkfirst=True) for m in (cm.Tag, cm.DatasetTag)])
        await db.commit()
    async with make_db() as db:
        mysql = await catalog_service.create_datasource(db, DatasourceCreate(name="m", type="mysql"))
        pg = await catalog_service.create_datasource(db, DatasourceCreate(name="p", type="postgresql"))
        ids: dict[str, int] = {}
        for name, ds, origin in (
            ("orders_a", mysql, "PROD"),
            ("orders_b", mysql, "DEV"),
            ("orders_c", pg, "PROD"),
            ("customers", pg, "PROD"),
        ):
            d = cm.Dataset(urn=f"{ds.datasource_id}.{name}", name=name, datasource_id=ds.id,
                           origin=origin, qualified_name=name, status="active")
            db.add(d)
            await db.flush()
            ids[name] = d.id
        pii = cm.Tag(name="pii")
        other = cm.Tag(name="other")
        db.add_all([pii, other])
        await db.flush()
        db.add_all([
            cm.DatasetTag(dataset_id=ids["orders_b"], tag_id=pii.id),
            cm.DatasetTag(dataset_id=ids["orders_c"], tag_id=pii.id),
            cm.DatasetTag(dataset_id=ids["orders_a"], tag_id=other.id),
        ])
        await db.commit()

        async def kw(**f):
            got = await keyword_search_ids(db, "orders", dataset_filter=DatasetFilter(**f) if f else None)
            return {n for n, i in ids.items() if i in got}

        assert await kw() == {"orders_a", "orders_b", "orders_c"}
        assert await kw(datasources=(mysql.datasource_id,)) == {"orders_a", "orders_b"}
        assert await kw(datasources=(mysql.datasource_id, pg.datasource_id)) == {"orders_a", "orders_b", "orders_c"}
        assert await kw(origins=("PROD",)) == {"orders_a", "orders_c"}
        assert await kw(tag="pii") == {"orders_b", "orders_c"}
        assert await kw(tag="pii", origins=("PROD",)) == {"orders_c"}
        assert await kw(tag="없는태그") == set()
        assert await kw(datasources=("no-such-ds",)) == set()


# ---------------------------------------------------------------------------
# 정렬
# ---------------------------------------------------------------------------

_T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _result(ds_id: int, name: str, score: float, updated_days: int, origin: str = "PROD") -> SemanticSearchResult:
    summary = DatasetSummary(
        id=ds_id, urn=f"urn:{ds_id}", name=name, datasource_name="m", datasource_type="mysql",
        origin=origin, status="active", created_at=_T0, updated_at=_T0 + timedelta(days=updated_days),
    )
    return SemanticSearchResult(dataset=summary, score=score, match_type="keyword")


def test_sort_dataset_results():
    items = [_result(1, "beta", 0.9, 1), _result(2, "Alpha", 0.8, 3), _result(3, "gamma", 0.7, 2)]
    assert [r.dataset.id for r in sort_dataset_results(items, "relevance")] == [1, 2, 3]
    assert [r.dataset.id for r in sort_dataset_results(items, "name")] == [2, 1, 3]  # 대소문자 무시
    assert [r.dataset.id for r in sort_dataset_results(items, "updated")] == [2, 3, 1]
    # 원래 목록은 건드리지 않는다
    assert [r.dataset.id for r in items] == [1, 2, 3]


# ---------------------------------------------------------------------------
# 통합 검색 API
# ---------------------------------------------------------------------------

@pytest.fixture
async def make():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all, tables=[Permission.__table__])
    factory = async_sessionmaker(engine, expire_on_commit=False)
    perm._menu_cache.clear()
    yield factory
    perm._menu_cache.clear()
    await engine.dispose()


@pytest.fixture
def seen(monkeypatch):
    """검색 서비스 가짜 — 데이터셋 검색에 넘어온 필터를 기록하고 세 건을 돌려준다."""
    rec: dict = {}
    summaries = {i: _result(i, n, 0, d).dataset for i, n, d in ((1, "beta", 1), (2, "alpha", 3), (3, "gamma", 2))}

    async def fake_hybrid(session, q, limit=20, threshold=0.3, dataset_filter=None, **_):
        rec["dataset_filter"] = dataset_filter
        rec["limit"] = limit
        return [(1, 0.9, "keyword"), (2, 0.8, "keyword"), (3, 0.7, "keyword")]

    async def fake_entities(session, q, entity_types, limit=5, threshold=0.3, **kw):
        rec["entity_kwargs"] = kw
        rec["entity_limit"] = limit
        return {t: [(10, 0.8, "keyword")] for t in entity_types}

    async def fake_entity_result(session, entity_type, eid):
        return {"id": eid, "name": f"{entity_type}-{eid}", "extra": {}}

    async def fake_summary(session, ds_id):
        return summaries[ds_id]

    async def no_provider():
        return None

    monkeypatch.setattr(search_service, "hybrid_search", fake_hybrid)
    monkeypatch.setattr(search_service, "hybrid_search_entities", fake_entities)
    monkeypatch.setattr(search_service, "build_entity_result", fake_entity_result)
    monkeypatch.setattr(search_service, "_build_dataset_summary", fake_summary)
    monkeypatch.setattr(search_router, "get_provider", no_provider)
    return rec


async def _get(make, params: dict) -> httpx.Response:
    app = FastAPI()
    app.include_router(search_router.router, prefix="/api/v1")

    async def _session():
        async with make() as db:
            yield db

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_optional_user] = lambda: TokenUser(sub="u", username="u", roles=["argus-user"])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await c.get("/api/v1/catalog/search/unified", params={"q": "orders", **params})


async def test_unified_without_new_params_keeps_old_behaviour(make, seen):
    r = await _get(make, {})
    assert r.status_code == 200, r.text
    body = r.json()
    assert seen["dataset_filter"].empty
    assert [d["dataset"]["id"] for d in body["datasets"]] == [1, 2, 3]  # 연관도 순
    assert body["total"] == 3 + 4


async def test_unified_passes_filter_to_datasets_only_and_sorts(make, seen):
    r = await _get(make, {
        "datasource": "ds-a,ds-b", "origin": "PROD", "tag": "pii", "sort": "name",
        "limit": 50, "entity_limit": 20,
    })
    assert r.status_code == 200, r.text
    f = seen["dataset_filter"]
    assert f.datasources == ("ds-a", "ds-b") and f.origins == ("PROD",) and f.tag == "pii"
    assert seen["limit"] == 50 and seen["entity_limit"] == 20
    # 엔티티 검색에는 데이터셋 필터가 넘어가지 않는다
    assert "dataset_filter" not in seen["entity_kwargs"]
    assert [d["dataset"]["name"] for d in r.json()["datasets"]] == ["alpha", "beta", "gamma"]

    r = await _get(make, {"sort": "updated"})
    assert [d["dataset"]["id"] for d in r.json()["datasets"]] == [2, 3, 1]


async def test_unified_rejects_unknown_sort(make, seen):
    r = await _get(make, {"sort": "random"})
    assert r.status_code == 422
