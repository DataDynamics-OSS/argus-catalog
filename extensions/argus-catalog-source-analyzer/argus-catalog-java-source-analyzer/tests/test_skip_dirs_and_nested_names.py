# SPDX-License-Identifier: Apache-2.0
"""회귀 테스트 — 산출물 디렉터리 판정(실제 build/out/bin 패키지 보존)과 중첩 어노테이션 name 오탐."""

from pathlib import Path

from java_source_analyzer.jpa.ast_analyzer import JpaAstAnalyzer
from java_source_analyzer.jpa.regex_analyzer import JpaRegexAnalyzer
from java_source_analyzer.scanner import JavaSourceScanner

_JDBC_DAO = """package com.acme.{pkg};

import org.springframework.jdbc.core.JdbcTemplate;

public class {cls} {{
    JdbcTemplate jdbcTemplate;

    public int count() {{
        return jdbcTemplate.queryForObject("SELECT COUNT(*) FROM {table}", Integer.class);
    }}
}}
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _dao(root: Path, rel: str, pkg: str, table: str) -> None:
    cls = Path(rel).stem
    _write(root / rel, _JDBC_DAO.format(pkg=pkg, cls=cls, table=table))


# --- 디렉터리 스킵 -----------------------------------------------------------------

def test_real_packages_named_build_out_bin_are_scanned(tmp_path):
    (tmp_path / "build.gradle.kts").write_text("plugins { java }\n")
    src = "src/main/java/com/acme"
    _dao(tmp_path, f"{src}/build/BuildJobDao.java", "build", "build_job")
    _dao(tmp_path, f"{src}/out/OutboxDao.java", "out", "outbox")
    _dao(tmp_path, f"{src}/bin/BinDao.java", "bin", "bin_item")
    tables = {m.table_name for m in JavaSourceScanner("p", tmp_path).scan()}
    assert {"build_job", "outbox", "bin_item"} <= tables


def test_build_output_dirs_are_skipped(tmp_path):
    (tmp_path / "pom.xml").write_text("<project/>")
    _dao(tmp_path, "src/main/java/com/acme/RealDao.java", "acme", "real_table")
    # 루트 바로 아래 산출물, 멀티모듈(빌드 파일 옆) 산출물, VCS/IDE/노드 디렉터리
    _dao(tmp_path, "target/generated-sources/GenDao.java", "gen", "gen_target")
    _dao(tmp_path, "out/production/OutDao.java", "gen", "gen_out")
    (tmp_path / "module-a").mkdir()
    (tmp_path / "module-a" / "build.gradle").write_text("")
    _dao(tmp_path, "module-a/build/tmp/ModDao.java", "gen", "gen_module_build")
    _dao(tmp_path, "module-a/bin/main/ModBinDao.java", "gen", "gen_module_bin")
    _dao(tmp_path, ".git/x/GitDao.java", "gen", "gen_git")
    _dao(tmp_path, "node_modules/x/NodeDao.java", "gen", "gen_node")
    tables = {m.table_name for m in JavaSourceScanner("p", tmp_path).scan()}
    assert tables == {"real_table"}


# --- 중첩 어노테이션 name 오탐 --------------------------------------------------------

_ENTITY = """package com.acme.domain;

import jakarta.persistence.*;
import java.util.*;

@Entity
@Table(uniqueConstraints = @UniqueConstraint(name = "uk_customer_email", columnNames = {"email"}),
       indexes = {@Index(name = "idx_customer_name", columnList = "name")})
public class Customer {
    @Id Long id;

    @ManyToMany
    @JoinTable(joinColumns = @JoinColumn(name = "customer_id"),
               inverseJoinColumns = @JoinColumn(name = "tag_id"))
    Set<Tag> tags;

    @ElementCollection
    @CollectionTable(joinColumns = @JoinColumn(name = "customer_id"), name = "customer_notes")
    List<String> notes;
}

@Entity
@javax.persistence.Table(schema = "sales", name = "tb_order",
       indexes = @Index(name = "idx_order_date", columnList = "order_date"))
@SecondaryTable(name = "tb_order_ext", pkJoinColumns = @PrimaryKeyJoinColumn(name = "order_id"))
class Order {
    @Id Long id;
}
"""


def test_regex_takes_only_top_level_name():
    result = JpaRegexAnalyzer().analyze(_ENTITY, "Customer.java")
    tables = {m.table_name for m in result.mappings}
    assert {"customer_notes", "sales.tb_order", "tb_order_ext"} <= tables
    for bogus in ("uk_customer_email", "idx_customer_name", "customer_id", "tag_id",
                  "idx_order_date", "order_id"):
        assert bogus not in tables


def test_scan_does_not_report_nested_names(tmp_path):
    _write(tmp_path / "src/main/java/com/acme/domain/Customer.java", _ENTITY)
    tables = {m.table_name for m in JavaSourceScanner("p", tmp_path).scan()}
    # @Table(schema="sales", name="tb_order") → 스키마를 붙여 보고
    assert "customer_notes" in tables and "sales.tb_order" in tables
    assert not tables & {"uk_customer_email", "idx_customer_name", "customer_id", "tag_id",
                         "idx_order_date", "order_id"}


# --- AST 우선 병합 시 누락 방지(AST 가 정규식이 잡던 위치를 모두 다룸) -----------------

_AST_GAPS = """package com.acme.domain;

import javax.persistence.*;
import java.util.*;

@Entity
@Table(name = "tb_member")
public class Member {
    private Set<Role> roles;

    @ManyToMany
    @JoinTable(name = "member_roles", joinColumns = @JoinColumn(name = "member_id"))
    public Set<Role> getRoles() { return roles; }

    @Entity
    @Table(name = "tb_member_detail")
    public static class Detail {
        @Id Long id;
    }

    static class Loader {
        Loader(EntityManager em) {
            em.createNativeQuery("SELECT * FROM member_cache").getResultList();
        }
    }
}
"""


def test_ast_covers_getter_nested_class_and_constructor():
    result = JpaAstAnalyzer().analyze(_AST_GAPS, "Member.java")
    assert result is not None
    tables = {m.table_name for m in result.mappings}
    assert {"tb_member", "member_roles", "tb_member_detail", "member_cache"} <= tables
    assert "member_id" not in tables
