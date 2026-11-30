# SPDX-License-Identifier: Apache-2.0
"""Tests for Impala SQL preprocessor."""

from sqlglot_impala.preprocessor import is_lineage_relevant, preprocess


class TestIsLineageRelevant:

    def test_compute_stats(self):
        assert not is_lineage_relevant("COMPUTE STATS db.table")

    def test_compute_incremental_stats(self):
        assert not is_lineage_relevant("COMPUTE INCREMENTAL STATS db.table PARTITION (dt='2026-01-01')")

    def test_invalidate_metadata(self):
        assert not is_lineage_relevant("INVALIDATE METADATA db.table")

    def test_refresh(self):
        assert not is_lineage_relevant("REFRESH db.table")

    def test_show(self):
        assert not is_lineage_relevant("SHOW TABLES IN mydb")

    def test_describe(self):
        assert not is_lineage_relevant("DESCRIBE db.table")

    def test_explain(self):
        assert not is_lineage_relevant("EXPLAIN SELECT * FROM t")

    def test_use(self):
        assert not is_lineage_relevant("USE mydb")

    def test_set(self):
        assert not is_lineage_relevant("SET MEM_LIMIT=4g")

    def test_select(self):
        assert is_lineage_relevant("SELECT * FROM t")

    def test_insert(self):
        assert is_lineage_relevant("INSERT INTO t SELECT * FROM s")

    def test_ctas(self):
        assert is_lineage_relevant("CREATE TABLE t AS SELECT * FROM s")

    def test_upsert(self):
        assert is_lineage_relevant("UPSERT INTO t SELECT * FROM s")


class TestPreprocess:

    def test_upsert_to_insert(self):
        result = preprocess("UPSERT INTO kudu_table SELECT * FROM src")
        assert "INSERT INTO" in result
        assert "UPSERT" not in result

    def test_block_hint_removal(self):
        sql = "SELECT /* +BROADCAST */ a.id FROM t1 a JOIN /* +SHUFFLE */ t2 b ON a.id = b.id"
        result = preprocess(sql)
        assert "BROADCAST" not in result
        assert "SHUFFLE" not in result
        assert "a.id" in result

    def test_bracket_hint_removal(self):
        sql = "SELECT a.id FROM t1 a JOIN [BROADCAST] t2 b ON a.id = b.id"
        result = preprocess(sql)
        assert "[BROADCAST]" not in result

    def test_straight_join_removal(self):
        sql = "SELECT STRAIGHT_JOIN a.id FROM t1 a JOIN t2 b ON a.id = b.id"
        result = preprocess(sql)
        assert "STRAIGHT_JOIN" not in result
        assert result.strip().startswith("SELECT")

    def test_normal_sql_unchanged(self):
        sql = "INSERT INTO target SELECT a.id, b.name FROM src_a a JOIN src_b b ON a.id = b.id"
        result = preprocess(sql)
        assert result == sql


class TestColumnListBeforePartition:
    """Impala ``INSERT ... (cols) PARTITION (...)`` → Hive 순서 ``PARTITION (...) (cols)``."""

    def test_reorder_static_partition(self):
        sql = "INSERT INTO db.t (c1, c2) PARTITION (p='1') SELECT a, b FROM db.s"
        assert preprocess(sql) == "INSERT INTO db.t PARTITION (p='1') (c1, c2) SELECT a, b FROM db.s"

    def test_reorder_overwrite_dynamic_partition_quoted(self):
        sql = "INSERT OVERWRITE TABLE `db`.`t` (c1) PARTITION (p1='a)b', p2) SELECT a, 'x', p2 FROM db.s"
        assert preprocess(sql) == (
            "INSERT OVERWRITE TABLE `db`.`t` PARTITION (p1='a)b', p2) (c1) SELECT a, 'x', p2 FROM db.s"
        )

    def test_reorder_without_space_before_column_list(self):
        # 회귀: 예전에는 'db.tPARTITION (...)' 로 붙어 타깃 테이블명이 깨지고 lineage 가 0건이었다
        sql = "INSERT INTO db.t(c1, c2) PARTITION (p='1') SELECT a, b FROM db.s"
        assert preprocess(sql) == "INSERT INTO db.t PARTITION (p='1') (c1, c2) SELECT a, b FROM db.s"
        sql = "INSERT INTO `db`.`t`(c1) PARTITION(p='1') SELECT a FROM db.s"
        assert preprocess(sql) == "INSERT INTO `db`.`t` PARTITION(p='1') (c1) SELECT a FROM db.s"

    def test_no_space_variant_parses_to_real_target(self):
        import sqlglot
        from sqlglot import exp

        ast = sqlglot.parse_one(
            preprocess("INSERT INTO db.t(c1, c2) PARTITION (p='1') SELECT a, b FROM db.s"), dialect="hive")
        assert isinstance(ast, exp.Insert)
        assert ast.this.this.name == "t" and ast.this.this.db == "db"

    def test_hive_order_and_no_partition_unchanged(self):
        for sql in (
            "INSERT INTO db.t PARTITION (p='1') (c1, c2) SELECT a, b FROM db.s",
            "INSERT INTO db.t (c1, c2) SELECT a, b FROM db.s",
            "INSERT INTO db.t PARTITION (p='1') SELECT a, b FROM db.s",
        ):
            assert preprocess(sql) == sql

    def test_reordered_sql_parses_with_hive_dialect(self):
        import sqlglot
        from sqlglot import exp

        sql = preprocess("INSERT INTO db.t (c1, c2) PARTITION (p='1') SELECT a, b FROM db.s")
        ast = sqlglot.parse_one(sql, dialect="hive")
        assert isinstance(ast, exp.Insert)
        assert [i.name for i in ast.this.expressions] == ["c1", "c2"]
