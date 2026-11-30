# SPDX-License-Identifier: Apache-2.0
"""이용자 평가(별점 · 사용 사례) API — TODO-096 남은 일 5, 가이드라인 §3 권고.

- 조회: 누구나(데이터셋 상세를 볼 수 있으면) — 요약 · 내 평가 · 목록.
- 남기기 · 고치기: 로그인한 사람 계정(API 키 제외)이 데이터셋마다 하나. 기능 권한은 댓글과 같은 ``comments.write``
  (이용자 의견 쓰기 — 역할에서 막으면 평가도 막힌다).
- 삭제: 쓴 사람 또는 관리자.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.service import dataset_exists
from app.comments.service import author_name_for
from app.core.auth import CurrentUser, OptionalUser, assert_owner_or_admin
from app.core.database import get_session
from app.permissions.router import require_feature
from app.ratings import service
from app.ratings.schemas import RatingList, RatingResponse, RatingUpsert

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/catalog/datasets", tags=["ratings"])


async def _require_dataset(session: AsyncSession, dataset_id: int) -> None:
    if not await dataset_exists(session, dataset_id):
        raise HTTPException(status_code=404, detail="데이터셋을 찾을 수 없습니다.")


@router.get("/{dataset_id}/ratings", response_model=RatingList)
async def list_ratings(
    dataset_id: int,
    user: OptionalUser,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    """데이터셋 이용자 평가 — 평균 · 건수 · 점수별 건수, 내 평가, 최근 순 목록."""
    await _require_dataset(session, dataset_id)
    return await service.list_ratings(session, dataset_id, user.username if user else None, page, page_size)


@router.put("/{dataset_id}/ratings/me", response_model=RatingResponse,
            dependencies=[Depends(require_feature("comments.write"))])
async def upsert_my_rating(
    dataset_id: int, req: RatingUpsert, current: CurrentUser, session: AsyncSession = Depends(get_session),
):
    """내 평가 남기기 · 고치기(데이터셋마다 하나)."""
    if current.is_api_key:
        raise HTTPException(status_code=403, detail="이용자 평가는 사람 계정으로만 남길 수 있습니다.")
    await _require_dataset(session, dataset_id)
    row = await service.upsert_rating(session, dataset_id, current.username, author_name_for(current), req)
    await session.commit()
    return RatingResponse.model_validate(row)


@router.delete("/{dataset_id}/ratings/{rating_id}")
async def delete_rating(
    dataset_id: int, rating_id: int, current: CurrentUser, session: AsyncSession = Depends(get_session),
):
    """평가 삭제 — 쓴 사람 또는 관리자."""
    row = await service.get_rating(session, dataset_id, rating_id)
    if row is None:
        raise HTTPException(status_code=404, detail="평가를 찾을 수 없습니다.")
    assert_owner_or_admin(current, row.username, "평가")
    await service.delete_rating(session, row)
    await session.commit()
    return {"status": "ok"}
