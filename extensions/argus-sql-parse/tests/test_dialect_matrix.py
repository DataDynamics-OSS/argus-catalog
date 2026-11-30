# SPDX-License-Identifier: Apache-2.0
"""dialect × SQL패턴 매트릭스 회귀 테스트.

포터블한 SQL 패턴을 4개 dialect(trino/hive/impala/starrocks)에 교차 적용해
JOIN 키 추출이 dialect 무관하게 일관·정확한지 고정한다. dialect 고유 구문
(impala STRAIGHT_JOIN/힌트/UPSERT, starrocks 브라켓 힌트 등)은 별도 검증한다.

정답(expected)은 손추측이 아니라 _matrix_probe / _dialect_probe 로 실측·의미검증한 값이다.
"""

from __future__ import annotations

import pytest

from argus_sql_parse import extract_join_key_pairs

ALL_DIALECTS = ["trino", "hive", "impala", "starrocks"]


def _norm(pairs):
    out = set()
    for p in pairs:
        a = (p["a_table"].lower(), p["a_col"].lower())
        b = (p["b_table"].lower(), p["b_col"].lower())
        out.add(frozenset({a, b}))
    return out


def _expect(*tuples):
    out = set()
    for at, ac, bt, bc in tuples:
        out.add(frozenset({(at.lower(), ac.lower()), (bt.lower(), bc.lower())}))
    return out


# ===========================================================================
# 포터블 패턴 — 모든 dialect 에서 동일 결과를 기대한다.
# (id, sql, expected_pairs)
# ===========================================================================

PORTABLE_PATTERNS = [
    ("2tbl-inner",
     "SELECT a.id FROM db.a a JOIN db.b b ON a.id = b.a_id",
     _expect(("db.a", "id", "db.b", "a_id"))),

    ("3tbl-chain",
     "SELECT * FROM db.a a JOIN db.b b ON a.id=b.a_id JOIN db.c c ON b.id=c.b_id",
     _expect(("db.a", "id", "db.b", "a_id"), ("db.b", "id", "db.c", "b_id"))),

    ("composite-key",
     "SELECT * FROM db.a a JOIN db.b b ON a.x=b.x AND a.y=b.y",
     _expect(("db.a", "x", "db.b", "x"), ("db.a", "y", "db.b", "y"))),

    ("left-join",
     "SELECT * FROM db.a a LEFT JOIN db.b b ON a.id=b.a_id",
     _expect(("db.a", "id", "db.b", "a_id"))),

    ("full-outer-join",
     "SELECT * FROM db.a a FULL OUTER JOIN db.b b ON a.id=b.a_id",
     _expect(("db.a", "id", "db.b", "a_id"))),

    ("implicit-comma",
     "SELECT * FROM db.a a, db.b b WHERE a.id=b.a_id",
     _expect(("db.a", "id", "db.b", "a_id"))),

    ("mixed-explicit-implicit",
     "SELECT * FROM db.a a JOIN db.b b ON a.id=b.a_id, db.c c WHERE a.cid=c.id",
     _expect(("db.a", "id", "db.b", "a_id"), ("db.a", "cid", "db.c", "id"))),

    ("cte-single",
     "WITH t AS (SELECT id, v FROM db.base) SELECT * FROM db.a a JOIN t ON a.id=t.id",
     _expect(("db.a", "id", "db.base", "id"))),

    ("cte-chain",
     "WITH t1 AS (SELECT id FROM db.base), t2 AS (SELECT id FROM t1) "
     "SELECT * FROM db.a a JOIN t2 ON a.id=t2.id",
     _expect(("db.a", "id", "db.base", "id"))),

    ("subquery-in-from",
     "SELECT * FROM db.a a JOIN (SELECT uid FROM db.events) e ON a.id=e.uid",
     _expect(("db.a", "id", "db.events", "uid"))),

    ("nested-subquery-2lvl",
     "SELECT * FROM db.a a JOIN "
     "(SELECT uid FROM (SELECT uid FROM db.raw) inner_q) e ON a.id=e.uid",
     _expect(("db.a", "id", "db.raw", "uid"))),

    ("self-join",
     "SELECT * FROM hr.emp a JOIN hr.emp b ON a.mgr_id=b.id",
     _expect(("hr.emp", "mgr_id", "hr.emp", "id"))),

    ("insert-select-join",
     "INSERT INTO mart.t SELECT a.id FROM db.a a JOIN db.b b ON a.id=b.a_id",
     _expect(("db.a", "id", "db.b", "a_id"))),

    ("ctas-join",
     "CREATE TABLE mart.t AS SELECT a.id FROM db.a a JOIN db.b b ON a.id=b.a_id",
     _expect(("db.a", "id", "db.b", "a_id"))),

    ("window-no-false-key",
     "SELECT a.id, ROW_NUMBER() OVER (PARTITION BY a.grp ORDER BY a.ts) rn "
     "FROM db.a a JOIN db.b b ON a.id=b.a_id",
     _expect(("db.a", "id", "db.b", "a_id"))),

    ("union-all",
     "SELECT a.id FROM db.a a JOIN db.b b ON a.id=b.a_id "
     "UNION ALL SELECT c.id FROM db.c c JOIN db.d d ON c.id=d.c_id",
     _expect(("db.a", "id", "db.b", "a_id"), ("db.c", "id", "db.d", "c_id"))),

    ("group-by-having",
     "SELECT a.id, COUNT(*) FROM db.a a JOIN db.b b ON a.id=b.a_id "
     "GROUP BY a.id HAVING COUNT(*) > 5",
     _expect(("db.a", "id", "db.b", "a_id"))),

    ("filter-literal-ignored",
     "SELECT * FROM db.a a JOIN db.b b ON a.id=b.a_id WHERE a.status='X'",
     _expect(("db.a", "id", "db.b", "a_id"))),

    ("three-way-implicit",
     "SELECT * FROM db.a a, db.b b, db.c c WHERE a.id=b.a_id AND b.id=c.b_id",
     _expect(("db.a", "id", "db.b", "a_id"), ("db.b", "id", "db.c", "b_id"))),

    ("correlated-not-joinkey",
     "SELECT c.id FROM db.cust c WHERE c.bal > "
     "(SELECT AVG(a.bal) FROM db.acct a WHERE a.region=c.region)",
     set()),
]

# dialect × pattern 곱 → 파라미터 평탄화
_MATRIX = [
    pytest.param(dialect, sql, expected, id=f"{pid}__{dialect}")
    for pid, sql, expected in PORTABLE_PATTERNS
    for dialect in ALL_DIALECTS
]


@pytest.mark.parametrize("dialect,sql,expected", _MATRIX)
def test_portable_pattern(dialect, sql, expected):
    assert _norm(extract_join_key_pairs(sql, dialect)) == expected


@pytest.mark.parametrize("pid,sql,expected", [pytest.param(p[0], p[1], p[2], id=p[0])
                                              for p in PORTABLE_PATTERNS])
def test_portable_pattern_is_dialect_consistent(pid, sql, expected):
    """동일 포터블 쿼리는 4개 dialect 에서 같은 결과를 내야 한다."""
    results = {d: _norm(extract_join_key_pairs(sql, d)) for d in ALL_DIALECTS}
    assert len(set(map(frozenset, results.values()))) == 1, results


# ===========================================================================
# UNION 회귀 — 과거 최상위 SetOperation 을 통째로 skip 하던 버그 가드.
# ===========================================================================

def test_union_branches_both_extracted():
    sql = ("SELECT a.id FROM db.a a JOIN db.b b ON a.id=b.a_id "
           "UNION ALL SELECT c.id FROM db.c c JOIN db.d d ON c.id=d.c_id")
    assert _norm(extract_join_key_pairs(sql, "trino")) == _expect(
        ("db.a", "id", "db.b", "a_id"), ("db.c", "id", "db.d", "c_id"),
    )


@pytest.mark.parametrize("setop", ["UNION", "UNION ALL", "INTERSECT", "EXCEPT"])
def test_set_operations_not_skipped(setop):
    sql = (f"SELECT a.id FROM db.a a JOIN db.b b ON a.id=b.a_id "
           f"{setop} SELECT c.id FROM db.c c JOIN db.d d ON c.id=d.c_id")
    got = _norm(extract_join_key_pairs(sql, "trino"))
    assert _expect(("db.a", "id", "db.b", "a_id")) <= got


# ===========================================================================
# dialect 고유 구문
# ===========================================================================

class TestImpalaSpecific:
    def test_straight_join(self):
        sql = "SELECT STRAIGHT_JOIN a.id FROM db.a a JOIN db.b b ON a.id=b.a_id"
        assert _norm(extract_join_key_pairs(sql, "impala")) == \
            _expect(("db.a", "id", "db.b", "a_id"))

    def test_block_hint_broadcast(self):
        sql = "SELECT a.id FROM db.a a JOIN /* +BROADCAST */ db.b b ON a.id=b.a_id"
        assert _norm(extract_join_key_pairs(sql, "impala")) == \
            _expect(("db.a", "id", "db.b", "a_id"))

    def test_bracket_hint_shuffle(self):
        sql = "SELECT a.id FROM db.a a JOIN [SHUFFLE] db.b b ON a.id=b.a_id"
        assert _norm(extract_join_key_pairs(sql, "impala")) == \
            _expect(("db.a", "id", "db.b", "a_id"))

    def test_upsert_into(self):
        sql = "UPSERT INTO mart.t SELECT a.id FROM db.a a JOIN db.b b ON a.id=b.a_id"
        assert _norm(extract_join_key_pairs(sql, "impala")) == \
            _expect(("db.a", "id", "db.b", "a_id"))

    @pytest.mark.parametrize("sql", [
        "COMPUTE STATS db.a",
        "COMPUTE INCREMENTAL STATS db.a PARTITION (dt='2026-01-01')",
        "INVALIDATE METADATA db.a",
        "REFRESH db.a",
        "SHOW TABLES IN db",
        "DESCRIBE db.a",
    ])
    def test_non_lineage_statements_skipped(self, sql):
        assert extract_join_key_pairs(sql, "impala") == []


class TestStarrocksSpecific:
    @pytest.mark.parametrize("hint", ["[broadcast]", "[shuffle]", "[colocate]", "[bucket]"])
    def test_bracket_join_hints(self, hint):
        sql = f"SELECT a.id FROM db.a a JOIN {hint} db.b b ON a.id=b.a_id"
        assert _norm(extract_join_key_pairs(sql, "starrocks")) == \
            _expect(("db.a", "id", "db.b", "a_id"))


class TestTrinoSpecific:
    def test_unnest_array_not_false_join_key(self):
        """UNNEST 배열 전개는 조인키가 아니며, 실제 JOIN 만 잡는다."""
        sql = ("SELECT t.id, x FROM cat.t t CROSS JOIN UNNEST(t.arr) AS u(x) "
               "JOIN cat.dim d ON t.id = d.t_id")
        assert _norm(extract_join_key_pairs(sql, "trino")) == \
            _expect(("cat.t", "id", "cat.dim", "t_id"))

    def test_double_quoted_identifiers(self):
        sql = 'SELECT * FROM "db"."a" a JOIN "db"."b" b ON a.id = b.a_id'
        assert _norm(extract_join_key_pairs(sql, "trino")) == \
            _expect(("db.a", "id", "db.b", "a_id"))


class TestHiveSpecific:
    def test_lateral_view_explode_valid(self):
        sql = ("SELECT a.id, x FROM db.a a JOIN db.b b ON a.id=b.a_id "
               "LATERAL VIEW explode(a.arr) v AS x")
        assert _norm(extract_join_key_pairs(sql, "hive")) == \
            _expect(("db.a", "id", "db.b", "a_id"))

    def test_backtick_identifiers(self):
        sql = "SELECT * FROM `db`.`a` a JOIN `db`.`b` b ON a.id = b.a_id"
        assert _norm(extract_join_key_pairs(sql, "hive")) == \
            _expect(("db.a", "id", "db.b", "a_id"))

    def test_distribute_sort_by(self):
        sql = ("SELECT a.id FROM db.a a JOIN db.b b ON a.id=b.a_id "
               "DISTRIBUTE BY a.id SORT BY a.id")
        assert _norm(extract_join_key_pairs(sql, "hive")) == \
            _expect(("db.a", "id", "db.b", "a_id"))


# ===========================================================================
# 알려진 한계 — 함수로 감싼 조인키는 추출하지 않는다(plain column 만).
# 의미상 드물고 방어 가능. 동작이 바뀌면(개선되면) 이 테스트가 알려준다.
# ===========================================================================

@pytest.mark.parametrize("dialect", ALL_DIALECTS)
def test_known_limitation_function_wrapped_join_key(dialect):
    sql = "SELECT * FROM db.a a JOIN db.b b ON CAST(a.id AS VARCHAR) = b.a_id"
    assert extract_join_key_pairs(sql, dialect) == []
