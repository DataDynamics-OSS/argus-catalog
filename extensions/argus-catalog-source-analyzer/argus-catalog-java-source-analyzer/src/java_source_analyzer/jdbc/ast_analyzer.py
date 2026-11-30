# SPDX-License-Identifier: Apache-2.0
"""javalang AST 기반 JDBC 분석기.

다음 호출의 첫 번째(SQL) 인자에서 테이블 매핑을 추출한다:
- Spring JdbcTemplate / NamedParameterJdbcTemplate 메서드 호출(query*, update, batchUpdate, execute)
- 순수 JDBC: Statement.execute*/addBatch, Connection.prepareStatement/prepareCall
SQL 인자는 리터럴·연결식·상수·지역 변수까지 ``ConstantResolver`` 로 해석한다.
"""

from __future__ import annotations

import logging
import re

import javalang

from java_source_analyzer.java_strings import (
    ConstantResolver,
    normalize_text_blocks,
)
from java_source_analyzer.jpa.sql_parser import SqlParser, looks_like_sql
from java_source_analyzer.models import FileAnalysisResult, RawMapping

logger = logging.getLogger(__name__)

_TYPE_DECLS = (
    javalang.tree.ClassDeclaration,
    javalang.tree.InterfaceDeclaration,
    javalang.tree.EnumDeclaration,
)
_CALLABLE_DECLS = (javalang.tree.MethodDeclaration, javalang.tree.ConstructorDeclaration)


def _members(decl) -> list:
    """타입 선언의 멤버 — enum 은 body 가 EnumBody(constants, declarations)다."""
    body = decl.body
    if isinstance(body, javalang.tree.EnumBody):
        return list(body.declarations or [])
    return list(body or [])


def _iter_types(decl):
    """타입 선언과 그 안의 중첩 타입(클래스/인터페이스/enum)을 차례로 돌려준다."""
    yield decl
    for member in _members(decl):
        if isinstance(member, _TYPE_DECLS):
            yield from _iter_types(member)

# 첫 인자로 SQL 을 받는 Spring JdbcTemplate 메서드 → 기본 접근 유형(SQL 파싱 실패 시 사용)
_JDBC_TEMPLATE_QUERY_METHODS = {
    # Read methods
    "query": "R",
    "queryForObject": "R",
    "queryForList": "R",
    "queryForMap": "R",
    "queryForRowSet": "R",
    "queryForStream": "R",
    # Write methods
    "update": "W",
    "batchUpdate": "W",
    "execute": "RW",
}

# SQL 을 받는 순수 JDBC 메서드 → 기본 접근 유형
_RAW_JDBC_METHODS = {
    "executeQuery": "R",
    "executeUpdate": "W",
    "execute": "RW",
    "prepareStatement": "RW",
    "prepareCall": "RW",
    "addBatch": "W",
}

# Import prefixes for detection
_SPRING_JDBC_IMPORTS = (
    "org.springframework.jdbc",
)
_RAW_JDBC_IMPORTS = (
    "java.sql",
)
# import 없이 상속/같은 패키지 타입으로 JDBC 를 쓰는 파일의 표시(대소문자 무시 — jdbcTemplate 필드 포함)
_RE_JDBC_HINT = re.compile(
    r"jdbc|\b(?:prepareStatement|prepareCall|createStatement|executeQuery|executeUpdate|addBatch)\s*\(",
    re.IGNORECASE,
)
_RE_SPRING_JDBC_HINT = re.compile(r"jdbcTemplate|JdbcDaoSupport|JdbcOperations", re.IGNORECASE)


class JdbcAstAnalyzer:
    """Spring JDBC·순수 JDBC 패턴의 AST 기반 분석기."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()
        # 스캐너가 넘기는 프로젝트 전역 단순 문자열 상수({Type.FIELD: 값}) — SQL 상수 참조 해석용
        self.external_constants: dict[str, str] = {}
        self._resolver = ConstantResolver()

    def analyze(self, source_code: str, file_path: str) -> FileAnalysisResult | None:
        """소스를 파싱해 JDBC 테이블 매핑을 추출한다.

        javalang 파싱에 실패하면 None(호출자가 정규식 결과로 대체). JDBC 를 쓰지 않는 파일은
        매핑 없는 결과를 반환한다.
        """
        try:
            # 텍스트 블록("""...""")은 javalang 이 토크나이즈하지 못하므로 일반 리터럴로 바꿔 파싱
            tree = javalang.parse.parse(normalize_text_blocks(source_code))
        except (javalang.parser.JavaSyntaxError, javalang.tokenizer.LexerError, Exception):
            logger.debug("javalang parse failed for %s", file_path)
            return None

        package_name = tree.package.name if tree.package else ""
        imports = [imp.path for imp in (tree.imports or [])]
        self._resolver = ConstantResolver(tree, self.external_constants)

        if self._has_jdbc_imports(imports):
            framework = self._detect_framework(imports)
        elif _RE_JDBC_HINT.search(source_code):
            # JDBC import 가 없어도 상위 클래스(JdbcDaoSupport·공통 BaseDao)의 jdbcTemplate/
            # getJdbcTemplate()·Connection 을 쓰는 DAO 는 분석한다 — AST 결과만 쓰는 merger 가
            # 이런 파일을 통째로 놓치지 않도록. SQL 로 보이는 인자만 기록하므로 오탐은 제한적이다.
            framework = "Spring JDBC" if _RE_SPRING_JDBC_HINT.search(source_code) else "JDBC"
        else:
            return FileAnalysisResult(
                source_file=file_path,
                package_name=package_name,
                imports=imports,
            )

        mappings: list[RawMapping] = []

        # 클래스뿐 아니라 인터페이스(default/static 메서드)·enum·중첩 타입까지
        for type_decl in tree.types or []:
            for decl in _iter_types(type_decl):
                mappings.extend(self._analyze_class(decl, framework))

        return FileAnalysisResult(
            source_file=file_path,
            package_name=package_name,
            imports=imports,
            mappings=mappings,
        )

    def _has_jdbc_imports(self, imports: list[str]) -> bool:
        """``org.springframework.jdbc``·``java.sql`` import 가 하나라도 있는지."""
        return any(
            any(imp.startswith(prefix) for prefix in (*_SPRING_JDBC_IMPORTS, *_RAW_JDBC_IMPORTS))
            for imp in imports
        )

    def _detect_framework(self, imports: list[str]) -> str:
        """Spring JDBC import 가 있으면 "Spring JDBC", 아니면 "JDBC"."""
        has_spring = any(
            imp.startswith(prefix) for imp in imports for prefix in _SPRING_JDBC_IMPORTS
        )
        has_raw = any(
            imp.startswith(prefix) for imp in imports for prefix in _RAW_JDBC_IMPORTS
        )
        if has_spring and has_raw:
            return "Spring JDBC"
        if has_spring:
            return "Spring JDBC"
        return "JDBC"

    def _analyze_class(self, class_decl, framework: str) -> list[RawMapping]:
        """타입 선언의 메서드·생성자 본문(중첩 타입 제외 — 호출자가 따로 순회)에서 매핑을 모은다."""
        mappings: list[RawMapping] = []
        class_name = class_decl.name

        for method in _members(class_decl):
            if not isinstance(method, _CALLABLE_DECLS) or method.body is None:
                continue
            method_name = method.name
            # 지역 문자열 변수(String sql = "..."; sql += "...")를 추적해 jdbc.query(sql) 같은
            # 변수 인자를 해석한다. 분기마다 다시 대입되는 변수는 대입된 모든 값을 후보로 본다.
            self._resolver.begin_method(method)
            try:
                mappings.extend(self._analyze_method(method, class_name, method_name, framework))
            finally:
                self._resolver.end_method()

        return mappings

    def _track_local(self, node) -> None:
        """지역 변수 선언/대입 하나를 ``resolver.locals`` 에 반영한다(JPA 분석기와 공용 구현)."""
        self._resolver.track_local(node)

    def _analyze_method(
        self, method, class_name: str, method_name: str, framework: str,
    ) -> list[RawMapping]:
        """메서드 본문의 JDBC 호출을 찾아 ``Class.method`` 위치의 매핑으로 만든다.

        SQL 은 보이나 테이블을 못 뽑으면(파싱 실패·동적 테이블) ``[메서드명]`` placeholder 행을 남긴다.
        """
        mappings: list[RawMapping] = []
        # 전위 순회 — 선언/대입이 그 뒤의 호출보다 먼저 나온다
        for _, node in method:
            if isinstance(node, (javalang.tree.LocalVariableDeclaration, javalang.tree.Assignment)):
                self._track_local(node)
                continue
            if not isinstance(node, javalang.tree.MethodInvocation):
                continue

            # Spring JdbcTemplate methods, then raw JDBC methods
            access = _JDBC_TEMPLATE_QUERY_METHODS.get(node.member) or _RAW_JDBC_METHODS.get(node.member)
            if access is None:
                continue

            location = f"{class_name}.{method_name}"
            for sql in self._extract_string_arguments(node):
                # SQL 로 보이는 인자만 — md.update("x".getBytes())·executor.execute(..) 같은
                # 무관한 호출을 '[update]' placeholder 행으로 기록하지 않는다.
                if not looks_like_sql(sql):
                    continue

                refs = self._sql_parser.parse(sql)

                if refs:
                    for ref in refs:
                        mappings.append(RawMapping(
                            table_name=ref.table_name,
                            class_or_method=location,
                            access_type=ref.access_type,
                            framework=framework,
                            annotation=node.member,
                        ))
                else:
                    # SQL 파싱 실패(또는 대상 테이블이 동적)여도 DB 접근 호출이 있었음을 기록
                    mappings.append(RawMapping(
                        table_name=f"[{node.member}]",
                        class_or_method=location,
                        access_type=access,
                        framework=framework,
                        annotation=node.member,
                    ))

        return mappings

    def _extract_string_arguments(
        self, invocation: javalang.tree.MethodInvocation,
    ) -> list[str]:
        """첫 번째 인자의 가능한 SQL 값들(리터럴·연결식·상수·지역 변수의 모든 대입 값·삼항식 양쪽)."""
        if not invocation.arguments:
            return []

        # 리터럴·연결식·상수 참조(SQL_FIND_ALL 등)를 해석한다. 연결식의 변수/호출 부분은 동적
        # 자리표시자 — 정적 조각만 이으면 ``"FROM " + t + " x"`` 의 별칭 x 가 테이블로 오인된다.
        return self._resolver.resolve_sql_candidates(invocation.arguments[0])
