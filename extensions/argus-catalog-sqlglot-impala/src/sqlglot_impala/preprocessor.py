# SPDX-License-Identifier: Apache-2.0
"""Impala SQL 전처리기.

Impala 고유 구문을 Hive 호환 SQL 로 바꿔 sqlglot 의 Hive dialect 가 파싱할 수 있게 한다.
lineage 와 무관해 파싱 자체를 건너뛸 문장(관리문)도 판별한다. 순수 정규식/문자열 처리 — DB 의존 없음.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# lineage 무관 문장 패턴(데이터 흐름 없음 → 파싱 skip). 문장 맨 앞에서만 매치한다.
# ---------------------------------------------------------------------------

_NON_LINEAGE_PATTERNS: list[re.Pattern] = [
    re.compile(r"^\s*COMPUTE\s+(INCREMENTAL\s+)?STATS\s+", re.IGNORECASE),
    re.compile(r"^\s*INVALIDATE\s+METADATA\b", re.IGNORECASE),
    re.compile(r"^\s*REFRESH\s+", re.IGNORECASE),
    re.compile(r"^\s*SHOW\s+", re.IGNORECASE),
    re.compile(r"^\s*DESCRIBE\s+", re.IGNORECASE),
    re.compile(r"^\s*DESC\s+", re.IGNORECASE),
    re.compile(r"^\s*EXPLAIN\s+", re.IGNORECASE),
    re.compile(r"^\s*USE\s+", re.IGNORECASE),
    re.compile(r"^\s*SET\s+", re.IGNORECASE),
    re.compile(r"^\s*ALTER\s+TABLE\s+\S+\s+RECOVER\s+PARTITIONS", re.IGNORECASE),
]

# ---------------------------------------------------------------------------
# Impala 힌트 패턴
# ---------------------------------------------------------------------------

# 블록 주석 힌트: /* +SHUFFLE */, /* +BROADCAST */, /* +NOCLUSTERED */ — 단일 단어 힌트만 제거
_BLOCK_HINT_RE = re.compile(r"/\*\s*\+\s*\w+\s*\*/")

# 대괄호 힌트: [SHUFFLE], [NOSHUFFLE], [BROADCAST], [CLUSTERED], [NOCLUSTERED] 등(대소문자 무시)
_BRACKET_HINT_RE = re.compile(r"\[\s*(?:NO)?(?:SHUFFLE|BROADCAST|CLUSTERED)\s*\]", re.IGNORECASE)

# SELECT 직후의 STRAIGHT_JOIN 키워드(조인 순서 고정 힌트)
_STRAIGHT_JOIN_RE = re.compile(r"\bSELECT\s+STRAIGHT_JOIN\b", re.IGNORECASE)

# ---------------------------------------------------------------------------
# UPSERT → INSERT 치환(Kudu 테이블용, lineage 의미 동일)
# ---------------------------------------------------------------------------

_UPSERT_RE = re.compile(r"\bUPSERT\s+INTO\b", re.IGNORECASE)

# ---------------------------------------------------------------------------
# INSERT ... (cols) PARTITION (...) → INSERT ... PARTITION (...) (cols)
# ---------------------------------------------------------------------------

# Impala 는 컬럼 목록을 PARTITION 절 **앞**에 쓴다(``INSERT INTO t (c1, c2) PARTITION (p='1') SELECT``).
# sqlglot hive dialect 는 그 순서를 못 읽으므로(파싱 실패 → lineage 없음) Hive 순서
# ``PARTITION (...) (cols)`` 로 바꾼다. 매치는 테이블명 직후의 ``(`` 까지만 — 괄호 짝은 아래에서 스캔.
_IDENT = r"(?:`[^`]*`|\"[^\"]*\"|\w+)"
_INSERT_COLS_RE = re.compile(
    rf"\bINSERT\s+(?:INTO|OVERWRITE)\s+(?:TABLE\s+)?{_IDENT}(?:\s*\.\s*{_IDENT})*\s*(?=\()",
    re.IGNORECASE,
)
_PARTITION_KW_RE = re.compile(r"\s*PARTITION\s*(?=\()", re.IGNORECASE)


def _paren_group_end(sql: str, start: int) -> int:
    """``sql[start] == '('`` 인 괄호 그룹의 닫는 괄호 다음 인덱스. 따옴표 안 괄호는 무시. 짝 없으면 -1."""
    depth = 0
    quote = None
    i = start
    while i < len(sql):
        ch = sql[i]
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"', "`"):
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _reorder_column_list_partition(sql: str) -> str:
    """``INSERT INTO t (cols) PARTITION (spec)`` → ``INSERT INTO t PARTITION (spec) (cols)``.

    한 SQL 에 INSERT 가 여럿이어도 앞에서부터 모두 처리한다. 괄호 짝이 안 맞으면 그 시점의
    문자열을 그대로 돌려준다(변환 포기). 컬럼 목록 뒤에 PARTITION 이 없으면 그 INSERT 는 건너뛴다.
    """
    pos = 0
    while True:
        m = _INSERT_COLS_RE.search(sql, pos)
        if not m:
            return sql
        cols_start = m.end()
        cols_end = _paren_group_end(sql, cols_start)
        if cols_end < 0:
            return sql
        pm = _PARTITION_KW_RE.match(sql, cols_end)
        if not pm:
            pos = cols_end
            continue
        part_end = _paren_group_end(sql, pm.end())
        if part_end < 0:
            return sql
        cols = sql[cols_start:cols_end]
        partition = sql[cols_end:part_end].strip()
        # ``db.t(c1)`` 처럼 테이블명 뒤 공백이 없어도 PARTITION 이 테이블명에 붙지 않게 공백으로 구분한다.
        prefix = sql[:cols_start].rstrip() + " "
        replacement = f"{partition} {cols}"
        sql = prefix + replacement + sql[part_end:]
        pos = len(prefix) + len(replacement)


def is_lineage_relevant(sql: str) -> bool:
    """SQL 문장이 data lineage 를 만들 수 있는지 판정한다.

    메타데이터 전용 문장(COMPUTE [INCREMENTAL] STATS, INVALIDATE METADATA, REFRESH, SHOW,
    DESCRIBE/DESC, EXPLAIN, USE, SET, ALTER TABLE ... RECOVER PARTITIONS)이면 False.
    """
    stripped = sql.strip()
    for pattern in _NON_LINEAGE_PATTERNS:
        if pattern.match(stripped):
            logger.debug("lineage 무관 Impala 문장으로 판정: pattern=%s", pattern.pattern)
            return False
    return True


def preprocess(sql: str) -> str:
    """Impala 고유 구문을 Hive 호환 SQL 로 변환한다.

    변환 내용:
    - Impala 쿼리 힌트 제거(/* +SHUFFLE */, [BROADCAST] 등)
    - UPSERT INTO → INSERT INTO 치환(lineage 의미 동일)
    - SELECT 직후 STRAIGHT_JOIN 키워드 제거
    - ``INSERT ... (cols) PARTITION (...)`` → ``PARTITION (...) (cols)`` 재배치(Hive 순서)
    """
    result = sql

    # 블록 주석 힌트 제거
    result = _BLOCK_HINT_RE.sub("", result)

    # 대괄호 힌트 제거
    result = _BRACKET_HINT_RE.sub("", result)

    # UPSERT INTO → INSERT INTO
    result = _UPSERT_RE.sub("INSERT INTO", result)

    # SELECT 뒤 STRAIGHT_JOIN 제거
    result = _STRAIGHT_JOIN_RE.sub("SELECT", result)

    # INSERT ... (cols) PARTITION (...) → PARTITION (...) (cols) (Hive 순서)
    result = _reorder_column_list_partition(result)

    return result
