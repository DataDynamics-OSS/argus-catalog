# SPDX-License-Identifier: Apache-2.0
"""4차 리뷰 Low 회귀 테스트 — Java 분석기.

L1 Spring Boot 감지: Gradle 버전 카탈로그 별칭, Kotlin 메인 클래스, buildSrc/includeBuild 컨벤션 플러그인.
L2 백틱 → 큰따옴표 변환이 SQL 주석(-- it's / /* ' */)의 따옴표를 문자열 시작으로 오인.
L4 로그성 문자열("Delete user cache", "Update from users …")을 SQL 로 오인.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from java_source_analyzer.jpa.sql_parser import SqlParser, _backticks_to_double_quotes, looks_like_sql
from java_source_analyzer.scanner import JavaSourceScanner

_ENTITY = textwrap.dedent("""\
    package com.s;
    import jakarta.persistence.*;
    @Entity public class PurchaseOrder { @Id Long id; }
""")


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")


def _tables(root: Path) -> set[str]:
    return {m.table_name for m in JavaSourceScanner("p", root).scan()}


# ---------------------------------------------------------------- L1 Spring Boot 감지

_CATALOG = textwrap.dedent("""\
    [versions]
    boot = "3.2.0"
    [plugins]
    spring-boot = { id = "org.springframework.boot", version.ref = "boot" }
    kotlin-jvm = { id = "org.jetbrains.kotlin.jvm", version = "1.9.0" }
    [libraries]
    boot-jpa = { module = "org.springframework.boot:spring-boot-starter-data-jpa" }
    boot_web = { group = "org.springframework.boot", name = "spring-boot-starter-web" }
    hibernate = "org.hibernate.orm:hibernate-core:6.4.0.Final"
    [bundles]
    boot = ["boot-jpa", "boot_web"]
""")


@pytest.mark.parametrize("build", [
    'plugins { alias(libs.plugins.spring.boot) }\n',
    'plugins { java }\ndependencies { implementation(libs.boot.jpa) }\n',
    'dependencies { implementation(libs.boot.web) }\n',
    'dependencies { implementation(libs.bundles.boot) }\n',
    "plugins { alias libs.plugins.spring.boot }\n",  # Groovy DSL
])
def test_version_catalog_boot_alias(tmp_path, build):
    _write(tmp_path, {
        "settings.gradle.kts": 'include("domain")\n',
        "gradle/libs.versions.toml": _CATALOG,
        "domain/build.gradle.kts": build,
        "domain/src/main/java/com/s/PurchaseOrder.java": _ENTITY,
    })
    assert _tables(tmp_path) == {"purchase_order"}


@pytest.mark.parametrize("build", [
    'plugins { alias(libs.plugins.spring.boot) apply false }\n',   # 버전만 선언
    'plugins { alias(libs.plugins.kotlin.jvm) }\n',
    'dependencies { implementation(libs.hibernate) }\n',
    '// alias(libs.plugins.spring.boot)\nplugins { java }\n',      # 주석
])
def test_version_catalog_non_boot(tmp_path, build):
    _write(tmp_path, {
        "settings.gradle.kts": 'include("domain")\n',
        "gradle/libs.versions.toml": _CATALOG,
        "domain/build.gradle.kts": build,
        "domain/src/main/java/com/s/PurchaseOrder.java": _ENTITY,
    })
    assert _tables(tmp_path) == {"PurchaseOrder"}


def test_kotlin_main_class_marks_module_boot(tmp_path):
    _write(tmp_path, {
        "build.gradle.kts": "plugins { java }\n",
        "src/main/kotlin/com/s/App.kt": textwrap.dedent("""\
            package com.s
            import org.springframework.boot.autoconfigure.SpringBootApplication
            @SpringBootApplication class App
        """),
        "src/main/java/com/s/PurchaseOrder.java": _ENTITY,
    })
    assert _tables(tmp_path) == {"purchase_order"}


def test_kotlin_test_source_does_not_mark_boot(tmp_path):
    _write(tmp_path, {
        "build.gradle.kts": "plugins { java }\n",
        "src/test/kotlin/com/s/AppTest.kt": "import org.springframework.boot.test.context.SpringBootTest\n",
        "src/main/java/com/s/PurchaseOrder.java": _ENTITY,
    })
    assert _tables(tmp_path) == {"PurchaseOrder"}


@pytest.mark.parametrize("conv_dir,conv_file,conv_body,use", [
    ("buildSrc", "src/main/kotlin/boot-conventions.gradle.kts",
     'plugins { id("org.springframework.boot") }\n', 'plugins { id("boot-conventions") }\n'),
    ("buildSrc", "src/main/groovy/acme.boot.gradle",
     "plugins { id 'org.springframework.boot' }\n", "plugins { id 'acme.boot' }\n"),
    ("buildSrc", "src/main/kotlin/boot-conventions.gradle.kts",   # 컨벤션 플러그인이 카탈로그 별칭 사용
     "plugins { alias(libs.plugins.spring.boot) }\n", "plugins { `boot-conventions` }\n"),
    ("build-logic", "src/main/kotlin/boot-conventions.gradle.kts",  # includeBuild
     'plugins { id("org.springframework.boot") }\n', 'plugins { id("boot-conventions") }\n'),
])
def test_convention_plugin_applies_boot(tmp_path, conv_dir, conv_file, conv_body, use):
    settings = 'include("domain")\n'
    if conv_dir != "buildSrc":
        settings = f'pluginManagement {{ includeBuild("{conv_dir}") }}\n' + settings
    _write(tmp_path, {
        "settings.gradle.kts": settings,
        "gradle/libs.versions.toml": _CATALOG,
        f"{conv_dir}/build.gradle.kts": "plugins { `kotlin-dsl` }\n",
        f"{conv_dir}/{conv_file}": conv_body,
        "domain/build.gradle.kts": use,
        "domain/src/main/java/com/s/PurchaseOrder.java": _ENTITY,
    })
    assert _tables(tmp_path) == {"purchase_order"}


def test_convention_plugin_chain_and_non_boot_convention(tmp_path):
    _write(tmp_path, {
        "settings.gradle.kts": 'include("app", "lib")\n',
        "buildSrc/src/main/kotlin/java-conventions.gradle.kts": "plugins { java }\n",
        "buildSrc/src/main/kotlin/boot-base.gradle.kts": 'plugins { id("org.springframework.boot") }\n',
        "buildSrc/src/main/kotlin/app-conventions.gradle.kts": 'plugins { id("boot-base") }\n',
        "app/build.gradle.kts": 'plugins { id("app-conventions") }\n',
        "app/src/main/java/com/s/PurchaseOrder.java": _ENTITY,
        "lib/build.gradle.kts": 'plugins { id("java-conventions") }\n',
        "lib/src/main/java/com/l/LegacyItem.java": _ENTITY.replace("com.s", "com.l")
                                                            .replace("PurchaseOrder", "LegacyItem"),
    })
    assert _tables(tmp_path) == {"purchase_order", "LegacyItem"}


# ---------------------------------------------------------------- L2 주석 안 따옴표


def test_backticks_after_comment_with_apostrophe():
    sql = "SELECT * FROM `s`.`t` -- it's native\n WHERE id IN (SELECT id FROM `audit_log`)"
    out = _backticks_to_double_quotes(sql)
    assert '"audit_log"' in out and '"s"."t"' in out
    assert "-- it's native" in out                      # 주석은 보존
    block = "SELECT 1 /* don't `x` */ FROM `a`"
    out = _backticks_to_double_quotes(block)
    assert "/* don't `x` */" in out and '"a"' in out    # 주석 안 백틱은 그대로
    assert _backticks_to_double_quotes("SELECT '--`x`' FROM `t`") == "SELECT '--`x`' FROM \"t\""


def test_native_query_with_comment_apostrophe_finds_all_tables():
    sql = "SELECT * FROM `Sales`.`order_line` -- it's native\n WHERE id IN (SELECT id FROM `audit_log`)"
    names = {r.table_name for r in SqlParser().parse(sql)}
    assert {"Sales.order_line", "audit_log"} <= names


# ---------------------------------------------------------------- L4 로그성 문자열


@pytest.mark.parametrize("text", [
    "Delete user cache", "Delete user cache entries", "Update from users where everyone is happy",
    "Update failed for user", "Update failed", "Copy finished", "Copy data from s3", "Insert coin",
    "Merge conflict in file", "Select a file to upload", "Select from list", "With regards",
    "Replace foo with bar", "Values must be positive", "Upsert failed", "From now on, the rest",
])
def test_log_strings_are_not_sql(text):
    assert not looks_like_sql(text)


@pytest.mark.parametrize("sql", [
    "SELECT 1", "select now()", "SELECT * FROM t", "  \n select a, b from t",
    "-- header\n/* hint */ SELECT x FROM t", "(SELECT a FROM t) UNION (SELECT b FROM u)",
    "SELECT count(*) total FROM t", "SELECT CASE WHEN a THEN 1 ELSE 0 END FROM t",
    "SELECT new com.x.Dto(o.id, o.name) FROM Order o", "SELECT CURRENT_TIMESTAMP",
    "WITH x AS (SELECT 1) SELECT * FROM x", "with recursive r (n) as (select 1) select n from r",
    "INSERT INTO t VALUES (?)", "insert /*+ APPEND */ into t select * from s",
    "INSERT IGNORE INTO t (a) VALUES (1)", "INSERT OVERWRITE TABLE t SELECT * FROM s",
    "INSERT ALL INTO a VALUES (1) INTO b VALUES (2) SELECT 1 FROM dual", "INSERT t (a) VALUES (1)",
    "REPLACE INTO t VALUES (1)", "UPSERT INTO t VALUES (1)",
    "UPDATE t SET a = 1", "update `db`.`t` x set x.a = 1", "UPDATE ONLY t SET a = 1",
    "UPDATE a INNER JOIN b ON a.id = b.id SET a.x = b.x", "UPDATE a, b SET a.x = b.x",
    "UPDATE __dynamic_sql__ SET a = 1", "UPDATE Customer c SET c.name = :n",
    "DELETE FROM t WHERE id = ?", "delete from t", "DELETE t1 FROM t1 JOIN t2 ON t1.id = t2.id",
    "DELETE t1, t2 FROM t1 JOIN t2", "DELETE Customer c WHERE c.id = :id", "DELETE TOP (10) FROM t",
    "MERGE INTO t USING s ON (t.id = s.id) WHEN MATCHED THEN UPDATE SET t.a = s.a",
    "MERGE t AS tgt USING s ON tgt.id = s.id WHEN MATCHED THEN DELETE;",
    "COPY t FROM STDIN", "COPY t (a, b) FROM '/x.csv'", "COPY (SELECT * FROM t) TO STDOUT",
    "COPY INTO t FROM @stage", "copy t from 's3://b/k' iam_role 'x'",
    "VALUES (1, 2)", "FROM Customer c WHERE c.id = 1", "from Customer", "FROM Customer ORDER BY id",
    # 이전에 되살린 문장들
    "LOAD DATA LOCAL INFILE 'x.csv' INTO TABLE stage_raw", "REFRESH t", "INVALIDATE METADATA t",
    "ANALYZE TABLE t COMPUTE STATISTICS", "{call p(?)}", "{ ? = call f(?) }", "TRUNCATE TABLE t",
    "DROP TABLE t", "ALTER TABLE t ADD c INT", "CREATE TABLE t (a INT)", "SET search_path TO app",
])
def test_real_sql_still_accepted(sql):
    assert looks_like_sql(sql)


def test_log_strings_not_recorded_as_jdbc(tmp_path):
    _write(tmp_path, {"src/main/java/com/x/LogDao.java": textwrap.dedent("""\
        package com.x;
        import org.springframework.jdbc.core.JdbcTemplate;
        public class LogDao {
            private JdbcTemplate jdbc;
            public void sync() {
                jdbc.update("Delete user cache");
                jdbc.execute("Update from users where everyone is happy");
                jdbc.execute("Copy data from s3");
                jdbc.update("DELETE FROM audit_event WHERE id = ?", 1);
                jdbc.update("UPDATE account SET a = 1");
            }
        }
    """)})
    rows = {(m.table_name, m.access_type) for m in JavaSourceScanner("p", tmp_path).scan()}
    assert rows == {("audit_event", "W"), ("account", "W")}
