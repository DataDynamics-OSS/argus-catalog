# SPDX-License-Identifier: Apache-2.0
"""수집 API 저장 검증 — 받은 페이로드가 query_history 에 저장되는지(파싱 없이)."""

import json

from fastapi.testclient import TestClient

from query_service.api import app
from query_service.collectors.models import (
    HiveQueryHistory,
    ImpalaQueryHistory,
    StarRocksQueryHistory,
    TrinoQueryHistory,
)
from query_service.database import get_session

client = TestClient(app)


def test_hive_stores_query_and_authoritative_inputs_outputs():
    payload = {
        "queryId": "hive-q1",
        "status": "SUCCESS",
        "query": "INSERT INTO mart.t SELECT a.id FROM db.a a JOIN db.b b ON a.id=b.a_id",
        "inputs": ["db.a", "db.b"],
        "outputs": ["mart.t"],
        "datasourceId": "hive",
    }
    r = client.post("/collector/hive/query", json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"

    s = get_session()
    row = s.query(HiveQueryHistory).filter_by(query_id="hive-q1").first()
    s.close()
    assert row is not None
    assert row.query.startswith("INSERT INTO mart.t")
    # hook 권위 입출력이 보존되어야 — 배치 write-lineage 입력
    assert json.loads(row.inputs_json) == ["db.a", "db.b"]
    assert json.loads(row.outputs_json) == ["mart.t"]


def test_hive_idempotent_on_resend():
    payload = {"queryId": "hive-dup", "status": "SUCCESS", "query": "SELECT 1"}
    client.post("/collector/hive/query", json=payload)
    client.post("/collector/hive/query", json=payload)
    s = get_session()
    n = s.query(HiveQueryHistory).filter_by(query_id="hive-dup").count()
    s.close()
    assert n == 1


def test_impala_stores_statement():
    payload = {"timestamp": 1700000000000, "query": "SELECT * FROM db.t",
               "connectedUser": "u1", "datasourceId": "impala"}
    r = client.post("/collector/impala/query", json=payload)
    assert r.status_code == 200, r.text
    s = get_session()
    row = s.query(ImpalaQueryHistory).filter_by(query_id=r.json()["queryId"]).first()
    s.close()
    assert row is not None and row.statement == "SELECT * FROM db.t"


def test_trino_stores_native_io():
    payload = {
        "queryId": "trino-q1", "queryState": "FINISHED", "query": "SELECT 1",
        "user": "u", "inputs": [{"schema": "s", "table": "a", "columns": ["c"]}],
        "output": {"schema": "s", "table": "t"}, "datasourceId": "trino",
    }
    r = client.post("/collector/trino/query", json=payload)
    assert r.status_code == 200, r.text
    s = get_session()
    row = s.query(TrinoQueryHistory).filter_by(query_id="trino-q1").first()
    s.close()
    assert row is not None
    assert json.loads(row.inputs_json)[0]["table"] == "a"
    assert json.loads(row.output_json)["table"] == "t"


def test_starrocks_stores_statement():
    payload = {"queryId": "sr-q1", "query": "SELECT 1", "user": "u",
               "state": "EOF", "isQuery": True, "datasourceId": "starrocks"}
    r = client.post("/collector/starrocks/query", json=payload)
    assert r.status_code == 200, r.text
    s = get_session()
    row = s.query(StarRocksQueryHistory).filter_by(query_id="sr-q1").first()
    s.close()
    assert row is not None and row.is_query == 1


# ---------------------------------------------------------------------------
# 수집 계약 회귀: 실제 hook/agent 는 ``platformId`` 키로 datasource 를 보낸다.
# ---------------------------------------------------------------------------

def _row(model, **kw):
    s = get_session()
    row = s.query(model).filter_by(**kw).first()
    s.close()
    return row


def test_hive_accepts_platform_id_key():
    r = client.post("/collector/hive/query", json={
        "queryId": "hive-pid", "status": "SUCCESS", "query": "SELECT 1", "platformId": "hive-abc"})
    assert r.status_code == 200, r.text
    assert _row(HiveQueryHistory, query_id="hive-pid").datasource_id == "hive-abc"


def test_impala_accepts_platform_id_key():
    r = client.post("/collector/impala/query", json={
        "timestamp": 1700000000001, "query": "SELECT 2", "connectedUser": "u1",
        "delegateUser": "u2", "plan": "PLAN", "platformId": "impala-abc"})
    assert r.status_code == 200, r.text
    row = _row(ImpalaQueryHistory, query_id=r.json()["queryId"])
    assert row.datasource_id == "impala-abc"
    assert (row.plan, row.connected_user, row.delegate_user) == ("PLAN", "u1", "u2")


def test_trino_accepts_platform_id_key():
    r = client.post("/collector/trino/query", json={
        "queryId": "trino-pid", "queryState": "FINISHED", "query": "SELECT 1",
        "user": "u", "platformId": "trino-abc"})
    assert r.status_code == 200, r.text
    assert _row(TrinoQueryHistory, query_id="trino-pid").datasource_id == "trino-abc"


def test_starrocks_accepts_platform_id_key():
    r = client.post("/collector/starrocks/query", json={
        "queryId": "sr-pid", "query": "SELECT 1", "user": "u", "state": "EOF",
        "isQuery": True, "platformId": "sr-abc"})
    assert r.status_code == 200, r.text
    assert _row(StarRocksQueryHistory, query_id="sr-pid").datasource_id == "sr-abc"


# ---------------------------------------------------------------------------
# Hive 생명주기: pre(RUNNING) → post(SUCCESS/FAILED) 가 같은 queryId 로 온다.
# ---------------------------------------------------------------------------

def test_hive_running_then_success_is_merged():
    base = {"queryId": "hive-life", "query": "INSERT INTO t SELECT * FROM s", "startTime": "1000"}
    client.post("/collector/hive/query", json={**base, "status": "RUNNING"})
    client.post("/collector/hive/query", json={
        **base, "status": "SUCCESS", "endTime": "1500", "durationMs": "500",
        "inputs": ["db.s"], "outputs": ["db.t"]})
    row = _row(HiveQueryHistory, query_id="hive-life")
    assert row.status == "SUCCESS"
    assert (row.start_time, row.end_time, row.duration_ms) == (1000, 1500, 500)
    assert json.loads(row.outputs_json) == ["db.t"]


def test_hive_running_then_failed_keeps_error():
    base = {"queryId": "hive-fail", "query": "SELECT x FROM nope"}
    client.post("/collector/hive/query", json={**base, "status": "RUNNING"})
    client.post("/collector/hive/query", json={**base, "status": "FAILED", "errorMsg": "boom"})
    row = _row(HiveQueryHistory, query_id="hive-fail")
    assert (row.status, row.error_msg) == ("FAILED", "boom")


def test_hive_late_running_does_not_regress_final_state():
    base = {"queryId": "hive-late", "query": "SELECT 1"}
    client.post("/collector/hive/query", json={**base, "status": "SUCCESS", "endTime": "2000"})
    client.post("/collector/hive/query", json={**base, "status": "RUNNING"})
    row = _row(HiveQueryHistory, query_id="hive-late")
    assert (row.status, row.end_time) == ("SUCCESS", 2000)
