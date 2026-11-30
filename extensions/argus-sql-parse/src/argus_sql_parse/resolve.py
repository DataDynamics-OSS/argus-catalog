# SPDX-License-Identifier: Apache-2.0
"""Scope/qualify 기반 JOIN 키 컬럼 → 원본(물리) 테이블 해소.

평면 alias_map(``parser._build_alias_map``)은 ``find_all(exp.Table)`` 평면 순회라
CTE/서브쿼리 별칭을 물리 테이블로 풀지 못한다. 그 결과 ``JOIN agg a ON a.user_id = u.user_id``
같은 조인키가 원본 ``fact.tx`` 가 아니라 임시 별칭 ``agg`` 로 기록되어, rollup 의 이름 해소에서
어떤 실제 테이블에도 매칭되지 않아 관계가 통째로 유실된다.

여기서는 sqlglot 의 ``qualify`` + ``scope`` 로:
  1. qualify 로 모든 컬럼을 소속 소스로 정규화
  2. scope 트리를 타며 각 스코프가 **직접 소유한** JOIN ON / WHERE 등치만 검사
  3. 컬럼을 CTE/서브쿼리 스코프를 재귀로 통과시켜 물리 테이블까지 해소
  4. 현 스코프의 소스가 아닌 별칭(상관 서브쿼리 외부참조)은 자동 탈락 → implicit-join 오탐 제거

``qualify`` 는 쿼리 단위 all-or-nothing(미해결 컬럼 하나면 전체 throw)이므로, 실패 시
``None`` 을 반환해 호출자가 기존 평면 해소로 폴백하게 한다(best-of-both, 회귀 없음).
"""

from __future__ import annotations

import logging

from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

logger = logging.getLogger(__name__)


def _table_name(t: exp.Table) -> str:
    """db.table 정규 이름."""
    parts = []
    if t.db:
        parts.append(t.db)
    if t.name:
        parts.append(t.name)
    return ".".join(parts)


def _set_op_scopes(scope) -> list:
    """집합연산 스코프의 가지 스코프 — sqlglot 30 에서 ``union_scopes`` 가 ``set_operation_scopes`` 로 개명됨."""
    branches = getattr(scope, "set_operation_scopes", None)
    if branches is None:
        branches = getattr(scope, "union_scopes", None)
    return list(branches or [])


def _select_scope(scope):
    """derived/CTE 스코프의 대표 SELECT 스코프 — UNION 이면 왼쪽 가지."""
    if isinstance(scope.expression, exp.SetOperation):
        branches = _set_op_scopes(scope)
        return branches[0] if branches else None
    return scope


def _sole_source(scope) -> str:
    """비한정 컬럼의 소속 소스 별칭 — 스코프의 FROM/JOIN 소스가 하나뿐일 때만 확정.

    스키마 없는 qualify 는 (sqlglot 30.x 부터) 단일 소스 SELECT 의 비한정 컬럼도 한정하지 않는다
    (``SELECT id FROM db.base`` → ``id`` 그대로). 소스가 하나면 모호함이 없으므로 여기서 보완한다.
    """
    if len(scope.selected_sources) == 1:
        return next(iter(scope.selected_sources))
    return ""


def _resolve(scope, table_alias: str, col_name: str, depth: int = 0):
    """``table_alias.col_name`` 을 현 scope 기준으로 물리 ``(table, col)`` 까지 해소.

    반환 ``None`` = 해소 불가(외부 상관 참조 / 비-컬럼 표현식 / 미지 소스) → 조인키 아님.
    """
    if depth > 12:  # 비정상적으로 깊은 CTE/서브쿼리 중첩 방지
        return None
    table_alias = table_alias or _sole_source(scope)
    if not table_alias:
        return None
    src = scope.sources.get(table_alias)
    if src is None:
        return None  # 현 스코프 소스가 아님 → 상관 서브쿼리 외부참조 등
    if isinstance(src, exp.Table):
        return (_table_name(src), col_name)
    # src 는 하위 Scope (CTE 또는 derived table)
    sub = _select_scope(src)
    if sub is None:
        return None
    for proj in sub.expression.selects:
        if proj.alias_or_name.lower() != col_name.lower():
            continue
        inner = proj.this if isinstance(proj, exp.Alias) else proj
        if isinstance(inner, exp.Column):
            return _resolve(sub, inner.table, inner.name, depth + 1)
        return None  # 집계/표현식 — 단일 물리 컬럼으로 환원 불가
    return None


def qualify_copy(ast: exp.Expression, dialect: str = "hive"):
    """``ast`` 사본을 qualify(컬럼→소속 소스 정규화). 실패하면 ``None``(호출자가 평면 폴백).

    주의: qualify 는 dialect 규칙대로 식별자를 정규화(hive/trino 는 소문자)한다 — 원래 대소문자가
    필요하면 호출자가 원본 AST 기준으로 복원해야 한다(``parser._case_map``).
    """
    try:
        return qualify(
            ast.copy(),
            dialect=dialect,
            schema=None,
            validate_qualify_columns=False,
            quote_identifiers=False,
        )
    except Exception as e:  # qualify 는 미해결 컬럼 하나면 전체 throw
        logger.debug("qualify failed (%s), caller should fallback to flat: %s",
                     dialect, e)
        return None


def branch_scopes(scope) -> list:
    """SELECT 스코프 목록 — 집합연산(UNION/EXCEPT/INTERSECT)이면 모든 가지를 재귀로 편다."""
    if isinstance(scope.expression, exp.SetOperation):
        out: list = []
        for s in _set_op_scopes(scope):
            out.extend(branch_scopes(s))
        return out
    return [scope]


def _is_star(proj: exp.Expression) -> bool:
    """``*`` 또는 ``t.*`` projection 인지."""
    return isinstance(proj, exp.Star) or (
        isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star))


def resolve_column_sources(scope, table_alias: str, col_name: str, depth: int = 0):
    """``table_alias.col_name`` 을 만드는 **모든** 물리 ``(table, col)`` 목록(컬럼 lineage 용).

    ``_resolve``(조인키용, 단일 물리 컬럼만)와 달리 CTE/서브쿼리 projection 이 표현식이면
    그 안의 컬럼을 전부 따라가고, 집합연산이면 모든 가지를 본다.
    반환 ``None`` = 해소 불가(외부 상관 참조 / 미지 소스).
    """
    if depth > 12:
        return None
    table_alias = table_alias or _sole_source(scope)
    if not table_alias:
        return None
    src = scope.sources.get(table_alias)
    if src is None:
        return None
    if isinstance(src, exp.Table):
        return [(_table_name(src), col_name)]
    return resolve_projection_sources(src, col_name, depth + 1)


def resolve_projection_sources(scope, col_name: str, depth: int = 0):
    """derived/CTE 스코프의 출력 컬럼 ``col_name`` 을 만드는 물리 ``(table, col)`` 목록."""
    if depth > 12:
        return None
    branches = branch_scopes(scope)
    if not branches:
        return None
    first = branches[0].expression.selects
    idx = next((i for i, p in enumerate(first)
                if p.alias_or_name.lower() == col_name.lower()), None)
    out: list[tuple[str, str]] = []
    for b in branches:
        sels = b.expression.selects
        if idx is None:
            # SELECT * (스키마 없이 qualify 가 펼치지 못함) — 소스가 하나뿐이면 그쪽으로 위임.
            if any(_is_star(p) for p in sels) and len(b.selected_sources) == 1:
                alias = next(iter(b.selected_sources))
                out.extend(resolve_column_sources(b, alias, col_name, depth + 1) or [])
            continue
        if idx >= len(sels):
            continue
        proj = sels[idx]
        inner = proj.this if isinstance(proj, exp.Alias) else proj
        for c in inner.find_all(exp.Column):
            out.extend(resolve_column_sources(b, c.table, c.name, depth + 1) or [])
    return list(dict.fromkeys(out)) or None


# 변환 유형 강도 — 여러 단계를 거치면 가장 강한 것을 남긴다(DEF-007).
TRANSFORM_RANK = {"DIRECT": 0, "EXPRESSION": 1, "AGGREGATION": 2}


def stronger_transform(a: str, b: str) -> str:
    """두 변환 유형 중 강한 쪽(AGGREGATION > EXPRESSION > DIRECT)."""
    return a if TRANSFORM_RANK.get(a, 0) >= TRANSFORM_RANK.get(b, 0) else b


def _merge_traced(out: dict, ref: tuple[str, str], transform: str) -> None:
    out[ref] = stronger_transform(out[ref], transform) if ref in out else transform


def trace_column_sources(scope, table_alias: str, col_name: str, classify, depth: int = 0):
    """``resolve_column_sources`` 처럼 물리 ``(table, col)`` 까지 따라가며, 거친 CTE·서브쿼리 projection 의
    변환 유형(``classify(식)``) 중 가장 강한 것을 함께 돌려준다 — ``{(table, col): transform}``.

    바깥 SELECT 식만 보고 분류하면 CTE 안의 ``sum()`` 이 맨 컬럼 참조 뒤에 가려 DIRECT 가 된다(DEF-007).
    반환 ``None`` = 해소 불가(외부 상관 참조 / 미지 소스).
    """
    if depth > 12:
        return None
    table_alias = table_alias or _sole_source(scope)
    if not table_alias:
        return None
    src = scope.sources.get(table_alias)
    if src is None:
        return None
    if isinstance(src, exp.Table):
        return {(_table_name(src), col_name): "DIRECT"}
    return trace_projection_sources(src, col_name, classify, depth + 1)


def trace_projection_sources(scope, col_name: str, classify, depth: int = 0):
    """derived/CTE 스코프의 출력 컬럼 ``col_name`` → ``{(table, col): transform}`` (``resolve_projection_sources`` 대응)."""
    if depth > 12:
        return None
    branches = branch_scopes(scope)
    if not branches:
        return None
    first = branches[0].expression.selects
    idx = next((i for i, p in enumerate(first)
                if p.alias_or_name.lower() == col_name.lower()), None)
    out: dict[tuple[str, str], str] = {}
    for b in branches:  # 집합연산은 가지마다 따로 — 같은 원본이면 강한 쪽
        sels = b.expression.selects
        if idx is None:
            if any(_is_star(p) for p in sels) and len(b.selected_sources) == 1:
                alias = next(iter(b.selected_sources))
                for ref, t in (trace_column_sources(b, alias, col_name, classify, depth + 1) or {}).items():
                    _merge_traced(out, ref, t)
            continue
        if idx >= len(sels):
            continue
        proj = sels[idx]
        inner = proj.this if isinstance(proj, exp.Alias) else proj
        here = classify(inner)
        for c in inner.find_all(exp.Column):
            for ref, t in (trace_column_sources(b, c.table, c.name, classify, depth + 1) or {}).items():
                _merge_traced(out, ref, stronger_transform(here, t))
    return out or None


def resolve_join_keys(ast: exp.Expression, dialect: str = "hive"):
    """JOIN 키 컬럼쌍을 물리 테이블 기준으로 해소.

    Returns ``list[(l_table, l_col, r_table, r_col, kind)]`` 또는 ``None``.
    ``kind``: ``"explicit"``(JOIN ON) | ``"implicit"``(WHERE 등치).
    ``None`` = qualify 또는 scope 구성(traverse_scope) 실패 → 호출자가 평면 해소로 폴백해야 함.
    무방향 dedup(``a.x=b.y`` 와 ``b.y=a.x`` 는 한 번만).
    """
    q = qualify_copy(ast, dialect)
    if q is None:
        return None

    out: list[tuple] = []
    seen: set = set()

    def add(scope, eq: exp.EQ, kind: str) -> None:
        left, right = eq.left, eq.right
        if not isinstance(left, exp.Column) or not isinstance(right, exp.Column):
            return
        lr = _resolve(scope, left.table, left.name)
        rr = _resolve(scope, right.table, right.name)
        if lr is None or rr is None:
            return  # 상관참조/표현식 → 조인키 아님(오탐 제거)
        if lr == rr:
            return  # x = x
        a, b = sorted([lr, rr])  # 무방향 dedup
        if (a, b) in seen:
            return
        seen.add((a, b))
        out.append((a[0], a[1], b[0], b[1], kind))

    try:
        scopes = traverse_scope(q)
    except Exception as e:  # qualify 는 됐어도 scope 구성에서 예외가 날 수 있다 → 평면 폴백
        logger.debug("traverse_scope 실패(%s), 평면 해소로 폴백: %s", dialect, e)
        return None

    for scope in scopes:
        sel = scope.expression
        if not isinstance(sel, exp.Select):
            continue
        # 1) 명시적 JOIN ... ON (이 스코프가 직접 소유)
        for join in sel.args.get("joins", []) or []:
            on = join.args.get("on")
            if on is None:
                continue
            for eq in on.find_all(exp.EQ):
                add(scope, eq, "explicit")
        # 2) 암묵 조인 — 이 스코프 WHERE 절의 cross-source 컬럼 등치
        where = sel.args.get("where")
        if where is not None:
            for eq in where.find_all(exp.EQ):
                left, right = eq.left, eq.right
                if (isinstance(left, exp.Column) and isinstance(right, exp.Column)
                        and left.table and right.table and left.table != right.table):
                    add(scope, eq, "implicit")

    logger.debug("scope 기반 조인키 해소 완료: dialect=%s pairs=%d", dialect, len(out))
    return out
