# SPDX-License-Identifier: Apache-2.0
"""JDBC AST·정규식 분석 결과 선택/중복 제거."""

from __future__ import annotations

from java_source_analyzer.models import FileAnalysisResult


class JdbcResultMerger:
    """JDBC AST 결과와 정규식 결과 중 하나를 고른다(JPA merger 와 같은 규칙)."""

    def merge(
        self,
        ast_result: FileAnalysisResult | None,
        regex_result: FileAnalysisResult,
    ) -> FileAnalysisResult:
        """AST 파싱에 성공한 파일은 AST 결과만 쓴다.

        AST 가 메서드 경계·상수/지역 변수 해석까지 정확히 다루므로 정규식 결과를 합치면
        정규식의 메서드 추정 오차(접근 제한자 없는 메서드의 SQL 이 앞 메서드로 귀속되는 등)로
        가짜 (메서드, 테이블) 행만 늘어난다. AST 파싱이 실패한 파일(``None``)만 정규식 결과로 대체한다.
        같은 (위치, 테이블, 접근 유형) 의 중복 행은 하나로 합친다.
        """
        if ast_result is None:
            return regex_result

        seen: set[tuple[str, str, str]] = set()
        mappings = []
        for m in ast_result.mappings:
            key = (m.class_or_method, m.table_name, m.access_type)
            if key not in seen:
                seen.add(key)
                mappings.append(m)

        return FileAnalysisResult(
            source_file=ast_result.source_file,
            package_name=ast_result.package_name or regex_result.package_name,
            imports=ast_result.imports or regex_result.imports,
            mappings=mappings,
        )
