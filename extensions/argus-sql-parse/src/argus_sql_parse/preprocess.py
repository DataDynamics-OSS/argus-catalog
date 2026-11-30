# SPDX-License-Identifier: Apache-2.0
"""파싱 전 전처리 (접근 ②) — grammar 로 받기 까다로운 엔진 고유 구문을 정리한다.

dialect 별로 다르게 처리한다:
- **impala**: 팀 패키지 ``argus-catalog-sqlglot-impala`` 의 검증된 전처리를 재사용한다
  (block/bracket 힌트, STRAIGHT_JOIN, UPSERT→INSERT, 관리문 필터). 직접 재구현하지 않는다.
- **그 외(starrocks 등)**: 비표준 bracket 조인 힌트만 제거. impala 도 ``sqlglot_impala``
  import/전처리가 실패하면 이 일반 처리로 폴백한다.

새 힌트는 ``_HINT_PATTERNS`` 에 패턴을 추가하면 된다(보수적으로).
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# StarRocks/Doris 등 비표준 bracket 조인 힌트 — 제거해도 JOIN/lineage 구조에 영향 없음.
_HINT_PATTERNS = [
    re.compile(r"\[\s*(?:shuffle|broadcast|bucket|colocate|local)\s*\]", re.IGNORECASE),
]


def is_relevant(sql: str | None, dialect: str | None = None) -> bool:
    """lineage 와 무관한 문장(impala 관리문 등)인지 — 파싱 전 빠른 skip 용."""
    if not sql:
        return False
    if dialect == "impala":
        try:
            from sqlglot_impala.preprocessor import is_lineage_relevant
            return is_lineage_relevant(sql)
        except Exception as e:  # 패키지 미설치 등 — skip 하지 않고 파싱을 시도한다
            logger.debug("sqlglot_impala 관련성 판정 불가, 관련 있음으로 간주: %s", e)
            return True
    return True


def preprocess(sql: str | None, dialect: str | None = None) -> str | None:
    """dialect 별 파싱 전 전처리. 빈 입력은 그대로 돌려준다."""
    if not sql:
        return sql
    if dialect == "impala":
        try:
            from sqlglot_impala.preprocessor import preprocess as impala_preprocess
            return impala_preprocess(sql)   # 팀의 완성도 높은 Impala 전처리 재사용
        except Exception as e:
            logger.debug("sqlglot_impala preprocess unavailable, fallback generic: %s", e)
    for pat in _HINT_PATTERNS:
        sql = pat.sub(" ", sql)
    return sql
