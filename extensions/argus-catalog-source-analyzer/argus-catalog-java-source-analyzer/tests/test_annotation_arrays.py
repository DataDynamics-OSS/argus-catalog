# SPDX-License-Identifier: Apache-2.0
"""배열형 JPA 어노테이션 회귀 — javalang 은 ``{…}`` 값을 ElementArrayValue 로 준다.

AST 우선 병합으로 바뀐 뒤 ``@NamedQueries({...})``/``@NamedNativeQueries({...})``/``@SecondaryTables({...})``
안의 테이블이 통째로 빠졌다(예전에는 정규식 결과가 메워 줬다).
"""

from pathlib import Path

from java_source_analyzer.jpa.ast_analyzer import JpaAstAnalyzer
from java_source_analyzer.jpa.merger import ResultMerger
from java_source_analyzer.jpa.regex_analyzer import JpaRegexAnalyzer
from java_source_analyzer.scanner import JavaSourceScanner

_ORDER = """package com.acme;
import javax.persistence.*;

@Entity
@Table(name = "orders")
@NamedQueries({
    @NamedQuery(name = "Order.withCustomer",
                query = "SELECT o FROM Order o, Customer c WHERE o.cid = c.id"),
    @NamedQuery(name = "Order.audit", query = "SELECT a FROM AuditEntry a")
})
@NamedNativeQueries(value = {
    @NamedNativeQuery(name = "Order.native", query = "SELECT * FROM order_history h")
})
@SecondaryTables({
    @SecondaryTable(name = "order_details"),
    @SecondaryTable(name = "order_extra", schema = "sales")
})
public class Order {
    @Id Long id;
}
"""

_SINGLE = """package com.acme;
import javax.persistence.*;

@Entity
@Table(name = "tags")
@NamedQueries(@NamedQuery(name = "Tag.all", query = "SELECT t FROM Tag t"))
@SecondaryTables(@SecondaryTable(name = "tag_meta"))
public class Tag { @Id Long id; }
"""


def _pairs(result):
    return {(m.table_name, m.annotation) for m in result.mappings}


def test_ast_reads_array_valued_annotations():
    got = _pairs(JpaAstAnalyzer().analyze(_ORDER, "Order.java"))
    assert {
        ("orders", "@Table"),
        ("Customer", "@NamedQuery"),
        ("AuditEntry", "@NamedQuery"),
        ("order_history", "@NamedNativeQuery"),
        ("order_details", "@SecondaryTable"),
        ("sales.order_extra", "@SecondaryTable"),
    } <= got


def test_ast_reads_single_element_containers():
    got = _pairs(JpaAstAnalyzer().analyze(_SINGLE, "Tag.java"))
    assert ("tag_meta", "@SecondaryTable") in got
    assert ("Tag", "@NamedQuery") in got


def test_merged_result_keeps_array_valued_tables():
    ast = JpaAstAnalyzer().analyze(_ORDER, "Order.java")
    rx = JpaRegexAnalyzer().analyze(_ORDER, "Order.java")
    tables = {m.table_name for m in ResultMerger().merge(ast, rx).mappings}
    assert {"orders", "Customer", "AuditEntry", "order_history",
            "order_details", "sales.order_extra"} <= tables


def test_scanner_resolves_named_query_entities_from_arrays(tmp_path: Path):
    src = tmp_path / "src/main/java/com/acme"
    src.mkdir(parents=True)
    (src / "Order.java").write_text(_ORDER)
    (src / "Customer.java").write_text(
        "package com.acme;\nimport javax.persistence.*;\n"
        "@Entity @Table(name = \"customers\") public class Customer { @Id Long id; }\n")
    rows = {(m.table_name, m.class_or_method) for m in JavaSourceScanner("p", tmp_path).scan()}
    # JPQL 엔티티명 Order/Customer 가 실제 테이블로 해석된다
    assert ("customers", "Order") in rows
    assert ("orders", "Order") in rows
    assert ("order_history", "Order") in rows
