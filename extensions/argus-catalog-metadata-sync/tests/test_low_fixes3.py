# SPDX-License-Identifier: Apache-2.0
"""3차 리뷰 Low 회귀 테스트.

- PostgreSQL view / materialized view / foreign table DDL 이 ``CREATE TABLE`` 로 합성되지 않는다
- MySQL / StarRocks / Trino 식별자 인용 시 내부 인용부호·콜론 이스케이프
- MSSQL nvarchar/nchar native_type 길이는 바이트가 아닌 문자 수
``ARGUS_TEST_PG_URL`` 이 있으면 실제 PostgreSQL 에서 view/matview DDL 을 검증한다.
"""

import os
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text


def _pg_sync():
    from sync.datasources.postgresql.sync import PostgresqlMetadataSync

    return PostgresqlMetadataSync(object(), SimpleNamespace(
        postgresql_datasource_id="postgresql", postgresql_password="pw"))


class _FakeConn:
    def __init__(self, row):
        self.row = row
        self.engine = object()
        self.executed = []

    def begin_nested(self):
        return nullcontext()

    def execute(self, stmt, params=None):
        self.executed.append(params)
        return SimpleNamespace(fetchone=lambda: self.row)


@pytest.mark.parametrize("relkind,kind", [("v", "VIEW"), ("m", "MATERIALIZED VIEW")])
def test_pg_view_ddl_uses_viewdef(relkind, kind, monkeypatch):
    s = _pg_sync()
    monkeypatch.setattr(s, "_get_create_table_ddl",
                        lambda *a: pytest.fail("view 는 CREATE TABLE 로 합성하면 안 된다"))
    conn = _FakeConn(SimpleNamespace(qname="app.v_child", viewdef=" SELECT child.id\n   FROM app.child;"))
    ddl = s._get_ddl(conn, "src", "app", "v_child", 42, relkind)
    assert ddl == f"CREATE {kind} app.v_child AS\nSELECT child.id\n   FROM app.child;"
    assert conn.executed == [{"oid": 42}]


def test_pg_foreign_table_has_no_ddl(monkeypatch):
    s = _pg_sync()
    monkeypatch.setattr(s, "_get_create_table_ddl",
                        lambda *a: pytest.fail("foreign table 은 CREATE TABLE 로 합성하면 안 된다"))
    assert s._get_ddl(_FakeConn(None), "src", "app", "ft", 1, "f") == ""


def test_pg_regular_table_still_reflects(monkeypatch):
    s = _pg_sync()
    monkeypatch.setattr(s, "_get_create_table_ddl", lambda eng, db, sc, t: f"CREATE TABLE {sc}.{t}")
    assert s._get_ddl(_FakeConn(None), "src", "app", "t", 1, "r") == "CREATE TABLE app.t"
    assert s._get_ddl(_FakeConn(None), "src", "app", "p", 1, "p") == "CREATE TABLE app.p"


def test_pg_view_ddl_on_real_postgres():
    url = os.environ.get("ARGUS_TEST_PG_URL")
    if not url:
        pytest.skip("ARGUS_TEST_PG_URL 미설정")
    eng = create_engine(url)
    try:
        with eng.begin() as c:
            c.execute(text("DROP SCHEMA IF EXISTS lf3 CASCADE"))
            c.execute(text("CREATE SCHEMA lf3"))
            c.execute(text("CREATE TABLE lf3.base (id int PRIMARY KEY, v text)"))
            c.execute(text('CREATE VIEW lf3."Odd View" AS SELECT id FROM lf3.base WHERE id > 1'))
            c.execute(text("CREATE MATERIALIZED VIEW lf3.mv AS SELECT count(*) AS n FROM lf3.base"))
        s = _pg_sync()
        with eng.connect() as c:
            oids = dict(c.execute(text(
                "SELECT c.relname, c.oid FROM pg_class c JOIN pg_namespace n "
                "ON n.oid = c.relnamespace WHERE n.nspname = 'lf3'")).fetchall())
            vddl = s._get_ddl(c, "t", "lf3", "Odd View", oids["Odd View"], "v")
            mddl = s._get_ddl(c, "t", "lf3", "mv", oids["mv"], "m")
            tddl = s._get_ddl(c, "t", "lf3", "base", oids["base"], "r")
        assert vddl.startswith('CREATE VIEW lf3."Odd View" AS\nSELECT')
        assert "CREATE TABLE" not in vddl and "FROM lf3.base" in vddl and "id > 1" in vddl
        assert mddl.startswith("CREATE MATERIALIZED VIEW lf3.mv AS\nSELECT count(*)")
        assert tddl.startswith("CREATE TABLE")
    finally:
        with eng.begin() as c:
            c.execute(text("DROP SCHEMA IF EXISTS lf3 CASCADE"))
        eng.dispose()


@pytest.mark.parametrize("mod", ["mysql", "starrocks"])
def test_mysql_family_quote_ident_escapes_backtick_and_colon(mod):
    import importlib

    q = importlib.import_module(f"sync.datasources.{mod}.sync")._quote_ident
    assert q("plain") == "`plain`"
    assert q("odd`name") == "`odd``name`"
    # text() 가 ``:x`` 를 바인드 파라미터로 오인하지 않아야 한다
    stmt = text(f"SHOW CREATE TABLE {q('db')}.{q('a:b')}")
    assert stmt.compile().params == {}
    assert str(stmt) == "SHOW CREATE TABLE `db`.`a:b`"


def test_mysql_show_create_uses_escaped_identifiers():
    from sync.datasources.mysql.sync import MysqlMetadataSync

    seen = []

    class _C:
        def execute(self, stmt):
            seen.append(str(stmt))
            return SimpleNamespace(fetchall=lambda: [("odd`name", "CREATE TABLE ...")])

    s = MysqlMetadataSync.__new__(MysqlMetadataSync)
    assert s._get_create_table_ddl(_C(), "shop", "odd`name") == "CREATE TABLE ..."
    assert seen == ["SHOW CREATE TABLE `shop`.`odd``name`"]


def test_trino_quote_ident_escapes_double_quote():
    from sync.datasources.trino.sync import _quote_ident

    assert _quote_ident('a"b') == '"a""b"'
    stmt = text(f"SHOW CREATE TABLE {_quote_ident('c')}.{_quote_ident('s')}.{_quote_ident('t:x')}")
    assert stmt.compile().params == {}
    assert str(stmt) == 'SHOW CREATE TABLE "c"."s"."t:x"'


@pytest.mark.parametrize("dt,max_length,expected", [
    ("nvarchar", 100, "NVARCHAR(50)"),
    ("nchar", 20, "NCHAR(10)"),
    ("nvarchar", -1, "NVARCHAR(MAX)"),
    ("varchar", 100, "VARCHAR(100)"),
    ("varbinary", -1, "VARBINARY(MAX)"),
    ("char", 8, "CHAR(8)"),
])
def test_mssql_native_type_length_in_chars(dt, max_length, expected):
    from sync.datasources.mssql.sync import MssqlMetadataSync

    s = MssqlMetadataSync.__new__(MssqlMetadataSync)
    col = SimpleNamespace(data_type=dt, max_length=max_length, precision=0, scale=0)
    assert s._build_native_type(col) == expected
