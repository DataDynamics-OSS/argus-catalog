# SPDX-License-Identifier: Apache-2.0
"""Java 문자열 처리 공용 유틸 — 텍스트 블록 정규화, 이스케이프 해제, 문자열 상수 해석.

- ``normalize_text_blocks``: javalang(Java 8 문법)은 Java 15 텍스트 블록(``\"\"\"``)을 토크나이즈하지
  못해 파일 전체의 AST 분석이 실패하고, 정규식(``"([^"]+)"``)도 텍스트 블록을 잡지 못한다. 분석 전에
  텍스트 블록을 같은 값의 일반 문자열 리터럴로 바꾼다(줄 수는 리터럴 뒤 공백 줄바꿈으로 보존).
- ``unescape_java``: 리터럴 원문(``\\n``, ``\\"`` 등)을 실제 문자로 — SQL 파서가 ``\\n`` 을 보지 않도록.
- ``ConstantResolver``: ``@Table(name = Tables.ORDERS)``·``createQuery(FIND_ALL)`` 처럼 상수를 참조하는
  식을 같은 파일(및 스캐너가 넘긴 프로젝트 전역 단순 상수)에서 해석한다. 해석 못 하면 None.
"""

from __future__ import annotations

import re

import javalang

# 동적 SQL(문자열 연결의 변수·메서드 호출 등)에서 정적으로 알 수 없는 부분의 자리표시자.
# SqlParser 는 이 이름이 들어간 테이블을 결과에서 버린다 — ``"FROM " + table + " t"`` 의
# 별칭 ``t`` 를 테이블로 오인하지 않기 위함.
DYNAMIC_PLACEHOLDER = "__dynamic_sql__"

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "s": " ",
            '"': '"', "'": "'", "\\": "\\"}
# 8진 이스케이프(JLS 3.10.7): 첫 자리가 0-3 일 때만 3자리, 4-7 이면 최대 2자리(\477 = \47 + "7")
_RE_ESCAPE = re.compile(r"\\(u+[0-9a-fA-F]{4}|[0-3][0-7]{2}|[0-7]{1,2}|.)", re.DOTALL)


def unescape_java(text: str) -> str:
    """Java 문자열 리터럴 본문의 이스케이프 시퀀스를 해제한다."""
    if "\\" not in text:
        return text

    def sub(m: re.Match) -> str:
        e = m.group(1)
        if e[0] == "u":
            return chr(int(e.lstrip("u"), 16))
        if e[0] in "01234567":
            return chr(int(e, 8))
        return _ESCAPES.get(e, e)

    return _RE_ESCAPE.sub(sub, text)


def unquote_java(value: str | None) -> str | None:
    """``"..."`` 형태 리터럴 토큰에서 따옴표를 벗기고 이스케이프를 해제한다(문자열이 아니면 None)."""
    if value and len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return unescape_java(value[1:-1])
    return None


# ----------------------------------------------------------------------------- 텍스트 블록

def _text_block_content(raw: str) -> str:
    """텍스트 블록 원문(여는 ``\"\"\"`` 다음 줄바꿈 이후 ~ 닫는 ``\"\"\"`` 직전)의 값을 JLS 규칙대로 계산.

    결과는 '이스케이프 해제 전' 원문이다(호출 측이 일반 리터럴로 다시 감싼다).
    """
    lines = raw.split("\n")
    # 닫는 구분자가 단독 줄이면(공백만) 그 줄도 들여쓰기 계산에 포함되고 마지막 줄바꿈은 유지된다.
    significant = [ln for ln in lines[:-1] if ln.strip()] + [lines[-1]]
    indent = min((len(ln) - len(ln.lstrip(" \t")) for ln in significant), default=0)
    out = [ln[indent:].rstrip(" \t") if ln.strip() else "" for ln in lines]
    return "\n".join(out)


def _to_string_literal(content: str) -> str:
    """텍스트 블록 값(이스케이프 원문 포함)을 한 줄짜리 일반 문자열 리터럴로 바꾼다."""
    buf: list[str] = []
    i, n = 0, len(content)
    while i < n:
        c = content[i]
        if c == "\\" and i + 1 < n:
            nxt = content[i + 1]
            if nxt == "\n":          # 줄 연결(\<줄바꿈>) — 줄바꿈 없이 이어 붙인다
                i += 2
                continue
            buf.append(content[i:i + 2])
            i += 2
            continue
        if c == '"':
            buf.append('\\"')
        elif c == "\n":
            buf.append("\\n")
        elif c == "\r":
            pass
        else:
            buf.append(c)
        i += 1
    return '"' + "".join(buf) + '"'


def normalize_text_blocks(source: str) -> str:
    """소스의 텍스트 블록을 일반 문자열 리터럴로 치환한다(주석·일반 문자열/문자 리터럴은 건너뜀).

    줄 번호가 바뀌지 않도록, 텍스트 블록이 차지하던 줄바꿈 수만큼 리터럴 '뒤'에 줄바꿈을 넣는다
    (토큰 사이 공백이므로 문법상 무해).
    """
    if '"""' not in source:
        return source
    out: list[str] = []
    i, n = 0, len(source)
    start = 0
    while i < n:
        c = source[i]
        if source.startswith("//", i):
            j = source.find("\n", i)
            i = n if j < 0 else j
            continue
        if source.startswith("/*", i):
            j = source.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if source.startswith('"""', i):
            # 여는 구분자 뒤에는 공백 후 줄바꿈이 와야 한다
            k = i + 3
            while k < n and source[k] in " \t\f":
                k += 1
            if k < n and source[k] == "\r":
                k += 1
            if k >= n or source[k] != "\n":
                i += 3
                continue
            body_start = k + 1
            j = body_start
            while j < n:
                if source[j] == "\\":
                    j += 2
                    continue
                if source.startswith('"""', j):
                    break
                j += 1
            if j >= n:
                break  # 닫히지 않은 텍스트 블록 — 그대로 둔다
            raw = source[body_start:j].replace("\r\n", "\n")
            literal = _to_string_literal(_text_block_content(raw))
            out.append(source[start:i])
            out.append(literal)
            out.append("\n" * source.count("\n", i, j + 3))
            i = start = j + 3
            continue
        if c in "\"'":
            j = i + 1
            while j < n and source[j] != c and source[j] != "\n":
                j += 2 if source[j] == "\\" else 1
            i = j + 1
            continue
        i += 1
    out.append(source[start:])
    return "".join(out)


# ----------------------------------------------------------------------------- 상수 해석

# 스캐너 사전 수집용(정규식): static final String X = "...";  / 인터페이스의 String X = "...";
_RE_STATIC_CONST = re.compile(
    r'\b(?:static\s+final|final\s+static)\s+String\s+(\w+)\s*=\s*"((?:[^"\\\n]|\\.)*)"\s*;'
)
_RE_IFACE_CONST = re.compile(r'^\s*(?:public\s+)?String\s+(\w+)\s*=\s*"((?:[^"\\\n]|\\.)*)"\s*;',
                             re.MULTILINE)
_RE_TOP_TYPE = re.compile(r"\b(class|interface|enum)\s+(\w+)")


def collect_simple_constants(source: str, type_name: str | None = None) -> dict[str, str]:
    """정규식으로 ``{Type.FIELD: 값, FIELD: 값}`` 을 모은다(파일 단위, 단순 리터럴 상수만).

    ``type_name`` 이 없으면 소스의 첫 타입 선언 이름을 쓴다. 중첩 타입은 구분하지 않는다.
    """
    source = normalize_text_blocks(source)
    if type_name is None:
        m = _RE_TOP_TYPE.search(source)
        type_name = m.group(2) if m else ""
    is_iface = bool(re.search(r"\binterface\s+" + re.escape(type_name) + r"\b", source)) if type_name else False
    found: dict[str, str] = {}
    pairs = list(_RE_STATIC_CONST.finditer(source))
    if is_iface:
        pairs += list(_RE_IFACE_CONST.finditer(source))
    for m in pairs:
        name, val = m.group(1), unescape_java(m.group(2))
        found[name] = val
        if type_name:
            found[f"{type_name}.{name}"] = val
    # 같은 파일 상수끼리의 연결(GROUPS = PREFIX + "groups")도 해석 — 모든 조각을 알 때만
    exprs = [(m.group(1), m.group(2)) for m in _RE_STATIC_CONST_EXPR.finditer(source)]
    if is_iface:
        exprs += [(m.group(1), m.group(2)) for m in _RE_IFACE_CONST_EXPR.finditer(source)]
    for _ in range(5):  # 상수가 다른 연결 상수를 참조하는 경우를 위해 몇 차례 반복
        progressed = False
        for name, expr in exprs:
            if name in found:
                continue
            val = _concat_value(expr, found, type_name)
            if val is not None:
                found[name] = val
                if type_name:
                    found[f"{type_name}.{name}"] = val
                progressed = True
        if not progressed:
            break
    return found


# 연결식 상수: static final String X = A + "b" + Type.C;
_CONCAT_EXPR = r'((?:\s*(?:"(?:[^"\\\n]|\\.)*"|[A-Za-z_][\w.]*)\s*\+)+\s*(?:"(?:[^"\\\n]|\\.)*"|[A-Za-z_][\w.]*))\s*;'
_RE_STATIC_CONST_EXPR = re.compile(
    r'\b(?:static\s+final|final\s+static)\s+String\s+(\w+)\s*=' + _CONCAT_EXPR
)
_RE_IFACE_CONST_EXPR = re.compile(r'^\s*(?:public\s+)?String\s+(\w+)\s*=' + _CONCAT_EXPR, re.MULTILINE)
_RE_CONCAT_PART = re.compile(r'"((?:[^"\\\n]|\\.)*)"|([A-Za-z_][\w.]*)')


def _concat_value(expr: str, known: dict[str, str], type_name: str | None) -> str | None:
    """``A + "b" + Type.C`` 연결식을 ``known`` 상수로 계산한다. 모르는 조각이 하나라도 있으면 None."""
    out: list[str] = []
    for m in _RE_CONCAT_PART.finditer(expr):
        if m.group(1) is not None:
            out.append(unescape_java(m.group(1)))
            continue
        ref = m.group(2)
        val = known.get(ref)
        if val is None and type_name and ref.startswith(type_name + "."):
            val = known.get(ref[len(type_name) + 1:])
        if val is None:
            return None
        out.append(val)
    return "".join(out)


def _is_string_type(t) -> bool:
    """javalang 타입 노드가 ``String``/``java.lang.String`` 인지."""
    return isinstance(t, javalang.tree.ReferenceType) and t.name in ("String", "java.lang.String")


def _assign_target_name(target) -> str | None:
    """대입 대상 ``x`` / ``this.x`` / ``obj.x`` 의 마지막 이름(그 외 None)."""
    if isinstance(target, javalang.tree.MemberReference):
        return target.member
    if isinstance(target, javalang.tree.This):
        for sel in reversed(target.selectors or []):
            if isinstance(sel, javalang.tree.MemberReference):
                return sel.member
    return None


# 한 호출 인자에서 만들 후보 SQL 조합 수 상한(지역 변수 여러 개의 대입 값 곱)
_MAX_CANDIDATES = 32


class ConstantResolver:
    """javalang AST 의 문자열 식을 값으로 해석한다(리터럴, + 연결, 같은 파일/전역 상수 참조)."""

    def __init__(self, tree=None, external: dict[str, str] | None = None) -> None:
        self._external = external or {}
        self._exprs: dict[str, object] = {}   # 키(FIELD / Type.FIELD / Outer.Inner.FIELD) → 초기화 식
        self._ambiguous: set[str] = set()
        # 현재 메서드의 지역 문자열 변수(이름 → 해석된 값, 알 수 없으면 None) — 호출자가 설정
        self.locals: dict[str, str | None] = {}
        # 현재 메서드에서 지역 변수에 대입된 '모든' 값(흐름 무관) — ``begin_method`` 가 채운다.
        # ``String sql = A; if (c) { sql = B; } jdbc.query(sql)`` 의 A·B 를 모두 후보로 보기 위함.
        self.local_alts: dict[str, list[str]] = {}
        self._assigned: set[str] = set()       # 파일 어딘가에서 대입되는 이름(필드 재대입 판단용)
        if tree is not None:
            for _, node in tree.filter(javalang.tree.Assignment):
                name = _assign_target_name(node.expressionl)
                if name:
                    self._assigned.add(name)
            for type_decl in tree.types or []:
                self._collect(type_decl, [])

    def _collect(self, type_decl, outer: list[str]) -> None:
        """타입(중첩 포함)의 문자열 필드 초기화 식을 ``FIELD``·``Type.FIELD``·``Outer.Inner.FIELD`` 키로 모은다.

        같은 키가 서로 다른 초기화 식으로 두 번 이상 나오면 모호(``_ambiguous``)로 표시한다.
        """
        names = outer + [type_decl.name]
        is_iface = isinstance(type_decl, javalang.tree.InterfaceDeclaration)
        for member in getattr(type_decl, "body", None) or []:
            if isinstance(member, javalang.tree.FieldDeclaration):
                mods = member.modifiers or set()
                if not _is_string_type(member.type):
                    continue
                # 인터페이스 상수·final 필드(static 여부 무관 — ``private final String insertSql = ..``),
                # 그리고 파일 안에서 다시 대입되지 않는 일반 필드는 초기값으로 해석한다.
                if not (is_iface or "final" in mods):
                    if any(d.name in self._assigned for d in member.declarators):
                        continue
                for d in member.declarators:
                    if d.initializer is None:
                        continue
                    keys = [d.name] + [".".join(names[k:] + [d.name]) for k in range(len(names))]
                    for key in keys:
                        if key in self._exprs and self._exprs[key] is not d.initializer:
                            self._ambiguous.add(key)
                        self._exprs[key] = d.initializer
            elif isinstance(member, (javalang.tree.ClassDeclaration,
                                     javalang.tree.InterfaceDeclaration)):
                self._collect(member, names)

    def lookup(self, qualifier: str | None, member: str, _depth: int = 0) -> str | None:
        """``qualifier.member`` 상수 값. 한정자 없는 이름은 지역 변수를 먼저 보고, 그다음 같은 파일 →
        전역 상수 순으로 찾는다. 모호하거나 찾지 못하면 None."""
        q = (qualifier or "").strip()
        if not q and member in self.locals:
            # 지역 변수가 같은 이름의 필드를 가린다(값을 모르면 None — 필드로 넘어가지 않는다)
            return self.locals[member]
        candidates = []
        if q:
            parts = q.split(".")
            # 패키지가 붙은 정규화 이름(com.x.Tables.ORDERS)도 뒤에서부터 맞춰 본다
            candidates = [".".join(parts[k:] + [member]) for k in range(len(parts))]
        else:
            candidates = [member]
        for key in candidates:
            if key in self._ambiguous:
                return None
            expr = self._exprs.get(key)
            if expr is not None and _depth < 10:
                return self.resolve(expr, _depth + 1)
        for key in candidates:
            if key in self._external:
                return self._external[key]
        return None

    def track_local(self, node) -> None:
        """지역 변수 선언/대입 하나를 ``locals`` 에 반영한다(소스 순서대로 호출).

        ``String query = "..."; jdbc.query(query)``·``em.createQuery(q)`` 처럼 이름과 무관하게
        지역 문자열 변수로 넘긴 SQL 을 해석하기 위함. 문자열이 아닌 지역 변수는 None 으로 가린다.
        """
        local = self.locals
        if isinstance(node, javalang.tree.LocalVariableDeclaration):
            is_str = _is_string_type(node.type) or getattr(node.type, "name", "") == "var"
            for d in node.declarators:
                local[d.name] = (
                    self.resolve_sql(d.initializer)
                    if is_str and d.initializer is not None else None
                )
                self._add_alt(d.name)
            return
        if not isinstance(node, javalang.tree.Assignment):
            return
        target = node.expressionl
        if not (isinstance(target, javalang.tree.MemberReference) and not target.qualifier
                and not target.selectors and target.member in local):
            return
        name = target.member
        if node.type == "=":
            local[name] = self.resolve_sql(node.value)
        elif node.type == "+=":
            prev = local.get(name)
            add = self.resolve(node.value)
            if prev is not None:
                local[name] = prev + (add if add is not None else f" {DYNAMIC_PLACEHOLDER} ")
        else:
            local[name] = None
        self._add_alt(name)

    def _add_alt(self, name: str) -> None:
        """지역 변수의 현재 값을 후보 목록(``local_alts``)에 중복 없이 추가한다."""
        val = self.locals.get(name)
        if val is None:
            return
        alts = self.local_alts.setdefault(name, [])
        if val not in alts:
            alts.append(val)

    def begin_method(self, method) -> None:
        """메서드 분석 시작 — 지역 변수에 대입되는 모든 값을 미리 모은다(흐름 무관 후보 집합).

        분기(``if``)·반복문에서 다시 대입되는 SQL 변수는 '마지막 대입'만 보면 앞의 값이 누락된다.
        호출 지점에서 ``resolve_sql_candidates`` 가 이 후보들을 모두 돌려준다(보수적 합집합 —
        결과는 메서드 단위 (테이블, 접근) 행이므로 같은 메서드 안의 다른 호출 값이 섞여도 무해).
        """
        self.locals = {}
        self.local_alts = {}
        for _, node in method:
            if isinstance(node, (javalang.tree.LocalVariableDeclaration, javalang.tree.Assignment)):
                self.track_local(node)
        self.locals = {}

    def end_method(self) -> None:
        """메서드 분석 종료 — 지역 변수 상태를 비운다."""
        self.locals = {}
        self.local_alts = {}

    def resolve_sql_candidates(self, expr) -> list[str]:
        """``resolve_sql`` 의 후보 버전 — 삼항식의 양쪽, 지역 변수의 모든 대입 값을 조합한다."""
        out: list[str] = []

        def add(v: str | None) -> None:
            if v is not None and v not in out:
                out.append(v)

        if isinstance(expr, javalang.tree.TernaryExpression):
            for branch in (expr.if_true, expr.if_false):
                for v in self.resolve_sql_candidates(branch):
                    add(v)
            return out

        names: list[str] = []
        if self.local_alts:
            for _, n in expr:
                if (isinstance(n, javalang.tree.MemberReference) and not n.qualifier
                        and not n.selectors and n.member in self.local_alts
                        and n.member not in names):
                    names.append(n.member)
        add(self.resolve_sql(expr))
        if not names:
            return out
        combos: list[dict[str, str]] = [{}]
        for name in names:
            combos = [{**c, name: v} for c in combos for v in self.local_alts[name]][:_MAX_CANDIDATES]
        saved = self.locals
        try:
            for combo in combos:
                self.locals = {**saved, **combo}
                add(self.resolve_sql(expr))
        finally:
            self.locals = saved
        return out

    def resolve(self, expr, _depth: int = 0) -> str | None:
        """식 전체를 해석한다 — 일부라도 알 수 없으면 None."""
        if isinstance(expr, javalang.tree.Literal):
            if expr.selectors:
                return None   # "abc".getBytes() 등 — 문자열 값 자체가 아니다
            return unquote_java(expr.value)
        if isinstance(expr, javalang.tree.MemberReference):
            if expr.selectors:
                return None
            return self.lookup(expr.qualifier, expr.member, _depth)
        if isinstance(expr, javalang.tree.BinaryOperation) and expr.operator == "+":
            left = self.resolve(expr.operandl, _depth)
            right = self.resolve(expr.operandr, _depth)
            if left is None or right is None:
                return None
            return left + right
        return None

    def resolve_sql(self, expr) -> str | None:
        """SQL 인자 해석 — 연결식의 알 수 없는 부분은 ``DYNAMIC_PLACEHOLDER`` 로 채운다.

        정적 문자열 조각이 하나도 없으면 None(변수 하나만 넘긴 경우 등).
        """
        full = self.resolve(expr)
        if full is not None:
            return full
        if not isinstance(expr, javalang.tree.BinaryOperation):
            return None
        parts: list[str] = []
        has_static = False

        def walk(e) -> None:
            nonlocal has_static
            if isinstance(e, javalang.tree.BinaryOperation) and e.operator == "+":
                walk(e.operandl)
                walk(e.operandr)
                return
            val = self.resolve(e)
            if val is not None:
                parts.append(val)
                has_static = True
            else:
                parts.append(f" {DYNAMIC_PLACEHOLDER} ")

        walk(expr)
        return "".join(parts) if has_static else None
