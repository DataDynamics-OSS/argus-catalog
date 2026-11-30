# SPDX-License-Identifier: Apache-2.0
"""API 동시성 회귀 — 이벤트 루프 블로킹, 재계산 중복 실행, discover 공유 객체, datasource_id 변경 시 옛 잡.

lifespan(DB·스케줄러 기동)을 돌리지 않도록 ``TestClient`` 를 컨텍스트 매니저 없이 쓴다.
"""

import inspect

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

from fastapi.routing import APIRoute  # noqa: E402

from sync import api as sync_api  # noqa: E402
from sync.core.config import settings  # noqa: E402
from sync.core.scheduler import SyncScheduler  # noqa: E402

client = fastapi_testclient.TestClient(sync_api.app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _no_tokens(monkeypatch):
    monkeypatch.setattr(settings, "collector_token", "")
    monkeypatch.setattr(settings, "sync_api_token", "")


@pytest.fixture
def sched(monkeypatch):
    s = SyncScheduler()
    monkeypatch.setattr(sync_api, "_scheduler", s)
    monkeypatch.setattr(sync_api, "CatalogClient", lambda _settings: object())
    yield s
    s.stop()


class _FakeSync:
    instances: list = []

    def __init__(self, client, settings, name="fake"):
        self.client = client
        self.settings = settings
        self.datasource_name = name
        self.disconnected = 0
        _FakeSync.instances.append(self)

    def connect(self):
        return True

    def discover(self):
        return [{"database": "d", "table": "t"}]

    def disconnect(self):
        self.disconnected += 1

    def sync(self):  # pragma: no cover
        raise AssertionError("not used")


class _OtherSync(_FakeSync):
    pass


# ----- 3. 블로킹 I/O 핸들러는 이벤트 루프에서 직접 돌지 않아야 -----
# 동기 ``def`` (FastAPI threadpool) 이거나, ``async def`` 면 ``asyncio.to_thread`` 로 넘겨야 한다.

def test_io_handlers_do_not_block_event_loop():
    offenders = [
        r.path for r in sync_api.app.routes
        if isinstance(r, APIRoute) and r.path != "/health"
        and inspect.iscoroutinefunction(r.endpoint)
        and "asyncio.to_thread" not in inspect.getsource(r.endpoint)
    ]
    assert offenders == []


# ----- 4. 재계산 중복 실행 → 409 -----

def test_recompute_conflict_while_running():
    assert sync_api._recompute_lock.acquire(blocking=False)
    try:
        assert client.post("/collector/relationships/recompute").status_code == 409
    finally:
        sync_api._recompute_lock.release()


# ----- 5. discover 는 스케줄러의 공유 객체를 끊지 않는다 -----

def test_discover_uses_fresh_instance(sched):
    shared = _FakeSync(None, settings, name="fake")
    sched.register(shared, interval_minutes=0, enabled=False)

    r = client.get("/sync/fake/discover")
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 1
    assert shared.disconnected == 0          # 진행 중 정기 sync 의 커넥션을 건드리지 않음
    assert _FakeSync.instances[-1] is not shared
    assert _FakeSync.instances[-1].disconnected == 1


# ----- 6. datasource_id 변경 시 옛 키의 잡 제거 -----

def test_replace_removes_old_key_of_same_type(sched):
    sched.register(_FakeSync(None, settings, name="old-id"), interval_minutes=60)
    sched.register(_OtherSync(None, settings, name="other"), interval_minutes=60)
    old_job = sched._jobs["old-id"]

    sched.replace(_FakeSync(None, settings, name="new-id"), interval_minutes=60)

    assert "old-id" not in sched._syncs and "old-id" not in sched._jobs
    assert old_job._stop.is_set()
    assert set(sched._jobs) == {"new-id", "other"}   # 다른 타입은 유지


def test_register_disabled_drops_job(sched):
    sched.register(_FakeSync(None, settings, name="x"), interval_minutes=60)
    sched.register(_FakeSync(None, settings, name="x"), interval_minutes=60, enabled=False)
    assert "x" not in sched._jobs
    assert sched.get_status("x")["scheduled"] is False


def test_connection_update_with_new_datasource_id(sched, monkeypatch):
    from sync.datasources.mysql.sync import MysqlMetadataSync

    for f in ("mysql_datasource_id", "mysql_host", "mysql_port", "mysql_username",
              "mysql_password", "mysql_databases", "mysql_exclude_databases", "mysql_origin"):
        monkeypatch.setattr(settings, f, getattr(settings, f))   # 종료 시 원복
    monkeypatch.setattr(settings, "mysql_schedule_enabled", True)
    monkeypatch.setattr(settings, "mysql_schedule_interval_minutes", 60)
    monkeypatch.setattr(settings, "mysql_datasource_id", "mysql")

    sched.register(MysqlMetadataSync(object(), settings), interval_minutes=60)
    assert "mysql" in sched._jobs

    r = client.put("/sync/mysql/connection", json={"datasource_id": "mysql-2", "host": "h"})
    assert r.status_code == 200, r.text
    assert set(sched._jobs) == {"mysql-2"}
    assert set(sched._syncs) == {"mysql-2"}
