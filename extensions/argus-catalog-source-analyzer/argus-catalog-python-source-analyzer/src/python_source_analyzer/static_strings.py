# SPDX-License-Identifier: Apache-2.0
"""문자열 식의 정적 SQL 복원 — 리터럴·연결·f-string·``%``/``.format`` 포맷·이름 참조.

- 모듈 수준 상수(``SQL_COUNT = "SELECT ..."``)와 함수 안에서 한 번만 대입된 지역 변수
  (``query = "..."``)를 이름으로 해석한다. 여러 번 대입되거나 다른 값으로 바뀌는 이름은 모호하므로
  해석하지 않는다(값을 지어내지 않음).
- ``textwrap.dedent('''…''')``·``inspect.cleandoc(…)``·``"…".strip()`` 같은 문자열 정리 호출은
  인자/수신자를 그대로 SQL 로 본다(공백만 달라짐).
- ``"… {} …".format(x)`` 는 수신자 문자열 — 포맷 필드는 SqlParser 가 동적 자리로 처리한다.
- 알 수 없는 부분은 ``DYNAMIC_PLACEHOLDER`` 로 채워, 파서가 그 자리의 테이블을 버리게 한다.
"""

from __future__ import annotations

import ast

from python_source_analyzer.sql_parser import DYNAMIC_PLACEHOLDER

# 값은 그대로 두고 공백/들여쓰기만 정리하는 호출(첫 인자가 SQL)
#   sqlalchemy.text("…") / psycopg2.sql.SQL("…") 도 SQL 문자열을 감싸기만 한다.
_PASSTHROUGH_FUNCS = {"dedent", "cleandoc", "text", "SQL"}
# 문자열 메서드 중 SQL 텍스트(테이블 이름)를 바꾸지 않는 것(수신자가 SQL)
_PASSTHROUGH_METHODS = {"strip", "lstrip", "rstrip", "format", "format_map"}

_FUNC_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _single_assignments(nodes) -> dict[str, ast.expr]:
    """노드들 중 ``name = 식`` 으로 정확히 한 번만 대입된 이름 → 식(그 외 대입/재대입은 모호)."""
    exprs: dict[str, ast.expr] = {}
    ambiguous: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    if t.id in exprs or len(node.targets) > 1:
                        ambiguous.add(t.id)
                    exprs[t.id] = node.value
                else:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name):
                            ambiguous.add(n.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.value is None:
                continue
            if node.target.id in exprs:
                ambiguous.add(node.target.id)
            exprs[node.target.id] = node.value
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            ambiguous.add(node.target.id)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            for n in ast.walk(node.target):
                if isinstance(n, ast.Name):
                    ambiguous.add(n.id)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    for n in ast.walk(item.optional_vars):
                        if isinstance(n, ast.Name):
                            ambiguous.add(n.id)
        elif isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            ambiguous.add(node.target.id)
    for name in ambiguous:
        exprs.pop(name, None)
    return exprs


class StringScope:
    """이름 → 문자열 값 해석기(함수 지역 단일 대입 > 모듈 상수)."""

    def __init__(self, names: dict[str, ast.expr] | None = None,
                 parent: "StringScope | None" = None, shadowed: set[str] | None = None) -> None:
        self._names = names or {}
        self._parent = parent
        # 함수 안에서 대입되지만 모호한 이름 — 모듈 상수로 넘어가지 않는다
        self._shadowed = shadowed or set()
        self._resolving: set[str] = set()

    @classmethod
    def for_module(cls, tree: ast.Module) -> "StringScope":
        """모듈 최상위의 단일 대입 상수로 만든 루트 스코프."""
        return cls(_single_assignments(tree.body))

    def for_class(self, class_node: ast.ClassDef) -> "StringScope":
        """클래스 본문 상수(``SCHEMA = "dw"``) — 클래스 본문의 식에서만 보인다(메서드는 for_function)."""
        return StringScope(_single_assignments(class_node.body), self)

    def for_function(self, func_node: ast.AST) -> "StringScope":
        """함수 지역 스코프 — 단일 대입 지역 변수는 해석하고, 그 밖에 대입되는 이름·인자는 바깥 상수를 가린다."""
        own = list(_iter_own(func_node))
        names = _single_assignments(own)
        assigned: set[str] = set()
        for node in own:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                assigned.add(node.id)
        args = getattr(func_node, "args", None)
        if args is not None:
            for a in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if a is not None:
                    assigned.add(a.arg)
        return StringScope(names, self, assigned - set(names))

    def lookup(self, name: str) -> str | None:
        """이름의 정적 문자열 값(지역 → 바깥 스코프 순). 순환 참조·가려진 이름·미해결이면 None."""
        if name in self._names:
            if name in self._resolving:
                return None
            self._resolving.add(name)
            try:
                return self.resolve(self._names[name])
            finally:
                self._resolving.discard(name)
        if name in self._shadowed or self._parent is None:
            return None
        return self._parent.lookup(name)

    def resolve(self, node: ast.expr) -> str | None:
        """식 전체가 정적 문자열일 때만 값(일부라도 모르면 None)."""
        sql = self.static_sql(node)
        if sql is None or DYNAMIC_PLACEHOLDER in sql:
            return None
        return sql

    def static_sql(self, node: ast.expr) -> str | None:
        """SQL 텍스트 복원(동적 부분은 placeholder). 정적 문자열 조각이 없으면 None."""
        parts: list[str] = []
        has_static = False

        def walk(n: ast.expr) -> None:
            nonlocal has_static
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                parts.append(n.value)
                has_static = True
            elif isinstance(n, ast.JoinedStr):
                for v in n.values:
                    if isinstance(v, ast.FormattedValue):
                        # 정적으로 해석되는 이름(f"UPDATE {ORDERS} …", ORDERS = "shop.orders")은
                        # ``+`` 연결과 같게 값으로 채운다(서식 지정·!r 변환은 값이 달라지므로 제외).
                        val = (self.lookup(v.value.id)
                               if isinstance(v.value, ast.Name) and v.format_spec is None
                               and v.conversion in (-1, ord("s")) else None)
                        if val is not None:
                            parts.append(val)
                            has_static = True
                        else:
                            # 모르는 필드는 붙여 쓴다 — f"users_{sfx}" 는 이름 자체가 동적이다.
                            parts.append(DYNAMIC_PLACEHOLDER)
                    else:
                        walk(v)
            elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
                walk(n.left)
                walk(n.right)
            elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod) and _is_str_like(n.left):
                walk(n.left)  # "... FROM %s t" % tbl — %s 는 파서가 동적 위치로 처리
            elif isinstance(n, ast.Name) and (val := self.lookup(n.id)) is not None:
                parts.append(val)
                has_static = True
            elif isinstance(n, ast.Call) and _passthrough_arg(n) is not None:
                walk(_passthrough_arg(n))
            else:
                parts.append(f" {DYNAMIC_PLACEHOLDER} ")

        walk(node)
        if not has_static:
            return None
        return "".join(parts)


def _is_str_like(n: ast.expr) -> bool:
    """``%`` 포맷의 왼쪽 피연산자가 될 수 있는 식(문자열 리터럴·이름·호출)인지."""
    return (isinstance(n, ast.Constant) and isinstance(n.value, str)) or isinstance(n, (ast.Name, ast.Call))


def _passthrough_arg(call: ast.Call) -> ast.expr | None:
    """``dedent(x)``/``textwrap.dedent(x)``/``cleandoc(x)`` → x, ``x.strip()``/``x.format(..)`` → x."""
    f = call.func
    name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
    if name in _PASSTHROUGH_FUNCS and call.args:
        return call.args[0]
    if isinstance(f, ast.Attribute) and f.attr in _PASSTHROUGH_METHODS:
        return f.value
    return None


def _iter_own(func_node: ast.AST):
    """함수 본문 노드(중첩 함수/클래스/람다 제외)를 대략 소스 순서로."""
    stack = list(reversed(list(ast.iter_child_nodes(func_node))))
    while stack:
        node = stack.pop()
        if isinstance(node, _FUNC_TYPES):
            continue
        yield node
        stack.extend(reversed(list(ast.iter_child_nodes(node))))
