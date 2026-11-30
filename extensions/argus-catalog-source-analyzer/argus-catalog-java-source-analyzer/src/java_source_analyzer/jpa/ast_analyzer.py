# SPDX-License-Identifier: Apache-2.0
"""javalang AST 기반 JPA/Hibernate 분석기.

Java 소스를 AST 로 파싱해 JPA 어노테이션(@Entity/@Table/@JoinTable 등), JPQL/네이티브 쿼리
(@NamedQuery·@Query·createQuery 등), EntityManager/Session 메서드 호출에서 테이블 매핑을 추출한다.
JPQL 에서 나온 이름은 엔티티 이름이므로 ``entity_ref=True`` 로 표시해 스캐너가 나중에 테이블로 바꾼다.
"""

from __future__ import annotations

import logging

import javalang

from java_source_analyzer.java_strings import ConstantResolver, normalize_text_blocks
from java_source_analyzer.jpa.sql_parser import SqlParser, looks_like_sql
from java_source_analyzer.models import FileAnalysisResult, RawMapping

logger = logging.getLogger(__name__)

# EntityManager/Session 메서드 → 접근 유형(엔티티 클래스는 AST 만으로 알 수 없어 placeholder 행으로 기록)
_EM_METHODS: dict[str, str] = {
    "persist": "W",
    "merge": "W",
    "remove": "W",
    "find": "R",
    "getReference": "R",
    "refresh": "R",
}

# 'name' 요소에 테이블 이름을 갖는 어노테이션
_TABLE_ANNOTATIONS = {"Table", "SecondaryTable", "CollectionTable"}

# 'name' 요소에 조인 테이블 이름을 갖는 어노테이션
_JOIN_TABLE_ANNOTATIONS = {"JoinTable"}

# Named query annotations
_NAMED_QUERY_ANNOTATIONS = {"NamedQuery", "NamedNativeQuery"}
_NAMED_QUERIES_ANNOTATIONS = {"NamedQueries", "NamedNativeQueries"}

# 반복 어노테이션 컨테이너 — 안의 개별 어노테이션으로 펼쳐서 처리한다
_CONTAINER_ANNOTATIONS = {"SecondaryTables"}

# Relationship annotations
_RELATIONSHIP_ANNOTATIONS = {"OneToMany", "ManyToOne", "OneToOne", "ManyToMany"}

# 필드/getter 에 붙는 테이블 지정 어노테이션(연관·컬렉션 테이블)
_MEMBER_TABLE_ANNOTATIONS = _JOIN_TABLE_ANNOTATIONS | {"CollectionTable"}

# EntityManager/Session 메서드로 볼 수신자 — list.remove()/map.merge() 같은 무관한 호출을
# '[EntityManager.x]' placeholder 행으로 기록하지 않도록 수신자 이름으로 제한한다.
_EM_RECEIVER_NAMES = {
    "em", "entitymanager", "getentitymanager", "session", "getsession", "currentsession",
    "getcurrentsession", "opensession", "hibernatetemplate", "gethibernatetemplate",
}
_EM_RECEIVER_HINTS = ("entitymanager", "session")
_EM_RECEIVER_SUFFIXES = ("dao", "repository", "repo")

# Spring Data JPA 리포지토리 import(@Query)
_SPRING_DATA_JPA_PREFIX = "org.springframework.data.jpa"


def _is_em_receiver(name: str) -> bool:
    """수신자 이름이 EntityManager/Session(또는 dao·repository) 으로 보이는지."""
    n = (name or "").lower()
    if not n:
        return False
    return (
        n in _EM_RECEIVER_NAMES
        or any(h in n for h in _EM_RECEIVER_HINTS)
        or n.endswith(_EM_RECEIVER_SUFFIXES)
    )


def _receiver_map(root) -> dict[int, str]:
    """체인 호출(``this.em.persist()``·``getSession().remove()``)의 선택자 호출 → 수신자 이름."""
    out: dict[int, str] = {}
    for _, node in root:
        selectors = getattr(node, "selectors", None)
        if not selectors:
            continue
        if isinstance(node, javalang.tree.This):
            prev = "this"
        else:
            prev = getattr(node, "member", "") or ""
        for sel in selectors:
            if isinstance(sel, javalang.tree.MethodInvocation):
                out[id(sel)] = prev
            prev = getattr(sel, "member", "") or ""
    return out


def _receiver_of(node: javalang.tree.MethodInvocation, receivers: dict[int, str]) -> str:
    """메서드 호출의 수신자 이름 — 체인 호출이면 직전 선택자, 아니면 qualifier 의 마지막 부분."""
    if id(node) in receivers:
        return receivers[id(node)]
    return (node.qualifier or "").rsplit(".", 1)[-1]


def _simple_name(anno: javalang.tree.Annotation) -> str:
    """어노테이션 단순 이름 — ``@javax.persistence.Table`` 처럼 정규화된 이름도 ``Table`` 로 본다."""
    return (anno.name or "").rsplit(".", 1)[-1]


_TYPE_DECLS = (javalang.tree.ClassDeclaration, javalang.tree.InterfaceDeclaration)


def _iter_classes(decl):
    """클래스/인터페이스와 그 안의 중첩 타입 선언을 차례로 돌려준다(인터페이스: Spring Data @Query)."""
    yield decl
    for member in decl.body or []:
        if isinstance(member, _TYPE_DECLS):
            yield from _iter_classes(member)


# JPA EntityManager / Hibernate Session 쿼리 생성 메서드 — 네이티브(SQL) 여부.
#   Hibernate 5: createSQLQuery(SQL), Hibernate 6: createSelectionQuery/createMutationQuery(HQL),
#   createNativeMutationQuery(SQL)
_NATIVE_QUERY_METHODS = {"createNativeQuery", "createSQLQuery", "createNativeMutationQuery"}
_QUERY_METHODS = {"createQuery", "createSelectionQuery", "createMutationQuery"} | _NATIVE_QUERY_METHODS

class JpaAstAnalyzer:
    """javalang 으로 Java 소스를 파싱해 JPA 테이블 매핑을 추출한다."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()
        # 스캐너가 프로젝트 전체에서 모은 단순 문자열 상수({Type.FIELD: 값}) — 다른 파일의
        # ``Tables.ORDERS`` 같은 참조 해석용. 단독 사용 시 비어 있어도 같은 파일 상수는 해석한다.
        self.external_constants: dict[str, str] = {}
        self._resolver = ConstantResolver()

    def analyze(self, source_code: str, file_path: str) -> FileAnalysisResult | None:
        """소스를 파싱해 JPA 관련 테이블 매핑 전체를 추출한다.

        javalang 이 파싱하지 못하면 None(호출자가 정규식 결과로 대체). JPA/Hibernate/Spring Data JPA
        import 가 없으면 매핑 없는 결과를 반환한다.
        """
        try:
            # 텍스트 블록("""...""")은 javalang 이 토크나이즈하지 못하므로 일반 리터럴로 바꿔 파싱
            tree = javalang.parse.parse(normalize_text_blocks(source_code))
        except (javalang.parser.JavaSyntaxError, javalang.tokenizer.LexerError, Exception) as e:
            logger.debug("javalang parse failed for %s: %s", file_path, e)
            return None

        package_name = tree.package.name if tree.package else ""
        imports = [imp.path for imp in (tree.imports or [])]
        self._resolver = ConstantResolver(tree, self.external_constants)

        # JPA 를 쓰지 않는 파일이면 빈 결과
        if not self._has_jpa_imports(imports):
            return FileAnalysisResult(
                source_file=file_path,
                package_name=package_name,
                imports=imports,
            )

        framework = self._detect_framework(imports)
        mappings: list[RawMapping] = []
        entities: dict[str, str] = {}

        # 정규식 결과는 AST 실패 시에만 쓰이므로(merger) 중첩 클래스까지 AST 로 다룬다.
        for type_decl in tree.types or []:
            if not isinstance(type_decl, _TYPE_DECLS):
                continue
            for class_decl in _iter_classes(type_decl):
                mappings.extend(self._analyze_class(class_decl, framework, entities))

        return FileAnalysisResult(
            source_file=file_path,
            package_name=package_name,
            imports=imports,
            mappings=mappings,
            entities=entities,
        )

    def _has_jpa_imports(self, imports: list[str]) -> bool:
        """JPA(javax/jakarta.persistence)·Hibernate·Spring Data JPA 패키지를 import 하는지."""
        for imp in imports:
            if (
                imp.startswith("javax.persistence")
                or imp.startswith("jakarta.persistence")
                or imp.startswith("org.hibernate")
                or imp.startswith(_SPRING_DATA_JPA_PREFIX)
            ):
                return True
        return False

    def _detect_framework(self, imports: list[str]) -> str:
        """import 로 프레임워크 이름 결정(JPA/Hibernate, Hibernate, JPA)."""
        has_jpa = False
        has_hibernate = False
        for imp in imports:
            if imp.startswith("javax.persistence") or imp.startswith("jakarta.persistence"):
                has_jpa = True
            if imp.startswith("org.hibernate"):
                has_hibernate = True
        if has_jpa and has_hibernate:
            return "JPA/Hibernate"
        if has_hibernate:
            return "Hibernate"
        return "JPA"

    def _analyze_class(
        self, class_decl, framework: str, entities: dict[str, str] | None = None,
    ) -> list[RawMapping]:
        """클래스(또는 인터페이스) 선언 하나의 매핑 전체를 추출한다. ``entities`` 에 엔티티 이름 → 테이블을 기록."""
        mappings: list[RawMapping] = []
        class_name = class_decl.name

        # 1. Class-level annotations
        mappings.extend(self._extract_entity_table(class_decl, framework, entities))
        mappings.extend(self._extract_named_queries(class_decl, class_name, framework))

        # 2. Field-level annotations
        mappings.extend(self._extract_field_mappings(class_decl, class_name, framework))

        # 3. Method-level @Query (Spring Data JPA)
        mappings.extend(self._extract_spring_data_queries(class_decl, framework))

        # 4. Method body analysis
        mappings.extend(self._extract_method_queries(class_decl, framework))

        return mappings

    def _qualified_table(self, anno: javalang.tree.Annotation) -> str | None:
        """``@Table(catalog=, schema=, name=)`` → ``catalog.schema.name`` (name 을 해석 못 하면 None)."""
        name = self._get_annotation_element(anno, "name")
        if not name:
            return None
        return self._qualify(anno, name)

    def _qualify(self, anno: javalang.tree.Annotation, name: str) -> str:
        """어노테이션의 catalog/schema 요소를 ``name`` 앞에 붙인다(없는 부분은 생략)."""
        parts = [
            self._get_annotation_element(anno, "catalog", positional=False),
            self._get_annotation_element(anno, "schema", positional=False),
            name,
        ]
        return ".".join(p for p in parts if p)

    def _extract_spring_data_queries(self, class_decl, framework: str) -> list[RawMapping]:
        """리포지토리 메서드의 ``@Query`` — nativeQuery=true 면 SQL, 아니면 JPQL(엔티티 이름)."""
        mappings: list[RawMapping] = []
        for method in class_decl.methods or []:
            for anno in method.annotations or []:
                if _simple_name(anno) != "Query":
                    continue
                query = self._get_annotation_element(anno, "value", sql=True)
                if not query:
                    continue
                is_native = self._get_annotation_flag(anno, "nativeQuery")
                for ref in self._sql_parser.parse(query, is_jpql=not is_native):
                    mappings.append(RawMapping(
                        table_name=ref.table_name,
                        class_or_method=f"{class_decl.name}.{method.name}",
                        access_type=ref.access_type,
                        framework=framework,
                        annotation="@Query",
                        entity_ref=not is_native,
                    ))
        return mappings

    def _extract_entity_table(
        self, class_decl, framework: str, entities: dict[str, str] | None = None,
    ) -> list[RawMapping]:
        """클래스 수준 @Entity/@Table/@SecondaryTable(s)/@CollectionTable/@JoinTable 매핑을 추출한다.

        테이블 이름은 ``catalog``/``schema`` 요소를 붙여 ``catalog.schema.name`` 으로 보고하고, ``name`` 이
        상수 참조면 같은 파일(및 스캐너 전역) 상수로 해석한다. 해석 못 하면 지어내지 않고 엔티티
        이름(기본값=클래스명, JPA 기본 테이블명 규칙)으로 대체한다.
        """
        mappings: list[RawMapping] = []
        annotations = self._expand_containers(class_decl.annotations or [])

        entity_anno = next((a for a in annotations if _simple_name(a) == "Entity"), None)
        entity_name = class_decl.name
        if entity_anno is not None:
            entity_name = self._get_annotation_element(entity_anno, "name") or class_decl.name
        primary_table = None
        table_anno = None

        for anno in annotations:
            simple = _simple_name(anno)
            # @Table(name="...") / @SecondaryTable / @CollectionTable
            if simple in _TABLE_ANNOTATIONS:
                if simple == "Table":
                    table_anno = anno
                name = self._qualified_table(anno)
                if name:
                    if simple == "Table":
                        primary_table = name
                    mappings.append(RawMapping(
                        table_name=name,
                        class_or_method=class_decl.name,
                        access_type="RW",
                        framework=framework,
                        annotation=f"@{simple}",
                    ))

            # @JoinTable(name="...")
            if simple in _JOIN_TABLE_ANNOTATIONS:
                name = self._qualified_table(anno)
                if name:
                    mappings.append(RawMapping(
                        table_name=name,
                        class_or_method=class_decl.name,
                        access_type="RW",
                        framework=framework,
                        annotation=f"@{simple}",
                    ))

        # @Table name 이 없거나 해석 불가인 @Entity → 엔티티 이름(기본=클래스명)을 테이블 이름으로
        if entity_anno is not None and primary_table is None:
            primary_table = self._qualify(table_anno, entity_name) if table_anno else entity_name
            mappings.append(RawMapping(
                table_name=primary_table,
                class_or_method=class_decl.name,
                access_type="RW",
                framework=framework,
                annotation="@Entity",
            ))

        if entity_anno is not None and entities is not None:
            entities[entity_name] = primary_table

        return mappings

    def _extract_named_queries(
        self,
        class_decl: javalang.tree.ClassDeclaration,
        class_name: str,
        framework: str,
    ) -> list[RawMapping]:
        """클래스의 @NamedQuery/@NamedNativeQuery(및 @NamedQueries 등 컨테이너) 쿼리에서 테이블을 추출한다."""
        mappings: list[RawMapping] = []
        annotations = class_decl.annotations or []

        for anno in annotations:
            simple = _simple_name(anno)
            if simple in _NAMED_QUERY_ANNOTATIONS:
                mappings.extend(
                    self._parse_query_annotation(anno, class_name, framework),
                )
            elif simple in _NAMED_QUERIES_ANNOTATIONS:
                # @NamedQueries({@NamedQuery(...), @NamedQuery(...)})
                inner_annos = self._get_annotation_array(anno)
                for inner in inner_annos:
                    mappings.extend(
                        self._parse_query_annotation(inner, class_name, framework),
                    )

        return mappings

    def _parse_query_annotation(
        self, anno: javalang.tree.Annotation, class_name: str, framework: str,
    ) -> list[RawMapping]:
        """@NamedQuery(JPQL, entity_ref) 또는 @NamedNativeQuery(SQL) 하나를 파싱한다."""
        query = self._get_annotation_element(anno, "query", sql=True)
        if not query:
            return []

        is_native = "Native" in _simple_name(anno)
        refs = self._sql_parser.parse(query, is_jpql=not is_native)

        mappings = []
        for ref in refs:
            mappings.append(RawMapping(
                table_name=ref.table_name,
                class_or_method=class_name,
                access_type=ref.access_type,
                framework=framework,
                annotation=f"@{_simple_name(anno)}",
                entity_ref=not is_native,
            ))
        return mappings

    def _extract_field_mappings(
        self,
        class_decl: javalang.tree.ClassDeclaration,
        class_name: str,
        framework: str,
    ) -> list[RawMapping]:
        """필드·getter(프로퍼티 접근)에 붙은 @JoinTable/@CollectionTable 을 추출한다."""
        mappings: list[RawMapping] = []

        members = list(class_decl.fields or []) + list(class_decl.methods or [])
        for member in members:
            for anno in self._expand_containers(member.annotations or []):
                simple = _simple_name(anno)
                if simple in _MEMBER_TABLE_ANNOTATIONS:
                    name = self._qualified_table(anno)
                    if name:
                        mappings.append(RawMapping(
                            table_name=name,
                            class_or_method=class_name,
                            access_type="RW",
                            framework=framework,
                            annotation=f"@{simple}",
                        ))

        return mappings

    def _extract_method_queries(
        self, class_decl: javalang.tree.ClassDeclaration, framework: str,
    ) -> list[RawMapping]:
        """메서드·생성자 본문의 쿼리 생성 호출(createQuery 등)과 EntityManager/Session 호출을 추출한다."""
        mappings: list[RawMapping] = []

        # 생성자 본문의 쿼리도 포함(정규식 fallback 없이도 누락되지 않도록)
        constructors = list(getattr(class_decl, "constructors", None) or [])
        for method in list(class_decl.methods or []) + constructors:
            method_name = method.name
            if method.body is None:
                continue
            receivers = _receiver_map(method)
            # 지역 문자열 변수(String q = "..."; em.createQuery(q))를 추적 — 분기마다 다시 대입되면
            # 대입된 모든 값을 후보로 본다(JDBC 분석기와 같은 규칙)
            self._resolver.begin_method(method)

            # Walk the method body (전위 순회 — 선언/대입이 그 뒤의 호출보다 먼저 나온다)
            for _, node in method:
                if isinstance(node, (javalang.tree.LocalVariableDeclaration, javalang.tree.Assignment)):
                    self._resolver.track_local(node)
                    continue
                if not isinstance(node, javalang.tree.MethodInvocation):
                    continue
                if node.member in _QUERY_METHODS:
                    for sql in self._extract_string_arguments(node):
                        if not looks_like_sql(sql):
                            continue
                        is_native = node.member in _NATIVE_QUERY_METHODS
                        refs = self._sql_parser.parse(sql, is_jpql=not is_native)
                        for ref in refs:
                            mappings.append(RawMapping(
                                table_name=ref.table_name,
                                class_or_method=f"{class_decl.name}.{method_name}",
                                access_type=ref.access_type,
                                framework=framework,
                                annotation=node.member,
                                entity_ref=not is_native,
                            ))

                elif node.member in _EM_METHODS and _is_em_receiver(_receiver_of(node, receivers)):
                    access = _EM_METHODS[node.member]
                    # find/getReference 의 첫 인자는 엔티티 클래스, persist/merge/remove 는 엔티티 인스턴스다.
                    # AST 만으로는 엔티티 클래스를 확정할 수 없어 호출 사실만 placeholder 행으로 기록한다.
                    mappings.append(RawMapping(
                        table_name=f"[EntityManager.{node.member}]",
                        class_or_method=f"{class_decl.name}.{method_name}",
                        access_type=access,
                        framework=framework,
                        annotation=f"EntityManager.{node.member}",
                    ))
            self._resolver.end_method()

        return mappings

    def _get_annotation_element(
        self, anno: javalang.tree.Annotation, key: str,
        positional: bool = True, sql: bool = False,
    ) -> str | None:
        """어노테이션 요소의 문자열 값을 꺼낸다.

        @Table(name="X") 와 @Table("X") 형식을 모두 처리한다. 값이 상수 참조/연결식이면
        ``ConstantResolver`` 로 해석한다(해석 불가면 None). ``sql=True`` 면 연결식의 알 수 없는
        부분을 동적 자리표시자로 채운다. ``positional=False`` 면 단일 값 형식(@X("v"))을 이 키로 보지 않는다.
        """
        if anno.element is None:
            return None

        # @Table(name="X") - element-value pairs
        if isinstance(anno.element, list):
            for ev in anno.element:
                if isinstance(ev, javalang.tree.ElementValuePair) and ev.name == key:
                    return self._resolve_value(ev.value, sql)
            return None

        # @Table("X") / @Query("...") - single value (= value 요소)
        if positional and key in ("name", "value") and not isinstance(
            anno.element, javalang.tree.Annotation,
        ):
            return self._resolve_value(anno.element, sql)
        return None

    def _resolve_value(self, value, sql: bool) -> str | None:
        """요소 값을 문자열로 해석(배열은 공백으로 연결, 한 조각이라도 해석 불가면 None)."""
        if isinstance(value, javalang.tree.ElementArrayValue):
            # @Query({"SELECT ...", "FROM ..."}) 같은 배열 값은 이어 붙인다
            parts = [self._resolve_value(v, sql) for v in value.values or []]
            if any(p is None for p in parts):
                return None
            return " ".join(parts)
        if sql:
            return self._resolver.resolve_sql(value)
        return self._resolver.resolve(value)

    def _get_annotation_flag(self, anno: javalang.tree.Annotation, key: str) -> bool:
        """``@Query(nativeQuery = true)`` 같은 boolean 요소."""
        if isinstance(anno.element, list):
            for ev in anno.element:
                if (isinstance(ev, javalang.tree.ElementValuePair) and ev.name == key
                        and isinstance(ev.value, javalang.tree.Literal)):
                    return ev.value.value == "true"
        return False

    def _get_annotation_array(
        self, anno: javalang.tree.Annotation,
    ) -> list[javalang.tree.Annotation]:
        """@NamedQueries({...}) 형식 컨테이너에서 개별 어노테이션 목록을 꺼낸다."""
        # javalang 은 {…} 배열 값을 ElementArrayValue(values=[…]) 로 준다 — 단일/배열/value= 형식 모두 평탄화.
        #   @NamedQueries(@NamedQuery(...))                  → element = Annotation
        #   @NamedQueries({@NamedQuery(...), ...})           → element = ElementArrayValue
        #   @NamedQueries(value = {@NamedQuery(...), ...})   → element = [ElementValuePair(value=ElementArrayValue)]
        def flatten(value) -> list[javalang.tree.Annotation]:
            if isinstance(value, javalang.tree.Annotation):
                return [value]
            if isinstance(value, javalang.tree.ElementArrayValue):
                value = value.values or []
            if isinstance(value, list):
                out: list[javalang.tree.Annotation] = []
                for item in value:
                    if isinstance(item, javalang.tree.ElementValuePair):
                        if item.name == "value":
                            out.extend(flatten(item.value))
                    else:
                        out.extend(flatten(item))
                return out
            return []

        return flatten(anno.element)

    def _expand_containers(
        self, annotations: list[javalang.tree.Annotation],
    ) -> list[javalang.tree.Annotation]:
        """``@SecondaryTables({@SecondaryTable(...), ...})`` 같은 컨테이너를 개별 어노테이션으로 펼친다."""
        out: list[javalang.tree.Annotation] = []
        for anno in annotations:
            if _simple_name(anno) in _CONTAINER_ANNOTATIONS:
                out.extend(self._get_annotation_array(anno))
            else:
                out.append(anno)
        return out

    def _extract_string_arguments(
        self, invocation: javalang.tree.MethodInvocation,
    ) -> list[str]:
        """첫 번째 인자의 가능한 쿼리 문자열들(지역 변수의 모든 대입 값·삼항식 양쪽 포함)."""
        if not invocation.arguments:
            return []

        # 리터럴·연결식("SELECT " + "FROM users")·상수 참조를 해석한다. 연결식의 변수/호출 부분은
        # 동적 자리표시자 — 정적 조각만 이으면 ``"FROM " + t + " x"`` 의 별칭 x 가 테이블로 오인된다.
        return self._resolver.resolve_sql_candidates(invocation.arguments[0])
