# SPDX-License-Identifier: Apache-2.0
"""이용 신청 워크플로우 액티비티 — DB 작업 · 알림. 이름은 변경 관리 액티비티와 겹치지 않게 ``access_`` 로 시작한다.

신청이 지워졌으면(데이터셋 삭제 연쇄) 오류 없이 건너뛴다(변경 관리 ``_log_missing_cr`` 와 같은 방침).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from temporalio import activity

from app.access import approvers, models, schemas, service
from app.access.policy import load_policy
from app.core.database import async_session as async_session_factory

logger = logging.getLogger(__name__)


def _missing(name: str, request_id: int) -> None:
    logger.warning("%s: 이용 신청이 없음(삭제됨) — 건너뜀 request_id=%s", name, request_id)


async def _step(session, request_id: int, step_order: int) -> models.AccessApprovalStep | None:
    return (await session.execute(
        select(models.AccessApprovalStep).where(
            models.AccessApprovalStep.request_id == request_id, models.AccessApprovalStep.step_order == step_order)
    )).scalar_one_or_none()


@activity.defn(name="access_open_step")
async def access_open_step(request_id: int, step_order: int, due_days: int) -> None:
    """단계 시작 — 신청을 결재 중으로, 단계 기한을 정하고 후보에게 알린다."""
    async with async_session_factory() as session:
        req = await session.get(models.AccessRequest, request_id)
        step = await _step(session, request_id, step_order)
        if req is None or step is None:
            _missing("access_open_step", request_id)
            return
        if req.status == schemas.RequestStatus.SUBMITTED.value:
            req.status = schemas.RequestStatus.APPROVING.value
        step.due_at = datetime.now(timezone.utc) + timedelta(days=due_days)
        names = await service.dataset_names(session, [req.dataset_id])
        await service.notify(
            session, service.step_candidates(step),
            f"[{req.req_code}] {names.get(req.dataset_id, '데이터셋')} 이용 신청 결재 차례입니다 "
            f"({approvers.ROLE_LABEL.get(step.role, step.role)}, 신청자 {req.requester})",
            service.APPROVER_LINK, req.id)
        await session.commit()


@activity.defn(name="access_record_decision")
async def access_record_decision(request_id: int, step_order: int, decision: str, comment: str | None,
                                 decided_by: str | None, conditions_json: str | None) -> None:
    """단계 결정 기록 — 조건부 승인이면 신청의 기간 · 수준을 줄이고 신청자에게 알린다."""
    async with async_session_factory() as session:
        req = await session.get(models.AccessRequest, request_id)
        step = await _step(session, request_id, step_order)
        if req is None or step is None:
            _missing("access_record_decision", request_id)
            return
        step.decision = decision
        step.decided_by = decided_by
        step.comment = comment
        step.decided_at = datetime.now(timezone.utc)
        if decision == schemas.StepDecision.CONDITIONAL.value and conditions_json:
            cond = json.loads(conditions_json)
            step.conditions = conditions_json
            service.apply_conditions(req, cond)
            await service.notify(session, [req.requester],
                                 f"[{req.req_code}] 조건부 승인 — 기간 · 수준이 조정되었습니다", service.requester_link(req), req.id)
        await session.commit()
        logger.info("이용 신청 결정: %s step=%s decision=%s by=%s", req.req_code, step_order, decision, decided_by)


@activity.defn(name="access_finish")
async def access_finish(request_id: int, outcome: str, reason: str | None = None) -> None:
    """마무리 — APPROVED(권한 행 생성) · REJECTED · CANCELLED. 남은 PENDING 단계는 그대로 둔다(이력)."""
    from app.audit.service import record

    async with async_session_factory() as session:
        req = await session.get(models.AccessRequest, request_id)
        if req is None:
            _missing("access_finish", request_id)
            return
        if req.status not in schemas.OPEN_REQUEST_STATUSES:
            logger.info("이용 신청 이미 끝남: %s status=%s outcome=%s", req.req_code, req.status, outcome)
            return
        if outcome == schemas.RequestStatus.APPROVED.value:
            await service.approve_request(session, req, await load_policy(session))
        else:
            req.status = outcome
            req.decided_at = datetime.now(timezone.utc)
            text = {"REJECTED": "반려되었습니다", "CANCELLED": "취소되었습니다"}.get(outcome, outcome)
            await service.notify(session, [req.requester], f"[{req.req_code}] 이용 신청이 {text}" + (f" — {reason}" if reason else ""),
                                 service.requester_link(req), req.id)
        await session.commit()
        await record(None, req.requester if outcome == "CANCELLED" else "system", "access", "ACCESS_DECISION",
                     target=req.req_code, summary=f"이용 신청 {outcome}", detail={"dataset_id": req.dataset_id, "reason": reason})
        logger.info("이용 신청 종료: %s outcome=%s", req.req_code, outcome)
