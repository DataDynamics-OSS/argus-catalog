# SPDX-License-Identifier: Apache-2.0
"""Python 내장 ast 모듈을 쓰는 SQLAlchemy AST 기반 분석기.

감지 대상:
- 선언형 ORM: ``__tablename__``(+ ``__table_args__`` 의 schema), 없으면 클래스 이름(소문자)
- Core: Table("name", metadata, ..., schema=...), select()/insert()/update()/delete() 의 첫 인자 이름
- Session: session.query()/add()/delete() 등(placeholder 행), .execute(text("SQL")) / .execute("SQL")
Column·relationship·mapped_column 은 분석하지 않는다.
"""

from __future__ import annotations

import ast
import logging

from python_source_analyzer.models import FileAnalysisResult, RawMapping
from python_source_analyzer.scope import function_locations, iter_own_nodes
from python_source_analyzer.sql_parser import SqlParser, looks_like_sql
from python_source_analyzer.static_strings import StringScope

logger = logging.getLogger(__name__)

FRAMEWORK = "SQLAlchemy"

# session/connection 메서드 → 접근 유형
_SESSION_METHODS: dict[str, str] = {
    "add": "W",
    "add_all": "W",
    "delete": "W",
    "merge": "W",
    "bulk_save_objects": "W",
    "bulk_insert_mappings": "W",
    "bulk_update_mappings": "W",
    "query": "R",
    "get": "R",
    "refresh": "R",
    "execute": "RW",
}

# SQLAlchemy Core DML 함수 → 접근 유형
_CORE_DML: dict[str, str] = {
    "select": "R",
    "insert": "W",
    "update": "W",
    "delete": "W",
}

# 모델로 볼 SQLAlchemy 베이스 클래스 이름
_SA_BASES = {
    "Base", "DeclarativeBase", "DeclarativeMeta",
    "MappedAsDataclass", "AsyncAttrs",
}

# SQLAlchemy 라이브러리가 제공하는 선언 베이스. 이것만 상속한 클래스(class Base(DeclarativeBase))는
# 모델이 아니라 선언 베이스 자체이므로 클래스명 폴백 테이블을 만들지 않는다.
_SA_LIBRARY_BASES = {
    "DeclarativeBase", "DeclarativeBaseNoMeta", "DeclarativeMeta",
    "MappedAsDataclass", "AsyncAttrs",
}

_SA_IMPORTS = {"sqlalchemy", "sqlmodel"}

# session/connection 메서드 호출로 볼 수신자 이름(마지막 세그먼트, 소문자).
# os.environ.get / dict.get / list.delete 등 무관한 호출을 세션 호출로 오인하지 않도록 제한한다.
_SESSION_RECEIVER_NAMES = {"db", "engine", "con", "tx", "txn", "trans", "transaction", "query"}
_SESSION_RECEIVER_HINTS = ("session", "conn")


def _receiver_name(node: ast.expr) -> str:
    """``a.b.method()`` 의 수신자 마지막 이름(``b``). ``Session().query`` 는 ``Session``."""
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _is_session_receiver(node: ast.expr) -> bool:
    """수신자 이름이 session/connection 류(db, engine, *session*, *conn* 등)인지."""
    name = _receiver_name(node).lower()
    if not name:
        return False
    return name in _SESSION_RECEIVER_NAMES or any(h in name for h in _SESSION_RECEIVER_HINTS)


def _const_str(node: ast.AST | None) -> str | None:
    """문자열 리터럴 노드의 값(그 외 None)."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _str_value(node: ast.AST | None, scope: StringScope | None) -> str | None:
    """문자열 리터럴 또는 (scope 가 있으면) 모듈/클래스 상수 등 정적으로 정해지는 문자열 식의 값."""
    if node is None:
        return None
    if scope is not None and isinstance(node, ast.expr):
        return scope.resolve(node)
    return _const_str(node)


def _schema_from_dict(node: ast.AST, scope: StringScope | None = None) -> str | None:
    """dict 리터럴의 ``"schema"`` 키 값(없거나 dict 가 아니면 None)."""
    if isinstance(node, ast.Dict):
        for k, v in zip(node.keys, node.values):
            if _const_str(k) == "schema":
                return _str_value(v, scope)
    return None


def _table_args_schema(class_node: ast.ClassDef, scope: StringScope | None = None) -> str | None:
    """``__table_args__ = {"schema": "s"}`` 또는 ``(..., {"schema": "s"})``(dict 는 마지막 원소)의 스키마.

    값이 상수 이름(``{"schema": SCHEMA}``)이면 ``scope`` (클래스 본문·모듈 상수)로 해석한다.
    """
    for node in class_node.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if not any(isinstance(t, ast.Name) and t.id == "__table_args__" for t in targets):
            continue
        value = node.value
        if isinstance(value, ast.Dict):
            return _schema_from_dict(value, scope)
        if isinstance(value, (ast.Tuple, ast.List)) and value.elts:
            return _schema_from_dict(value.elts[-1], scope)
    return None


def _core_table_name(call: ast.Call, scope: StringScope | None = None) -> str | None:
    """``Table("name", metadata, ..., schema="s")`` → ``s.name`` (Table 호출이 아니면 None).

    이름·schema 가 상수(``schema=SCHEMA``)면 ``scope`` 로 해석한다.
    """
    f = call.func
    func_name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
    if func_name != "Table" or not call.args:
        return None
    name = _str_value(call.args[0], scope)
    if not name:
        return None
    schema = next((_str_value(k.value, scope) for k in call.keywords if k.arg == "schema"), None)
    return f"{schema}.{name}" if schema else name


class SqlAlchemyAstAnalyzer:
    """AST 기반 SQLAlchemy 분석기."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()

    def analyze(self, source_code: str, file_path: str) -> FileAnalysisResult | None:
        """소스를 파싱해 SQLAlchemy 매핑을 추출한다. 구문 오류면 None, sqlalchemy/sqlmodel import 가 없으면 빈 결과."""
        try:
            tree = ast.parse(source_code)
        except SyntaxError:
            logger.debug("AST parse failed for %s", file_path)
            return None

        imports = self._collect_imports(tree)
        if not self._has_sqlalchemy_imports(imports):
            return FileAnalysisResult(source_file=file_path, module_path="", imports=imports)

        mappings: list[RawMapping] = []

        # 함수 → 위치 이름(클래스 직속 메서드는 Class.method 로 한 번만 기록)
        locations = function_locations(tree)
        # 모듈 상수·지역 변수(stmt = text("...")) 로 넘긴 SQL 해석용
        module_scope = StringScope.for_module(tree)

        # Core Table("name", metadata, ..., schema=...) — 위치는 다른 분석기와 같은 스코프 규칙
        # (모듈 수준 <module>, 클래스 본문 Class, 함수 안 함수 위치)으로 한 번만 기록한다.
        mappings.extend(self._analyze_core_tables(tree, locations, module_scope))

        for node in ast.walk(tree):
            # 클래스 수준: __tablename__ (+ __table_args__ schema)
            if isinstance(node, ast.ClassDef):
                mappings.extend(self._analyze_class(node, module_scope.for_class(node)))

            # 함수 수준 session/connection 호출(메서드 포함, 각 함수 1회)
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

    def _has_sqlalchemy_imports(self, imports: list[str]) -> bool:
        return any(
            any(imp.startswith(prefix) for prefix in _SA_IMPORTS)
            for imp in imports
        )

    def _analyze_class(self, class_node: ast.ClassDef,
                       scope: StringScope | None = None) -> list[RawMapping]:
        """SQLAlchemy 모델 클래스의 테이블 선언 매핑(``__tablename__`` 또는 클래스 이름 폴백)."""
        mappings: list[RawMapping] = []
        class_name = class_node.name

        # 알려진 SA 베이스를 상속(또는 __tablename__ 보유)하는지
        if not self._is_sa_model(class_node):
            return mappings

        table_name = None
        schema = _table_args_schema(class_node, scope)
        for node in class_node.body:
            # __tablename__ = "users"
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "__tablename__":
                        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                            table_name = node.value.value
                            mappings.append(RawMapping(
                                # __table_args__ = {"schema": "sales"} → sales.orders
                                table_name=f"{schema}.{table_name}" if schema else table_name,
                                class_or_function=class_name,
                                access_type="RW",
                                framework=FRAMEWORK,
                                pattern="__tablename__",
                            ))

        # 메서드의 session 호출은 analyze() 의 함수 순회에서 Class.method 로 한 번만 분석한다.

        # __tablename__ 없는 모델이면 클래스 이름(소문자)을 테이블 이름으로
        # (선언 베이스 자체 — 라이브러리 베이스만 상속한 클래스 — 는 제외)
        if table_name is None and not self._is_declarative_base(class_node):
            # __abstract__ 선언이 있으면 제외(값은 확인하지 않음)
            has_abstract = False
            for item in class_node.body:
                if isinstance(item, ast.Assign):
                    for t in item.targets:
                        if isinstance(t, ast.Name) and t.id == "__abstract__":
                            has_abstract = True
            if not has_abstract:
                mappings.append(RawMapping(
                    table_name=class_name.lower(),
                    class_or_function=class_name,
                    access_type="RW",
                    framework=FRAMEWORK,
                    pattern="class(Base)",
                ))

        return mappings

    def _is_sa_model(self, class_node: ast.ClassDef) -> bool:
        """SQLAlchemy 베이스(_SA_BASES)를 상속하거나 ``__tablename__`` 을 대입하는 클래스인지."""
        for base in class_node.bases:
            if isinstance(base, ast.Name) and base.id in _SA_BASES:
                return True
            if isinstance(base, ast.Attribute):
                if base.attr in _SA_BASES:
                    return True
        # __tablename__ 대입은 강한 신호
        for node in class_node.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "__tablename__":
                        return True
        return False

    def _is_declarative_base(self, class_node: ast.ClassDef) -> bool:
        """``class Base(DeclarativeBase)`` 처럼 SA 라이브러리 베이스만 상속한 선언 베이스인지."""
        names = []
        for base in class_node.bases:
            if isinstance(base, ast.Name):
                names.append(base.id)
            elif isinstance(base, ast.Attribute):
                names.append(base.attr)
            else:
                return False
        return bool(names) and all(n in _SA_LIBRARY_BASES for n in names)

    def _analyze_core_tables(self, tree: ast.Module, locations: dict[int, str],
                             module_scope: StringScope | None = None) -> list[RawMapping]:
        """``Table("name", metadata, ..., schema="s")`` 호출을 위치당 한 번 기록한다.

        위치 이름은 다른 분석기(정규식 포함)와 같은 규칙: 모듈 수준 ``<module>``, 클래스 본문
        ``Class``, 함수 안은 함수 위치(``Class.method``/``func``). 변수 이름을 위치로 쓰면 정규식
        결과(``<module>``)와 키가 달라져 같은 테이블이 두 번 보고됐다.
        """
        mappings: list[RawMapping] = []

        # scope: 이 위치의 식에서 보이는 상수, outer: 함수가 보는 바깥 스코프(클래스 본문 제외)
        def visit(node: ast.AST, location: str, scope: StringScope, outer: StringScope) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    fscope = outer.for_function(child)
                    visit(child, locations.get(id(child), child.name), fscope, fscope)
                    continue
                if isinstance(child, ast.ClassDef):
                    visit(child, child.name, scope.for_class(child), outer)
                    continue
                if isinstance(child, ast.Call):
                    name = _core_table_name(child, scope)
                    if name:
                        mappings.append(RawMapping(
                            table_name=name,
                            class_or_function=location,
                            access_type="RW",
                            framework=FRAMEWORK,
                            pattern="Table()",
                        ))
                visit(child, location, scope, outer)

        root = module_scope or StringScope.for_module(tree)
        visit(tree, "<module>", root, root)
        return mappings

    def _analyze_function(
        self, func_node: ast.FunctionDef | ast.AsyncFunctionDef, location: str = "",
        scope: StringScope | None = None,
    ) -> list[RawMapping]:
        """함수 본문(중첩 함수 제외)의 session/connection 호출·execute SQL·Core DML 호출에서 매핑을 만든다."""
        mappings: list[RawMapping] = []
        location = location or func_node.name
        scope = scope or StringScope()

        for node in iter_own_nodes(func_node):
            if not isinstance(node, ast.Call):
                continue

            # session.add(obj), session.query(Model) 등
            if isinstance(node.func, ast.Attribute):
                method_name = node.func.attr

                # 수신자가 session/connection 류일 때만(os.environ.get 등 오탐 방지)
                if method_name in _SESSION_METHODS and _is_session_receiver(node.func.value):
                    access = _SESSION_METHODS[method_name]
                    mappings.append(RawMapping(
                        table_name=f"[session.{method_name}]",
                        class_or_function=location,
                        access_type=access,
                        framework=FRAMEWORK,
                        pattern=f"session.{method_name}",
                    ))

                # connection.execute(text("SQL")) — 수신자와 무관하게 SQL 로 보이는 인자면 분석
                if method_name == "execute":
                    sql = self._extract_text_sql(node, scope)
                    if sql:
                        refs = self._sql_parser.parse(sql)
                        for ref in refs:
                            mappings.append(RawMapping(
                                table_name=ref.table_name,
                                class_or_function=location,
                                access_type=ref.access_type,
                                framework=FRAMEWORK,
                                pattern="execute(text())",
                            ))

            # Core DML: select(table), insert(table) 등
            elif isinstance(node.func, ast.Name):
                if node.func.id in _CORE_DML:
                    access = _CORE_DML[node.func.id]
                    # 첫 인자에서 테이블 참조(변수/모델 이름) 추출
                    if node.args:
                        table_ref = self._extract_table_ref(node.args[0])
                        if table_ref:
                            mappings.append(RawMapping(
                                table_name=table_ref,
                                class_or_function=location,
                                access_type=access,
                                framework=FRAMEWORK,
                                pattern=f"{node.func.id}()",
                            ))

        return mappings

    def _extract_text_sql(self, call_node: ast.Call, scope: StringScope | None = None) -> str | None:
        """execute(text("SQL")) / execute("SQL") / execute(stmt) / execute(SQL_CONST) 의 SQL 을 복원한다.

        이름(지역 변수·모듈 상수)과 ``textwrap.dedent``·``.format`` 도 해석한다. 정적 조각이 없거나
        SQL 로 보이지 않으면 None(select() 객체 등은 Core DML 규칙이 따로 처리).
        """
        if not call_node.args:
            return None
        sql = (scope or StringScope()).static_sql(call_node.args[0])
        if not sql or not looks_like_sql(sql):
            return None
        return sql

    def _extract_table_ref(self, node: ast.expr) -> str | None:
        """select()/insert() 인자의 테이블 참조 — 이름이면 그 이름, ``X.attr`` 이면 ``X``(실제 테이블명이 아님)."""
        # select(users_table) or select(User)
        if isinstance(node, ast.Name):
            return node.id
        # select(User.__table__)
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name):
                return node.value.id
        return None
