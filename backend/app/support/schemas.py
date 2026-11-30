# SPDX-License-Identifier: Apache-2.0
"""데이터 제공 요청 API 스키마(TODO-UI-007)."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.html_sanitize import RequiredRichHtml, RichHtml

RequestType = Literal["NEW", "ADD_FIELDS", "REFRESH"]
RequestPurpose = Literal["ANALYSIS", "ML", "INTEGRATION", "OTHER"]
RequestStatus = Literal["SUBMITTED", "IN_REVIEW", "IN_PROGRESS", "DONE", "REJECTED", "CANCELLED"]
HandlerStatus = Literal["IN_REVIEW", "IN_PROGRESS", "DONE", "REJECTED"]
OPEN_STATUSES = ("SUBMITTED", "IN_REVIEW", "IN_PROGRESS")
CLOSED_STATUSES = ("DONE", "REJECTED")


def _strip_or_none(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


class RequestCreate(BaseModel):
    req_type: RequestType
    title: str = Field(..., min_length=1, max_length=300, description="요청 데이터명")
    content: RequiredRichHtml
    purpose: RequestPurpose
    owner_dept: str | None = Field(None, max_length=200, description="알면 적는 소유 부서")
    period_from: date | None = None
    period_to: date | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("요청 데이터명을 입력해 주세요.")
        return v

    @field_validator("owner_dept")
    @classmethod
    def _dept(cls, v: str | None) -> str | None:
        return _strip_or_none(v)

    @model_validator(mode="after")
    def _period(self):
        if self.period_from and self.period_to and self.period_to < self.period_from:
            raise ValueError("희망 이용 기간의 끝이 시작보다 앞입니다.")
        return self


class RequestItem(BaseModel):
    """목록 한 줄."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    req_code: str | None = None
    req_type: str
    title: str
    status: str
    owner_dept: str | None = None
    requester: str
    requester_name: str | None = None
    requester_dept: str | None = None
    assignee: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    closed_at: datetime | None = None


class RequestPage(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[RequestItem]


class RequestEventItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    actor: str
    actor_name: str | None = None
    from_status: str | None = None
    to_status: str | None = None
    body: str | None = None
    created_at: datetime | None = None


class RequestDetail(RequestItem):
    content: str
    purpose: str
    period_from: date | None = None
    period_to: date | None = None
    result_dataset_id: int | None = None
    result_dataset_name: str | None = None
    events: list[RequestEventItem] = Field(default_factory=list)
    # 내 권한
    is_requester: bool = False
    can_handle: bool = False
    can_assign: bool = False
    can_comment: bool = False
    can_cancel: bool = False
    can_reopen: bool = False
    reopen_until: datetime | None = None


class CommentCreate(BaseModel):
    body: RequiredRichHtml


class StatusChange(BaseModel):
    status: HandlerStatus
    body: RichHtml | None = None
    result_dataset_id: int | None = None


class AssignChange(BaseModel):
    assignee: str | None = Field(None, max_length=100, description="사용자 아이디 — 비우면 지정 해제")

    @field_validator("assignee")
    @classmethod
    def _a(cls, v: str | None) -> str | None:
        return _strip_or_none(v)


class ReopenRequest(BaseModel):
    body: RequiredRichHtml


class SupportAbilities(BaseModel):
    manage: bool = False
