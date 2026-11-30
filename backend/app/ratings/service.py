# SPDX-License-Identifier: Apache-2.0
"""이용자 평가(별점 · 사용 사례) 서비스 — TODO-096 남은 일 5."""

import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ratings.models import DatasetRating
from app.ratings.schemas import RatingList, RatingResponse, RatingSummary, RatingUpsert

logger = logging.getLogger(__name__)


async def summary(session: AsyncSession, dataset_id: int) -> RatingSummary:
    """평균(소수 첫째 자리) · 건수 · 점수별 건수. 평가가 없으면 평균 None."""
    rows = (await session.execute(
        select(DatasetRating.rating, func.count())
        .where(DatasetRating.dataset_id == dataset_id)
        .group_by(DatasetRating.rating)
    )).all()
    hist = {i: 0 for i in range(1, 6)}
    for score, n in rows:
        if score in hist:
            hist[score] = n
    count = sum(hist.values())
    avg = round(sum(k * v for k, v in hist.items()) / count, 1) if count else None
    return RatingSummary(average=avg, count=count, histogram=hist)


async def list_ratings(
    session: AsyncSession, dataset_id: int, username: str | None, page: int = 1, page_size: int = 20,
) -> RatingList:
    """요약 + 내 평가(로그인했을 때) + 최근 고친 순 목록."""
    s = await summary(session, dataset_id)
    rows = (await session.execute(
        select(DatasetRating).where(DatasetRating.dataset_id == dataset_id)
        .order_by(DatasetRating.updated_at.desc(), DatasetRating.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()
    mine = None
    if username:
        row = (await session.execute(
            select(DatasetRating).where(DatasetRating.dataset_id == dataset_id, DatasetRating.username == username)
        )).scalars().first()
        mine = RatingResponse.model_validate(row) if row else None
    return RatingList(**s.model_dump(), mine=mine, items=[RatingResponse.model_validate(r) for r in rows],
                      page=page, page_size=page_size)


async def upsert_rating(
    session: AsyncSession, dataset_id: int, username: str, author_name: str, req: RatingUpsert,
) -> DatasetRating:
    """내 평가를 남기거나 고친다 — 데이터셋마다 사용자 한 명에 하나."""
    row = (await session.execute(
        select(DatasetRating).where(DatasetRating.dataset_id == dataset_id, DatasetRating.username == username)
    )).scalars().first()
    if row is None:
        row = DatasetRating(dataset_id=dataset_id, username=username)
        session.add(row)
    row.author_name = author_name
    row.rating = req.rating
    row.usage_case = req.usage_case
    await session.flush()
    await session.refresh(row)
    logger.info("이용자 평가 저장: dataset_id=%d user=%s rating=%d", dataset_id, username, req.rating)
    return row


async def get_rating(session: AsyncSession, dataset_id: int, rating_id: int) -> DatasetRating | None:
    row = await session.get(DatasetRating, rating_id)
    return row if row is not None and row.dataset_id == dataset_id else None


async def delete_rating(session: AsyncSession, row: DatasetRating) -> None:
    await session.delete(row)
    await session.flush()
    logger.info("이용자 평가 삭제: dataset_id=%d id=%d user=%s", row.dataset_id, row.id, row.username)
