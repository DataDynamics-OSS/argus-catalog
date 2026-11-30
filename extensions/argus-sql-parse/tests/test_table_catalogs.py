# SPDX-License-Identifier: Apache-2.0
"""``QueryLineageResult.table_catalogs`` — 3단 이름(``catalog.db.table``)의 카탈로그를 테이블별로 남긴다.

source_tables·target_tables 는 종전처럼 ``db.table`` 이다. 쿼리 리니지가 엔진 쪽 카탈로그 이름으로
테이블이 속한 카탈로그를 정할 때 쓴다(TODO-001).
"""

from argus_sql_parse import HiveLineageParser

_p = HiveLineageParser()


def test_three_part_names_keep_catalog():
    r = _p.parse("INSERT INTO hive.s.t SELECT a FROM iceberg.x.y JOIN x.z ON y.k = z.k", dialect="trino")
    assert r.target_tables == ["s.t"]
    assert set(r.source_tables) == {"x.y", "x.z"}
    assert r.table_catalogs == {"s.t": "hive", "x.y": "iceberg"}


def test_same_name_in_two_catalogs_is_dropped():
    r = _p.parse("INSERT INTO s.t SELECT a FROM hive.x.y JOIN iceberg.x.y b ON 1=1", dialect="trino")
    assert r.table_catalogs == {}


def test_two_part_names_have_no_catalog():
    r = _p.parse("INSERT INTO s.t SELECT a FROM x.y", dialect="hive")
    assert r.table_catalogs == {}
