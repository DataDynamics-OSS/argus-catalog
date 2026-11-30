# SPDX-License-Identifier: Apache-2.0
"""API 카탈로그 성능 결함 회귀 테스트 (DEF-API-001 · DEF-API-002, in-memory SQLite · httpx.MockTransport).

- 스펙 크기 상한(원문·URL 본문) → SpecTooLargeError(413)
- 상세: 스펙 버전 목록은 메타데이터만, 태그 정의는 parsed 에서(옛 버전은 원문 파싱 폴백)
- 버전 비교 · 린트 결과 캐시(원문 내용 키), 비교는 요청한 두 버전만 읽음
- 자동 식별자(base · base-N) 한 번 조회
- Try-it 응답 본문 상한(20만 자) 스트리밍, 리다이렉트 hop 검사
- 호출 기록 보관 기간 정리(묶음 삭제) — 요청 경로에서 빠짐

실행:
    cd backend
    pytest tests/test_api_catalog_scale.py
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.apis import models as m
from app.apis import openapi_parser as parser
from app.apis import service, spec_cache
from app.apis.schemas import ApiCreate, InvokeRequest, SpecUpload
from app.core.config import settings
from app.core.database import Base
from app.usermgr.models import ArgusRole, ArgusUser


def _spec(version: str, paths: dict, tags: list | None = None) -> str:
    d = {"openapi": "3.0.3", "info": {"title": "Scale Api", "version": version}, "paths": paths}
    if tags is not None:
        d["tags"] = tags
    return json.dumps(d)


P1 = {"/a": {"get": {"responses": {"200": {"description": "ok"}}}},
      "/b": {"get": {"responses": {"200": {"description": "ok"}}}}}
P2 = {"/a": {"get": {"responses": {"200": {"description": "ok"}}}}}  # /b 제거(Breaking)


@pytest.fixture(autouse=True)
def _clear_caches():
    spec_cache.clear_all()
    yield
    spec_cache.clear_all()


@pytest.fixture
async def make_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [ArgusRole.__table__, ArgusUser.__table__] + [
        t for t in Base.metadata.sorted_tables if t.name.startswith("catalog_api")
    ]
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all, tables=tables)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(autouse=True)
def _no_embedding(monkeypatch):
    async def _noop(*a, **k):
        return None
    import app.embedding.service as emb
    monkeypatch.setattr(emb, "embed_entity_background", _noop)


# ---------------------------------------------------------------------------
# 크기 상한
# ---------------------------------------------------------------------------

def test_check_spec_size():
    parser.check_spec_size("a" * 100, 100)
    with pytest.raises(parser.SpecTooLargeError):
        parser.check_spec_size("a" * 101, 100)
    # 글자 수는 상한 안이지만 UTF-8 바이트로는 넘음
    with pytest.raises(parser.SpecTooLargeError):
        parser.check_spec_size("가" * 40, 100)
    parser.check_spec_size("a" * 1000, 0)  # 0 이하는 제한 없음


async def test_create_api_rejects_oversized_spec_text(make_session, monkeypatch):
    monkeypatch.setattr(settings, "api_max_spec_bytes", 200)
    async with make_session() as s:
        with pytest.raises(parser.SpecTooLargeError):
            await service.create_api(s, ApiCreate(spec_text=_spec("1", P1) + " " * 300))


_REAL_CLIENT = httpx.AsyncClient


def _mock_client(monkeypatch, handler):
    def factory(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        return _REAL_CLIENT(*a, **kw)
    monkeypatch.setattr(service.httpx, "AsyncClient", factory)


async def test_spec_url_body_capped(monkeypatch):
    monkeypatch.setattr(settings, "api_max_spec_bytes", 1000)
    _mock_client(monkeypatch, lambda req: httpx.Response(200, content=b"x" * 5000))
    with pytest.raises(parser.SpecTooLargeError):
        await service._resolve_spec_text(None, "http://192.0.2.10/openapi.json")

    body = _spec("1", P1).encode()
    _mock_client(monkeypatch, lambda req: httpx.Response(200, content=body))
    text, url = await service._resolve_spec_text(None, "http://192.0.2.10/openapi.json")
    assert text == body.decode() and url == "http://192.0.2.10/openapi.json"


async def test_spec_url_redirect_hop_is_checked(monkeypatch):
    def handler(req):
        if req.url.path == "/r":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/x"})
        return httpx.Response(200, content=b"{}")
    _mock_client(monkeypatch, handler)
    with pytest.raises(parser.SpecParseError, match="보안 정책"):
        await service._resolve_spec_text(None, "http://192.0.2.10/r")


# ---------------------------------------------------------------------------
# Try-it 본문 상한 · 호출 기록 정리
# ---------------------------------------------------------------------------

async def test_invoke_truncates_body_at_cap(monkeypatch):
    _mock_client(monkeypatch, lambda req: httpx.Response(200, content=("가" * 300000).encode()))
    res = await service.invoke(None, InvokeRequest(method="GET", url="http://192.0.2.10/big"))
    assert res.status == 200 and res.error is None
    assert res.body == "가" * 200000


async def test_invoke_follows_redirect_and_small_body(monkeypatch):
    def handler(req):
        if req.url.path == "/r":
            return httpx.Response(302, headers={"location": "/ok"})
        return httpx.Response(200, json={"ok": True})
    _mock_client(monkeypatch, handler)
    res = await service.invoke(None, InvokeRequest(method="GET", url="http://192.0.2.10/r"))
    assert res.status == 200 and json.loads(res.body) == {"ok": True}


async def test_purge_expired_invocations_in_batches(make_session, monkeypatch):
    monkeypatch.setattr(settings, "api_invocation_retention_days", 30)
    old = datetime.now(timezone.utc) - timedelta(days=40)
    async with make_session() as s:
        api = m.CatalogApi(name="p", urn="p.api")
        s.add(api)
        await s.flush()
        for i in range(7):
            s.add(m.CatalogApiInvocation(api_id=api.id, method="GET", url="u", created_at=old))
        s.add(m.CatalogApiInvocation(api_id=api.id, method="GET", url="u"))
        await s.commit()
        assert await service.purge_expired_invocations(s, batch=3) == 7
        assert await s.scalar(select(func.count()).select_from(m.CatalogApiInvocation)) == 1
        monkeypatch.setattr(settings, "api_invocation_retention_days", 0)
        assert await service.purge_expired_invocations(s) == 0


def test_invoke_no_longer_purges_in_request():
    assert not hasattr(service, "_maybe_purge_invocations")


# ---------------------------------------------------------------------------
# 자동 식별자
# ---------------------------------------------------------------------------

async def test_auto_name_picks_first_free_suffix(make_session):
    async with make_session() as s:
        for n in ("scale_api", "scale_api-2", "scale_api-4", "scalexapi-3"):
            s.add(m.CatalogApi(name=n, urn=f"{n}.api"))
        await s.commit()
        assert await service._auto_name(s, "scale_api") == "scale_api-3"
        assert await service._auto_name(s, "scalexapi") == "scalexapi"  # '_' 는 와일드카드가 아님
        assert await service._auto_name(s, "new one") == "new-one"


# ---------------------------------------------------------------------------
# 상세 · 비교 · 린트
# ---------------------------------------------------------------------------

async def test_detail_diff_lint(make_session, monkeypatch):
    tags = [{"name": "t1", "description": "첫 태그"}]
    async with make_session() as s:
        await service.create_api(s, ApiCreate(name="sc", spec_text=_spec("1.0", P1, tags)))
        await service.add_spec(s, "sc", SpecUpload(spec_text=_spec("2.0", P2, tags)))

        d = await service.get_detail(s, "sc")
        assert [sp.version for sp in d.specs] == ["2.0", "1.0"]
        assert d.raw_spec and json.loads(d.raw_spec)["info"]["version"] == "2.0"
        assert d.tag_defs == tags
        cur = (await s.execute(select(m.CatalogApiSpec).where(m.CatalogApiSpec.version == "2.0"))).scalars().one()
        assert cur.parsed["tag_defs"] == tags
        # Breaking 알림(등록 시 직전 버전 비교)
        assert await s.scalar(select(func.count()).select_from(m.CatalogApiAlert)) == 1

        # 옛 버전(parsed 에 tag_defs 없음)은 원문 파싱으로 폴백
        cur.parsed = {k: v for k, v in cur.parsed.items() if k != "tag_defs"}
        await s.commit()
        assert (await service.get_detail(s, "sc")).tag_defs == tags

        calls = {"diff": 0, "lint": 0}
        real_diff, real_lint = service.specdiff.diff_endpoints, service.speclint.lint_spec

        def diff_spy(*a):
            calls["diff"] += 1
            return real_diff(*a)

        def lint_spy(*a):
            calls["lint"] += 1
            return real_lint(*a)
        monkeypatch.setattr(service.specdiff, "diff_endpoints", diff_spy)
        monkeypatch.setattr(service.speclint, "lint_spec", lint_spy)

        r1 = await service.diff_specs(s, "sc", None, None)
        r2 = await service.diff_specs(s, "sc", None, None)
        assert r1.removed_count == 1 and r1.breaking and r1 == r2
        assert (r1.from_version, r1.to_version) == ("1.0", "2.0")
        assert calls["diff"] == 1
        # 지정한 id 로 거꾸로 비교 — 다른 캐시 키
        r3 = await service.diff_specs(s, "sc", r1.to_spec_id, r1.from_spec_id)
        assert r3.added_count == 1 and calls["diff"] == 2
        assert (await service.diff_specs(s, "sc", r1.from_spec_id, 99999)).message

        l1 = await service.lint_api(s, "sc")
        l2 = await service.lint_api(s, "sc")
        assert l1 == l2 and calls["lint"] == 1


async def test_diff_needs_two_versions(make_session):
    async with make_session() as s:
        await service.create_api(s, ApiCreate(name="one", spec_text=_spec("1.0", P1)))
        r = await service.diff_specs(s, "one", None, None)
        assert r.message == "비교할 이전 스펙 버전이 없습니다."
