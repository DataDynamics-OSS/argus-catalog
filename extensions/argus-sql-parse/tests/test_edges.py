# SPDX-License-Identifier: Apache-2.0
"""pick_edge — 컬럼 엔트리를 실제 소스 테이블의 엣지에 붙이는지."""

from argus_sql_parse import pick_edge

EDGES = [("db.a", "db.t"), ("db.b", "db.t")]


def test_column_goes_to_its_own_source_edge():
    assert pick_edge(EDGES, "db.a", "db.t") == 0
    assert pick_edge(EDGES, "db.b", "db.t") == 1  # 첫 엣지(A→T)로 몰리지 않음


def test_case_and_db_qualification_tolerated():
    assert pick_edge(EDGES, "DB.B", "db.T") == 1
    assert pick_edge(EDGES, "b", "t") == 1          # db 미지정, 유일 접미 일치
    assert pick_edge([("x.b", "db.t"), ("y.b", "db.t")], "b", "db.t") is None  # 애매


def test_unknown_or_ambiguous_source_is_dropped():
    assert pick_edge(EDGES, "", "db.t") is None      # 상수/미해결 + 엣지 여러 개
    assert pick_edge([("db.a", "db.t")], "", "db.t") == 0
    assert pick_edge(EDGES, "db.zzz", "db.t") is None


def test_join_key_entry_target_is_not_a_target_edge():
    # 조인키 엔트리(source=db.a, '타깃'=db.b)는 어떤 write 엣지에도 속하지 않는다
    assert pick_edge(EDGES, "db.a", "db.b") is None


def test_empty_target_with_single_target():
    assert pick_edge(EDGES, "db.b", "") == 1
    assert pick_edge([("db.a", "db.t1"), ("db.a", "db.t2")], "db.a", "") is None
