# SPDX-License-Identifier: Apache-2.0
"""컬럼 lineage 에 가짜 매핑이 남지 않는지(3차 리뷰 Low).

- ``SELECT *`` / ``t.*`` 프로젝션은 컬럼 매핑이 아니다(과거 ``* → _col0``)
- 소스 컬럼 참조가 없는 식(``count(*)``, 상수)은 매핑하지 않는다(과거 ``* → _col1`` EXPRESSION)
- 타깃 컬럼명이 명시되지 않은 식은 합성명(``_colN``)으로 저장하지 않는다
- ``*`` 뒤 위치의 INSERT 컬럼 목록 대응은 어긋나므로 버린다
"""

import pytest

from argus_sql_parse import HiveLineageParser

_p = HiveLineageParser()


def _all(result):
    return {(e.source.table, e.source.column, e.target.column, e.transform_type)
            for e in result.column_lineages}


def _assert_clean(result):
    for e in result.column_lineages:
        assert e.source.column and e.source.column != "*", e
        assert e.target.column and not e.target.column.startswith("_col"), e


@pytest.mark.parametrize("dialect", ["hive", "impala", "trino"])
def test_select_star_emits_no_column_mapping(dialect):
    r = _p.parse("INSERT INTO db.t SELECT * FROM db.s", dialect)
    assert r.source_tables == ["db.s"] and r.target_tables == ["db.t"]
    assert r.column_lineages == []


def test_qualified_star_skipped_but_named_columns_kept():
    r = _p.parse("INSERT INTO db.t SELECT s.*, s.amt AS amt2 FROM db.s s", "hive")
    _assert_clean(r)
    assert _all(r) == {("db.s", "amt", "amt2", "DIRECT")}


def test_count_star_and_constants_dropped():
    r = _p.parse(
        "INSERT INTO db.t SELECT id, count(*), count(*) AS n, 1 AS one, 'x' FROM db.s GROUP BY id",
        "hive")
    _assert_clean(r)
    assert _all(r) == {("db.s", "id", "id", "DIRECT")}


def test_unnamed_expression_with_column_not_given_synthetic_name():
    r = _p.parse("INSERT INTO db.t SELECT id, upper(name) FROM db.s", "hive")
    _assert_clean(r)
    assert {(s, c, t) for s, c, t, _ in _all(r)} == {("db.s", "id", "id")}


def test_insert_column_list_still_names_expressions():
    r = _p.parse("INSERT INTO db.t (a, b) SELECT id, upper(name) FROM db.s", "hive")
    _assert_clean(r)
    assert {(s, c, t) for s, c, t, _ in _all(r)} == {("db.s", "id", "a"), ("db.s", "name", "b")}


def test_insert_column_list_after_star_is_not_positionally_mapped():
    r = _p.parse("INSERT INTO db.t (a, b, c) SELECT id, *, amt FROM db.s", "hive")
    _assert_clean(r)
    # id 는 위치 0 이라 a 로 확정, '*' 뒤의 amt 는 위치를 알 수 없어 버린다
    assert {(s, c, t) for s, c, t, _ in _all(r)} == {("db.s", "id", "a")}


def test_merge_constant_and_unnamed_insert_dropped():
    sql = (
        "MERGE INTO db.t t USING db.s s ON t.id = s.id "
        "WHEN MATCHED THEN UPDATE SET v = s.v, flag = 1 "
        "WHEN NOT MATCHED THEN INSERT VALUES (s.id, s.v)"
    )
    r = _p.parse(sql, "trino")
    _assert_clean(r)
    assert {(s, c, t) for s, c, t, _ in _all(r)} == {("db.s", "v", "v")}
