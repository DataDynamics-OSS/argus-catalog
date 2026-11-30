# SPDX-License-Identifier: Apache-2.0
"""이용자 평가 API 스키마."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 사용 사례 길이 상한 — 짧은 사례 소개용(긴 의견은 댓글로)
USAGE_CASE_MAX = 1000


class RatingUpsert(BaseModel):
    """내 평가 남기기 · 고치기."""
    rating: int = Field(..., ge=1, le=5, description="별점 1~5")
    usage_case: str | None = Field(None, max_length=USAGE_CASE_MAX, description="사용 사례(선택)")

    @field_validator("usage_case")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None


class RatingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dataset_id: int
    username: str
    author_name: str | None = None
    rating: int
    usage_case: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RatingSummary(BaseModel):
    """평균 · 건수 · 점수별 건수(1~5)."""
    average: float | None = None
    count: int = 0
    histogram: dict[int, int] = Field(default_factory=dict)


class RatingList(RatingSummary):
    """데이터셋 평가 목록 — 요약 + 내 평가 + 최근 순 목록(쪽 단위)."""
    mine: RatingResponse | None = None
    items: list[RatingResponse] = Field(default_factory=list)
    page: int = 1
    page_size: int = 20
