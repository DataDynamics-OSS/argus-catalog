# SPDX-License-Identifier: Apache-2.0
"""Low 리뷰 2차 회귀 — MSSQL 파티션 테이블 1행, 데이터셋 목록 페이지 순회, settings 스냅샷,
Hive inputs/outputs_json 저장, PostgreSQL DDL reflect 엔진 누수, 죽은 코드 제거."""

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

# ---------------------------------------------------------------------------
# 1. MSSQL — 파티션별 행 수가 달라도 테이블당 1행, 행 수는 전체 합
# ---------------------------------------------------------------------------


def _mssql_catalog_engine():
    """sys.* 카탈로그 뷰를 흉내 낸 SQLite(``sys`` 스키마를 ATTACH)."""
    eng = create_engine("sqlite://")

    @event.listens_for(eng, "connect")
    def _attach(dbapi_conn, _rec):
        dbapi_conn.execute("ATTACH DATABASE ':memory:' AS sys")

    with eng.begin() as c:
        for ddl in (
            "CREATE TABLE sys.tables (object_id INT, name TEXT, type_desc TEXT, schema_id INT)",
            "CREATE TABLE sys.schemas (schema_id INT, name TEXT)",
            "CREATE TABLE sys.indexes (object_id INT, index_id INT, data_space_id INT)",
            "CREATE TABLE sys.partitions (object_id INT, index_id INT, partition_id INT, rows INT)",
            "CREATE TABLE sys.allocation_units (container_id INT, total_pages INT)",
            "CREATE TABLE sys.filegroups (data_space_id INT, name TEXT)",
            "CREATE TABLE sys.extended_properties "
            "(major_id INT, minor_id INT, name TEXT, value TEXT)",
        ):
            c.execute(text(ddl))
        c.execute(text("INSERT INTO sys.schemas VALUES (1, 'dbo')"))
        # 파티션 3개(행 수 서로 다름) 인 clustered 테이블 + 비클러스터 인덱스(2) 파티션
        c.execute(text("INSERT INTO sys.tables VALUES (10, 'orders', 'USER_TABLE', 1)"))
        c.execute(text("INSERT INTO sys.indexes VALUES (10, 1, 5), (10, 2, 5)"))
        c.execute(text(
            "INSERT INTO sys.partitions VALUES "
            "(10, 1, 101, 100), (10, 1, 102, 200), (10, 1, 103, 300), (10, 2, 104, 600)"))
        # IN_ROW + LOB 할당 단위(파티션 101 은 2개)
        c.execute(text(
            "INSERT INTO sys.allocation_units VALUES "
            "(101, 10), (101, 1), (102, 20), (103, 30), (104, 99)"))
        c.execute(text("INSERT INTO sys.filegroups VALUES (5, 'PRIMARY')"))
        # heap 테이블(1 파티션)
        c.execute(text("INSERT INTO sys.tables VALUES (20, 'heap_t', 'USER_TABLE', 1)"))
        c.execute(text("INSERT INTO sys.indexes VALUES (20, 0, 5)"))
        c.execute(text("INSERT INTO sys.partitions VALUES (20, 0, 201, 7)"))
        c.execute(text("INSERT INTO sys.allocation_units VALUES (201, 2)"))
        c.execute(text("INSERT INTO sys.extended_properties VALUES (20, 0, 'MS_Description', 'h')"))
    return eng


def test_mssql_partitioned_table_is_one_row_with_total_rows():
    from sync.datasources.mssql.sync import _SQL_TABLES

    sql = str(_SQL_TABLES)
    assert "GROUP BY" not in sql and "p2.rows" not in sql

    eng = _mssql_catalog_engine()
    try:
        with eng.connect() as c:
            rows = c.execute(_SQL_TABLES, {"schema": "dbo"}).fetchall()
    finally:
        eng.dispose()
    by_name = {r.table_name: r for r in rows}
    assert len(rows) == 2 and set(by_name) == {"orders", "heap_t"}
    orders = by_name["orders"]
    assert orders.row_count == 600                       # 100+200+300 (index 2 제외, LOB 중복 없음)
    assert orders.total_size_bytes == (10 + 1 + 20 + 30) * 8 * 1024
    assert orders.filegroup_name == "PRIMARY"
    heap = by_name["heap_t"]
    assert heap.row_count == 7 and heap.table_comment == "h"


# ---------------------------------------------------------------------------
# 2. 데이터셋 목록 — id 중복 제거, total 도달로 멈추지 않음, 안전 상한
# ---------------------------------------------------------------------------


def _paging_sync(pages_fn):
    from sync.core.base import BaseDatasourceSync

    class _S(BaseDatasourceSync):
        datasource_name = "x"

        def connect(self):
            return True

        def disconnect(self):
            pass

        def discover(self):
            return []

        def sync(self):
            return None

    calls = []

    class _Client:
        def list_datasets(self, datasource=None, page=1, page_size=100):
            calls.append(page)
            return pages_fn(page, page_size)

    s = _S(_Client())
    s.catalog_datasource_key = "ds"
    return s, calls


def test_list_datasets_dedups_and_pages_past_total():
    # 페이지 경계 흔들림: 1페이지 마지막 행(id=99)이 2페이지 첫 행으로 다시 나온다.
    # 고유 201개, total=201 — 옛 로직은 len(items)(=201 중복 포함)>=total 로 2페이지 후 멈춰 id=200 을 놓쳤다.
    def pages(page, size):
        if page == 1:
            items = [{"id": i} for i in range(0, 100)]
        elif page == 2:
            items = [{"id": i} for i in range(99, 199)]
        elif page == 3:
            items = [{"id": 199}, {"id": 200}]
        else:
            items = []
        return {"items": items, "total": 201}

    s, calls = _paging_sync(pages)
    got = s._list_catalog_datasets()
    ids = [d["id"] for d in got]
    assert len(ids) == len(set(ids)) == 201
    assert calls == [1, 2, 3]


def test_list_datasets_stops_on_short_page_and_has_cap():
    s, calls = _paging_sync(lambda p, n: {"items": [{"id": 1}], "total": 1})
    assert len(s._list_catalog_datasets()) == 1 and calls == [1]

    # 항상 꽉 찬 페이지를 돌려주는 비정상 서버 — total 기반 상한에서 멈춘다.
    s2, calls2 = _paging_sync(
        lambda p, n: {"items": [{"id": p * 1000 + i} for i in range(n)], "total": 150})
    s2._list_catalog_datasets()
    assert len(calls2) == 2 + s2._LIST_EXTRA_PAGES


# ---------------------------------------------------------------------------
# 3. 어댑터는 생성 시점 settings 스냅샷을 쓴다
# ---------------------------------------------------------------------------


def test_adapter_holds_settings_snapshot():
    from sync.core.config import settings
    from sync.datasources.mysql.sync import MysqlMetadataSync

    s = MysqlMetadataSync(object(), settings)
    assert s.settings is not settings
    assert s.settings.mysql_host == settings.mysql_host

    src = SimpleNamespace(mysql_datasource_id="mysql", mysql_host="old", mysql_databases=["a"])
    s2 = MysqlMetadataSync(object(), src)
    src.mysql_host = "new"            # update_*_connection 의 제자리 변경
    src.mysql_databases.append("b")   # 리스트 제자리 변경도 격리(깊은 복사)
    assert s2.settings.mysql_host == "old"
    assert s2.settings.mysql_databases == ["a"]


def test_snapshot_settings_falls_back_for_uncopyable():
    from sync.core.config import snapshot_settings

    class _NoCopy:
        def __deepcopy__(self, memo):
            raise TypeError("no")

        def __copy__(self):
            raise TypeError("no")

    o = _NoCopy()
    assert snapshot_settings(o) is o


# ---------------------------------------------------------------------------
# 4. Hive hook inputs/outputs 를 inputs_json/outputs_json 으로 저장
# ---------------------------------------------------------------------------


@pytest.fixture
def hive_hist_session(tmp_path, monkeypatch):
    from sync.datasources.hive import query_history as qh
    from sync.datasources.hive.models import HiveQueryHistory

    eng = create_engine(f"sqlite:///{tmp_path / 'hive.db'}")
    HiveQueryHistory.__table__.create(eng)
    factory = sessionmaker(bind=eng, expire_on_commit=False)
    monkeypatch.setattr(qh, "get_session", factory)
    yield factory
    eng.dispose()


def test_hive_event_stores_inputs_outputs_json(hive_hist_session):
    from sync.datasources.hive.models import HiveQueryHistory
    from sync.datasources.hive.query_history import HiveQueryEvent, save_query_event

    save_query_event(HiveQueryEvent(queryId="q1", status="RUNNING", query="insert ..."))
    save_query_event(HiveQueryEvent(
        queryId="q1", status="SUCCESS",
        inputs=["db.a", "db.b"], outputs=["db.t"], durationMs="5"))
    # 늦게 도착한 RUNNING 재전송은 종료 행(입출력 포함)을 덮지 않는다
    save_query_event(HiveQueryEvent(queryId="q1", status="RUNNING", inputs=["db.zzz"]))

    s = hive_hist_session()
    row = s.query(HiveQueryHistory).filter_by(query_id="q1").one()
    assert row.status == "SUCCESS"
    # query-service Hive 수집기와 동일 형식: json.dumps(list)
    assert row.inputs_json == json.dumps(["db.a", "db.b"])
    assert row.outputs_json == json.dumps(["db.t"])
    assert json.loads(row.inputs_json) == ["db.a", "db.b"]

    save_query_event(HiveQueryEvent(queryId="q2", status="SUCCESS", inputs=[], outputs=None))
    row2 = s.query(HiveQueryHistory).filter_by(query_id="q2").one()
    assert row2.inputs_json is None and row2.outputs_json is None
    s.close()


# ---------------------------------------------------------------------------
# 5. PostgreSQL — DDL reflect 가 엔진을 새로 만들거나 self._engines 에 등록하지 않음
# ---------------------------------------------------------------------------


def _pg_sync():
    from sync.datasources.postgresql.sync import PostgresqlMetadataSync

    return PostgresqlMetadataSync(object(), SimpleNamespace(
        postgresql_datasource_id="postgresql", postgresql_password="pw"))


def test_pg_ddl_reflect_reuses_given_engine(monkeypatch):
    s = _pg_sync()
    monkeypatch.setattr(s, "_create_engine",
                        lambda db: pytest.fail("DDL reflect 가 새 엔진을 만들면 안 된다"))
    eng = create_engine("sqlite://")
    try:
        with eng.begin() as c:
            c.execute(text("CREATE TABLE t (id INTEGER PRIMARY KEY, name VARCHAR(10))"))
        ddl = s._get_create_table_ddl(eng, "db1", "main", "t")
    finally:
        eng.dispose()
    assert "CREATE TABLE" in ddl and "name" in ddl
    assert s._engines == {}


def test_pg_sync_table_passes_conn_engine_to_ddl():
    import inspect

    from sync.datasources.postgresql.sync import PostgresqlMetadataSync

    src = inspect.getsource(PostgresqlMetadataSync._get_ddl)
    assert "self._get_create_table_ddl(conn.engine," in src
    ddl_src = inspect.getsource(PostgresqlMetadataSync._get_create_table_ddl)
    assert "self._engines[" not in ddl_src and "_create_engine" not in ddl_src


@pytest.mark.parametrize("kind", ["postgresql", "greenplum"])
def test_get_engine_disposes_on_connect_failure(kind, monkeypatch):
    if kind == "postgresql":
        s = _pg_sync()
    else:
        from sync.datasources.greenplum.sync import GreenplumMetadataSync

        s = GreenplumMetadataSync(object(), SimpleNamespace(
            greenplum_datasource_id="greenplum", greenplum_password="pw"))
    disposed = []

    class _Eng:
        def connect(self):
            raise RuntimeError("down")

        def dispose(self):
            disposed.append(True)

    monkeypatch.setattr(s, "_create_engine", lambda db: _Eng())
    assert s._get_engine("db1") is None
    assert disposed == [True]


# ---------------------------------------------------------------------------
# 6. 죽은 코드 제거 / 중복 설정 제거
# ---------------------------------------------------------------------------


def test_dead_client_methods_removed_and_no_duplicate_setting():
    import inspect

    from sync.core import config
    from sync.core.catalog_client import CatalogClient

    for name in ("update_schema_fields_with_body", "ingest_relationships", "reset_relationships"):
        assert not hasattr(CatalogClient, name)
    assert inspect.getsource(config.Settings).count("self.mssql_datasource_id") == 1
