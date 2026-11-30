# SPDX-License-Identifier: Apache-2.0
"""Django ORM AST 기반 분석기.

감지 대상:
- models.Model(또는 Model)을 상속한 모델 클래스(abstract 모델 제외)
- 명시 테이블 이름 Meta.db_table, 없으면 자동 이름 ``<app_label>_<modelname>``(소문자)
- ManyToManyField(db_table=...) 중간 테이블
- Raw SQL: objects.raw("SQL"), cursor.execute("SQL")(수신자 무관 ``.execute``)
QuerySet 메서드(objects.filter 등) 호출은 현재 매핑으로 기록하지 않는다.
"""

from __future__ import annotations

import ast
import logging
from pathlib import PurePosixPath

from python_source_analyzer.models import FileAnalysisResult, RawMapping
from python_source_analyzer.scope import function_locations, iter_own_nodes
from python_source_analyzer.sql_parser import SqlParser, looks_like_sql
from python_source_analyzer.static_strings import StringScope

logger = logging.getLogger(__name__)

FRAMEWORK = "Django ORM"

_DJANGO_IMPORTS = {"django",}


def clean_db_table(name: str) -> str:
    """``'"inventory"."tag"'``·``'inventory"."tag'``(PostgreSQL 스키마 지정 관용구) → ``inventory.tag``.

    각 부분의 따옴표/백틱/대괄호를 벗긴다(공백도 정리).
    """
    return ".".join(p.strip().strip('"`[]').strip() for p in name.replace('"."', ".").split("."))


def app_label_from_path(file_path: str) -> str | None:
    """Django 기본 app_label 추정 — ``<app>/models.py`` 또는 ``<app>/models/<x>.py`` 의 ``<app>``.

    경로에 앱 디렉터리가 없으면(``models.py`` 단독) None.
    """
    p = PurePosixPath(file_path.replace("\\", "/"))
    parents = p.parts[:-1]
    if p.name == "models.py" and parents:
        return parents[-1]
    if len(parents) >= 2 and parents[-1] == "models":
        return parents[-2]
    return None


def default_db_table(class_name: str, file_path: str, app_label: str | None = None) -> str:
    """Meta.db_table 이 없을 때 Django 가 쓰는 이름 ``<app_label>_<modelname>``(소문자).

    app_label 을 알 수 없으면 소문자 클래스 이름만 쓴다.
    """
    label = app_label or app_label_from_path(file_path)
    return f"{label.lower()}_{class_name.lower()}" if label else class_name.lower()


class DjangoAstAnalyzer:
    """AST 기반 Django ORM 분석기."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()

    def analyze(self, source_code: str, file_path: str) -> FileAnalysisResult | None:
        """소스를 파싱해 Django 모델·raw SQL 매핑을 추출한다. 구문 오류면 None, django import 가 없으면 빈 결과."""
        try:
            tree = ast.parse(source_code)
        except SyntaxError:
            logger.debug("AST parse failed for %s", file_path)
            return None

        imports = self._collect_imports(tree)
        if not self._has_django_imports(imports):
            return FileAnalysisResult(source_file=file_path, module_path="", imports=imports)

        mappings: list[RawMapping] = []
        locations = function_locations(tree)
        # 모듈 상수·지역 변수로 넘긴 SQL 해석용
        module_scope = StringScope.for_module(tree)

        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                mappings.extend(self._analyze_model_class(node, file_path))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                mappings.extend(self._analyze_function(
                    node, locations[id(node)], module_scope.for_function(node)))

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

    def _has_django_imports(self, imports: list[str]) -> bool:
        return any(imp.startswith("django") for imp in imports)

    def _analyze_model_class(self, class_node: ast.ClassDef, file_path: str = "") -> list[RawMapping]:
        """Django 모델 클래스의 테이블 매핑(모델 테이블 + M2M 중간 테이블). 모델이 아니거나 abstract 면 빈 목록."""
        if not self._is_django_model(class_node):
            return []

        mappings: list[RawMapping] = []
        class_name = class_node.name
        table_name = None
        app_label = None

        # Meta.db_table / Meta.app_label / Meta.abstract 확인
        for node in class_node.body:
            if isinstance(node, ast.ClassDef) and node.name == "Meta":
                for meta_item in node.body:
                    if isinstance(meta_item, ast.Assign):
                        for target in meta_item.targets:
                            if isinstance(target, ast.Name) and target.id == "db_table":
                                if isinstance(meta_item.value, ast.Constant) and isinstance(meta_item.value.value, str):
                                    table_name = clean_db_table(meta_item.value.value)
                            if isinstance(target, ast.Name) and target.id == "app_label":
                                if isinstance(meta_item.value, ast.Constant) and isinstance(meta_item.value.value, str):
                                    app_label = meta_item.value.value
                            # abstract = True 면 테이블 없음
                            if isinstance(target, ast.Name) and target.id == "abstract":
                                if isinstance(meta_item.value, ast.Constant) and meta_item.value.value is True:
                                    return []  # abstract 모델은 건너뜀

        explicit = table_name is not None
        if table_name is None:
            # Django auto-naming: <app_label>_<modelname>(소문자). app_label 은 Meta.app_label,
            # 없으면 models.py 가 있는 앱 디렉터리 이름.
            table_name = default_db_table(class_name, file_path, app_label)

        mappings.append(RawMapping(
            table_name=table_name,
            class_or_function=class_name,
            access_type="RW",
            framework=FRAMEWORK,
            pattern="Meta.db_table" if explicit else "Model(auto)",
        ))

        # ManyToManyField(..., db_table="product_tags") — 중간(조인) 테이블
        for node in class_node.body:
            value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
            if not isinstance(value, ast.Call):
                continue
            f = value.func
            fname = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            if fname != "ManyToManyField":
                continue
            for kw in value.keywords:
                if (kw.arg == "db_table" and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)):
                    mappings.append(RawMapping(
                        table_name=clean_db_table(kw.value.value),
                        class_or_function=class_name,
                        access_type="RW",
                        framework=FRAMEWORK,
                        pattern="ManyToManyField(db_table)",
                    ))

        return mappings

    def _is_django_model(self, class_node: ast.ClassDef) -> bool:
        """베이스 이름이 ``Model``(``models.Model`` 또는 직접 import)인지 — 모듈 출처는 확인하지 않는다."""
        for base in class_node.bases:
            # models.Model
            if isinstance(base, ast.Attribute):
                if base.attr == "Model":
                    return True
            # Model (direct import)
            if isinstance(base, ast.Name):
                if base.id == "Model":
                    return True
        return False

    def _analyze_function(
        self, func_node: ast.FunctionDef | ast.AsyncFunctionDef, location: str = "",
        scope: StringScope | None = None,
    ) -> list[RawMapping]:
        """함수 본문(중첩 함수 제외)의 objects.raw() / .execute() 호출 SQL 에서 매핑을 만든다."""
        mappings: list[RawMapping] = []
        func_name = location or func_node.name
        scope = scope or StringScope()

        # 중첩 함수는 각자 분석되므로 제외(가장 안쪽 함수에만 귀속)
        for node in iter_own_nodes(func_node):
            if not isinstance(node, ast.Call):
                continue

            if not isinstance(node.func, ast.Attribute):
                continue

            method = node.func.attr

            # Model.objects.raw("SQL")
            if method == "raw" and node.args:
                sql = scope.static_sql(node.args[0])
                if sql and looks_like_sql(sql):
                    refs = self._sql_parser.parse(sql)
                    for ref in refs:
                        mappings.append(RawMapping(
                            table_name=ref.table_name,
                            class_or_function=func_name,
                            access_type=ref.access_type,
                            framework=FRAMEWORK,
                            pattern="objects.raw()",
                        ))

            # cursor.execute("SQL")
            if method == "execute" and node.args:
                sql = scope.static_sql(node.args[0])
                if sql and looks_like_sql(sql):
                    refs = self._sql_parser.parse(sql)
                    for ref in refs:
                        mappings.append(RawMapping(
                            table_name=ref.table_name,
                            class_or_function=func_name,
                            access_type=ref.access_type,
                            framework=FRAMEWORK,
                            pattern="cursor.execute()",
                        ))

        return mappings
