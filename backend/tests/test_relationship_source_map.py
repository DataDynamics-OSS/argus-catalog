# SPDX-License-Identifier: Apache-2.0
"""컬럼 관계(쿼리 JOIN 키)가 수동 데이터셋 원천 매핑을 따르는지 (TODO-CAT-006) — in-memory SQLite.

- 데이터 소스 X 의 ``sales.orders`` 에 매핑된 수동 데이터셋은 X 의 JOIN 키 적재에서 그 테이블로 해석된다.
- 데이터 소스 범위 초기화(reset)는 매핑된 수동 데이터셋의 관계도 같은 범위로 지운다.
- 매핑 표가 없는 이전 스키마에서도 적재는 종전대로 된다.

실행:
    cd backend
    pytest tests/test_relationship_source_map.py
"""

from __future__ import annotations

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
from app.catalog import relationship_service as rs

_TABLES = ["catalog_datasources", "catalog_datasets", "catalog_dataset_schemas"]
# 관계 표는 DDL 처럼 DB 기본값(distinct_users 등)이 있어야 서비스의 INSERT 가 들어간다 — 모델의 기본값은 파이썬 쪽뿐이다
_REL_DDL = """
CREATE TABLE catalog_column_relationship (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_a_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    field_a VARCHAR(500) NOT NULL,
    dataset_b_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    field_b VARCHAR(500) NOT NULL,
    relation_type VARCHAR(32) NOT NULL DEFAULT 'JOIN_KEY',
    join_count INT NOT NULL DEFAULT 0,
    explicit_count INT NOT NULL DEFAULT 0,
    implicit_count INT NOT NULL DEFAULT 0,
    distinct_users INT NOT NULL DEFAULT 0,
    first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (dataset_a_id, field_a, dataset_b_id, field_b, relation_type)
)"""


def _setup(with_maps: bool = True):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _init() -> dict:
        async with engine.begin() as conn:
            for t in _TABLES + (["catalog_dataset_source_maps"] if with_maps else []):
                await conn.run_sync(lambda sc, t=t: cm.Base.metadata.tables[t].create(sc, checkfirst=True))
            await conn.execute(text(_REL_DDL))
        async with factory() as db:
            src = cm.Datasource(datasource_id="mysql-1", name="주문 DB", type="mysql", origin="PROD")
            manual = cm.Datasource(datasource_id="cat-manual", name="엑셀 자료", type="manual", origin="PROD")
            db.add_all([src, manual])
            await db.flush()
            customers = cm.Dataset(urn="mysql-1.sales.customers.PROD", name="sales.customers",
                                   qualified_name="sales.customers", datasource_id=src.id, status="active")
            orders = cm.Dataset(urn="urn:argus:dataset:cat-manual:주문", name="주문", qualified_name="주문",
                                datasource_id=manual.id, status="active")
            db.add_all([customers, orders])
            await db.flush()
            db.add_all([
                cm.DatasetSchema(dataset_id=customers.id, field_path="id", field_type="INT", ordinal=0),
                cm.DatasetSchema(dataset_id=orders.id, field_path="customer_id", field_type="INT", ordinal=0),
            ])
            if with_maps:
                db.add(cm.DatasetSourceMap(dataset_id=orders.id, datasource_id=src.id, remote_path="sales.Orders"))
            await db.commit()
            return {"customers": customers.id, "orders": orders.id}

    return engine, factory, asyncio.run(_init())


_PAIR = {"a_table": "sales.orders", "a_col": "customer_id", "b_table": "customers", "b_col": "ID"}


def test_join_keys_resolve_through_source_map():
    engine, factory, ids = _setup()

    async def _go():
        async with factory() as db:
            res = await rs.ingest_join_keys(db, "mysql-1", [_PAIR, {**_PAIR, "a_table": "orders"}])
            assert res["resolved"] == 2 and res["unresolved_tables"] == [], res
            rows = (await db.execute(text(
                "SELECT dataset_a_id, field_a, dataset_b_id, field_b, join_count FROM catalog_column_relationship"
            ))).fetchall()
            # 무방향 정규화 — id 가 작은 customers 쪽이 a
            assert [tuple(r) for r in rows] == [(ids["customers"], "id", ids["orders"], "customer_id", 2)]
            # 데이터 소스 범위 초기화 — 매핑된 수동 데이터셋의 관계도 지운다
            assert await rs.reset_relationships(db, "mysql-1") == 1
            n = (await db.execute(text("SELECT count(*) FROM catalog_column_relationship"))).scalar()
            assert n == 0

    asyncio.run(_go())
    asyncio.run(engine.dispose())


def test_manual_dataset_not_resolved_without_mapping_source():
    """매핑은 매핑한 데이터 소스의 적재에서만 쓰인다 — 다른 데이터 소스 쿼리에는 붙지 않는다."""
    engine, factory, _ids = _setup()

    async def _go():
        async with factory() as db:
            res = await rs.ingest_join_keys(db, "cat-manual", [_PAIR])
            assert res["resolved"] == 0 and "sales.orders" in res["unresolved_tables"]

    asyncio.run(_go())
    asyncio.run(engine.dispose())


def test_join_keys_without_source_map_table():
    """매핑 표가 없는 이전 스키마 — 매핑 해석만 건너뛰고 적재는 된다."""
    engine, factory, _ids = _setup(with_maps=False)

    async def _go():
        async with factory() as db:
            res = await rs.ingest_join_keys(db, "mysql-1", [_PAIR])
            assert res["resolved"] == 0 and res["unresolved_tables"] == ["sales.orders"]

    asyncio.run(_go())
    asyncio.run(engine.dispose())
