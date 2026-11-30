# SPDX-License-Identifier: Apache-2.0
"""정규식 기반 SQLAlchemy 패턴 추출(AST 결과와 merger 에서 합쳐진다)."""

from __future__ import annotations

import re

from python_source_analyzer.models import FileAnalysisResult, RawMapping
from python_source_analyzer.scope import scope_name_at
from python_source_analyzer.sql_parser import SqlParser, looks_like_sql

FRAMEWORK = "SQLAlchemy"

_RE_SA_IMPORT = re.compile(r"(?:from\s+sqlalchemy|import\s+sqlalchemy|from\s+sqlmodel)")

# __tablename__ = "users" or __tablename__ = 'users'
_RE_TABLENAME = re.compile(r'__tablename__\s*=\s*["\'](\w+)["\']')

# Table("users", metadata, ...) — schema 인자는 보지 않으며 위치는 항상 <module>
_RE_TABLE_CORE = re.compile(r'Table\s*\(\s*["\'](\w+)["\']')

# text("SQL") — text() 로 감싼 raw SQL
_RE_TEXT_SQL = re.compile(r'text\s*\(\s*["\']([^"\']+)["\']', re.DOTALL)
_RE_TEXT_SQL_TRIPLE = re.compile(r'text\s*\(\s*"""(.*?)"""', re.DOTALL)
_RE_TEXT_SQL_TRIPLE_SQ = re.compile(r"text\s*\(\s*'''(.*?)'''", re.DOTALL)

# session/connection.execute("SQL") — text("SQL") 로 감싼 경우는 위 _RE_TEXT_SQL 이 잡는다
_RE_EXECUTE_STR = re.compile(
    r'\.execute\s*\(\s*["\']([^"\']+)["\']', re.DOTALL,
)

# __tablename__ 위치(클래스) 판별용 class 선언
_RE_CLASS = re.compile(r"class\s+(\w+)\s*\(")


class SqlAlchemyRegexAnalyzer:
    """정규식 기반 SQLAlchemy 패턴 추출기."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()

    def analyze(self, source_code: str, file_path: str) -> FileAnalysisResult:
        """정규식으로 SQLAlchemy 매핑을 추출한다. sqlalchemy/sqlmodel import 가 없으면 빈 결과."""
        if not _RE_SA_IMPORT.search(source_code):
            return FileAnalysisResult(source_file=file_path, module_path="", imports=[])

        mappings: list[RawMapping] = []

        # __tablename__ = "users"
        for m in _RE_TABLENAME.finditer(source_code):
            class_name = self._find_enclosing_class(source_code, m.start())
            mappings.append(RawMapping(
                table_name=m.group(1),
                class_or_function=class_name or "Unknown",
                access_type="RW",
                framework=FRAMEWORK,
                pattern="__tablename__",
            ))

        # Table("users", ...)
        for m in _RE_TABLE_CORE.finditer(source_code):
            mappings.append(RawMapping(
                table_name=m.group(1),
                class_or_function="<module>",
                access_type="RW",
                framework=FRAMEWORK,
                pattern="Table()",
            ))

        # text("SQL") 패턴
        for pattern in (_RE_TEXT_SQL_TRIPLE, _RE_TEXT_SQL_TRIPLE_SQ, _RE_TEXT_SQL):
            for m in pattern.finditer(source_code):
                sql = m.group(1).strip()
                func_name = self._find_enclosing_func(source_code, m.start())
                # SQL 로 보이는 문자열만("Copy finished" 같은 로그성 문구 제외)
                if not looks_like_sql(sql):
                    continue
                refs = self._sql_parser.parse(sql)
                for ref in refs:
                    mappings.append(RawMapping(
                        table_name=ref.table_name,
                        class_or_function=func_name or "<module>",
                        access_type=ref.access_type,
                        framework=FRAMEWORK,
                        pattern="text()",
                    ))

        # .execute("SQL") — 문자열 직접 전달
        for m in _RE_EXECUTE_STR.finditer(source_code):
            sql = m.group(1)
            # 바로 앞 10자에 text( 가 있으면 text() 패턴이 이미 처리
            if "text(" in source_code[max(0, m.start()-10):m.start()]:
                continue
            func_name = self._find_enclosing_func(source_code, m.start())
            # SQL 로 보이는 문자열만("Copy finished" 같은 로그성 문구 제외)
            if not looks_like_sql(sql):
                continue
            refs = self._sql_parser.parse(sql)
            for ref in refs:
                mappings.append(RawMapping(
                    table_name=ref.table_name,
                    class_or_function=func_name or "<module>",
                    access_type=ref.access_type,
                    framework=FRAMEWORK,
                    pattern="execute()",
                ))

        return FileAnalysisResult(
            source_file=file_path,
            module_path="",
            imports=["sqlalchemy"],
            mappings=mappings,
        )

    def _find_enclosing_class(self, source: str, pos: int) -> str | None:
        """``pos`` 앞의 마지막 ``class X(`` 선언 이름(근사치)."""
        preceding = source[:pos]
        matches = list(_RE_CLASS.finditer(preceding))
        return matches[-1].group(1) if matches else None

    def _find_enclosing_func(self, source: str, pos: int) -> str | None:
        # AST 분석기와 같은 규칙(가장 안쪽 함수, 클래스 직속 메서드는 Class.method)으로 판별 —
        # 직전 class/def 를 단순 조합하면 중첩 함수·클래스 뒤 모듈 함수의 위치가 어긋나 중복 행이 생긴다.
        return scope_name_at(source, pos)
