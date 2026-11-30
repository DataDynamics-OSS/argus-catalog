# SPDX-License-Identifier: Apache-2.0
"""Oracle 컬럼 타입 정규화(4차 리뷰 Medium).

- ALL_TAB_COLUMNS.data_type 은 ``TIMESTAMP(6)``·``INTERVAL DAY(2) TO SECOND(6)`` 처럼 정밀도를
  포함하므로 정밀도를 떼고 맵을 조회해야 field_type 이 정규화된다.
- native_type 의 길이는 선언 길이 — NVARCHAR2/NCHAR 와 ``(n CHAR)`` 컬럼은 char_length 를 쓴다.
  (실제 Oracle 23 Free AL32UTF8 의 ALL_TAB_COLUMNS 값으로 구성)
"""

from types import SimpleNamespace

import pytest

from sync.datasources.oracle.sync import _SQL_COLUMNS, OracleMetadataSync

_s = OracleMetadataSync.__new__(OracleMetadataSync)


@pytest.mark.parametrize("data_type,expected", [
    ("TIMESTAMP(6)", "TIMESTAMP"),
    ("TIMESTAMP(0)", "TIMESTAMP"),
    ("TIMESTAMP(3) WITH TIME ZONE", "TIMESTAMP"),
    ("TIMESTAMP(6) WITH LOCAL TIME ZONE", "TIMESTAMP"),
    ("INTERVAL DAY(2) TO SECOND(6)", "STRING"),
    ("INTERVAL DAY(3) TO SECOND(2)", "STRING"),
    ("INTERVAL YEAR(2) TO MONTH", "STRING"),
    ("TIMESTAMP", "TIMESTAMP"),
    ("DATE", "TIMESTAMP"),
    ("NUMBER", "DECIMAL"),
    ("VARCHAR2", "VARCHAR"),
    ("LONG RAW", "BINARY"),
    ("SOME_UDT", "SOME_UDT"),  # 미등록 타입은 원문 유지
])
def test_map_oracle_type_strips_precision(data_type, expected):
    assert _s._map_oracle_type(data_type) == expected


def _col(data_type, data_length, char_length=0, char_used=None, precision=None, scale=None):
    return SimpleNamespace(data_type=data_type, data_length=data_length, char_length=char_length,
                           char_used=char_used, data_precision=precision, data_scale=scale)


@pytest.mark.parametrize("col,expected", [
    (_col("NVARCHAR2", 20, 10, "C"), "NVARCHAR2(10)"),
    (_col("NCHAR", 10, 5, "C"), "NCHAR(5)"),
    (_col("VARCHAR2", 40, 10, "C"), "VARCHAR2(10 CHAR)"),
    (_col("CHAR", 16, 4, "C"), "CHAR(4 CHAR)"),
    (_col("VARCHAR2", 10, 10, "B"), "VARCHAR2(10)"),
    (_col("CHAR", 4, 4, "B"), "CHAR(4)"),
    (_col("RAW", 16, 0, None), "RAW(16)"),
    (_col("NUMBER", 22, precision=10, scale=0), "NUMBER(10)"),
    (_col("NUMBER", 22, precision=12, scale=2), "NUMBER(12,2)"),
    # TIMESTAMP 는 정밀도를 가진 실제 타입을 native_type 으로 보존
    (_col("TIMESTAMP(3) WITH TIME ZONE", 13), "TIMESTAMP(3) WITH TIME ZONE"),
    (_col("INTERVAL DAY(2) TO SECOND(6)", 11), "INTERVAL DAY(2) TO SECOND(6)"),
])
def test_build_native_type_uses_declared_length(col, expected):
    assert _s._build_native_type(col) == expected


def test_native_type_without_char_columns_falls_back_to_data_length():
    row = SimpleNamespace(data_type="VARCHAR2", data_length=30, data_precision=None, data_scale=None)
    assert _s._build_native_type(row) == "VARCHAR2(30)"


def test_column_query_selects_char_semantics():
    sql = str(_SQL_COLUMNS).lower()
    assert "c.char_length" in sql and "c.char_used" in sql
