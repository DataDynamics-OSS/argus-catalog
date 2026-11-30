# SPDX-License-Identifier: Apache-2.0
"""정보공유 API — 공지사항 · 활용 사례 · 자주 묻는 질문(TODO-UI-004, design/user-portal/info-share.md).

- 조회: 로그인한 누구나. 초안 공지 · 숨긴 사례 · 내리지 않은 FAQ 는 쓸 수 있는 사람(과 사례 작성자)만.
- 공지 쓰기 ``notices.write`` · FAQ 쓰기 ``faq.write`` — 명시 허용형(미설정이면 관리자만).
- 사례 등록 ``usecases.write`` — 기본 허용. 남의 사례 수정 · 숨김 · 삭제는 ``usecases.manage``(명시 허용형).
- 여러 건 처리(``/bulk``) · FAQ 순서(``/faq/reorder``)는 관리 콘솔 › 포털 운영용 — 같은 기능 키로 강제한다(TODO-UI-024).
"""

import time

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.board import service
from app.board.models import Faq, Notice, UseCase
from app.board.schemas import (
    BoardAbilities,
    BulkResult,
    FaqBulk,
    FaqOrder,
    NoticeBulk,
    UseCaseBulk,
    FaqItem,
    FaqList,
    FaqUpsert,
    NoticeCategory,
    NoticeDetail,
    NoticeStatus,
    NoticeItem,
    NoticePage,
    NoticeUpsert,
    UseCaseDetail,
    UseCasePage,
    UseCaseStatus,
    UseCaseStatusUpdate,
    UseCaseType,
    UseCaseUpsert,
)
from app.comments.service import author_name_for
from app.core.auth import CurrentUser
from app.core.database import get_session
from app.hub.service import should_count_view
from app.permissions.router import (
    check_feature,
    check_feature_granted,
    require_feature,
    require_feature_granted,
)

router = APIRouter(prefix="/board", tags=["board"])


async def _abilities(session: AsyncSession, current) -> BoardAbilities:
    return BoardAbilities(
        notices_write=await check_feature_granted(session, current, "notices.write"),
        faq_write=await check_feature_granted(session, current, "faq.write"),
        usecases_write=not current.is_api_key and await check_feature(session, current, "usecases.write"),
        usecases_manage=await check_feature_granted(session, current, "usecases.manage"),
    )


def _human(current) -> None:
    if current.is_api_key:
        raise HTTPException(status_code=403, detail="정보공유 글은 사람 계정으로만 쓸 수 있습니다.")


@router.get("/abilities", response_model=BoardAbilities)
async def my_abilities(current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """화면이 글쓰기 · 수정 버튼을 보일지 정하는 내 권한."""
    return await _abilities(session, current)


# ---------------------------------------------------------------- 공지사항

@router.get("/notices", response_model=NoticePage)
async def list_notices(
    current: CurrentUser,
    category: NoticeCategory | None = None,
    q: str | None = Query(None, max_length=200),
    include_drafts: bool = False,
    status: NoticeStatus | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    """공지 목록 — 고정 공지(맨 위) · 게시일 최근 순 · 구분별 건수. 초안은 공지 쓰기 권한이 있을 때만.
    ``status`` 로 게시 · 초안만 볼 수 있다(관리 콘솔 › 포털 운영)."""
    drafts = include_drafts and await check_feature_granted(session, current, "notices.write")
    return await service.list_notices(session, category=category, q=q, page=page, page_size=page_size,
                                      include_drafts=drafts, status=status)


@router.get("/notices/banner", response_model=list[NoticeItem])
async def notice_banner(current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """지금 점검 기간인 점검 공지 — 포털 상단 띠."""
    return await service.maintenance_banner(session)


@router.post("/notices/bulk", response_model=BulkResult, dependencies=[Depends(require_feature_granted("notices.write"))])
async def bulk_notices(req: NoticeBulk, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """공지 여러 건 — 게시 · 초안 · 고정 · 고정 풀기 · 삭제(관리 콘솔 › 포털 운영, TODO-UI-024)."""
    _human(current)
    done, missing, notified = await service.bulk_notices(session, req.ids, req.action, current.username)
    await session.commit()
    return BulkResult(done=done, missing=missing, notified=notified)


async def _notice_or_404(session: AsyncSession, notice_id: int, current, *, write: bool = False) -> Notice:
    row = await service.get_notice(session, notice_id)
    can_write = await check_feature_granted(session, current, "notices.write")
    if row is None or (row.status != "PUBLISHED" and not can_write):
        raise HTTPException(status_code=404, detail="공지를 찾을 수 없습니다.")
    if write and not can_write:
        raise HTTPException(status_code=403, detail="기능 권한이 없습니다: notices.write")
    return row


@router.get("/notices/{notice_id}", response_model=NoticeDetail)
async def get_notice(notice_id: int, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """공지 상세 + 이전 · 다음 글. 같은 사람이 30분 안에 다시 열면 조회수를 세지 않는다."""
    row = await _notice_or_404(session, notice_id, current)
    if row.status == "PUBLISHED" and should_count_view(f"notice:{current.username}", row.id, time.monotonic()):
        await service.increment_view(session, Notice, row.id)
        await session.commit()
        await session.refresh(row)
    return await service.notice_detail(session, row)


@router.post("/notices", response_model=NoticeDetail, status_code=201,
             dependencies=[Depends(require_feature_granted("notices.write"))])
async def create_notice(req: NoticeUpsert, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """공지 작성 — 중요 공지를 게시하면 활성 사용자 전원에게 알림이 한 번 간다."""
    _human(current)
    row = await service.create_notice(session, req, current.username, author_name_for(current))
    await session.commit()
    await session.refresh(row)
    return await service.notice_detail(session, row)


@router.put("/notices/{notice_id}", response_model=NoticeDetail)
async def update_notice(notice_id: int, req: NoticeUpsert, current: CurrentUser,
                        session: AsyncSession = Depends(get_session)):
    _human(current)
    row = await _notice_or_404(session, notice_id, current, write=True)
    await service.update_notice(session, row, req, current.username)
    await session.commit()
    await session.refresh(row)
    return await service.notice_detail(session, row)


@router.delete("/notices/{notice_id}")
async def delete_notice(notice_id: int, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    row = await _notice_or_404(session, notice_id, current, write=True)
    await service.delete_notice(session, row)
    await session.commit()
    return {"status": "ok"}


# ---------------------------------------------------------------- 활용 사례

@router.get("/use-cases", response_model=UseCasePage)
async def list_use_cases(
    current: CurrentUser,
    type: UseCaseType | None = None,  # noqa: A002 — 쿼리 이름
    category: list[int] = Query(default_factory=list),
    q: str | None = Query(None, max_length=200),
    dataset_id: int | None = None,
    mine: bool = False,
    status: UseCaseStatus | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(8, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    """활용 사례 목록 + 유형 · 업무 분야별 건수. ``dataset_id`` 는 그 데이터셋을 쓴 사례.
    숨긴 사례는 관리 권한이 있거나 내가 쓴 것만 보인다. ``mine`` 이면 내 사례만."""
    manage = await check_feature_granted(session, current, "usecases.manage")
    page_data = await service.list_use_cases(
        session, case_type=type, categories=category, q=q, dataset_id=dataset_id, page=page, page_size=page_size,
        include_hidden=manage, author=current.username, mine_only=mine, status=status)
    return page_data


@router.post("/use-cases/bulk", response_model=BulkResult,
             dependencies=[Depends(require_feature_granted("usecases.manage"))])
async def bulk_use_cases(req: UseCaseBulk, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """활용 사례 여러 건 — 게시 · 숨김 · 삭제. 남의 사례도 다루므로 관리 권한(usecases.manage)이 있어야 한다."""
    _human(current)
    done, missing = await service.bulk_use_cases(session, req.ids, req.action)
    await session.commit()
    return BulkResult(done=done, missing=missing)


async def _use_case_or_404(session: AsyncSession, case_id: int, current) -> tuple[UseCase, bool]:
    """사례와 '수정 가능 여부'(작성자 또는 관리 권한)."""
    row = await service.get_use_case(session, case_id)
    if row is None:
        raise HTTPException(status_code=404, detail="활용 사례를 찾을 수 없습니다.")
    manage = await check_feature_granted(session, current, "usecases.manage")
    own = row.author == current.username
    if row.status != "PUBLISHED" and not (manage or own):
        raise HTTPException(status_code=404, detail="활용 사례를 찾을 수 없습니다.")
    return row, manage or own


@router.get("/use-cases/{case_id}", response_model=UseCaseDetail)
async def get_use_case(case_id: int, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    row, _ = await _use_case_or_404(session, case_id, current)
    if row.status == "PUBLISHED" and should_count_view(f"usecase:{current.username}", row.id, time.monotonic()):
        await service.increment_view(session, UseCase, row.id)
        await session.commit()
        await session.refresh(row)
    return await service.use_case_detail(session, row)


@router.post("/use-cases", response_model=UseCaseDetail, status_code=201,
             dependencies=[Depends(require_feature("usecases.write"))])
async def create_use_case(req: UseCaseUpsert, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    _human(current)
    try:
        row = await service.create_use_case(session, req, current.username, author_name_for(current))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    await session.commit()
    await session.refresh(row)
    return await service.use_case_detail(session, row)


@router.put("/use-cases/{case_id}", response_model=UseCaseDetail,
            dependencies=[Depends(require_feature("usecases.write"))])
async def update_use_case(case_id: int, req: UseCaseUpsert, current: CurrentUser,
                          session: AsyncSession = Depends(get_session)):
    _human(current)
    row, editable = await _use_case_or_404(session, case_id, current)
    if not editable:
        raise HTTPException(status_code=403, detail="작성자 또는 활용 사례 관리 권한이 있어야 고칠 수 있습니다.")
    try:
        await service.update_use_case(session, row, req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    await session.commit()
    await session.refresh(row)
    return await service.use_case_detail(session, row)


@router.put("/use-cases/{case_id}/status", response_model=UseCaseDetail)
async def set_use_case_status(case_id: int, req: UseCaseStatusUpdate, current: CurrentUser,
                              session: AsyncSession = Depends(get_session)):
    """게시 · 숨김 — 작성자 또는 관리 권한."""
    row, editable = await _use_case_or_404(session, case_id, current)
    if not editable:
        raise HTTPException(status_code=403, detail="작성자 또는 활용 사례 관리 권한이 있어야 바꿀 수 있습니다.")
    row.status = req.status
    await session.commit()
    await session.refresh(row)
    return await service.use_case_detail(session, row)


@router.delete("/use-cases/{case_id}")
async def delete_use_case(case_id: int, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    row, editable = await _use_case_or_404(session, case_id, current)
    if not editable:
        raise HTTPException(status_code=403, detail="작성자 또는 활용 사례 관리 권한이 있어야 지울 수 있습니다.")
    await service.delete_use_case(session, row)
    await session.commit()
    return {"status": "ok"}


# ---------------------------------------------------------------- 자주 묻는 질문

@router.get("/faq", response_model=FaqList)
async def list_faq(
    current: CurrentUser,
    category: list[str] = Query(default_factory=list),
    q: str | None = Query(None, max_length=200),
    session: AsyncSession = Depends(get_session),
):
    """질문 전부(분야 · 순서 순)와 분야별 건수. 내린 질문은 FAQ 쓰기 권한이 있을 때만 보인다."""
    writer = await check_feature_granted(session, current, "faq.write")
    rows, counts = await service.list_faq(session, categories=category, q=q, include_unpublished=writer)
    return FaqList(items=[FaqItem.model_validate(r) for r in rows], counts=counts)


@router.post("/faq/bulk", response_model=BulkResult, dependencies=[Depends(require_feature_granted("faq.write"))])
async def bulk_faq(req: FaqBulk, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """질문 여러 건 — 게시 · 내리기 · 삭제."""
    _human(current)
    done, missing = await service.bulk_faq(session, req.ids, req.action)
    await session.commit()
    return BulkResult(done=done, missing=missing)


@router.post("/faq/reorder", response_model=BulkResult, dependencies=[Depends(require_feature_granted("faq.write"))])
async def reorder_faq(req: FaqOrder, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """질문 순서를 받은 순서대로 1, 2, 3 … 으로 다시 매긴다(포털은 순서 · 분야 순으로 보인다)."""
    _human(current)
    done, missing = await service.reorder_faq(session, req.ids)
    await session.commit()
    return BulkResult(done=done, missing=missing)


async def _faq_or_404(session: AsyncSession, faq_id: int) -> Faq:
    row = await service.get_faq(session, faq_id)
    if row is None:
        raise HTTPException(status_code=404, detail="질문을 찾을 수 없습니다.")
    return row


@router.post("/faq", response_model=FaqItem, status_code=201,
             dependencies=[Depends(require_feature_granted("faq.write"))])
async def create_faq(req: FaqUpsert, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    _human(current)
    row = await service.create_faq(session, req, current.username)
    await session.commit()
    await session.refresh(row)
    return FaqItem.model_validate(row)


@router.put("/faq/{faq_id}", response_model=FaqItem, dependencies=[Depends(require_feature_granted("faq.write"))])
async def update_faq(faq_id: int, req: FaqUpsert, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    _human(current)
    row = await _faq_or_404(session, faq_id)
    await service.update_faq(session, row, req)
    await session.commit()
    await session.refresh(row)
    return FaqItem.model_validate(row)


@router.delete("/faq/{faq_id}", dependencies=[Depends(require_feature_granted("faq.write"))])
async def delete_faq(faq_id: int, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    row = await _faq_or_404(session, faq_id)
    await service.delete_faq(session, row)
    await session.commit()
    return {"status": "ok"}
