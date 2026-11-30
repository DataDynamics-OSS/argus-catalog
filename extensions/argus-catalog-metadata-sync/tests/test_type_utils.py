# SPDX-License-Identifier: Apache-2.0
"""복합타입 split 헬퍼 공용화 + 어댑터 타입 매핑 회귀 테스트.

pytest 없이도 ``python tests/test_type_utils.py`` 로 직접 실행 가능.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sync.core.type_utils import split_top_level, split_top_level_all  # noqa: E402


def test_split_basic():
    assert split_top_level("a,b", ",") == ("a", "b")
    assert split_top_level("a", ",") == ("a", "")
    assert split_top_level_all("a,b,c", ",") == ["a", "b", "c"]
    assert split_top_level_all("", ",") == [""]


def test_split_nested_angle():
    assert split_top_level("string,map<int,string>", ",") == ("string", "map<int,string>")
    assert split_top_level_all("a:int,b:map<int,string>,c:string", ",") == [
        "a:int", "b:map<int,string>", "c:string",
    ]


def test_split_nested_paren_fix():
    # 과거 hive 의 split 은 소괄호를 세지 않아 decimal(10,2) 내부 콤마에서 잘못 분리됐다.
    # 공용 구현은 () 와 <> 를 모두 카운트하므로 올바르게 유지된다.
    assert split_top_level_all("a:decimal(10,2),b:int", ",") == ["a:decimal(10,2)", "b:int"]
    assert split_top_level("decimal(10,2),int", ",") == ("decimal(10,2)", "int")
    assert split_top_level_all("map<int,decimal(10,2)>,string", ",") == [
        "map<int,decimal(10,2)>", "string",
    ]


def _bare(cls):
    """__init__ 사이드이펙트 없이 메서드만 호출하기 위한 인스턴스."""
    return cls.__new__(cls)


def test_hive_map():
    from sync.datasources.hive.sync import HiveMetastoreSync
    m = _bare(HiveMetastoreSync)._map_hive_type
    assert m("array<string>") == "ARRAY<STRING>"
    assert m("map<string,int>") == "MAP<STRING,INT>"
    assert m("struct<name:string,age:int>") == "STRUCT<name:STRING,age:INT>"
    assert m("uniontype<int,string>") == "UNIONTYPE<INT,STRING>"
    assert m("decimal(10,2)") == "DECIMAL"
    # 회귀(버그 수정): struct 안의 파라미터 타입
    assert m("struct<amount:decimal(10,2),qty:int>") == "STRUCT<amount:DECIMAL,qty:INT>"
    assert m("array<struct<a:decimal(18,4),b:string>>") == "ARRAY<STRUCT<a:DECIMAL,b:STRING>>"


def test_trino_map():
    from sync.datasources.trino.sync import TrinoMetadataSync
    m = _bare(TrinoMetadataSync)._map_trino_type
    assert m("array(varchar)") == "ARRAY<VARCHAR>"
    assert m("map(varchar,bigint)") == "MAP<VARCHAR,BIGINT>"
    assert m("row(a varchar, b integer)") == "STRUCT<a:VARCHAR,b:INT>"
    # 파라미터 타입이 섞인 row
    assert m("row(amount decimal(10,2), name varchar)") == "STRUCT<amount:DECIMAL,name:VARCHAR>"


def test_starrocks_map():
    from sync.datasources.starrocks.sync import StarrocksMetadataSync
    m = _bare(StarrocksMetadataSync)._map_sr_type
    assert m("array", "array<varchar(65533)>") == "ARRAY<VARCHAR>"
    assert m("map", "map<varchar,int>") == "MAP<VARCHAR,INT>"
    assert m("struct", "struct<a int, b varchar>") == "STRUCT<a:INT,b:VARCHAR>"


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
