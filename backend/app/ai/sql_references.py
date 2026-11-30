# SPDX-License-Identifier: Apache-2.0
"""SQL 이 쓰는 테이블 · 컬럼을 뽑아 카탈로그와 대조한다 (TODO-038).

AI 어시스턴트가 만든 SQL 에 카탈로그에 없는 테이블 · 컬럼(환각)이 있는지 본다. ai-service 의 ``validate_sql`` 도구가
``POST /api/v1/ai/sql/references`` 로 부른다(ai-service 는 표준 라이브러리만 쓰므로 파싱은 여기서 한다).

- 파싱: sqlglot(``argus-sql-parse`` 확장과 같은 파서)으로 지정 dialect → 기본 → hive → trino 순으로 시도한다.
  sqlglot 이 없거나 모두 실패하면 FROM · JOIN 뒤의 이름만 정규식으로 뽑아 **테이블만** 확인한다(``columns_checked=False``).
- 대조: 데이터셋 이름(보통 ``db.table``)과 대소문자 없이 맞춘다. ``table`` 만 적으면 ``*.table``,
  ``catalog.db.table`` 은 ``db.table`` 로도 찾는다. 원본에서 사라진(removed) 데이터셋은 없는 것으로 본다.
- 컬럼은 **확실할 때만** 없다고 한다 — 한정자(별칭 · 테이블)가 카탈로그 테이블을 가리키고 그 스키마에 없을 때,
  또는 한정자 없는 컬럼이 쿼리의 모든 테이블(전부 카탈로그에 있고 CTE · 서브쿼리가 없을 때)에 없을 때.
  SELECT 별칭 · CTE · 서브쿼리 컬럼 · 람다 인자 · 엔진 의사 컬럼(rownum 등)은 보지 않는다.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Dataset, DatasetSchema

logger = logging.getLogger(__name__)

#: 한 번에 대조하는 테이블 수 상한 — 긴 SQL 이 DB 를 오래 붙잡지 않게.
MAX_TABLES = 30
#: 이름이 같은 데이터셋(데이터 소스만 다른)을 응답에 몇 개까지 적을지.
MAX_MATCHES = 3
#: 엔진 의사 컬럼 · 함수처럼 쓰는 이름 — 컬럼으로 파싱돼도 없다고 하지 않는다.
_PSEUDO_COLUMNS = frozenset({
    "rownum", "rowid", "sysdate", "systimestamp", "level", "user", "current_user", "session_user",
    "current_date", "current_time", "current_timestamp", "localtime", "localtimestamp", "null", "true", "false",
})


@dataclass
class TableRef:
    """SQL 에 쓰인 테이블 하나 — ``parts`` 는 [카탈로그, db, 테이블] 중 적힌 것(소문자)."""

    parts: list[str]
    alias: str | None = None

    @property
    def name(self) -> str:
        return ".".join(self.parts)


@dataclass
class Extracted:
    """SQL 에서 뽑은 참조."""

    parser: str                                   # "sqlglot" | "basic"
    tables: list[TableRef] = field(default_factory=list)
    # (한정자 소문자 또는 None, 컬럼 소문자)
    columns: list[tuple[str | None, str]] = field(default_factory=list)
    derived: set[str] = field(default_factory=set)     # CTE · 서브쿼리 · 함수 테이블 별칭(소문자)
    has_derived_sources: bool = False                   # 실제 테이블이 아닌 FROM 원천이 있는지
    select_aliases: set[str] = field(default_factory=set)
    columns_checked: bool = True
    note: str | None = None


# ---------------------------------------------------------------------------
# 추출
# ---------------------------------------------------------------------------

_LITERAL_OR_COMMENT = re.compile(r"'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/", re.S)
_IDENT = r"(?:`[^`]+`|\"[^\"]+\"|\[[^\]]+\]|[A-Za-z_][\w$]*)"
_FROM_JOIN = re.compile(rf"\b(?:from|join)\s+({_IDENT}(?:\s*\.\s*{_IDENT}){{0,2}})(\s*\()?", re.I)
_CTE_NAME = re.compile(rf"(?:\bwith|,)\s*(?:recursive\s+)?({_IDENT})\s*(?:\([^)]*\)\s*)?as\s*\(", re.I)


#: FROM · JOIN 바로 뒤에 올 수 있는 키워드 — 정규식 폴백이 테이블로 오인하지 않게.
_KEYWORDS = frozenset({"select", "where", "lateral", "unnest", "values", "on", "using", "as", "join", "table"})


def _unquote(ident: str) -> str:
    ident = ident.strip()
    if len(ident) >= 2 and ident[0] + ident[-1] in ("``", '""', "[]"):
        ident = ident[1:-1]
    return ident.lower()


def _extract_basic(sql: str, note: str) -> Extracted:
    """정규식 폴백 — FROM · JOIN 뒤의 테이블 이름만(컬럼은 보지 않는다)."""
    text = _LITERAL_OR_COMMENT.sub(" ", sql)
    ctes = {_unquote(m.group(1)) for m in _CTE_NAME.finditer(text)}
    out = Extracted(parser="basic", columns_checked=False, note=note, derived=ctes)
    seen: set[str] = set()
    for m in _FROM_JOIN.finditer(text):
        if m.group(2):  # FROM fn(...) — 함수 테이블
            continue
        parts = [_unquote(p) for p in re.split(r"\s*\.\s*", m.group(1))]
        ref = TableRef(parts)
        if (len(parts) == 1 and (parts[0] in ctes or parts[0] in _KEYWORDS)) or ref.name in seen:
            continue
        seen.add(ref.name)
        out.tables.append(ref)
    return out


def _parse(sql: str, dialect: str | None):
    """sqlglot 으로 한 문장을 파싱 — 지정 dialect → 기본 → hive → trino. 없거나 모두 실패하면 None."""
    try:
        import sqlglot
    except ImportError:
        return None, "SQL 파서(sqlglot)가 설치되지 않아 테이블만 확인했습니다."
    tried: list[str | None] = []
    for d in (dialect, None, "hive", "trino"):
        if d in tried:
            continue
        tried.append(d)
        try:
            ast = sqlglot.parse_one(sql, read=d)
        except Exception as e:  # noqa: BLE001 — ParseError · 모르는 dialect 모두 다음 후보로
            logger.debug("SQL 파싱 실패: dialect=%s error=%s", d, str(e)[:200])
            continue
        if ast is not None:
            return ast, None
    return None, "SQL 을 해석하지 못해 FROM · JOIN 의 테이블만 확인했습니다."


def extract_references(sql: str, dialect: str | None = None) -> Extracted:
    """SQL 한 문장에서 테이블 · 컬럼 참조를 뽑는다."""
    ast, note = _parse(sql, dialect)
    if ast is None:
        return _extract_basic(sql, note or "")
    from sqlglot import exp

    out = Extracted(parser="sqlglot")
    for cte in ast.find_all(exp.CTE):
        if cte.alias:
            out.derived.add(cte.alias.lower())
    for node in ast.find_all(exp.Subquery, exp.Unnest, exp.Values, exp.Lateral):
        out.has_derived_sources = True
        if node.alias:
            out.derived.add(node.alias.lower())
    for a in ast.find_all(exp.Alias):
        if a.alias:
            out.select_aliases.add(a.alias.lower())

    seen: set[tuple[str, str | None]] = set()
    for t in ast.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier) or not t.name:
            # FROM fn(...) 같은 함수 테이블 — 별칭만 기억한다
            out.has_derived_sources = True
            if t.alias:
                out.derived.add(t.alias.lower())
            continue
        parts = [p.lower() for p in (t.catalog, t.db, t.name) if p]
        if len(parts) == 1 and parts[0] in out.derived:
            out.has_derived_sources = True  # CTE 참조
            continue
        alias = t.alias.lower() if t.alias else None
        key = (".".join(parts), alias)
        if key in seen:
            continue
        seen.add(key)
        out.tables.append(TableRef(parts, alias))

    for c in ast.find_all(exp.Column):
        if isinstance(c.this, exp.Star) or not c.name:
            continue
        if c.find_ancestor(exp.Lambda) is not None:
            continue  # 람다 인자
        # db.table.col 이면 한정자는 "db.table" — 구조체 필드 접근(a.b.c)이면 한정자를 못 찾아 판단하지 않는다
        parts = [p.lower() for p in (c.catalog, c.db, c.table) if p]
        qualifier = ".".join(parts) if parts else None
        out.columns.append((qualifier, c.name.lower()))
    return out


# ---------------------------------------------------------------------------
# 카탈로그 대조
# ---------------------------------------------------------------------------

def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _matches(ref: TableRef, dataset_name: str) -> bool:
    """SQL 의 테이블 이름이 데이터셋 이름을 가리키는지 — 적힌 부분이 이름 끝과 같으면 맞다고 본다."""
    name = dataset_name.lower()
    # catalog.db.table 은 db.table 로도 찾는다(데이터셋 이름은 보통 db.table)
    wanted = {ref.name, ".".join(ref.parts[-2:])}
    return any(name == w or name.endswith("." + w) for w in wanted)


async def check_references(session: AsyncSession, sql: str, dialect: str | None = None) -> dict:
    """SQL 의 테이블 · 컬럼을 카탈로그와 대조한 결과(응답 모델 ``SqlReferenceCheckResponse`` 모양)."""
    ex = extract_references(sql, dialect)
    tables = ex.tables[:MAX_TABLES]

    # 1) 테이블 — 끝 이름이 같은 데이터셋 후보를 한 번에 읽어 파이썬에서 맞춘다
    lasts = {r.parts[-1] for r in tables}
    candidates: list[tuple[int, str]] = []
    if lasts:
        conds = []
        for last in lasts:
            conds.append(func.lower(Dataset.name) == last)
            conds.append(func.lower(Dataset.name).like("%." + _like_escape(last), escape="\\"))
        candidates = [(i, n) for i, n in (await session.execute(
            select(Dataset.id, Dataset.name).where(or_(*conds), Dataset.status != "removed").order_by(Dataset.id)
        )).all()]
    matched: dict[str, list[tuple[int, str]]] = {
        r.name: [(i, n) for i, n in candidates if _matches(r, n)] for r in tables
    }

    # 2) 컬럼 — 찾은 데이터셋들의 스키마 이름(중첩 필드는 첫 단계도)
    ids = sorted({i for ms in matched.values() for i, _ in ms})
    fields: dict[int, set[str]] = {i: set() for i in ids}
    if ids and ex.columns_checked:
        for ds_id, path in (await session.execute(
            select(DatasetSchema.dataset_id, DatasetSchema.field_path).where(DatasetSchema.dataset_id.in_(ids))
        )).all():
            p = (path or "").lower()
            fields[ds_id].update({p, p.split(".", 1)[0]})

    def cols_of(ref: TableRef) -> set[str] | None:
        """테이블의 컬럼 이름 — 카탈로그에 없거나 스키마가 비면 None(판단 불가)."""
        ms = matched.get(ref.name) or []
        names = set().union(*(fields.get(i, set()) for i, _ in ms)) if ms else set()
        return names or None

    by_qualifier: dict[str, TableRef] = {}
    for r in tables:
        by_qualifier.setdefault(r.parts[-1], r)
        by_qualifier.setdefault(".".join(r.parts[-2:]), r)
        by_qualifier.setdefault(r.name, r)
        if r.alias:
            by_qualifier[r.alias] = r

    missing_columns: list[dict] = []
    seen: set[tuple[str | None, str]] = set()
    if ex.columns_checked:
        all_known = all(cols_of(r) is not None for r in tables) and bool(tables) and not ex.has_derived_sources
        for qualifier, col in ex.columns:
            if col in _PSEUDO_COLUMNS or (qualifier, col) in seen:
                continue
            seen.add((qualifier, col))
            if qualifier is not None:
                if qualifier in ex.derived:
                    continue
                ref = by_qualifier.get(qualifier)
                known = cols_of(ref) if ref else None
                if known is not None and col not in known:
                    missing_columns.append({"table": ref.name, "column": col})
            elif all_known and col not in ex.select_aliases \
                    and not any(col in (cols_of(r) or set()) for r in tables):
                missing_columns.append({"table": None, "column": col})

    result = {
        "parser": ex.parser,
        "columns_checked": ex.columns_checked,
        "tables": [
            {"name": r.name, "found": bool(matched[r.name]),
             "datasets": [{"id": i, "name": n} for i, n in matched[r.name][:MAX_MATCHES]]}
            for r in _unique(tables)
        ],
        "missing_tables": [r.name for r in _unique(tables) if not matched[r.name]],
        "missing_columns": missing_columns,
        "note": ex.note or (f"테이블이 많아 앞의 {MAX_TABLES}개만 확인했습니다." if len(ex.tables) > MAX_TABLES else None),
    }
    logger.info("SQL 참조 대조: parser=%s tables=%d missing_tables=%d missing_columns=%d",
                ex.parser, len(result["tables"]), len(result["missing_tables"]), len(missing_columns))
    return result


def _unique(tables: list[TableRef]) -> list[TableRef]:
    """같은 테이블을 별칭만 달리 여러 번 쓴 경우 한 번만."""
    seen: set[str] = set()
    out = []
    for r in tables:
        if r.name not in seen:
            seen.add(r.name)
            out.append(r)
    return out
