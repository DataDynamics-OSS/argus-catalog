# SPDX-License-Identifier: Apache-2.0
"""Temporal ``AccessRequestWorkflow`` — 이용 신청 결재(설계 §9).

흐름:
    단계마다 access_open_step(결재 중 · 기한 · 후보 알림) → ``submit_decision`` Signal 대기(단계 기한)
      - REJECTED → access_finish(REJECTED)
      - 기한 초과 → 그 단계 TIMEOUT 기록, access_finish(REJECTED, "기한 초과")
      - APPROVED · CONDITIONAL → 다음 단계
    모두 승인 → access_finish(APPROVED) — 권한 행 생성 뒤 워크플로우는 끝난다(만료는 일 배치, 1-b).
    ``cancel`` Signal 은 승인 전 어느 때나.

워크플로우는 결정적이어야 하므로 DB · 알림은 모두 액티비티에서 한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from app.access.activities import access_finish, access_open_step, access_record_decision


@dataclass
class AccessWorkflowInput:
    request_id: int
    step_orders: list[int]
    due_days: int = 7


@dataclass
class AccessDecisionSignal:
    step_order: int
    decision: str                      # APPROVED / CONDITIONAL / REJECTED
    comment: str | None = None
    decided_by: str | None = None
    conditions_json: str | None = None


_OPTS = dict(start_to_close_timeout=timedelta(minutes=5), retry_policy=RetryPolicy(maximum_attempts=5))


@workflow.defn(name="AccessRequestWorkflow")
class AccessRequestWorkflow:
    def __init__(self) -> None:
        self._pending: dict[int, AccessDecisionSignal] = {}
        self._cancelled = False

    @workflow.signal(name="submit_decision")
    def submit_decision(self, signal: AccessDecisionSignal) -> None:
        self._pending[signal.step_order] = signal

    @workflow.signal(name="cancel")
    def cancel(self) -> None:
        self._cancelled = True

    @workflow.run
    async def run(self, input: AccessWorkflowInput) -> str:
        """Returns: APPROVED / REJECTED / TIMEOUT / CANCELLED"""
        for order in input.step_orders:
            if self._cancelled:
                return await self._finish(input, "CANCELLED")
            await workflow.execute_activity(access_open_step, args=[input.request_id, order, input.due_days], **_OPTS)
            try:
                await workflow.wait_condition(lambda: order in self._pending or self._cancelled,
                                              timeout=timedelta(days=input.due_days))
            except TimeoutError:
                await workflow.execute_activity(
                    access_record_decision, args=[input.request_id, order, "TIMEOUT", "처리 기한 초과", None, None], **_OPTS)
                await self._finish(input, "REJECTED", "결재 기한 초과")
                return "TIMEOUT"
            if self._cancelled:
                return await self._finish(input, "CANCELLED")
            sig = self._pending.pop(order)
            await workflow.execute_activity(
                access_record_decision,
                args=[input.request_id, order, sig.decision, sig.comment, sig.decided_by, sig.conditions_json], **_OPTS)
            if sig.decision == "REJECTED":
                return await self._finish(input, "REJECTED", sig.comment)
        if self._cancelled:
            return await self._finish(input, "CANCELLED")
        return await self._finish(input, "APPROVED")

    async def _finish(self, input: AccessWorkflowInput, outcome: str, reason: str | None = None) -> str:
        await workflow.execute_activity(access_finish, args=[input.request_id, outcome, reason], **_OPTS)
        return outcome
