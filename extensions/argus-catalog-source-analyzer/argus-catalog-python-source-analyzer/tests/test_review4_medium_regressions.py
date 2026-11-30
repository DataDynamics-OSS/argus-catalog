# SPDX-License-Identifier: Apache-2.0
"""4차 리뷰 Medium 회귀 테스트 — Python 분석기.

M4 Django ``db_table`` 정규식의 줄 끝 주석 허용, AST 선언이 있는 클래스의 정규식 선언 행 중복 제거.
"""

from python_source_analyzer.django_analyzer.regex_analyzer import DjangoRegexAnalyzer
from python_source_analyzer.models import FileAnalysisResult, RawMapping
from python_source_analyzer.merger import ResultMerger
from python_source_analyzer.scanner import PythonSourceScanner

MODELS = '''from django.db import models

class Customer(models.Model):
    name = models.CharField(max_length=10)

    class Meta:
        db_table = "crm_customer"  # legacy table
        ordering = ["name"]

class Invoice(models.Model):
    class Meta:
        db_table = 'billing_invoice' ; # trailing semicolon + comment

class Order(models.Model):
    class Meta:
        db_table = '"sales"."orders"'  # pg schema
'''

# AST 파싱이 실패하는(파이썬 2 문법) 파일 — 정규식 결과만 쓰인다
BROKEN = '''from django.db import models

class Payment(models.Model):
    class Meta:
        db_table = "pay_payment"  # legacy
    def f(self):
        print "py2"
'''


def _scan(tmp_path, files):
    for name, src in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(src)
    return {(m.source_file, m.class_or_function, m.table_name)
            for m in PythonSourceScanner("p", tmp_path).scan()}


def test_regex_db_table_with_trailing_comment():
    rows = {(m.class_or_function, m.table_name, m.pattern)
            for m in DjangoRegexAnalyzer().analyze(MODELS, "m.py").mappings}
    assert rows == {
        ("Customer", "crm_customer", "Meta.db_table"),
        ("Invoice", "billing_invoice", "Meta.db_table"),
        ("Order", "sales.orders", "Meta.db_table"),
    }


def test_regex_only_file_reports_db_table_not_class_name(tmp_path):
    rows = _scan(tmp_path, {"app/broken.py": BROKEN})
    assert rows == {("app/broken.py", "Payment", "pay_payment")}


def test_ast_file_has_no_bogus_model_auto_row(tmp_path):
    rows = _scan(tmp_path, {"app/models.py": MODELS})
    assert rows == {
        ("app/models.py", "Customer", "crm_customer"),
        ("app/models.py", "Invoice", "billing_invoice"),
        ("app/models.py", "Order", "sales.orders"),
    }


def test_merger_drops_regex_class_decl_when_ast_declared_class():
    """정규식이 db_table 을 놓쳐 Model(auto) 로 지어낸 이름은 AST 선언이 있는 클래스에서 버린다."""
    ast = FileAnalysisResult("m.py", "", [], [
        RawMapping("crm_customer", "Customer", "RW", "Django ORM", "Meta.db_table"),
    ])
    regex = FileAnalysisResult("m.py", "", [], [
        RawMapping("customer", "Customer", "RW", "Django ORM", "Model(auto)"),
        RawMapping("legacy", "Legacy", "RW", "Django ORM", "Model(auto)"),  # AST 가 모르는 클래스는 유지
        RawMapping("customer_tags", "Customer", "RW", "Django ORM", "ManyToManyField(db_table)"),
    ])
    rows = {(m.class_or_function, m.table_name) for m in ResultMerger().merge(ast, regex).mappings}
    assert rows == {("Customer", "crm_customer"), ("Legacy", "legacy"), ("Customer", "customer_tags")}
