# SPDX-License-Identifier: Apache-2.0
"""3차 리뷰 Low 회귀 테스트 — Java 분석기.

L3 TRUNCATE/DROP/ALTER/REPLACE 쓰기, L4 MyBatis 어노테이션 상수 해석, L6 Gradle Java 버전,
L7 Spring Boot 물리 명명 전략, L8 지역 변수·Hibernate 쿼리 메서드, L9 8진 이스케이프.
"""

from pathlib import Path

import pytest

from java_source_analyzer.build_detector import BuildDetector
from java_source_analyzer.java_strings import collect_simple_constants, unescape_java
from java_source_analyzer.jpa.ast_analyzer import JpaAstAnalyzer
from java_source_analyzer.jpa.regex_analyzer import JpaRegexAnalyzer
from java_source_analyzer.jpa.sql_parser import SqlParser
from java_source_analyzer.mybatis.annotation_analyzer import MyBatisAnnotationAnalyzer
from java_source_analyzer.naming import find_physical_strategy, spring_physical_name, uses_snake_case
from java_source_analyzer.scanner import JavaSourceScanner


def _refs(sql, is_jpql=False):
    return [(r.table_name, r.access_type) for r in SqlParser().parse(sql, is_jpql=is_jpql)]


# ---------------------------------------------------------------- L3 쓰기 문 종류


class TestWriteStatements:

    @pytest.mark.parametrize("sql,expected", [
        ("TRUNCATE TABLE stage_raw", [("stage_raw", "W")]),
        ("  -- refresh\n  truncate table tmp_stage", [("tmp_stage", "W")]),
        ("TRUNCATE TABLE a, b", [("a", "W"), ("b", "W")]),
        ("DROP TABLE IF EXISTS tmp_x", [("tmp_x", "W")]),
        ("ALTER TABLE t ADD COLUMN c INT", [("t", "W")]),
        ("REPLACE INTO t (a) VALUES (1)", [("t", "W")]),
    ])
    def test_write_targets(self, sql, expected):
        assert sorted(_refs(sql)) == sorted(expected)

    def test_drop_index_is_not_a_table_write(self):
        assert ("ix", "W") not in _refs("DROP INDEX ix")

    def test_regex_fallback_truncate(self):
        refs = SqlParser()._parse_with_regex("TRUNCATE TABLE stage")
        assert [(r.table_name, r.access_type) for r in refs] == [("stage", "W")]


# ---------------------------------------------------------------- L4 MyBatis 상수


_MAPPER = '''
package x;
import org.apache.ibatis.annotations.*;
@Mapper
public interface UserMapper {
    String TABLE = "app_users";
    @Insert("INSERT INTO " + TABLE + " (id) VALUES (#{id})")
    int insert(long id);
    @Select({"SELECT * FROM " + TABLE, "WHERE id = #{id}"})
    Object byId(long id);
    @Select(value = "SELECT * FROM " + Tables.AUDIT)
    Object audit();
    @Update("UPDATE " + unknownTable() + " SET a = 1")
    int dyn();
}
'''


class TestMyBatisConstants:

    def _rows(self, external=None):
        a = MyBatisAnnotationAnalyzer()
        a.external_constants = external or {}
        res = a.analyze_ast(_MAPPER, "UserMapper.java")
        return {(m.class_or_method, m.table_name, m.access_type) for m in res.mappings}

    def test_interface_constant_concat(self):
        rows = self._rows()
        assert ("UserMapper.insert", "app_users", "W") in rows

    def test_array_with_constant(self):
        assert ("UserMapper.byId", "app_users", "R") in self._rows()

    def test_external_constant(self):
        assert ("UserMapper.audit", "audit_log", "R") in self._rows({"Tables.AUDIT": "audit_log"})

    def test_unresolvable_part_is_dynamic(self):
        rows = self._rows()
        assert ("UserMapper.dyn", "[Update]", "W") in rows
        assert not any(r[0] == "UserMapper.dyn" and not r[1].startswith("[") for r in rows)


def test_concatenated_project_constants():
    src = ('public final class Tables {\n'
           '  public static final String PREFIX = "shop_";\n'
           '  public static final String GROUPS = PREFIX + "groups";\n'
           '  public static final String FULL = Tables.GROUPS + "_v";\n}\n')
    c = collect_simple_constants(src, "Tables")
    assert c["Tables.GROUPS"] == "shop_groups"
    assert c["Tables.FULL"] == "shop_groups_v"


# ---------------------------------------------------------------- L6 Gradle


def _gradle(tmp_path: Path, content: str, props: str | None = None) -> str:
    (tmp_path / "build.gradle").write_text(content)
    if props is not None:
        (tmp_path / "gradle.properties").write_text(props)
    return BuildDetector().detect(tmp_path).java_version


class TestGradleJavaVersion:

    @pytest.mark.parametrize("content,expected", [
        ("// sourceCompatibility = 1.6\nsourceCompatibility = 11", "11"),
        ("/*\nsourceCompatibility = 1.6\n*/\nsourceCompatibility = 11", "11"),
        ("repositories { maven { url 'https://x/y' } }\nsourceCompatibility = 17", "17"),
        ('java { sourceCompatibility = JavaVersion.toVersion("11") }', "11"),
        ("sourceCompatibility = JavaVersion.toVersion(11)", "11"),
        ("sourceCompatibility = JavaVersion.toVersion('1.8')", "8"),
        ("ext {\n  javaVersion = '21'\n}\nsourceCompatibility = \"$javaVersion\"", "21"),
        ("ext.javaVersion = JavaVersion.VERSION_11\nsourceCompatibility = project.ext.javaVersion", "11"),
        ('sourceCompatibility = "${jv}"\ntargetCompatibility = \'17\'', "17"),
    ])
    def test_versions(self, tmp_path, content, expected):
        assert _gradle(tmp_path, content) == expected

    def test_unresolved_template_reports_nothing(self, tmp_path):
        assert _gradle(tmp_path, 'sourceCompatibility = "${javaVersion}"') == "unknown"

    def test_gradle_properties(self, tmp_path):
        assert _gradle(tmp_path, 'sourceCompatibility = "${javaVersion}"', "javaVersion=17\n") == "17"

    def test_kts_property_toolchain(self, tmp_path):
        content = 'java { toolchain { languageVersion.set(JavaLanguageVersion.of(property("jv").toString())) } }'
        assert _gradle(tmp_path, content, "jv=21") == "21"

    def test_spring_boot_plugin_detected(self, tmp_path):
        (tmp_path / "build.gradle").write_text("plugins { id 'org.springframework.boot' version '3.2.0' }")
        assert BuildDetector().detect(tmp_path).is_spring_boot is True


# ---------------------------------------------------------------- L7 Spring 명명 전략


class TestSpringNaming:

    @pytest.mark.parametrize("name,expected", [
        ("UserGroup", "user_group"),
        ("Coupon", "coupon"),
        ("user_group", "user_group"),
        ("orders", "orders"),
        ("sales.OrderLine", "sales.order_line"),
        ("HTMLParser", "htmlparser"),
        ("Order2Item", "order2_item"),
    ])
    def test_physical_name(self, name, expected):
        assert spring_physical_name(name) == expected

    def test_strategy_rules(self):
        assert uses_snake_case(True, None) is True
        assert uses_snake_case(False, None) is False
        std = "org.hibernate.boot.model.naming.PhysicalNamingStrategyStandardImpl"
        assert uses_snake_case(True, std) is False
        assert uses_snake_case(True, "com.acme.MyStrategy") is False
        assert uses_snake_case(True, "org.hibernate.boot.model.naming.CamelCaseToUnderscoresNamingStrategy")

    def test_find_strategy_yaml_and_properties(self, tmp_path):
        yml = tmp_path / "application.yml"
        yml.write_text("spring:\n  jpa:\n    hibernate:\n      naming:\n"
                       "        physical-strategy: org.hibernate.boot.model.naming."
                       "PhysicalNamingStrategyStandardImpl\n")
        assert find_physical_strategy([yml]).endswith("PhysicalNamingStrategyStandardImpl")
        props = tmp_path / "application-dev.properties"
        props.write_text("spring.jpa.properties.hibernate.physical_naming_strategy=com.x.Custom\n")
        assert find_physical_strategy([props]) == "com.x.Custom"
        assert find_physical_strategy([]) is None


_ENTITIES = '''
package com.acme;
import jakarta.persistence.*;
@Entity
class UserGroup { @Id Long id; }
@Entity
@Table(name = "OrderLine", schema = "sales")
class OrderLine {
    @Id Long id;
    @ManyToMany @JoinTable(name = "LineCoupon") java.util.List<Object> c;
}
@Entity
@Table(name = "users")
class User { @Id Long id; }
'''
_REPO = '''
package com.acme;
import org.springframework.data.jpa.repository.*;
public interface GroupRepo extends JpaRepository<UserGroup, Long> {
    @Query("FROM UserGroup g WHERE g.name = :n")
    Object byName(String n);
    @Query(value = "SELECT * FROM UserGroupRaw", nativeQuery = true)
    Object raw();
}
'''
_BOOT_POM = '''<?xml version="1.0"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <parent><groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-parent</artifactId><version>3.2.0</version></parent>
  <properties><java.version>17</java.version></properties>
</project>'''


def _scan(tmp_path, pom=None, app_props=None):
    src = tmp_path / "src" / "main" / "java" / "com" / "acme"
    src.mkdir(parents=True)
    (src / "Entities.java").write_text(_ENTITIES)
    (src / "GroupRepo.java").write_text(_REPO)
    if pom:
        (tmp_path / "pom.xml").write_text(pom)
    if app_props:
        res = tmp_path / "src" / "main" / "resources"
        res.mkdir(parents=True)
        (res / "application.properties").write_text(app_props)
    return {(m.class_or_method, m.table_name) for m in JavaSourceScanner("p", tmp_path).scan()}


class TestSpringNamingScan:

    def test_spring_boot_snake_cases_entity_tables(self, tmp_path):
        rows = _scan(tmp_path, pom=_BOOT_POM)
        assert ("UserGroup", "user_group") in rows
        assert ("OrderLine", "sales.order_line") in rows
        assert ("OrderLine", "line_coupon") in rows           # @JoinTable 도 물리 이름
        assert ("User", "users") in rows                      # 이미 소문자 → 그대로
        assert ("GroupRepo.byName", "user_group") in rows     # JPQL 해석 결과도 같은 이름
        assert ("GroupRepo.raw", "UserGroupRaw") in rows      # 네이티브 SQL 은 변환하지 않음

    def test_standard_impl_override_keeps_names(self, tmp_path):
        rows = _scan(tmp_path, pom=_BOOT_POM, app_props=(
            "spring.jpa.hibernate.naming.physical-strategy="
            "org.hibernate.boot.model.naming.PhysicalNamingStrategyStandardImpl\n"))
        assert ("UserGroup", "UserGroup") in rows
        assert ("GroupRepo.byName", "UserGroup") in rows

    def test_plain_jpa_keeps_names(self, tmp_path):
        rows = _scan(tmp_path)
        assert ("UserGroup", "UserGroup") in rows
        assert ("OrderLine", "sales.OrderLine") in rows

    def test_spring_boot_application_annotation_in_source(self, tmp_path):
        app = tmp_path / "App.java"
        app.write_text("package com.acme;\nimport org.springframework.boot.autoconfigure.SpringBootApplication;\n"
                       "@SpringBootApplication\npublic class App {}\n")
        rows = _scan(tmp_path)
        assert ("UserGroup", "user_group") in rows


# ---------------------------------------------------------------- L8 변수·Hibernate 메서드


_DAO = '''
package x;
import jakarta.persistence.EntityManager;
import org.hibernate.Session;
public class Dao {
    EntityManager em;
    Session session;
    void a() {
        String query = "select * from shipments";
        em.createNativeQuery(query).getResultList();
    }
    void b() {
        String q = "FROM Order o";
        q += " WHERE o.id = 1";
        em.createQuery(q).getResultList();
    }
    void c() {
        session.createSQLQuery("SELECT * FROM legacy_tbl").list();
        session.createSelectionQuery("from Invoice i", Object.class).list();
        session.createMutationQuery("delete from Ticket t").executeUpdate();
        session.createNativeMutationQuery("UPDATE counters SET n = n + 1").executeUpdate();
    }
}
'''


class TestQueryVariablesAndHibernate:

    def test_ast(self):
        res = JpaAstAnalyzer().analyze(_DAO, "Dao.java")
        rows = {(m.class_or_method, m.table_name, m.access_type, m.entity_ref) for m in res.mappings}
        assert ("Dao.a", "shipments", "R", False) in rows
        assert ("Dao.b", "Order", "R", True) in rows
        assert ("Dao.c", "legacy_tbl", "R", False) in rows
        assert ("Dao.c", "Invoice", "R", True) in rows
        assert ("Dao.c", "Ticket", "W", True) in rows
        assert ("Dao.c", "counters", "W", False) in rows

    def test_regex_fallback_knows_hibernate_methods(self):
        res = JpaRegexAnalyzer().analyze(_DAO, "Dao.java")
        names = {m.table_name for m in res.mappings}
        assert {"legacy_tbl", "Invoice", "Ticket", "counters"} <= names


# ---------------------------------------------------------------- L9 8진 이스케이프


@pytest.mark.parametrize("raw,expected", [
    (r"\477", "'7"),      # \47 + '7' (첫 자리 4-7 → 최대 2자리)
    (r"\377", "ÿ"),  # 첫 자리 0-3 → 3자리
    (r"\0", "\0"),
    (r"\101B", "AB"),
    (r"\78", "\u00078"),
])
def test_octal_escape(raw, expected):
    assert unescape_java(raw) == expected
