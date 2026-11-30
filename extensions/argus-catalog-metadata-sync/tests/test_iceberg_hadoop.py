# SPDX-License-Identifier: Apache-2.0
"""Iceberg Hadoop Catalog 어댑터 — 웨어하우스 디렉터리 판정·버전 결정·수집·작업 설정 변환 (TODO-005)."""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest

pytest.importorskip("pyiceberg")

from pyiceberg.partitioning import PartitionField, PartitionSpec  # noqa: E402
from pyiceberg.schema import Schema  # noqa: E402
from pyiceberg.table.metadata import new_table_metadata  # noqa: E402
from pyiceberg.table.sorting import UNSORTED_SORT_ORDER  # noqa: E402
from pyiceberg.transforms import DayTransform  # noqa: E402
from pyiceberg.types import DecimalType, LongType, NestedField, StringType, TimestampType  # noqa: E402

from sync.core.config import settings  # noqa: E402
from sync.datasources.iceberg_hadoop.fs import LocalFS, WarehouseError, open_warehouse  # noqa: E402
from sync.datasources.iceberg_hadoop.sync import HadoopCatalogReader, IcebergHadoopMetadataSync  # noqa: E402
from sync.jobs.adapters import JobConfigError, build_job_sync, validate_job  # noqa: E402
from sync.jobs.browse import browse  # noqa: E402

ALL = {"include_all": True}


def _metadata_json(location: str, extra_column: bool = False, comment: str | None = None) -> str:
    fields = [
        NestedField(1, "order_id", LongType(), required=True, doc="주문 ID"),
        NestedField(2, "amount", DecimalType(12, 2), required=False),
        NestedField(3, "event_at", TimestampType(), required=False),
    ]
    if extra_column:
        fields.append(NestedField(4, "channel", StringType(), required=False))
    schema = Schema(*fields, identifier_field_ids=[1])
    spec = PartitionSpec(PartitionField(source_id=3, field_id=1000, transform=DayTransform(), name="event_day"))
    props = {"owner": "data-eng"}
    if comment:
        props["comment"] = comment
    md = new_table_metadata(schema, spec, UNSORTED_SORT_ORDER, location, props)
    return md.model_dump_json()


def _table(root: Path, rel: str, versions: dict[int, str], hint: str | None, gz: set[int] = frozenset()) -> Path:
    meta = root / rel / "metadata"
    meta.mkdir(parents=True)
    for v, body in versions.items():
        if v in gz:
            (meta / f"v{v}.gz.metadata.json").write_bytes(gzip.compress(body.encode()))
        else:
            (meta / f"v{v}.metadata.json").write_text(body)
    if hint is not None:
        (meta / "version-hint.text").write_text(hint)
    (root / rel / "data").mkdir()
    return meta


@pytest.fixture()
def warehouse(tmp_path: Path) -> Path:
    loc = lambda rel: f"file://{tmp_path}/{rel}"  # noqa: E731
    # sales.orders — v1 → v2 (컬럼 추가), version-hint 2
    _table(tmp_path, "sales/orders", {1: _metadata_json(loc("sales/orders")),
                                      2: _metadata_json(loc("sales/orders"), extra_column=True, comment="주문")}, "2\n")
    # sales.emea.invoices — 하위 네임스페이스, version-hint 없음 → 가장 큰 v3, gzip
    _table(tmp_path, "sales/emea/invoices", {1: _metadata_json(loc("x")), 3: _metadata_json(loc("y"), extra_column=True)},
           None, gz={3})
    # 숨김·임시 디렉터리와 메타데이터 없는 디렉터리
    (tmp_path / "sales" / "_temporary" / "metadata").mkdir(parents=True)
    (tmp_path / ".trash").mkdir()
    (tmp_path / "empty_ns").mkdir()
    return tmp_path


class FakeClient:
    def __init__(self):
        self.created: list[dict] = []
        self.updated: list[tuple[int, dict]] = []
        self.schema_updates: list[tuple[int, list]] = []

    def get_datasource_by_name(self, name):
        return {"id": 7, "datasource_id": name, "origin": "PROD"}

    def get_dataset_by_urn(self, urn):
        return None

    def create_dataset(self, payload):
        self.created.append(payload)
        return {"id": len(self.created)}

    def update_dataset(self, dataset_id, payload):
        self.updated.append((dataset_id, payload))

    def update_schema_fields(self, dataset_id, fields):
        self.schema_updates.append((dataset_id, fields))

    def list_datasets(self, datasource=None, page=1, page_size=100):
        return {"items": [], "total": 0}


def test_reader_namespaces_tables_and_hidden(warehouse):
    r = HadoopCatalogReader(LocalFS(str(warehouse)))
    assert r.list_namespaces() == [("empty_ns",), ("sales",)]
    assert r.list_namespaces(("sales",)) == [("sales", "emea")]           # orders 는 테이블, _temporary 는 숨김
    assert r.list_tables(("sales",)) == [("sales", "orders")]
    assert r.list_tables(("sales", "emea")) == [("sales", "emea", "invoices")]
    assert r.list_tables(()) == []                                       # 웨어하우스 바로 아래 테이블은 수집하지 않음


def test_reader_version_hint_and_fallback(warehouse):
    r = HadoopCatalogReader(LocalFS(str(warehouse)))
    t = r.load_table(("sales", "orders"))
    assert [f.name for f in t.schema().fields] == ["order_id", "amount", "event_at", "channel"]
    assert t.metadata_location.endswith("sales/orders/metadata/v2.metadata.json")
    inv = r.load_table(("sales", "emea", "invoices"))                    # 힌트 없음 → v3(gzip)
    assert inv.metadata_location.endswith("v3.gz.metadata.json") and len(inv.schema().fields) == 4
    # 힌트가 정수가 아니면 무시하고 가장 큰 버전
    (warehouse / "sales" / "orders" / "metadata" / "version-hint.text").write_text("abc")
    assert r.load_table(("sales", "orders")).metadata_location.endswith("v2.metadata.json")
    # 힌트가 없는 버전을 가리키면 오류
    (warehouse / "sales" / "orders" / "metadata" / "version-hint.text").write_text("9")
    with pytest.raises(FileNotFoundError):
        r.load_table(("sales", "orders"))


def _job(warehouse, scope=ALL, **config):
    return build_job_sync(FakeClient(), settings, "iceberg-hadoop", {"warehouse": str(warehouse), **config},
                          "iceberg-hadoop-abc", scope)


def test_sync_creates_datasets_with_schema_and_partition(warehouse):
    sync = _job(warehouse)
    assert sync.datasource_name == "iceberg-hadoop-abc" and isinstance(sync, IcebergHadoopMetadataSync)
    assert sync.connect()
    result = sync.sync()
    assert (result.created, result.failed, result.errors) == (2, 0, [])
    by_name = {d["qualified_name"]: d for d in sync.client.created}
    assert set(by_name) == {"sales.orders", "sales.emea.invoices"}
    orders = by_name["sales.orders"]
    assert orders["description"] == "주문" and orders["owners"][0]["owner_name"] == "data-eng"
    cols = {f["field_path"]: f for f in orders["schema_fields"]}
    assert cols["order_id"]["is_primary_key"] == "true" and cols["order_id"]["nullable"] == "false"
    assert cols["amount"]["field_type"] == "DECIMAL(12,2)"
    assert cols["event_at"]["is_partition_key"] == "true"
    props = {p["key"]: p["value"] for p in orders["properties"]}
    assert props["iceberg.partition_columns"] == "event_at" and props["iceberg.partition_transforms"] == "day"


def test_sync_scope_limits_namespaces(warehouse):
    sync = _job(warehouse, {"include": [{"path": ["sales", "emea"]}]})
    assert sync.settings.iceberg_rest_namespaces == ["sales.emea"]
    sync.connect()
    assert sync.sync().created == 1 and sync.client.created[0]["qualified_name"] == "sales.emea.invoices"


def test_connect_errors_are_classified(tmp_path):
    sync = _job(tmp_path / "nope")
    assert not sync.connect() and "웨어하우스 경로를 찾을 수 없습니다" in sync.connect_error
    sync = build_job_sync(FakeClient(), settings, "iceberg-hadoop", {"warehouse": "gs://b/w"}, "k", ALL)
    assert not sync.connect() and "지원하지 않는 웨어하우스 스킴" in sync.connect_error
    sync = build_job_sync(FakeClient(), settings, "iceberg-hadoop", {"warehouse": "hdfs://nn:8020/w"}, "k", ALL)
    assert not sync.connect() and "WebHDFS URL" in sync.connect_error


def test_job_config_mapping_and_validation():
    sync = build_job_sync(None, settings, "iceberg-hadoop", {
        "warehouse": "s3://lake/wh", "s3_endpoint": "http://minio:9000", "s3_access_key_id": " AK ",
        "s3_secret_access_key": "sk", "exclude_namespaces": "tmp, staging",
        "auth_type": "KERBEROS", "kerberos_principal": "p@R", "kerberos_keytab": "/k",
    }, "ih-1", {"include": [{"path": ["a"]}]})
    s = sync.settings
    assert (s.iceberg_hadoop_warehouse, s.iceberg_hadoop_s3_endpoint, s.iceberg_hadoop_s3_access_key_id) == \
        ("s3://lake/wh", "http://minio:9000", "AK")
    assert s.iceberg_rest_exclude_namespaces == ["tmp", "staging"] and s.iceberg_rest_namespaces == ["a"]
    assert (s.iceberg_hadoop_kerberos_enabled, s.iceberg_hadoop_kerberos_principal) == (True, "p@R")
    assert settings.iceberg_rest_namespaces != ["a"]                     # 전역 설정은 그대로
    with pytest.raises(JobConfigError, match="Warehouse"):
        validate_job(settings, "iceberg-hadoop", {}, "ih-1", ALL)


def test_browse_lists_namespaces_and_tables(warehouse):
    sync = _job(warehouse)
    assert sync.connect()
    root = browse(sync, "iceberg-hadoop", [])
    assert [(i["name"], i["kind"]) for i in root] == [("empty_ns", "container"), ("sales", "container")]
    sales = browse(sync, "iceberg-hadoop", ["sales"])
    assert {(i["name"], i["kind"]) for i in sales} == {("emea", "container"), ("orders", "table")}


@pytest.mark.parametrize("text,expect", [
    ("AWS Error SIGNATURE_DOES_NOT_MATCH during ListObjectsV2 operation", "접근이 거부"),
    ("AWS Error ACCESS_DENIED during GetObject", "접근이 거부"),
    ("AWS Error NO_SUCH_BUCKET during ListObjectsV2 operation", "버킷을 찾을 수 없습니다"),
    ("AWS Error NETWORK_CONNECTION during ListObjectsV2 operation: curlCode: 7", "연결할 수 없습니다"),
    ("something else", "읽지 못했습니다"),
])
def test_s3_error_classification(text, expect):
    from sync.datasources.iceberg_hadoop.fs import _s3_error

    assert expect in str(_s3_error(OSError(text)))


def test_open_warehouse_schemes(tmp_path):
    assert isinstance(open_warehouse(str(tmp_path)), LocalFS)
    assert isinstance(open_warehouse(f"file://{tmp_path}"), LocalFS)
    with pytest.raises(WarehouseError, match="버킷"):
        open_warehouse("s3:///nobucket")
    with pytest.raises(WarehouseError, match="Principal"):
        open_warehouse("hdfs://nn:8020/w", webhdfs_url="http://nn:9870", kerberos=True)
