# SPDX-License-Identifier: Apache-2.0
"""이용 신청 API (설계 §8, 1-a).

- GET  /access/datasets/{id}/policy     내 상태 · 예상 결재선 · 기간 상한(신청 화면용)
- GET  /access/datasets/status?ids=      여러 데이터셋의 내 상태(목록 배지용, 최대 100건)
- POST /access/requests                  신청 — 결재선 확정 뒤 워크플로우 시작(자동 승인이면 바로 승인)
- GET  /access/requests?mine=1&status=   신청 목록(내 것 · 관리자는 전체)
- GET  /access/requests/{id}             상세(단계 · 권한) — 신청자 · 결재 후보 · 소유자 · 관리자
- POST /access/requests/{id}/cancel      결재 중 취소 — 신청자 · 관리자
- POST /access/requests/{id}/decision    결정 — 현재 단계 후보만(단계는 서버가 고른다)
- GET  /access/inbox, /access/inbox/count  내 결재 차례
- GET  /access/grants                    내 이용 권한(1-d 마이페이지) — 만료 · 회수된 것도 최근 순으로
- POST /access/grants/{id}/fulfill        이행 완료(1-b) — 소유자 · 관리자 · 이행 담당
- POST /access/grants/{id}/revoke         회수(1-b, 사유 필수) — 소유자 · 관리자
- POST /access/grants/{id}/confirm-revoked  원천 권한 회수 확인(1-b)
- GET  /access/managed-grants?view=queue|holders  내가 관리하는 권한(1-b)
- GET  /access/ledger[?format=csv]        이용 권한 대장(1-b) — 관리자 · access.ledger
- GET/PUT /access/settings                정책 설정(1-b) — 조회 관리자 · access.ledger, 저장 관리자
"""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from app.access import approvers, models, schemas, service
from app.access.policy import DEFAULT_VALID_DAYS, load_policy
from app.access.service import AccessError
from app.access.workflow import AccessDecisionSignal, AccessRequestWorkflow, AccessWorkflowInput
from app.change_mgmt import temporal_client
from app.core.auth import CurrentUser, TokenUser
from app.core.database import get_session
from app.permissions.router import require_feature

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/access", tags=["access"])

# 신청은 기본 전원 허용(open-by-default) — 막고 싶은 역할만 권한 관리에서 해제
AccessRequester = Annotated[TokenUser, Depends(require_feature("access.request"))]

TEMPORAL_DOWN = "결재 서비스(Temporal)에 연결할 수 없습니다. 잠시 뒤 다시 시도하거나 관리자에게 문의하세요."


def _raise(e: AccessError):
    raise HTTPException(status_code=e.status, detail=e.detail) from e


async def _require_temporal() -> None:
    if not await temporal_client.ensure_connected():
        logger.warning("Temporal 미연결로 이용 신청 거부(503)")
        raise HTTPException(status_code=503, detail=TEMPORAL_DOWN)


async def _detail(session: AsyncSession, req) -> schemas.AccessRequestResponse:
    steps = (await service.list_steps(session, [req.id])).get(req.id, [])
    names = await service.dataset_names(session, [req.dataset_id])
    dept = (await service.departments(session, [req.requester])).get(req.requester)
    return service.request_response(req, steps, names, dept, await service.grant_of_request(session, req.id))


async def _can_view(session: AsyncSession, user: TokenUser, req) -> bool:
    from app.catalog.dataset_owner import is_dataset_owner

    if user.is_admin or req.requester == user.username:
        return True
    steps = (await service.list_steps(session, [req.id])).get(req.id, [])
    if any(user.username in service.step_candidates(s) for s in steps):
        return True
    return await is_dataset_owner(session, req.dataset_id, user.username)


# ---------------------------------------------------------------------------
# 정책 · 상태
# ---------------------------------------------------------------------------

@router.get("/datasets/status")
async def my_dataset_statuses(user: CurrentUser, ids: str = Query(..., description="데이터셋 id 쉼표 목록(최대 100)"),
                              session: AsyncSession = Depends(get_session)) -> dict[int, str]:
    try:
        id_list = [int(v) for v in ids.split(",") if v.strip()]
    except ValueError as e:
        raise HTTPException(status_code=422, detail="ids 는 숫자 쉼표 목록입니다.") from e
    if len(id_list) > 100:
        raise HTTPException(status_code=422, detail="한 번에 100건까지 조회할 수 있습니다.")
    return await service.my_statuses(session, user.username, id_list)


@router.get("/datasets/{dataset_id}/policy", response_model=schemas.AccessPolicyResponse)
async def dataset_policy(dataset_id: int, user: CurrentUser,
                         access_level: str = Query("READ"), columns: str | None = Query(None, description="컬럼 쉼표 목록"),
                         session: AsyncSession = Depends(get_session)):
    from app.catalog.dataset_owner import is_dataset_owner

    ds = await service.get_dataset(session, dataset_id)
    if ds is None:
        raise HTTPException(status_code=404, detail="데이터셋을 찾을 수 없습니다.")
    level = access_level.strip().upper()
    if service.level_rank(level) < 0:
        raise HTTPException(status_code=422, detail="알 수 없는 접근 수준입니다.")
    cols = [c.strip() for c in columns.split(",") if c.strip()] if columns else None
    policy = await load_policy(session)
    plan = await approvers.resolve_chain(session, ds, user.username, level, cols, policy)
    owner = await is_dataset_owner(session, ds.id, user.username)
    grant = await service.live_grant(session, ds.id, user.username)
    open_req = await service.open_request(session, ds.id, user.username)
    status = "OWNER" if owner else ("PENDING" if open_req else service.grant_state(grant))
    today = service._today()
    return schemas.AccessPolicyResponse(
        dataset_id=ds.id, my_status=status, is_owner=owner, sensitivity=plan.sensitivity,
        sensitivity_defaulted=policy.effective_sensitivity(ds.sensitivity) != (ds.sensitivity or "").upper(),
        pii_in_scope=plan.pii_in_scope, auto_approve=plan.auto_approve,
        chain=[schemas.ChainPreviewStep(step_order=i, role=s.role, role_label=approvers.ROLE_LABEL.get(s.role, s.role),
                                        candidates=s.candidates, substitute_for=s.substitute_for)
               for i, s in enumerate(plan.steps, start=1)],
        excluded_approvers=plan.excluded, max_valid_days=plan.max_valid_days,
        default_valid_from=today, default_valid_until=today + timedelta(days=min(DEFAULT_VALID_DAYS, plan.max_valid_days)),
        step_due_days=policy.step_due_days, fulfillment_required=policy.fulfillment_required,
        open_request=await _detail(session, open_req) if open_req else None,
        active_grant=service.grant_response(grant) if grant else None,
    )


# ---------------------------------------------------------------------------
# 신청
# ---------------------------------------------------------------------------

@router.post("/requests", response_model=schemas.AccessRequestResponse, status_code=201)
async def create_access_request(data: schemas.AccessRequestCreate, user: AccessRequester,
                                session: AsyncSession = Depends(get_session)):
    from app.audit.service import record

    if user.is_api_key:
        raise HTTPException(status_code=403, detail="API 키로는 이용 신청을 할 수 없습니다. 사용자 계정으로 신청하세요.")
    policy = await load_policy(session)
    try:
        req, plan = await service.create_request(session, user, data, policy)
    except AccessError as e:
        await session.rollback()
        _raise(e)

    if not plan.auto_approve:
        if not await temporal_client.ensure_connected():
            await session.rollback()
            raise HTTPException(status_code=503, detail=TEMPORAL_DOWN)
        req.workflow_id = f"access-{req.req_code}"
    # 워크플로우의 첫 액티비티가 신청을 읽으므로 커밋한 뒤 시작한다. 시작에 실패하면 신청을 지운다.
    await session.commit()
    if not plan.auto_approve:
        try:
            await temporal_client.get_client().start_workflow(
                AccessRequestWorkflow.run,
                AccessWorkflowInput(request_id=req.id, step_orders=list(range(1, len(plan.steps) + 1)),
                                    due_days=policy.step_due_days),
                id=req.workflow_id, task_queue=temporal_client.TASK_QUEUE)
        except (RPCError, WorkflowAlreadyStartedError) as e:
            logger.warning("이용 신청 워크플로우 시작 실패 — 신청을 지움: %s: %s", req.req_code, e)
            await session.delete(req)
            await session.commit()
            raise HTTPException(status_code=503, detail=TEMPORAL_DOWN) from e
    await record(None, user, "access", "ACCESS_REQUEST_SUBMIT", target=req.req_code,
                 summary=f"이용 신청 dataset_id={req.dataset_id} {req.access_level}",
                 detail={"dataset_id": req.dataset_id, "auto_approve": plan.auto_approve, "steps": len(plan.steps)})
    return await _detail(session, req)


@router.get("/requests", response_model=list[schemas.AccessRequestResponse])
async def list_access_requests(user: CurrentUser, mine: bool = Query(True), status: str | None = Query(None),
                               dataset_id: int | None = Query(None), session: AsyncSession = Depends(get_session)):
    """내 신청(기본). ``mine=false`` 는 관리자만 — 전체 신청."""
    if not mine and not user.is_admin:
        raise HTTPException(status_code=403, detail="전체 신청 목록은 관리자만 볼 수 있습니다.")
    reqs = await service.list_requests(session, requester=user.username if mine else None, dataset_id=dataset_id, status=status)
    by_req = await service.list_steps(session, [r.id for r in reqs])
    names = await service.dataset_names(session, [r.dataset_id for r in reqs])
    return [service.request_response(r, by_req.get(r.id, []), names) for r in reqs]


@router.get("/requests/{request_id}", response_model=schemas.AccessRequestResponse)
async def get_access_request(request_id: int, user: CurrentUser, session: AsyncSession = Depends(get_session)):
    req = await service.get_request(session, request_id)
    if req is None or not await _can_view(session, user, req):
        raise HTTPException(status_code=404, detail="이용 신청을 찾을 수 없습니다.")
    return await _detail(session, req)


@router.post("/requests/{request_id}/cancel", status_code=202)
async def cancel_access_request(request_id: int, user: CurrentUser, body: schemas.CancelRequest | None = None,
                                session: AsyncSession = Depends(get_session)):
    from app.audit.service import record

    req = await service.get_request(session, request_id)
    if req is None or not (user.is_admin or req.requester == user.username):
        raise HTTPException(status_code=404, detail="이용 신청을 찾을 수 없습니다.")
    if req.status not in schemas.OPEN_REQUEST_STATUSES:
        raise HTTPException(status_code=409, detail=f"결재가 끝난 신청은 취소할 수 없습니다 (현재={req.status}).")
    if not req.workflow_id:      # 워크플로우가 없는 신청(시작 전 실패 등)은 바로 취소
        req.status = schemas.RequestStatus.CANCELLED.value
        await session.commit()
    else:
        await _require_temporal()
        try:
            await temporal_client.get_client().get_workflow_handle(req.workflow_id).signal("cancel")
        except RPCError as e:
            if e.status == RPCStatusCode.NOT_FOUND:
                raise HTTPException(status_code=409, detail="이미 끝난 신청입니다. 새로고침해 상태를 확인하세요.") from e
            raise HTTPException(status_code=503, detail=TEMPORAL_DOWN) from e
    await record(None, user, "access", "ACCESS_REQUEST_CANCEL", target=req.req_code,
                 summary="이용 신청 취소", detail={"reason": body.reason if body else None})
    return {"accepted": True}


# ---------------------------------------------------------------------------
# 결재
# ---------------------------------------------------------------------------

@router.get("/grants", response_model=list[schemas.GrantResponse])
async def my_grants(user: CurrentUser, session: AsyncSession = Depends(get_session)):
    grants = await service.list_grants(session, grantee=user.username)
    names = await service.dataset_names(session, [g.dataset_id for g in grants])
    return [service.grant_response(g, names) for g in grants]


@router.get("/inbox", response_model=list[schemas.AccessRequestResponse])
async def my_access_inbox(user: CurrentUser, session: AsyncSession = Depends(get_session)):
    inbox = await service.list_inbox(session, user.username)
    names = await service.dataset_names(session, [r.dataset_id for r, _ in inbox])
    depts = await service.departments(session, [r.requester for r, _ in inbox])
    return [service.request_response(r, steps, names, depts.get(r.requester)) for r, steps in inbox]


@router.get("/inbox/count")
async def my_access_inbox_count(user: CurrentUser, session: AsyncSession = Depends(get_session)) -> dict[str, int]:
    return {"count": len(await service.list_inbox(session, user.username))}


@router.post("/requests/{request_id}/decision", status_code=202)
async def decide_access_request(request_id: int, body: schemas.DecisionRequest, user: CurrentUser,
                                session: AsyncSession = Depends(get_session)):
    """결정 — 지금 차례 단계의 후보 본인만. 신청자는 자기 신청을 결재할 수 없다."""
    from app.audit.service import record

    req = await service.get_request(session, request_id)
    if req is None:
        raise HTTPException(status_code=404, detail="이용 신청을 찾을 수 없습니다.")
    if req.status != schemas.RequestStatus.APPROVING.value or not req.workflow_id:
        raise HTTPException(status_code=409, detail=f"결재 진행 중인 신청만 결재할 수 있습니다 (현재={req.status}).")
    steps = (await service.list_steps(session, [req.id])).get(req.id, [])
    cur = service.current_step(steps)
    if cur is None:
        raise HTTPException(status_code=409, detail="결재 대기 중인 단계가 없습니다.")
    if user.username not in service.step_candidates(cur) or user.username == req.requester:
        raise HTTPException(status_code=403, detail="현재 결재 차례가 아닙니다.")
    if body.decision == schemas.DecisionInput.REJECTED and not (body.comment or "").strip():
        raise HTTPException(status_code=422, detail="반려할 때는 사유를 적어 주세요.")
    conditions = None
    if body.decision == schemas.DecisionInput.CONDITIONAL:
        try:
            conditions = service.check_conditions(req, body.conditions)
        except AccessError as e:
            _raise(e)

    await _require_temporal()
    try:
        await temporal_client.get_client().get_workflow_handle(req.workflow_id).signal(
            "submit_decision",
            AccessDecisionSignal(step_order=cur.step_order, decision=body.decision.value, comment=body.comment,
                                 decided_by=user.username,
                                 conditions_json=json.dumps(conditions) if conditions else None))
    except RPCError as e:
        if e.status == RPCStatusCode.NOT_FOUND:
            raise HTTPException(status_code=409, detail="결재를 받을 수 없는 상태입니다 — 이미 끝난 신청입니다.") from e
        raise HTTPException(status_code=503, detail=TEMPORAL_DOWN) from e
    await record(None, user, "access", "ACCESS_DECISION", target=req.req_code,
                 summary=f"{cur.step_order}단계 {body.decision.value}", detail={"conditions": conditions})
    return {"accepted": True, "step_order": cur.step_order}


# ---------------------------------------------------------------------------
# 1-b — 이행 · 회수 · 관리 목록 · 대장 · 정책 설정
# ---------------------------------------------------------------------------

async def _grant_or_404(session: AsyncSession, grant_id: int):
    g = await session.get(models.DatasetGrant, grant_id)
    if g is None:
        raise HTTPException(status_code=404, detail="이용 권한을 찾을 수 없습니다.")
    return g


@router.post("/grants/{grant_id}/fulfill", response_model=schemas.GrantResponse)
async def fulfill_grant(grant_id: int, body: schemas.FulfillRequest, user: CurrentUser,
                        session: AsyncSession = Depends(get_session)):
    """이행 완료 — 원천 시스템 권한을 준 뒤 표시. 소유자 · 관리자 · 이행 담당(access.fulfill)."""
    from app.audit.service import record

    g = await _grant_or_404(session, grant_id)
    if not await service.can_manage_grant(session, user, g, fulfill=True):
        raise HTTPException(status_code=403, detail="이 권한의 이행을 표시할 수 없습니다(소유자 · 관리자 · 이행 담당).")
    try:
        await service.fulfill_grant(session, g, user, body.note)
    except AccessError as e:
        _raise(e)
    await session.commit()
    await record(None, user, "access", "ACCESS_GRANT_FULFILL", target=f"grant:{g.id}",
                 summary=f"이행 완료 {g.grantee} dataset_id={g.dataset_id}", detail={"note": g.fulfillment_note})
    names = await service.dataset_names(session, [g.dataset_id])
    return service.grant_response(g, names)


@router.post("/grants/{grant_id}/revoke", response_model=schemas.GrantResponse)
async def revoke_grant(grant_id: int, body: schemas.RevokeRequest, user: CurrentUser,
                       session: AsyncSession = Depends(get_session)):
    """회수 — 소유자 · 관리자. 사유 필수. 원천 권한이 이미 부여됐으면 이행 담당에게 회수 요청이 간다."""
    from app.audit.service import record

    g = await _grant_or_404(session, grant_id)
    if not await service.can_manage_grant(session, user, g):
        raise HTTPException(status_code=403, detail="이 권한을 회수할 수 없습니다(데이터셋 소유자 · 관리자).")
    try:
        await service.revoke_grant(session, g, user, body.reason, await load_policy(session))
    except AccessError as e:
        _raise(e)
    await session.commit()
    await record(None, user, "access", "ACCESS_GRANT_REVOKE", target=f"grant:{g.id}",
                 summary=f"이용 권한 회수 {g.grantee} dataset_id={g.dataset_id}", detail={"reason": g.revoke_reason})
    names = await service.dataset_names(session, [g.dataset_id])
    return service.grant_response(g, names)


@router.post("/grants/{grant_id}/confirm-revoked", response_model=schemas.GrantResponse)
async def confirm_revoked(grant_id: int, user: CurrentUser, session: AsyncSession = Depends(get_session)):
    """원천 권한 회수 확인 — 만료 · 회수된 권한의 원천 시스템 권한을 거뒀다고 표시."""
    from app.audit.service import record

    g = await _grant_or_404(session, grant_id)
    if not await service.can_manage_grant(session, user, g, fulfill=True):
        raise HTTPException(status_code=403, detail="이 권한의 회수를 확인할 수 없습니다(소유자 · 관리자 · 이행 담당).")
    try:
        await service.confirm_source_revoked(session, g, user)
    except AccessError as e:
        _raise(e)
    await session.commit()
    await record(None, user, "access", "ACCESS_GRANT_REVOKE_CONFIRM", target=f"grant:{g.id}",
                 summary=f"원천 권한 회수 확인 {g.grantee} dataset_id={g.dataset_id}")
    names = await service.dataset_names(session, [g.dataset_id])
    return service.grant_response(g, names)


@router.get("/managed-grants", response_model=list[schemas.GrantResponse])
async def managed_grants(user: CurrentUser, view: str = Query("queue", pattern="^(queue|holders)$"),
                         dataset_id: int | None = Query(None), session: AsyncSession = Depends(get_session)):
    """내가 관리하는 권한 — queue: 이행 대기 · 원천 회수 확인 대기, holders: 이용 중 · 이행 대기."""
    grants = await service.managed_grants(session, user, view=view, dataset_id=dataset_id)
    names = await service.dataset_names(session, [g.dataset_id for g in grants])
    return [service.grant_response(g, names) for g in grants]


LEDGER_CSV_COLUMNS = ("id", "dataset_id", "dataset_name", "grantee", "access_level", "valid_from", "valid_until",
                      "status", "request_id", "fulfilled_by", "fulfilled_at", "fulfillment_note", "revoked_by",
                      "revoked_at", "revoke_reason", "revoke_confirmed_by", "revoke_confirmed_at")


@router.get("/ledger")
async def access_ledger(user: CurrentUser, dataset_id: int | None = Query(None), grantee: str | None = Query(None),
                        status: str | None = Query(None), expiring_days: int | None = Query(None, ge=0, le=365),
                        format: str = Query("json", pattern="^(json|csv)$"), session: AsyncSession = Depends(get_session)):
    """이용 권한 대장 — 관리자 · access.ledger. ``format=csv`` 는 내려받기(엑셀에서 한글이 깨지지 않게 BOM)."""
    import csv
    import io

    from fastapi.responses import Response

    from app.permissions.router import check_feature_granted

    if not (user.is_admin or await check_feature_granted(session, user, "access.ledger")):
        raise HTTPException(status_code=403, detail="기능 권한이 없습니다: access.ledger")
    grants = await service.ledger(session, dataset_id=dataset_id, grantee=grantee, status=status, expiring_days=expiring_days)
    names = await service.dataset_names(session, [g.dataset_id for g in grants])
    rows = [service.grant_response(g, names) for g in grants]
    if format == "json":
        return rows
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(LEDGER_CSV_COLUMNS)
    for r in rows:
        d = r.model_dump()
        w.writerow(["" if d.get(c) is None else d.get(c) for c in LEDGER_CSV_COLUMNS])
    return Response(content="﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="access-ledger.csv"'})


@router.get("/settings", response_model=schemas.AccessSettings)
async def get_access_settings(user: CurrentUser, session: AsyncSession = Depends(get_session)):
    """정책 설정 조회 — 관리자 · access.ledger(보기만)."""
    from app.permissions.router import check_feature_granted

    if not (user.is_admin or await check_feature_granted(session, user, "access.ledger")):
        raise HTTPException(status_code=403, detail="기능 권한이 없습니다: access.ledger")
    p = await load_policy(session)
    return schemas.AccessSettings(
        default_sensitivity=p.default_sensitivity, auto_approve_sensitivities=sorted(p.auto_approve_sensitivities),
        security_approvers=p.security_approvers, fulfillers=p.fulfillers, max_days=p.max_days,
        step_due_days=p.step_due_days, fulfillment_required=p.fulfillment_required,
        enforce=p.enforce, open_sensitivities=sorted(p.open_sensitivities))


@router.put("/settings", response_model=schemas.AccessSettings)
async def put_access_settings(body: schemas.AccessSettings, user: CurrentUser, session: AsyncSession = Depends(get_session)):
    """정책 설정 저장 — 관리자만. 저장한 뒤 들어오는 신청부터 적용된다(진행 중 신청의 결재선은 그대로)."""
    from app.access.policy import SENSITIVITIES
    from app.settings.service import update_config

    if not user.is_admin:
        raise HTTPException(status_code=403, detail="이용 신청 정책은 관리자만 바꿀 수 있습니다.")
    sens = body.default_sensitivity.strip().upper()
    auto = [s.strip().upper() for s in body.auto_approve_sensitivities]
    opened = [s.strip().upper() for s in body.open_sensitivities]
    bad = [s for s in [sens, *auto, *opened, *(k.upper() for k in body.max_days)] if s not in SENSITIVITIES]
    if bad:
        raise HTTPException(status_code=422, detail=f"알 수 없는 민감도입니다: {', '.join(sorted(set(bad)))}")
    if any(v < 1 or v > 3650 for v in body.max_days.values()):
        raise HTTPException(status_code=422, detail="최대 기간은 1~3650일입니다.")
    clean = lambda names: ",".join(dict.fromkeys(n.strip() for n in names if n and n.strip()))  # noqa: E731
    items = {
        "access_default_sensitivity": sens,
        "access_auto_approve_sensitivities": ",".join(dict.fromkeys(auto)),
        "access_security_approvers": clean(body.security_approvers),
        "access_fulfillers": clean(body.fulfillers),
        "access_max_days_by_sensitivity": ",".join(f"{k.upper()}:{v}" for k, v in body.max_days.items()),
        "access_step_due_days": str(body.step_due_days),
        "access_fulfillment_required": str(body.fulfillment_required).lower(),
        "access_request_enforce": body.enforce,
        "access_open_sensitivities": ",".join(dict.fromkeys(opened)),
    }
    await update_config(session, "access", items, actor=user)
    return await get_access_settings(user, session)
