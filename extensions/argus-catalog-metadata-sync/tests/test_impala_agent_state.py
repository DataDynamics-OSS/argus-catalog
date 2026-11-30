# SPDX-License-Identifier: Apache-2.0
"""Impala Agent 이벤트 상태 — 계획 단계 캡처라 PLANNED 로 저장, CM 수집분이 같은 queryId 로 오면
실제 상태·상세로 갱신된다(lineage 는 Agent 수신 시 1회만)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from sync.datasources.impala import collector as col
from sync.datasources.impala import query_history as qh
from sync.datasources.impala.models import ImpalaQueryHistory

QID = "1a2b3c4d5e6f7a8b:0000000000000001"


@pytest.fixture
def factory(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'impala.db'}")
    ImpalaQueryHistory.__table__.create(eng)
    f = sessionmaker(bind=eng, expire_on_commit=False)
    monkeypatch.setattr(qh, "get_session", f)
    monkeypatch.setattr(col, "get_session", f)
    yield f
    eng.dispose()


def _collector():
    c = col.ImpalaQueryCollector.__new__(col.ImpalaQueryCollector)
    c.datasource_id = "impala-1"
    return c


def _cm(state, **kw):
    q = {"queryId": QID, "queryType": "DML", "queryState": state, "statement": "insert ...",
         "user": "alice", "startTime": "2026-11-07T01:00:00.000Z",
         "endTime": "2026-11-07T01:00:05.000Z", "durationMillis": 5000, "rowsProduced": 7}
    q.update(kw)
    return q


def test_agent_event_uses_real_query_id_and_planned_state(factory):
    rec = qh.save_impala_query_event(qh.ImpalaQueryEvent(
        queryId=QID, timestamp=1_700_000_000_000, query="INSERT INTO db.t SELECT * FROM db.a",
        connectedUser="alice", platformId="impala-1"))
    assert rec.query_id == QID
    assert rec.query_state == "PLANNED"


def test_agent_event_without_query_id_falls_back_to_content_hash(factory):
    rec = qh.save_impala_query_event(qh.ImpalaQueryEvent(
        timestamp=1, query="select 1", platformId="impala-1"))
    assert rec.query_id.startswith("agent-")


@pytest.mark.parametrize("cm_state", ["FINISHED", "EXCEPTION"])
def test_cm_poll_overrides_agent_planned_row_without_new_record(factory, cm_state):
    qh.save_impala_query_event(qh.ImpalaQueryEvent(
        queryId=QID, timestamp=1, query="INSERT INTO db.t SELECT * FROM db.a",
        plan="PLAN", connectedUser="alice", platformId="impala-1"))

    new = _collector()._save_queries([_cm(cm_state)])
    assert new == []  # lineage 재처리 대상 아님

    row = factory().query(ImpalaQueryHistory).filter_by(query_id=QID).one()
    assert row.query_state == cm_state
    assert row.query_type == "DML"
    assert row.duration_ms == 5000 and row.rows_produced == 7
    assert row.plan == "PLAN"  # Agent 고유 값 유지


def test_planned_update_survives_when_followed_by_already_collected_row(factory):
    # 회귀: [PLANNED 행, 이미 FINISHED 인 행] 순서면 다음 조회의 autoflush 로 dirty 가 비어
    # commit 이 생략되고 갱신이 롤백됐다(신규 레코드 없음 → records == []).
    other = "ffffffffffffffff:0000000000000002"
    _collector()._save_queries([_cm("FINISHED", queryId=other)])
    qh.save_impala_query_event(qh.ImpalaQueryEvent(
        queryId=QID, timestamp=1, query="INSERT INTO db.t SELECT * FROM db.a", platformId="impala-1"))

    new = _collector()._save_queries([_cm("FINISHED"), _cm("FINISHED", queryId=other)])
    assert new == []
    row = factory().query(ImpalaQueryHistory).filter_by(query_id=QID).one()
    assert row.query_state == "FINISHED" and row.duration_ms == 5000


def test_cm_poll_does_not_touch_rows_already_in_cm_state(factory):
    _collector()._save_queries([_cm("EXCEPTION")])
    _collector()._save_queries([_cm("FINISHED", durationMillis=1)])
    row = factory().query(ImpalaQueryHistory).filter_by(query_id=QID).one()
    assert row.query_state == "EXCEPTION" and row.duration_ms == 5000


def test_lineage_accepts_planned_rows(monkeypatch):
    from types import SimpleNamespace

    from sync.datasources.impala import lineage_service as svc
    called = []
    monkeypatch.setattr(svc._parser, "parse", lambda *a, **k: called.append(1))
    rec = SimpleNamespace(id=1, query_id=QID, statement="INSERT INTO db.t SELECT * FROM db.a",
                          query_state="PLANNED", query_type="QUERY")
    assert svc.process_impala_query_lineage(rec) == 0
    assert called == [1]  # 상태 필터를 통과해 파싱까지 갔다
