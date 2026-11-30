# SPDX-License-Identifier: Apache-2.0
"""수집 작업(/v2/jobs) — 설정 변환, 작업 관리자(진행·취소·중복·보고), API."""

import threading
import time

import pytest

from sync.core.base import SyncResult
from sync.core.config import settings
from sync.jobs import adapters, manager
from sync.jobs.adapters import JobConfigError, build_job_sync, scope_containers, validate_job
from sync.jobs.manager import DatasourceBusyError, JobManager

ALL = {"include_all": True}


# ---------------------------------------------------------------------------
# 범위·설정 변환
# ---------------------------------------------------------------------------

def test_scope_containers():
    assert scope_containers(ALL) == []
    assert scope_containers({"include": [{"path": ["a"]}, {"path": ["sales", "emea"]}]}) == ["a", "sales.emea"]
    # 일부 테이블·제외 패턴도 컨테이너 목록은 그대로(테이블 판정은 어댑터의 _in_scope)
    assert scope_containers({"include": [{"path": ["a"], "tables": ["t"]}], "exclude": [{"table_pattern": "x*"}]}) == ["a"]
    for bad in (None, {}, {"include": []}, {"include": [{"path": []}]}, {"include": [{"path": ["a"], "tables": [""]}]},
                {"include_all": True, "exclude": [{"table_pattern": " "}]}):
        with pytest.raises(JobConfigError):
            scope_containers(bad)


def test_iceberg_mapping_does_not_touch_global_settings():
    before = (settings.iceberg_rest_uri, settings.iceberg_rest_namespaces)
    sync = build_job_sync(None, settings, "iceberg-rest", {
        "uri": "http://rest:8181", "warehouse": "wh", "auth_type": "OAUTH2", "credential": "id:secret",
        "exclude_namespaces": "staging, tmp", "properties": "s3.endpoint=http://minio:9000\ns3.path-style-access=true",
    }, "iceberg-abc", {"include": [{"path": ["sales", "emea"]}]})
    s = sync.settings
    assert sync.datasource_name == "iceberg-abc"
    assert (s.iceberg_rest_uri, s.iceberg_rest_warehouse, s.iceberg_rest_auth_type) == ("http://rest:8181", "wh", "oauth2")
    assert s.iceberg_rest_namespaces == ["sales.emea"]
    assert s.iceberg_rest_exclude_namespaces == ["staging", "tmp"]
    assert s.iceberg_rest_extra_properties == {"s3.endpoint": "http://minio:9000", "s3.path-style-access": "true"}
    assert (settings.iceberg_rest_uri, settings.iceberg_rest_namespaces) == before


def test_iceberg_s3_credential_fields_override_properties():
    """S3 자격증명 전용 칸(비밀값은 카탈로그에서 암호화)이 Catalog Properties 보다 우선."""
    sync = build_job_sync(None, settings, "iceberg-rest", {
        "uri": "http://rest:8181", "auth_type": "NONE",
        "properties": "s3.endpoint=http://minio:9000,s3.access-key-id=old",
        "s3_access_key_id": " AKIA ", "s3_secret_access_key": "s3cret",
    }, "iceberg-s3", ALL)
    assert sync.settings.iceberg_rest_extra_properties == {
        "s3.endpoint": "http://minio:9000", "s3.access-key-id": "AKIA", "s3.secret-access-key": "s3cret"}
    sync = build_job_sync(None, settings, "iceberg-rest", {"uri": "http://rest:8181", "s3_secret_access_key": ""},
                          "iceberg-s3", ALL)
    assert sync.settings.iceberg_rest_extra_properties == {}


def test_trino_and_hive_mapping():
    tr = build_job_sync(None, settings, "trino", {"host": "trino", "port": "8080", "username": "u", "use_ssl": False},
                        "trino-1", {"include": [{"path": ["hive"]}]})
    assert (tr.settings.trino_port, tr.settings.trino_http_scheme, tr.settings.trino_catalogs) == (8080, "http", ["hive"])
    validate_job(settings, "hive", {"metastore_host": "hms", "auth_type": "KERBEROS",
                                    "kerberos_principal": "p", "kerberos_keytab": "/k"}, "hive-1", ALL)


@pytest.mark.parametrize("ds_type,config,scope", [
    ("mysql", {"host": "h"}, ALL),                                   # 내장 sync 담당 유형
    ("iceberg-rest", {}, ALL),                                       # 필수 URI 없음
    ("kudu", {"master_addresses": "m:7051"}, {"include": [{"path": ["db"]}]}),  # Kudu 는 전체만
    ("trino", {"host": "t", "port": "x"}, ALL),                      # 포트 형식
    ("hive", {"metastore_host": "h"}, None),                         # 범위 없음
])
def test_validate_rejects(ds_type, config, scope):
    with pytest.raises(JobConfigError):
        validate_job(settings, ds_type, config, "k", scope)


# ---------------------------------------------------------------------------
# 작업 관리자
# ---------------------------------------------------------------------------

class _FakeSync:
    """테이블 N개를 처리하는 가짜 어댑터 — 테이블마다 client.get_dataset_by_urn 을 부른다."""

    tables = 3
    gate: threading.Event | None = None
    connect_ok = True
    fail_tables: set = set()

    def __init__(self, client, key):
        self.client, self.key = client, key

    def connect(self):
        return self.connect_ok

    def disconnect(self):
        pass

    def discover(self):
        return [{"table": f"t{i}"} for i in range(self.tables)]

    def _mark_removed_datasets(self, result):
        result.removed = 1

    def sync(self):
        result = SyncResult(datasource=self.key)
        for i in range(self.tables):
            if self.gate is not None:
                self.gate.wait(2)
            self.client.get_dataset_by_urn(f"urn:argus:dataset:{self.key}:db.t{i}")
            if i in self.fail_tables:
                result.failed += 1
                result.errors.append(f"db.t{i}: boom")
            else:
                result.created += 1
        self._mark_removed_datasets(result)
        return result


class _Client:
    def get_dataset_by_urn(self, urn):
        return None


@pytest.fixture
def fake(monkeypatch):
    _FakeSync.tables, _FakeSync.gate, _FakeSync.connect_ok, _FakeSync.fail_tables = 3, None, True, set()
    monkeypatch.setattr(manager, "validate_job", lambda *a, **k: None)
    monkeypatch.setattr(manager, "build_job_sync",
                        lambda client, s, t, c, key, scope: _FakeSync(client, key))
    reports: list[dict] = []
    mgr = JobManager(settings, lambda s: _Client(), max_workers=2, report_interval=5, heartbeat_interval=30,
                     reporter=lambda job: reports.append({"id": job.job_id, **job.report_payload()}))
    yield mgr, reports
    mgr.stop()


def _wait(job, statuses=manager.TERMINAL, timeout=5):
    end = time.time() + timeout
    while job.status not in statuses and time.time() < end:
        time.sleep(0.01)
    assert job.status in statuses, job.status


def test_job_success_progress_and_report(fake):
    mgr, reports = fake
    job, created = mgr.submit(1, "hive", "hive-1", {"password": "pw"}, ALL)
    assert created and job.status in ("QUEUED", "RUNNING", "SUCCEEDED")
    _wait(job)
    assert job.status == "SUCCEEDED"
    assert (job.progress_done, job.progress_total, job.created, job.removed) == (3, 3, 3, 1)
    assert job.config is None  # 접속 정보 폐기
    assert "config" not in job.public() and "pw" not in str(job.public())
    mgr.report_due(now=1000.0)
    assert reports[-1]["status"] == "SUCCEEDED" and reports[-1]["items"] == []
    mgr.report_due(now=2000.0)
    assert len(reports) == 1  # 최종 보고는 한 번만


def test_job_reports_listing_progress_separately(fake):
    """TODO-031 — 대상 조회 진행은 테이블 진행과 따로(listing_done/total, 컨테이너 수). 범위가 전체면 모름(None)."""
    mgr, reports = fake
    job, _ = mgr.submit(11, "hive", "hive-1", {}, {"include": [{"path": ["sales"]}, {"path": ["hr"]}]})
    _wait(job)
    assert (job.listing_done, job.listing_total) == (2, 2)
    assert (job.progress_done, job.progress_total) == (3, 3)
    mgr.report_due(now=1000.0)
    assert reports[-1]["listing_done"] == 2 and reports[-1]["listing_total"] == 2
    whole, _ = mgr.submit(12, "hive", "hive-2", {}, ALL)
    _wait(whole)
    assert (whole.listing_done, whole.listing_total) == (None, None)


def test_job_partial_with_items(fake):
    mgr, reports = fake
    _FakeSync.fail_tables = {1}
    job, _ = mgr.submit(2, "hive", "hive-1", {}, ALL)
    _wait(job)
    assert job.status == "PARTIAL" and job.failed == 1
    mgr.report_due(now=1000.0)
    assert reports[-1]["items"] == [{"level": "ERROR", "message": "db.t1: boom"}]


def test_job_connect_failure(fake):
    mgr, _ = fake
    _FakeSync.connect_ok = False
    job, _ = mgr.submit(3, "hive", "hive-1", {}, ALL)
    _wait(job)
    assert job.status == "FAILED" and "연결" in job.error_message


def test_job_connect_failure_uses_adapter_reason(fake, monkeypatch):
    """DEF-SYNC-001 — 어댑터가 분류한 사유(드라이버 없음 · 설치 방법)를 수집 실패 문구로 쓴다."""
    mgr, _ = fake
    _FakeSync.connect_ok = False
    monkeypatch.setattr(_FakeSync, "connect_error", "Oracle 드라이버(oracledb)가 수집 서비스에 설치돼 있지 않습니다 — …",
                        raising=False)
    job, _ = mgr.submit(4, "oracle", "ora-1", {}, ALL)
    _wait(job)
    assert job.status == "FAILED" and job.error_message.startswith("Oracle 드라이버(oracledb)")


def test_cancel_and_busy_and_idempotent(fake):
    mgr, _ = fake
    _FakeSync.gate = threading.Event()
    job, _ = mgr.submit(4, "hive", "hive-1", {}, ALL)
    _wait(job, {"RUNNING"})
    with pytest.raises(DatasourceBusyError):
        mgr.submit(5, "hive", "hive-1", {}, ALL)
    again, created = mgr.submit(4, "hive", "hive-1", {}, ALL)
    assert again is job and not created
    mgr.cancel(4)
    _FakeSync.gate.set()
    _wait(job)
    assert job.status == "CANCELLED" and job.progress_done < 3
    # 끝나면 같은 데이터 소스를 다시 받을 수 있다
    nxt, _ = mgr.submit(6, "hive", "hive-1", {}, ALL)
    _wait(nxt)


def test_report_batching_and_heartbeat(fake):
    mgr, reports = fake
    _FakeSync.gate = threading.Event()
    job, _ = mgr.submit(7, "hive", "hive-1", {}, ALL)
    _wait(job, {"RUNNING"})
    mgr.report_due(now=100.0)            # 첫 보고(dirty)
    n = len(reports)
    mgr.report_due(now=101.0)            # 5초 안 — 변화가 없으면 보내지 않음
    assert len(reports) == n
    job.dirty = True
    mgr.report_due(now=103.0)            # 변화가 있어도 5초 안이면 묶어서 대기
    assert len(reports) == n
    mgr.report_due(now=105.5)
    assert len(reports) == n + 1
    mgr.report_due(now=136.0)            # 변화 없어도 30초 지나면 하트비트
    assert len(reports) == n + 2
    _FakeSync.gate.set()
    _wait(job)


def test_report_failure_retries(fake):
    mgr, _ = fake
    calls = {"n": 0}

    def flaky(job):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("catalog down")

    mgr._reporter = flaky
    job, _ = mgr.submit(8, "hive", "hive-1", {}, ALL)
    _wait(job)
    mgr.report_due(now=10.0)
    assert not job.final_reported
    mgr.report_due(now=11.0)
    assert job.final_reported and calls["n"] == 2


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def test_v2_api(fake, monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    from sync import api as sync_api

    mgr, _ = fake
    monkeypatch.setattr(sync_api, "_jobs", mgr)
    monkeypatch.setattr(settings, "sync_api_token", "")
    client = testclient.TestClient(sync_api.app, raise_server_exceptions=False)

    r = client.post("/v2/jobs", json={"job_id": 9, "type": "hive", "datasource_key": "hive-1",
                                      "config": {"password": "pw"}, "scope": ALL})
    assert r.status_code == 202 and r.json()["accepted"] is True and "pw" not in r.text
    _wait(mgr.get(9))
    assert client.get("/v2/jobs/9").json()["status"] == "SUCCEEDED"
    assert client.get("/v2/jobs/999").status_code == 404
    assert client.delete("/v2/jobs/999").status_code == 404
    assert [j["job_id"] for j in client.get("/v2/jobs").json()] == [9]
    st = client.get("/v2/status").json()
    assert st["workers"] == 2 and "version" in st

    monkeypatch.setattr(manager, "validate_job", adapters.validate_job)
    bad = client.post("/v2/jobs", json={"job_id": 10, "type": "mysql", "datasource_key": "k", "scope": ALL})
    assert bad.status_code == 422


def test_v2_test_rejects_bad_config(monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    from sync import api as sync_api

    monkeypatch.setattr(settings, "sync_api_token", "")
    client = testclient.TestClient(sync_api.app, raise_server_exceptions=False)
    r = client.post("/v2/test", json={"type": "iceberg-rest", "config": {}})
    assert r.status_code == 200 and r.json()["ok"] is False and "URI" in r.json()["message"]


def test_v2_test_reports_classified_iceberg_reason(monkeypatch):
    """연결 실패 사유를 분류해 돌려준다(주소·인증·Warehouse·경로) — 같은 문구 하나로 뭉뚱그리지 않음."""
    testclient = pytest.importorskip("fastapi.testclient")
    from sync import api as sync_api
    from sync.datasources.iceberg_rest import sync as ice

    class Boom(Exception):
        pass

    def fake_build(self):
        raise Boom("NoSuchWarehouseException: A warehouse 'nope' does not exist")

    monkeypatch.setattr(settings, "sync_api_token", "")
    monkeypatch.setattr(ice.IcebergRestMetadataSync, "_build_catalog", fake_build)
    client = testclient.TestClient(sync_api.app, raise_server_exceptions=False)
    r = client.post("/v2/test", json={"type": "iceberg-rest", "config": {"uri": "http://lk:8181/catalog"}}).json()
    assert r["ok"] is False and "Warehouse" in r["message"]


@pytest.mark.parametrize("name,text,expect", [
    ("ConnectionError", "HTTPConnectionPool(host='nope'): NameResolutionError", "호스트·포트"),
    ("OAuthError", "unauthorized_client: The client is not authorized", "인증에 실패"),
    ("UnauthorizedError", "NotAuthorizedException: The provided credentials did not support", "인증에 실패"),
    ("ForbiddenError", "forbidden", "권한이 없습니다"),
    ("RESTError", "NotFoundException: Unable to find warehouse nope", "Warehouse"),
    ("BadRequestError", "BadRequestException: No route for request: GET wrong/v1/config", "경로"),
    ("ValueError", "x", "ValueError"),
])
def test_iceberg_classify_connect_error(name, text, expect):
    from sync.datasources.iceberg_rest.sync import classify_connect_error

    err = type(name, (Exception,), {})(text)
    msg = classify_connect_error(err)
    assert expect in msg and "nope" not in msg


def test_iceberg_no_auth_uses_noop_manager(monkeypatch):
    """인증 없음이면 noop 관리자 — pyiceberg 기본 관리자는 "Bearer None" 을 보내 Gravitino 가 401 로 거부."""
    pytest.importorskip("pyiceberg")
    import pyiceberg.catalog.rest as rest

    seen = {}

    class FakeCatalog:
        def __init__(self, name, **props):
            seen.update(props)

    monkeypatch.setattr(rest, "RestCatalog", FakeCatalog)
    sync = build_job_sync(None, settings, "iceberg-rest", {"uri": "http://g:9001/iceberg", "auth_type": "NONE"},
                          "iceberg-g", ALL)
    sync._build_catalog()
    assert seen["auth"] == {"type": "noop"} and "credential" not in seen
    seen.clear()
    sync = build_job_sync(None, settings, "iceberg-rest", {"uri": "http://p/api/catalog", "auth_type": "OAUTH2",
                                                           "credential": "id:secret"}, "iceberg-p", ALL)
    sync._build_catalog()
    assert "auth" not in seen and seen["credential"] == "id:secret"


# ---------------------------------------------------------------------------
# 테이블 단위 범위·제외 패턴 (3단계)
# ---------------------------------------------------------------------------

def test_parse_scope_rules():
    from sync.jobs.scope import ScopeError, parse_scope

    r = parse_scope({"include": [{"path": ["a"]}, {"path": ["s", "e"], "tables": ["Inv", "x"]},
                                 {"path": ["s", "e"], "tables": ["y"]}],
                     "exclude": [{"table_pattern": "TMP_*"}, {"path": ["a"], "table_pattern": "*_bak"}]})
    assert r.containers == {"a": None, "s.e": frozenset({"inv", "x", "y"})} and r.filters_tables
    assert r.allows("a", "orders") and not r.allows("a", "tmp_load") and not r.allows("a", "orders_bak")
    assert r.allows("s.e", "INV") and not r.allows("s.e", "other") and not r.allows("zz", "t")
    assert r.allows(None, "t") and not r.allows(None, "tmp_t")      # 컨테이너 모름 → 제외 패턴만
    # 전체 + 제외, Trino 상대 이름(schema.table)은 마지막 부분으로도 맞춘다
    r = parse_scope({"include_all": True, "exclude": [{"table_pattern": "tmp_*"}]})
    assert r.allows("hive", "default.orders") and not r.allows("hive", "default.tmp_1")
    # 전체가 한 번이라도 있으면 전체
    assert parse_scope({"include": [{"path": ["a"], "tables": ["t"]}, {"path": ["a"]}]}).containers == {"a": None}
    assert not parse_scope({"include": [{"path": ["a"]}]}).filters_tables
    for bad in ({"include": [{"path": ["a"], "tables": "t"}]}, {"include_all": True, "exclude": "x"},
                {"include_all": True, "exclude": [{"table_pattern": "x"}] * 51}):
        with pytest.raises(ScopeError):
            parse_scope(bad)


class _HiveBackend:
    def __init__(self, tables):
        self._tables = tables

    def get_databases(self):
        return list(self._tables)

    def get_tables(self, db):
        return self._tables[db]


def _hive_job(scope, tables, existing):
    """범위를 건 hive 작업 — 테이블 처리·removed 표시만 기록하는 가짜 어댑터."""
    sync = build_job_sync(None, settings, "hive", {"metastore_host": "h"}, "hive-k", scope)
    synced, removed = [], []
    sync._backend = _HiveBackend(tables)
    sync._resolve_datasource = lambda result: (setattr(sync, "catalog_datasource_key", "hive-k") or {"id": 1})
    sync._sync_table = lambda ds_id, db, t, result: synced.append(f"{db}.{t}")
    sync._list_catalog_datasets = lambda: [{"id": i, "urn": f"urn:argus:dataset:hive-k:{q}", "status": "active"}
                                           for i, q in enumerate(existing)]

    class _C:
        def update_dataset(self, i, payload):
            removed.append(existing[i])

    sync.client = _C()
    return sync, synced, removed


def test_hive_table_scope_and_removal():
    tables = {"sales": ["orders", "tmp_load", "refunds"], "hr": ["people"]}
    existing = ["sales.orders", "sales.gone", "sales.tmp_old", "sales.refunds", "hr.people", "hr.gone"]
    # sales 는 전체 - tmp_*, hr 은 people 만 고름
    sync, synced, removed = _hive_job({"include": [{"path": ["sales"]}, {"path": ["hr"], "tables": ["people"]}],
                                       "exclude": [{"table_pattern": "tmp_*"}]}, tables, existing)
    sync.sync()
    assert synced == ["sales.orders", "sales.refunds", "hr.people"]
    # 원본에 없는 sales.gone 만 제거 — 제외 패턴(tmp_old)·고르지 않은 테이블(hr.gone)은 건드리지 않음
    assert removed == ["sales.gone"]


def test_job_progress_total_counts_scope_only():
    from sync.jobs.manager import _count_in_scope

    sync = build_job_sync(None, settings, "hive", {"metastore_host": "h"}, "hive-k",
                          {"include": [{"path": ["a"], "tables": ["t1"]}]})
    items = [{"database": "a", "table": "t1"}, {"database": "a", "table": "t2"}, {"database": "b", "table": "t"}]
    assert _count_in_scope(sync, items) == 1
    sync = build_job_sync(None, settings, "hive", {"metastore_host": "h"}, "hive-k", ALL)
    assert _count_in_scope(sync, items) == 3


def test_scope_split_trino_and_greenplum():
    t = build_job_sync(None, settings, "trino", {"host": "h"}, "trino-k",
                       {"include": [{"path": ["hive"], "tables": ["default.orders"]}]})
    assert t._scope_split("hive.default.orders") == ("hive", "default.orders")
    assert t._in_scope("hive.default.orders") and not t._in_scope("hive.default.other")
    g = build_job_sync(None, settings, "greenplum", {"host": "h", "database": "db"}, "gp-k",
                       {"include": [{"path": ["public"]}], "exclude": [{"table_pattern": "tmp_*"}]})
    assert g._scope_split("db.public.t") == ("public", "t")
    assert g._in_scope("db.public.t") and not g._in_scope("db.public.tmp_1") and not g._in_scope("db.other.t")


# ---------------------------------------------------------------------------
# 원본 탐색 (/v2/browse)
# ---------------------------------------------------------------------------

class _Catalog:
    """pyiceberg RestCatalog 흉내 — 루트·중첩 네임스페이스. 일부 구현처럼 자기 자신도 돌려준다."""

    tree = {(): [("sales",), ("hr",)], ("sales",): [("sales",), ("sales", "emea"), ("apac",)]}
    tables = {("sales",): [("sales", "orders")]}

    def list_namespaces(self, ns=()):
        return self.tree.get(tuple(ns), [])

    def list_tables(self, ns):
        return self.tables.get(tuple(ns), [])


def test_browse_iceberg_nested_and_hive_system():
    from sync.jobs.browse import browse

    class Ice:
        _catalog = _Catalog()

    assert [i["path"] for i in browse(Ice(), "iceberg-rest", [])] == [["hr"], ["sales"]]
    kids = browse(Ice(), "iceberg-rest", ["sales"])
    # 상대 이름은 부모를 붙인다, 하위 네임스페이스 먼저 그다음 테이블
    assert [i["path"] for i in kids] == [["sales", "apac"], ["sales", "emea"], ["sales", "orders"]]
    assert [i["kind"] for i in kids] == ["container", "container", "table"]
    assert (kids[2]["container"], kids[2]["table"], kids[2]["expandable"]) == (["sales"], "orders", False)

    class _Backend:
        def get_databases(self):
            return ["sys", "Default", "analytics"]

        def get_tables(self, db):
            return ["t2", "t1"] if db == "analytics" else []

    class Hive:
        _backend = _Backend()

    items = browse(Hive(), "hive", [])
    assert [(i["name"], i["system"]) for i in items] == [("analytics", False), ("Default", False), ("sys", True)]
    assert all(i["expandable"] for i in items)
    tables = browse(Hive(), "hive", ["analytics"])
    assert [(i["path"], i["kind"], i["table"]) for i in tables] == [
        (["analytics", "t1"], "table", "t1"), (["analytics", "t2"], "table", "t2")]
    assert browse(Hive(), "hive", ["analytics", "t1"]) == []
    with pytest.raises(JobConfigError):
        browse(Hive(), "kudu", [])
    with pytest.raises(JobConfigError):
        browse(Hive(), "mysql", [])


def test_v2_browse_api(monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    from sync import api as sync_api
    from sync.jobs import browse as browse_mod

    monkeypatch.setattr(settings, "sync_api_token", "")
    client = testclient.TestClient(sync_api.app, raise_server_exceptions=False)
    # 설정 오류 422
    assert client.post("/v2/browse", json={"type": "iceberg-rest", "config": {}}).status_code == 422

    class _S:
        ok = True

        def connect(self):
            return self.ok

        def disconnect(self):
            pass

    fake = _S()
    monkeypatch.setattr(adapters, "build_job_sync", lambda *a, **k: fake)
    monkeypatch.setattr(browse_mod, "_BROWSERS", {"hive": lambda s, p: [
        {"name": "b", "path": ["b"], "system": False, "expandable": False},
        {"name": "a", "path": ["a"], "system": False, "expandable": False}]})
    r = client.post("/v2/browse", json={"type": "hive", "config": {"metastore_host": "h"}})
    assert r.status_code == 200 and [i["name"] for i in r.json()["items"]] == ["a", "b"]
    fake.ok = False
    assert client.post("/v2/browse", json={"type": "hive", "config": {}}).status_code == 502


def test_catalog_client_marks_datasets_as_synced():
    """수집으로 만든·갱신한 데이터셋은 is_synced=true — 카탈로그의 범위 밖 판정·탐색 건수가 이 표시를 본다."""
    from tests.test_medium_fixes import _raw_client

    c = _raw_client()
    c.create_dataset({"name": "t"})
    c.update_dataset(7, {"status": "removed"})
    (_, _, created), (_, url, updated) = c.session.calls
    assert created["is_synced"] is True and url.endswith("/datasets/7")
    assert updated == {"status": "removed", "is_synced": True}


# ---------------------------------------------------------------------------
# Oracle·MS-SQL (TODO-059)
# ---------------------------------------------------------------------------

class _Row:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class _FakeConn:
    """SQL 객체 → 행 목록. ``:schema`` 바인드 값이 있으면 그 값으로 한 번 더 찾는다."""

    def __init__(self, answers):
        self.answers = answers

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        key = (sql, (params or {}).get("schema"))
        rows = self.answers.get(key, self.answers.get(sql, []))

        class _R:
            def fetchall(self_inner):
                return rows
        return _R()


class _FakeEngine:
    def __init__(self, answers):
        self.answers = answers
        self.disposed = False

    def connect(self):
        return _FakeConn(self.answers)

    def dispose(self):
        self.disposed = True


def test_oracle_and_mssql_mapping():
    before = (settings.oracle_schemas, settings.mssql_databases, settings.mssql_database)
    o = build_job_sync(None, settings, "oracle", {"host": "ora", "service_name": "FREEPDB1", "username": "u",
                                                  "password": "p"}, "oracle-1", {"include": [{"path": ["HR"]}]})
    s = o.settings
    assert o.datasource_name == "oracle-1"
    assert (s.oracle_host, s.oracle_port, s.oracle_service_name, s.oracle_schemas) == ("ora", 1521, "FREEPDB1", ["HR"])
    m = build_job_sync(None, settings, "mssql", {"host": "sql", "port": "14330", "database": "app", "username": "sa"},
                       "mssql-1", {"include": [{"path": ["app"]}, {"path": ["dw"]}]})
    s = m.settings
    assert m.datasource_name == "mssql-1"
    # 화면의 Database 는 접속 DB 일 뿐 — 수집 대상은 범위의 DB 들
    assert (s.mssql_port, s.mssql_connect_database, s.mssql_database, s.mssql_databases) == (14330, "app", "", ["app", "dw"])
    assert m._initial_database() == "app"
    assert (settings.oracle_schemas, settings.mssql_databases, settings.mssql_database) == before
    with pytest.raises(JobConfigError):
        validate_job(settings, "oracle", {"host": "ora"}, "k", ALL)  # service_name·SID 둘 다 없음
    validate_job(settings, "oracle", {"host": "ora", "sid": "ORCL"}, "k", ALL)
    with pytest.raises(JobConfigError):
        validate_job(settings, "mssql", {"port": 1433}, "k", ALL)


def test_mssql_scope_split():
    m = build_job_sync(None, settings, "mssql", {"host": "h"}, "mssql-k",
                       {"include": [{"path": ["app"], "tables": ["dbo.orders"]}, {"path": ["dw"]}],
                        "exclude": [{"table_pattern": "tmp_*"}]})
    assert m._scope_split("app.dbo.orders") == ("app", "dbo.orders")
    assert m._in_scope("app.dbo.orders") and not m._in_scope("app.dbo.other")
    assert m._in_scope("dw.sales.facts") and not m._in_scope("dw.sales.tmp_x") and not m._in_scope("etc.dbo.t")
    o = build_job_sync(None, settings, "oracle", {"host": "h", "sid": "X"}, "ora-k",
                       {"include": [{"path": ["HR"], "tables": ["EMPLOYEES"]}]})
    assert o._scope_split("HR.EMPLOYEES") == ("HR", "EMPLOYEES")
    assert o._in_scope("HR.EMPLOYEES") and not o._in_scope("HR.JOBS") and not o._in_scope("SCOTT.EMP")


def test_oracle_sync_respects_table_scope(monkeypatch):
    from sync.datasources.oracle import sync as ora

    o = build_job_sync(None, settings, "oracle", {"host": "h", "sid": "X"}, "ora-k",
                       {"include": [{"path": ["HR"], "tables": ["EMPLOYEES", "EMP_V"]}]})
    o._engine = _FakeEngine({
        ora._SQL_SCHEMAS: [_Row(username="HR"), _Row(username="SCOTT")],
        (ora._SQL_TABLES, "HR"): [_Row(table_name="EMPLOYEES"), _Row(table_name="JOBS")],
        (ora._SQL_VIEWS, "HR"): [_Row(view_name="EMP_V"), _Row(view_name="JOB_V")],
    })
    synced: list[str] = []
    o.catalog_datasource_key = "ora-k"
    monkeypatch.setattr(o, "_resolve_datasource", lambda r: {"id": 1})
    monkeypatch.setattr(o, "_sync_table", lambda d, sch, row, c, r: synced.append(f"{sch}.{row.table_name}"))
    monkeypatch.setattr(o, "_sync_view", lambda d, sch, v, c, r: synced.append(f"{sch}.{v.view_name}"))
    monkeypatch.setattr(o, "_flush_fk_lineage", lambda: None)
    monkeypatch.setattr(o, "_mark_removed_datasets", lambda r: None)
    o.sync()
    # 범위의 스키마(HR)만, 그 안에서도 고른 테이블·뷰만
    assert synced == ["HR.EMPLOYEES", "HR.EMP_V"]


def test_mssql_sync_respects_table_scope(monkeypatch):
    from sync.datasources.mssql import sync as ms

    m = build_job_sync(None, settings, "mssql", {"host": "h"}, "mssql-k",
                       {"include": [{"path": ["app"], "tables": ["dbo.orders", "rpt.sales_v"]}]})
    engine = _FakeEngine({
        ms._SQL_SCHEMAS: [_Row(name="dbo"), _Row(name="rpt")],
        (ms._SQL_TABLES, "dbo"): [_Row(table_name="orders"), _Row(table_name="tmp")],
        (ms._SQL_VIEWS, "rpt"): [_Row(view_name="sales_v")],
    })
    monkeypatch.setattr(m, "_get_databases", lambda: ["app"])
    monkeypatch.setattr(m, "_get_engine", lambda db: engine)
    synced: list[str] = []
    m.catalog_datasource_key = "mssql-k"
    monkeypatch.setattr(m, "_resolve_datasource", lambda r: {"id": 1})
    monkeypatch.setattr(m, "_sync_table", lambda d, db, sch, row, c, r: synced.append(f"{db}.{sch}.{row.table_name}"))
    monkeypatch.setattr(m, "_sync_view", lambda d, db, sch, v, c, r: synced.append(f"{db}.{sch}.{v.view_name}"))
    monkeypatch.setattr(m, "_flush_fk_lineage", lambda: None)
    monkeypatch.setattr(m, "_mark_removed_datasets", lambda r: None)
    m.sync()
    assert synced == ["app.dbo.orders", "app.rpt.sales_v"]
    assert engine.disposed  # 초기 엔진이 아니면 DB 처리 후 닫는다


def test_browse_oracle_and_mssql():
    from sync.datasources.mssql import sync as ms
    from sync.datasources.oracle import sync as ora
    from sync.jobs.browse import browse

    o = build_job_sync(None, settings, "oracle", {"host": "h", "sid": "X"}, "browse", None, require_scope=False)
    o.settings.oracle_exclude_schemas = ["SYSTEM"]
    o._engine = _FakeEngine({
        ora._SQL_SCHEMAS: [_Row(username="SYSTEM"), _Row(username="HR")],
        (ora._SQL_TABLES, "HR"): [_Row(table_name="JOBS")],
        (ora._SQL_VIEWS, "HR"): [_Row(view_name="EMP_V")],
    })
    assert [(i["name"], i["system"], i["expandable"]) for i in browse(o, "oracle", [])] == [
        ("HR", False, True), ("SYSTEM", True, True)]
    tables = browse(o, "oracle", ["HR"])
    assert [(i["kind"], i["container"], i["table"]) for i in tables] == [
        ("table", ["HR"], "EMP_V"), ("table", ["HR"], "JOBS")]
    assert browse(o, "oracle", ["HR", "JOBS"]) == []

    m = build_job_sync(None, settings, "mssql", {"host": "h"}, "browse", None, require_scope=False)
    root = _FakeEngine({ms._SQL_DATABASES: [_Row(name="dw"), _Row(name="app")]})
    m._engines = {"master": root}
    app = _FakeEngine({
        ms._SQL_SCHEMAS: [_Row(name="dbo")],
        (ms._SQL_TABLES, "dbo"): [_Row(table_name="orders")],
        (ms._SQL_VIEWS, "dbo"): [_Row(view_name="orders_v")],
    })
    m._get_engine = lambda db: app if db == "app" else None
    assert [i["path"] for i in browse(m, "mssql", [])] == [["app"], ["dw"]]
    schemas = browse(m, "mssql", ["app"])
    assert [(i["path"], i["kind"]) for i in schemas] == [(["app", "dbo"], "group")]
    tables = browse(m, "mssql", ["app", "dbo"])
    assert [(i["path"], i["container"], i["table"]) for i in tables] == [
        (["app", "dbo", "orders"], ["app"], "dbo.orders"), (["app", "dbo", "orders_v"], ["app"], "dbo.orders_v")]
    assert app.disposed
    with pytest.raises(JobConfigError):
        browse(m, "mssql", ["dw"])  # 접속 못 하는 DB


def test_mssql_missing_driver_reason(monkeypatch):
    """선택 드라이버가 없으면 주소·인증 문제가 아니라 드라이버 없음으로 알린다."""
    from sync.datasources.mssql import sync as ms

    m = build_job_sync(None, settings, "mssql", {"host": "h"}, "k", None, require_scope=False)

    def _missing(*a, **k):
        raise ModuleNotFoundError("No module named 'pymssql'")
    monkeypatch.setattr(ms, "create_engine", _missing)
    assert m.connect() is False
    assert "pymssql" in m.connect_error
