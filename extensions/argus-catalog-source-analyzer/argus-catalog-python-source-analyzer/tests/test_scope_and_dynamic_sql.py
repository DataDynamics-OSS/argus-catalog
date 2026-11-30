# SPDX-License-Identifier: Apache-2.0
"""회귀: 중첩 함수 중복 귀속, 동적 SQL 별칭 오인, 무관한 호출의 placeholder 행."""

from python_source_analyzer.dbapi_analyzer.ast_analyzer import DbApiAstAnalyzer
from python_source_analyzer.dbapi_analyzer.regex_analyzer import DbApiRegexAnalyzer
from python_source_analyzer.django_analyzer.ast_analyzer import DjangoAstAnalyzer
from python_source_analyzer.django_analyzer.regex_analyzer import DjangoRegexAnalyzer
from python_source_analyzer.merger import ResultMerger
from python_source_analyzer.scope import ScopeResolver
from python_source_analyzer.sql_parser import SqlParser


def _dbapi_merged(src):
    ast_r = DbApiAstAnalyzer().analyze(src, "m.py")
    regex_r = DbApiRegexAnalyzer().analyze(src, "m.py")
    return ResultMerger().merge(ast_r, regex_r).mappings


# --- L8: 중첩 함수 --------------------------------------------------------------------------

NESTED = (
    "import sqlite3\n"
    "class Repo:\n"
    "    def load(self, cur):\n"
    "        cur.execute('SELECT * FROM outer_t')\n"
    "        def inner():\n"
    "            cur.execute('SELECT * FROM inner_t')\n"
    "        return inner()\n"
    "def top(cur):\n"
    "    cur.execute('SELECT * FROM top_t')\n"
)


def test_dbapi_nested_function_sql_attributed_to_innermost_only():
    result = DbApiAstAnalyzer().analyze(NESTED, "m.py")
    pairs = sorted((m.class_or_function, m.table_name) for m in result.mappings)
    assert pairs == [("Repo.load", "outer_t"), ("inner", "inner_t"), ("top", "top_t")]


def test_dbapi_regex_uses_same_locations_so_merge_has_no_duplicates():
    pairs = sorted((m.class_or_function, m.table_name) for m in _dbapi_merged(NESTED))
    # 클래스 뒤의 모듈 함수(top)를 Repo.top 으로, 중첩 함수를 Repo.inner 로 기록하지 않는다.
    assert pairs == [("Repo.load", "outer_t"), ("inner", "inner_t"), ("top", "top_t")]


def test_django_nested_function_not_reported_twice():
    src = (
        "from django.db import connection\n"
        "def outer():\n"
        "    def inner(cursor):\n"
        "        cursor.execute('SELECT * FROM reports')\n"
        "    return inner\n"
    )
    ast_r = DjangoAstAnalyzer().analyze(src, "v.py")
    regex_r = DjangoRegexAnalyzer().analyze(src, "v.py")
    merged = ResultMerger().merge(ast_r, regex_r).mappings
    assert [(m.class_or_function, m.table_name) for m in merged] == [("inner", "reports")]


def test_scope_resolver_indent_fallback_when_unparseable():
    src = (
        "class Repo:\n"
        "    def load(self):\n"
        "        def inner():\n"
        "            x = 'SQL1'\n"
        "        y = 'SQL2' +\n"           # 문법 오류 → 들여쓰기 기반 판별
        "def top():\n"
        "    z = 'SQL3'\n"
    )
    r = ScopeResolver(src)
    assert r.name_at(src.index("SQL1")) == "inner"
    assert r.name_at(src.index("SQL2")) == "Repo.load"
    assert r.name_at(src.index("SQL3")) == "top"


# --- L2: 동적 SQL ---------------------------------------------------------------------------

def _tables(src):
    return {m.table_name for m in DbApiAstAnalyzer().analyze(src, "m.py").mappings}


def test_fstring_table_alias_not_reported():
    src = ("import psycopg2\n"
           "def q(cur, table):\n"
           "    cur.execute(f'SELECT * FROM {table} t WHERE t.id = 1')\n")
    assert _tables(src) == {"[execute]"}   # 동적 대상 — 별칭 t 를 테이블로 내지 않음


def test_concatenation_table_alias_not_reported():
    src = ("import psycopg2\n"
           "def q(cur, table):\n"
           "    cur.execute('SELECT * FROM ' + table + ' t WHERE t.id = 1')\n")
    assert _tables(src) == {"[execute]"}


def test_fstring_with_static_table_and_dynamic_value_keeps_table():
    src = ("import psycopg2\n"
           "def q(cur, uid, sfx):\n"
           "    cur.execute(f'SELECT * FROM users u JOIN logs_{sfx} l ON 1=1 WHERE u.id = {uid}')\n")
    assert _tables(src) == {"users"}       # logs_{sfx} 는 이름 자체가 동적 → 제외


def test_format_and_percent_placeholders_in_table_position():
    p = SqlParser()
    assert p.parse("SELECT * FROM {} t WHERE x = 1") == []
    assert p.parse("SELECT * FROM {schema}.orders o") == []
    assert [r.table_name for r in p.parse("SELECT * FROM %s t WHERE id = %s")] == []
    # 값 자리의 바인드 파라미터는 영향 없음
    assert [r.table_name for r in p.parse("SELECT * FROM users WHERE id = %s")] == ["users"]


def test_regex_format_call_alias_not_reported():
    src = ("import psycopg2\n"
           "def q(cur, tbl):\n"
           "    cur.execute(\"SELECT * FROM {} t\".format(tbl))\n")
    assert {m.table_name for m in DbApiRegexAnalyzer().analyze(src, "m.py").mappings} == set()


# --- L3: 무관한 호출 -------------------------------------------------------------------------

def test_non_sql_calls_do_not_produce_placeholder_rows():
    src = ("import asyncpg\n"
           "async def f(client, pool, items):\n"
           "    await client.fetch('https://example.com/api')\n"
           "    pool.execute('job-42')\n"
           "    await pool.fetch('SELECT 1')\n")
    tables = [m.table_name for m in DbApiAstAnalyzer().analyze(src, "m.py").mappings]
    assert tables == ["[fetch]"]   # SQL 로 보이는 호출만 기록


def test_fstring_field_resolved_from_module_constant():
    """f"UPDATE {ORDERS} …" 의 ORDERS 가 모듈 상수면 연결(+)과 같게 해석(25-extensions EXT-T20)."""
    src = ("import psycopg2\n"
           "ORDERS = 'shop.orders'\n"
           "def q(cur, oid):\n"
           "    cur.execute(f\"UPDATE {ORDERS} SET status = 'X' WHERE order_id = {oid}\")\n"
           "    cur.execute(f'SELECT * FROM {ORDERS!r}')\n")
    assert _tables(src) == {"shop.orders", "[execute]"}   # !r 변환은 값이 달라짐 → 동적
