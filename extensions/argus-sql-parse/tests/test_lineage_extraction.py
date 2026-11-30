# SPDX-License-Identifier: Apache-2.0
"""write-lineage 추출 회귀 — 소스/타깃 테이블, 컬럼 lineage.

- CTE 별칭은 소스 테이블이 아니다(유령 ``cte → target`` 엣지 금지), 컬럼은 물리 테이블로 해소
- MERGE: USING(테이블/서브쿼리) = 소스, MERGE INTO = 타깃, WHEN 절 컬럼 매핑
- UNION: 모든 가지의 컬럼을 매핑
- 조인키 테이블/컬럼 표기가 source_tables 와 같은 원본 대소문자
"""

import pytest

from argus_sql_parse import HiveLineageParser

_p = HiveLineageParser()


def _cols(result):
    """데이터흐름 컬럼 lineage 만 {(src_table, src_col, tgt_col)}."""
    return {
        (e.source.table, e.source.column, e.target.column)
        for e in result.column_lineages
        if e.transform_type not in ("JOIN_KEY", "IMPLICIT_JOIN")
    }


@pytest.mark.parametrize("dialect,sql", [
    ("hive", "WITH c AS (SELECT id, amt FROM db.src) INSERT INTO db.tgt SELECT c.id, c.amt FROM c"),
    ("hive", "INSERT INTO db.tgt WITH c AS (SELECT id, amt FROM db.src) SELECT id, amt FROM c"),
    ("trino", "INSERT INTO db.tgt WITH c AS (SELECT s.id, s.amt FROM db.src s) SELECT c.id, c.amt FROM c"),
    ("impala", "WITH c AS (SELECT id, amt FROM db.src) INSERT INTO db.tgt SELECT c.id, c.amt FROM c"),
])
def test_cte_alias_not_a_source_table(dialect, sql):
    r = _p.parse(sql, dialect)
    assert r.target_tables == ["db.tgt"]
    assert r.source_tables == ["db.src"]  # 'c' 없음
    assert _cols(r) == {("db.src", "id", "id"), ("db.src", "amt", "amt")}


def test_cte_expression_and_join_resolve_to_physical_tables():
    sql = (
        "WITH agg AS (SELECT user_id, SUM(amt) AS total FROM fact.tx GROUP BY user_id) "
        "INSERT INTO mart.user_total "
        "SELECT u.name, agg.total FROM dim.users u JOIN agg ON u.id = agg.user_id"
    )
    r = _p.parse(sql, "hive")
    assert set(r.source_tables) == {"fact.tx", "dim.users"}
    assert _cols(r) == {("dim.users", "name", "name"), ("fact.tx", "amt", "total")}


def test_merge_using_table():
    sql = (
        "MERGE INTO db.t tt USING db.s s ON tt.id = s.id "
        "WHEN MATCHED THEN UPDATE SET v = tt.v + s.v "
        "WHEN NOT MATCHED THEN INSERT (id, v) VALUES (s.id, s.v)"
    )
    for dialect in ("trino", "hive"):
        r = _p.parse(sql, dialect)
        assert r.target_tables == ["db.t"]
        assert r.source_tables == ["db.s"]
        # 타깃 자기참조(tt.v)는 lineage 아님
        assert _cols(r) == {("db.s", "v", "v"), ("db.s", "id", "id")}


def test_merge_using_subquery_resolves_through():
    sql = (
        "MERGE INTO db.t tt USING (SELECT a.id, b.v FROM db.a a JOIN db.b b ON a.id = b.id) s "
        "ON tt.id = s.id WHEN MATCHED THEN UPDATE SET v = s.v"
    )
    r = _p.parse(sql, "trino")
    assert r.target_tables == ["db.t"]
    assert set(r.source_tables) == {"db.a", "db.b"}
    assert _cols(r) == {("db.b", "v", "v")}


def test_union_maps_all_branches():
    r = _p.parse("INSERT INTO db.t SELECT a.x FROM db.a a UNION ALL SELECT b.y FROM db.b b", "hive")
    assert _cols(r) == {("db.a", "x", "x"), ("db.b", "y", "x")}


def test_join_key_case_matches_source_tables():
    r = _p.parse("INSERT INTO db.T SELECT A.id, B.Name FROM db.A A JOIN db.B B ON A.Id = B.A_Id", "hive")
    assert r.source_tables == ["db.A", "db.B"]
    keys = [e for e in r.column_lineages if e.transform_type == "JOIN_KEY"]
    assert len(keys) == 1
    assert {keys[0].source.table, keys[0].target.table} == {"db.A", "db.B"}
    # 컬럼은 대소문자 무관 동일 이름(id/Id)이 섞이면 첫 표기로 복원 — 소문자화되지는 않는다.
    assert "A_Id" in {keys[0].source.column, keys[0].target.column}
    assert ("db.B", "Name", "Name") in _cols(r)


@pytest.mark.parametrize("sql", [
    "INSERT OVERWRITE DIRECTORY '/tmp/x' SELECT a FROM db.src",
    "INSERT OVERWRITE LOCAL DIRECTORY '/tmp/x' ROW FORMAT DELIMITED FIELDS TERMINATED BY ',' "
    "SELECT a FROM db.src",
    "INSERT OVERWRITE DIRECTORY '/tmp/x' SELECT s.a FROM db.src s JOIN db.o o ON s.k = o.k",
])
def test_insert_directory_has_no_target(sql):
    # 디렉터리 출력 — 소스(db.src)를 타깃으로 오인하지 않는다(쓰기 대상 테이블 없음)
    r = _p.parse(sql, "hive")
    assert r.target_tables == []
    assert "db.src" in r.source_tables


@pytest.mark.parametrize("sql", [
    "INSERT INTO db.tgt (x, y) SELECT a, b FROM db.src",
    "INSERT INTO TABLE db.tgt PARTITION (dt='1') (x, y) SELECT a, b FROM db.src",
])
def test_insert_target_with_column_list(sql):
    r = _p.parse(sql, "hive")
    assert r.target_tables == ["db.tgt"]
    assert _cols(r) == {("db.src", "a", "x"), ("db.src", "b", "y")}


@pytest.mark.parametrize("sql", [
    "INSERT INTO db.tgt (x, y) PARTITION (dt='1') SELECT a, b FROM db.src",
    "INSERT OVERWRITE TABLE db.tgt (x, y) PARTITION (dt) SELECT a, b, dt FROM db.src",
])
def test_impala_column_list_before_partition(sql):
    # Impala 순서(컬럼목록 → PARTITION)도 파싱돼 lineage 가 나온다(전처리에서 Hive 순서로 재배열)
    r = _p.parse(sql, "impala")
    assert r.target_tables == ["db.tgt"]
    assert r.source_tables == ["db.src"]
    assert {("db.src", "a", "x"), ("db.src", "b", "y")} <= _cols(r)


def test_plain_join_insert_attributes_columns_per_table():
    r = _p.parse("INSERT INTO db.t SELECT a.id, b.v FROM db.a a JOIN db.b b ON a.id = b.id", "hive")
    assert _cols(r) == {("db.a", "id", "id"), ("db.b", "v", "v")}


@pytest.mark.parametrize("dialect", ["hive", "trino", "impala"])
@pytest.mark.parametrize("sql", [
    "INSERT INTO db.t SELECT x FROM db.a WHERE k IN (SELECT k FROM db.filt)",
    "INSERT INTO db.t SELECT x FROM db.a WHERE EXISTS (SELECT 1 FROM db.filt f WHERE f.k = k)",
])
def test_flat_fallback_attributes_unqualified_to_sole_from_table(dialect, sql):
    # qualify 실패(평면 폴백) + WHERE 서브쿼리로 소스가 둘 → 한정자 없는 x 는 SELECT 자신의 유일
    # FROM 테이블로 귀속돼야 한다(table="" 이면 pick_edge 가 엣지 2개라 버려 컬럼 lineage 유실).
    r = _p.parse(sql, dialect)
    assert set(r.source_tables) == {"db.a", "db.filt"}
    assert _cols(r) == {("db.a", "x", "x")}


@pytest.mark.parametrize("sql", [
    # JOIN 이 있으면 한정자 없는 컬럼의 출처가 모호 — 임의 귀속하지 않는다
    "INSERT INTO db.t SELECT x FROM db.a JOIN db.b ON a.id = b.id WHERE k IN (SELECT k FROM db.f)",
    # FROM 이 CTE 면 물리 테이블이 아니므로 귀속하지 않는다
    "WITH c AS (SELECT * FROM db.a) INSERT INTO db.t SELECT x FROM c WHERE k IN (SELECT k FROM db.f)",
])
def test_flat_fallback_does_not_guess_when_ambiguous(sql):
    r = _p.parse(sql, "hive")
    assert ("", "x", "x") in _cols(r)


def test_flat_fallback_scalar_subquery_columns_not_attributed_to_outer_from():
    r = _p.parse("INSERT INTO db.t SELECT x, (SELECT max(v) FROM db.c) AS m FROM db.a "
                 "WHERE k IN (SELECT k FROM db.f)", "hive")
    cols = _cols(r)
    assert ("db.a", "x", "x") in cols
    assert ("db.a", "v", "m") not in cols
