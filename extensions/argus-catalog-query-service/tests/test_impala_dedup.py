# SPDX-License-Identifier: Apache-2.0
"""Impala CM 폴러 + Java Agent 동시 운영 시 같은 쿼리 중복 저장 방지.

- Agent 가 실제 query id(``queryId``)를 보내면 CM 과 같은 id → 1행
- 구 Agent(``agent-*``) 행은 CM 수집 시 실제 id 로 승격(병합)
- 구 Agent 이벤트가 CM 뒤에 오면(CM 폴러 켜짐) 새 행을 만들지 않음
- 다른 SQL/시각이 먼 쿼리는 병합하지 않음
"""

import calendar
from datetime import datetime

from query_service.collectors.impala import ImpalaQueryEvent, save_impala_query_event
from query_service.collectors.impala_cm import ImpalaQueryCollector
from query_service.collectors.models import ImpalaQueryHistory
from query_service.config import settings
from query_service.database import get_session


def _cm(ds="dd1"):
    return ImpalaQueryCollector(
        cm_host="h", cm_port=7180, cm_username="u", cm_password="p",
        cluster_name="cl", service_name="impala", datasource_id=ds,
    )


def _ms(iso):
    return calendar.timegm(datetime.fromisoformat(iso).timetuple()) * 1000


def _rows(ds, sql):
    s = get_session()
    try:
        return s.query(ImpalaQueryHistory).filter_by(datasource_id=ds, statement=sql).all()
    finally:
        s.close()


def _cm_query(qid, sql, iso, user="u1"):
    return {"queryId": qid, "queryType": "DML", "queryState": "FINISHED", "statement": sql,
            "user": user, "startTime": iso + ".000Z", "endTime": iso + ".900Z",
            "durationMillis": 900, "coordinator": {"hostId": "c1"}}


def test_agent_real_query_id_merges_with_cm():
    sql = "INSERT INTO d.t1 SELECT a FROM d.s1"
    rec = save_impala_query_event(ImpalaQueryEvent(
        timestamp=_ms("2026-05-01T10:00:00"), query=sql, effectiveUser="u1",
        datasourceId="dd1", queryId="aa00000000000001:bb00000000000000"))
    assert rec.query_id == "aa00000000000001:bb00000000000000"
    assert rec.query_state == "PLANNED"               # 계획 단계 캡처 — 성공으로 단정하지 않음
    out = _cm()._save_queries([_cm_query("aa00000000000001:bb00000000000000", sql,
                                         "2026-05-01T10:00:00")])
    assert [r.id for r in out] == [rec.id]            # 새 행 아님 — Agent 행을 CM 상세로 갱신
    rows = _rows("dd1", sql)
    assert len(rows) == 1
    assert rows[0].query_state == "FINISHED" and rows[0].duration_ms == 900
    # 이미 CM 상태로 갱신된 행은 다시 건드리지 않는다
    assert _cm()._save_queries([_cm_query("aa00000000000001:bb00000000000000", sql,
                                          "2026-05-01T10:00:00")]) == []


def test_cm_exception_overrides_agent_planned_state():
    sql = "INSERT INTO d.t6 SELECT a FROM d.s6"
    qid = "ab00000000000001:cd00000000000000"
    save_impala_query_event(ImpalaQueryEvent(
        timestamp=_ms("2026-05-01T16:00:00"), query=sql, effectiveUser="u1", datasourceId="dd1", queryId=qid))
    q = _cm_query(qid, sql, "2026-05-01T16:00:00")
    q["queryState"] = "EXCEPTION"
    _cm()._save_queries([q])
    assert _rows("dd1", sql)[0].query_state == "EXCEPTION"


def test_legacy_agent_row_state_is_planned_then_promoted_to_cm_state():
    sql = "INSERT INTO d.t7 SELECT a FROM d.s7"
    rec = save_impala_query_event(ImpalaQueryEvent(
        timestamp=_ms("2026-05-01T17:00:00"), query=sql, effectiveUser="u1", datasourceId="dd1"))
    assert rec.query_id.startswith("agent-") and rec.query_state == "PLANNED"
    _cm()._save_queries([_cm_query("ef00000000000001:0100000000000000", sql, "2026-05-01T17:00:00")])
    assert _rows("dd1", sql)[0].query_state == "FINISHED"


def test_legacy_agent_row_is_promoted_by_cm():
    sql = "INSERT INTO d.t2 SELECT a FROM d.s2"
    rec = save_impala_query_event(ImpalaQueryEvent(
        timestamp=_ms("2026-05-01T11:00:01"), query=sql, effectiveUser="u1", datasourceId="dd1"))
    assert rec.query_id.startswith("agent-")
    out = _cm()._save_queries([_cm_query("cc00000000000001:dd00000000000000", sql,
                                         "2026-05-01T11:00:00")])
    assert len(out) == 1
    rows = _rows("dd1", sql)
    assert len(rows) == 1
    assert rows[0].id == rec.id                       # 같은 행(새 id 아님)
    assert rows[0].query_id == "cc00000000000001:dd00000000000000"
    assert rows[0].duration_ms == 900 and rows[0].coordinator_host == "c1"


def test_legacy_agent_after_cm_does_not_duplicate(monkeypatch):
    monkeypatch.setattr(settings, "impala_cm_enabled", True)
    sql = "INSERT INTO d.t3 SELECT a FROM d.s3"
    _cm()._save_queries([_cm_query("ee00000000000001:ff00000000000000", sql, "2026-05-01T12:00:00")])
    rec = save_impala_query_event(ImpalaQueryEvent(
        timestamp=_ms("2026-05-01T12:00:01"), query=sql, effectiveUser="u1", datasourceId="dd1"))
    assert rec.query_id == "ee00000000000001:ff00000000000000"
    assert len(_rows("dd1", sql)) == 1


def test_no_merge_for_distant_time_or_other_sql_or_datasource():
    sql = "INSERT INTO d.t4 SELECT a FROM d.s4"
    save_impala_query_event(ImpalaQueryEvent(
        timestamp=_ms("2026-05-01T13:00:00"), query=sql, effectiveUser="u1", datasourceId="dd1"))
    c = _cm()
    out = c._save_queries([
        _cm_query("1100000000000001:2200000000000000", sql, "2026-05-01T13:01:00"),      # 1분 차이
        _cm_query("1100000000000002:2200000000000000", sql + " ", "2026-05-01T14:00:00"),
    ])
    assert len(out) == 2
    rows = _rows("dd1", sql)
    assert len(rows) == 2                               # agent 행 + 1분 뒤 CM 행
    assert any(r.query_id.startswith("agent-") for r in rows)
    # 다른 datasource 의 CM 수집은 병합하지 않음
    sql2 = "INSERT INTO d.t5 SELECT a FROM d.s5"
    save_impala_query_event(ImpalaQueryEvent(
        timestamp=_ms("2026-05-01T15:00:00"), query=sql2, effectiveUser="u1", datasourceId="dd1"))
    _cm("other")._save_queries([_cm_query("1100000000000003:2200000000000000", sql2,
                                          "2026-05-01T15:00:00")])
    assert len(_rows("dd1", sql2)) == 1 and len(_rows("other", sql2)) == 1
