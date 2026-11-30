# SPDX-License-Identifier: Apache-2.0
"""수집 범위 규칙 — 컨테이너 전체 / 일부 테이블 / 제외 패턴 (design/datasource-sync-scope-design.md §3.2, 3단계).

범위 형식::

    {
      "include_all": false,
      "include": [
        {"path": ["analytics"]},                          # 컨테이너 전체(앞으로 생기는 테이블 포함)
        {"path": ["sales", "emea"], "tables": ["invoices"]}  # 컨테이너 안 일부 테이블만
      ],
      "exclude": [
        {"table_pattern": "tmp_*"},                         # 모든 컨테이너에서 제외(glob, 대소문자 무시)
        {"path": ["analytics"], "table_pattern": "*_bak"}   # 그 컨테이너에서만 제외
      ]
    }

테이블 이름은 컨테이너 안에서의 상대 이름이다(Trino 는 카탈로그가 컨테이너라 ``schema.table``).
제외 패턴은 상대 이름 또는 마지막 부분(테이블 이름) 중 하나와 맞으면 제외한다.

어댑터는 테이블을 처리하기 전에 ``BaseDatasourceSync._in_scope(qualified_name)`` 으로 묻고,
삭제 반영도 범위 안(고른 테이블·제외되지 않은 테이블)만 대상으로 한다 — 고르지 않았거나 제외한 테이블의
기존 데이터셋은 removed 로 바뀌지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fnmatch import fnmatchcase

MAX_TABLES_PER_CONTAINER = 1000
MAX_EXCLUDES = 50


class ScopeError(ValueError):
    """범위 형식 오류."""


@dataclass(frozen=True)
class ScopeRules:
    include_all: bool
    # 컨테이너(점 표기) → 고른 테이블(소문자 상대 이름) 집합, None 이면 컨테이너 전체
    containers: dict[str, frozenset[str] | None] = field(default_factory=dict)
    # (컨테이너 또는 None=전체, 소문자 glob)
    excludes: tuple[tuple[str | None, str], ...] = ()

    @property
    def filters_tables(self) -> bool:
        """테이블 단위 판정이 필요한지(일부 테이블 또는 제외 패턴)."""
        return bool(self.excludes) or any(t is not None for t in self.containers.values())

    def excluded(self, container: str | None, rel: str) -> bool:
        name = rel.lower()
        last = name.rsplit(".", 1)[-1]
        for c, pattern in self.excludes:
            if c is not None and c != container:
                continue
            if fnmatchcase(name, pattern) or fnmatchcase(last, pattern):
                return True
        return False

    def allows(self, container: str | None, rel: str) -> bool:
        """이 테이블을 수집하는지. 컨테이너를 해석하지 못하면(None) 제외 패턴만 본다."""
        if self.excluded(container, rel):
            return False
        if self.include_all or container is None:
            return True
        if container not in self.containers:
            return False
        tables = self.containers[container]
        return tables is None or rel.lower() in tables


def _path(value, what: str) -> str:
    if not value or not isinstance(value, list) or not all(isinstance(p, str) and p.strip() for p in value):
        raise ScopeError(f"{what} 의 path 는 비어 있지 않은 문자열 목록이어야 합니다.")
    return ".".join(p.strip() for p in value)


def parse_scope(scope: dict | None) -> ScopeRules:
    """범위 dict → 규칙. 형식이 틀리면 ``ScopeError``."""
    if scope is None:
        raise ScopeError("수집 범위가 없습니다.")
    include_all = bool(scope.get("include_all"))
    containers: dict[str, frozenset[str] | None] = {}
    if not include_all:
        for item in scope.get("include") or []:
            if not isinstance(item, dict):
                raise ScopeError("범위 항목 형식이 올바르지 않습니다.")
            key = _path(item.get("path"), "범위")
            raw = item.get("tables")
            if raw:
                if not isinstance(raw, list) or not all(isinstance(t, str) and t.strip() for t in raw):
                    raise ScopeError("tables 는 비어 있지 않은 문자열 목록이어야 합니다.")
                if len(raw) > MAX_TABLES_PER_CONTAINER:
                    raise ScopeError(f"한 컨테이너에서 고를 수 있는 테이블은 {MAX_TABLES_PER_CONTAINER}개까지입니다.")
                tables: frozenset[str] | None = frozenset(t.strip().lower() for t in raw)
            else:
                tables = None
            # 같은 컨테이너가 두 번 오면 합친다(전체가 하나라도 있으면 전체)
            if key in containers:
                old = containers[key]
                containers[key] = None if old is None or tables is None else old | tables
            else:
                containers[key] = tables
        if not containers:
            raise ScopeError("수집 범위가 비어 있습니다 — 전체 또는 대상을 하나 이상 지정하세요.")
    excludes: list[tuple[str | None, str]] = []
    raw_ex = scope.get("exclude") or []
    if not isinstance(raw_ex, list) or len(raw_ex) > MAX_EXCLUDES:
        raise ScopeError(f"제외 패턴은 {MAX_EXCLUDES}개까지입니다.")
    for ex in raw_ex:
        if not isinstance(ex, dict):
            raise ScopeError("제외 항목 형식이 올바르지 않습니다.")
        pattern = str(ex.get("table_pattern") or "").strip()
        if not pattern:
            raise ScopeError("제외 항목의 table_pattern 이 비어 있습니다.")
        container = _path(ex.get("path"), "제외") if ex.get("path") else None
        excludes.append((container, pattern.lower()))
    return ScopeRules(include_all=include_all, containers=containers, excludes=tuple(excludes))
