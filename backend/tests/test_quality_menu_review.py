# SPDX-License-Identifier: Apache-2.0
"""데이터 품질 메뉴 리뷰(TODO-094 · TODO-092 정리)에서 나온 백엔드 개선 테스트 (자기완결형, SQLite).

- 같은 데이터셋의 진단을 두 요청이 동시에 넣어도 활성 실행은 하나
- 규칙마다 최근 결과를 묶어 읽기(``service._latest_results``)
- 목록 · 집계가 실행 계획(plan_json)을 읽지 않음
- 지표를 지우면 작업의 ``definition_ids`` 에서 빠짐
- 작업 저장과 매핑(할당 · 해제)을 한 요청으로
- 메뉴 권한(quality.manage) · 주기 설정 권한(quality.schedule)을 받은 일반 역할이 통과하는 쪽

실행:
    cd backend
    PYTHONPATH=$(pwd) python -m pytest -q tests/test_quality_menu_review.py
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.quality import definitions, jobs, runs, service
from app.quality.models import QualityDefinition, QualityJob, QualityResult, QualityRule, QualityRun
from app.quality.schemas import QualityJobTarget, QualityJobWrite
from tests.test_quality_trino_runs import (  # noqa: F401 — _no_alerts 는 autouse fixture
    _api,
    _make_sessionmaker,
    _no_alerts,
    _run,
    _seed,
)


def _active(sm, ds_id: int) -> int:
    return _run(sm, lambda s: s.scalar(select(func.count()).select_from(QualityRun).where(
        QualityRun.dataset_id == ds_id, QualityRun.status.in_(runs.ACTIVE_STATUSES))))


# ---------------------------------------------------------------------------
# 같은 데이터셋의 활성 실행은 하나 — 동시에 들어온 두 요청
# ---------------------------------------------------------------------------

def test_concurrent_requests_queue_only_one_run_of_a_dataset(tmp_path) -> None:
    """앞 요청이 아직 커밋하지 않은 사이에 뒤 요청이 들어와도 뒤 요청은 409 — 예전엔 둘 다 대기열에 들어갔다.

    앞 요청이 실행 행을 넣고(커밋 전) 잠시 머무는 동안 뒤 요청이 같은 데이터셋의 진단을 넣는다. 뒤 요청은 데이터셋
    잠금을 기다렸다가 앞 요청이 커밋한 행을 보고 거절해야 한다.
    """
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, [{"check_type": "NOT_NULL", "column": "use_yn"}]))

    async def go() -> str:
        async with sm() as first, sm() as second:
            await runs.create_run(first, ds_id, "alice")

            async def later() -> str:
                try:
                    await runs.create_run(second, ds_id, "bob")
                except runs.RunConflictError:
                    await second.rollback()
                    return "conflict"
                await second.commit()
                return "queued"

            task = asyncio.create_task(later())
            await asyncio.sleep(0.3)
            await first.commit()
            return await task

    assert asyncio.run(go()) == "conflict"
    assert _active(sm, ds_id) == 1


# ---------------------------------------------------------------------------
# 규칙마다 최근 결과를 묶어 읽기
# ---------------------------------------------------------------------------

def test_latest_results_picks_newest_per_rule_in_one_query(tmp_path) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, (a, b, c) = asyncio.run(_seed(sm, [
        {"check_type": "NOT_NULL", "column": "use_yn"},
        {"check_type": "NOT_NULL", "column": "reg_ymd"},
        {"check_type": "NOT_NULL", "column": "cust_id"},
    ]))
    t0 = datetime(2026, 11, 1, tzinfo=timezone.utc)

    async def add(s):
        s.add_all([
            QualityResult(rule_id=a, dataset_id=ds_id, passed="false", actual_value="1", checked_at=t0),
            QualityResult(rule_id=a, dataset_id=ds_id, passed="true", actual_value="0", checked_at=t0 + timedelta(hours=1)),
            # 같은 시각이면 나중 행
            QualityResult(rule_id=b, dataset_id=ds_id, passed="true", actual_value="0", checked_at=t0),
            QualityResult(rule_id=b, dataset_id=ds_id, passed="false", actual_value="2", checked_at=t0),
            # 예전 간이 진단의 "평가 제외" 자리표시 행은 결과가 아니다
            QualityResult(rule_id=c, dataset_id=ds_id, passed="true", actual_value=service._LEGACY_SKIP_ACTUAL,
                          checked_at=t0),
        ])
        await s.commit()
    _run(sm, add)

    found = _run(sm, lambda s: service._latest_results(s, [a, b, c, 999]))
    assert {k: (v.passed, v.actual_value) for k, v in found.items()} == {a: ("true", "0"), b: ("false", "2")}
    assert _run(sm, lambda s: service._latest_results(s, [])) == {}


def test_unassign_deletes_rules_and_rescores_once(tmp_path, monkeypatch) -> None:
    """할당 해제는 규칙 여럿을 한 번에 지우고 데이터셋 점수는 한 번만 다시 계산한다."""
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, [{"check_type": "NOT_NULL", "column": "use_yn"}]))

    async def define(s):
        d = QualityDefinition(name="필수", category="REQUIRED", check_type="NOT_NULL", threshold=100, severity="WARNING")
        s.add(d)
        await s.flush()
        ids = []
        for col in ("reg_ymd", "bgn_ymd", "end_ymd"):
            r = QualityRule(dataset_id=ds_id, rule_name=f"필수 {col}", check_type="NOT_NULL", column_name=col,
                            threshold=100, severity="WARNING", is_active="true", definition_id=d.id)
            s.add(r)
            await s.flush()
            ids.append(r.id)
        await s.commit()
        return d.id, ids
    definition_id, rule_ids = _run(sm, define)

    calls: list[int] = []
    original = service._recompute_latest_score

    async def counting(session, dataset_id, **kw):
        calls.append(dataset_id)
        return await original(session, dataset_id, **kw)
    monkeypatch.setattr(service, "_recompute_latest_score", counting)

    async def unassign(s):
        removed = await definitions.unassign(s, definition_id, rule_ids)
        await s.commit()
        return removed
    assert _run(sm, unassign) == 3
    assert calls == [ds_id]
    left = _run(sm, lambda s: s.scalar(select(func.count()).select_from(QualityRule).where(
        QualityRule.definition_id == definition_id)))
    assert left == 0


# ---------------------------------------------------------------------------
# 목록 · 집계는 실행 계획을 읽지 않는다
# ---------------------------------------------------------------------------

def test_listing_runs_does_not_load_plan(tmp_path) -> None:
    from sqlalchemy import event

    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, [{"check_type": "NOT_NULL", "column": "use_yn"}]))
    job = _run(sm, lambda s: jobs.create_job(s, QualityJobWrite(
        name="j", targets=[QualityJobTarget(type="dataset", dataset_id=ds_id)], schedule_type="NONE"), "alice"))

    async def launch(s):
        job_run = await jobs.launch(s, await s.get(QualityJob, job.id), "MANUAL", "alice")
        await s.commit()
        return job_run.id
    job_run_id = _run(sm, launch)

    seen: list[str] = []
    engine = sm.kw["bind"].sync_engine

    def capture(_conn, _cursor, statement, *_args):
        seen.append(statement)
    event.listen(engine, "before_cursor_execute", capture)
    try:
        listed = _run(sm, lambda s: runs.list_runs(s, dataset_id=ds_id))
        _run(sm, lambda s: jobs.list_job_runs(s))
        _run(sm, lambda s: jobs.list_jobs(s))
        _run(sm, lambda s: runs.claim_next(s, "w1"))
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert [r.job_run_id for r in listed] == [job_run_id]
    reads = [q for q in seen if q.lstrip().upper().startswith("SELECT") and "catalog_quality_runs" in q]
    assert reads and not [q for q in reads if "plan_json" in q], "목록 · 집계 · 워커 폴링이 plan_json 을 읽었다"


# ---------------------------------------------------------------------------
# 지표를 지우면 작업의 definition_ids 에서 빠진다
# ---------------------------------------------------------------------------

def test_deleting_definition_drops_it_from_jobs(tmp_path) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, [{"check_type": "NOT_NULL", "column": "use_yn"}]))

    async def setup(s):
        a = QualityDefinition(name="필수", category="REQUIRED", check_type="NOT_NULL", threshold=100, severity="WARNING")
        b = QualityDefinition(name="필수2", category="REQUIRED", check_type="NOT_NULL", threshold=90, severity="WARNING")
        s.add_all([a, b])
        await s.flush()
        target = [QualityJobTarget(type="dataset", dataset_id=ds_id)]
        both = await jobs.create_job(s, QualityJobWrite(
            name="둘", targets=target, schedule_type="NONE", definition_ids=[a.id, b.id]), "alice")
        only = await jobs.create_job(s, QualityJobWrite(
            name="하나", targets=target, schedule_type="NONE", definition_ids=[a.id]), "alice")
        await s.commit()
        return a.id, b.id, both.id, only.id
    a, b, both, only = _run(sm, setup)

    async def remove(s):
        await definitions.delete_definition(s, a)
        await s.commit()
    _run(sm, remove)

    stored = _run(sm, lambda s: s.execute(select(QualityJob.id, QualityJob.definition_ids)))
    by_id = dict(stored.all())
    assert by_id[both] == str(b), "남은 지표만"
    # 남는 지표가 없는 작업은 그대로 둔다 — 비우면 '활성 규칙 전부' 로 범위가 넓어진다
    assert by_id[only] == str(a)
    listed = {j.id: j for j in _run(sm, lambda s: jobs.list_jobs(s))}
    assert listed[both].deleted_definition_ids == [] and listed[only].deleted_definition_ids == [a]


# ---------------------------------------------------------------------------
# 작업 저장과 매핑을 한 요청으로
# ---------------------------------------------------------------------------

def _mapping_setup(tmp_path):
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, []))

    async def define(s):
        a = QualityDefinition(name="필수", category="REQUIRED", check_type="NOT_NULL", threshold=100, severity="WARNING")
        b = QualityDefinition(name="여부", category="YN", check_type="ACCEPTED_VALUES", expected_value="Y,N",
                              threshold=100, severity="WARNING")
        s.add_all([a, b])
        await s.commit()
        return a.id, b.id
    a, b = _run(sm, define)
    return sm, ds_id, a, b


def _rules(sm, ds_id):
    rows = _run(sm, lambda s: s.execute(select(QualityRule.column_name, QualityRule.definition_id).where(
        QualityRule.dataset_id == ds_id)))
    return sorted(rows.all())


def test_job_save_applies_mapping_in_the_same_request(tmp_path) -> None:
    sm, ds_id, a, b = _mapping_setup(tmp_path)
    client = _api(sm)
    body = {
        "name": "주문 진단", "targets": [{"type": "dataset", "dataset_id": ds_id}], "schedule_type": "NONE",
        "definition_ids": [a, b],
        "mapping": {"assign": [{"definition_id": a, "columns": ["use_yn", "cust_id"]},
                               {"definition_id": b, "columns": ["use_yn"]}]},
    }
    created = client.post("/api/v1/quality/jobs", json=body)
    assert created.status_code == 201, created.text
    assert _rules(sm, ds_id) == [("cust_id", a), ("use_yn", a), ("use_yn", b)]
    job_id = created.json()["id"]

    # 빼고 더하기를 한 번에 — 수정
    cust_rule = _run(sm, lambda s: s.scalar(select(QualityRule.id).where(
        QualityRule.dataset_id == ds_id, QualityRule.column_name == "cust_id")))
    updated = client.put(f"/api/v1/quality/jobs/{job_id}", json={
        **body, "mapping": {"assign": [{"definition_id": b, "columns": ["reg_ymd"]}],
                            "unassign": [{"definition_id": a, "rule_ids": [cust_rule]}]}})
    assert updated.status_code == 200, updated.text
    assert _rules(sm, ds_id) == [("reg_ymd", b), ("use_yn", a), ("use_yn", b)]


def test_job_save_with_mapping_is_all_or_nothing(tmp_path) -> None:
    """작업 저장이 실패하면(이름 중복) 매핑도 반영되지 않는다 — 예전엔 할당이 먼저 커밋됐다."""
    sm, ds_id, a, b = _mapping_setup(tmp_path)
    client = _api(sm)
    base = {"targets": [{"type": "dataset", "dataset_id": ds_id}], "schedule_type": "NONE", "definition_ids": [a]}
    assert client.post("/api/v1/quality/jobs", json={**base, "name": "같은 이름"}).status_code == 201
    failed = client.post("/api/v1/quality/jobs", json={
        **base, "name": "같은 이름", "mapping": {"assign": [{"definition_id": a, "columns": ["use_yn"]}]}})
    assert failed.status_code == 409
    assert _rules(sm, ds_id) == []

    # 매핑은 그 작업의 데이터셋 하나에만 — 대상이 데이터셋 하나가 아니면 422
    bad = client.post("/api/v1/quality/jobs", json={
        **base, "name": "여럿", "targets": [{"type": "dataset", "dataset_id": ds_id},
                                           {"type": "catalog", "catalog_id": 1}],
        "mapping": {"assign": [{"definition_id": a, "columns": ["use_yn"]}]}})
    assert bad.status_code == 422
    # 다른 데이터셋의 규칙을 해제하려 하면 건드리지 않는다(이 데이터셋의 그 지표 규칙만)
    assert _rules(sm, ds_id) == []


# ---------------------------------------------------------------------------
# 권한 — 받은 일반 역할은 통과한다(거절 쪽은 test_permission_gaps · test_feature_keys_enforced)
# ---------------------------------------------------------------------------

def _grant(sm, *rows: tuple[str, str]) -> None:
    from app.permissions import router as perm
    from app.permissions.models import Permission

    async def go(s):
        s.add_all([Permission(kind="FEATURE", perm_key=key, role_id=role) for key, role in rows])
        await s.commit()
    _run(sm, go)
    perm._menu_cache.clear()


def _user_client(sm):
    from fastapi.testclient import TestClient

    from app.core.auth import TokenUser
    from tests.test_quality_trino_runs import _app

    bob = TokenUser(sub="bob", username="bob", email="", first_name="", last_name="", roles=["argus-user"])
    return TestClient(_app(sm, bob))


def test_general_role_with_quality_manage_uses_menu_api(tmp_path) -> None:
    """quality.manage 를 명시 허용받은 일반 역할은 메뉴 API(작업 목록 · 실행 현황 · 리포트)를 쓴다.

    작업을 '수동 실행만' 으로 저장하는 것은 주기 설정 권한 없이도 된다.
    """
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, [{"check_type": "NOT_NULL", "column": "use_yn"}]))
    client = _user_client(sm)
    assert client.get("/api/v1/quality/jobs").status_code == 403, "받기 전에는 닫혀 있다"

    _grant(sm, ("quality.manage", "argus-user"))
    for path in ("/api/v1/quality/jobs", "/api/v1/quality/runs", "/api/v1/quality/runs/status",
                 "/api/v1/quality/job-runs", "/api/v1/quality/definitions"):
        assert client.get(path).status_code == 200, path
    body = {"name": "수동", "targets": [{"type": "dataset", "dataset_id": ds_id}], "schedule_type": "NONE"}
    created = client.post("/api/v1/quality/jobs", json=body)
    assert created.status_code == 201, created.text
    assert client.post(f"/api/v1/quality/jobs/{created.json()['id']}/run").status_code == 202


def test_schedule_needs_quality_schedule_and_passes_when_granted(tmp_path) -> None:
    """주기가 있는 작업 저장은 quality.schedule(기본 허용형) — 역할에서 빼면 403, 그 역할에 주면 통과."""
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, [{"check_type": "NOT_NULL", "column": "use_yn"}]))
    client = _user_client(sm)
    body = {"name": "야간", "targets": [{"type": "dataset", "dataset_id": ds_id}],
            "schedule_type": "DAILY", "schedule_time": "02:00"}

    # 매트릭스가 비어 있으면(미설정) 기본 허용 — 메뉴 권한만 있으면 주기 작업도 저장된다
    _grant(sm, ("quality.manage", "argus-user"))
    assert client.post("/api/v1/quality/jobs", json=body).status_code == 201

    # 주기 설정을 다른 역할에만 주면 이 역할은 403, 수동 실행만은 그대로 된다
    _grant(sm, ("quality.schedule", "argus-superuser"))
    denied = client.post("/api/v1/quality/jobs", json={**body, "name": "야간2"})
    assert denied.status_code == 403 and "quality.schedule" in denied.json()["detail"]
    assert client.post("/api/v1/quality/jobs", json={**body, "name": "수동", "schedule_type": "NONE",
                                                      "schedule_time": None}).status_code == 201

    # 이 역할에도 주면 통과
    _grant(sm, ("quality.schedule", "argus-user"))
    assert client.post("/api/v1/quality/jobs", json={**body, "name": "야간2"}).status_code == 201


def test_job_mapping_needs_rules_manage_and_dataset_owner(tmp_path) -> None:
    """작업과 함께 매핑을 저장하려면 할당 API 와 같은 기준 — quality.rules-manage 와 데이터셋 소유자."""
    sm, ds_id, a, _b = _mapping_setup(tmp_path)
    client = _user_client(sm)
    _grant(sm, ("quality.manage", "argus-user"))
    body = {"name": "매핑", "targets": [{"type": "dataset", "dataset_id": ds_id}], "schedule_type": "NONE",
            "definition_ids": [a], "mapping": {"assign": [{"definition_id": a, "columns": ["use_yn"]}]}}
    assert client.post("/api/v1/quality/jobs", json=body).status_code == 403, "소유자가 아니다"

    async def own(s):
        import app.catalog.models as cm
        (await s.get(cm.Dataset, ds_id)).created_by = "bob"
        await s.commit()
    _run(sm, own)
    assert client.post("/api/v1/quality/jobs", json=body).status_code == 201
    assert _rules(sm, ds_id) == [("use_yn", a)]

    _grant(sm, ("quality.rules-manage", "argus-superuser"))
    denied = client.post("/api/v1/quality/jobs", json={**body, "name": "매핑2"})
    assert denied.status_code == 403 and "quality.rules-manage" in denied.json()["detail"]


# ---------------------------------------------------------------------------
# 카탈로그 서버의 Trino 클라이언트도 폴링의 일시 오류를 다시 시도한다
# ---------------------------------------------------------------------------

def test_backend_trino_client_retries_transient_poll_failures(monkeypatch) -> None:
    import httpx

    from app.quality import trino_client

    monkeypatch.setattr(trino_client, "POLL_RETRY_DELAYS", (0, 0))
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if request.method == "POST":
            return httpx.Response(200, json={"id": "q1", "nextUri": "http://t/v1/statement/q1/1"})
        if calls.count("GET") == 1:
            raise httpx.ConnectError("reset")
        if calls.count("GET") == 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"id": "q1", "columns": [{"name": "c"}], "data": [["x"]]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await trino_client.execute(
                trino_client.TrinoEndpoint(base_url="http://t", user="dq"), "SELECT 1", client=client)
    assert asyncio.run(go()).rows == [["x"]]
    assert calls == ["POST", "GET", "GET", "GET"]

    # 계속 실패하면 마지막 응답의 오류
    def down(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": "q2", "nextUri": "http://t/v1/statement/q2/1"})
        return httpx.Response(503)

    async def fail():
        async with httpx.AsyncClient(transport=httpx.MockTransport(down)) as client:
            await trino_client.execute(trino_client.TrinoEndpoint(base_url="http://t", user="dq"), "SELECT 1",
                                       client=client)
    import pytest
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(fail())
