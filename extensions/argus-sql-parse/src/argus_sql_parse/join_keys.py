# SPDX-License-Identifier: Apache-2.0
"""쿼리 SQL → JOIN 키 컬럼쌍 추출.

명시적 ``JOIN ... ON`` 과 암묵 조인(``FROM a, b WHERE a.x = b.y``)의 조인키를 추출한다.
"어떤 컬럼이 어떤 컬럼과 함께 조인되는가"(사용 기반 관계) 신호다. 순수함수 — DB/설정 의존 없음.
"""

from __future__ import annotations

import logging

from argus_sql_parse.parser import HiveLineageParser

logger = logging.getLogger(__name__)

_parser = HiveLineageParser()

# 플랫폼 → 파서 dialect. 미등록 플랫폼은 hive. impala 는 parse() 에서 sqlglot_impala 전처리
# (STRAIGHT_JOIN/UPSERT/힌트 정리) 후 hive dialect 로 파싱된다.
_DIALECT = {
    "trino": "trino",
    "hive": "hive",
    "starrocks": "starrocks",
    "impala": "impala",
}


def extract_join_key_pairs(sql: str | None, platform: str) -> list[dict]:
    """SQL 에서 JOIN 키 컬럼쌍 추출 → ``[{a_table,a_col,b_table,b_col,kind}, ...]``.

    kind: ``explicit``(JOIN ON) | ``implicit``(WHERE 등치).
    파싱 실패·lineage 무관 문장이면 빈 리스트(예외를 던지지 않음).
    """
    if not sql:
        return []
    dialect = _DIALECT.get(platform, "hive")
    try:
        result = _parser.parse(sql, dialect=dialect)
    except Exception as e:  # 파싱 실패가 호출자를 막지 않도록
        logger.debug("join-key parse failed (%s): %s", platform, e)
        return []
    if result is None:
        return []
    pairs: list[dict] = []
    for e in result.column_lineages:
        # JOIN_KEY=명시(JOIN ON), IMPLICIT_JOIN=암묵(WHERE 등치).
        if e.transform_type not in ("JOIN_KEY", "IMPLICIT_JOIN"):
            continue
        if not (e.source.table and e.source.column and e.target.table and e.target.column):
            continue
        pairs.append({
            "a_table": e.source.table, "a_col": e.source.column,
            "b_table": e.target.table, "b_col": e.target.column,
            "kind": "implicit" if e.transform_type == "IMPLICIT_JOIN" else "explicit",
        })
    logger.debug("조인키 추출 완료: platform=%s dialect=%s pairs=%d", platform, dialect, len(pairs))
    return pairs
