# SPDX-License-Identifier: Apache-2.0
"""정규식 기반 DB-API 패턴 추출(AST 결과와 merger 에서 합쳐진다)."""

from __future__ import annotations

import re

from python_source_analyzer.models import FileAnalysisResult, RawMapping
from python_source_analyzer.scope import scope_name_at
from python_source_analyzer.sql_parser import SqlParser, looks_like_sql

FRAMEWORK = "DB-API"

_DBAPI_PACKAGES = [
    "sqlite3", "psycopg2", "psycopg", "pymysql", "MySQLdb",
    "cx_Oracle", "oracledb", "pyodbc", "pymssql",
    "asyncpg", "aiomysql", "aiosqlite",
]

_RE_DBAPI_IMPORT = re.compile(
    r"(?:import|from)\s+(?:" + "|".join(re.escape(p) for p in _DBAPI_PACKAGES) + r")\b",
)

# cursor.execute("SQL") 변형 — 작은따옴표/큰따옴표 리터럴
_RE_EXECUTE = re.compile(r'\.execute\s*\(\s*"([^"]+)"', re.DOTALL)
_RE_EXECUTE_SQ = re.compile(r"\.execute\s*\(\s*'([^']+)'", re.DOTALL)

# cursor.executemany("SQL", ...)
_RE_EXECUTEMANY = re.compile(r'\.executemany\s*\(\s*"([^"]+)"', re.DOTALL)
_RE_EXECUTEMANY_SQ = re.compile(r"\.executemany\s*\(\s*'([^']+)'", re.DOTALL)

# 삼중 따옴표 SQL 문자열
_RE_EXECUTE_TRIPLE_DQ = re.compile(r'\.execute\s*\(\s*"""(.*?)"""', re.DOTALL)
_RE_EXECUTE_TRIPLE_SQ = re.compile(r"\.execute\s*\(\s*'''(.*?)'''", re.DOTALL)

# SQL 문자열 변수 대입: 이름이 sql/query/stmt 로 끝나는 변수(sql = "SELECT ...")
_RE_SQL_VAR = re.compile(
    r'(?:sql|query|stmt)\s*=\s*"([^"]+)"',
    re.IGNORECASE,
)
_RE_SQL_VAR_TRIPLE = re.compile(
    r'(?:sql|query|stmt)\s*=\s*"""(.*?)"""',
    re.IGNORECASE | re.DOTALL,
)

# asyncpg: connection.fetch("SQL"), connection.fetchrow("SQL")
_RE_FETCH = re.compile(r'\.fetch(?:val|row)?\s*\(\s*"([^"]+)"', re.DOTALL)


class DbApiRegexAnalyzer:
    """정규식 기반 DB-API 패턴 추출기."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()

    def analyze(self, source_code: str, file_path: str) -> FileAnalysisResult:
        """정규식으로 DB-API 호출·SQL 변수의 테이블 매핑을 추출한다. 항상 결과를 반환한다."""
        if not _RE_DBAPI_IMPORT.search(source_code):
            return FileAnalysisResult(source_file=file_path, module_path="", imports=[])

        framework = self._detect_framework(source_code)
        mappings: list[RawMapping] = []
        seen: set[tuple[str, str, str]] = set()

        # cursor.execute("SQL") 등 모든 호출 변형
        all_patterns = [
            (_RE_EXECUTE_TRIPLE_DQ, "execute"),
            (_RE_EXECUTE_TRIPLE_SQ, "execute"),
            (_RE_EXECUTE, "execute"),
            (_RE_EXECUTE_SQ, "execute"),
            (_RE_EXECUTEMANY, "executemany"),
            (_RE_EXECUTEMANY_SQ, "executemany"),
            (_RE_FETCH, "fetch"),
        ]

        for pattern, method_name in all_patterns:
            for m in pattern.finditer(source_code):
                sql = m.group(1).strip()
                func = self._find_context(source_code, m.start())
                # SQL 로 보이는 문자열만("Copy finished" 같은 로그성 문구 제외)
                if not looks_like_sql(sql):
                    continue
                refs = self._sql_parser.parse(sql)
                for ref in refs:
                    key = (func, ref.table_name, ref.access_type)
                    if key not in seen:
                        seen.add(key)
                        mappings.append(RawMapping(
                            table_name=ref.table_name,
                            class_or_function=func or "<module>",
                            access_type=ref.access_type,
                            framework=framework,
                            pattern=f"cursor.{method_name}()",
                        ))

        # SQL 변수 대입(looks_like_sql 검사 없이 파싱 결과가 있을 때만 기록)
        for pattern in (_RE_SQL_VAR_TRIPLE, _RE_SQL_VAR):
            for m in pattern.finditer(source_code):
                sql = m.group(1).strip()
                func = self._find_context(source_code, m.start())
                refs = self._sql_parser.parse(sql)
                for ref in refs:
                    key = (func, ref.table_name, ref.access_type)
                    if key not in seen:
                        seen.add(key)
                        mappings.append(RawMapping(
                            table_name=ref.table_name,
                            class_or_function=func or "<module>",
                            access_type=ref.access_type,
                            framework=framework,
                            pattern="SQL variable",
                        ))

        return FileAnalysisResult(
            source_file=file_path,
            module_path="",
            imports=[],
            mappings=mappings,
        )

    def _detect_framework(self, source_code: str) -> str:
        """처음 발견한 드라이버 import 로 ``DB-API (<pkg>)`` 이름을 만든다."""
        for pkg in _DBAPI_PACKAGES:
            if re.search(rf"(?:import|from)\s+{re.escape(pkg)}\b", source_code):
                return f"DB-API ({pkg})"
        return FRAMEWORK

    def _find_context(self, source: str, pos: int) -> str | None:
        # AST 분석기와 같은 규칙(가장 안쪽 함수, 클래스 직속 메서드는 Class.method)으로 판별 —
        # 직전 class/def 를 단순 조합하면 중첩 함수·클래스 뒤 모듈 함수의 위치가 어긋나 중복 행이 생긴다.
        return scope_name_at(source, pos)
