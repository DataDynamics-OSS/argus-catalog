# SPDX-License-Identifier: Apache-2.0
"""Impala CM 증분 커서 회귀 — CM 조회 실패 시 커서가 전진하면 장애 구간이 영구 누락된다."""

from datetime import datetime, timezone

import requests

from query_service.collectors import impala_cm
from query_service.collectors.impala_cm import ImpalaQueryCollector


class _Resp:
    def __init__(self, queries):
        self._q = queries

    def raise_for_status(self):
        pass

    def json(self):
        return {"queries": self._q}


def _collector():
    return ImpalaQueryCollector(
        cm_host="h", cm_port=7180, cm_username="u", cm_password="p",
        cluster_name="cl", service_name="impala", datasource_id="imp-cur",
    )


def _page(start, n):
    return [{"queryId": f"cur-{i}", "queryState": "FINISHED", "statement": "SELECT 1"}
            for i in range(start, start + n)]


def test_cursor_not_advanced_on_fetch_failure(monkeypatch):
    calls = []

    def failing_get(url, params=None, **kw):
        calls.append(params["from"])
        if params["offset"] == 0:
            return _Resp(_page(0, 100))      # 첫 페이지는 성공(가득 참 → 다음 페이지 요청)
        raise requests.Timeout("CM timeout")  # 두 번째 페이지에서 장애

    monkeypatch.setattr(impala_cm.requests, "get", failing_get)
    c = _collector()
    prev = datetime(2026, 1, 1, tzinfo=timezone.utc)
    c._last_poll_time = prev

    saved = c.collect()
    assert len(saved) == 100                 # 받은 부분은 저장
    assert c._last_poll_time == prev         # 커서 유지 → 다음 폴링이 같은 구간 재시도

    # 복구 후: 같은 구간을 다시 받아도 dedup, 커서는 전진
    pages = {0: _page(0, 100), 100: _page(100, 5)}
    monkeypatch.setattr(
        impala_cm.requests, "get",
        lambda url, params=None, **kw: _Resp(pages.get(params["offset"], [])),
    )
    saved2 = c.collect()
    assert [r.query_id for r in saved2] == [f"cur-{i}" for i in range(100, 105)]
    assert c._last_poll_time > prev


def test_first_poll_failure_pins_start(monkeypatch):
    def down(url, params=None, **kw):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(impala_cm.requests, "get", down)
    c = _collector()
    assert c.collect() == []
    # 최초 폴링 실패: 시작 시각(오늘 0시)으로 고정 — 장애가 자정을 넘겨도 전날 구간을 잃지 않음
    assert c._last_poll_time is not None
    assert (c._last_poll_time.hour, c._last_poll_time.minute) == (0, 0)


def test_duplicate_query_id_within_batch():
    c = _collector()
    q = {"queryId": "cur-dup", "queryState": "FINISHED"}
    assert len(c._save_queries([q, dict(q)])) == 1
