# SPDX-License-Identifier: Apache-2.0
"""컬럼 목록 없는 INSERT … SELECT 의 대상 컬럼 — 대상 스키마(위치) 기반 매핑 (25-extensions EXT-T23 결함 D4)."""

from argus_sql_parse import HiveLineageParser, drop_internal_tables, is_internal_table

SQL = ("INSERT INTO default.summary SELECT c.name, sum(o.amount) "
       "FROM default.orders o JOIN default.customers c ON o.customer_id = c.id GROUP BY c.name")


def _cols(result):
    return {(e.source.table, e.source.column, e.target.column, e.transform_type)
            for e in result.column_lineages if e.transform_type != "JOIN_KEY"}


def test_positional_mapping_with_target_schema():
    r = HiveLineageParser().parse(SQL, target_schema={"default.summary": ["customer_name", "total"]})
    assert _cols(r) == {
        ("default.customers", "name", "customer_name", "DIRECT"),
        ("default.orders", "amount", "total", "AGGREGATION"),
    }


def test_schema_key_matches_unqualified_target_and_case():
    sql = SQL.replace("INSERT INTO default.summary", "INSERT INTO Summary")
    r = HiveLineageParser().parse(sql, target_schema={"default.SUMMARY": ["customer_name", "total"]})
    assert {c[2] for c in _cols(r)} == {"customer_name", "total"}


def test_without_schema_keeps_name_inference():
    r = HiveLineageParser().parse(SQL)
    assert _cols(r) == {("default.customers", "name", "name", "DIRECT")}   # 비명시 식은 이름을 모름 → 제외


def test_explicit_column_list_wins_over_schema():
    sql = SQL.replace("default.summary SELECT", "default.summary (total_name, total) SELECT")
    r = HiveLineageParser().parse(sql, target_schema={"default.summary": ["x", "y"]})
    assert {c[2] for c in _cols(r)} == {"total_name", "total"}


def test_dynamic_partition_key_after_schema_columns():
    sql = ("INSERT INTO TABLE db.t PARTITION (dt) "
           "SELECT s.a, s.b, s.d FROM db.s s")
    r = HiveLineageParser().parse(sql, target_schema={"db.t": ["x", "y"]})   # 파티션 컬럼 제외 스키마
    assert {(c[1], c[2]) for c in _cols(r)} == {("a", "x"), ("b", "y"), ("d", "dt")}


def test_hive_dummy_table_is_internal():
    assert is_internal_table("_dummy_database._dummy_table")
    assert is_internal_table("`_DUMMY_DATABASE`.`_dummy_table`")
    assert not is_internal_table("default.orders")
    assert drop_internal_tables(["_dummy_database._dummy_table", "db.t", ""]) == ["db.t"]
    assert drop_internal_tables(None) == []
