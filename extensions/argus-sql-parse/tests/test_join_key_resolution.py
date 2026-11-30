# SPDX-License-Identifier: Apache-2.0
"""JOIN 키 해소 회귀 테스트 — scope/qualify 기반 통합 검증.

dialect별 복잡 쿼리(CTE/서브쿼리/윈도우/방언 고유 구문)에서 JOIN 키쌍이
**물리 테이블** 기준으로 정확히 추출되는지 고정한다. 과거 평면 alias_map 의
약점(CTE/서브쿼리 별칭 미해소, 상관 서브쿼리 오탐)이 재발하지 않도록 가드한다.

각 케이스: (platform, sql, expected_pairs)
  expected_pairs = {frozenset({(table, col), (table, col)}), ...}  — 무방향.
"""

from __future__ import annotations

import pytest

from argus_sql_parse import extract_join_key_pairs


def _norm(pairs):
    """추출된 dict 리스트 → 무방향 비교용 집합."""
    out = set()
    for p in pairs:
        a = (p["a_table"].lower(), p["a_col"].lower())
        b = (p["b_table"].lower(), p["b_col"].lower())
        out.add(frozenset({a, b}))
    return out


def _expect(*tuples):
    """(at, ac, bt, bc) 들 → 무방향 비교용 집합."""
    out = set()
    for at, ac, bt, bc in tuples:
        out.add(frozenset({(at.lower(), ac.lower()), (bt.lower(), bc.lower())}))
    return out


# ---------------------------------------------------------------------------
# CTE / 서브쿼리 별칭 → 물리 테이블 해소 (핵심 개선)
# ---------------------------------------------------------------------------

CTE_SUBQUERY_CASES = [
    pytest.param(
        "trino",
        """
        WITH recent AS (
          SELECT o.user_id, o.order_id,
                 ROW_NUMBER() OVER (PARTITION BY o.user_id ORDER BY o.created_at DESC) rn
          FROM sales.orders o
        )
        SELECT u.user_id, r.order_id
        FROM dim.users u
        JOIN recent r ON u.user_id = r.user_id
        JOIN (SELECT user_id FROM sales.payments) p ON p.user_id = u.user_id
        WHERE r.rn = 1
        """,
        _expect(
            ("dim.users", "user_id", "sales.orders", "user_id"),   # recent CTE → sales.orders
            ("sales.payments", "user_id", "dim.users", "user_id"),  # 서브쿼리 p → sales.payments
        ),
        id="trino-cte-and-subquery-resolve-to-base",
    ),
    pytest.param(
        "hive",
        """
        CREATE TABLE mart.summary AS
        SELECT a.id, b.name, c.total
        FROM db.a a
        JOIN db.b b ON a.b_id = b.id
        JOIN (SELECT a_id, SUM(v) total FROM db.vals GROUP BY a_id) c ON c.a_id = a.id
        """,
        _expect(
            ("db.a", "b_id", "db.b", "id"),
            ("db.a", "id", "db.vals", "a_id"),   # 서브쿼리 c → db.vals
        ),
        id="hive-ctas-subquery-resolve-to-base",
    ),
    pytest.param(
        "impala",
        """
        WITH agg AS (SELECT user_id, SUM(amt) s FROM fact.tx GROUP BY user_id)
        UPSERT INTO mart.user_tx
        SELECT u.user_id, a.s
        FROM dim.users u
        JOIN [SHUFFLE] agg a ON a.user_id = u.user_id
        """,
        _expect(("dim.users", "user_id", "fact.tx", "user_id")),  # CTE agg → fact.tx
        id="impala-upsert-cte-resolve-to-base",
    ),
    pytest.param(
        "starrocks",
        """
        INSERT INTO mart.top_users
        SELECT t.user_id, t.rnk
        FROM (
           SELECT u.user_id, RANK() OVER (ORDER BY SUM(o.amount) DESC) rnk
           FROM dim.users u
           JOIN [broadcast] sales.orders o ON o.user_id = u.user_id
           GROUP BY u.user_id
        ) t
        WHERE t.rnk <= 100
        """,
        _expect(("dim.users", "user_id", "sales.orders", "user_id")),
        id="starrocks-nested-subquery-window",
    ),
]


@pytest.mark.parametrize("platform,sql,expected", CTE_SUBQUERY_CASES)
def test_cte_subquery_resolves_to_physical_table(platform, sql, expected):
    assert _norm(extract_join_key_pairs(sql, platform)) == expected


# ---------------------------------------------------------------------------
# 방언 고유 구문 위에서의 직접 조인
# ---------------------------------------------------------------------------

DIALECT_SYNTAX_CASES = [
    pytest.param(
        "impala",
        """
        SELECT STRAIGHT_JOIN o.order_id, u.name
        FROM sales.orders o
        JOIN /* +BROADCAST */ dim.users u ON o.user_id = u.user_id
        WHERE o.amount > (SELECT AVG(amount) FROM sales.orders)
        """,
        _expect(("sales.orders", "user_id", "dim.users", "user_id")),
        id="impala-straight-join-broadcast-hint",
    ),
    pytest.param(
        "starrocks",
        """
        SELECT a.emp_id, b.emp_id AS mgr
        FROM hr.employees a, hr.employees b
        WHERE a.manager_id = b.emp_id
        """,
        _expect(("hr.employees", "manager_id", "hr.employees", "emp_id")),
        id="starrocks-self-join-implicit",
    ),
]


@pytest.mark.parametrize("platform,sql,expected", DIALECT_SYNTAX_CASES)
def test_dialect_specific_syntax(platform, sql, expected):
    assert _norm(extract_join_key_pairs(sql, platform)) == expected


# ---------------------------------------------------------------------------
# 암묵 조인 (WHERE 등치)
# ---------------------------------------------------------------------------

def test_implicit_join_in_where_with_subquery():
    sql = """
    INSERT INTO mart.user_revenue
    SELECT x.user_id, x.total
    FROM (
       SELECT s.user_id, SUM(s.amt) total
       FROM fact.sales s, dim.users u
       WHERE s.user_id = u.user_id AND u.active = true
       GROUP BY s.user_id
    ) x
    """
    pairs = extract_join_key_pairs(sql, "trino")
    assert _norm(pairs) == _expect(("fact.sales", "user_id", "dim.users", "user_id"))
    assert all(p["kind"] == "implicit" for p in pairs)


# ---------------------------------------------------------------------------
# 오탐 방지 — 상관 서브쿼리 조건은 조인키가 아니다
# ---------------------------------------------------------------------------

def test_correlated_subquery_is_not_a_join_key():
    """상관 서브쿼리의 ``a.region = c.region`` 은 필터(상관 조건)지 조인키가 아니다.

    평면 휴리스틱은 서로 다른 별칭이라 오탐했지만, scope 해소는 외부 별칭 ``c`` 가
    서브쿼리 스코프 소스가 아님을 알아 제외한다.
    """
    sql = """
    SELECT c.cust_id, c.region
    FROM core.customers c
    WHERE c.balance > (
       SELECT AVG(a.balance) FROM core.accounts a WHERE a.region = c.region
    )
    """
    assert extract_join_key_pairs(sql, "trino") == []


# ---------------------------------------------------------------------------
# 비-lineage 문 / 빈 입력 / 견고성
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "COMPUTE STATS sales.orders",
    "INVALIDATE METADATA db.t",
    "REFRESH db.t",
])
def test_non_lineage_statements_yield_no_pairs(sql):
    assert extract_join_key_pairs(sql, "impala") == []


@pytest.mark.parametrize("sql", [None, "", "   "])
def test_empty_input(sql):
    assert extract_join_key_pairs(sql, "hive") == []


def test_malformed_query_does_not_raise():
    """qualify 가 실패하는(미해결 컬럼) 쿼리도 예외 없이 평면 폴백으로 처리된다."""
    sql = """
    WITH base AS (SELECT l.order_id, l.product_id FROM logs.line_items l),
         prod AS (SELECT p.product_id FROM dim.products p)
    SELECT b.order_id, t.tag
    FROM base b JOIN prod pr ON b.product_id = pr.product_id
    LATERAL VIEW explode(b.tags) t AS tag
    """
    # b.tags 가 base CTE 에 없어 qualify 실패 → 평면 폴백. 크래시만 안 나면 통과.
    result = extract_join_key_pairs(sql, "hive")
    assert isinstance(result, list)


def test_traverse_scope_failure_falls_back_to_flat(monkeypatch):
    """C61: qualify 는 됐는데 scope 구성(traverse_scope)이 실패해도 예외 없이 평면 해소로 폴백."""
    import sqlglot

    from argus_sql_parse import resolve

    def _boom(_q):
        raise RuntimeError("scope build failed")

    monkeypatch.setattr(resolve, "traverse_scope", _boom)
    sql = "SELECT a.x FROM db.a a JOIN db.b b ON a.k = b.k"
    assert resolve.resolve_join_keys(sqlglot.parse_one(sql, read="hive"), "hive") is None
    assert _norm(extract_join_key_pairs(sql, "hive")) == _expect(("db.a", "k", "db.b", "k"))
