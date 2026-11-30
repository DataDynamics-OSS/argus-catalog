# SPDX-License-Identifier: Apache-2.0
"""Impala profile 분석 엔드포인트 — 직접 제출 텍스트 분석(파서+병목탐지 재사용)."""

from fastapi.testclient import TestClient

from query_service.api import app

client = TestClient(app)

_SAMPLE = "Query (id=abc:1):\n  Summary:\n    Query Type: QUERY\n    Query State: FINISHED\n"


def test_profile_analyze_direct_text():
    r = client.post("/collector/impala/profile/analyze", json={"profile_text": _SAMPLE})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["query_id"] == "abc:1"
    assert "bottlenecks" in body and "bottleneck_count" in body


def test_profile_analyze_empty_is_400():
    r = client.post("/collector/impala/profile/analyze", json={"profile_text": "   "})
    assert r.status_code == 400
