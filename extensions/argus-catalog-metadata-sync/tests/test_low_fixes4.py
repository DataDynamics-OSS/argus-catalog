# SPDX-License-Identifier: Apache-2.0
"""4차 리뷰 Low 회귀 테스트.

1. PostgreSQL 파티션 자식 DDL 은 ``PARTITION OF <schema.parent> <bound>``, 파티션 부모는
   ``PARTITION BY <key>``, 일반 상속 자식은 스키마 한정 ``INHERITS``
   (``ARGUS_TEST_PG_URL`` 이 있으면 실제 PostgreSQL 에서 생성 DDL 재실행까지 검증)
2. Trino view / materialized view 는 SHOW CREATE VIEW / MATERIALIZED VIEW 로 DDL 을 읽는다
3. Oracle materialized view 는 MATERIALIZED_VIEW, MV log(MLOG$)·RUPD$ 테이블은 제외
4. Kudu–HMS 통합 이름(``db.table``, impala:: 접두사 없음) 파싱과 삭제 반영 범위
5. Hive SQL 백엔드 — HMS 3.x ``DBS.CTLG_NAME`` 카탈로그 필터(2.x 스키마는 그대로)
"""

import logging
import os
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text


# ---------------------------------------------------------------------------
# 1. PostgreSQL 파티션 / 상속 DDL
# ---------------------------------------------------------------------------

def _pg_sync():
    from sync.datasources.postgresql.sync import PostgresqlMetadataSync

    return PostgresqlMetadataSync(object(), SimpleNamespace(
        postgresql_datasource_id="postgresql", postgresql_password="pw"))


def _info(qname="app.c", relispartition=False, partbound=None, partkey=None, parents=()):
    return SimpleNamespace(qname=qname, relispartition=relispartition, partbound=partbound,
                           partkey=partkey, parents=list(parents))


BASE = "CREATE TABLE app.c (\n\tid BIGINT, \n\tts DATE NOT NULL\n)"


def test_compose_partition_child_uses_partition_of_qualified_parent():
    from sync.datasources.postgresql.sync import _compose_table_ddl

    ddl = _compose_table_ddl(BASE, _info(
        "app.events_2026", True, "FOR VALUES FROM ('2026-01-01') TO ('2027-01-01')",
        parents=["app.events"]))
    assert ddl == ("CREATE TABLE app.events_2026 PARTITION OF app.events\n"
                   "FOR VALUES FROM ('2026-01-01') TO ('2027-01-01')")
    assert "INHERITS" not in ddl


def test_compose_partitioned_parent_appends_partition_by():
    from sync.datasources.postgresql.sync import _compose_table_ddl

    assert _compose_table_ddl(BASE, _info(partkey="RANGE (ts)")) == BASE + "\nPARTITION BY RANGE (ts)"


def test_compose_sub_partitioned_child():
    from sync.datasources.postgresql.sync import _compose_table_ddl

    ddl = _compose_table_ddl(BASE, _info("app.ev_2026", True, "FOR VALUES IN ('kr')",
                                         "LIST (region)", ["app.ev"]))
    assert ddl == "CREATE TABLE app.ev_2026 PARTITION OF app.ev\nFOR VALUES IN ('kr')\nPARTITION BY LIST (region)"


def test_compose_inheritance_child_qualifies_parents():
    from sync.datasources.postgresql.sync import _compose_table_ddl

    ddl = _compose_table_ddl(BASE, _info(parents=["app.parent", '"Other S".p2']))
    assert ddl == BASE + '\nINHERITS (app.parent, "Other S".p2)'


def test_compose_without_info_or_ddl_is_unchanged():
    from sync.datasources.postgresql.sync import _compose_table_ddl

    assert _compose_table_ddl(BASE, None) == BASE
    assert _compose_table_ddl("", _info(partkey="RANGE (ts)")) == ""
    assert _compose_table_ddl(BASE, _info()) == BASE


class _SeqConn:
    """execute 결과를 순서대로 돌려주거나(예외면 raise) 하는 가짜 연결."""

    def __init__(self, *results):
        self.results = list(results)
        self.engine = object()

    def begin_nested(self):
        return nullcontext()

    def execute(self, stmt, params=None):
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return SimpleNamespace(fetchone=lambda: r)


def test_get_ddl_applies_hierarchy(monkeypatch):
    s = _pg_sync()
    monkeypatch.setattr(s, "_get_create_table_ddl", lambda *a: BASE)
    conn = _SeqConn(_info("app.c", True, "FOR VALUES IN (1)", parents=["app.p"]))
    assert s._get_ddl(conn, "db", "app", "c", 1, "r") == "CREATE TABLE app.c PARTITION OF app.p\nFOR VALUES IN (1)"


def test_get_ddl_falls_back_to_legacy_inherits_query(monkeypatch):
    # PG<10: relispartition/pg_get_partkeydef 없음 → 상속만 조회
    s = _pg_sync()
    monkeypatch.setattr(s, "_get_create_table_ddl", lambda *a: BASE)
    conn = _SeqConn(RuntimeError("column c.relispartition does not exist"),
                    _info(qname=None, parents=["app.p"]))
    assert s._get_ddl(conn, "db", "app", "c", 1, "r") == BASE + "\nINHERITS (app.p)"
    conn = _SeqConn(RuntimeError("x"), RuntimeError("y"))
    assert s._get_ddl(conn, "db", "app", "c", 1, "r") == BASE


def test_pg_partition_and_inheritance_ddl_on_real_postgres():
    url = os.environ.get("ARGUS_TEST_PG_URL")
    if not url:
        pytest.skip("ARGUS_TEST_PG_URL 미설정")
    eng = create_engine(url)
    setup = [
        "DROP SCHEMA IF EXISTS lf4 CASCADE", "DROP SCHEMA IF EXISTS lf4b CASCADE",
        "CREATE SCHEMA lf4", "CREATE SCHEMA lf4b",
        "CREATE TABLE lf4.ev (id bigint, ts date NOT NULL, region text) PARTITION BY RANGE (ts)",
        "CREATE TABLE lf4.ev_2026 PARTITION OF lf4.ev FOR VALUES FROM ('2026-01-01') TO ('2027-01-01') "
        "PARTITION BY LIST (region)",
        "CREATE TABLE lf4.ev_2026_kr PARTITION OF lf4.ev_2026 FOR VALUES IN ('kr')",
        "CREATE TABLE lf4.ev_def PARTITION OF lf4.ev DEFAULT",
        "CREATE TABLE lf4.base (id int PRIMARY KEY, name text)",
        "CREATE TABLE lf4b.kid (extra int) INHERITS (lf4.base)",
    ]
    order = [("lf4", "ev", "p"), ("lf4", "ev_2026", "p"), ("lf4", "ev_2026_kr", "r"),
             ("lf4", "ev_def", "r"), ("lf4", "base", "r"), ("lf4b", "kid", "r")]
    try:
        with eng.begin() as c:
            for sql in setup:
                c.execute(text(sql))
        s = _pg_sync()
        ddl = {}
        with eng.connect() as c:
            for schema, name, kind in order:
                oid = c.execute(text("SELECT (:q)::regclass::oid"), {"q": f"{schema}.{name}"}).scalar()
                ddl[name] = s._get_ddl(c, "t", schema, name, oid, kind)
        assert ddl["ev"].endswith("\nPARTITION BY RANGE (ts)") and "INHERITS" not in ddl["ev"]
        assert ddl["ev_2026"] == ("CREATE TABLE lf4.ev_2026 PARTITION OF lf4.ev\n"
                                  "FOR VALUES FROM ('2026-01-01') TO ('2027-01-01')\n"
                                  "PARTITION BY LIST (region)")
        assert ddl["ev_2026_kr"] == "CREATE TABLE lf4.ev_2026_kr PARTITION OF lf4.ev_2026\nFOR VALUES IN ('kr')"
        assert ddl["ev_def"] == "CREATE TABLE lf4.ev_def PARTITION OF lf4.ev\nDEFAULT"
        assert ddl["kid"].startswith("CREATE TABLE lf4b.kid") and ddl["kid"].endswith("\nINHERITS (lf4.base)")
        # 생성된 DDL 이 실제로 실행 가능한지 — 스키마를 비우고 순서대로 재생성
        with eng.begin() as c:
            c.execute(text("DROP SCHEMA lf4 CASCADE"))
            c.execute(text("DROP SCHEMA lf4b CASCADE"))
            c.execute(text("CREATE SCHEMA lf4"))
            c.execute(text("CREATE SCHEMA lf4b"))
            for _, name, _ in order:
                c.execute(text(ddl[name]))
            parts = c.execute(text(
                "SELECT c.relname, p.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
                "JOIN pg_class p ON p.oid = i.inhparent JOIN pg_namespace n ON n.oid = p.relnamespace "
                "WHERE n.nspname = 'lf4' ORDER BY 1")).fetchall()
        assert [tuple(r) for r in parts] == [
            ("ev_2026", "ev"), ("ev_2026_kr", "ev_2026"), ("ev_def", "ev"), ("kid", "base")]
    finally:
        with eng.begin() as c:
            c.execute(text("DROP SCHEMA IF EXISTS lf4b CASCADE"))
            c.execute(text("DROP SCHEMA IF EXISTS lf4 CASCADE"))
        eng.dispose()


# ---------------------------------------------------------------------------
# 2. Trino view / materialized view DDL
# ---------------------------------------------------------------------------

class _TrinoConn:
    def __init__(self, fail=(), mviews=None, tables=()):
        self.fail = fail
        self.mviews = mviews
        self.tables = list(tables)
        self.seen = []

    def execute(self, stmt, params=None):
        sql = str(stmt)
        self.seen.append(sql)
        if any(f in sql for f in self.fail):
            raise RuntimeError("Relation is a view")
        if "materialized_views" in sql:
            if self.mviews is None:
                raise RuntimeError("system catalog unavailable")
            return SimpleNamespace(fetchall=lambda: [(n,) for n in self.mviews])
        if "information_schema.tables" in sql:
            return SimpleNamespace(fetchall=lambda: self.tables)
        return SimpleNamespace(fetchall=lambda: [(f"DDL<{sql}>",)])


def _trino():
    from sync.datasources.trino.sync import TrinoMetadataSync

    return TrinoMetadataSync.__new__(TrinoMetadataSync)


@pytest.mark.parametrize("table_type,kind", [
    ("BASE TABLE", "TABLE"), ("VIEW", "VIEW"), ("MATERIALIZED VIEW", "MATERIALIZED VIEW")])
def test_trino_show_create_kind_by_table_type(table_type, kind):
    c = _TrinoConn()
    ddl = _trino()._get_create_table_ddl(c, "memory", "s:x", "v:w", table_type)
    assert c.seen == [f'SHOW CREATE {kind} "memory"."s:x"."v:w"']
    assert ddl == f'DDL<SHOW CREATE {kind} "memory"."s:x"."v:w">'


def test_trino_show_create_failure_logged_at_debug(caplog):
    c = _TrinoConn(fail=("SHOW CREATE",))
    with caplog.at_level(logging.DEBUG, logger="sync.datasources.trino.sync"):
        assert _trino()._get_create_table_ddl(c, "memory", "s", "v", "VIEW") == ""
    assert "SHOW CREATE VIEW failed" in caplog.text


def test_trino_tables_mark_materialized_views():
    from sync.datasources.trino.sync import TrinoMetadataSync

    c = _TrinoConn(mviews=["mv"], tables=[("t", "BASE TABLE"), ("v", "VIEW"), ("mv", "BASE TABLE")])
    rows = _trino()._get_tables(c, "iceberg", "s1")
    assert rows == [{"table_name": "t", "table_type": "BASE TABLE"},
                    {"table_name": "v", "table_type": "VIEW"},
                    {"table_name": "mv", "table_type": "MATERIALIZED VIEW"}]
    assert [TrinoMetadataSync._map_table_type(r["table_type"]) for r in rows] == [
        "TABLE", "VIEW", "MATERIALIZED_VIEW"]
    # MV 목록 조회 실패(권한·미지원)는 무시하고 기존 분류 유지
    c = _TrinoConn(mviews=None, tables=[("mv", "BASE TABLE")])
    assert _trino()._get_tables(c, "memory", "s1") == [{"table_name": "mv", "table_type": "BASE TABLE"}]


# ---------------------------------------------------------------------------
# 3. Oracle MV / MV log
# ---------------------------------------------------------------------------

def test_oracle_table_type_marks_materialized_view():
    from sync.datasources.oracle.sync import _oracle_table_type

    row = lambda **kw: SimpleNamespace(**{"is_mview": "N", "temporary": "N", "partitioned": "NO", **kw})  # noqa: E731
    assert _oracle_table_type(row()) == "TABLE"
    assert _oracle_table_type(row(partitioned="YES")) == "PARTITIONED_TABLE"
    assert _oracle_table_type(row(temporary="Y", partitioned="YES")) == "TEMPORARY_TABLE"
    assert _oracle_table_type(row(is_mview="Y", partitioned="YES")) == "MATERIALIZED_VIEW"


def test_oracle_tables_sql_excludes_mview_logs():
    from sync.datasources.oracle.sync import _SQL_TABLES

    sql = str(_SQL_TABLES).lower()
    assert "all_mviews" in sql and "is_mview" in sql
    assert "all_mview_logs" in sql and "l.log_table = t.table_name" in sql
    assert "not like 'rupd$\\_%' escape '\\'" in sql
    assert set(_SQL_TABLES.compile().params) == {"schema"}


# ---------------------------------------------------------------------------
# 4. Kudu–HMS 통합 이름
# ---------------------------------------------------------------------------

def _kudu(parse=True, filt=""):
    from sync.datasources.kudu.sync import KuduMetadataSync

    k = KuduMetadataSync.__new__(KuduMetadataSync)
    k.settings = SimpleNamespace(kudu_default_database="default", kudu_parse_impala_naming=parse,
                                 kudu_table_filter=filt)
    return k


@pytest.mark.parametrize("raw,expected", [
    ("impala::sales.orders", ("sales", "orders")),
    ("impala::orders", ("default", "orders")),
    ("sales.orders", ("sales", "orders")),          # HMS 통합: 접두사 없이 db.table
    ("orders", ("default", "orders")),
    ("sales.ord.ers", ("sales", "ord.ers")),         # 첫 점에서 분리
    (".orders", ("default", ".orders")),
])
def test_kudu_parse_table_name(raw, expected):
    assert _kudu()._parse_table_name(raw) == expected


def test_kudu_parse_disabled_keeps_raw_names():
    assert _kudu(parse=False)._parse_table_name("sales.orders") == ("default", "sales.orders")
    assert _kudu(parse=False)._parse_table_name("impala::a.b") == ("default", "impala::a.b")


class _KuduCatalog:
    def __init__(self, existing):
        self.existing = existing
        self.removed = []

    def get_datasource_by_name(self, name):
        return {"id": 1, "datasource_id": "kudu-1", "origin": "DEV"}

    def list_datasets(self, datasource=None, page=1, page_size=100):
        items = [{"id": i, "urn": f"urn:argus:dataset:kudu-1:{q}", "status": "active"}
                 for i, q in enumerate(self.existing, 1)] if page == 1 else []
        return {"items": items, "total": len(self.existing)}

    def update_dataset(self, i, payload):
        if payload.get("status") == "removed":
            self.removed.append(self.existing[i - 1])


def test_kudu_hms_names_drive_removed_detection(monkeypatch):
    k = _kudu()
    k.client = _KuduCatalog(["sales.orders", "sales.gone", "default.t1", "default.gone", "other.x"])
    k._kudu_client = SimpleNamespace(list_tables=lambda match_substring=None: ["sales.orders", "t1"])
    k.datasource_name = "kudu"
    monkeypatch.setattr(k, "_sync_table", lambda *a: None)
    r = k.sync()
    assert k._scanned_scopes == {"sales", "default"}
    # 스캔한 DB(sales/default)의 사라진 테이블만 removed — 스캔하지 않은 other 는 건드리지 않음
    assert sorted(k.client.removed) == ["default.gone", "sales.gone"]
    assert r.removed == 2


# ---------------------------------------------------------------------------
# 5. Hive SQL 백엔드 — HMS 3.x CTLG_NAME
# ---------------------------------------------------------------------------

def _hms_engine(tmp_path, with_catalog):
    eng = create_engine(f"sqlite:///{tmp_path / 'hms.db'}")
    ctlg = ', "CTLG_NAME" VARCHAR(256)' if with_catalog else ""
    with eng.begin() as c:
        c.execute(text(f'CREATE TABLE "DBS" ("DB_ID" INTEGER, "NAME" VARCHAR(128){ctlg})'))
        c.execute(text('CREATE TABLE "TBLS" ("TBL_ID" INTEGER, "DB_ID" INTEGER, "TBL_NAME" VARCHAR(256), '
                       '"TBL_TYPE" VARCHAR(128), "OWNER" VARCHAR(767), "SD_ID" INTEGER)'))
        c.execute(text('CREATE TABLE "SDS" ("SD_ID" INTEGER, "CD_ID" INTEGER, "LOCATION" TEXT, '
                       '"INPUT_FORMAT" TEXT)'))
        c.execute(text('CREATE TABLE "PARTITION_KEYS" ("TBL_ID" INTEGER, "PKEY_NAME" TEXT, '
                       '"PKEY_TYPE" TEXT, "PKEY_COMMENT" TEXT, "INTEGER_IDX" INTEGER)'))
        c.execute(text('CREATE TABLE "TABLE_PARAMS" ("TBL_ID" INTEGER, "PARAM_KEY" TEXT, "PARAM_VALUE" TEXT)'))
        dbs = [(1, "default", "hive"), (2, "default", "spark"), (3, "sales", "hive"), (4, "sales", "spark")]
        for i, n, cat in (dbs if with_catalog else dbs[::2]):
            if with_catalog:
                c.execute(text('INSERT INTO "DBS" VALUES (:i, :n, :c)'), {"i": i, "n": n, "c": cat})
            else:
                c.execute(text('INSERT INTO "DBS" VALUES (:i, :n)'), {"i": i, "n": n})
        for tid, dbid, name, owner in [(11, 1, "h_t1", "hive_user"), (12, 2, "s_t1", "spark_user"),
                                       (13, 3, "orders", "hive_user"), (14, 4, "orders", "spark_user")]:
            c.execute(text('INSERT INTO "TBLS" VALUES (:t, :d, :n, \'MANAGED_TABLE\', :o, NULL)'),
                      {"t": tid, "d": dbid, "n": name, "o": owner})
    return eng


def _hms_backend(eng, catalog=None):
    from sync.datasources.hive.backend_sql import HiveSqlBackend

    s = SimpleNamespace(hive_metastore_db_type="mysql")  # sqlite 도 backtick 인용을 받는다
    if catalog is not None:
        s.hive_metastore_catalog = catalog
    b = HiveSqlBackend(s)
    b._engine = eng
    return b


def test_hive_sql_hms3_filters_default_catalog(tmp_path):
    eng = _hms_engine(tmp_path, with_catalog=True)
    try:
        b = _hms_backend(eng)
        assert b.get_databases() == ["default", "sales"]
        assert b.get_tables("default") == ["h_t1"]
        assert b.get_tables("sales") == ["orders"]
        assert b.get_table_metadata("sales", "orders").owner == "hive_user"
        spark = _hms_backend(eng, "spark")
        assert spark.get_tables("default") == ["s_t1"]
        assert spark.get_table_metadata("sales", "orders").owner == "spark_user"
    finally:
        eng.dispose()


def test_hive_sql_hms2_without_catalog_column(tmp_path):
    eng = _hms_engine(tmp_path, with_catalog=False)
    try:
        b = _hms_backend(eng, "spark")  # 2.x 스키마면 카탈로그 설정은 무시
        assert b.get_databases() == ["default", "sales"]
        assert b.get_tables("default") == ["h_t1"]
        assert b.get_table_metadata("sales", "orders").owner == "hive_user"
        assert b._has_catalog_column is False
    finally:
        eng.dispose()


def test_hive_sql_catalog_probe_runs_once(tmp_path):
    eng = _hms_engine(tmp_path, with_catalog=True)
    try:
        b = _hms_backend(eng)
        probes = []
        orig = b._sql

        def spy(sql):
            if "WHERE 1 = 0" in sql:
                probes.append(sql)
            return orig(sql)

        b._sql = spy
        b.get_databases()
        b.get_tables("default")
        b.get_table_metadata("default", "h_t1")
        assert len(probes) == 1
    finally:
        eng.dispose()


def test_hive_sql_catalog_filter_quoted_for_postgresql():
    from sync.datasources.hive.backend_sql import HiveSqlBackend

    b = HiveSqlBackend(SimpleNamespace(hive_metastore_db_type="postgresql"))
    b._has_catalog_column = True
    params: dict = {}
    cond = b._catalog_filter(params)
    assert str(b._sql(f"SELECT d.`NAME` FROM `DBS` d WHERE 1 = 1{cond}")) == \
        'SELECT d."NAME" FROM "DBS" d WHERE 1 = 1 AND d."CTLG_NAME" = :ctlg_name'
    assert params == {"ctlg_name": "hive"}
