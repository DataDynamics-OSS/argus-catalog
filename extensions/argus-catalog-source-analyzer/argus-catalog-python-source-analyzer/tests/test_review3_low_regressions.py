# SPDX-License-Identifier: Apache-2.0
"""3차 리뷰 Low 회귀 테스트 — Python 분석기.

L3 TRUNCATE/DROP/ALTER/REPLACE 쓰기, L5 SQLAlchemy schema·Table() 중복·Django 따옴표 db_table,
L8 모듈 상수·지역 변수·textwrap.dedent·str.format 으로 넘긴 SQL.
"""

import pytest

from python_source_analyzer.django_analyzer.ast_analyzer import clean_db_table
from python_source_analyzer.scanner import PythonSourceScanner
from python_source_analyzer.sql_parser import SqlParser


def _refs(sql):
    return [(r.table_name, r.access_type) for r in SqlParser().parse(sql)]


def _scan(tmp_path, name, source):
    (tmp_path / name).write_text(source)
    return {(m.class_or_function, m.table_name, m.access_type)
            for m in PythonSourceScanner("p", tmp_path).scan()}


# ---------------------------------------------------------------- L3


@pytest.mark.parametrize("sql,expected", [
    ("TRUNCATE TABLE stage", [("stage", "W")]),
    ("truncate stage", [("stage", "W")]),
    ("DROP TABLE IF EXISTS a.b", [("a.b", "W")]),
    ("ALTER TABLE t ADD COLUMN c INT", [("t", "W")]),
    ("REPLACE INTO t (a) VALUES (1)", [("t", "W")]),
])
def test_write_statements(sql, expected):
    assert _refs(sql) == expected


# ---------------------------------------------------------------- L5 SQLAlchemy / Django

_SA = '''
from sqlalchemy import Column, Integer, ForeignKey, Table, MetaData
from sqlalchemy.orm import declarative_base

Base = declarative_base()
metadata = MetaData()

order_tags = Table("order_tags", Base.metadata,
                   Column("order_id", ForeignKey("orders.id")),
                   schema="sales")
plain = Table("plain_tbl", metadata)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = {"schema": "sales"}
    id = Column(Integer, primary_key=True)


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        {"schema": "crm", "comment": "c"},
    )
    id = Column(Integer, primary_key=True)


class Note(Base):
    __tablename__ = "notes"
    id = Column(Integer, primary_key=True)


def build():
    return Table("tmp_tbl", metadata)
'''


class TestSqlAlchemySchema:

    def test_schema_and_single_location(self, tmp_path):
        rows = _scan(tmp_path, "models.py", _SA)
        assert ("Order", "sales.orders", "RW") in rows
        assert ("Customer", "crm.customers", "RW") in rows
        assert ("Note", "notes", "RW") in rows
        assert ("<module>", "sales.order_tags", "RW") in rows
        assert ("<module>", "plain_tbl", "RW") in rows
        assert ("build", "tmp_tbl", "RW") in rows
        # 스키마 없는 이름·변수 이름 위치로 중복 보고하지 않는다
        assert not any(t in ("orders", "customers", "order_tags") for _, t, _ in rows)
        assert not any(loc in ("order_tags", "plain") for loc, _, _ in rows)


_DJ = '''
from django.db import models


class Product(models.Model):
    class Meta:
        db_table = "catalog_product"


class Tag(models.Model):
    products = models.ManyToManyField(Product, db_table="product_tags")

    class Meta:
        db_table = '"inventory"."tag"'


class Pg(models.Model):
    class Meta:
        db_table = 'audit"."events'
'''


class TestDjangoDbTable:

    @pytest.mark.parametrize("raw,expected", [
        ('"inventory"."tag"', "inventory.tag"),
        ('audit"."events', "audit.events"),
        ("plain", "plain"),
        ("`db`.`t`", "db.t"),
    ])
    def test_clean(self, raw, expected):
        assert clean_db_table(raw) == expected

    def test_scan(self, tmp_path):
        rows = _scan(tmp_path, "models.py", _DJ)
        assert ("Tag", "inventory.tag", "RW") in rows
        assert ("Tag", "product_tags", "RW") in rows
        assert ("Pg", "audit.events", "RW") in rows
        assert not any('"' in t for _, t, _ in rows)
        assert not any(t in ("audit", "tag", "pg") for _, t, _ in rows)

    def test_regex_fallback(self):
        from python_source_analyzer.django_analyzer.regex_analyzer import DjangoRegexAnalyzer
        res = DjangoRegexAnalyzer().analyze(_DJ + "\ndef broken(:\n", "models.py")
        rows = {(m.class_or_function, m.table_name) for m in res.mappings}
        assert rows == {("Product", "catalog_product"), ("Tag", "inventory.tag"),
                        ("Tag", "product_tags"), ("Pg", "audit.events")}


# ---------------------------------------------------------------- L8 변수·상수


_RAW = '''
import textwrap
import psycopg2

SQL_COUNT = "SELECT count(*) FROM invoices"
BASE = "SELECT * FROM "
REASSIGNED = "SELECT * FROM first_tbl"
REASSIGNED = "SELECT * FROM second_tbl"


def counts(conn):
    conn.cursor().execute(SQL_COUNT)


def dedented(conn):
    conn.cursor().execute(textwrap.dedent("""
        UPDATE stock SET qty = qty - 1
    """))


def formatted(conn, t):
    cur = conn.cursor()
    cur.execute("DELETE FROM audit_{} WHERE id = %s".format(t), (1,))
    cur.execute("SELECT * FROM {} x".format(t))
    cur.execute("INSERT INTO events (id) VALUES ({})".format(1))


def local_var(conn):
    stmt_text = BASE + "accounts"
    conn.cursor().execute(stmt_text)


def ambiguous(conn):
    conn.cursor().execute(REASSIGNED)


def shadowed(conn, SQL_COUNT):
    conn.cursor().execute(SQL_COUNT)
'''


class TestSqlVariables:

    def test_scan(self, tmp_path):
        rows = _scan(tmp_path, "raw_db.py", _RAW)
        assert ("counts", "invoices", "R") in rows
        assert ("dedented", "stock", "W") in rows
        assert ("formatted", "events", "W") in rows
        assert ("local_var", "accounts", "R") in rows
        tables = {t for _, t, _ in rows}
        # 동적 포맷 자리의 테이블/별칭·모호한 재대입·매개변수로 가려진 상수는 지어내지 않는다
        assert not ({"x", "first_tbl", "second_tbl"} & tables)
        assert not any(t.startswith("audit_") for t in tables)
        assert not any(loc == "shadowed" and not t.startswith("[") for loc, t, _ in rows)

    def test_sqlalchemy_execute_variable(self, tmp_path):
        src = ('from sqlalchemy import text\n\nQ = "SELECT * FROM sa_const"\n\n'
               'def f(session):\n    stmt = text("SELECT * FROM sa_local")\n'
               '    session.execute(stmt)\n    session.execute(text(Q))\n')
        rows = _scan(tmp_path, "sa.py", src)
        assert ("f", "sa_local", "R") in rows
        assert ("f", "sa_const", "R") in rows
