# SPDX-License-Identifier: Apache-2.0
"""데이터 제공 요청 API(TODO-UI-007, design/user-portal/requests.md).

- 쓰기 · 의견 · 취소 · 재검토 요청: 로그인한 사람 계정(신청자).
- 처리(상태 · 답변): 지정된 담당, 요청 관리자(``requests.manage`` — 명시 허용형, 미설정이면 관리자만).
- 보기: 신청자 · 담당 · 요청 관리자만.
- 오류 신고 · 개선 요청은 데이터셋 댓글 신고(``/comments/reports``, TODO-096 4단계)를 쓴다.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.comments.service import author_name_for
from app.core.auth import CurrentUser
from app.core.database import get_session
from app.permissions.router import check_feature_granted
from app.support import service
from app.support.models import DataRequest
from app.support.schemas import (
    AssignChange,
    CommentCreate,
    ReopenRequest,
    RequestCreate,
    RequestDetail,
    RequestPage,
    StatusChange,
    SupportAbilities,
)

router = APIRouter(prefix="/support", tags=["support"])


def _human(current) -> None:
    if current.is_api_key:
        raise HTTPException(status_code=403, detail="요청 · 신고는 사람 계정으로만 다룰 수 있습니다.")


async def _is_manager(session: AsyncSession, current) -> bool:
    return await check_feature_granted(session, current, service.MANAGE_FEATURE)


async def _row(session: AsyncSession, request_id: int) -> DataRequest:
    row = await session.get(DataRequest, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="요청을 찾을 수 없습니다.")
    return row


async def _detail(session: AsyncSession, row: DataRequest, current) -> RequestDetail:
    return await service.detail(session, row, current, is_manager=await _is_manager(session, current))


@router.get("/abilities", response_model=SupportAbilities)
async def abilities(current: CurrentUser, session: AsyncSession = Depends(get_session)):
    return SupportAbilities(manage=await _is_manager(session, current))


@router.post("/requests", response_model=RequestDetail, status_code=201)
async def create_request(req: RequestCreate, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """제공 요청 접수 — 요청 관리자에게 알림."""
    _human(current)
    row = await service.create(session, req, current, author_name_for(current))
    await session.commit()
    return await _detail(session, row, current)


@router.get("/requests", response_model=RequestPage)
async def list_requests(
    current: CurrentUser,
    scope: str = Query("mine", description="mine(내 요청) · inbox(담당한 요청 — 요청 관리자는 전부)"),
    status: str | None = Query(None, description="상태 하나, 또는 OPEN(접수 · 검토 중 · 처리 중) · CLOSED(완료 · 반려)"),
    q: str | None = Query(None, max_length=200),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    return await service.list_requests(
        session, scope=scope, user=current, is_manager=await _is_manager(session, current), status=status, q=q,
        page=page, page_size=page_size)


@router.get("/requests/inbox/count")
async def inbox_count(current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """받은 요청 중 열린 것(접수 · 검토 중 · 처리 중) 수 — 마이페이지 배지."""
    return {"count": await service.inbox_open_count(session, current, await _is_manager(session, current))}


@router.get("/requests/{request_id}", response_model=RequestDetail)
async def get_request(request_id: int, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    return await _detail(session, await _row(session, request_id), current)


@router.post("/requests/{request_id}/comments", response_model=RequestDetail)
async def add_comment(request_id: int, req: CommentCreate, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    _human(current)
    row = await _row(session, request_id)
    d = await _detail(session, row, current)
    if not d.can_comment:
        raise HTTPException(status_code=409, detail="취소된 요청에는 의견을 남길 수 없습니다.")
    await service.add_comment(session, row, current, author_name_for(current), req.body)
    await session.commit()
    return await _detail(session, row, current)


@router.post("/requests/{request_id}/status", response_model=RequestDetail)
async def change_status(request_id: int, req: StatusChange, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    _human(current)
    row = await _row(session, request_id)
    if not service.can_handle(row, current.username, await _is_manager(session, current)):
        raise HTTPException(status_code=403, detail="이 요청의 처리 담당이 아닙니다.")
    await service.change_status(session, row, current, author_name_for(current), req.status, req.body, req.result_dataset_id)
    await session.commit()
    return await _detail(session, row, current)


@router.post("/requests/{request_id}/assign", response_model=RequestDetail)
async def assign(request_id: int, req: AssignChange, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    _human(current)
    if not await _is_manager(session, current):
        raise HTTPException(status_code=403, detail="담당자 지정은 요청 관리자만 할 수 있습니다.")
    row = await _row(session, request_id)
    await service.assign(session, row, current, author_name_for(current), req.assignee)
    await session.commit()
    return await _detail(session, row, current)


async def _own(session: AsyncSession, request_id: int, current) -> DataRequest:
    _human(current)
    row = await _row(session, request_id)
    if row.requester != current.username:
        raise HTTPException(status_code=403, detail="신청자만 할 수 있습니다.")
    return row


@router.post("/requests/{request_id}/cancel", response_model=RequestDetail)
async def cancel(request_id: int, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    row = await _own(session, request_id, current)
    await service.cancel(session, row, current, author_name_for(current))
    await session.commit()
    return await _detail(session, row, current)


@router.post("/requests/{request_id}/reopen", response_model=RequestDetail)
async def reopen(request_id: int, req: ReopenRequest, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    row = await _own(session, request_id, current)
    await service.reopen(session, row, current, author_name_for(current), req.body)
    await session.commit()
    return await _detail(session, row, current)
