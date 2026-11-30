# SPDX-License-Identifier: Apache-2.0
"""관리 API 인증·이벤트 루프 비차단·카탈로그 기본 자격증명 회귀 테스트."""
import asyncio
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient  # noqa: E402

import sync.api as api  # noqa: E402
from sync.core.auth import catalog_credentials_warning  # noqa: E402
from sync.core.base import SyncResult  # noqa: E402

TOKEN = "t0ken-xyz"


@pytest.fixture
def client(monkeypatch):
    # lifespan(DB 초기화·스케줄러 기동)은 돌리지 않도록 컨텍스트 매니저 없이 생성.
    monkeypatch.setattr(api.settings, "api_token_protect_ingest", False, raising=False)
    return TestClient(api.app, raise_server_exceptions=False)


@pytest.fixture
def with_token(monkeypatch):
    monkeypatch.setattr(api.settings, "sync_api_token", TOKEN)


# ---------------------------------------------------------------------------
# 4. API 인증
# ---------------------------------------------------------------------------

def test_health_is_open_with_token(client, with_token):
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("method,path", [
    ("get", "/sync/status"),
    ("get", "/sync/mysql/discover"),
    ("get", "/sync/mysql/status"),
    ("post", "/sync/mysql/run"),
    ("put", "/sync/mysql/schedule"),
    ("post", "/collector/relationships/recompute"),
    ("get", "/collector/impala/queries/q1/profile"),
    ("post", "/collector/impala/profile/analyze"),
])
def test_protected_endpoints_require_token(client, with_token, method, path):
    assert getattr(client, method)(path).status_code == 401
    bad = getattr(client, method)(path, headers={"X-API-Token": "wrong"})
    assert bad.status_code == 401


def test_valid_token_header_and_bearer_accepted(client, with_token, monkeypatch):
    monkeypatch.setattr(api._scheduler, "get_all_status", lambda: [])
    assert client.get("/sync/status", headers={"X-API-Token": TOKEN}).status_code == 200
    assert client.get(
        "/sync/status", headers={"Authorization": f"Bearer {TOKEN}"},
    ).status_code == 200


def test_ingest_hooks_exempt_by_default_and_protectable(client, with_token, monkeypatch):
    # 기본: 수집 훅 경로는 토큰 검사 제외(본문 검증 422 까지 도달)
    assert client.post("/collector/trino/query", json={}).status_code != 401
    monkeypatch.setattr(api.settings, "api_token_protect_ingest", True)
    assert client.post("/collector/trino/query", json={}).status_code == 401


def test_no_token_configured_keeps_legacy_open_behavior(client, monkeypatch):
    monkeypatch.setattr(api.settings, "sync_api_token", "")
    monkeypatch.setattr(api._scheduler, "get_all_status", lambda: [])
    assert client.get("/sync/status").status_code == 200


def test_catalog_credentials_default_removed_and_warned(monkeypatch):
    monkeypatch.delenv("ARGUS_CATALOG_TOKEN", raising=False)
    monkeypatch.delenv("ARGUS_CATALOG_USERNAME", raising=False)
    monkeypatch.delenv("ARGUS_CATALOG_PASSWORD", raising=False)
    from sync.core.config import Settings

    s = Settings()
    assert (s.catalog_username, s.catalog_password) != ("admin", "admin")

    admin = SimpleNamespace(catalog_username="admin", catalog_password="admin", catalog_token="")
    admin_warn = catalog_credentials_warning(admin)
    assert "admin/admin" in admin_warn
    assert "ARGUS_CATALOG_API_KEY" in admin_warn and "이전 방식" in admin_warn   # DEF-081: 기본 계정도 API 키를 권함
    assert "ARGUS_CATALOG_USERNAME" not in admin_warn
    empty = SimpleNamespace(catalog_username="", catalog_password="", catalog_token="")
    assert catalog_credentials_warning(empty)
    legacy = SimpleNamespace(catalog_username="svc", catalog_password="x", catalog_token="")
    assert "API 키" in catalog_credentials_warning(legacy)          # 이전 방식 — 키로 바꾸라는 경고
    ok = SimpleNamespace(catalog_api_key="argus_sk_x", catalog_username="", catalog_password="", catalog_token="")
    assert catalog_credentials_warning(ok) is None


def test_api_key_used_as_bearer_without_login(monkeypatch):
    """API 키가 있으면 로그인·갱신 없이 키를 그대로 Bearer 로 보낸다(사용자 이름·비밀번호가 있어도)."""
    from sync.core import auth as sync_auth

    def no_login(*a, **k):
        raise AssertionError("API 키가 있으면 로그인하지 않는다")
    monkeypatch.setattr(sync_auth.requests, "post", no_login)
    settings = SimpleNamespace(catalog_base_url="http://c/api/v1/catalog", catalog_api_key="argus_sk_abc",
                               catalog_username="svc", catalog_password="x", catalog_token="")
    provider = sync_auth.CatalogTokenProvider(settings)
    assert provider.get_token() == "argus_sk_abc"
    provider.invalidate()
    assert provider.get_token() == "argus_sk_abc"


# ---------------------------------------------------------------------------
# 5. 수동 sync 는 이벤트 루프 밖(워커 스레드)에서 실행
# ---------------------------------------------------------------------------

def test_manual_sync_runs_off_event_loop(client, monkeypatch):
    monkeypatch.setattr(api.settings, "sync_api_token", "")
    seen = {}

    def fake_run_now(name):
        try:
            asyncio.get_running_loop()
            seen["on_loop"] = True
        except RuntimeError:
            seen["on_loop"] = False
        return SyncResult(datasource=name)

    monkeypatch.setattr(api._scheduler, "run_now", fake_run_now)
    resp = client.post("/sync/mysql/run")
    assert resp.status_code == 200
    assert seen["on_loop"] is False


def test_blocking_handlers_are_not_coroutines():
    # FastAPI 는 일반 def 핸들러를 스레드풀에서 실행한다.
    for fn in (api.test_mysql_connection, api.recompute_relationships,
               api.collect_trino_query, api.get_impala_query_profile):
        assert not asyncio.iscoroutinefunction(fn)
