# SPDX-License-Identifier: Apache-2.0
"""4차 리뷰 Low 회귀 테스트 — Python 분석기.

L2 백틱 → 큰따옴표 변환이 SQL 주석(-- it's)의 따옴표를 문자열 시작으로 오인.
L3 SQLAlchemy schema 를 상수로 준 경우(Table(..., schema=SCHEMA), __table_args__={"schema": SCHEMA}).
L4 로그성 문자열("Delete user cache", "Copy finished" …)을 SQL 로 오인.
"""

from __future__ import annotations

import textwrap

import pytest

from python_source_analyzer.scanner import PythonSourceScanner
from python_source_analyzer.sql_parser import SqlParser, _backticks_to_double_quotes, looks_like_sql
from python_source_analyzer.sqlalchemy_analyzer.ast_analyzer import SqlAlchemyAstAnalyzer
from python_source_analyzer.sqlalchemy_analyzer.regex_analyzer import SqlAlchemyRegexAnalyzer


def _scan(tmp_path, files: dict[str, str]) -> set[tuple[str, str, str]]:
    for rel, content in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(content), encoding="utf-8")
    return {(m.class_or_function, m.table_name, m.access_type)
            for m in PythonSourceScanner("p", str(tmp_path)).scan()}


# ---------------------------------------------------------------- L2


def test_backticks_after_comment_with_apostrophe():
    sql = "SELECT * FROM `s`.`t` -- it's native\n WHERE id IN (SELECT id FROM `audit_log`)"
    out = _backticks_to_double_quotes(sql)
    assert '"audit_log"' in out and "-- it's native" in out
    assert _backticks_to_double_quotes("SELECT 1 /* don't */ FROM `a`") == 'SELECT 1 /* don\'t */ FROM "a"'
    names = {r.table_name for r in SqlParser().parse(sql)}
    assert {"s.t", "audit_log"} <= names


# ---------------------------------------------------------------- L3


def test_sqlalchemy_schema_constants(tmp_path):
    rows = _scan(tmp_path, {"requirements.txt": "sqlalchemy\n", "db.py": '''\
        from sqlalchemy import Table, Column, Integer, MetaData
        from sqlalchemy.orm import DeclarativeBase
        metadata = MetaData()
        SCHEMA = "dw"
        FACTS = "facts"
        facts = Table(FACTS, metadata, Column("id", Integer), schema=SCHEMA)

        class Base(DeclarativeBase):
            pass

        class Ledger(Base):
            __tablename__ = "ledger"
            __table_args__ = {"schema": SCHEMA}

        class Sale(Base):
            LOCAL_SCHEMA = "mart"
            __tablename__ = "sales"
            __table_args__ = (None, {"schema": LOCAL_SCHEMA})

        def runtime(schema):
            return Table("x_runtime", metadata, schema=schema)   # 인자 — 알 수 없음
    '''})
    names = {t for _, t, _ in rows}
    assert {"dw.facts", "dw.ledger", "mart.sales", "x_runtime"} <= names
    assert not names & {"facts", "ledger", "sales"}


def test_sqlalchemy_ambiguous_schema_constant_not_invented():
    src = textwrap.dedent('''\
        from sqlalchemy import Table, MetaData
        metadata = MetaData()
        SCHEMA = "a"
        SCHEMA = "b"
        t = Table("t", metadata, schema=SCHEMA)
    ''')
    res = SqlAlchemyAstAnalyzer().analyze(src, "x.py")
    assert {m.table_name for m in res.mappings} == {"t"}


# ---------------------------------------------------------------- L4


@pytest.mark.parametrize("text", [
    "Delete user cache", "Delete user cache entries", "Update from users where everyone is happy",
    "Update failed", "Copy finished", "Copy data from s3", "Insert coin", "Merge conflict",
    "Select a file to upload", "Select from list", "With regards", "Replace foo with bar",
    "Values must be positive", "Upsert failed",
])
def test_log_strings_are_not_sql(text):
    assert not looks_like_sql(text)


@pytest.mark.parametrize("sql", [
    "SELECT 1", "select now()", "SELECT * FROM t", "\n  select a from t",
    "-- c\n/* d */ SELECT x FROM t", "WITH x AS (SELECT 1) SELECT * FROM x",
    "with recursive r(n) as (select 1) select n from r",
    "INSERT INTO t VALUES (%s)", "INSERT OR REPLACE INTO t VALUES (1)", "insert into {} values (1)",
    "INSERT OVERWRITE TABLE t SELECT * FROM s",
    "UPDATE t SET a = 1", "UPDATE %s SET a = 1", "UPDATE {table} SET a = 1",
    "UPDATE __dynamic_sql__ SET a = 1", "update `t` set a = 1",
    "DELETE FROM t WHERE id = %s", "DELETE t1 FROM t1 JOIN t2 ON t1.id = t2.id",
    "MERGE INTO t USING s ON t.id = s.id WHEN MATCHED THEN DELETE",
    "COPY t FROM STDIN", "COPY t TO '/tmp/x.csv'", "COPY (SELECT 1) TO STDOUT", "COPY INTO t FROM @s",
    "COPY t FROM %s", "__dynamic_sql__ SELECT * FROM t",
    "LOAD DATA INFILE 'x' INTO TABLE t", "REFRESH t", "INVALIDATE METADATA t", "ANALYZE t",
    "{call p()}", "TRUNCATE t", "DROP TABLE t", "ALTER TABLE t ADD c INT", "CREATE TABLE t (a int)",
])
def test_real_sql_still_accepted(sql):
    assert looks_like_sql(sql)


def test_log_strings_not_recorded(tmp_path):
    rows = _scan(tmp_path, {"requirements.txt": "sqlalchemy\npsycopg2\n", "etl.py": '''\
        import psycopg2
        from sqlalchemy import text

        def load(session, conn, t):
            session.execute(text("Copy finished"))
            cur = conn.cursor()
            cur.execute("Delete user cache entries")
            cur.execute("Copy data from s3")
            cur.execute("Update from users where everyone is happy")
            cur.execute("DELETE FROM audit WHERE id = %s", (1,))
            cur.execute(f"UPDATE {t} SET a = 1")
            cur.execute("COPY staging FROM STDIN")
            session.execute(text("UPDATE account SET a = 1"))
    '''})
    names = {t for _, t, _ in rows}
    assert {"audit", "staging", "account"} <= names
    assert not names & {"finished", "user", "data", "users"}


def test_regex_fallback_skips_log_strings():
    src = textwrap.dedent('''\
        from sqlalchemy import text
        def f(session):
            session.execute(text("Copy finished"))
            session.execute("Delete user cache")
            session.execute(text("SELECT * FROM orders"))
    ''')
    res = SqlAlchemyRegexAnalyzer().analyze(src, "x.py")
    assert {m.table_name for m in res.mappings} == {"orders"}
