# SPDX-License-Identifier: Apache-2.0
"""write-lineage 엣지에 엔진(데이터 소스)과 엔진 쪽 카탈로그 이름을 저장한다(TODO-001).

백엔드는 이 값과 카탈로그 연결(``remote_name``)로 테이블이 속한 카탈로그를 정해 데이터셋을 찾는다.
- Trino native io: 입력·출력의 ``catalog``. 카탈로그만 다른 같은 이름 테이블은 서로 다른 엣지다.
- Trino 파싱 폴백: SQL 의 3단 이름, 없으면 세션 카탈로그.
- StarRocks: 세션 카탈로그 ``default_catalog``(내부 카탈로그)는 빈 값.
- Hive·Impala: 카탈로그 이름이 없다(빈 값). 엔진은 ``datasourceId``.
"""

from query_service.collectors.hive import HiveQueryEvent, save_query_event
from query_service.collectors.impala import ImpalaQueryEvent, save_impala_query_event
from query_service.collectors.models import QueryLineage
from query_service.collectors.starrocks import save_starrocks_query_event
from query_service.collectors.trino import save_trino_query_event
from query_service.config import settings
from query_service.database import get_session
from query_service.lineage.batch import _norm_catalog, run_lineage_batch


def _edges(target_table: str) -> set[tuple]:
    s = get_session()
    try:
        return {(r.datasource_id, r.source_catalog, r.source_table, r.target_catalog, r.target_table)
                for r in s.query(QueryLineage).filter_by(target_table=target_table).all()}
    finally:
        s.close()


def test_trino_native_io_keeps_engine_and_catalogs():
    save_trino_query_event({
        "queryId": "ec-trino-1", "queryState": "FINISHED", "datasourceId": "trino-ds",
        "query": "INSERT INTO iceberg.ec.t1 SELECT * FROM hive.ec.s JOIN iceberg.ec.s b ON 1=1",
        "inputs": [{"catalog": "hive", "schema": "ec", "table": "s", "columns": ["a"]},
                   {"catalog": "iceberg", "schema": "ec", "table": "s", "columns": ["a"]}],
        "output": {"catalog": "iceberg", "schema": "ec", "table": "t1"},
    })
    run_lineage_batch(settings)
    assert _edges("ec.t1") == {
        ("trino-ds", "hive", "ec.s", "iceberg", "ec.t1"),
        ("trino-ds", "iceberg", "ec.s", "iceberg", "ec.t1"),
    }


def test_trino_native_column_lineage_attaches_to_catalog_edge():
    save_trino_query_event({
        "queryId": "ec-trino-cols", "queryState": "FINISHED", "datasourceId": "trino-ds",
        "query": "INSERT INTO iceberg.ec.t5 SELECT h.a FROM hive.ec.s h",
        "inputs": [{"catalog": "hive", "schema": "ec", "table": "s", "columns": ["a"]}],
        "output": {"catalog": "iceberg", "schema": "ec", "table": "t5",
                   "columnLineage": [{"column": "a", "sources": [
                       {"catalog": "hive", "schema": "ec", "table": "s", "column": "a"}]}]},
    })
    run_lineage_batch(settings)
    assert _edges("ec.t5") == {("trino-ds", "hive", "ec.s", "iceberg", "ec.t5")}


def test_trino_parsed_fallback_uses_sql_catalog_then_session_catalog():
    save_trino_query_event({
        "queryId": "ec-trino-2", "queryState": "FINISHED", "datasourceId": "trino-ds",
        "catalog": "hive", "schema": "ec",
        "query": "INSERT INTO ec.t2 SELECT a FROM iceberg.ec.s2",
    })
    run_lineage_batch(settings)
    assert _edges("ec.t2") == {("trino-ds", "iceberg", "ec.s2", "hive", "ec.t2")}


def test_starrocks_default_catalog_is_empty():
    save_starrocks_query_event({
        "queryId": "ec-sr-1", "state": "OK", "datasourceId": "sr-ds", "catalog": "default_catalog",
        "query": "INSERT INTO ec.t3 SELECT a FROM hive_ext.ec.s3",
    })
    run_lineage_batch(settings)
    assert _edges("ec.t3") == {("sr-ds", "hive_ext", "ec.s3", "", "ec.t3")}


def test_hive_and_impala_have_engine_without_catalog():
    save_query_event(HiveQueryEvent(
        queryId="ec-hive-1", status="SUCCESS", platformId="hive-ds",
        query="INSERT INTO ec.t4 SELECT a FROM ec.s4", inputs=["ec.s4"], outputs=["ec.t4"]))
    save_impala_query_event(ImpalaQueryEvent(
        queryId="ec-impala-1", platformId="impala-ds", query="INSERT INTO ec.t4 SELECT a FROM ec.s4"))
    run_lineage_batch(settings)
    # 같은 테이블 쌍이라도 엔진이 다르면 엣지가 따로 남는다(엔진마다 연결된 카탈로그가 다를 수 있음)
    assert _edges("ec.t4") == {
        ("hive-ds", "", "ec.s4", "", "ec.t4"),
        ("impala-ds", "", "ec.s4", "", "ec.t4"),
    }


def test_norm_catalog():
    assert _norm_catalog("trino", " hive ") == "hive"
    assert _norm_catalog("trino", None) == ""
    assert _norm_catalog("starrocks", "DEFAULT_CATALOG") == ""
    assert _norm_catalog("trino", "default_catalog") == "default_catalog"
    assert _norm_catalog("trino", "c" * 200) == ""
