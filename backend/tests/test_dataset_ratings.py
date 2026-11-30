# SPDX-License-Identifier: Apache-2.0
"""이용자 평가(별점 · 사용 사례, TODO-096 남은 일 5) — 자기완결형, in-memory SQLite.

- 로그인한 사용자가 데이터셋마다 평가 하나(1~5) — 다시 남기면 고침. 사용 사례는 선택(앞뒤 공백 제거, 1000자까지).
- 조회는 누구나: 평균(소수 첫째 자리) · 건수 · 점수별 건수 · 내 평가 · 목록.
- 삭제는 쓴 사람 또는 관리자. API 키 · 기능 권한(comments.write) 없는 역할은 남길 수 없음. 없는 데이터셋은 404.

실행:
    cd backend
    pytest tests/test_dataset_ratings.py
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
from app.core.auth import TokenUser, get_current_user, get_optional_user
from app.core.config import settings
from app.core.database import get_session
from app.permissions.models import Permission
from app.ratings.models import DatasetRating
from app.ratings.router import router as ratings_router

V1 = "/api/v1"


def _tu(name: str, admin: bool = False, **kw) -> TokenUser:
    return TokenUser(sub=name, username=name, roles=[settings.auth_keycloak_admin_role] if admin else ["argus-user"], **kw)


@pytest.fixture
def env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _init() -> int:
        async with engine.begin() as conn:
            for t in ("catalog_datasources", "catalog_datasets"):
                await conn.run_sync(lambda sc, t=t: cm.Base.metadata.tables[t].create(sc, checkfirst=True))
            for m in (DatasetRating, Permission):
                await conn.run_sync(lambda sc, m=m: m.__table__.create(sc, checkfirst=True))
        async with factory() as db:
            src = cm.Datasource(datasource_id="d1", name="ds", type="mysql", origin="PROD")
            db.add(src)
            await db.flush()
            d = cm.Dataset(urn="urn:argus:dataset:d1:a", name="a", datasource_id=src.id, origin="PROD", status="active")
            db.add(d)
            await db.commit()
            return d.id

    ds_id = asyncio.run(_init())
    app = FastAPI()
    app.include_router(ratings_router, prefix=V1)

    async def _session():
        async with factory() as db:
            yield db

    who: dict = {"user": _tu("alice")}

    def _current():
        if who["user"] is None:
            raise HTTPException(status_code=401, detail="인증이 필요합니다.")
        return who["user"]

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_current_user] = _current
    app.dependency_overrides[get_optional_user] = lambda: who["user"]
    yield TestClient(app), who, ds_id, factory
    asyncio.run(engine.dispose())


def test_rate_update_list_delete(env):
    c, who, ds_id, _f = env
    url = f"{V1}/catalog/datasets/{ds_id}/ratings"

    empty = c.get(url).json()
    assert empty["average"] is None and empty["count"] == 0 and empty["mine"] is None and empty["items"] == []

    r = c.put(f"{url}/me", json={"rating": 4, "usage_case": "  교통 수요 예측 모델 학습에 씀  "})
    assert r.status_code == 200, r.text
    mine = r.json()
    assert mine["rating"] == 4 and mine["usage_case"] == "교통 수요 예측 모델 학습에 씀" and mine["username"] == "alice"

    # 다시 남기면 고침(하나만)
    r = c.put(f"{url}/me", json={"rating": 5, "usage_case": ""})
    assert r.json()["id"] == mine["id"] and r.json()["rating"] == 5 and r.json()["usage_case"] is None

    who["user"] = _tu("bob", first_name="민수", last_name="김")
    assert c.put(f"{url}/me", json={"rating": 2}).status_code == 200
    body = c.get(url).json()
    assert body["count"] == 2 and body["average"] == 3.5
    assert body["histogram"] == {"1": 0, "2": 1, "3": 0, "4": 0, "5": 1}
    assert body["mine"]["username"] == "bob" and body["mine"]["author_name"] == "김민수(bob)"
    assert {i["username"] for i in body["items"]} == {"alice", "bob"}

    # 남의 평가는 지울 수 없음 — 쓴 사람 · 관리자만
    assert c.delete(f"{url}/{mine['id']}").status_code == 403
    who["user"] = _tu("root", admin=True)
    assert c.delete(f"{url}/{mine['id']}").status_code == 200
    assert c.delete(f"{url}/{mine['id']}").status_code == 404
    who["user"] = None
    body = c.get(url).json()                                    # 로그인 없이도 조회
    assert body["count"] == 1 and body["average"] == 2.0 and body["mine"] is None


def test_validation_and_guards(env):
    c, who, ds_id, _f = env
    url = f"{V1}/catalog/datasets/{ds_id}/ratings"
    for bad in ({"rating": 0}, {"rating": 6}, {}, {"rating": 3, "usage_case": "x" * 1001}):
        assert c.put(f"{url}/me", json=bad).status_code == 422, bad
    assert c.put(f"{V1}/catalog/datasets/99999/ratings/me", json={"rating": 3}).status_code == 404
    assert c.get(f"{V1}/catalog/datasets/99999/ratings").status_code == 404
    who["user"] = _tu("apikey#1", api_key_id=1)
    assert c.put(f"{url}/me", json={"rating": 3}).status_code == 403
    who["user"] = None
    assert c.put(f"{url}/me", json={"rating": 3}).status_code == 401


def test_feature_permission_blocks_rating(env):
    """역할에서 comments.write 를 막으면 평가도 막힌다(댓글과 같은 '이용자 의견 쓰기' 권한)."""
    c, who, ds_id, factory = env

    async def deny():
        async with factory() as db:
            db.add(Permission(kind="FEATURE", perm_key="comments.write", role_id="argus-superuser"))
            await db.commit()
    asyncio.run(deny())
    who["user"] = _tu("carol")
    r = c.put(f"{V1}/catalog/datasets/{ds_id}/ratings/me", json={"rating": 3})
    assert r.status_code == 403, r.text
