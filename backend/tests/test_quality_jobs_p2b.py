# SPDX-License-Identifier: Apache-2.0
"""품질 진단 작업 P2 마무리(TODO-089 · 093 · 094) 테스트 (자기완결형, SQLite — Trino 는 가짜, 워커는 실제 확장 코드).

- A: 시간대 — 작업마다 시간대, 주기 미리보기(스케줄러와 같은 계산) 함수 · API
- B: 알림 — 작업 실행 실패 · 일부 실패 · 오류율 임계 초과를 알림 규칙 QUALITY_JOB_FAILED 로, 한 실행에 한 번, 범위
- C: 리포트 — 규칙별 결과를 실패 먼저 나눠 주기(rules_limit · /report/rules), 날짜 범위로 회차 찾기(started_to)

실행:
    cd backend
    PYTHONPATH=$(pwd) python -m pytest -q tests/test_quality_jobs_p2b.py
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

import app.catalog.models as cm
from app.alert.models import AlertNotification, AlertRule, LineageAlert
from app.alert.schemas import AlertRuleCreate
from app.quality import jobs, reports
from app.quality.schemas import QualityJobWrite, QualitySchedulePreviewRequest
from tests.test_quality_jobs import _drain, _scan, _setup
from tests.test_quality_trino_runs import (  # noqa: F401 — _no_alerts 는 autouse fixture
    _api,
    _make_sessionmaker,
    _no_alerts,
    _run,
    _seed,
    worker_trino,
)

UTC = timezone.utc


# ---------------------------------------------------------------------------
# A — 시간대 · 주기 미리보기
# ---------------------------------------------------------------------------

def _sched(**kw) -> QualitySchedulePreviewRequest:
    return QualitySchedulePreviewRequest(**{"schedule_type": "DAILY", "schedule_time": "02:30", **kw})


def test_preview_schedule_uses_chosen_timezone() -> None:
    now = datetime(2026, 11, 14, 1, 0, tzinfo=UTC)
    # Asia/Seoul 02:30 = 17:30 UTC(전날), UTC 02:30 은 그대로
    assert jobs.preview_schedule(_sched(), now)[0] == datetime(2026, 11, 14, 17, 30, tzinfo=UTC)
    utc = jobs.preview_schedule(_sched(timezone="UTC"), now)
    assert utc == [datetime(2026, 11, 14, 2, 30, tzinfo=UTC), datetime(2026, 11, 15, 2, 30, tzinfo=UTC),
                   datetime(2026, 11, 16, 2, 30, tzinfo=UTC)]
    # 서머타임 — 뉴욕 02:30 은 3월 8일(시계가 앞으로) 전에는 07:30 UTC, 뒤에는 06:30 UTC
    ny = jobs.preview_schedule(_sched(timezone="America/New_York"), datetime(2026, 3, 6, 12, 0, tzinfo=UTC))
    assert ny[0] == datetime(2026, 3, 7, 7, 30, tzinfo=UTC) and ny[2] == datetime(2026, 3, 9, 6, 30, tzinfo=UTC)
    hourly = jobs.preview_schedule(_sched(schedule_type="HOURLY", schedule_time=None, schedule_interval_hours=6), now)
    assert [(d - now).total_seconds() / 3600 for d in hourly] == [6, 12, 18]
    assert jobs.preview_schedule(_sched(schedule_type="NONE", schedule_time=None), now) == []
    with pytest.raises(ValueError):
        jobs.preview_schedule(_sched(timezone="Mars/Olympus"), now)


def test_job_keeps_its_timezone_and_threshold(tmp_path) -> None:
    sm, cat, ids = _setup(tmp_path)
    req = QualityJobWrite(name="utc 작업", targets=[{"type": "dataset", "dataset_id": ids["public.orders"]}],
                          schedule_type="DAILY", schedule_time="02:30", timezone="UTC", alert_error_rate=1.5)
    job = _run(sm, lambda s: jobs.create_job(s, req, "alice"))
    assert job.timezone == "UTC" and job.alert_error_rate == 1.5
    nxt = job.next_run_at if job.next_run_at.tzinfo else job.next_run_at.replace(tzinfo=UTC)
    assert (nxt.hour, nxt.minute) == (2, 30), "다음 실행 시각을 작업 시간대로 계산"


def test_api_schedule_preview(tmp_path) -> None:
    sm, _, _ = _setup(tmp_path)
    client = _api(sm)
    res = client.post("/api/v1/quality/jobs/schedule-preview",
                      json={"schedule_type": "WEEKLY", "schedule_time": "09:00", "schedule_day": 0, "timezone": "Asia/Tokyo"})
    assert res.status_code == 200
    body = res.json()
    assert body["timezone"] == "Asia/Tokyo" and len(body["next_runs"]) == 3
    first = datetime.fromisoformat(body["next_runs"][0].replace("Z", "+00:00"))
    assert (first.weekday(), first.hour) == (0, 0), "월요일 09:00 JST = 월요일 00:00 UTC"
    assert client.post("/api/v1/quality/jobs/schedule-preview",
                       json={"schedule_type": "DAILY", "schedule_time": "25:00"}).status_code == 422


# ---------------------------------------------------------------------------
# B — 알림
# ---------------------------------------------------------------------------

_ALERT_TABLES = (cm.Tag, cm.DatasetTag, cm.DatasetLineage, AlertRule, LineageAlert, AlertNotification)


def _with_alert_tables(sm) -> None:
    async def go():
        async with sm() as s:
            conn = await s.connection()
            for model in _ALERT_TABLES:
                await conn.run_sync(lambda sc, m=model: m.__table__.create(sc, checkfirst=True))
            await s.commit()
    asyncio.run(go())


def _rule(sm, **kw) -> int:
    data = AlertRuleCreate(**{"rule_name": "작업 실패", "scope_type": "ALL", "trigger_type": "QUALITY_JOB_FAILED",
                              "subscribers": "carol", **kw})

    async def go(s):
        rule = AlertRule(rule_name=data.rule_name, scope_type=data.scope_type, scope_id=data.scope_id,
                         trigger_type=data.trigger_type, trigger_config=data.trigger_config, channels="IN_APP",
                         notify_owners="true", subscribers=data.subscribers, is_active="true")
        s.add(rule)
        await s.flush()
        return rule.id
    return _run(sm, go)


def _alerts(sm) -> list[LineageAlert]:
    async def go(s):
        return list((await s.execute(select(LineageAlert).order_by(LineageAlert.id))).scalars().all())
    return _run(sm, go)


def _single_job(sm, dataset_id: int, **kw):
    req = QualityJobWrite(name=kw.pop("name", "주문 진단"), targets=[{"type": "dataset", "dataset_id": dataset_id}],
                          schedule_type="NONE", **kw)
    return _run(sm, lambda s: jobs.create_job(s, req, "dave"))


def test_trigger_config_accepts_include_partial() -> None:
    cfg = AlertRuleCreate(rule_name="r", scope_type="ALL", trigger_type="QUALITY_JOB_FAILED",
                          trigger_config='{"include_partial": false, "junk": 1}').trigger_config
    assert json.loads(cfg) == {"include_partial": False}
    with pytest.raises(ValueError):
        AlertRuleCreate(rule_name="r", scope_type="ALL", trigger_type="QUALITY_JOB_FAILED",
                        trigger_config='{"include_partial": "no"}')


def test_error_rate_over_threshold_alerts_once(tmp_path, monkeypatch) -> None:
    sm, cat, ids = _setup(tmp_path)
    _with_alert_tables(sm)
    rule_id = _rule(sm)
    job = _single_job(sm, ids["public.orders"], alert_error_rate=1.0)
    started = _run(sm, lambda s: jobs.run_now(s, job.id, "bob"))
    assert _drain(sm, monkeypatch, lambda _sql: [100, 3]) == 1
    done = _run(sm, lambda s: jobs.get_job_run(s, started.id))
    assert done.status == "SUCCEEDED" and done.error_rate == 3.0

    alerts = _alerts(sm)
    assert len(alerts) == 1
    a = alerts[0]
    assert (a.alert_type, a.rule_id, a.entity_type, a.entity_ref, a.severity) == (
        "QUALITY_JOB_FAILED", rule_id, "quality_job", "주문 진단", "WARNING")
    assert a.source_dataset_id == ids["public.orders"]
    assert "오류율 3%" in a.change_summary and "임계 1%" in a.change_summary
    detail = json.loads(a.change_detail)
    assert detail["job_run_id"] == started.id and detail["over_threshold"] is True and detail["failed"] is False
    sent = _run(sm, lambda s: s.execute(select(AlertNotification.recipient).where(AlertNotification.alert_id == a.id)))
    assert set(sent.scalars().all()) == {"carol", "dave"}, "구독자 + 작업을 만든 사람"

    # 다시 조회해도(마감은 한 번) 알림이 늘지 않는다
    _run(sm, lambda s: jobs.list_job_runs(s, job_id=job.id))
    assert len(_alerts(sm)) == 1

    # 임계 아래면 알리지 않는다
    async def raise_threshold(s):
        row = await s.get(jobs.QualityJob, job.id)
        row.alert_error_rate = 5
    _run(sm, raise_threshold)
    again = _run(sm, lambda s: jobs.run_now(s, job.id, "bob"))
    _drain(sm, monkeypatch, lambda _sql: [100, 3])
    assert _run(sm, lambda s: jobs.get_job_run(s, again.id)).status == "SUCCEEDED"
    assert len(_alerts(sm)) == 1


def test_failed_job_run_alerts_and_scope_and_partial(tmp_path, monkeypatch) -> None:
    sm, cat, ids = _setup(tmp_path)
    _with_alert_tables(sm)
    _rule(sm, rule_name="다른 데이터셋", scope_type="DATASET", scope_id=ids["public.customers"])
    own = _rule(sm, rule_name="이 데이터셋", scope_type="DATASET", scope_id=ids["public.orders"])
    job = _single_job(sm, ids["public.orders"])  # 임계 없음 — 실패만
    first = _run(sm, lambda s: jobs.run_now(s, job.id, "bob"))
    _drain(sm, monkeypatch, lambda _sql: worker_trino.TrinoQueryError("table not found"))
    # 마감은 스케줄러 tick · 조회 때 — 그때 알린다
    assert _run(sm, lambda s: jobs.get_job_run(s, first.id)).status == "FAILED"
    alerts = _alerts(sm)
    assert [(a.rule_id, a.severity) for a in alerts] == [(own, "BREAKING")], "범위가 맞는 규칙만, 실패는 치명"
    assert "실패" in alerts[0].change_summary

    # 여러 데이터셋 작업(예전 방식)의 일부 실패 — '전체' 범위 규칙만, include_partial=false 면 알리지 않음
    everyone = _rule(sm, rule_name="전체", scope_type="ALL")
    _rule(sm, rule_name="전체(일부 실패 제외)", scope_type="ALL", trigger_config='{"include_partial": false}')
    req = QualityJobWrite(name="카탈로그 진단", targets=[{"type": "catalog", "catalog_id": cat}],
                          schedule_type="NONE", indicators=["REQUIRED"])
    many = _run(sm, lambda s: jobs.create_job(s, req, "erin"))
    second = _run(sm, lambda s: jobs.run_now(s, many.id, "bob"))
    boom = worker_trino.TrinoQueryError("table not found")
    _drain(sm, monkeypatch, lambda sql: boom if "customers" in sql else [10, 0])
    assert _run(sm, lambda s: jobs.get_job_run(s, second.id)).status == "PARTIAL"
    newer = [a for a in _alerts(sm) if a.entity_ref == "카탈로그 진단"]
    assert [(a.rule_id, a.severity, a.source_dataset_id) for a in newer] == [(everyone, "WARNING", None)]


def test_launch_failure_alerts(tmp_path) -> None:
    sm, cat, ids = _setup(tmp_path)
    _with_alert_tables(sm)
    _rule(sm)
    req = QualityJobWrite(name="빈 작업", targets=[{"type": "catalog", "catalog_id": cat}],
                          schedule_type="NONE", indicators=["REFERENCE"])
    job = _run(sm, lambda s: jobs.create_job(s, req, "alice"))
    started = _run(sm, lambda s: jobs.run_now(s, job.id, "bob"))
    assert started.status == "FAILED"
    assert [json.loads(a.change_detail)["job_run_id"] for a in _alerts(sm)] == [started.id]


def test_alert_failure_does_not_block_settle(tmp_path, monkeypatch) -> None:
    """알림 표가 없는 DB(새 DDL 미적용 등)에서도 작업 실행은 마감된다."""
    sm, cat, ids = _setup(tmp_path)
    job = _single_job(sm, ids["public.orders"], alert_error_rate=0)
    started = _run(sm, lambda s: jobs.run_now(s, job.id, "bob"))
    _drain(sm, monkeypatch, lambda _sql: [100, 3])
    assert _run(sm, lambda s: jobs.get_job_run(s, started.id)).status == "SUCCEEDED"


def test_alert_link_opens_report() -> None:
    from app.notifications.service import _alert_link

    a = LineageAlert(alert_type="QUALITY_JOB_FAILED", severity="WARNING", change_summary="x", entity_type="quality_job",
                     source_dataset_id=5, change_detail=json.dumps({"job_id": 3, "job_run_id": 9}))
    assert _alert_link(a) == "/console/quality-runs?tab=report&job=3&run=9"


# ---------------------------------------------------------------------------
# C — 리포트 나눠 받기 · 날짜로 회차 찾기
# ---------------------------------------------------------------------------

def test_api_report_rules_are_paged_failed_first(tmp_path, monkeypatch) -> None:
    sm, cat, ids = _setup(tmp_path)
    client = _api(sm)
    req = QualityJobWrite(name="야간", targets=[{"type": "catalog", "catalog_id": cat}], schedule_type="NONE")
    job = _run(sm, lambda s: jobs.create_job(s, req, "alice"))
    started = _run(sm, lambda s: jobs.run_now(s, job.id, "bob"))
    assert _drain(sm, monkeypatch, _scan) == 3

    full = _run(sm, lambda s: reports.job_run_report(s, started.id))
    assert full.rules_total == 3 and len(full.rules) == 3, "엑셀 · PDF 용은 전부"

    body = client.get(f"/api/v1/quality/job-runs/{started.id}/report?rules_limit=1").json()
    assert (body["rules_total"], body["failed_rules"], body["rules_offset"]) == (3, 2, 0)
    assert [r["passed"] for r in body["rules"]] == [False], "실패 먼저 한 개만"
    default = client.get(f"/api/v1/quality/job-runs/{started.id}/report").json()
    assert [r["passed"] for r in default["rules"]] == [False, False, True]

    page = client.get(f"/api/v1/quality/job-runs/{started.id}/report/rules?offset=1&limit=5").json()
    assert (page["total"], page["offset"]) == (3, 1)
    assert [(r["dataset_name"], r["passed"]) for r in page["items"]] == [("customers", False), ("orders", True)]
    failed = client.get(f"/api/v1/quality/job-runs/{started.id}/report/rules?failed_only=true").json()
    assert failed["total"] == 2 and all(not r["passed"] for r in failed["items"])
    assert client.get("/api/v1/quality/job-runs/999/report/rules").status_code == 404


def test_job_runs_by_day(tmp_path) -> None:
    sm, cat, ids = _setup(tmp_path)
    client = _api(sm)
    req = QualityJobWrite(name="빈", targets=[{"type": "catalog", "catalog_id": cat}], schedule_type="NONE",
                          indicators=["REFERENCE"])
    job = _run(sm, lambda s: jobs.create_job(s, req, "alice"))
    made = [_run(sm, lambda s: jobs.run_now(s, job.id, "bob")).id for _ in range(3)]

    async def spread(s):
        for i, jr_id in enumerate(made):
            (await s.get(jobs.QualityJobRun, jr_id)).started_at = datetime(2026, 11, 19 + i, 3, 0, tzinfo=UTC)
    _run(sm, spread)
    got = client.get("/api/v1/quality/job-runs", params={
        "job_id": job.id, "started_from": "2026-11-20T00:00:00Z", "started_to": "2026-11-21T00:00:00Z"}).json()
    assert [r["id"] for r in got] == [made[1]]
