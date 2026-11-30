# SPDX-License-Identifier: Apache-2.0
"""토큰 인증 미들웨어 — 수집(collector 토큰) / 관리(API 토큰) 범위 분리 검증.

lifespan(DB·스케줄러 기동)을 돌리지 않도록 ``TestClient`` 를 컨텍스트 매니저 없이 쓰고,
인증 판정만 보도록 핸들러가 닿기 전 단계(401)와 통과 여부만 확인한다.
"""

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

from sync import api as sync_api  # noqa: E402
from sync.core.config import settings  # noqa: E402

client = fastapi_testclient.TestClient(sync_api.app, raise_server_exceptions=False)


@pytest.fixture
def tokens(monkeypatch):
    monkeypatch.setattr(settings, "collector_token", "col-secret")
    monkeypatch.setattr(settings, "sync_api_token", "api-secret")


def _status(method, path, headers=None, **kw):
    return client.request(method, path, headers=headers or {}, **kw).status_code


def test_ingest_requires_collector_token(tokens):
    body = {"queryId": "x", "status": "SUCCESS"}
    assert _status("POST", "/collector/hive/query", json=body) == 401
    assert _status("POST", "/collector/hive/query", {"X-API-Token": "api-secret"}, json=body) == 401
    # 올바른 토큰이면 인증 단계는 통과(이후 DB 미초기화로 500 이 날 수 있음 — 401 이 아니면 됨)
    assert _status("POST", "/collector/hive/query", {"X-Argus-Collector-Token": "col-secret"}, json=body) != 401


def test_other_collector_paths_require_api_token(tokens):
    assert _status("POST", "/collector/relationships/recompute") == 401
    assert _status("GET", "/collector/impala/queries/q/profile") == 401
    assert _status("POST", "/collector/relationships/recompute",
                   {"X-Argus-Collector-Token": "col-secret"}) == 401
    assert _status("GET", "/collector/impala/queries/q/profile", {"X-API-Token": "api-secret"}) != 401


def test_sync_mutations_require_api_token(tokens):
    assert _status("POST", "/sync/hive/run") == 401
    assert _status("POST", "/sync/hive/run", {"X-API-Token": "api-secret"}) != 401


def test_health_open_but_reads_protected(tokens):
    # 읽기도 원본 테이블 목록·프로파일 등 데이터를 노출하므로 API 토큰 대상(health·문서만 공개)
    assert _status("GET", "/health") != 401
    assert _status("GET", "/sync/status") == 401
    assert _status("GET", "/sync/status", {"X-API-Token": "api-secret"}) != 401
    assert _status("GET", "/sync/status", {"Authorization": "Bearer api-secret"}) != 401


def test_ingest_falls_back_to_api_token_rule_without_collector_token(monkeypatch):
    monkeypatch.setattr(settings, "collector_token", "")
    monkeypatch.setattr(settings, "sync_api_token", "api-secret")
    body = {"queryId": "x", "status": "SUCCESS"}
    monkeypatch.setattr(settings, "api_token_protect_ingest", False)
    assert _status("POST", "/collector/hive/query", json=body) != 401
    monkeypatch.setattr(settings, "api_token_protect_ingest", True)
    assert _status("POST", "/collector/hive/query", json=body) == 401
    assert _status("POST", "/collector/hive/query", {"X-API-Token": "api-secret"}, json=body) != 401


def test_unset_tokens_keep_open_access(monkeypatch):
    monkeypatch.setattr(settings, "collector_token", "")
    monkeypatch.setattr(settings, "sync_api_token", "")
    assert _status("POST", "/collector/relationships/recompute") != 401
    assert _status("POST", "/collector/hive/query", json={"queryId": "x", "status": "S"}) != 401
