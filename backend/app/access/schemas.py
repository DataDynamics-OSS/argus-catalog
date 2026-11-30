# SPDX-License-Identifier: Apache-2.0
"""이용 신청 API 스키마."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, Field, field_validator

from app.access.policy import ACCESS_LEVELS, USAGES


class RequestStatus(str, Enum):
    SUBMITTED = "SUBMITTED"
    APPROVING = "APPROVING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class StepDecision(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    CONDITIONAL = "CONDITIONAL"
    REJECTED = "REJECTED"
    TIMEOUT = "TIMEOUT"


class GrantStatus(str, Enum):
    PENDING_FULFILLMENT = "PENDING_FULFILLMENT"
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"


class DecisionInput(str, Enum):
    APPROVED = "APPROVED"
    CONDITIONAL = "CONDITIONAL"
    REJECTED = "REJECTED"


OPEN_REQUEST_STATUSES = frozenset({RequestStatus.SUBMITTED.value, RequestStatus.APPROVING.value})
LIVE_GRANT_STATUSES = frozenset({GrantStatus.PENDING_FULFILLMENT.value, GrantStatus.ACTIVE.value})


class AccessRequestCreate(BaseModel):
    dataset_id: int
    access_level: str = "READ"
    purpose: str = Field(min_length=10, max_length=4000)
    usage: str
    valid_from: date | None = None          # 없으면 오늘
    valid_until: date | None = None         # 없으면 시작일 + 90일(상한 안)
    columns: list[str] | None = None        # None = 전체
    consumer_system: str | None = Field(default=None, max_length=200)
    renew_of_grant_id: int | None = None

    @field_validator("access_level")
    @classmethod
    def _level(cls, v: str) -> str:
        v = v.strip().upper()
        if v not in ACCESS_LEVELS:
            raise ValueError(f"접근 수준은 {', '.join(ACCESS_LEVELS)} 중 하나입니다.")
        return v

    @field_validator("usage")
    @classmethod
    def _usage(cls, v: str) -> str:
        v = v.strip().upper()
        if v not in USAGES:
            raise ValueError(f"사용 방식은 {', '.join(USAGES)} 중 하나입니다.")
        return v

    @field_validator("purpose")
    @classmethod
    def _purpose(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 10:
            raise ValueError("이용 목적은 10자 이상 적어 주세요.")
        return v

    @field_validator("columns")
    @classmethod
    def _columns(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        cols = [c.strip() for c in v if c and c.strip()]
        if not cols:
            raise ValueError("컬럼 범위를 고르려면 컬럼을 하나 이상 지정하세요(전체면 비워 두세요).")
        return list(dict.fromkeys(cols))


class Conditions(BaseModel):
    """조건부 승인 — 기간을 줄이거나 수준을 낮춘다(늘리거나 높일 수 없다)."""
    valid_until: date | None = None
    access_level: str | None = None


class DecisionRequest(BaseModel):
    decision: DecisionInput
    comment: str | None = Field(default=None, max_length=4000)
    conditions: Conditions | None = None


class CancelRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class StepResponse(BaseModel):
    step_order: int
    role: str
    role_label: str
    candidates: list[str]
    decision: str
    decided_by: str | None = None
    comment: str | None = None
    conditions: dict | None = None
    due_at: datetime | None = None
    decided_at: datetime | None = None


class GrantResponse(BaseModel):
    id: int
    dataset_id: int
    dataset_name: str | None = None
    grantee: str
    access_level: str
    columns: list[str] | None = None
    valid_from: date
    valid_until: date
    status: str
    request_id: int | None = None
    fulfilled_by: str | None = None
    fulfilled_at: datetime | None = None
    fulfillment_note: str | None = None
    created_at: datetime | None = None
    revoked_by: str | None = None
    revoked_at: datetime | None = None
    revoke_reason: str | None = None
    revoke_confirmed_by: str | None = None
    revoke_confirmed_at: datetime | None = None


class FulfillRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class RevokeRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class AccessSettings(BaseModel):
    """정책 설정(관리자) — 설정 category ``access``."""
    default_sensitivity: str = "INTERNAL"
    auto_approve_sensitivities: list[str] = ["PUBLIC"]
    security_approvers: list[str] = []
    fulfillers: list[str] = []
    max_days: dict[str, int] = {}
    step_due_days: int = Field(default=7, ge=1, le=90)
    fulfillment_required: bool = True
    enforce: str = Field(default="off", pattern="^(off|audit|on)$")   # 1-c 카탈로그 안 실데이터 통제
    open_sensitivities: list[str] = ["PUBLIC", "INTERNAL"]               # 신청 없이 열람할 민감도


class AccessRequestResponse(BaseModel):
    id: int
    req_code: str
    dataset_id: int
    dataset_name: str | None = None
    requester: str
    requester_department: str | None = None
    access_level: str
    columns: list[str] | None = None
    purpose: str
    usage: str
    consumer_system: str | None = None
    valid_from: date
    valid_until: date
    status: str
    renew_of_grant_id: int | None = None
    sensitivity_snapshot: str | None = None
    excluded_approvers: list[dict] = []
    decided_at: datetime | None = None
    created_at: datetime | None = None
    steps: list[StepResponse] = []
    current_step: int | None = None
    grant: GrantResponse | None = None


class ChainPreviewStep(BaseModel):
    step_order: int
    role: str
    role_label: str
    candidates: list[str]
    substitute_for: str | None = None


class AccessPolicyResponse(BaseModel):
    """신청 화면용 — 내 상태, 예상 결재선, 기간 상한."""
    dataset_id: int
    my_status: str                          # NONE / PENDING / ACTIVE / EXPIRING / OWNER
    is_owner: bool
    sensitivity: str
    sensitivity_defaulted: bool
    pii_in_scope: bool
    auto_approve: bool
    chain: list[ChainPreviewStep]
    excluded_approvers: list[dict]
    max_valid_days: int
    default_valid_from: date
    default_valid_until: date
    step_due_days: int
    fulfillment_required: bool
    open_request: AccessRequestResponse | None = None
    active_grant: GrantResponse | None = None
