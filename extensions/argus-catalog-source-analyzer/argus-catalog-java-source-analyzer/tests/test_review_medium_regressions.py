# SPDX-License-Identifier: Apache-2.0
"""3차 리뷰 Medium(M1~M4)·Low(L2) 회귀 테스트.

M1 백틱 식별자, M2 MyBatis ``${}`` 동적 자리, M3 JDBC AST 우선·메서드 귀속, M4 JPQL 미탐,
L2 looks_like_sql 키워드 확장.
"""

import pytest

from java_source_analyzer.jdbc.ast_analyzer import JdbcAstAnalyzer
from java_source_analyzer.jdbc.merger import JdbcResultMerger
from java_source_analyzer.jdbc.regex_analyzer import JdbcRegexAnalyzer
from java_source_analyzer.jpa.ast_analyzer import JpaAstAnalyzer
from java_source_analyzer.jpa.merger import resolve_entity_refs
from java_source_analyzer.jpa.sql_parser import SqlParser, looks_like_sql
from java_source_analyzer.mybatis.annotation_analyzer import MyBatisAnnotationAnalyzer
from java_source_analyzer.mybatis.xml_analyzer import MyBatisXmlAnalyzer


def _refs(sql, is_jpql=False):
    return [(r.table_name, r.access_type) for r in SqlParser().parse(sql, is_jpql=is_jpql)]


# ---------------------------------------------------------------- M1 백틱


class TestBacktickIdentifiers:

    def test_select_backtick_table(self):
        assert _refs("SELECT * FROM `orders` o WHERE o.id = ?") == [("orders", "R")]

    def test_insert_backtick_table(self):
        assert _refs("INSERT INTO `order_history` (id) VALUES (?)") == [("order_history", "W")]

    def test_db_qualified_backticks(self):
        assert _refs("SELECT * FROM `sales`.`orders` o JOIN `crm`.customers c ON c.id = o.cid") == [
            ("sales.orders", "R"), ("crm.customers", "R"),
        ]

    def test_backtick_inside_string_literal_untouched(self):
        assert {t for t, _ in _refs("SELECT * FROM `t1` WHERE note = 'a`b'")} == {"t1"}

    def test_regex_fallback_strips_backticks(self):
        refs = SqlParser()._parse_with_regex('SELECT * FROM "sales"."orders" o')
        assert [r.table_name for r in refs] == ["sales.orders"]

    def test_mybatis_xml_include_with_backticks(self):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
<mapper namespace="com.acme.OrderMapper">
    <sql id="fromOrders">FROM `orders` o</sql>
    <select id="findAll">SELECT o.id <include refid="fromOrders"/></select>
    <insert id="ins">INSERT INTO `order_history` (id) VALUES (#{id})</insert>
</mapper>"""
        rows = {(m.class_or_method, m.table_name, m.access_type)
                for m in MyBatisXmlAnalyzer().analyze(xml, "OrderMapper.xml").mappings}
        assert rows == {
            ("OrderMapper.findAll", "orders", "R"),
            ("OrderMapper.ins", "order_history", "W"),
        }


# ---------------------------------------------------------------- M2 MyBatis ${}


_DYN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<mapper namespace="com.acme.OrderMapper">
    <select id="dyn">SELECT * FROM ${tableName} t WHERE t.id = #{id}</select>
    <select id="partition">SELECT * FROM sales_${yyyymm} WHERE 1=1</select>
    <select id="schema">SELECT * FROM ${schema}.orders o JOIN payments p ON p.oid = o.id</select>
    <delete id="purge">DELETE FROM ${t}</delete>
</mapper>"""


class TestMyBatisDollarPlaceholder:

    def _rows(self, xml):
        return {(m.class_or_method, m.table_name, m.access_type)
                for m in MyBatisXmlAnalyzer().analyze(xml, "OrderMapper.xml").mappings}

    def test_dynamic_table_becomes_placeholder_row(self):
        rows = self._rows(_DYN_XML)
        assert ("OrderMapper.dyn", "[select]", "R") in rows
        assert ("OrderMapper.partition", "[select]", "R") in rows
        assert ("OrderMapper.purge", "[delete]", "W") in rows
        assert not any("DYNAMIC" in t.upper() for _, t, _ in rows)
        # 별칭 t 가 테이블로 오인되지 않는다
        assert not any(t == "t" for _, t, _ in rows)

    def test_static_tables_kept_without_placeholder(self):
        rows = {r for r in self._rows(_DYN_XML) if r[0] == "OrderMapper.schema"}
        assert rows == {("OrderMapper.schema", "payments", "R")}

    def test_regex_fallback_path_for_broken_xml(self):
        broken = _DYN_XML.replace("</mapper>", "")   # ET 파싱 실패 → 정규식 경로
        rows = self._rows(broken)
        assert ("OrderMapper.dyn", "[select]", "R") in rows
        assert not any("DYNAMIC" in t.upper() for _, t, _ in rows)

    def test_annotation_dollar_placeholder(self):
        src = """
package com.acme;
import org.apache.ibatis.annotations.*;

@Mapper
public interface UserMapper {
    @Delete("DELETE FROM ${tbl} WHERE id = #{id}")
    int del(String tbl, long id);

    @Select("SELECT * FROM log_${ym} l JOIN members m ON m.id = l.mid")
    List<Map<String, Object>> logs(String ym);
}
"""
        an = MyBatisAnnotationAnalyzer()
        for result in (an.analyze_ast(src, "UserMapper.java"), an.analyze_regex(src, "UserMapper.java")):
            rows = {(m.class_or_method, m.table_name, m.access_type) for m in result.mappings}
            assert rows == {
                ("UserMapper.del", "[Delete]", "W"),
                ("UserMapper.logs", "members", "R"),
            }


# ---------------------------------------------------------------- M3 JDBC


_DAO = """
package x;
import org.springframework.jdbc.core.JdbcTemplate;

public class Dao {
    private static final String FIND_SQL = "SELECT * FROM accounts";
    private JdbcTemplate jdbc;

    public void a() {
        jdbc.queryForList(FIND_SQL);
        if (ok) {
            log();
        } else if (other) {
            log();
        }
    }

    void b() {
        jdbc.update("DELETE FROM tokens");
    }

    List<String> c(long id) {
        String sql = "SELECT name FROM roles";
        sql += " WHERE id = ?";
        return jdbc.queryForList(sql, String.class, id);
    }

    void d() {
        String sql = "SELECT * FROM first_tbl";
        jdbc.queryForList(sql);
        sql = "UPDATE second_tbl SET x = 1";
        jdbc.update(sql);
    }

    static class Inner {
        void e(JdbcTemplate t) { t.update("UPDATE inner_tbl SET a = 1"); }
    }
}
"""

_IFACE = """
package x;
import org.springframework.jdbc.core.JdbcTemplate;

public interface Repo {
    JdbcTemplate jdbc();

    default List<Map<String, Object>> all() {
        return jdbc().queryForList("SELECT * FROM iface_tbl");
    }

    static void purge(JdbcTemplate t) {
        t.update("DELETE FROM purge_tbl");
    }
}
"""


def _rows(result):
    return {(m.class_or_method, m.table_name, m.access_type) for m in result.mappings}


class TestJdbcAstPreferred:

    def _merged(self, src, name):
        return JdbcResultMerger().merge(
            JdbcAstAnalyzer().analyze(src, name), JdbcRegexAnalyzer().analyze(src, name))

    def test_package_private_method_sql_not_attributed_to_previous_method(self):
        rows = _rows(self._merged(_DAO, "Dao.java"))
        assert ("Dao.a", "tokens", "W") not in rows
        assert ("Dao.a", "roles", "R") not in rows
        assert {
            ("Dao.a", "accounts", "R"),
            ("Dao.b", "tokens", "W"),
            ("Dao.c", "roles", "R"),
            ("Dao.d", "first_tbl", "R"),
            ("Dao.d", "second_tbl", "W"),
            ("Inner.e", "inner_tbl", "W"),
        } == rows

    def test_interface_default_and_static_methods(self):
        rows = _rows(self._merged(_IFACE, "Repo.java"))
        assert rows == {("Repo.all", "iface_tbl", "R"), ("Repo.purge", "purge_tbl", "W")}

    def test_regex_fallback_method_detection_without_modifier(self):
        rows = _rows(JdbcRegexAnalyzer().analyze(_DAO, "Dao.java"))
        assert ("Dao.b", "tokens", "W") in rows
        assert ("Dao.c", "roles", "R") in rows
        assert not any(loc == "Dao.a" and t in ("tokens", "roles") for loc, t, _ in rows)

    def test_regex_fallback_interface_name(self):
        rows = _rows(JdbcRegexAnalyzer().analyze(_IFACE, "Repo.java"))
        assert rows == {("Repo.all", "iface_tbl", "R"), ("Repo.purge", "purge_tbl", "W")}

    def test_regex_used_when_ast_fails(self):
        broken = _DAO.replace("void b() {", "void b() {{{")   # javalang 파싱 실패
        assert JdbcAstAnalyzer().analyze(broken, "Dao.java") is None
        rows = _rows(self._merged(broken, "Dao.java"))
        assert ("Dao.b", "tokens", "W") in rows


# ---------------------------------------------------------------- M4 JPQL


class TestJpqlFalseNegatives:

    def test_constructor_expression_and_comma_from(self):
        q = "SELECT new com.acme.OrderDto(o.id, u.name) FROM Order o, User u WHERE o.uid = u.id"
        assert sorted(_refs(q, is_jpql=True)) == [("Order", "R"), ("User", "R")]

    def test_nested_constructor_args(self):
        q = "SELECT NEW com.x.Dto(o.id, COALESCE(o.note, 'n/a')) FROM Order o"
        assert _refs(q, is_jpql=True) == [("Order", "R")]

    def test_regex_fallback_keeps_keyword_like_entities(self):
        refs = SqlParser()._parse_with_regex(
            "SELECT o FROM Order o, User u, Group g JOIN o.lines l ORDER BY o.id", is_jpql=True)
        assert [r.table_name for r in refs] == ["Order", "User", "Group"]

    def test_regex_fallback_native_sql_still_filters_keywords(self):
        refs = SqlParser()._parse_with_regex("SELECT * FROM a x, b y WHERE x.id = y.id ORDER BY 1")
        assert [r.table_name for r in refs] == ["a", "b"]

    def test_spring_data_query_resolves_to_tables(self):
        entities = """
package com.acme;
import javax.persistence.*;

@Entity @Table(name = "orders", schema = "sales")
public class Order { @Id Long id; }

@Entity @Table(name = "users")
class User { @Id Long id; }
"""
        repo = """
package com.acme;
import org.springframework.data.jpa.repository.*;

public interface OrderRepository extends JpaRepository<Order, Long> {
    @Query("SELECT new com.acme.OrderDto(o.id, u.name) FROM Order o, User u WHERE o.uid = u.id")
    List<Object> dtos();
}
"""
        an = JpaAstAnalyzer()
        results = [an.analyze(entities, "Order.java"), an.analyze(repo, "OrderRepository.java")]
        resolve_entity_refs(results)
        rows = {(m.class_or_method, m.table_name) for m in results[1].mappings}
        assert rows == {("OrderRepository.dtos", "sales.orders"), ("OrderRepository.dtos", "users")}


# ---------------------------------------------------------------- L2 looks_like_sql


@pytest.mark.parametrize("sql", [
    "LOAD DATA LOCAL INFILE 'x.csv' INTO TABLE stage_raw",
    "LOAD DATA INPATH '/x' INTO TABLE t",
    "COPY t FROM STDIN",
    "ANALYZE TABLE t COMPUTE STATISTICS",
    "REFRESH t",
    "REFRESH MATERIALIZED VIEW mv",
    "INVALIDATE METADATA t",
    "COMMENT ON TABLE t IS 'x'",
    "RENAME TABLE a TO b",
    "{call p(?)}",
    "{ ? = call f(?) }",
    "ATTACH DATABASE 'x.db' AS y",
    "\ufeffSELECT 1",
])
def test_looks_like_sql_accepts_statements(sql):
    assert looks_like_sql(sql)


@pytest.mark.parametrize("text", [
    "https://example.com/select", "Refresh", "refresh", "Copy", "comment", "load",
    "rename", "analyze", "hello world", "attach",
])
def test_looks_like_sql_rejects_non_sql(text):
    assert not looks_like_sql(text)


def test_load_data_target_is_written():
    assert _refs("LOAD DATA LOCAL INFILE 'x.csv' INTO TABLE stage_raw") == [("stage_raw", "W")]
    assert _refs("COPY t FROM STDIN") == [("t", "W")]
