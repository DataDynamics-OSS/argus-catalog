# SPDX-License-Identifier: Apache-2.0
"""argus-sql-parse — sqlglot 기반 SQL 파싱 라이브러리.

쿼리에서 컬럼 lineage / JOIN 키 관계를 추출한다. DB·설정 의존 없는 순수 라이브러리로,
metadata-sync(write-lineage), query-service(lineage 배치), relationship-analyzer(관계 추출)가 공유한다.
"""

from argus_sql_parse.edges import pick_edge
from argus_sql_parse.join_keys import extract_join_key_pairs
from argus_sql_parse.parser import (
    ColumnLineageEntry,
    ColumnRef,
    HiveLineageParser,
    JoinInfo,
    QueryLineageResult,
)
from argus_sql_parse.tables import drop_internal_tables, is_internal_table

__all__ = [
    "HiveLineageParser",
    "QueryLineageResult",
    "ColumnLineageEntry",
    "ColumnRef",
    "JoinInfo",
    "extract_join_key_pairs",
    "pick_edge",
    "drop_internal_tables",
    "is_internal_table",
]
