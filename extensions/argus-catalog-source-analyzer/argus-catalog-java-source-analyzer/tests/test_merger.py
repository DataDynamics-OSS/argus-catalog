# SPDX-License-Identifier: Apache-2.0
"""Tests for result merger."""

from java_source_analyzer.jpa.merger import ResultMerger
from java_source_analyzer.models import FileAnalysisResult, RawMapping


class TestResultMerger:

    def setup_method(self):
        self.merger = ResultMerger()

    def test_ast_none_returns_regex(self):
        regex_result = FileAnalysisResult(
            source_file="Test.java",
            package_name="com.test",
            mappings=[
                RawMapping(table_name="users", class_or_method="Test", access_type="RW"),
            ],
        )
        result = self.merger.merge(None, regex_result)
        assert result is regex_result

    def test_deduplication(self):
        ast_result = FileAnalysisResult(
            source_file="Test.java",
            package_name="com.test",
            mappings=[
                RawMapping(table_name="users", class_or_method="User", access_type="RW",
                           framework="JPA", annotation="@Table"),
            ],
        )
        regex_result = FileAnalysisResult(
            source_file="Test.java",
            package_name="com.test",
            mappings=[
                RawMapping(table_name="users", class_or_method="User", access_type="RW",
                           framework="JPA", annotation="@Table"),
            ],
        )
        result = self.merger.merge(ast_result, regex_result)
        assert len(result.mappings) == 1

    def test_regex_ignored_when_ast_succeeded(self):
        # AST 파싱 성공 시 정규식 결과(중첩 어노테이션 name 오탐 등)는 합치지 않는다.
        ast_result = FileAnalysisResult(
            source_file="Test.java",
            package_name="com.test",
            mappings=[
                RawMapping(table_name="users", class_or_method="User", access_type="RW"),
            ],
        )
        regex_result = FileAnalysisResult(
            source_file="Test.java",
            package_name="com.test",
            mappings=[
                RawMapping(table_name="users", class_or_method="User", access_type="RW"),
                RawMapping(table_name="uk_user_email", class_or_method="User", access_type="RW"),
            ],
        )
        result = self.merger.merge(ast_result, regex_result)
        assert {m.table_name for m in result.mappings} == {"users"}

    def test_access_type_merge(self):
        # AST 결과 안의 같은 (위치, 테이블) 중복은 접근유형을 합친다(R + W = RW).
        ast_result = FileAnalysisResult(
            source_file="Test.java",
            package_name="com.test",
            mappings=[
                RawMapping(table_name="users", class_or_method="UserRepo", access_type="R"),
                RawMapping(table_name="users", class_or_method="UserRepo", access_type="W"),
            ],
        )
        regex_result = FileAnalysisResult(source_file="Test.java", package_name="com.test")
        result = self.merger.merge(ast_result, regex_result)
        assert len(result.mappings) == 1
        assert result.mappings[0].access_type == "RW"
