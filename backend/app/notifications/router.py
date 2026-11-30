# SPDX-License-Identifier: Apache-2.0
"""내 알림 API — 로그인한 사용자 본인에게 온 알림만(알림 메뉴 권한과 무관, TODO-159 · TODO-081)."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.database import get_session
from app.notifications import service
from app.notifications.schemas import MarkedRead, UserNotificationPage, UserNotificationResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("/me", response_model=UserNotificationPage)
async def my_notifications(
    current: CurrentUser,
    unread_only: bool = Query(False, description="읽지 않은 것만"),
    limit: int = Query(30, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    """내 알림 — 최근 순 ``limit`` 건과 읽지 않은 수."""
    items = await service.list_notifications(session, current.username, unread_only=unread_only, limit=limit)
    return UserNotificationPage(items=[UserNotificationResponse.model_validate(i) for i in items],
                                unread=await service.unread_count(session, current.username))


@router.post("/me/{notification_id}/read", response_model=MarkedRead)
async def mark_one_read(current: CurrentUser, notification_id: int, session: AsyncSession = Depends(get_session)):
    """알림 하나를 읽음으로. 본인 알림이 아니거나 없으면 404(이미 읽었으면 0건)."""
    from app.notifications.models import UserNotification

    row = await session.get(UserNotification, notification_id)
    if row is None or row.recipient != current.username:
        raise HTTPException(status_code=404, detail="알림을 찾을 수 없습니다.")
    updated = await service.mark_read(session, current.username, [notification_id])
    await session.commit()
    return MarkedRead(updated=updated, unread=await service.unread_count(session, current.username))


@router.post("/me/read-all", response_model=MarkedRead)
async def mark_all_read(current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """내 알림을 모두 읽음으로."""
    updated = await service.mark_read(session, current.username)
    await session.commit()
    logger.info("내 알림 모두 읽음: user=%s %d건", current.username, updated)
    return MarkedRead(updated=updated, unread=0)
