# SPDX-License-Identifier: Apache-2.0
"""JPA AST·정규식 분석 결과 선택/중복 제거와 JPQL 엔티티 이름 → 테이블 이름 치환."""

from __future__ import annotations

from java_source_analyzer.models import FileAnalysisResult, RawMapping


class ResultMerger:
    """JPA AST·정규식 결과 중 하나를 고르고, 중복 행의 접근 유형을 합친다."""

    def merge(
        self,
        ast_result: FileAnalysisResult | None,
        regex_result: FileAnalysisResult,
    ) -> FileAnalysisResult:
        """두 결과를 합친다 — AST 결과가 있으면 그것만 쓴다.

        Rules:
        1. AST 파싱에 성공한 파일은 AST 결과만 쓴다. AST 가 정규식이 잡는 패턴(@Table/@SecondaryTable/
           @JoinTable/@CollectionTable/@NamedQuery/createQuery 등)을 모두 다루므로, 정규식 결과를
           합치면 오탐(중첩 어노테이션의 name 등)과 다른 class_or_method 키의 중복만 늘어난다.
        2. AST 파싱이 실패한 파일(``ast_result is None``)만 정규식 결과로 대체한다.
        3. 중복 제거 키: (class_or_method, table_name, entity_ref).
        4. 접근 유형: 합집합(R + W = RW).
        """
        if ast_result is None:
            return regex_result

        # Start with AST as base
        merged = FileAnalysisResult(
            source_file=ast_result.source_file,
            package_name=ast_result.package_name or regex_result.package_name,
            imports=ast_result.imports or regex_result.imports,
            mappings=list(ast_result.mappings),
            entities=dict(ast_result.entities),
        )

        # Build index of existing mappings
        existing: dict[tuple[str, str, bool], RawMapping] = {}
        for m in merged.mappings:
            # 엔티티 이름(JPQL)과 같은 이름의 실제 테이블은 아직 다른 것 — 해석 전에는 합치지 않는다
            key = (m.class_or_method, m.table_name, m.entity_ref)
            if key in existing:
                # Merge access types
                existing[key] = self._merge_access(existing[key], m)
            else:
                existing[key] = m

        # Update mappings with merged access types
        merged.mappings = list(existing.values())

        return merged

    def _merge_access(self, a: RawMapping, b: RawMapping) -> RawMapping:
        """접근 유형 합치기: 같으면 그대로, 다르면 RW(R + W = RW)."""
        access_a = a.access_type
        access_b = b.access_type

        if access_a == access_b:
            return a

        if {access_a, access_b} == {"R", "W"}:
            merged_access = "RW"
        elif "RW" in (access_a, access_b):
            merged_access = "RW"
        else:
            merged_access = "RW"

        return RawMapping(
            table_name=a.table_name,
            class_or_method=a.class_or_method,
            access_type=merged_access,
            framework=a.framework or b.framework,
            annotation=a.annotation or b.annotation,
            entity_ref=a.entity_ref and b.entity_ref,
        )


def resolve_entity_refs(results: list[FileAnalysisResult]) -> None:
    """JPQL/HQL 에서 나온 엔티티 이름(``entity_ref``)을 프로젝트 전체 엔티티의 테이블 이름으로 바꾼다.

    ``@Query("SELECT u FROM User u")``·``createQuery``·``@NamedQuery`` 는 테이블이 아니라 엔티티
    이름을 쓴다. 스캔한 모든 파일의 ``entities``(엔티티 이름 → 테이블)로 치환하고, 같은 엔티티
    이름이 서로 다른 테이블로 선언돼 모호하거나 스캔 범위에 없으면(외부 라이브러리 등) 그대로 둔다.
    치환 후 같은 (위치, 테이블) 이 생기면 접근 유형을 합친다(R + W = RW). 결과를 제자리 수정한다.
    """
    entity_map: dict[str, str] = {}
    ambiguous: set[str] = set()
    for r in results:
        for name, table in r.entities.items():
            if name in entity_map and entity_map[name] != table:
                ambiguous.add(name)
            entity_map.setdefault(name, table)

    merger = ResultMerger()
    for r in results:
        if not any(m.entity_ref for m in r.mappings):
            continue
        merged: dict[tuple[str, str], RawMapping] = {}
        for m in r.mappings:
            if m.entity_ref:
                key = m.table_name.rsplit(".", 1)[-1]   # FROM com.x.User u → User
                if key in entity_map and key not in ambiguous:
                    m.table_name = entity_map[key]
                    m.entity_ref = False
            k = (m.class_or_method, m.table_name)
            merged[k] = merger._merge_access(merged[k], m) if k in merged else m
        r.mappings = list(merged.values())
