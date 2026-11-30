# SPDX-License-Identifier: Apache-2.0
"""모든 Python 프레임워크 분석기가 공유하는 AST·정규식 결과 병합기."""

from __future__ import annotations

from python_source_analyzer.models import FileAnalysisResult, RawMapping

# 테이블 '선언'(모델/Table 정의) 패턴 — AST 가 같은 테이블(이름 마지막 부분 기준)을 이미 선언으로
# 보고했으면 정규식 결과는 버린다. 정규식은 schema(__table_args__/Table(schema=)/따옴표 db_table)를
# 모르고 위치 규칙도 달라, 합치면 ``orders`` 와 ``sales.orders`` 같은 중복 행이 생긴다.
_DECL_PATTERNS = {
    "__tablename__", "Table()", "class(Base)", "Meta.db_table", "Model(auto)", "ManyToManyField(db_table)",
}


# 클래스 자체의 테이블 선언(클래스당 하나) — AST 가 어떤 클래스의 선언을 보고했으면 같은 클래스의
# 정규식 선언 행은 이름과 무관하게 버린다. 정규식이 db_table 을 놓쳐 ``Model(auto)`` 로 소문자 클래스
# 이름(``customer``)을 지어내도 AST 의 ``crm_customer`` 와 겹쳐 보고되지 않도록.
_CLASS_DECL_PATTERNS = {"__tablename__", "class(Base)", "Meta.db_table", "Model(auto)"}


def _base_name(table: str) -> str:
    """스키마를 뗀 테이블 이름(소문자, 인용 부호 제거) — 선언 중복 판단 키."""
    return table.rsplit(".", 1)[-1].strip('"`[]').lower()


class ResultMerger:
    """AST·정규식 분석 결과를 합치고 중복을 제거한다(Java 와 달리 AST 성공 시에도 정규식 결과를 보탠다)."""

    def merge(
        self,
        ast_result: FileAnalysisResult | None,
        regex_result: FileAnalysisResult,
    ) -> FileAnalysisResult:
        """AST 결과를 기준으로 정규식 결과를 병합한다.

        - AST 가 None(파싱 실패)이면 정규식 결과를 그대로 쓴다.
        - 정규식의 테이블 선언 행은 AST 가 같은 테이블(또는 같은 클래스의 선언)을 보고했으면 버린다.
        - 나머지는 (class_or_function, table_name) 키로 합치고, 접근 유형이 다르면 RW 로 합친다.
        """
        if ast_result is None:
            return regex_result

        merged = FileAnalysisResult(
            source_file=ast_result.source_file,
            module_path=ast_result.module_path or regex_result.module_path,
            imports=ast_result.imports or regex_result.imports,
            mappings=list(ast_result.mappings),
        )

        existing: dict[tuple[str, str], RawMapping] = {}
        for m in merged.mappings:
            key = (m.class_or_function, m.table_name)
            existing[key] = m

        ast_decls = {_base_name(m.table_name) for m in ast_result.mappings if m.pattern in _DECL_PATTERNS}
        ast_decl_classes = {
            m.class_or_function for m in ast_result.mappings if m.pattern in _CLASS_DECL_PATTERNS
        }
        for m in regex_result.mappings:
            if m.pattern in _DECL_PATTERNS and _base_name(m.table_name) in ast_decls:
                continue
            if m.pattern in _CLASS_DECL_PATTERNS and m.class_or_function in ast_decl_classes:
                continue
            key = (m.class_or_function, m.table_name)
            if key in existing:
                existing[key] = self._merge_access(existing[key], m)
            else:
                existing[key] = m
                merged.mappings.append(m)

        merged.mappings = list(existing.values())
        return merged

    def _merge_access(self, a: RawMapping, b: RawMapping) -> RawMapping:
        """접근 유형 합치기: 같으면 a 그대로, 다르면 RW."""
        if a.access_type == b.access_type:
            return a
        return RawMapping(
            table_name=a.table_name,
            class_or_function=a.class_or_function,
            access_type="RW",
            framework=a.framework or b.framework,
            pattern=a.pattern or b.pattern,
        )
