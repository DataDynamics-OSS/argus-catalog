# SPDX-License-Identifier: Apache-2.0
"""DB-API 2.0 AST 기반 분석기.

함수 본문에서 다음 호출의 첫 인자(SQL)를 찾는다(수신자 이름은 보지 않음):
- cursor.execute("SQL"), cursor.executemany("SQL", ...), executescript/mogrify/copy_from/copy_to
- connection.execute("SQL")(sqlite3 단축형), asyncpg 의 fetch/fetchval/fetchrow
DB-API 드라이버(psycopg2, pymysql, sqlite3, cx_Oracle, pyodbc, asyncpg, aiomysql 등)를 import 한 파일만 분석한다.
"""

from __future__ import annotations

import ast
import logging

from python_source_analyzer.models import FileAnalysisResult, RawMapping
from python_source_analyzer.scope import function_locations, iter_own_nodes
from python_source_analyzer.sql_parser import SqlParser, looks_like_sql
from python_source_analyzer.static_strings import StringScope

logger = logging.getLogger(__name__)

FRAMEWORK = "DB-API"

_DBAPI_IMPORTS = {
    "sqlite3", "psycopg2", "psycopg", "pymysql", "MySQLdb",
    "cx_Oracle", "oracledb", "pyodbc", "pymssql",
    "asyncpg", "aiomysql", "aiosqlite", "databases",
}

# 첫 인자로 SQL 을 받는 메서드 → 기본 접근 유형(SQL 파싱 실패 시 사용)
_EXECUTE_METHODS = {
    "execute": "RW",
    "executemany": "W",
    "executescript": "W",
    "mogrify": "R",
    "copy_from": "W",
    "copy_to": "R",
}

# 비동기 드라이버 메서드(asyncpg, aiomysql)
_ASYNC_METHODS = {
    "fetch": "R",
    "fetchval": "R",
    "fetchrow": "R",
    "execute": "RW",
    "executemany": "W",
}


class DbApiAstAnalyzer:
    """AST 기반 DB-API 2.0 분석기."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()

    def analyze(self, source_code: str, file_path: str) -> FileAnalysisResult | None:
        """소스를 파싱해 DB-API 호출의 테이블 매핑을 추출한다. 구문 오류면 None, 드라이버 import 가 없으면 빈 결과."""
        try:
            tree = ast.parse(source_code)
        except SyntaxError:
            logger.debug("AST parse failed for %s", file_path)
            return None

        imports = self._collect_imports(tree)
        if not self._has_dbapi_imports(imports):
            return FileAnalysisResult(source_file=file_path, module_path="", imports=imports)

        framework = self._detect_framework(imports)
        mappings: list[RawMapping] = []

        # SQL 은 가장 안쪽 함수에만 귀속한다(중첩 함수의 SQL 을 바깥 함수에 중복 기록하지 않음).
        locations = function_locations(tree)
        # 모듈 상수(SQL_COUNT = "...")·함수 지역 변수(query = "...")로 넘긴 SQL 도 해석
        module_scope = StringScope.for_module(tree)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                mappings.extend(self._analyze_function(
                    node, framework, locations[id(node)], module_scope.for_function(node)))

        return FileAnalysisResult(
            source_file=file_path,
            module_path="",
            imports=imports,
            mappings=mappings,
        )

    def _collect_imports(self, tree: ast.Module) -> list[str]:
        """``import x`` / ``from x import ..`` 의 모듈 이름 목록."""
        imports: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.append(node.module)
        return imports

    def _has_dbapi_imports(self, imports: list[str]) -> bool:
        return any(
            any(imp == pkg or imp.startswith(pkg + ".") for pkg in _DBAPI_IMPORTS)
            for imp in imports
        )

    def _detect_framework(self, imports: list[str]) -> str:
        """처음 발견한 드라이버로 ``DB-API (<pkg>)`` 이름을 만든다."""
        for imp in imports:
            for pkg in _DBAPI_IMPORTS:
                if imp == pkg or imp.startswith(pkg + "."):
                    return f"DB-API ({pkg})"
        return FRAMEWORK

    def _analyze_function(
        self, func_node: ast.FunctionDef | ast.AsyncFunctionDef, framework: str,
        location: str = "", scope: StringScope | None = None,
    ) -> list[RawMapping]:
        """함수 본문(중첩 함수 제외)의 execute 류 호출에서 매핑을 만든다.

        SQL 은 보이나 테이블을 못 뽑으면 ``[메서드명]`` placeholder 행을 남긴다.
        """
        mappings: list[RawMapping] = []
        location = location or func_node.name
        scope = scope or StringScope()

        for node in iter_own_nodes(func_node):
            if not isinstance(node, ast.Call):
                continue
            if not isinstance(node.func, ast.Attribute):
                continue

            method = node.func.attr
            all_methods = {**_EXECUTE_METHODS, **_ASYNC_METHODS}

            if method not in all_methods:
                continue

            default_access = all_methods[method]
            sql = self._extract_sql(node, scope)
            # SQL 로 보이는 인자만 — client.fetch("https://..") 같은 무관한 호출을 DB 접근으로
            # 기록(placeholder 행)하지 않는다.
            if not sql or not looks_like_sql(sql):
                continue

            refs = self._sql_parser.parse(sql)

            if refs:
                for ref in refs:
                    mappings.append(RawMapping(
                        table_name=ref.table_name,
                        class_or_function=location,
                        access_type=ref.access_type,
                        framework=framework,
                        pattern=f"cursor.{method}()",
                    ))
            else:
                # SQL 은 있으나 파싱 실패(또는 대상 테이블이 동적 — 표현식/포맷 필드)
                mappings.append(RawMapping(
                    table_name=f"[{method}]",
                    class_or_function=location,
                    access_type=default_access,
                    framework=framework,
                    pattern=f"cursor.{method}()",
                ))

        return mappings

    def _extract_sql(self, call_node: ast.Call, scope: StringScope | None = None) -> str | None:
        """호출의 첫 인자에서 SQL 문자열을 복원한다(인자가 없으면 None).

        f-string·문자열 연결·``%`` 포맷의 동적 부분은 ``DYNAMIC_PLACEHOLDER`` 로 채운다 — 정적 조각만
        이어 붙이면 ``f"FROM {table} t"`` 의 별칭 ``t`` 가 테이블로 오인되므로, 파서가 동적 위치를
        알아보고 그 자리의 테이블을 버리게 한다.
        """
        if not call_node.args:
            return None
        return (scope or StringScope()).static_sql(call_node.args[0])
