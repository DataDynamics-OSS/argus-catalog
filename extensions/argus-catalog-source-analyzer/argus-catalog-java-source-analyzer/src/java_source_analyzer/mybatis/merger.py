# SPDX-License-Identifier: Apache-2.0
"""MyBatis 어노테이션 AST·정규식 분석 결과 병합(중복 제거)."""

from __future__ import annotations

from java_source_analyzer.models import FileAnalysisResult


class MyBatisResultMerger:
    """MyBatis AST·정규식 결과를 합친다(JPA/JDBC 와 달리 AST 성공 시에도 정규식 결과를 보탠다)."""

    def merge(
        self,
        ast_result: FileAnalysisResult | None,
        regex_result: FileAnalysisResult,
    ) -> FileAnalysisResult:
        """AST 결과를 기준으로 (class_or_method, table_name) 이 없는 정규식 행만 추가한다.

        AST 결과가 None(파싱 실패)이면 정규식 결과를 그대로 쓴다.
        """
        if ast_result is None:
            return regex_result

        merged = FileAnalysisResult(
            source_file=ast_result.source_file,
            package_name=ast_result.package_name or regex_result.package_name,
            imports=ast_result.imports or regex_result.imports,
            mappings=list(ast_result.mappings),
        )

        existing: set[tuple[str, str]] = {
            (m.class_or_method, m.table_name) for m in merged.mappings
        }

        for m in regex_result.mappings:
            key = (m.class_or_method, m.table_name)
            if key not in existing:
                existing.add(key)
                merged.mappings.append(m)

        return merged
