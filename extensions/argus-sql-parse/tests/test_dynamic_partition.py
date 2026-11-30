# SPDX-License-Identifier: Apache-2.0
"""동적 파티션 INSERT 의 컬럼 매핑(4차 리뷰 Low).

``INSERT ... PARTITION (dt) SELECT ...`` 에서 SELECT 의 마지막 식들은 동적 파티션 키로 들어간다 —
SELECT 별칭/컬럼명(d, day)이 아니라 파티션 키(dt)가 타깃 컬럼이다.
- 명시 컬럼 목록이 있으면 그 뒤에 동적 키를 선언 순서대로 이어 붙인다.
- 컬럼 목록이 없으면 마지막 n 개 식 → n 개 동적 키.
- 값이 있는 정적 키(``y='2024'``)는 SELECT 식을 소비하지 않으므로 매핑하지 않는다.
"""

import pytest

from argus_sql_parse import HiveLineageParser

_p = HiveLineageParser()


def _map(sql, dialect):
    r = _p.parse(sql, dialect)
    return {(e.source.table, e.source.column, e.target.column) for e in r.column_lineages}


@pytest.mark.parametrize("dialect,sql,expected", [
    # 리뷰 재현 1 — impala, 명시 컬럼 목록 + 동적 키
    ("impala", "INSERT INTO db.t (c1) PARTITION (dt) SELECT a, to_date(ts) AS d FROM db.s",
     {("db.s", "a", "c1"), ("db.s", "ts", "dt")}),
    # 리뷰 재현 2 — hive, PARTITION 뒤 컬럼 목록
    ("hive", "INSERT INTO db.t PARTITION (dt) (c1) SELECT a, s.day FROM db.s s",
     {("db.s", "a", "c1"), ("db.s", "day", "dt")}),
    # 컬럼 목록 없음 — 마지막 식이 동적 키
    ("hive", "INSERT INTO TABLE db.t PARTITION (dt) SELECT a, s.day FROM db.s s",
     {("db.s", "a", "a"), ("db.s", "day", "dt")}),
    # 정적 + 동적 혼합 — 정적 키는 식을 소비하지 않음
    ("hive", "INSERT OVERWRITE TABLE db.t PARTITION (y='2024', m) SELECT a, b, s.mm FROM db.s s",
     {("db.s", "a", "a"), ("db.s", "b", "b"), ("db.s", "mm", "m")}),
    ("impala", "INSERT INTO db.t PARTITION (y=2024, m) SELECT a, b, mm FROM db.s",
     {("db.s", "a", "a"), ("db.s", "b", "b"), ("db.s", "mm", "m")}),
    # 여러 동적 키 — 선언 순서대로 마지막 n 개
    ("hive", "INSERT OVERWRITE TABLE db.t PARTITION (y, m) SELECT a, b AS bb, s.yy, s.mm FROM db.s s",
     {("db.s", "a", "a"), ("db.s", "b", "bb"), ("db.s", "yy", "y"), ("db.s", "mm", "m")}),
    # 정적 키만 — 명시 목록 그대로
    ("hive", "INSERT INTO db.t PARTITION (y='2024') (c1, c2) SELECT a, b FROM db.s",
     {("db.s", "a", "c1"), ("db.s", "b", "c2")}),
    # 앞의 * 는 끝에서의 위치에 영향 없음
    ("hive", "INSERT OVERWRITE TABLE db.t PARTITION (dt) SELECT s.*, x AS dd FROM db.s s",
     {("db.s", "x", "dt")}),
    # 집합연산 — 각 가지의 마지막 식이 동적 키
    ("hive", "INSERT OVERWRITE TABLE db.t PARTITION (dt) SELECT a, b FROM db.s UNION ALL SELECT c, d FROM db.u",
     {("db.s", "a", "a"), ("db.s", "b", "dt"), ("db.u", "c", "a"), ("db.u", "d", "dt")}),
])
def test_dynamic_partition_keys_map_last_select_exprs(dialect, sql, expected):
    assert _map(sql, dialect) == expected


def test_star_after_expression_makes_dynamic_position_unknown():
    # x 뒤에 * 가 있으면 x 가 끝에서 몇 번째인지 모른다 → 동적 키로 매핑하지 않는다
    m = _map("INSERT OVERWRITE TABLE db.t PARTITION (dt) SELECT x AS xx, s.* FROM db.s s", "hive")
    assert not any(t == "dt" for _, _, t in m)


def test_no_partition_clause_unchanged():
    assert _map("INSERT INTO db.t (c1, c2) SELECT a, b FROM db.s", "hive") == {
        ("db.s", "a", "c1"), ("db.s", "b", "c2")}
