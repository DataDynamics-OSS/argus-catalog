# SPDX-License-Identifier: Apache-2.0
"""URN 기준 키·원본 삭제 반영·description 보존·접속 URL 인코딩 회귀 테스트."""
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sqlalchemy.engine import make_url  # noqa: E402

from sync.core.base import BaseDatasourceSync, SyncResult  # noqa: E402
from sync.core.catalog_client import CatalogClient  # noqa: E402
from sync.core.db_url import build_db_url, redact  # noqa: E402


class FakeClient:
    """CatalogClient 대역 — 호출 기록 + 고정 응답."""

    def __init__(self, datasource=None, datasets=None, existing=None):
        self.datasource = datasource
        self.datasets = datasets or []
        self.existing = existing or {}
        self.updates: list[tuple[int, dict]] = []
        self.created: list[dict] = []
        self.list_calls: list[dict] = []

    def get_datasource_by_name(self, name):
        return self.datasource

    def list_datasets(self, datasource=None, page=1, page_size=100):
        self.list_calls.append({"datasource": datasource, "page": page})
        start = (page - 1) * page_size
        return {"items": self.datasets[start:start + page_size], "total": len(self.datasets)}

    def update_dataset(self, dataset_id, payload):
        self.updates.append((dataset_id, payload))
        return {}

    def get_dataset_by_urn(self, urn):
        return self.existing.get(urn)

    def create_dataset(self, payload):
        self.created.append(payload)
        return {"id": 999}

    def update_schema_fields(self, dataset_id, fields):
        return []

    def update_dataset_properties(self, dataset_id, properties):
        self.prop_updates = getattr(self, "prop_updates", []) + [(dataset_id, properties)]
        return []

    def replace_fk_lineage(self, dataset_id, entries):
        return {}


class DummySync(BaseDatasourceSync):
    datasource_name = "mysql"

    def connect(self):
        return True

    def disconnect(self):
        pass

    def discover(self):
        return []

    def sync(self):
        return SyncResult(datasource=self.datasource_name)


DS = {"id": 7, "datasource_id": "mysql-19d0abc", "name": "운영 MySQL", "type": "mysql"}


# ---------------------------------------------------------------------------
# 1. URN 은 카탈로그 datasource_id 기준
# ---------------------------------------------------------------------------

def test_urn_uses_catalog_datasource_id_not_platform_name():
    s = DummySync(FakeClient(datasource=DS))
    result = SyncResult(datasource="mysql")
    assert s._resolve_datasource(result) == DS
    assert s._generate_urn("db.t") == "urn:argus:dataset:mysql-19d0abc:db.t"
    assert not result.aborted


def test_urn_before_resolve_raises_instead_of_platform_name():
    s = DummySync(FakeClient(datasource=DS))
    with pytest.raises(RuntimeError):
        s._generate_urn("db.t")


def test_unresolved_datasource_aborts_clearly():
    s = DummySync(FakeClient(datasource=None))
    result = SyncResult(datasource="mysql")
    assert s._resolve_datasource(result) is None
    assert result.aborted and not result.success
    assert "datasource_id" in result.errors[0]


def _client_with(datasources):
    c = object.__new__(CatalogClient)
    c.get_datasources = lambda: datasources
    return c


def test_type_fallback_only_when_unique():
    one = [{"datasource_id": "mysql-1", "name": "a", "type": "mysql"}]
    assert _client_with(one).get_datasource_by_name("mysql")["datasource_id"] == "mysql-1"
    two = one + [{"datasource_id": "mysql-2", "name": "b", "type": "mysql"}]
    assert _client_with(two).get_datasource_by_name("mysql") is None
    # datasource_id 를 명시하면 모호하지 않음
    assert _client_with(two).get_datasource_by_name("mysql-2")["datasource_id"] == "mysql-2"


def test_mssql_uses_configured_datasource_id():
    from sync.datasources.mssql.sync import MssqlMetadataSync

    settings = SimpleNamespace(mssql_datasource_id="mssql-abc")
    assert MssqlMetadataSync(FakeClient(), settings).datasource_name == "mssql-abc"
    # 미설정이면 type 키 → 카탈로그 조회로 실제 datasource_id 를 해석
    sync = MssqlMetadataSync(FakeClient(datasource={"id": 1, "datasource_id": "mssql-xyz"}),
                             SimpleNamespace())
    assert sync.datasource_name == "mssql"
    sync._resolve_datasource(SyncResult(datasource="mssql"))
    assert sync._generate_urn("db.dbo.t") == "urn:argus:dataset:mssql-xyz:db.dbo.t"


# ---------------------------------------------------------------------------
# 2. 원본 삭제 반영
# ---------------------------------------------------------------------------

def _ds(i, path, status="active", key="mysql-19d0abc"):
    return {"id": i, "urn": f"urn:argus:dataset:{key}:{path}", "status": status}


def test_mark_removed_only_exact_scanned_scope():
    datasets = [
        _ds(1, "a.t1"),                      # 원본에 있음 → 유지
        _ds(2, "a.t2"),                      # 스캔한 DB a 에서 사라짐 → removed
        _ds(3, "a.b.t3"),                    # 'a.b' DB(점 포함) — a 스캔과 무관 → 유지
        _ds(4, "other.t4"),                  # 스캔하지 않은 DB → 유지
        _ds(5, "a.t5", status="removed"),    # 이미 removed → 재호출 없음
        _ds(6, "a.t6", key="mysql-other"),   # 다른 datasource URN → 유지
        _ds(7, "ab.t7"),                     # 접두사만 같은 DB → 유지
    ]
    client = FakeClient(datasource=DS, datasets=datasets)
    s = DummySync(client)
    result = SyncResult(datasource="mysql")
    s._resolve_datasource(result)
    s._mark_seen("a.t1")
    s._mark_scope_scanned("a")
    s._mark_removed_datasets(result)

    assert client.updates == [(2, {"status": "removed"})]
    assert result.removed == 1
    assert client.list_calls[0]["datasource"] == "mysql-19d0abc"


def test_mark_removed_paginates_and_skips_without_scope():
    datasets = [_ds(i, f"a.t{i}") for i in range(1, 251)]
    client = FakeClient(datasource=DS, datasets=datasets)
    s = DummySync(client)
    result = SyncResult(datasource="mysql")
    s._resolve_datasource(result)
    # 스캔한 범위가 없으면(목록 조회 실패 등) 아무것도 표시하지 않음
    s._mark_removed_datasets(result)
    assert client.updates == [] and client.list_calls == []

    s._mark_scope_scanned("a")
    s._mark_removed_datasets(result)
    assert len(client.updates) == 250
    assert [c["page"] for c in client.list_calls] == [1, 2, 3]


def test_reappearing_table_is_reactivated():
    payload = BaseDatasourceSync._apply_common_update({}, {"status": "removed"}, None)
    assert payload == {"status": "active"}
    # 사용자가 지정한 다른 상태(deprecated 등)는 건드리지 않음
    assert BaseDatasourceSync._apply_common_update({}, {"status": "deprecated"}, None) == {}


# ---------------------------------------------------------------------------
# 3. 원본 코멘트가 비면 description 을 보내지 않는다
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("src", [None, "", "   "])
def test_empty_comment_omits_description(src):
    payload = BaseDatasourceSync._apply_common_update(
        {"description": "", "table_type": "TABLE"}, {"status": "active"}, src,
    )
    assert "description" not in payload
    assert payload["table_type"] == "TABLE"


def test_nonempty_comment_is_sent():
    payload = BaseDatasourceSync._apply_common_update({}, {}, " 주문 테이블 ")
    assert payload["description"] == "주문 테이블"


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakeConn:
    """mysql ``_sync_table`` 이 실행하는 쿼리별 고정 응답."""

    def execute(self, stmt, params=None):
        from sync.datasources.mysql import sync as m

        if stmt is m._SQL_COLUMNS:
            return _Rows([SimpleNamespace(
                ORDINAL_POSITION=1, COLUMN_NAME="id", DATA_TYPE="int", COLUMN_TYPE="int(11)",
                IS_NULLABLE="NO", COLUMN_DEFAULT=None, COLUMN_COMMENT="", COLUMN_KEY="PRI",
                EXTRA="", CHARACTER_SET_NAME=None, COLLATION_NAME=None,
            )])
        if stmt is m._SQL_PRIMARY_KEYS:
            return _Rows([SimpleNamespace(COLUMN_NAME="id")])
        if str(stmt).startswith("SHOW CREATE TABLE"):
            return _Rows([("t", "CREATE TABLE t (id int)")])
        return _Rows([])


def _mysql_table(comment):
    return SimpleNamespace(
        TABLE_NAME="t", TABLE_TYPE="BASE TABLE", ENGINE="InnoDB", TABLE_COMMENT=comment,
        TABLE_ROWS=1, DATA_LENGTH=1, INDEX_LENGTH=0, AUTO_INCREMENT=None,
        TABLE_COLLATION=None, CREATE_OPTIONS="", ROW_FORMAT="Dynamic",
    )


def _mysql_sync(client):
    from sync.datasources.mysql.sync import MysqlMetadataSync

    settings = SimpleNamespace(mysql_datasource_id="mysql", mysql_origin="PROD")
    s = MysqlMetadataSync(client, settings)
    s._resolve_datasource(SyncResult(datasource="mysql"))
    return s


def test_mysql_update_keeps_user_description_when_comment_empty():
    urn = "urn:argus:dataset:mysql-19d0abc:db.t"
    client = FakeClient(datasource=DS, existing={urn: {"id": 11, "status": "active"}})
    s = _mysql_sync(client)
    result = SyncResult(datasource="mysql")
    s._sync_table(7, "db", _mysql_table(""), _FakeConn(), result)

    assert result.updated == 1
    (dataset_id, payload), = client.updates
    assert dataset_id == 11 and "description" not in payload


def test_mysql_create_sends_none_description_and_real_urn_lookup():
    client = FakeClient(datasource=DS)
    s = _mysql_sync(client)
    result = SyncResult(datasource="mysql")
    s._sync_table(7, "db", _mysql_table(None), _FakeConn(), result)
    assert result.created == 1
    assert client.created[0]["description"] is None


# ---------------------------------------------------------------------------
# 6. 접속 URL 자격증명 인코딩 / 로그 마스킹
# ---------------------------------------------------------------------------

def test_build_db_url_encodes_special_chars():
    pwd = "p@ss:w/rd?#%+ 한"
    url = build_db_url("mysql+pymysql", "us@er", pwd, "db.example", 3306, "app")
    assert url.username == "us@er" and url.password == pwd
    assert url.host == "db.example" and url.port == 3306 and url.database == "app"
    # 문자열로 렌더링해도 파싱이 깨지지 않고, 기본 표현은 비밀번호를 가린다.
    rendered = url.render_as_string(hide_password=False)
    parsed = make_url(rendered)
    assert parsed.password == pwd and parsed.host == "db.example"
    assert pwd not in str(url) and "***" in str(url)


def test_build_db_url_query_and_optional_password():
    url = build_db_url("oracle+oracledb", "u", "p", "h", 1521, query={"service_name": "ORCL"})
    assert url.query["service_name"] == "ORCL" and url.database is None
    url = build_db_url("trino", "u", None, "h", 8080)
    assert url.password is None


def test_redact_masks_raw_and_encoded_password():
    pwd = "s3cr@t pw"
    msg = f"login failed for 'u:{pwd}' / encoded s3cr%40t+pw"
    out = redact(msg, pwd)
    assert pwd not in out and "s3cr%40t+pw" not in out
    assert redact("nothing", None, "") == "nothing"
