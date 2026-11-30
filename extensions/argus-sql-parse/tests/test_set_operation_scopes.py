# SPDX-License-Identifier: Apache-2.0
"""서브쿼리·CTE 안의 집합연산(UNION/EXCEPT/INTERSECT) 회귀.

sqlglot 30 에서 ``Scope.union_scopes`` 가 ``set_operation_scopes`` 로 개명돼, 옛 이름을 쓰면
이런 쿼리의 ``parse()``·조인키 추출이 AttributeError 로 실패해 lineage/관계가 통째로 유실됐다.
"""

import pytest

from argus_sql_parse import HiveLineageParser, extract_join_key_pairs

_parser = HiveLineageParser()


@pytest.mark.parametrize("sql", [
    "INSERT INTO db.t SELECT u.a FROM (SELECT a FROM db.x UNION ALL SELECT a FROM db.y) u",
    "WITH c AS (SELECT a FROM db.x UNION SELECT a FROM db.y) INSERT INTO db.t SELECT c.a FROM c",
    "INSERT INTO db.t SELECT u.a FROM (SELECT a FROM db.x EXCEPT SELECT a FROM db.y) u",
])
def test_set_operation_in_subquery_keeps_all_branches(sql):
    r = _parser.parse(sql)
    assert r is not None
    assert sorted(r.source_tables) == ["db.x", "db.y"]
    assert r.target_tables == ["db.t"]
    cols = {(e.source.table, e.source.column, e.target.column) for e in r.column_lineages}
    assert cols == {("db.x", "a", "a"), ("db.y", "a", "a")}


def test_join_keys_through_set_operation_subquery():
    pairs = extract_join_key_pairs(
        "SELECT 1 FROM (SELECT k FROM db.x UNION ALL SELECT k FROM db.y) u JOIN db.z z ON u.k = z.k",
        "hive",
    )
    assert pairs, "집합연산 서브쿼리를 거치는 조인키도 추출돼야 한다"
    tables = {(p["a_table"], p["b_table"]) for p in pairs} | {(p["b_table"], p["a_table"]) for p in pairs}
    assert ("db.x", "db.z") in tables
