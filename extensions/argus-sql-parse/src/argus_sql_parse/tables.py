# SPDX-License-Identifier: Apache-2.0
"""수집기가 보낸 테이블 이름 정리."""

from __future__ import annotations

from collections.abc import Iterable

#: Hive 가 ``INSERT … VALUES``·FROM 없는 SELECT 의 입력으로 넣는 내부 가짜 DB(SemanticAnalyzer.DUMMY_DATABASE).
HIVE_DUMMY_DATABASE = "_dummy_database"


def is_internal_table(name: str) -> bool:
    """엔진 내부 가짜 DB(``_dummy_database``) 소속 테이블이면 True(테이블명은 보지 않는다)."""
    db, _, table = (name or "").strip().strip("`").rpartition(".")
    return db.strip("`").lower() == HIVE_DUMMY_DATABASE


def drop_internal_tables(names: Iterable[str] | None) -> list[str]:
    """리니지 입출력에서 엔진 내부 가짜 테이블을 뺀다(구 hook 이 보내는 이벤트 포함)."""
    return [n for n in (names or []) if n and not is_internal_table(n)]
