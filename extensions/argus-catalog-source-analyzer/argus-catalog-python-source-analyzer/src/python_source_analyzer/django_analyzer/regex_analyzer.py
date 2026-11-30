# SPDX-License-Identifier: Apache-2.0
"""정규식 기반 Django ORM 패턴 추출(AST 결과와 merger 에서 합쳐진다)."""

from __future__ import annotations

import re

from python_source_analyzer.django_analyzer.ast_analyzer import clean_db_table, default_db_table
from python_source_analyzer.models import FileAnalysisResult, RawMapping
from python_source_analyzer.scope import scope_name_at
from python_source_analyzer.sql_parser import SqlParser, looks_like_sql

FRAMEWORK = "Django ORM"

_RE_DJANGO_IMPORT = re.compile(r"(?:from\s+django\.db|import\s+django\.db)")

# class Foo(models.Model):
_RE_MODEL_CLASS = re.compile(
    r"class\s+(\w+)\s*\(\s*(?:models\.)?Model\s*\)",
)

# Meta 의 db_table = "users" / '"inventory"."tag"' / 'audit"."events' (줄 맨 앞 대입만 —
# ManyToManyField(db_table=...) 인자는 별도 패턴). 값 전체를 같은 따옴표 쌍까지 잡아 부분별로 정리한다.
# 줄 끝 주석(``db_table = "crm_customer"  # legacy``)·세미콜론도 허용한다.
_RE_DB_TABLE = re.compile(r'^[ \t]*db_table\s*=\s*(["\'])(.+?)\1[ \t]*;?[ \t]*(?:#.*)?$', re.MULTILINE)
_RE_APP_LABEL = re.compile(r'^[ \t]*app_label\s*=\s*(["\'])(\w+)\1', re.MULTILINE)
# ManyToManyField(..., db_table="product_tags")
_RE_M2M_DB_TABLE = re.compile(
    r'ManyToManyField\s*\([^)]*?\bdb_table\s*=\s*(["\'])(.+?)\1', re.DOTALL,
)

# Model.objects.raw("SQL")
_RE_OBJECTS_RAW = re.compile(r'\.objects\.raw\s*\(\s*["\']([^"\']+)["\']', re.DOTALL)

# cursor.execute("SQL")
_RE_CURSOR_EXECUTE = re.compile(r'cursor\.execute\s*\(\s*["\']([^"\']+)["\']', re.DOTALL)

# 위치(클래스) 판별용 class 선언
_RE_CLASS = re.compile(r"class\s+(\w+)")


class DjangoRegexAnalyzer:
    """정규식 기반 Django ORM 패턴 추출기."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()

    def analyze(self, source_code: str, file_path: str) -> FileAnalysisResult:
        """정규식으로 Django 모델·raw SQL 매핑을 추출한다. ``django.db`` import 가 없으면 빈 결과."""
        if not _RE_DJANGO_IMPORT.search(source_code):
            return FileAnalysisResult(source_file=file_path, module_path="", imports=[])

        mappings: list[RawMapping] = []

        # 모델 클래스 찾기
        model_classes = set()
        for m in _RE_MODEL_CLASS.finditer(source_code):
            model_classes.add(m.group(1))

        # db_table 대입 찾기 — 모델 클래스 안 class Meta 에 있으므로 Meta 를 건너뛴 직전 클래스로 귀속
        db_tables: dict[str, str] = {}  # class_name -> table_name
        for m in _RE_DB_TABLE.finditer(source_code):
            class_name = self._find_enclosing_model_class(source_code, m.start())
            if class_name:
                db_tables[class_name] = clean_db_table(m.group(2))

        app_labels: dict[str, str] = {}  # class_name -> Meta.app_label
        for m in _RE_APP_LABEL.finditer(source_code):
            class_name = self._find_enclosing_model_class(source_code, m.start())
            if class_name:
                app_labels[class_name] = m.group(2)

        # 모델 클래스별 매핑 생성
        for cls in model_classes:
            table = db_tables.get(cls) or default_db_table(cls, file_path, app_labels.get(cls))
            pattern = "Meta.db_table" if cls in db_tables else "Model(auto)"
            mappings.append(RawMapping(
                table_name=table,
                class_or_function=cls,
                access_type="RW",
                framework=FRAMEWORK,
                pattern=pattern,
            ))

        for m in _RE_M2M_DB_TABLE.finditer(source_code):
            cls = self._find_enclosing_model_class(source_code, m.start())
            if cls:
                mappings.append(RawMapping(
                    table_name=clean_db_table(m.group(2)),
                    class_or_function=cls,
                    access_type="RW",
                    framework=FRAMEWORK,
                    pattern="ManyToManyField(db_table)",
                ))

        # objects.raw("SQL")
        for m in _RE_OBJECTS_RAW.finditer(source_code):
            sql = m.group(1)
            func = self._find_enclosing_func(source_code, m.start())
            # SQL 로 보이는 문자열만("Copy finished" 같은 로그성 문구 제외)
            if not looks_like_sql(sql):
                continue
            refs = self._sql_parser.parse(sql)
            for ref in refs:
                mappings.append(RawMapping(
                    table_name=ref.table_name,
                    class_or_function=func or "<module>",
                    access_type=ref.access_type,
                    framework=FRAMEWORK,
                    pattern="objects.raw()",
                ))

        # cursor.execute("SQL")
        for m in _RE_CURSOR_EXECUTE.finditer(source_code):
            sql = m.group(1)
            func = self._find_enclosing_func(source_code, m.start())
            # SQL 로 보이는 문자열만("Copy finished" 같은 로그성 문구 제외)
            if not looks_like_sql(sql):
                continue
            refs = self._sql_parser.parse(sql)
            for ref in refs:
                mappings.append(RawMapping(
                    table_name=ref.table_name,
                    class_or_function=func or "<module>",
                    access_type=ref.access_type,
                    framework=FRAMEWORK,
                    pattern="cursor.execute()",
                ))

        return FileAnalysisResult(
            source_file=file_path,
            module_path="",
            imports=["django.db"],
            mappings=mappings,
        )

    def _find_enclosing_model_class(self, source: str, pos: int) -> str | None:
        """Meta.db_table 등이 속한 모델 클래스 — ``pos`` 앞의 마지막 class 중 'Meta' 가 아닌 것(근사치)."""
        matches = list(_RE_CLASS.finditer(source[:pos]))
        # 뒤에서부터 "Meta" 를 건너뛴다
        for m in reversed(matches):
            if m.group(1) != "Meta":
                return m.group(1)
        return None

    def _find_enclosing_func(self, source: str, pos: int) -> str | None:
        # AST 분석기와 같은 규칙(가장 안쪽 함수, 클래스 직속 메서드는 Class.method)으로 판별 —
        # 직전 class/def 를 단순 조합하면 중첩 함수·클래스 뒤 모듈 함수의 위치가 어긋나 중복 행이 생긴다.
        return scope_name_at(source, pos)
