# SPDX-License-Identifier: Apache-2.0
"""Low 리뷰 항목 회귀 — 속성 키 길이, URN 경로 인코딩, 수집 입력 오류 4xx, Impala 수집 기동 비블로킹."""

import threading
import time

import pytest

from sync.core.catalog_client import PROPERTY_KEY_MAX, CatalogClient, fit_properties, fit_property_key


def test_long_property_key_is_shortened_deterministically():
    long_key = "iceberg.props." + "x" * 200
    a, b = fit_property_key(long_key), fit_property_key(long_key)
    assert a == b and len(a) == PROPERTY_KEY_MAX
    # 앞부분이 같아도 원래 키가 다르면 결과도 다르다
    assert fit_property_key(long_key + "y") != a
    assert fit_property_key("short.key") == "short.key"


def test_fit_properties_drops_none_and_empty_keys():
    out = fit_properties([
        {"key": "a", "value": "1"},
        {"key": "", "value": "x"},
        {"key": "b", "value": None},
        {"key": "a", "value": "2"},
    ])
    assert out == [{"key": "a", "value": "2"}]


class _Resp:
    status_code = 404
    ok = False


class _Sess:
    def __init__(self):
        self.urls = []

    def get(self, url, **kw):
        self.urls.append(url)
        return _Resp()


def test_dataset_urn_is_url_encoded():
    client = CatalogClient.__new__(CatalogClient)
    client.base_url = "http://c/api/v1/catalog"
    client.timeout = 1
    client.session = _Sess()
    assert client.get_dataset_by_urn("ds.db.t?#%1 x.dataset") is None
    assert client.session.urls == ["http://c/api/v1/catalog/datasets/urn/ds.db.t%3F%23%251%20x.dataset"]


def test_invalid_collector_event_is_422(monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    from sync import api as sync_api
    from sync.core.config import settings

    monkeypatch.setattr(settings, "collector_token", "")
    client = testclient.TestClient(sync_api.app, raise_server_exceptions=False)
    # queryId 누락 → save 함수의 ValueError → 422 (DB 접근 전)
    assert client.post("/collector/trino/query", json={"queryState": "FINISHED"}).status_code == 422
    assert client.post("/collector/starrocks/query", json={"state": "EOF"}).status_code == 422
    # Impala 이벤트 스키마 검증 실패 → 422
    assert client.post("/collector/impala/query", json={"timestamp": "not-a-number"}).status_code == 422


def test_impala_scheduler_start_does_not_block():
    from sync.datasources.impala.scheduler import ImpalaCollectorScheduler

    release = threading.Event()

    class SlowCollector:
        datasource_id = "imp"

        def collect(self):
            release.wait(5)
            return []

    sched = ImpalaCollectorScheduler(SlowCollector(), interval_minutes=0)
    t0 = time.monotonic()
    sched.start()
    assert time.monotonic() - t0 < 1
    release.set()
    sched.stop()
