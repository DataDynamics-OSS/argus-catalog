# SPDX-License-Identifier: Apache-2.0
"""Impala CM 증분 커서 회귀 — CM 조회 실패 시 커서가 전진하면 장애 구간이 영구 누락된다."""

from datetime import datetime, timezone

import requests

from sync.datasources.impala import collector as cm
from sync.datasources.impala.collector import ImpalaQueryCollector


class _Resp:
    def __init__(self, queries):
        self._q = queries

    def raise_for_status(self):
        pass

    def json(self):
        return {"queries": self._q}


def _collector(saved):
    c = ImpalaQueryCollector(
        cm_host="h", cm_port=7180, cm_username="u", cm_password="p",
        cluster_name="cl", service_name="impala", datasource_id="imp",
    )
    # DB 없이 — 저장 대상 queryId 만 기록
    c._save_queries = lambda qs: [saved.append(q["queryId"]) or q["queryId"] for q in qs]
    return c


def _page(start, n):
    return [{"queryId": f"q-{i}"} for i in range(start, start + n)]


def test_cursor_kept_on_fetch_failure(monkeypatch):
    def failing_get(url, params=None, **kw):
        if params["offset"] == 0:
            return _Resp(_page(0, 100))
        raise requests.Timeout("CM timeout")

    monkeypatch.setattr(cm.requests, "get", failing_get)
    saved: list[str] = []
    c = _collector(saved)
    prev = datetime(2026, 1, 1, tzinfo=timezone.utc)
    c._last_poll_time = prev

    c.collect()
    assert len(saved) == 100            # 받은 부분은 저장
    assert c._last_poll_time == prev    # 커서 유지

    monkeypatch.setattr(cm.requests, "get", lambda url, params=None, **kw: _Resp([]))
    c.collect()
    assert c._last_poll_time > prev     # 성공하면 전진


def test_first_poll_failure_pins_start(monkeypatch):
    def down(url, params=None, **kw):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(cm.requests, "get", down)
    c = _collector([])
    assert c.collect() == []
    assert c._last_poll_time is not None
    assert (c._last_poll_time.hour, c._last_poll_time.minute) == (0, 0)


def test_invalid_json_is_failure(monkeypatch):
    class _Bad(_Resp):
        def json(self):
            raise ValueError("not json")

    monkeypatch.setattr(cm.requests, "get", lambda url, params=None, **kw: _Bad([]))
    c = _collector([])
    prev = datetime(2026, 1, 1, tzinfo=timezone.utc)
    c._last_poll_time = prev
    c.collect()
    assert c._last_poll_time == prev
