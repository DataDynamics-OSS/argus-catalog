# SPDX-License-Identifier: Apache-2.0
"""정규식 기반 JPA 패턴 추출.

javalang AST 파싱이 실패한 파일(예: javalang 이 모르는 최신 Java 문법)의 대체 결과로만 쓰인다
(``ResultMerger`` — AST 성공 시 정규식 결과는 버림).
"""

from __future__ import annotations

import logging
import re

from java_source_analyzer.java_strings import (
    collect_simple_constants,
    normalize_text_blocks,
    unescape_java,
)
from java_source_analyzer.jpa.sql_parser import SqlParser, looks_like_sql
from java_source_analyzer.models import FileAnalysisResult, RawMapping

logger = logging.getLogger(__name__)

# Package declaration
_RE_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)

# Import detection
_RE_JAVAX_IMPORT = re.compile(r"import\s+javax\.persistence\.")
_RE_JAKARTA_IMPORT = re.compile(r"import\s+jakarta\.persistence\.")
_RE_HIBERNATE_IMPORT = re.compile(r"import\s+org\.hibernate\.")

# @Entity on a class
_RE_ENTITY_CLASS = re.compile(
    # 어노테이션 인자의 한 단계 중괄호({@Index(..)})는 허용, 클래스 본문 '{' 에서는 멈춘다
    r"@Entity\b(?:[^{]|\{[^{}]*\})*?(?:public\s+|protected\s+|private\s+)?(?:abstract\s+)?class\s+(\w+)",
    re.DOTALL,
)

# 테이블 지정 어노테이션의 여는 괄호 위치. ``name`` 은 반드시 괄호 균형을 맞춰 최상위 인자에서만
# 꺼낸다(_top_level_names) — ``[^)]*?name=`` 식 정규식은 ``@UniqueConstraint(name=..)``·
# ``@JoinColumn(name=..)``·``@Index(name=..)`` 같은 중첩 어노테이션의 name 을 테이블로 오인한다.
#   '@' 바로 뒤(또는 패키지 접두어 뒤)에 이름이 와야 하므로 @JoinTable 이 @Table 로 잡히지 않는다.
#   정규화된 이름(@javax.persistence.Table)도 허용.
_RE_TABLE = re.compile(r"@(?:[\w.]+\.)?Table\s*\(")
_RE_SECONDARY_TABLE = re.compile(r"@(?:[\w.]+\.)?SecondaryTable\s*\(")
_RE_JOIN_TABLE = re.compile(r"@(?:[\w.]+\.)?JoinTable\s*\(")
_RE_COLLECTION_TABLE = re.compile(r"@(?:[\w.]+\.)?CollectionTable\s*\(")

# 최상위 인자 하나: ``key = "..."`` 또는 ``key = Tables.ORDERS``(상수 참조)
_RE_KV_ARG = re.compile(r'^\s*(\w+)\s*=\s*(.+?)\s*$', re.DOTALL)
_RE_STR_LIT = re.compile(r'^"((?:[^"\\]|\\.)*)"$', re.DOTALL)
_RE_CONST_REF = re.compile(r'^[A-Za-z_][\w.]*$')
# 문자열 리터럴 하나(이스케이프 고려) — 쿼리 정규식의 캡처 그룹
_STR = r'"((?:[^"\\]|\\.)+)"'


def _top_level_args(source: str, open_paren: int) -> list[str]:
    """``source[open_paren]`` 의 '(' 에 대응하는 어노테이션 인자를 최상위 콤마로 나눠 반환한다.

    중첩된 괄호/중괄호(``@JoinColumn(...)``, ``{@Index(...), ...}``) 안의 내용은 인자 경계로
    보지 않으며, 문자열·문자 리터럴과 주석 안의 괄호/콤마는 무시한다. 닫는 괄호가 없으면 빈 목록.
    """
    args: list[str] = []
    buf: list[str] = []
    depth = 0
    i, n = open_paren + 1, len(source)
    while i < n:
        c = source[i]
        if c in "\"'":
            # 문자열/문자 리터럴 — 이스케이프를 고려해 통째로 건너뛴다(최상위면 값으로 보존).
            j = i + 1
            while j < n and source[j] != c:
                j += 2 if source[j] == "\\" else 1
            if depth == 0:
                buf.append(source[i:j + 1])
            i = j + 1
            continue
        if source.startswith("//", i):
            j = source.find("\n", i)
            i = n if j < 0 else j
            continue
        if source.startswith("/*", i):
            j = source.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "({":
            depth += 1
        elif c in ")}":
            if depth == 0:
                args.append("".join(buf))
                return args
            depth -= 1
        elif c == "," and depth == 0:
            args.append("".join(buf))
            buf = []
            i += 1
            continue
        if depth == 0 and c not in ")}":
            buf.append(c)
        i += 1
    return []


def _matching_paren(source: str, open_paren: int) -> int:
    """``source[open_paren]`` 의 '(' 에 대응하는 ')' 다음 위치(문자열·주석 고려). 없으면 -1."""
    depth = 0
    i, n = open_paren, len(source)
    while i < n:
        c = source[i]
        if c in "\"'":
            j = i + 1
            while j < n and source[j] != c:
                j += 2 if source[j] == "\\" else 1
            i = j + 1
            continue
        if source.startswith("//", i):
            j = source.find("\n", i)
            i = n if j < 0 else j
            continue
        if source.startswith("/*", i):
            j = source.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _resolve_arg_value(raw: str, constants: dict[str, str]) -> str | None:
    """어노테이션 인자 값 원문 → 문자열. 리터럴(+ 연결)과 상수 참조만 해석하고, 나머지는 None."""
    # 문자열 리터럴 밖의 '+' 로만 나눈다
    pieces: list[str] = []
    buf: list[str] = []
    i, n = 0, len(raw)
    while i < n:
        c = raw[i]
        if c == '"':
            j = i + 1
            while j < n and raw[j] != '"':
                j += 2 if raw[j] == "\\" else 1
            buf.append(raw[i:j + 1])
            i = j + 1
            continue
        if c == "+":
            pieces.append("".join(buf).strip())
            buf = []
        else:
            buf.append(c)
        i += 1
    pieces.append("".join(buf).strip())
    out: list[str] = []
    for piece in pieces:
        lit = _RE_STR_LIT.match(piece)
        if lit:
            out.append(unescape_java(lit.group(1)))
            continue
        if _RE_CONST_REF.match(piece):
            parts = piece.split(".")
            # 정규화 이름(com.x.Tables.ORDERS)은 뒤에서부터 맞춰 본다
            val = next((constants[".".join(parts[k:])] for k in range(len(parts))
                        if ".".join(parts[k:]) in constants), None)
            if val is None:
                return None
            out.append(val)
            continue
        return None
    return "".join(out) if out else None


def _annotation_kv(source: str, open_paren: int, constants: dict[str, str]) -> dict[str, str | None]:
    """어노테이션 최상위 ``key = value`` 인자 사전(값은 해석된 문자열, 해석 불가면 None).

    단일 값 형식(``@Table("t")``)은 ``value`` 키로 넣는다.
    """
    kv: dict[str, str | None] = {}
    args = _top_level_args(source, open_paren)
    for arg in args:
        m = _RE_KV_ARG.match(arg)
        if m and not arg.lstrip().startswith('"'):
            kv[m.group(1)] = _resolve_arg_value(m.group(2), constants)
        elif len(args) == 1 and arg.strip():
            kv["value"] = _resolve_arg_value(arg, constants)
    return kv


def _qualified(kv: dict[str, str | None], name: str | None) -> str | None:
    """``catalog.schema.name`` 조합(없는 부분 생략). name 이 비면 None."""
    if not name:
        return None
    return ".".join(p for p in (kv.get("catalog"), kv.get("schema"), name) if p)


def _top_level_names(
    pattern: re.Pattern, source: str, constants: dict[str, str] | None = None,
) -> list[str]:
    """``pattern`` 어노테이션마다 최상위 ``name`` 값을 모은다(중첩 어노테이션의 name 제외).

    ``catalog``/``schema`` 가 있으면 ``catalog.schema.name`` 으로, ``name`` 이 상수 참조면 해석한 값으로.
    """
    names: list[str] = []
    for m in pattern.finditer(source):
        kv = _annotation_kv(source, m.end() - 1, constants or {})
        name = _qualified(kv, kv.get("name"))
        if name:
            names.append(name)
    return names


# @NamedQuery(... query = "...")
_RE_NAMED_QUERY = re.compile(
    r'@NamedQuery\s*\([^)]*?query\s*=\s*' + _STR,
    re.DOTALL,
)

# @NamedNativeQuery(... query = "...")
_RE_NAMED_NATIVE_QUERY = re.compile(
    r'@NamedNativeQuery\s*\([^)]*?query\s*=\s*' + _STR,
    re.DOTALL,
)

# createQuery("...") / createNativeQuery("...")
# 첫 인자가 리터럴 하나뿐일 때만(뒤에 + 연결이 오면 동적 SQL — 정적 조각만으로 오인하지 않는다)
_RE_CREATE_QUERY = re.compile(
    r'\b(?:createQuery|createSelectionQuery|createMutationQuery)\s*\(\s*' + _STR + r'\s*[,)]',
)
_RE_CREATE_NATIVE_QUERY = re.compile(
    r'\b(?:createNativeQuery|createSQLQuery|createNativeMutationQuery)\s*\(\s*' + _STR + r'\s*[,)]',
)
# Spring Data JPA 리포지토리 메서드의 @Query(...)
_RE_SPRING_QUERY = re.compile(r"@(?:[\w.]+\.)?Query\s*\(")
_RE_SPRING_DATA_IMPORT = re.compile(r"import\s+org\.springframework\.data\.jpa\.")
# @Entity(name = "...") 의 여는 괄호
_RE_ENTITY_ANNO = re.compile(r"@(?:[\w.]+\.)?Entity\s*\(")

# Class name extraction for context
_RE_CLASS_DECL = re.compile(
    r"(?:public\s+|protected\s+|private\s+)?(?:abstract\s+|final\s+)?class\s+(\w+)",
)

# Method name extraction for context
_RE_METHOD_DECL = re.compile(
    r"(?:public|protected|private)\s+[\w<>\[\],\s]+\s+(\w+)\s*\(",
)

# @Inheritance strategy
_RE_INHERITANCE = re.compile(
    r"@Inheritance\s*\(\s*strategy\s*=\s*InheritanceType\.(\w+)",
)


class JpaRegexAnalyzer:
    """정규식 기반 JPA 패턴 추출기(AST 실패 시 대체용)."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()
        # 스캐너가 프로젝트 전체에서 모은 단순 문자열 상수({Type.FIELD: 값}) — JpaAstAnalyzer 와 동일
        self.external_constants: dict[str, str] = {}

    def analyze(self, source_code: str, file_path: str) -> FileAnalysisResult:
        """정규식으로 JPA 테이블 매핑을 추출한다. 비어 있어도 항상 결과를 반환한다(None 아님)."""
        # 텍스트 블록을 일반 리터럴로(줄 수 보존) — 아래 문자열 정규식이 잡을 수 있도록
        source_code = normalize_text_blocks(source_code)

        # Package
        pkg_match = _RE_PACKAGE.search(source_code)
        package_name = pkg_match.group(1) if pkg_match else ""

        # Imports
        imports: list[str] = []
        has_javax = bool(_RE_JAVAX_IMPORT.search(source_code))
        has_jakarta = bool(_RE_JAKARTA_IMPORT.search(source_code))
        has_hibernate = bool(_RE_HIBERNATE_IMPORT.search(source_code))
        has_spring_data = bool(_RE_SPRING_DATA_IMPORT.search(source_code))

        if has_javax:
            imports.append("javax.persistence")
        if has_jakarta:
            imports.append("jakarta.persistence")
        if has_hibernate:
            imports.append("org.hibernate")

        # Check if this file uses JPA at all
        if not (has_javax or has_jakarta or has_hibernate or has_spring_data):
            return FileAnalysisResult(
                source_file=file_path,
                package_name=package_name,
                imports=imports,
            )

        framework = self._detect_framework(has_javax, has_jakarta, has_hibernate)
        mappings: list[RawMapping] = []
        entities: dict[str, str] = {}
        # 같은 파일 상수가 전역 상수보다 우선
        constants = {**self.external_constants, **collect_simple_constants(source_code)}

        # Find the primary class name for context
        class_name = self._find_primary_class(source_code)

        # @Table(name="...", schema="...") — 엔티티별로 처리(엔티티 이름 → 테이블 매핑도 기록)
        claimed_tables: set[int] = set()
        for m in _RE_ENTITY_CLASS.finditer(source_code):
            entity_class = m.group(1)
            block_start = self._annotation_block_start(source_code, m.start())
            block = (block_start, m.start(1))
            entity_name = entity_class
            em = _RE_ENTITY_ANNO.search(source_code, block[0], block[1])
            if em:
                ekv = _annotation_kv(source_code, em.end() - 1, constants)
                entity_name = ekv.get("name") or ekv.get("value") or entity_class
            table = None
            tm = _RE_TABLE.search(source_code, block[0], block[1])
            kv: dict[str, str | None] = {}
            if tm:
                claimed_tables.add(tm.start())
                kv = _annotation_kv(source_code, tm.end() - 1, constants)
                table = _qualified(kv, kv.get("name") or kv.get("value"))
            if table:
                annotation = "@Table"
            else:
                # 이름을 해석 못 하면 지어내지 않고 엔티티 이름(기본=클래스명)으로
                table = _qualified(kv, entity_name)
                annotation = "@Entity"
            entities[entity_name] = table
            mappings.append(RawMapping(
                table_name=table,
                class_or_method=entity_class,
                access_type="RW",
                framework=framework,
                annotation=annotation,
            ))

        # 엔티티 블록에 속하지 않은 @Table(드묾)
        for tm in _RE_TABLE.finditer(source_code):
            if tm.start() in claimed_tables:
                continue
            kv = _annotation_kv(source_code, tm.end() - 1, constants)
            table = _qualified(kv, kv.get("name"))
            if table:
                mappings.append(RawMapping(
                    table_name=table,
                    class_or_method=class_name,
                    access_type="RW",
                    framework=framework,
                    annotation="@Table",
                ))

        # @SecondaryTable / @JoinTable / @CollectionTable
        for pattern, anno in (
            (_RE_SECONDARY_TABLE, "@SecondaryTable"),
            (_RE_JOIN_TABLE, "@JoinTable"),
            (_RE_COLLECTION_TABLE, "@CollectionTable"),
        ):
            for table_name in _top_level_names(pattern, source_code, constants):
                mappings.append(RawMapping(
                    table_name=table_name,
                    class_or_method=class_name,
                    access_type="RW",
                    framework=framework,
                    annotation=anno,
                ))

        # @NamedQuery (JPQL) / @NamedNativeQuery (SQL)
        for pattern, is_jpql, anno in (
            (_RE_NAMED_QUERY, True, "@NamedQuery"),
            (_RE_NAMED_NATIVE_QUERY, False, "@NamedNativeQuery"),
        ):
            for m in pattern.finditer(source_code):
                query = unescape_java(m.group(1))
                for ref in self._sql_parser.parse(query, is_jpql=is_jpql):
                    mappings.append(RawMapping(
                        table_name=ref.table_name,
                        class_or_method=class_name,
                        access_type=ref.access_type,
                        framework=framework,
                        annotation=anno,
                        entity_ref=is_jpql,
                    ))

        # createQuery("...") (JPQL) / createNativeQuery("...") (SQL)
        for pattern, is_jpql, anno in (
            (_RE_CREATE_QUERY, True, "createQuery"),
            (_RE_CREATE_NATIVE_QUERY, False, "createNativeQuery"),
        ):
            for m in pattern.finditer(source_code):
                query = unescape_java(m.group(1))
                if not looks_like_sql(query):
                    continue
                method_ctx = self._find_enclosing_method(source_code, m.start())
                location = f"{class_name}.{method_ctx}" if method_ctx else class_name
                for ref in self._sql_parser.parse(query, is_jpql=is_jpql):
                    mappings.append(RawMapping(
                        table_name=ref.table_name,
                        class_or_method=location,
                        access_type=ref.access_type,
                        framework=framework,
                        annotation=anno,
                        entity_ref=is_jpql,
                    ))

        # Spring Data @Query(...) — nativeQuery = true 면 SQL, 아니면 JPQL
        for m in _RE_SPRING_QUERY.finditer(source_code):
            kv = _annotation_kv(source_code, m.end() - 1, constants)
            query = kv.get("value")
            if not query:
                continue
            args = _top_level_args(source_code, m.end() - 1)
            is_native = any(re.match(r"\s*nativeQuery\s*=\s*true\s*$", a) for a in args)
            method_ctx = self._find_next_method(source_code, m.end() - 1)
            location = f"{class_name}.{method_ctx}" if method_ctx else class_name
            for ref in self._sql_parser.parse(query, is_jpql=not is_native):
                mappings.append(RawMapping(
                    table_name=ref.table_name,
                    class_or_method=location,
                    access_type=ref.access_type,
                    framework=framework,
                    annotation="@Query",
                    entity_ref=not is_native,
                ))

        return FileAnalysisResult(
            source_file=file_path,
            package_name=package_name,
            imports=imports,
            mappings=mappings,
            entities=entities,
        )

    @staticmethod
    def _annotation_block_start(source: str, pos: int) -> int:
        """``pos``(@Entity) 가 속한 클래스 어노테이션 블록의 시작 — 괄호 밖의 직전 ``;``/``{``/``}`` 다음.

        ``@Table(indexes = {@Index(..)})`` 처럼 어노테이션 인자 안의 중괄호는 경계로 보지 않는다.
        """
        depth = 0
        for i in range(pos - 1, -1, -1):
            c = source[i]
            if c == ")":
                depth += 1
            elif c == "(":
                depth -= 1
            elif depth <= 0 and c in ";{}":
                return i + 1
        return 0

    @staticmethod
    def _find_next_method(source: str, open_paren: int) -> str | None:
        """어노테이션(여는 괄호 ``open_paren``) 뒤에 오는 메서드 선언 이름(``List<User> findAll(``)."""
        pos = _matching_paren(source, open_paren)
        if pos < 0:
            return None
        m = re.compile(r"(\w+)\s*\(").search(source, pos)
        # 다음 어노테이션(@Param 등) 인자 괄호를 건너뛰기 위해 '@' 직후 이름은 제외
        while m and source[max(0, m.start() - 1)] == "@":
            m = re.compile(r"(\w+)\s*\(").search(source, m.end())
        return m.group(1) if m else None

    def _detect_framework(
        self, has_javax: bool, has_jakarta: bool, has_hibernate: bool,
    ) -> str:
        """import 여부로 프레임워크 이름 결정(JPA/Hibernate, Hibernate, JPA)."""
        has_jpa = has_javax or has_jakarta
        if has_jpa and has_hibernate:
            return "JPA/Hibernate"
        if has_hibernate:
            return "Hibernate"
        return "JPA"

    def _find_primary_class(self, source_code: str) -> str:
        """소스의 대표 클래스 이름 — public 클래스 우선, 없으면 첫 클래스, 그것도 없으면 'Unknown'."""
        m = re.search(r"public\s+(?:abstract\s+)?class\s+(\w+)", source_code)
        if m:
            return m.group(1)
        m = _RE_CLASS_DECL.search(source_code)
        return m.group(1) if m else "Unknown"

    def _find_enclosing_method(self, source_code: str, position: int) -> str | None:
        """``position`` 앞의 가장 가까운(접근 제한자가 있는) 메서드 선언 이름 — 근사치."""
        preceding = source_code[:position]
        matches = list(_RE_METHOD_DECL.finditer(preceding))
        if matches:
            return matches[-1].group(1)
        return None
