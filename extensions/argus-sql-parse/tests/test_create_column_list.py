# SPDX-License-Identifier: Apache-2.0
"""CREATE VIEW/CTAS 의 명시 컬럼 목록과 집합연산 ``*`` 위치 규칙(4차 리뷰 Medium/Low).

- ``CREATE VIEW v (x, y) AS SELECT id, v`` 의 실제 뷰 컬럼은 x, y — SELECT 이름(id, v)이 아니다.
- 명시 타깃 컬럼 목록이 있으면 각 집합연산 가지는 **자기 가지의** ``*`` 에만 영향받는다
  (첫 가지 ``SELECT *`` 때문에 뒤 가지의 위치 매핑을 버리지 않는다).
"""

import pytest

from argus_sql_parse import HiveLineageParser

_p = HiveLineageParser()


def _map(result):
    return {(e.source.table, e.source.column, e.target.table, e.target.column)
            for e in result.column_lineages}


@pytest.mark.parametrize("dialect", ["trino", "hive", "impala", "postgres"])
def test_create_view_column_list_names_targets(dialect):
    r = _p.parse("CREATE VIEW db.v (x, y) AS SELECT id, v FROM db.s", dialect)
    assert r.target_tables == ["db.v"]
    assert _map(r) == {("db.s", "id", "db.v", "x"), ("db.s", "v", "db.v", "y")}


def test_create_view_column_list_expression_kept():
    r = _p.parse("CREATE VIEW db.v (x, y) AS SELECT id, v + 1 FROM db.s", "hive")
    assert {(e.source.column, e.target.column, e.transform_type) for e in r.column_lineages} == {
        ("id", "x", "DIRECT"), ("v", "y", "EXPRESSION")}


def test_create_view_column_list_with_comments():
    r = _p.parse("CREATE VIEW db.v (x COMMENT 'a', y) AS SELECT id, v + 1 FROM db.s", "hive")
    assert {(c, t) for _, c, _, t in _map(r)} == {("id", "x"), ("v", "y")}


@pytest.mark.parametrize("dialect,sql", [
    ("hive", "CREATE TABLE db.t (x, y) AS SELECT id, v FROM db.s"),
    ("postgres", "CREATE TABLE db.t (x, y) AS SELECT id, v FROM db.s"),
    ("spark", "CREATE TABLE db.t (x INT, y INT) AS SELECT id, v FROM db.s"),
])
def test_ctas_column_list_names_targets(dialect, sql):
    r = _p.parse(sql, dialect)
    assert _map(r) == {("db.s", "id", "db.t", "x"), ("db.s", "v", "db.t", "y")}


def test_create_view_without_column_list_uses_select_names():
    r = _p.parse("CREATE VIEW db.v AS SELECT id AS k, v FROM db.s", "trino")
    assert {(c, t) for _, c, _, t in _map(r)} == {("id", "k"), ("v", "v")}


def test_create_view_column_list_star_rules():
    assert _p.parse("CREATE VIEW db.v (x, y) AS SELECT * FROM db.s", "trino").column_lineages == []
    r = _p.parse("CREATE VIEW db.v (x, y, z) AS SELECT id, s.*, w FROM db.s s", "trino")
    assert {(c, t) for _, c, _, t in _map(r)} == {("id", "x")}  # '*' 뒤 w 는 위치 불명


def test_create_view_column_list_union_branches():
    r = _p.parse(
        "CREATE VIEW db.v (x, y) AS SELECT id, v FROM db.s UNION ALL SELECT a, b FROM db.s2", "trino")
    assert _map(r) == {
        ("db.s", "id", "db.v", "x"), ("db.s", "v", "db.v", "y"),
        ("db.s2", "a", "db.v", "x"), ("db.s2", "b", "db.v", "y")}


def test_plain_create_table_ddl_has_no_lineage():
    r = _p.parse("CREATE TABLE db.t (x INT, y INT)", "hive")
    assert r is None or r.column_lineages == []


def test_insert_column_list_first_branch_star_does_not_drop_later_branches():
    r = _p.parse(
        "INSERT INTO db.t (a, b) SELECT * FROM db.stage UNION ALL SELECT p, q FROM db.s1", "hive")
    assert _map(r) == {("db.s1", "p", "db.t", "a"), ("db.s1", "q", "db.t", "b")}


def test_insert_column_list_later_branch_own_star_still_drops():
    r = _p.parse(
        "INSERT INTO db.t (a, b) SELECT p, q FROM db.s1 UNION ALL SELECT *, r FROM db.stage", "hive")
    assert _map(r) == {("db.s1", "p", "db.t", "a"), ("db.s1", "q", "db.t", "b")}


def test_no_column_list_first_branch_star_still_drops_later_positions():
    # 첫 가지 이름을 따르는 경로에서는 첫 가지 '*' 가 이름 위치를 밀어내므로 기존 규칙 유지
    r = _p.parse("INSERT INTO db.t SELECT *, z FROM db.stage UNION ALL SELECT p, q FROM db.s1", "hive")
    assert _map(r) == {("db.stage", "z", "db.t", "z")}
