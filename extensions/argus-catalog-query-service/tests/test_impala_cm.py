# SPDX-License-Identifier: Apache-2.0
"""Impala CM 폴러 저장 로직 검증 — 실제 CM 없이 _save_queries 경로만."""

from query_service.collectors.impala_cm import ImpalaQueryCollector
from query_service.collectors.models import ImpalaQueryHistory
from query_service.database import get_session


def _collector():
    return ImpalaQueryCollector(
        cm_host="h", cm_port=7180, cm_username="u", cm_password="p",
        cluster_name="cl", service_name="impala", datasource_id="imp1",
    )


def test_cm_save_and_dedup():
    sample = [{
        "queryId": "cm-1", "queryType": "QUERY", "queryState": "FINISHED",
        "statement": "SELECT 1", "user": "u1", "durationMillis": 12,
        "startTime": "2026-03-21T14:30:45.123Z",
        "coordinator": {"hostId": "host-7"},
    }]
    c = _collector()
    recs = c._save_queries(sample)
    assert len(recs) == 1
    # 재전송 시 dedup
    assert len(c._save_queries(sample)) == 0

    s = get_session()
    try:
        row = s.query(ImpalaQueryHistory).filter_by(query_id="cm-1").first()
    finally:
        s.close()
    assert row is not None
    assert row.statement == "SELECT 1"
    assert row.datasource_id == "imp1"
    assert row.coordinator_host == "host-7"
