# SPDX-License-Identifier: Apache-2.0
"""group_fk_entries 공용 헬퍼 회귀 테스트.

pytest 없이 ``python tests/test_fk_utils.py`` 로 직접 실행 가능.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sync.core.base import group_fk_entries  # noqa: E402


def test_single_fk():
    rows = [("fk1", "db.ref", "col_a", "ref_a")]
    out = group_fk_entries(rows, lambda qn: f"urn:{qn}")
    assert out == [{
        "source_urn": "urn:db.ref",
        "columns": [{"local": "col_a", "referenced": "ref_a"}],
        "description": "FK fk1",
    }]


def test_composite_fk():
    # 동일 constraint 의 여러 컬럼 → 한 엔트리에 columns N>1
    rows = [("fk1", "db.ref", "a1", "b1"), ("fk1", "db.ref", "a2", "b2")]
    out = group_fk_entries(rows, lambda qn: f"urn:{qn}")
    assert len(out) == 1
    assert out[0]["columns"] == [
        {"local": "a1", "referenced": "b1"},
        {"local": "a2", "referenced": "b2"},
    ]


def test_multiple_constraints():
    rows = [("fk1", "db.x", "a", "b"), ("fk2", "db.y", "c", "d")]
    out = group_fk_entries(rows, lambda qn: qn)
    assert len(out) == 2
    assert {e["description"] for e in out} == {"FK fk1", "FK fk2"}
    assert {e["source_urn"] for e in out} == {"db.x", "db.y"}


def test_empty():
    assert group_fk_entries([], lambda qn: qn) == []


def test_same_parent_constraints_merged():
    # sakila film.language_id·film.original_language_id → language: 엔트리를 나누면 카탈로그
    # lineage UNIQUE(source, target, relation_type, lineage_source) 로 409 → 부모 단위로 합친다.
    rows = [("fk_film_language", "sakila.language", "language_id", "language_id"),
            ("fk_film_language_original", "sakila.language", "original_language_id", "language_id")]
    out = group_fk_entries(rows, lambda qn: qn)
    assert out == [{
        "source_urn": "sakila.language",
        "columns": [{"local": "language_id", "referenced": "language_id"},
                    {"local": "original_language_id", "referenced": "language_id"}],
        "description": "FK fk_film_language, fk_film_language_original",
    }]


def test_duplicate_constraint_column_pair_deduped():
    # 같은 컬럼 쌍의 중복 제약(PG 는 허용) — column mapping UNIQUE 충돌 방지
    rows = [("fk_a", "db.p", "pid", "id"), ("fk_a_dup", "db.p", "pid", "id")]
    out = group_fk_entries(rows, lambda qn: qn)
    assert out[0]["columns"] == [{"local": "pid", "referenced": "id"}]
    assert out[0]["description"] == "FK fk_a, fk_a_dup"


def test_fk_lineage_registered_after_all_tables():
    # 테이블마다 즉시 등록하면 이름순으로 뒤에 생성되는 부모가 없어 첫 sync 에서 빠진다 → 실행 끝에 일괄 등록.
    from sync.core.base import BaseDatasourceSync

    class Client:
        def __init__(self):
            self.calls = []

        def replace_fk_lineage(self, dataset_id, entries):
            if dataset_id == 2:
                raise RuntimeError("409 Conflict")
            self.calls.append((dataset_id, entries))

    class S(BaseDatasourceSync):
        datasource_name = "x"
        connect = disconnect = discover = sync = lambda self: None

    client = Client()
    s = S(client)
    s._queue_fk_lineage(1, "db.order_items", [{"source_urn": "u:orders"}])
    s._queue_fk_lineage(2, "db.bad", [{"source_urn": "u:x"}])
    s._queue_fk_lineage(3, "db.orders", [])
    assert client.calls == []           # 큐에만 쌓임
    s._flush_fk_lineage()               # 한 건 실패해도 나머지는 등록
    assert client.calls == [(1, [{"source_urn": "u:orders"}]), (3, [])]
    s._flush_fk_lineage()               # 비워짐 — 중복 등록 없음
    assert len(client.calls) == 2


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"  FAIL {fn.__name__}: {e!r}")
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
