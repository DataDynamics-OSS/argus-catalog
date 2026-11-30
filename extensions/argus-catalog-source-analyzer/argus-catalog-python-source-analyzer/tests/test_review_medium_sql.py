# SPDX-License-Identifier: Apache-2.0
"""3차 리뷰 M1(백틱 식별자)·L2(looks_like_sql 키워드) 회귀 테스트 — Python 분석기."""

import pytest

from python_source_analyzer.scanner import PythonSourceScanner
from python_source_analyzer.sql_parser import SqlParser, looks_like_sql


def _refs(sql):
    return [(r.table_name, r.access_type) for r in SqlParser().parse(sql)]


class TestBacktickIdentifiers:

    def test_select(self):
        assert _refs("SELECT * FROM `orders` o WHERE o.id = %s") == [("orders", "R")]

    def test_insert(self):
        assert _refs("INSERT INTO `t` (a) VALUES (%s)") == [("t", "W")]

    def test_db_qualified(self):
        assert _refs("SELECT * FROM `sales`.`orders` o") == [("sales.orders", "R")]

    def test_backtick_inside_string_literal_untouched(self):
        assert _refs("SELECT * FROM `t1` WHERE note = 'a`b'") == [("t1", "R")]

    def test_regex_fallback_comma_from_list(self):
        refs = SqlParser()._parse_with_regex('SELECT * FROM "sales"."orders" o, users u WHERE 1=1')
        assert [r.table_name for r in refs] == ["sales.orders", "users"]

    def test_pymysql_code(self, tmp_path):
        (tmp_path / "dao.py").write_text(
            "import pymysql\n"
            "\n"
            "def load(conn):\n"
            "    with conn.cursor() as cur:\n"
            "        cur.execute(\"SELECT id FROM `orders` WHERE id = %s\", (1,))\n"
            "        cur.execute(\"INSERT INTO `shop`.`order_history` (id) VALUES (%s)\", (1,))\n"
        )
        rows = {(m.class_or_function, m.table_name, m.access_type)
                for m in PythonSourceScanner("p", str(tmp_path)).scan()}
        assert ("load", "orders", "R") in rows
        assert ("load", "shop.order_history", "W") in rows
        assert not any(t == "`" for _, t, _ in rows)


@pytest.mark.parametrize("sql", [
    "LOAD DATA INFILE 'x' INTO TABLE t",
    "{call p()}",
    "REFRESH MATERIALIZED VIEW mv",
    "ATTACH DATABASE 'x' AS y",
    "INVALIDATE METADATA t",
    "COMMENT ON TABLE t IS 'x'",
    "RENAME TABLE a TO b",
    "COPY t FROM STDIN",
    "ANALYZE t",
    "TRUNCATE t",
    "INSERT OR REPLACE INTO t VALUES (1)",
])
def test_looks_like_sql_accepts_statements(sql):
    assert looks_like_sql(sql)


@pytest.mark.parametrize("text", ["https://example.com/select", "Refresh", "attach", "rename", "hello"])
def test_looks_like_sql_rejects_non_sql(text):
    assert not looks_like_sql(text)


def test_load_data_target_is_written():
    assert _refs("LOAD DATA LOCAL INFILE 'x.csv' INTO TABLE stage_raw") == [("stage_raw", "W")]
