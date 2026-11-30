# SPDX-License-Identifier: Apache-2.0
"""정규식 기반 JDBC 패턴 추출.

javalang AST 파싱이 실패한 파일에서만 결과가 쓰인다(``JdbcResultMerger`` — AST 성공 시 정규식 결과는 버림).
문자열 리터럴 하나만 인자로 넘긴 호출과 ``String *sql* = "..."`` 변수 대입을 잡는다.
"""

from __future__ import annotations

import logging
import re

from java_source_analyzer.java_strings import normalize_text_blocks, unescape_java
from java_source_analyzer.jdbc.ast_analyzer import _RE_JDBC_HINT, _RE_SPRING_JDBC_HINT
from java_source_analyzer.jpa.sql_parser import SqlParser, looks_like_sql
from java_source_analyzer.models import FileAnalysisResult, RawMapping

logger = logging.getLogger(__name__)

# Import detection
_RE_SPRING_JDBC = re.compile(r"import\s+org\.springframework\.jdbc\.")
_RE_RAW_JDBC = re.compile(r"import\s+java\.sql\.")

# 문자열 리터럴 하나(이스케이프 고려)
_STR = r'"((?:[^"\\]|\\.)+)"'

# Spring JdbcTemplate patterns
_RE_QUERY = re.compile(r'\.query\s*\(\s*' + _STR, re.DOTALL)
_RE_QUERY_FOR_OBJECT = re.compile(r'\.queryForObject\s*\(\s*' + _STR, re.DOTALL)
_RE_QUERY_FOR_LIST = re.compile(r'\.queryForList\s*\(\s*' + _STR, re.DOTALL)
_RE_QUERY_FOR_MAP = re.compile(r'\.queryForMap\s*\(\s*' + _STR, re.DOTALL)
_RE_QUERY_FOR_ROWSET = re.compile(r'\.queryForRowSet\s*\(\s*' + _STR, re.DOTALL)
_RE_QUERY_FOR_STREAM = re.compile(r'\.queryForStream\s*\(\s*' + _STR, re.DOTALL)
_RE_UPDATE = re.compile(r'\.update\s*\(\s*' + _STR, re.DOTALL)
_RE_BATCH_UPDATE = re.compile(r'\.batchUpdate\s*\(\s*' + _STR, re.DOTALL)
_RE_EXECUTE = re.compile(r'\.execute\s*\(\s*' + _STR, re.DOTALL)

# Raw JDBC patterns
_RE_EXECUTE_QUERY = re.compile(r'\.executeQuery\s*\(\s*' + _STR, re.DOTALL)
_RE_EXECUTE_UPDATE = re.compile(r'\.executeUpdate\s*\(\s*' + _STR, re.DOTALL)
_RE_PREPARE_STATEMENT = re.compile(r'\.prepareStatement\s*\(\s*' + _STR, re.DOTALL)
_RE_PREPARE_CALL = re.compile(r'\.prepareCall\s*\(\s*' + _STR, re.DOTALL)

# 이름에 sql/Sql 이 들어간 문자열 변수 대입: String sql = "SELECT ..." (+ "..." 리터럴 연결만)
_RE_SQL_VAR = re.compile(
    r'(?:String|final\s+String)\s+\w*[Ss]ql\w*\s*=\s*"([^"]+(?:"\s*\+\s*"[^"]+)*)"',
    re.DOTALL,
)

# All patterns grouped by access type
_QUERY_PATTERNS: list[tuple[re.Pattern, str, str]] = [
    (_RE_QUERY, "R", "query"),
    (_RE_QUERY_FOR_OBJECT, "R", "queryForObject"),
    (_RE_QUERY_FOR_LIST, "R", "queryForList"),
    (_RE_QUERY_FOR_MAP, "R", "queryForMap"),
    (_RE_QUERY_FOR_ROWSET, "R", "queryForRowSet"),
    (_RE_QUERY_FOR_STREAM, "R", "queryForStream"),
    (_RE_UPDATE, "W", "update"),
    (_RE_BATCH_UPDATE, "W", "batchUpdate"),
    (_RE_EXECUTE, "RW", "execute"),
    (_RE_EXECUTE_QUERY, "R", "executeQuery"),
    (_RE_EXECUTE_UPDATE, "W", "executeUpdate"),
    (_RE_PREPARE_STATEMENT, "RW", "prepareStatement"),
    (_RE_PREPARE_CALL, "RW", "prepareCall"),
]

# Method declaration for context — 접근 제한자가 없는(package-private)·default/static 인터페이스
# 메서드도 잡는다. 본문 ``{`` 까지 확인해 호출문과 구분하고, 문장 시작(줄 시작/;/{/})에서만 찾는다.
_RE_METHOD_DECL = re.compile(
    r"(?:^|[;{}])\s*(?:@[\w.]+(?:\([^)]*\))?\s*)*"
    r"(?:(?:public|protected|private|static|final|abstract|synchronized|native|default|strictfp)\s+)*"
    r"(?:<[^;{}()]*>\s*)?"
    r"([\w.]+(?:\s*<[^;{}()]*>)?(?:\s*\[\s*\])*)\s+(\w+)\s*\([^;{}]*?\)\s*"
    r"(?:throws\s+[\w.,\s]+?)?\s*\{",
    re.MULTILINE,
)
# 반환형/이름 자리에 올 수 없는 키워드(``} else if (x) {``·``new Foo() {`` 등 오탐 제외)
_NOT_DECL_WORDS = {
    "if", "else", "for", "while", "switch", "catch", "synchronized", "try", "do",
    "return", "new", "throw", "case", "yield",
}


class JdbcRegexAnalyzer:
    """정규식 기반 JDBC/Spring JDBC 패턴 추출기(AST 실패 시 대체용)."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()

    def analyze(self, source_code: str, file_path: str) -> FileAnalysisResult:
        """정규식으로 JDBC 테이블 매핑을 추출한다. 항상 결과를 반환한다(None 아님)."""
        # 텍스트 블록을 일반 리터럴로(줄 수 보존) — 문자열 정규식이 잡을 수 있도록
        source_code = normalize_text_blocks(source_code)
        has_spring = bool(_RE_SPRING_JDBC.search(source_code))
        has_raw = bool(_RE_RAW_JDBC.search(source_code))

        if not has_spring and not has_raw:
            # Quick check for JdbcTemplate usage without explicit import
            # (AST 분석기와 같은 기준 — 상속받은 jdbcTemplate 필드·getJdbcTemplate() 포함)
            if not _RE_JDBC_HINT.search(source_code):
                return FileAnalysisResult(source_file=file_path, package_name="", imports=[])

        pkg_match = re.search(r"^\s*package\s+([\w.]+)\s*;", source_code, re.MULTILINE)
        package_name = pkg_match.group(1) if pkg_match else ""

        spring_hint = not has_raw and bool(_RE_SPRING_JDBC_HINT.search(source_code))
        framework = "Spring JDBC" if has_spring or spring_hint else "JDBC"
        class_name = self._find_primary_class(source_code)

        mappings: list[RawMapping] = []

        # Match all JDBC patterns
        for pattern, default_access, method_name in _QUERY_PATTERNS:
            for m in pattern.finditer(source_code):
                sql = unescape_java(m.group(1))
                # SQL 로 보이는 인자만(md.update("x".getBytes()) 등 무관한 호출 제외)
                if not looks_like_sql(sql):
                    continue
                method_ctx = self._find_enclosing_method(source_code, m.start())
                location = f"{class_name}.{method_ctx}" if method_ctx else class_name

                refs = self._sql_parser.parse(sql)
                if refs:
                    for ref in refs:
                        mappings.append(RawMapping(
                            table_name=ref.table_name,
                            class_or_method=location,
                            access_type=ref.access_type,
                            framework=framework,
                            annotation=method_name,
                        ))
                else:
                    mappings.append(RawMapping(
                        table_name=f"[{method_name}]",
                        class_or_method=location,
                        access_type=default_access,
                        framework=framework,
                        annotation=method_name,
                    ))

        # Also check SQL string variable assignments
        for m in _RE_SQL_VAR.finditer(source_code):
            sql = unescape_java(re.sub(r'"\s*\+\s*"', "", m.group(1)))
            method_ctx = self._find_enclosing_method(source_code, m.start())
            location = f"{class_name}.{method_ctx}" if method_ctx else class_name

            refs = self._sql_parser.parse(sql)
            for ref in refs:
                # 호출 패턴으로 이미 기록한 (위치, 테이블) 이면 건너뛴다
                key = (location, ref.table_name)
                existing = {(rm.class_or_method, rm.table_name) for rm in mappings}
                if key not in existing:
                    mappings.append(RawMapping(
                        table_name=ref.table_name,
                        class_or_method=location,
                        access_type=ref.access_type,
                        framework=framework,
                        annotation="SQL variable",
                    ))

        imports: list[str] = []
        if has_spring:
            imports.append("org.springframework.jdbc")
        if has_raw:
            imports.append("java.sql")

        return FileAnalysisResult(
            source_file=file_path,
            package_name=package_name,
            imports=imports,
            mappings=mappings,
        )

    def _find_primary_class(self, source_code: str) -> str:
        # 클래스뿐 아니라 인터페이스(default 메서드)·enum·record 도 — 없으면 'Unknown'
        m = re.search(
            r"public\s+(?:(?:abstract|final|sealed|strictfp)\s+)*(?:class|interface|enum|record)\s+(\w+)",
            source_code,
        )
        if m:
            return m.group(1)
        m = re.search(r"\b(?:class|interface|enum|record)\s+(\w+)", source_code)
        return m.group(1) if m else "Unknown"

    def _find_enclosing_method(self, source_code: str, position: int) -> str | None:
        """``position`` 앞에서 마지막으로 선언된 메서드 이름(근사치 — 중괄호 범위는 보지 않는다)."""
        preceding = source_code[:position]
        name = None
        for m in _RE_METHOD_DECL.finditer(preceding):
            ret_type, method = m.group(1), m.group(2)
            if ret_type in _NOT_DECL_WORDS or method in _NOT_DECL_WORDS:
                continue
            name = method
        return name
