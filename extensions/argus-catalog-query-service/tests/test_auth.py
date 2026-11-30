# SPDX-License-Identifier: Apache-2.0
"""토큰 인증 — 수집 엔드포인트(collector 토큰)와 관리 엔드포인트(API 토큰) 분리 검증."""

import pytest
from fastapi.testclient import TestClient

from query_service.api import app
from query_service.config import settings

client = TestClient(app)
HIVE = {"queryId": "auth-q1", "status": "SUCCESS", "query": "SELECT 1"}


@pytest.fixture
def tokens(monkeypatch):
    monkeypatch.setattr(settings, "collector_token", "col-secret")
    monkeypatch.setattr(settings, "api_token", "api-secret")
    # 배치 실행은 인증 판정만 보면 되므로 실제 배치는 대체
    monkeypatch.setattr("query_service.api.run_all", lambda s: {"ok": True})


def test_no_tokens_configured_keeps_open_access(monkeypatch):
    monkeypatch.setattr(settings, "collector_token", "")
    monkeypatch.setattr(settings, "api_token", "")
    assert client.post("/collector/hive/query", json={**HIVE, "queryId": "auth-open"}).status_code == 200


def test_ingest_requires_collector_token(tokens):
    assert client.post("/collector/hive/query", json=HIVE).status_code == 401
    bad = {"X-Argus-Collector-Token": "wrong"}
    assert client.post("/collector/hive/query", json=HIVE, headers=bad).status_code == 401
    ok = {"X-Argus-Collector-Token": "col-secret"}
    assert client.post("/collector/hive/query", json=HIVE, headers=ok).status_code == 200


def test_api_token_is_not_accepted_for_ingest(tokens):
    r = client.post("/collector/hive/query", json=HIVE, headers={"X-API-Token": "api-secret"})
    assert r.status_code == 401


def test_admin_endpoints_require_api_token(tokens):
    assert client.post("/batch/run").status_code == 401
    # 수집 토큰으로는 관리 엔드포인트를 쓸 수 없다
    assert client.post("/batch/run", headers={"X-Argus-Collector-Token": "col-secret"}).status_code == 401
    assert client.post("/batch/run", headers={"X-API-Token": "api-secret"}).status_code == 200
    # CM 관리자 자격증명을 쓰는 프로파일 조회도 보호
    assert client.get("/collector/impala/queries/q/profile").status_code == 401


def test_health_is_public(tokens):
    assert client.get("/health").status_code == 200
