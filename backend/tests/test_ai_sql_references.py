# SPDX-License-Identifier: Apache-2.0
"""SQL 테이블 · 컬럼 카탈로그 대조 (TODO-038) — 어시스턴트 validate_sql 도구가 부르는 ``POST /ai/sql/references``.

sqlglot 이 있으면 컬럼까지, 없으면(또는 해석 실패) FROM · JOIN 의 테이블만 본다. sqlglot 경로 테스트는 sqlglot 이
설치된 환경에서만 돈다.

실행:
    cd backend
    pytest tests/test_ai_sql_references.py
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
from app.ai import sql_references
from app.ai.schemas import SqlReferenceCheckResponse
from app.core.auth import TokenUser


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(cm.Base.metadata.create_all, tables=[
            cm.Base.metadata.tables[t] for t in ("catalog_datasources", "catalog_catalogs", "catalog_datasets",
                                                 "catalog_dataset_schemas")])
    make = async_sessionmaker(engine, expire_on_commit=False)
    async with make() as s:
        src = cm.Datasource(datasource_id="mysql-1", name="주문 DB", type="mysql", origin="PROD")
        s.add(src)
        await s.flush()
        orders = cm.Dataset(urn="u1", name="sales.orders", datasource_id=src.id, origin="PROD", status="active")
        customers = cm.Dataset(urn="u2", name="sales.customers", datasource_id=src.id, origin="PROD", status="active")
        gone = cm.Dataset(urn="u3", name="sales.old_orders", datasource_id=src.id, origin="PROD", status="removed")
        under = cm.Dataset(urn="u4", name="sales.a_b", datasource_id=src.id, origin="PROD", status="active")
        s.add_all([orders, customers, gone, under])
        await s.flush()
        for ds, cols in ((orders, ["order_id", "customer_id", "amount", "address.city"]),
                         (customers, ["id", "name"]), (gone, ["order_id"])):
            s.add_all([cm.DatasetSchema(dataset_id=ds.id, field_path=c, field_type="STRING", ordinal=i)
                       for i, c in enumerate(cols)])
        await s.commit()
        yield s
    await engine.dispose()


def _no_sqlglot(monkeypatch):
    """sqlglot 이 없는 배포처럼 — import 가 실패하게."""
    import builtins
    real = builtins.__import__

    def fake(name, *a, **kw):
        if name == "sqlglot" or name.startswith("sqlglot."):
            raise ImportError(name)
        return real(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake)


# ---------------------------------------------------------------- 정규식 폴백 (sqlglot 없음)

async def test_basic_fallback_checks_tables_only(session, monkeypatch):
    _no_sqlglot(monkeypatch)
    sql = """
        WITH recent AS (SELECT * FROM sales.orders WHERE note = 'from fake_table')
        -- join ghost_in_comment
        SELECT r.order_id, c.nope FROM recent r JOIN `sales`.`customers` c ON r.customer_id = c.id
        LEFT JOIN sales.ghost g ON g.id = r.order_id, LATERAL unnest(x) u
        JOIN sales.old_orders o ON o.order_id = r.order_id
    """
    r = await sql_references.check_references(session, sql)
    SqlReferenceCheckResponse.model_validate(r)
    assert r["parser"] == "basic" and r["columns_checked"] is False and "sqlglot" in r["note"]
    assert [t["name"] for t in r["tables"]] == ["sales.orders", "sales.customers", "sales.ghost", "sales.old_orders"]
    # 사라진(removed) 데이터셋은 없는 것으로 본다 · CTE · 문자열 · 주석 속 이름은 보지 않는다
    assert r["missing_tables"] == ["sales.ghost", "sales.old_orders"]
    assert r["missing_columns"] == []
    assert r["tables"][0]["datasets"][0]["name"] == "sales.orders"


async def test_basic_fallback_matches_short_and_long_names(session, monkeypatch):
    _no_sqlglot(monkeypatch)
    r = await sql_references.check_references(session, "SELECT * FROM orders JOIN hive.sales.customers ON 1=1 JOIN ab")
    assert [(t["name"], t["found"]) for t in r["tables"]] == [
        ("orders", True), ("hive.sales.customers", True), ("ab", False)]
    # LIKE 의 '_' 는 와일드카드가 아니다 — 'sales.a_b' 가 'ab' 로 잡히지 않는다
    r = await sql_references.check_references(session, "SELECT * FROM a_b")
    assert r["missing_tables"] == []


async def test_router_endpoint(session, monkeypatch):
    from app.ai import router as ai_router
    from app.ai.schemas import SqlReferenceCheckRequest
    _no_sqlglot(monkeypatch)
    r = await ai_router.check_sql_references(
        SqlReferenceCheckRequest(sql="SELECT * FROM sales.nothing"), TokenUser(sub="u", username="u"), session)
    assert r["missing_tables"] == ["sales.nothing"]


def test_router_registers_route():
    from app.ai.router import router
    route = next(r for r in router.routes if getattr(r, "path", "") == "/ai/sql/references")
    assert route.methods == {"POST"} and route.response_model is SqlReferenceCheckResponse


# ---------------------------------------------------------------- sqlglot 경로

async def test_sqlglot_finds_missing_tables_and_columns(session):
    pytest.importorskip("sqlglot")
    sql = """
        WITH big AS (SELECT customer_id, SUM(amount) AS total FROM sales.orders GROUP BY customer_id)
        SELECT o.order_id, o.missing_col, c.name, c.ghost, sales.orders.amount, o.address.city
        FROM sales.orders o
        JOIN sales.customers c ON o.customer_id = c.id
        JOIN big b ON b.customer_id = c.id
        WHERE b.total > 10 AND ROWNUM < 5
    """
    r = await sql_references.check_references(session, sql)
    SqlReferenceCheckResponse.model_validate(r)
    assert r["parser"] == "sqlglot" and r["columns_checked"] is True and r["note"] is None
    assert r["missing_tables"] == []
    assert r["missing_columns"] == [{"table": "sales.orders", "column": "missing_col"},
                                    {"table": "sales.customers", "column": "ghost"}]


async def test_sqlglot_unqualified_columns(session):
    pytest.importorskip("sqlglot")
    r = await sql_references.check_references(
        session, "SELECT order_id, nope, amount * 2 AS twice FROM sales.orders ORDER BY twice")
    assert r["missing_columns"] == [{"table": None, "column": "nope"}]
    # 테이블 하나라도 카탈로그에 없으면 한정자 없는 컬럼은 판단하지 않는다
    r = await sql_references.check_references(session, "SELECT nope FROM sales.orders JOIN sales.ghost ON 1 = 1")
    assert r["missing_tables"] == ["sales.ghost"] and r["missing_columns"] == []
    # 서브쿼리가 있으면 한정자 없는 컬럼은 판단하지 않는다
    r = await sql_references.check_references(
        session, "SELECT x FROM (SELECT order_id AS x FROM sales.orders) t")
    assert r["missing_columns"] == []


async def test_sqlglot_parse_failure_falls_back(session):
    pytest.importorskip("sqlglot")
    r = await sql_references.check_references(session, "SELECT FROM WHERE sales.orders ((")
    assert r["parser"] == "basic" and r["columns_checked"] is False and "해석하지 못해" in r["note"]
