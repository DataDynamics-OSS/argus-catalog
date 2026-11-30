# SPDX-License-Identifier: Apache-2.0
"""Low 리뷰 항목 회귀 — 수집 입력 오류는 422, Impala CM 수집 첫 실행이 기동을 막지 않음."""

import threading
import time

from fastapi.testclient import TestClient

from query_service.api import app
from query_service.config import settings

client = TestClient(app, raise_server_exceptions=False)


def test_invalid_collector_events_are_422(monkeypatch):
    monkeypatch.setattr(settings, "collector_token", "")
    monkeypatch.setattr(settings, "store_query_history", True)
    assert client.post("/collector/trino/query", json={"queryState": "FINISHED"}).status_code == 422
    assert client.post("/collector/starrocks/query", json={"state": "EOF"}).status_code == 422
    assert client.post("/collector/impala/query", json={"timestamp": "not-a-number"}).status_code == 422


def test_lineage_running_grace_setting_default():
    assert settings.lineage_running_grace_sec == 86400


def test_impala_scheduler_start_does_not_block():
    from query_service.collectors.impala_scheduler import ImpalaCollectorScheduler

    release = threading.Event()

    class SlowCollector:
        datasource_id = "imp"

        def collect(self):
            release.wait(5)

    sched = ImpalaCollectorScheduler(SlowCollector(), interval_minutes=0)
    t0 = time.monotonic()
    sched.start()
    assert time.monotonic() - t0 < 1
    release.set()
    sched.stop()
