# SPDX-License-Identifier: Apache-2.0
"""CTE·서브쿼리 안에서 한 변환이 컬럼 리니지 유형에 반영되는지 (DEF-007, IT 25 #O2).

바깥 SELECT 식만 보고 분류하면 CTE 안의 ``sum()`` 이 맨 컬럼 참조 뒤에 가려 DIRECT 가 됐다.
원본 컬럼마다 거친 단계 중 가장 강한 유형(AGGREGATION > EXPRESSION > DIRECT)을 붙인다.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_EXT = Path(__file__).resolve().parents[2]
for _p in ("argus-sql-parse/src", "argus-catalog-sqlglot-impala/src"):
    sys.path.insert(0, str(_EXT / _p))

from argus_sql_parse import HiveLineageParser  # noqa: E402


def _lineage(sql: str, dialect: str = "hive") -> dict[tuple[str, str, str], str]:
    r = HiveLineageParser().parse(sql, dialect=dialect)
    return {(e.source.table, e.source.column, e.target.column): e.transform_type for e in r.column_lineages}


@pytest.mark.parametrize("dialect", ["hive", "trino", "starrocks"])
def test_cte_aggregation(dialect):
    got = _lineage(
        "INSERT INTO db.cust_total WITH t AS (SELECT customer_id, sum(amount) AS total FROM db.orders "
        "GROUP BY customer_id) SELECT customer_id, total FROM t", dialect)
    assert got[("db.orders", "amount", "total")] == "AGGREGATION"
    assert got[("db.orders", "customer_id", "customer_id")] == "DIRECT"


def test_derived_table_aggregation():
    got = _lineage(
        "INSERT INTO db.cust_total SELECT customer_id, total FROM "
        "(SELECT customer_id, sum(amount) AS total FROM db.orders GROUP BY customer_id) s")
    assert got[("db.orders", "amount", "total")] == "AGGREGATION"


def test_cte_function_is_expression():
    got = _lineage("INSERT INTO db.x WITH t AS (SELECT id, upper(name) AS n FROM db.c) SELECT id, n FROM t")
    assert got[("db.c", "name", "n")] == "EXPRESSION"
    assert got[("db.c", "id", "id")] == "DIRECT"


def test_multi_level_cte_keeps_strongest():
    got = _lineage(
        "INSERT INTO db.x WITH a AS (SELECT id, sum(v) AS s FROM db.o GROUP BY id), "
        "b AS (SELECT id, s FROM a) SELECT id, round(s) AS r FROM b")
    assert got[("db.o", "v", "r")] == "AGGREGATION"     # 바깥 round(EXPRESSION)보다 안쪽 sum 이 강함


def test_per_source_transform_in_mixed_expression():
    got = _lineage(
        "INSERT INTO db.x WITH t AS (SELECT id, sum(v) AS s FROM db.o GROUP BY id) "
        "SELECT t.id, t.s + c.y AS z FROM t JOIN db.c c ON t.id = c.id")
    assert got[("db.o", "v", "z")] == "AGGREGATION"
    assert got[("db.c", "y", "z")] == "EXPRESSION"      # 집계를 거치지 않은 원본은 바깥 식의 유형


def test_window_in_subquery_is_aggregation():
    got = _lineage(
        "INSERT INTO db.x SELECT id, rk FROM "
        "(SELECT id, row_number() OVER (PARTITION BY g ORDER BY v) AS rk FROM db.o) s")
    assert got[("db.o", "v", "rk")] == "AGGREGATION"


def test_union_branches_classified_separately():
    got = _lineage("INSERT INTO db.x SELECT id, v FROM db.o UNION ALL SELECT id, sum(v) FROM db.p GROUP BY id")
    assert got[("db.o", "v", "v")] == "DIRECT"
    assert got[("db.p", "v", "v")] == "AGGREGATION"
