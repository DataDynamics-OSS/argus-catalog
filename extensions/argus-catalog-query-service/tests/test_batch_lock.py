# SPDX-License-Identifier: Apache-2.0
"""배치 중복 실행 방지 + 이벤트 루프 블로킹 회귀."""

import inspect

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from query_service import api as qs_api
from query_service.batch import runner
from query_service.batch.scheduler import BatchScheduler
from query_service.config import settings

client = TestClient(qs_api.app)


def test_io_handlers_are_not_async():
    offenders = [
        r.path for r in qs_api.app.routes
        if isinstance(r, APIRoute) and r.path != "/health"
        and inspect.iscoroutinefunction(r.endpoint)
    ]
    assert offenders == []


def test_batch_run_conflict_while_running(monkeypatch):
    monkeypatch.setattr(settings, "api_token", "")
    assert runner._RUN_LOCK.acquire(blocking=False)   # 스케줄 배치가 실행 중인 상황
    try:
        assert client.post("/batch/run").status_code == 409
    finally:
        runner._RUN_LOCK.release()


def test_scheduled_run_skips_when_busy(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "run_lineage_batch", lambda s: calls.append(1) or {})
    sched = BatchScheduler(1, lambda: runner.run_all(settings))
    sched._stopped = True  # _run 후 재예약하지 않음
    assert runner._RUN_LOCK.acquire(blocking=False)
    try:
        sched._run()       # BatchAlreadyRunning 을 삼키고 건너뜀
    finally:
        runner._RUN_LOCK.release()
    assert calls == []
