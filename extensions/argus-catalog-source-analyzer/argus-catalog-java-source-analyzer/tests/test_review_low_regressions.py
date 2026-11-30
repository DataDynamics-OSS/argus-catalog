# SPDX-License-Identifier: Apache-2.0
"""리뷰 Low 항목 회귀 테스트.

L1 JPA 테이블 이름(schema 접두, 상수 참조, JPQL 엔티티→테이블), L2 동적 SQL 별칭 오인,
L3 무관한 호출의 placeholder 행, L4 텍스트 블록, L5 Gradle Java 버전 표기.
"""

from pathlib import Path

from java_source_analyzer.build_detector import BuildDetector
from java_source_analyzer.java_strings import normalize_text_blocks
from java_source_analyzer.jdbc.ast_analyzer import JdbcAstAnalyzer
from java_source_analyzer.jdbc.regex_analyzer import JdbcRegexAnalyzer
from java_source_analyzer.jpa.ast_analyzer import JpaAstAnalyzer
from java_source_analyzer.jpa.regex_analyzer import JpaRegexAnalyzer
from java_source_analyzer.mybatis.annotation_analyzer import MyBatisAnnotationAnalyzer
from java_source_analyzer.scanner import JavaSourceScanner


def _tables(result):
    return {m.table_name for m in result.mappings}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


# --- L1(a) schema/catalog 접두 ------------------------------------------------------------

_SCHEMA_ENTITY = """package com.acme;
import javax.persistence.*;

@Entity
@Table(schema = "sales", name = "orders")
@SecondaryTable(name = "order_ext", schema = "sales", catalog = "erp")
public class Order {
    @ManyToMany
    @JoinTable(name = "order_tags", schema = "sales")
    java.util.Set<Tag> tags;
}

@Entity
@Table(schema = "hr")
class Employee {}
"""


def test_ast_table_schema_prefix():
    tables = _tables(JpaAstAnalyzer().analyze(_SCHEMA_ENTITY, "Order.java"))
    assert {"sales.orders", "erp.sales.order_ext", "sales.order_tags", "hr.Employee"} <= tables
    assert "orders" not in tables


def test_regex_table_schema_prefix():
    tables = _tables(JpaRegexAnalyzer().analyze(_SCHEMA_ENTITY, "Order.java"))
    assert {"sales.orders", "erp.sales.order_ext", "sales.order_tags", "hr.Employee"} <= tables


# --- L1(b) 상수 참조 ------------------------------------------------------------------------

_CONST_ENTITY = """package com.acme;
import javax.persistence.*;

@Entity
@Table(name = Order.Tables.ORDERS, schema = SCHEMA)
public class Order {
    static final String SCHEMA = "sales";
    static final String PREFIX = "tb_";
    public static final class Tables {
        public static final String ORDERS = PREFIX + "orders";
    }
    @ElementCollection
    @CollectionTable(name = PREFIX + "order_notes")
    java.util.List<String> notes;
}

@Entity
@Table(name = Unknown.CONST)
class Ghost {}
"""


def test_ast_resolves_same_file_constants():
    result = JpaAstAnalyzer().analyze(_CONST_ENTITY, "Order.java")
    tables = _tables(result)
    assert "sales.tb_orders" in tables
    assert "tb_order_notes" in tables
    # 해석 불가 상수 → 지어내지 않고 클래스명 대체(기존 동작 유지)
    assert "Ghost" in tables and "CONST" not in tables and "Unknown.CONST" not in tables
    assert "Order" not in tables


def test_regex_resolves_simple_same_file_constants():
    src = """package com.acme;
import javax.persistence.*;
@Entity
@Table(name = ORDERS)
public class Order {
    public static final String ORDERS = "tb_orders";
}
"""
    assert "tb_orders" in _tables(JpaRegexAnalyzer().analyze(src, "Order.java"))


def test_scanner_resolves_constant_from_other_file(tmp_path):
    _write(tmp_path / "src/com/acme/Tables.java",
           "package com.acme;\npublic final class Tables {\n"
           "    public static final String ORDERS = \"tb_orders\";\n}\n")
    _write(tmp_path / "src/com/acme/Order.java",
           "package com.acme;\nimport javax.persistence.*;\n"
           "@Entity\n@Table(name = Tables.ORDERS)\npublic class Order {}\n")
    tables = {m.table_name for m in JavaSourceScanner("p", tmp_path).scan()}
    assert tables == {"tb_orders"}


# --- L1(c) JPQL 엔티티 이름 → 테이블 ---------------------------------------------------------

def test_scanner_maps_jpql_entity_names_to_tables(tmp_path):
    _write(tmp_path / "src/com/acme/Order.java",
           "package com.acme;\nimport javax.persistence.*;\n"
           "@Entity\n@Table(name = \"tb_orders\", schema = \"sales\")\npublic class Order {}\n")
    _write(tmp_path / "src/com/acme/Customer.java",
           "package com.acme;\nimport javax.persistence.*;\n"
           "@Entity(name = \"Cust\")\n@Table(name = \"tb_customer\")\npublic class Customer {}\n")
    _write(tmp_path / "src/com/acme/Supplier.java",
           "package com.acme;\nimport javax.persistence.*;\n"
           "@Entity(name = \"Supp\")\npublic class Supplier {}\n")
    _write(tmp_path / "src/com/acme/OrderRepository.java", """package com.acme;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
public interface OrderRepository extends JpaRepository<Order, Long> {
    @Query("SELECT o FROM Order o JOIN o.items i WHERE o.id = :id")
    Order findWithItems(Long id);

    @Query(value = "SELECT * FROM legacy_orders", nativeQuery = true)
    java.util.List<Object[]> legacy();

    @Query("SELECT c FROM Cust c, Vendor v, Supp s")
    java.util.List<Customer> customers();
}
""")
    _write(tmp_path / "src/com/acme/OrderDao.java", """package com.acme;
import javax.persistence.EntityManager;
public class OrderDao {
    EntityManager em;
    void touch() {
        em.createQuery("UPDATE Order o SET o.flag = true").executeUpdate();
        em.createNativeQuery("SELECT * FROM sales.tb_orders").getResultList();
    }
}
""")
    rows = {(m.class_or_method, m.table_name, m.access_type)
            for m in JavaSourceScanner("p", tmp_path).scan()}
    assert ("OrderRepository.findWithItems", "sales.tb_orders", "R") in rows
    assert ("OrderRepository.legacy", "legacy_orders", "R") in rows       # native 는 그대로
    assert ("OrderRepository.customers", "tb_customer", "R") in rows      # @Entity(name) 로 매칭
    assert ("OrderRepository.customers", "Cust", "R") not in rows
    assert ("Supplier", "Supp", "RW") in rows          # @Table 없으면 JPA 기본 테이블명 = 엔티티 이름
    assert ("OrderRepository.customers", "Supp", "R") in rows
    assert ("OrderRepository.customers", "Vendor", "R") in rows           # 스캔 범위 밖 엔티티는 그대로
    # JPQL UPDATE(엔티티)와 native SELECT(테이블)가 같은 테이블로 합쳐진다(R + W = RW)
    assert ("OrderDao.touch", "sales.tb_orders", "RW") in rows
    assert not any(t == "Order" for _, t, _ in rows)


# --- L2 동적 SQL ----------------------------------------------------------------------------

def test_jdbc_concatenated_table_alias_not_reported():
    src = """package com.acme;
import org.springframework.jdbc.core.JdbcTemplate;
public class Dao {
    JdbcTemplate jdbcTemplate;
    static final String FIND_USERS = "SELECT * FROM users WHERE active = 1";
    void load(String table) {
        jdbcTemplate.query("SELECT * FROM " + table + " t WHERE t.id = ?", mapper);
        jdbcTemplate.query("SELECT * FROM orders o WHERE o.region = " + region, mapper);
        jdbcTemplate.queryForList(FIND_USERS);
    }
}
"""
    ast = JdbcAstAnalyzer().analyze(src, "Dao.java")
    tables = _tables(ast)
    assert "t" not in tables and "table" not in tables
    assert {"orders", "users"} <= tables          # 정적 테이블·SQL 상수는 해석
    regex = JdbcRegexAnalyzer().analyze(src, "Dao.java")
    assert "t" not in _tables(regex)


def test_jpa_concatenated_native_query_alias_not_reported():
    src = """package com.acme;
import javax.persistence.EntityManager;
public class Dao {
    EntityManager em;
    void load(String table) {
        em.createNativeQuery("SELECT * FROM " + table + " x WHERE x.id = 1").getResultList();
    }
}
"""
    tables = _tables(JpaAstAnalyzer().analyze(src, "Dao.java"))
    assert "x" not in tables


# --- L3 무관한 호출 ------------------------------------------------------------------------

def test_unrelated_remove_merge_calls_are_not_entity_manager_rows():
    src = """package com.acme;
import javax.persistence.EntityManager;
import org.hibernate.Session;
public class Svc {
    EntityManager em;
    void run(java.util.List<String> list, java.util.Map<String, Integer> map, Object o) {
        list.remove("a");
        map.merge("k", 1, Integer::sum);
        em.persist(o);
        this.em.remove(o);
        getSession().refresh(o);
        orderDao.merge(o);
    }
}
"""
    result = JpaAstAnalyzer().analyze(src, "Svc.java")
    tables = sorted(m.table_name for m in result.mappings)
    assert tables == ["[EntityManager.merge]", "[EntityManager.persist]",
                      "[EntityManager.refresh]", "[EntityManager.remove]"]


def test_message_digest_update_is_not_jdbc():
    src = """package com.acme;
import java.sql.Connection;
import java.security.MessageDigest;
public class Hasher {
    void hash(MessageDigest md, byte[] data, java.util.concurrent.Executor executor) {
        md.update("salt".getBytes());
        md.update(data);
        executor.execute(() -> {});
    }
}
"""
    assert JdbcAstAnalyzer().analyze(src, "Hasher.java").mappings == []
    assert JdbcRegexAnalyzer().analyze(src, "Hasher.java").mappings == []


# --- L4 텍스트 블록 ------------------------------------------------------------------------

_TEXT_BLOCK_DAO = '''package com.acme;
import javax.persistence.EntityManager;
import org.springframework.jdbc.core.JdbcTemplate;
public class ReportDao {
    EntityManager em;
    JdbcTemplate jdbcTemplate;
    static final String SQL = """
        SELECT r.id
          FROM reports r
          JOIN "report_items" i ON i.report_id = r.id
        """;
    void a() {
        em.createNativeQuery("""
            SELECT * FROM audit_log \\
            WHERE id = 1
            """).getResultList();
    }
    void b() {
        jdbcTemplate.query(SQL, mapper);
        jdbcTemplate.update("""
            INSERT INTO report_runs (id) VALUES (?)""", 1);
    }
}
'''


def test_text_block_normalization_preserves_lines_and_value():
    out = normalize_text_blocks(_TEXT_BLOCK_DAO)
    assert '"""' not in out
    assert out.count("\n") == _TEXT_BLOCK_DAO.count("\n")
    assert '"SELECT r.id\\n  FROM reports r\\n  JOIN \\"report_items\\" i ON i.report_id = r.id\\n"' in out
    assert '"SELECT * FROM audit_log WHERE id = 1\\n"' in out    # \\<줄바꿈> 은 줄 연결


def test_ast_analyzers_read_text_blocks():
    jpa = JpaAstAnalyzer().analyze(_TEXT_BLOCK_DAO, "ReportDao.java")
    assert jpa is not None and "audit_log" in _tables(jpa)
    jdbc = JdbcAstAnalyzer().analyze(_TEXT_BLOCK_DAO, "ReportDao.java")
    assert jdbc is not None
    rows = {(m.class_or_method, m.table_name) for m in jdbc.mappings}
    assert {("ReportDao.b", "reports"), ("ReportDao.b", "report_items"),
            ("ReportDao.b", "report_runs")} <= rows


def test_regex_analyzers_read_text_blocks():
    assert "audit_log" in _tables(JpaRegexAnalyzer().analyze(_TEXT_BLOCK_DAO, "ReportDao.java"))
    assert "report_runs" in _tables(JdbcRegexAnalyzer().analyze(_TEXT_BLOCK_DAO, "ReportDao.java"))


def test_mybatis_text_block():
    src = '''package com.acme;
import org.apache.ibatis.annotations.Select;
public interface UserMapper {
    @Select("""
        SELECT * FROM users
        WHERE id = #{id}
        """)
    User find(long id);
}
'''
    a = MyBatisAnnotationAnalyzer()
    assert "users" in _tables(a.analyze_ast(src, "UserMapper.java"))
    assert "users" in _tables(a.analyze_regex(src, "UserMapper.java"))


# --- L5 Gradle Java 버전 --------------------------------------------------------------------

def test_gradle_java_version_enum_and_toolchain(tmp_path):
    cases = {
        "sourceCompatibility = JavaVersion.VERSION_17\n": "17",
        "java {\n  sourceCompatibility = JavaVersion.VERSION_1_8\n}\n": "8",
        "java { toolchain { languageVersion = JavaLanguageVersion.of(21) } }\n": "21",
        "sourceCompatibility = '1.8'\n": "8",
    }
    for i, (content, expected) in enumerate(cases.items()):
        d = tmp_path / f"g{i}"
        _write(d / "build.gradle", content)
        assert BuildDetector().detect(d).java_version == expected, content
    kts = tmp_path / "kts"
    _write(kts / "build.gradle.kts",
           "java {\n  toolchain {\n    languageVersion.set(JavaLanguageVersion.of(17))\n  }\n}\n")
    assert BuildDetector().detect(kts).java_version == "17"


def test_normalize_gradle_forms():
    n = BuildDetector._normalize_java_version
    assert n("JavaVersion.VERSION_17") == "17"
    assert n("JavaVersion.VERSION_1_8") == "8"
    assert n("VERSION_11") == "11"
    assert n("JavaLanguageVersion.of(21)") == "21"
