# SPDX-License-Identifier: Apache-2.0
"""Tests for SQLAlchemy analyzers."""

from tests.conftest import load_fixture
from python_source_analyzer.sqlalchemy_analyzer.ast_analyzer import SqlAlchemyAstAnalyzer
from python_source_analyzer.sqlalchemy_analyzer.regex_analyzer import SqlAlchemyRegexAnalyzer


class TestSqlAlchemyAstORM:

    def setup_method(self):
        self.analyzer = SqlAlchemyAstAnalyzer()
        self.source = load_fixture("sample_sqlalchemy_orm.py")

    def test_tablename_extraction(self):
        result = self.analyzer.analyze(self.source, "models.py")
        assert result is not None
        table_names = {m.table_name for m in result.mappings}
        assert "users" in table_names
        assert "roles" in table_names
        assert "orders" in table_names

    def test_core_table(self):
        result = self.analyzer.analyze(self.source, "models.py")
        assert result is not None
        table_names = {m.table_name for m in result.mappings}
        assert "user_roles" in table_names

    def test_access_type(self):
        result = self.analyzer.analyze(self.source, "models.py")
        assert result is not None
        for m in result.mappings:
            assert m.access_type == "RW"

    def test_framework(self):
        result = self.analyzer.analyze(self.source, "models.py")
        assert result is not None
        assert all(m.framework == "SQLAlchemy" for m in result.mappings)


class TestSqlAlchemyAstCore:

    def setup_method(self):
        self.analyzer = SqlAlchemyAstAnalyzer()
        self.source = load_fixture("sample_sqlalchemy_core.py")

    def test_core_tables(self):
        result = self.analyzer.analyze(self.source, "core.py")
        assert result is not None
        table_names = {m.table_name for m in result.mappings}
        assert "products" in table_names
        assert "categories" in table_names

    def test_text_sql(self):
        result = self.analyzer.analyze(self.source, "core.py")
        assert result is not None
        table_names = {m.table_name for m in result.mappings}
        # text("SELECT ... FROM products p JOIN categories c ...")
        assert "products" in table_names
        assert "categories" in table_names

    def test_dml_functions(self):
        result = self.analyzer.analyze(self.source, "core.py")
        assert result is not None
        # select(products) -> R, insert(products) -> W, etc.
        product_mappings = [m for m in result.mappings if m.table_name == "products"]
        access_types = {m.access_type for m in product_mappings}
        assert "RW" in access_types or ("R" in access_types and "W" in access_types)


class TestSqlAlchemyRegex:

    def setup_method(self):
        self.regex = SqlAlchemyRegexAnalyzer()

    def test_orm_tablename(self):
        source = load_fixture("sample_sqlalchemy_orm.py")
        result = self.regex.analyze(source, "models.py")
        table_names = {m.table_name for m in result.mappings}
        assert "users" in table_names
        assert "roles" in table_names

    def test_core_table(self):
        source = load_fixture("sample_sqlalchemy_core.py")
        result = self.regex.analyze(source, "core.py")
        table_names = {m.table_name for m in result.mappings}
        assert "products" in table_names

    def test_non_sa_file(self):
        source = "def hello(): print('hello')"
        result = self.regex.analyze(source, "hello.py")
        assert len(result.mappings) == 0


class TestSqlAlchemyAstFalsePositives:
    """오탐 회귀: 무관한 .get() 호출, 선언 베이스 자체, 메서드 중복 기록."""

    def setup_method(self):
        self.analyzer = SqlAlchemyAstAnalyzer()

    def test_unrelated_get_not_session_call(self):
        src = (
            "import os\nfrom sqlalchemy.orm import Session\n"
            "def cfg(d):\n"
            "    os.environ.get('X')\n"
            "    d.get('k')\n"
            "    [].delete if False else None\n"
            "def load(session: Session):\n"
            "    session.get(User, 1)\n"
            "    self_db = None\n"
        )
        result = self.analyzer.analyze(src, "svc.py")
        calls = [(m.class_or_function, m.table_name) for m in result.mappings]
        assert calls == [("load", "[session.get]")]

    def test_declarative_base_not_a_table(self):
        src = load_fixture("sample_sqlalchemy_orm.py")
        result = self.analyzer.analyze(src, "models.py")
        assert "base" not in {m.table_name for m in result.mappings}

    def test_model_without_tablename_still_uses_class_name(self):
        src = (
            "from sqlalchemy.orm import DeclarativeBase\n"
            "class Base(DeclarativeBase):\n    pass\n"
            "class Product(Base):\n    pass\n"
        )
        result = self.analyzer.analyze(src, "m.py")
        assert {m.table_name for m in result.mappings} == {"product"}

    def test_method_session_calls_recorded_once(self):
        src = (
            "from sqlalchemy.orm import DeclarativeBase\n"
            "class Base(DeclarativeBase):\n    pass\n"
            "class User(Base):\n"
            "    __tablename__ = 'users'\n"
            "    def load(self, session):\n"
            "        return session.query(User).all()\n"
            "class Repo:\n"
            "    def save(self, obj):\n"
            "        def inner():\n"
            "            self.session.add(obj)\n"
            "        inner()\n"
        )
        result = self.analyzer.analyze(src, "m.py")
        calls = sorted(
            (m.class_or_function, m.table_name) for m in result.mappings if m.table_name.startswith("[")
        )
        assert calls == [("User.load", "[session.query]"), ("inner", "[session.add]")]
