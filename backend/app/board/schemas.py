# SPDX-License-Identifier: Apache-2.0
"""정보공유 API 스키마 — 공지사항 · 활용 사례 · 자주 묻는 질문(TODO-UI-004)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.html_sanitize import RequiredRichHtml, RichHtml

NoticeCategory = Literal["NOTICE", "INFO", "NEW", "API", "MAINT"]
NoticeStatus = Literal["DRAFT", "PUBLISHED"]
UseCaseType = Literal["SERVICE", "REPORT", "MODEL", "ETC"]
UseCaseStatus = Literal["PUBLISHED", "HIDDEN"]
AssetKind = Literal["dataset", "api", "mlflow", "oci", "agent", "mcp"]


def _strip_or_none(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


# ---------------------------------------------------------------- 공지사항

class NoticeUpsert(BaseModel):
    """공지 작성 · 수정."""
    category: NoticeCategory = "NOTICE"
    title: str = Field(..., min_length=1, max_length=300)
    content: RequiredRichHtml
    pinned: bool = False
    important: bool = Field(False, description="게시할 때 활성 사용자 전원에게 알림(한 번만)")
    department: str | None = Field(None, max_length=200)
    status: NoticeStatus = "PUBLISHED"
    maint_start: datetime | None = None
    maint_end: datetime | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("제목을 입력해 주세요.")
        return v

    @field_validator("department")
    @classmethod
    def _dept(cls, v: str | None) -> str | None:
        return _strip_or_none(v)

    @model_validator(mode="after")
    def _maint(self):
        if self.category != "MAINT":
            self.maint_start = self.maint_end = None
        elif self.maint_start and self.maint_end and self.maint_end <= self.maint_start:
            raise ValueError("점검 종료 시각은 시작 시각보다 뒤여야 합니다.")
        return self


class NoticeItem(BaseModel):
    """목록 한 줄 — 본문 없이."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    title: str
    pinned: bool
    important: bool
    department: str | None = None
    status: str
    maint_start: datetime | None = None
    maint_end: datetime | None = None
    view_count: int = 0
    published_at: datetime | None = None
    author: str
    author_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class NoticeNeighbor(BaseModel):
    id: int
    title: str


class NoticeDetail(NoticeItem):
    content: str
    updated_by: str | None = None
    notified_at: datetime | None = None
    prev: NoticeNeighbor | None = Field(None, description="이전 글(더 오래된 글)")
    next: NoticeNeighbor | None = Field(None, description="다음 글(더 새 글)")


class NoticePage(BaseModel):
    pinned: list[NoticeItem] = Field(default_factory=list, description="상단 고정 공지(쪽과 무관하게 맨 위)")
    items: list[NoticeItem] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 10
    counts: dict[str, int] = Field(default_factory=dict, description="구분별 게시 건수")
    status_counts: dict[str, int] = Field(default_factory=dict, description="상태(게시 · 초안)별 건수 — 볼 수 있는 글만")


# ---------------------------------------------------------------- 활용 사례

class UseCaseAssetIn(BaseModel):
    kind: AssetKind
    ref: str = Field(..., min_length=1, max_length=300)
    label: str | None = Field(None, max_length=300)


class UseCaseAssetOut(UseCaseAssetIn):
    model_config = ConfigDict(from_attributes=True)

    exists: bool = Field(True, description="가리키는 자산이 아직 있는지(데이터셋만 확인)")


class UseCaseUpsert(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    summary: str | None = Field(None, max_length=500)
    content: RichHtml | None = None
    case_type: UseCaseType = "SERVICE"
    category_id: int | None = None
    team: str | None = Field(None, max_length=200)
    link_url: str | None = Field(None, max_length=1000)
    assets: list[UseCaseAssetIn] = Field(default_factory=list, max_length=30)

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("제목을 입력해 주세요.")
        return v

    @field_validator("summary", "team")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return _strip_or_none(v)

    @field_validator("link_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        v = _strip_or_none(v)
        if v and not v.lower().startswith(("http://", "https://")):
            raise ValueError("서비스 주소는 http:// 또는 https:// 로 시작해야 합니다.")
        return v


class UseCaseStatusUpdate(BaseModel):
    status: UseCaseStatus


class UseCaseCategory(BaseModel):
    id: int
    name: str
    path: str = Field(..., description="분류 체계 이름을 뺀 경로(상위 › 하위)")


class UseCaseItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    summary: str | None = None
    case_type: str
    category: UseCaseCategory | None = None
    team: str | None = None
    link_url: str | None = None
    status: str
    view_count: int = 0
    author: str
    author_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    assets: list[UseCaseAssetOut] = Field(default_factory=list)


class UseCaseDetail(UseCaseItem):
    content: str | None = None


class UseCaseFacet(BaseModel):
    id: int
    name: str
    count: int


class UseCasePage(BaseModel):
    items: list[UseCaseItem] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 8
    type_counts: dict[str, int] = Field(default_factory=dict, description="유형별 게시 건수")
    categories: list[UseCaseFacet] = Field(default_factory=list, description="업무 분야(상위 분류)와 건수(하위 분류 포함)")
    taxonomy: str | None = Field(None, description="업무 분야로 쓰는 분류 체계 이름")
    status_counts: dict[str, int] = Field(default_factory=dict, description="상태(게시 · 숨김)별 건수 — 볼 수 있는 사례만")


# ---------------------------------------------------------------- 자주 묻는 질문

class FaqUpsert(BaseModel):
    category: str = Field(..., min_length=1, max_length=100)
    question: str = Field(..., min_length=1, max_length=500)
    answer: RequiredRichHtml
    sort_order: int = 0
    published: bool = True

    @field_validator("category", "question")
    @classmethod
    def _required(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("값을 입력해 주세요.")
        return v


class FaqItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    question: str
    answer: str
    sort_order: int = 0
    published: bool = True
    author: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class FaqList(BaseModel):
    items: list[FaqItem] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict, description="분야별 건수(검색 전)")


class BoardAbilities(BaseModel):
    """화면이 버튼을 보일지 정하는 내 권한."""
    notices_write: bool = False
    faq_write: bool = False
    usecases_write: bool = False
    usecases_manage: bool = False


# ---------------------------------------------------------------- 관리 콘솔 › 포털 운영(TODO-UI-024 2단계) — 여러 건 처리 · FAQ 순서

NoticeBulkAction = Literal["publish", "draft", "pin", "unpin", "delete"]
UseCaseBulkAction = Literal["publish", "hide", "delete"]
FaqBulkAction = Literal["publish", "unpublish", "delete"]


class NoticeBulk(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)
    action: NoticeBulkAction


class UseCaseBulk(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)
    action: UseCaseBulkAction


class FaqBulk(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)
    action: FaqBulkAction


class FaqOrder(BaseModel):
    """포털에 보일 순서대로 늘어놓은 질문 id — 1, 2, 3 … 으로 순서를 다시 매긴다."""
    ids: list[int] = Field(..., min_length=1, max_length=1000)

    @field_validator("ids")
    @classmethod
    def _unique(cls, v: list[int]) -> list[int]:
        if len(set(v)) != len(v):
            raise ValueError("같은 질문이 두 번 들어 있습니다.")
        return v


class BulkResult(BaseModel):
    done: int = Field(0, description="처리한 건수")
    missing: list[int] = Field(default_factory=list, description="없어서 건너뛴 id")
    notified: int = Field(0, description="이번에 게시해 전 사용자 알림을 보낸 중요 공지 수")

