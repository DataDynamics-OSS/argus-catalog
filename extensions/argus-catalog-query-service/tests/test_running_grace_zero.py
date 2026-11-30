# SPDX-License-Identifier: Apache-2.0
"""C70 회귀 — settings.lineage_running_grace_sec=0 이 기본값(24h)으로 바뀌지 않는다(0 = RUNNING 행을 기다리지 않음)."""

from sqlalchemy import text

from query_service.collectors.hive import HiveQueryEvent, save_query_event
from query_service.collectors.models import QueryLineage
from query_service.config import settings
from query_service.database import get_session
from query_service.lineage.batch import run_lineage_batch


def _exec(sql):
    s = get_session()
    try:
        s.execute(text(sql))
        s.commit()
    finally:
        s.close()


def _edges():
    s = get_session()
    try:
        return {(r.source_table, r.target_table) for r in s.query(QueryLineage).all()}
    finally:
        s.close()


def test_running_grace_zero_from_settings_is_respected(monkeypatch):
    save_query_event(HiveQueryEvent(
        queryId="c70-run", status="RUNNING",
        query="INSERT INTO c70.t1 SELECT x FROM c70.s1", inputs=["c70.s1"], outputs=["c70.t1"]))
    save_query_event(HiveQueryEvent(
        queryId="c70-after", status="SUCCESS",
        query="INSERT INTO c70.t2 SELECT x FROM c70.s2", inputs=["c70.s2"], outputs=["c70.t2"]))
    _exec("UPDATE argus_collector_hive_query_history SET start_time = NULL, "
          "received_at = datetime('now', '-5 seconds') WHERE query_id LIKE 'c70-%'")
    monkeypatch.setattr(settings, "lineage_running_grace_sec", 0)
    # 기본값(24h)이었다면 5초 전 RUNNING 행에서 대기했을 것 — 0 이면 건너뛰고 뒤 행을 처리
    r = run_lineage_batch(settings)
    assert r["per_platform"]["hive"]["waiting"] is False
    edges = _edges()
    assert ("c70.s2", "c70.t2") in edges and ("c70.s1", "c70.t1") not in edges
