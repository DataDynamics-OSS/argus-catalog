# SPDX-License-Identifier: Apache-2.0
"""MyBatis Java 어노테이션 분석기.

어노테이션 기반 매퍼(인터페이스/클래스 메서드의 @Select, @Insert, @Update, @Delete)에서
테이블 매핑을 추출한다. javalang AST 와 정규식을 모두 돌려 결과를 합친다(MyBatisResultMerger).
"""

from __future__ import annotations

import logging
import re

import javalang

from java_source_analyzer.java_strings import (
    DYNAMIC_PLACEHOLDER,
    ConstantResolver,
    normalize_text_blocks,
    unescape_java,
    unquote_java,
)
from java_source_analyzer.jpa.ast_analyzer import _simple_name
from java_source_analyzer.jpa.sql_parser import SqlParser
from java_source_analyzer.models import FileAnalysisResult, RawMapping
from java_source_analyzer.mybatis.xml_analyzer import clean_mybatis_sql

logger = logging.getLogger(__name__)

FRAMEWORK = "MyBatis"

# MyBatis SQL 어노테이션 → 기본 접근 유형
_MYBATIS_ANNOTATIONS: dict[str, str] = {
    "Select": "R",
    "Insert": "W",
    "Update": "W",
    "Delete": "W",
}

# Provider 어노테이션 — SQL 을 정적으로 알 수 없어 placeholder 행만 기록한다(AST 분석에서만)
_PROVIDER_ANNOTATIONS = {"SelectProvider", "InsertProvider", "UpdateProvider", "DeleteProvider"}

# Regex patterns for annotation-based MyBatis
_RE_MYBATIS_IMPORT = re.compile(r"import\s+org\.apache\.ibatis\.annotations\.")
_RE_MYBATIS_MAPPER = re.compile(r"@Mapper\b")

# 어노테이션 이름 앞의 패키지 접두어 — @org.apache.ibatis.annotations.Select 같은 FQN 도 허용
_FQN = r"(?:[\w$]+\.)*"

# Regex for @Select("SQL"), @Insert("SQL"), etc.
_RE_SELECT = re.compile(r'@' + _FQN + r'Select\s*\(\s*"((?:[^"\\]|\\.)+)"', re.DOTALL)
_RE_INSERT = re.compile(r'@' + _FQN + r'Insert\s*\(\s*"((?:[^"\\]|\\.)+)"', re.DOTALL)
_RE_UPDATE = re.compile(r'@' + _FQN + r'Update\s*\(\s*"((?:[^"\\]|\\.)+)"', re.DOTALL)
_RE_DELETE = re.compile(r'@' + _FQN + r'Delete\s*\(\s*"((?:[^"\\]|\\.)+)"', re.DOTALL)

# 여러 문자열 배열 형식: @Select({"SQL1", "SQL2"})
_RE_SELECT_MULTI = re.compile(r'@' + _FQN + r'Select\s*\(\s*\{([^}]+)\}', re.DOTALL)
_RE_INSERT_MULTI = re.compile(r'@' + _FQN + r'Insert\s*\(\s*\{([^}]+)\}', re.DOTALL)
_RE_UPDATE_MULTI = re.compile(r'@' + _FQN + r'Update\s*\(\s*\{([^}]+)\}', re.DOTALL)
_RE_DELETE_MULTI = re.compile(r'@' + _FQN + r'Delete\s*\(\s*\{([^}]+)\}', re.DOTALL)

_REGEX_MAP: dict[str, tuple[re.Pattern, re.Pattern]] = {
    "Select": (_RE_SELECT, _RE_SELECT_MULTI),
    "Insert": (_RE_INSERT, _RE_INSERT_MULTI),
    "Update": (_RE_UPDATE, _RE_UPDATE_MULTI),
    "Delete": (_RE_DELETE, _RE_DELETE_MULTI),
}

# 어노테이션 뒤 메서드 선언 이름(정규식 분석의 위치 추정용)
_RE_METHOD_DECL = re.compile(
    r"(?:public|protected|private)?\s*[\w<>\[\],\s]+\s+(\w+)\s*\(",
)


class MyBatisAnnotationAnalyzer:
    """Java 소스에서 MyBatis 어노테이션 기반 SQL 매핑을 추출한다."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()
        # 스캐너가 넘기는 프로젝트 전역 단순 문자열 상수({Type.FIELD: 값}) — SQL 상수 참조 해석용
        self.external_constants: dict[str, str] = {}
        self._resolver = ConstantResolver()

    def analyze_ast(self, source_code: str, file_path: str) -> FileAnalysisResult | None:
        """javalang AST 로 MyBatis 어노테이션을 분석한다(최상위 타입만). 파싱 실패 시 None."""
        try:
            # 텍스트 블록("""...""")은 javalang 이 토크나이즈하지 못하므로 일반 리터럴로 바꿔 파싱
            tree = javalang.parse.parse(normalize_text_blocks(source_code))
        except (javalang.parser.JavaSyntaxError, javalang.tokenizer.LexerError, Exception):
            logger.debug("javalang parse failed for %s", file_path)
            return None

        package_name = tree.package.name if tree.package else ""
        imports = [imp.path for imp in (tree.imports or [])]
        self._resolver = ConstantResolver(tree, self.external_constants)

        # import 없이 FQN(@org.apache.ibatis.annotations.Select)만 쓴 파일도 분석 대상
        if not (self._has_mybatis_imports(imports) or "org.apache.ibatis.annotations." in source_code):
            return FileAnalysisResult(
                source_file=file_path,
                package_name=package_name,
                imports=imports,
            )

        mappings: list[RawMapping] = []

        for type_decl in tree.types or []:
            if isinstance(type_decl, javalang.tree.InterfaceDeclaration):
                mappings.extend(self._analyze_interface(type_decl))
            elif isinstance(type_decl, javalang.tree.ClassDeclaration):
                mappings.extend(self._analyze_class(type_decl))

        return FileAnalysisResult(
            source_file=file_path,
            package_name=package_name,
            imports=imports,
            mappings=mappings,
        )

    def analyze_regex(self, source_code: str, file_path: str) -> FileAnalysisResult:
        """정규식으로 MyBatis 어노테이션을 분석한다. 항상 결과를 반환한다(None 아님)."""
        # 텍스트 블록을 일반 리터럴로(줄 수 보존) — 문자열 정규식이 잡을 수 있도록
        source_code = normalize_text_blocks(source_code)
        # Check if this is a MyBatis file
        if not (_RE_MYBATIS_IMPORT.search(source_code) or _RE_MYBATIS_MAPPER.search(source_code)):
            # Also check for annotation patterns directly
            has_mybatis = any(
                re.search(rf"@{_FQN}{anno}\s*\(", source_code)
                for anno in _MYBATIS_ANNOTATIONS
            )
            if not has_mybatis:
                return FileAnalysisResult(source_file=file_path, package_name="", imports=[])

        # Extract package
        pkg_match = re.search(r"^\s*package\s+([\w.]+)\s*;", source_code, re.MULTILINE)
        package_name = pkg_match.group(1) if pkg_match else ""

        # Find the main interface/class name
        iface_match = re.search(
            r"(?:public\s+)?interface\s+(\w+)", source_code,
        )
        class_match = re.search(
            r"(?:public\s+)?(?:abstract\s+)?class\s+(\w+)", source_code,
        )
        type_name = (iface_match or class_match).group(1) if (iface_match or class_match) else "Unknown"

        mappings: list[RawMapping] = []

        for anno_name, (single_pat, multi_pat) in _REGEX_MAP.items():
            access = _MYBATIS_ANNOTATIONS[anno_name]

            # Single-string pattern: @Select("SQL")
            for m in single_pat.finditer(source_code):
                sql = unescape_java(m.group(1))
                method_name = self._find_method_after(source_code, m.end())
                location = f"{type_name}.{method_name}" if method_name else type_name
                self._add_sql_mappings(mappings, sql, location, access, anno_name)

            # Multi-string pattern: @Select({"SQL1", "SQL2"})
            for m in multi_pat.finditer(source_code):
                raw = m.group(1)
                sql = self._join_multi_strings(raw)
                method_name = self._find_method_after(source_code, m.end())
                location = f"{type_name}.{method_name}" if method_name else type_name
                self._add_sql_mappings(mappings, sql, location, access, anno_name)

        return FileAnalysisResult(
            source_file=file_path,
            package_name=package_name,
            imports=[],
            mappings=mappings,
        )

    def _has_mybatis_imports(self, imports: list[str]) -> bool:
        """``org.apache.ibatis`` 패키지 import 가 있는지."""
        return any(
            i.startswith("org.apache.ibatis") for i in imports
        )

    def _analyze_interface(self, iface: javalang.tree.InterfaceDeclaration) -> list[RawMapping]:
        """인터페이스 메서드의 MyBatis SQL/Provider 어노테이션을 추출한다."""
        mappings: list[RawMapping] = []
        iface_name = iface.name

        for method in iface.methods or []:
            for anno in method.annotations or []:
                name = _simple_name(anno)  # FQN 어노테이션도 단순 이름으로 비교
                if name in _MYBATIS_ANNOTATIONS:
                    access = _MYBATIS_ANNOTATIONS[name]
                    sql = self._extract_sql_from_annotation(anno)
                    if sql:
                        location = f"{iface_name}.{method.name}"
                        self._add_sql_mappings(mappings, sql, location, access, name)

                elif name in _PROVIDER_ANNOTATIONS:
                    # Provider 기반 — SQL 을 정적으로 알 수 없으므로 placeholder 행
                    access_char = name.replace("Provider", "")
                    access = _MYBATIS_ANNOTATIONS.get(access_char, "R")
                    mappings.append(RawMapping(
                        table_name=f"[{name}]",
                        class_or_method=f"{iface_name}.{method.name}",
                        access_type=access,
                        framework=FRAMEWORK,
                        annotation=f"@{name}",
                    ))

        return mappings

    def _analyze_class(self, class_decl: javalang.tree.ClassDeclaration) -> list[RawMapping]:
        """클래스 메서드의 MyBatis SQL 어노테이션을 추출한다(드문 경우, Provider 는 보지 않음)."""
        mappings: list[RawMapping] = []
        class_name = class_decl.name

        for method in class_decl.methods or []:
            for anno in method.annotations or []:
                name = _simple_name(anno)  # FQN 어노테이션도 단순 이름으로 비교
                if name in _MYBATIS_ANNOTATIONS:
                    access = _MYBATIS_ANNOTATIONS[name]
                    sql = self._extract_sql_from_annotation(anno)
                    if sql:
                        location = f"{class_name}.{method.name}"
                        self._add_sql_mappings(mappings, sql, location, access, name)

        return mappings

    def _extract_sql_from_annotation(self, anno: javalang.tree.Annotation) -> str | None:
        """MyBatis 어노테이션에서 SQL 문자열을 꺼낸다.

        리터럴뿐 아니라 상수 참조·문자열 연결(``"INSERT INTO " + TABLE + ...``)도 JPA/JDBC 와
        같은 ``ConstantResolver`` 로 해석한다(인터페이스 상수·프로젝트 전역 상수 포함).
        """
        el = anno.element
        if el is None:
            return None
        if isinstance(el, list):
            # @Select(value = ...) — 이름 있는 요소 중 value 만 SQL
            for ev in el:
                if isinstance(ev, javalang.tree.ElementValuePair) and ev.name == "value":
                    return self._element_sql(ev.value)
            if any(isinstance(ev, javalang.tree.ElementValuePair) for ev in el):
                return None
        return self._element_sql(el)

    def _element_sql(self, value) -> str | None:
        """요소 값(단일 식 또는 ``{...}`` 배열)을 SQL 문자열로 — 배열은 공백으로 잇는다."""
        if isinstance(value, javalang.tree.ElementArrayValue):
            items = value.values or []
        elif isinstance(value, list):
            items = value
        else:
            return self._resolver.resolve_sql(value)
        parts: list[str] = []
        for item in items:
            val = self._resolver.resolve_sql(item)
            # 배열 조각 하나를 알 수 없으면 그 자리만 동적 자리표시자로(나머지 테이블은 유지)
            parts.append(val if val is not None else f" {DYNAMIC_PLACEHOLDER} ")
        sql = " ".join(parts)
        return sql if sql.strip() else None

    def _add_sql_mappings(
        self,
        mappings: list[RawMapping],
        sql: str,
        location: str,
        access: str,
        anno_name: str,
    ) -> None:
        """SQL 을 파싱해 테이블 참조를 ``mappings`` 에 추가한다(제자리 수정)."""
        # #{p} → ?, ${p} → 공용 동적 자리표시자(XML 매퍼와 같은 규칙)
        sql = clean_mybatis_sql(sql)
        refs = self._sql_parser.parse(sql)
        if not refs and DYNAMIC_PLACEHOLDER in sql:
            # ${..} 때문에 테이블을 알 수 없는 문장 — JDBC/JPA 와 같은 placeholder 행
            mappings.append(RawMapping(
                table_name=f"[{anno_name}]",
                class_or_method=location,
                access_type=access,
                framework=FRAMEWORK,
                annotation=f"@{anno_name}",
            ))
        if refs:
            for ref in refs:
                # XML 매퍼의 _resolve_access 와 같은 규칙: 파서가 W 로 봤거나 쓰기 어노테이션이면
                # 파서 판단(대상 W / INSERT…SELECT 의 소스 R)을, @Select 는 어노테이션 기본값(R)을 쓴다
                resolved_access = ref.access_type if (ref.access_type == "W" or access == "W") else access
                mappings.append(RawMapping(
                    table_name=ref.table_name,
                    class_or_method=location,
                    access_type=resolved_access,
                    framework=FRAMEWORK,
                    annotation=f"@{anno_name}",
                ))

    def _find_method_after(self, source_code: str, position: int) -> str | None:
        """``position`` 뒤 500자 안에서 다음 메서드 선언 이름을 찾는다."""
        remaining = source_code[position:position + 500]
        m = _RE_METHOD_DECL.search(remaining)
        return m.group(1) if m else None

    def _join_multi_strings(self, raw: str) -> str:
        """{"str1", "str2"} 배열 안의 문자열 리터럴들을 공백으로 잇는다(이스케이프 해제)."""
        parts = re.findall(r'"((?:[^"\\]|\\.)*)"', raw)
        return " ".join(unescape_java(p) for p in parts)

    @staticmethod
    def _unquote(value: str) -> str | None:
        return unquote_java(value)
