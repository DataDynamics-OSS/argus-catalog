# SPDX-License-Identifier: Apache-2.0
"""4차 리뷰 Medium 회귀 테스트 — Java 분석기.

M1 JDBC import 없는 DAO(상속받은 jdbcTemplate/getJdbcTemplate()) 누락,
M2 지역 변수의 흐름 무관 후보(분기·반복 재대입, 삼항식)와 비 static final/재대입 없는 필드 해석,
M3 Spring Boot snake_case 를 모듈별로 판단(레거시 모듈·src/test·다른 모듈 설정의 영향 차단).
"""

from java_source_analyzer.jdbc.ast_analyzer import JdbcAstAnalyzer
from java_source_analyzer.jdbc.merger import JdbcResultMerger
from java_source_analyzer.jdbc.regex_analyzer import JdbcRegexAnalyzer
from java_source_analyzer.jpa.ast_analyzer import JpaAstAnalyzer
from java_source_analyzer.scanner import JavaSourceScanner


def _jdbc(source):
    ast = JdbcAstAnalyzer().analyze(source, "X.java")
    regex = JdbcRegexAnalyzer().analyze(source, "X.java")
    merged = JdbcResultMerger().merge(ast, regex)
    return {(m.class_or_method, m.table_name, m.access_type) for m in merged.mappings}


def _write(root, files):
    for name, src in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(src)


def _tables(root):
    return {(m.source_file.split("/")[-1], m.table_name)
            for m in JavaSourceScanner("p", root).scan()}


# ---------------------------------------------------------------- M1


class TestJdbcWithoutImports:

    def test_get_jdbc_template_from_superclass(self):
        src = """package com.x;
import java.util.*;
public class AuditDao extends BaseDao {
    public List<Map<String, Object>> all() {
        return getJdbcTemplate().queryForList("SELECT * FROM audit_event");
    }
}"""
        assert _jdbc(src) == {("AuditDao.all", "audit_event", "R")}
        res = JdbcAstAnalyzer().analyze(src, "AuditDao.java")
        assert {m.framework for m in res.mappings} == {"Spring JDBC"}

    def test_inherited_jdbc_template_field(self):
        src = """package com.x;
import org.slf4j.Logger;
public class InventoryDao extends BaseDao {
    public int count() {
        return jdbcTemplate.queryForObject("SELECT count(*) FROM inventory", Integer.class);
    }
}"""
        assert _jdbc(src) == {("InventoryDao.count", "inventory", "R")}

    def test_inherited_connection_prepare_statement(self):
        src = """package com.x;
public class RawDao extends Base {
    void del(long id) throws Exception {
        try (var ps = conn().prepareStatement("DELETE FROM raw_t WHERE id = ?")) { ps.setLong(1, id); }
    }
}"""
        assert _jdbc(src) == {("RawDao.del", "raw_t", "W")}

    def test_non_jdbc_file_without_hints_still_skipped(self):
        src = """package com.x;
public class Notifier {
    void f(Executor ex) { ex.execute("Update from users where everyone is happy"); }
}"""
        assert JdbcAstAnalyzer().analyze(src, "Notifier.java").mappings == []


# ---------------------------------------------------------------- M2


REPORT_DAO = """package com.x;
import org.springframework.jdbc.core.JdbcTemplate;
import java.util.*;
public class ReportDao {
    private final JdbcTemplate jdbc;
    private final String insertSql = "INSERT INTO report_run (id) VALUES (?)";
    private String purgeSql = "DELETE FROM report_purge";
    private String mutableSql = "DELETE FROM never_this";
    public ReportDao(JdbcTemplate j) { this.jdbc = j; }
    public void reconfigure(String s) { this.mutableSql = s; }
    public List<Map<String, Object>> list(boolean archived) {
        String sql = "SELECT * FROM report";
        if (archived) {
            sql = "SELECT * FROM report_archive";
        }
        return jdbc.queryForList(sql);
    }
    public List<Map<String, Object>> list2(boolean a) {
        return jdbc.queryForList(a ? "SELECT * FROM t_a" : "SELECT * FROM t_b");
    }
    public void run() { jdbc.update(insertSql, 1); }
    public void purge() { jdbc.update(purgeSql); }
    public void mutable() { jdbc.update(mutableSql); }
    public void loop(List<String> ids) {
        String sql = null;
        for (String id : ids) {
            jdbc.update(sql, id);
            sql = "DELETE FROM report_tmp WHERE id = ?";
        }
    }
    public List<Map<String, Object>> where(boolean f) {
        String sql = "SELECT * FROM report_a";
        if (f) { sql = "SELECT * FROM report_b"; }
        return jdbc.queryForList(sql + " WHERE x = 1");
    }
}"""


class TestLocalVariableCandidates:

    def test_rows(self):
        rows = _jdbc(REPORT_DAO)
        assert rows == {
            ("ReportDao.list", "report", "R"),
            ("ReportDao.list", "report_archive", "R"),
            ("ReportDao.list2", "t_a", "R"),
            ("ReportDao.list2", "t_b", "R"),
            ("ReportDao.run", "report_run", "W"),
            ("ReportDao.purge", "report_purge", "W"),
            ("ReportDao.loop", "report_tmp", "W"),
            ("ReportDao.where", "report_a", "R"),
            ("ReportDao.where", "report_b", "R"),
        }

    def test_reassigned_field_is_not_resolved(self):
        assert not any(t == "never_this" for _, t, _ in _jdbc(REPORT_DAO))

    def test_jpa_create_query_branch_assigned_local(self):
        src = """package com.x;
import jakarta.persistence.*;
public class Repo {
    @PersistenceContext EntityManager em;
    public Object f(boolean old) {
        String q = "SELECT * FROM live_orders";
        if (old) { q = "SELECT * FROM old_orders"; }
        return em.createNativeQuery(q).getResultList();
    }
}"""
        res = JpaAstAnalyzer().analyze(src, "Repo.java")
        assert {(m.class_or_method, m.table_name) for m in res.mappings} == {
            ("Repo.f", "live_orders"), ("Repo.f", "old_orders"),
        }


# ---------------------------------------------------------------- M3


ENTITY = """package com.x;
import jakarta.persistence.*;
@Entity
@Table(name = "{table}")
public class {cls} {{ @Id Long id; }}
"""


def _entity(table, cls):
    return ENTITY.format(table=table, cls=cls)


BOOT_APP = """package com.x;
import org.springframework.boot.autoconfigure.SpringBootApplication;
@SpringBootApplication
public class App {}
"""


class TestPerModuleSpringNaming:

    def test_boot_app_and_legacy_hibernate_module(self, tmp_path):
        _write(tmp_path, {
            "settings.gradle.kts": 'include("app", "legacy")\n',
            "build.gradle.kts": 'plugins { id("org.springframework.boot") version "3.2.0" apply false }\n',
            "app/build.gradle.kts": 'plugins { id("org.springframework.boot") }\n',
            "app/src/main/resources/application.yml": "spring:\n  jpa:\n    show-sql: true\n",
            "app/src/main/java/com/x/OrderLine.java": _entity("OrderLine", "OrderLine"),
            "legacy/build.gradle.kts": 'dependencies { implementation("org.hibernate.orm:hibernate-core:6.4.0") }\n',
            "legacy/src/main/java/com/x/BatchJob.java": _entity("BatchJobHistory", "BatchJob"),
        })
        assert _tables(tmp_path) == {
            ("OrderLine.java", "order_line"), ("BatchJob.java", "BatchJobHistory"),
        }

    def test_boot_detected_from_module_sources_only(self, tmp_path):
        # 빌드 파일에는 Boot 표시가 없고 app 모듈 소스(@SpringBootApplication)에만 있다
        _write(tmp_path, {
            "app/pom.xml": "<project><artifactId>app</artifactId></project>",
            "app/src/main/java/com/x/App.java": BOOT_APP,
            "app/src/main/java/com/x/OrderLine.java": _entity("OrderLine", "OrderLine"),
            "legacy/pom.xml": "<project><artifactId>legacy</artifactId></project>",
            "legacy/src/main/java/com/x/BatchJob.java": _entity("BatchJobHistory", "BatchJob"),
        })
        assert _tables(tmp_path) == {
            ("OrderLine.java", "order_line"), ("BatchJob.java", "BatchJobHistory"),
        }

    def test_standard_impl_in_test_resources_does_not_disable(self, tmp_path):
        _write(tmp_path, {
            "build.gradle": "plugins { id 'org.springframework.boot' version '3.2.0' }\n",
            "src/main/java/com/x/OrderLine.java": _entity("OrderLine", "OrderLine"),
            "src/test/resources/application.properties":
                "spring.jpa.hibernate.naming.physical-strategy="
                "org.hibernate.boot.model.naming.PhysicalNamingStrategyStandardImpl\n",
        })
        assert _tables(tmp_path) == {("OrderLine.java", "order_line")}

    def test_standard_impl_in_other_module_does_not_disable(self, tmp_path):
        _write(tmp_path, {
            "app/build.gradle": "plugins { id 'org.springframework.boot' version '3.2.0' }\n",
            "app/src/main/java/com/x/OrderLine.java": _entity("OrderLine", "OrderLine"),
            "admin/build.gradle": "plugins { id 'org.springframework.boot' version '3.2.0' }\n",
            "admin/src/main/resources/application.properties":
                "spring.jpa.hibernate.naming.physical-strategy="
                "org.hibernate.boot.model.naming.PhysicalNamingStrategyStandardImpl\n",
            "admin/src/main/java/com/x/AdminUser.java": _entity("AdminUser", "AdminUser"),
        })
        assert _tables(tmp_path) == {
            ("OrderLine.java", "order_line"), ("AdminUser.java", "AdminUser"),
        }

    def test_parent_pom_boot_applies_to_child_module(self, tmp_path):
        _write(tmp_path, {
            "pom.xml": "<project><parent><groupId>org.springframework.boot</groupId>"
                       "<artifactId>spring-boot-starter-parent</artifactId></parent></project>",
            "domain/pom.xml": "<project><artifactId>domain</artifactId></project>",
            "domain/src/main/java/com/x/OrderLine.java": _entity("OrderLine", "OrderLine"),
        })
        assert _tables(tmp_path) == {("OrderLine.java", "order_line")}

    def test_scan_src_main_java_uses_module_resources(self, tmp_path):
        _write(tmp_path, {
            "pom.xml": "<project><parent><groupId>org.springframework.boot</groupId></parent></project>",
            "src/main/resources/application.properties":
                "spring.jpa.hibernate.naming.physical-strategy="
                "org.hibernate.boot.model.naming.PhysicalNamingStrategyStandardImpl\n",
            "src/main/java/com/x/OrderLine.java": _entity("OrderLine", "OrderLine"),
        })
        assert _tables(tmp_path / "src" / "main" / "java") == {("OrderLine.java", "OrderLine")}
