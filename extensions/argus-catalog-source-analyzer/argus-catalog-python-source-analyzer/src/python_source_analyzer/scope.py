# SPDX-License-Identifier: Apache-2.0
"""함수/클래스 스코프 판별 — AST·정규식 분석기가 같은 위치 이름(class_or_function)을 쓰도록 공유.

위치 이름 규칙: SQL 은 '가장 안쪽' 함수에만 귀속한다(중첩 함수의 SQL 을 바깥 함수에 중복 기록하지
않음). 클래스 바로 아래 메서드는 ``Class.method``, 그 외 함수(모듈 함수·중첩 함수)는 ``func``.
함수 밖(클래스 본문)은 ``Class``, 모듈 수준은 ``None``(호출 측에서 ``<module>``).
"""

from __future__ import annotations

import ast
import re
from bisect import bisect_right

_FUNC_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)

_RE_DEF = re.compile(r"^([ \t]*)(?:async\s+)?def\s+(\w+)")
_RE_CLASS = re.compile(r"^([ \t]*)class\s+(\w+)")


def iter_own_nodes(func_node: ast.AST):
    """함수 본문 노드 순회 — 중첩 함수/클래스는 제외(각자 별도로 분석되므로 중복 방지)."""
    stack = list(ast.iter_child_nodes(func_node))
    while stack:
        node = stack.pop()
        if isinstance(node, (*_FUNC_TYPES, ast.ClassDef)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def function_locations(tree: ast.AST) -> dict[int, str]:
    """``id(함수 노드) → 위치 이름`` (클래스 직속 메서드는 ``Class.method``)."""
    owner: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, _FUNC_TYPES):
                    owner[id(item)] = node.name
    out: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, _FUNC_TYPES):
            cls = owner.get(id(node))
            out[id(node)] = f"{cls}.{node.name}" if cls else node.name
    return out


class ScopeResolver:
    """소스 내 문자 위치 → 위치 이름. 파싱 가능하면 AST 범위, 아니면 들여쓰기 기반으로 판별한다."""

    def __init__(self, source: str) -> None:
        self._source = source
        # 각 줄의 시작 오프셋(위치 → 줄 번호 변환용)
        self._line_starts = [0] + [m.end() for m in re.finditer("\n", source)]
        self._spans: list[tuple[int, int, int, str, bool]] | None = None
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            tree = None
        if tree is not None:
            locs = function_locations(tree)
            spans = []
            for node in ast.walk(tree):
                if isinstance(node, _FUNC_TYPES):
                    spans.append((node.lineno, node.end_lineno or node.lineno,
                                  node.col_offset, locs[id(node)], True))
                elif isinstance(node, ast.ClassDef):
                    spans.append((node.lineno, node.end_lineno or node.lineno,
                                  node.col_offset, node.name, False))
            self._spans = spans

    def _line_of(self, pos: int) -> int:
        """문자 오프셋 → 1부터 시작하는 줄 번호."""
        return bisect_right(self._line_starts, pos)  # 1-based

    def name_at(self, pos: int) -> str | None:
        """``pos`` 를 감싸는 위치 이름(모듈 수준이면 None)."""
        line = self._line_of(pos)
        if self._spans is not None:
            return self._name_from_spans(line)
        return self._name_from_indent(line)

    def _name_from_spans(self, line: int) -> str | None:
        """AST 범위 기반 판별 — 줄을 포함하는 가장 안쪽(시작이 가장 늦은) 함수, 없으면 가장 안쪽 클래스."""
        best_func = best_class = None
        for start, end, col, name, is_func in self._spans:
            if not (start <= line <= end):
                continue
            if is_func:
                if best_func is None or (start, col) > best_func[:2]:
                    best_func = (start, col, name)
            elif best_class is None or (start, col) > best_class[:2]:
                best_class = (start, col, name)
        if best_func is not None:
            return best_func[2]
        return best_class[2] if best_class is not None else None

    def _name_from_indent(self, line: int) -> str | None:
        """파싱 실패 시: 대상 줄보다 들여쓰기가 얕은 가장 가까운 def/class 를 거슬러 찾는다."""
        lines = self._source.splitlines()
        if not lines:
            return None
        target = lines[min(line, len(lines)) - 1]
        indent = len(target) - len(target.lstrip())
        func: tuple[str, int] | None = None
        for i in range(min(line, len(lines)) - 2, -1, -1):
            text = lines[i]
            if not text.strip() or text.lstrip().startswith("#"):
                continue
            cur = len(text) - len(text.lstrip())
            if cur >= indent:
                continue
            md = _RE_DEF.match(text)
            mc = _RE_CLASS.match(text)
            if func is None and md:
                func = (md.group(2), cur)
            elif mc:
                if func is None:
                    return mc.group(2)
                # 함수 바로 바깥이 클래스면 Class.method
                return f"{mc.group(2)}.{func[0]}"
            elif func is not None and md:
                return func[0]   # 중첩 함수 — 가장 안쪽 이름만
            indent = cur
            if cur == 0:
                break
        return func[0] if func else None


# 정규식 분석기는 같은 소스에 대해 여러 번 위치를 묻는다 — 마지막 소스의 resolver 를 재사용.
_last_resolver: tuple[str, ScopeResolver] | None = None


def scope_name_at(source: str, pos: int) -> str | None:
    """``source`` 의 ``pos`` 위치를 감싸는 위치 이름(AST 분석기와 같은 규칙)."""
    global _last_resolver
    if _last_resolver is None or _last_resolver[0] is not source:
        _last_resolver = (source, ScopeResolver(source))
    return _last_resolver[1].name_at(pos)
