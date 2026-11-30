# SPDX-License-Identifier: Apache-2.0
"""SqlParser CTE 처리 / ProjectDetector 버전 선택 회귀 테스트."""

from python_source_analyzer.project_detector import ProjectDetector
from python_source_analyzer.sql_parser import SqlParser


class TestSqlParserCte:

    def setup_method(self):
        self.parser = SqlParser()

    def test_cte_alias_not_reported(self):
        refs = self.parser.parse("WITH r AS (SELECT * FROM orders) SELECT * FROM r")
        assert {r.table_name for r in refs} == {"orders"}

    def test_cte_alias_not_reported_regex_fallback(self):
        refs = self.parser._parse_with_regex(
            "WITH r AS (SELECT * FROM orders), s AS (SELECT 1) SELECT * FROM r JOIN s")
        assert {r.table_name for r in refs} == {"orders"}

    def test_schema_qualified_same_name_kept(self):
        refs = self.parser.parse("WITH r AS (SELECT 1) SELECT * FROM r JOIN app.r x ON 1=1")
        assert {r.table_name for r in refs} == {"app.r"}


class TestProjectDetector:

    def test_classifier_versions_compared_numerically(self, tmp_path):
        (tmp_path / "setup.py").write_text(
            "classifiers=[\n"
            "  'Programming Language :: Python :: 3',\n"
            "  'Programming Language :: Python :: 3.9',\n"
            "  'Programming Language :: Python :: 3.12',\n"
            "]\n"
        )
        assert ProjectDetector()._from_setup_py(tmp_path).python_version == "3.12"

    def test_non_utf8_setup_cfg(self, tmp_path):
        (tmp_path / "setup.cfg").write_bytes("# 설정\npython_requires = '>=3.10'\n".encode("cp949"))
        assert ProjectDetector()._from_setup_cfg(tmp_path).python_version == "3.10"
