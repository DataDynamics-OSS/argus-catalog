# SPDX-License-Identifier: Apache-2.0
"""2차 리뷰 Medium 회귀 — 긴 컬럼 타입, dataset origin 미러, 스케줄 영속, 갱신 시 properties 반영."""

import os
import re
from types import SimpleNamespace

import pytest

from sync.core.base import SyncResult
from sync.core.catalog_client import (
    SCHEMA_TYPE_MAX,
    CatalogClient,
    fit_field_type,
    fit_native_type,
    fit_schema_fields,
)
from sync.core.scheduler import SyncScheduler
from tests.test_sync_core import DS, DummySync, FakeClient, _FakeConn, _mysql_table

HIVE_STRUCT = (
    "struct<user_id:bigint,user_name:string,email:string,address:struct<street:string,"
    "city:string,zip:string>,created_at:timestamp>"
)
MYSQL_ENUM = "enum(" + ",".join(f"'STATUS_{i:02d}'" for i in range(10)) + ")"


# ---------------------------------------------------------------------------
# 1. 긴 컬럼 타입 — field_type / native_type 100자 제한
# ---------------------------------------------------------------------------

def test_fit_field_type_keeps_readable_top_level_type():
    assert fit_field_type("STRUCT<" + "a:INT," * 30 + "b:INT>") == "STRUCT<...>"
    assert fit_field_type(MYSQL_ENUM.upper()) == "ENUM(...)"
    assert fit_field_type("ROW(" + "x BIGINT, " * 20 + "y DOUBLE)") == "ROW(...)"
    assert fit_field_type("STRING") == "STRING"          # 짧으면 그대로


def test_fit_native_type_is_bounded_deterministic_and_distinct():
    a = fit_native_type(HIVE_STRUCT)
    b = fit_native_type(HIVE_STRUCT.replace("zip", "zipcode"))
    assert len(HIVE_STRUCT) > SCHEMA_TYPE_MAX
    assert len(a) <= SCHEMA_TYPE_MAX and len(b) <= SCHEMA_TYPE_MAX
    assert a == fit_native_type(HIVE_STRUCT)              # 재동기화 시 안정
    assert a != b                                          # 원본이 다르면 결과도 다름
    assert a.startswith(HIVE_STRUCT[:80]) and re.search(r"…~[0-9a-f]{8}$", a)
    assert fit_native_type("int(11)") == "int(11)"


def test_fit_schema_fields_does_not_mutate_input():
    fields = [{"field_path": "c", "field_type": "STRUCT<" + "x" * 200 + ">", "native_type": "s" * 150}]
    out = fit_schema_fields(fields)
    assert out[0]["field_type"] == "STRUCT<...>" and len(out[0]["native_type"]) <= SCHEMA_TYPE_MAX
    assert len(fields[0]["native_type"]) == 150


class _Resp:
    ok = True
    status_code = 200

    def json(self):
        return {}


class _Session:
    def __init__(self):
        self.calls: list[tuple[str, str, object]] = []

    def post(self, url, json=None, timeout=None):
        self.calls.append(("POST", url, json))
        return _Resp()

    def put(self, url, json=None, timeout=None):
        self.calls.append(("PUT", url, json))
        return _Resp()


def _raw_client():
    c = object.__new__(CatalogClient)
    c.base_url, c.timeout, c.session = "http://cat/api/v1/catalog", 5, _Session()
    return c


def test_catalog_client_fits_types_on_create_and_schema_put():
    from sync.datasources.hive.sync import HiveMetastoreSync

    h = HiveMetastoreSync.__new__(HiveMetastoreSync)
    field = {"field_path": "u", "field_type": h._map_hive_type(HIVE_STRUCT), "native_type": HIVE_STRUCT}
    assert len(field["field_type"]) > SCHEMA_TYPE_MAX   # 매핑 결과도 길다(리뷰 재현값)

    c = _raw_client()
    c.create_dataset({"name": "t", "schema_fields": [field]})
    c.update_schema_fields(1, [field])
    (_, _, created), (_, url, put_fields) = c.session.calls
    assert url.endswith("/datasets/1/schema")
    for f in (created["schema_fields"][0], put_fields[0]):
        assert f["field_type"] == "STRUCT<...>"
        assert len(f["native_type"]) <= SCHEMA_TYPE_MAX


# ---------------------------------------------------------------------------
# 2. dataset origin 은 카탈로그 datasource origin 을 따른다
# ---------------------------------------------------------------------------

class _OriginSync(DummySync):
    settings_prefix = "mysql"

    def __init__(self, client, origin_setting="PROD"):
        super().__init__(client)
        self.settings = SimpleNamespace(mysql_origin=origin_setting)


@pytest.mark.parametrize("ds_origin, setting, expected", [
    ("DEV", "PROD", "DEV"),          # 카탈로그 값 우선
    ("staging", "PROD", "STAGING"),  # 대소문자 정규화
    (None, "STAGING", "STAGING"),    # 카탈로그에 없으면 설정값
    ("BOGUS", "DEV", "DEV"),         # 잘못된 카탈로그 값 → 설정값
    (None, "bogus", "PROD"),         # 둘 다 없으면 PROD
])
def test_effective_origin_resolution(ds_origin, setting, expected):
    s = _OriginSync(FakeClient(datasource={**DS, "origin": ds_origin}), setting)
    s._resolve_datasource(SyncResult(datasource="mysql"))
    assert s.effective_origin == expected


def test_mysql_create_uses_datasource_origin_not_setting():
    from sync.datasources.mysql.sync import MysqlMetadataSync

    client = FakeClient(datasource={**DS, "origin": "DEV"})
    s = MysqlMetadataSync(client, SimpleNamespace(mysql_datasource_id="mysql", mysql_origin="PROD"))
    s._resolve_datasource(SyncResult(datasource="mysql"))
    s._sync_table(7, "db", _mysql_table("c"), _FakeConn(), SyncResult(datasource="mysql"))
    assert client.created[0]["origin"] == "DEV"


ADAPTERS = ["hive", "kudu", "greenplum", "mysql", "postgresql", "oracle", "mssql",
            "trino", "starrocks", "iceberg_rest"]
SRC = os.path.join(os.path.dirname(__file__), "..", "src", "sync", "datasources")


def _adapter_src(name):
    with open(os.path.join(SRC, name, "sync.py"), encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("name", ADAPTERS)
def test_adapters_do_not_send_setting_origin(name):
    src = _adapter_src(name)
    assert not re.search(r'"origin":\s*self\.settings\.', src)
    assert '"origin": self.effective_origin' in src


# ---------------------------------------------------------------------------
# 3. 스케줄 변경 영속 / 조회 / 연결 변경 시 유지
# ---------------------------------------------------------------------------

def test_scheduler_keeps_disabled_schedule_config():
    s = SyncScheduler()
    sync = DummySync(FakeClient())
    s.register(sync, interval_minutes=60, enabled=True)
    assert s.update_schedule("mysql", 15, False)
    assert s.get_schedule("mysql") == {
        "datasource": "mysql", "interval_minutes": 15, "enabled": False, "scheduled": False,
    }
    assert s.get_schedule("nope") is None
    s.unregister("mysql")
    assert s.get_schedule("mysql") is None


fastapi_testclient = pytest.importorskip("fastapi.testclient")


@pytest.fixture
def api_env(monkeypatch):
    from sync import api as sync_api
    from sync.core.config import settings

    monkeypatch.setattr(settings, "collector_token", "")
    monkeypatch.setattr(settings, "sync_api_token", "")
    for f in ("mysql_datasource_id", "mysql_host", "mysql_port", "mysql_username",
              "mysql_password", "mysql_databases", "mysql_exclude_databases", "mysql_origin",
              "mysql_schedule_enabled", "mysql_schedule_interval_minutes"):
        monkeypatch.setattr(settings, f, getattr(settings, f))   # 종료 시 원복
    monkeypatch.setattr(settings, "mysql_datasource_id", "mysql")
    monkeypatch.setattr(settings, "mysql_schedule_enabled", True)
    monkeypatch.setattr(settings, "mysql_schedule_interval_minutes", 60)
    sched = SyncScheduler()
    monkeypatch.setattr(sync_api, "_scheduler", sched)
    monkeypatch.setattr(sync_api, "CatalogClient", lambda _settings: object())
    from sync.datasources.mysql.sync import MysqlMetadataSync

    sched.register(MysqlMetadataSync(object(), settings), interval_minutes=60)
    client = fastapi_testclient.TestClient(sync_api.app, raise_server_exceptions=False)
    yield client, sched, settings
    sched.stop()


def test_disabled_schedule_survives_connection_update(api_env):
    client, sched, settings = api_env
    r = client.put("/sync/mysql/schedule", json={"interval_minutes": 15, "enabled": False})
    assert r.status_code == 200, r.text
    assert client.get("/sync/mysql/schedule").json() == {
        "datasource": "mysql", "interval_minutes": 15, "enabled": False, "scheduled": False,
    }
    # 런타임 settings 에도 반영
    assert settings.mysql_schedule_enabled is False
    assert settings.mysql_schedule_interval_minutes == 15

    r = client.put("/sync/mysql/connection", json={"host": "db2"})
    assert r.status_code == 200, r.text
    assert r.json()["datasource"] == "mysql"             # datasource_id 를 비우면 타입 이름
    assert "mysql" not in sched._jobs                       # 몰래 재활성화되지 않음
    assert sched.get_schedule("mysql")["interval_minutes"] == 15


def test_connection_update_keeps_api_changed_interval(api_env):
    client, sched, _ = api_env
    client.put("/sync/mysql/schedule", json={"interval_minutes": 5, "enabled": True})
    client.put("/sync/mysql/connection", json={"host": "db2"})
    assert sched._jobs["mysql"].interval_minutes == 5


def test_get_schedule_by_custom_datasource_id_key(api_env):
    client, sched, _ = api_env
    r = client.put("/sync/mysql/connection", json={"host": "db2", "datasource_id": "mysql-19d0abcd"})
    assert r.status_code == 200, r.text
    assert r.json()["datasource"] == "mysql-19d0abcd"   # 이후 /sync/{datasource}/… 에 쓸 키 (TODO-008)
    r = client.get("/sync/mysql-19d0abcd/schedule")
    assert r.status_code == 200, r.text
    assert r.json()["interval_minutes"] == 60 and r.json()["enabled"] is True
    assert client.get("/sync/mysql/schedule").status_code == 404   # 등록되지 않은 키
    r = client.put("/sync/mysql-19d0abcd/schedule", json={"interval_minutes": 30, "enabled": True})
    assert r.status_code == 200 and sched._jobs["mysql-19d0abcd"].interval_minutes == 30


def test_schedule_rejects_negative_interval(api_env):
    client, _, _ = api_env
    r = client.put("/sync/mysql/schedule", json={"interval_minutes": -1, "enabled": True})
    assert r.status_code == 422


@pytest.mark.parametrize("value, status, stored", [
    ("dev", 200, "DEV"), ("STAGING", 200, "STAGING"), ("QA", 422, None), ("", 422, None),
])
def test_connection_update_validates_origin(api_env, value, status, stored):
    client, _, settings = api_env
    before = settings.mysql_origin
    r = client.put("/sync/mysql/connection", json={"host": "db2", "origin": value})
    assert r.status_code == status, r.text
    assert settings.mysql_origin == (stored or before)


# ---------------------------------------------------------------------------
# 4. 갱신 시 properties 반영 — 어댑터 소유 키만 교체, 사용자 속성 보존
# ---------------------------------------------------------------------------

class _PropSync(DummySync):
    property_prefix = "mysql."


def _existing_props(**kv):
    return {"id": 11, "status": "active",
            "properties": [{"id": i, "property_key": k, "property_value": v}
                           for i, (k, v) in enumerate(kv.items())]}


def test_sync_properties_replaces_owned_keys_and_keeps_user_keys():
    client = FakeClient()
    existing = _existing_props(**{"mysql.engine": "MyISAM", "mysql.old_key": "x",
                                  "quality.schedule": "daily", "owner_note": "keep"})
    _PropSync(client)._sync_dataset_properties(11, existing, {"mysql.engine": "InnoDB"})
    (dataset_id, props), = client.prop_updates
    assert dataset_id == 11
    assert {p["key"]: p["value"] for p in props} == {
        "mysql.engine": "InnoDB", "quality.schedule": "daily", "owner_note": "keep",
    }


def test_sync_properties_never_resends_catalog_internal_keys():
    """argus.* (Avro 편집본 등)는 보내지 않는다 — 카탈로그가 보존하므로, 조회 뒤 사용자가 고친 값을 되돌리지 않게(DEF-SYNC-002)."""
    client = FakeClient()
    existing = _existing_props(**{"mysql.engine": "MyISAM", "argus.avro_schema": '{"type": "record"}',
                                  "argus.standard_dictionary_id": "3", "owner_note": "keep"})
    _PropSync(client)._sync_dataset_properties(11, existing, {"mysql.engine": "InnoDB"})
    (_dataset_id, props), = client.prop_updates
    assert {p["key"]: p["value"] for p in props} == {"mysql.engine": "InnoDB", "owner_note": "keep"}
    # 내부 키만 있고 원천 값이 같으면 호출하지 않는다
    client = FakeClient()
    existing = _existing_props(**{"mysql.engine": "InnoDB", "argus.avro_schema": "{}"})
    _PropSync(client)._sync_dataset_properties(11, existing, {"mysql.engine": "InnoDB"})
    assert not getattr(client, "prop_updates", [])


def test_sync_properties_skips_when_unchanged():
    client = FakeClient()
    existing = _existing_props(**{"mysql.engine": "InnoDB", "note": "n"})
    _PropSync(client)._sync_dataset_properties(11, existing, {"mysql.engine": "InnoDB"})
    assert not getattr(client, "prop_updates", [])


def test_mysql_update_sends_properties_and_preserves_user_ones():
    from sync.datasources.mysql.sync import MysqlMetadataSync

    urn = "urn:argus:dataset:mysql-19d0abc:db.t"
    client = FakeClient(datasource=DS, existing={urn: _existing_props(**{"user.k": "v"})})
    s = MysqlMetadataSync(client, SimpleNamespace(mysql_datasource_id="mysql", mysql_origin="PROD"))
    s._resolve_datasource(SyncResult(datasource="mysql"))
    result = SyncResult(datasource="mysql")
    s._sync_table(7, "db", _mysql_table("c"), _FakeConn(), result)
    assert result.updated == 1
    (dataset_id, props), = client.prop_updates
    keys = {p["key"]: p["value"] for p in props}
    assert dataset_id == 11 and keys["user.k"] == "v"
    assert keys["mysql.database"] == "db" and keys["mysql.engine"] == "InnoDB"


def test_hive_update_sends_properties(monkeypatch):
    from sync.datasources.hive.backend_base import HiveTableMetadata
    from sync.datasources.hive.sync import HiveMetastoreSync

    meta = HiveTableMetadata(
        database="db", table_name="t", table_type="EXTERNAL_TABLE", owner="o",
        location="hdfs://nn/w/t", input_format="org.apache.hadoop.hive.ql.io.orc.OrcInputFormat",
        columns=[{"name": "c", "type": HIVE_STRUCT, "comment": ""}],
    )
    backend = SimpleNamespace(get_table_metadata=lambda db, t: meta)
    monkeypatch.setattr(HiveMetastoreSync, "_create_backend", lambda self: backend)
    urn = "urn:argus:dataset:hive-1:db.t"
    client = FakeClient(datasource={"id": 3, "datasource_id": "hive-1", "origin": "STAGING"},
                        existing={urn: _existing_props(**{"hive.stale": "x", "glossary": "g"})})
    s = HiveMetastoreSync(client, SimpleNamespace(hive_datasource_id="hive", hive_origin="PROD"))
    s._resolve_datasource(SyncResult(datasource="hive"))
    result = SyncResult(datasource="hive")
    s._sync_table(3, "db", "t", result)
    assert result.updated == 1
    (_, props), = client.prop_updates
    keys = {p["key"] for p in props}
    assert "hive.location" in keys and "glossary" in keys and "hive.stale" not in keys


@pytest.mark.parametrize("name", [a for a in ADAPTERS if a != "iceberg_rest"] + ["iceberg_rest"])
def test_every_update_branch_syncs_properties(name):
    """모든 갱신 분기(테이블·뷰)가 스키마와 함께 properties 도 갱신하는지 — 누락 회귀 방지."""
    src = _adapter_src(name)
    assert src.count("update_schema_fields(") == src.count("_sync_dataset_properties(")
    assert "update_dataset_properties(" not in src     # 전체 교체 직접 호출 금지(사용자 속성 소실)
