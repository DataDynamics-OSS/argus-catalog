# SPDX-License-Identifier: Apache-2.0
"""데이터 제공 요청 — 접수 · 담당 지정 · 처리 · 알림(TODO-UI-007).

누가 무엇을(design/user-portal/requests.md §3):
- 신청자: 쓰기 · 의견 · 접수 상태에서 취소 · 완료 · 반려 뒤 14일 안에 재검토 요청.
- 처리 담당(``assignee``): 상태 · 답변 · 의견. 담당이 없으면 요청 관리자가 처리하거나 지정한다.
- 요청 관리자(``requests.manage`` 명시 허용 또는 관리자): 모든 요청 보기 · 처리 · 담당 지정. 접수 알림을 받는다.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.html_sanitize import html_to_plain
from app.support.models import DataRequest, DataRequestEvent
from app.support.schemas import (
    CLOSED_STATUSES,
    OPEN_STATUSES,
    RequestCreate,
    RequestDetail,
    RequestEventItem,
    RequestItem,
    RequestPage,
)

logger = logging.getLogger(__name__)

MANAGE_FEATURE = "requests.manage"
NOTIFY_KIND = "REQUEST"
REOPEN_DAYS = 14
STATUS_LABEL = {"SUBMITTED": "접수", "IN_REVIEW": "검토 중", "IN_PROGRESS": "준비 중", "DONE": "제공 완료",
                "REJECTED": "반려", "CANCELLED": "취소"}


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def link_for(row_id: int) -> str:
    return f"/portal/requests/{row_id}"


def _dedupe(names) -> list[str]:
    seen: set[str] = set()
    return [n for n in names if n and not (n in seen or seen.add(n))]


async def managers(session: AsyncSession) -> list[str]:
    """요청 관리자 — 로컬 인증의 관리자 역할 사용자 + ``requests.manage`` 를 받은 역할의 활성 사용자."""
    from app.access.approvers import _active_admins
    from app.permissions.models import Permission
    from app.usermgr.models import ArgusRole, ArgusUser

    names = list(await _active_admins(session))
    roles = (await session.execute(select(Permission.role_id).where(
        Permission.kind == "FEATURE", Permission.perm_key == MANAGE_FEATURE))).scalars().all()
    if roles:
        rows = await session.execute(
            select(ArgusUser.username).join(ArgusRole, ArgusRole.id == ArgusUser.role_id)
            .where(ArgusRole.role_id.in_(roles), ArgusUser.status == "active"))
        names += list(rows.scalars().all())
    return _dedupe(names)


async def _handlers_or_managers(session: AsyncSession, row: DataRequest) -> list[str]:
    return [row.assignee] if row.assignee else await managers(session)


async def notify(session: AsyncSession, recipients: list[str | None], row: DataRequest, title: str, actor: str) -> int:
    """내 알림에 넣는다(자기 자신은 빼고). 알림이 실패해도 본 작업은 막지 않는다(세이브포인트)."""
    names = sorted({r for r in recipients if r and r != actor})
    if not names:
        return 0
    from app.notifications.models import UserNotification

    try:
        async with session.begin_nested():
            session.add_all(UserNotification(
                recipient=n, kind=NOTIFY_KIND, title=title[:500], link=link_for(row.id), actor=actor,
                source_type="data-request", source_id=str(row.id)) for n in names)
            await session.flush()
        return len(names)
    except Exception:  # noqa: BLE001 — 알림은 부가 기능
        logger.exception("제공 요청 알림 기록 실패: request_id=%s", row.id)
        return 0


def _label(row: DataRequest) -> str:
    return f"[데이터 제공 요청] {row.title}"


def _event(row: DataRequest, kind: str, user, author: str, *, body: str | None = None,
           from_status: str | None = None, to_status: str | None = None) -> DataRequestEvent:
    return DataRequestEvent(request_id=row.id, kind=kind, actor=user.username, actor_name=author, body=body,
                            from_status=from_status, to_status=to_status)


async def _dataset_name(session: AsyncSession, dataset_id: int) -> str | None:
    from app.catalog.models import Dataset

    ds = await session.get(Dataset, dataset_id)
    return (ds.display_name or ds.name) if ds else None


# --------------------------------------------------------------------------- 쓰기

async def create(session: AsyncSession, req: RequestCreate, user, author: str) -> DataRequest:
    row = DataRequest(
        req_type=req.req_type, title=req.title, content=req.content, content_plain=html_to_plain(req.content),
        purpose=req.purpose, owner_dept=req.owner_dept, period_from=req.period_from, period_to=req.period_to,
        status="SUBMITTED", requester=user.username, requester_name=author,
        requester_dept=(getattr(user, "department", "") or None),
    )
    session.add(row)
    await session.flush()
    row.req_code = f"REQ-{_now().year}-{row.id:05d}"
    session.add(_event(row, "SUBMIT", user, author, to_status="SUBMITTED"))
    await session.flush()
    await notify(session, await managers(session), row, f"{_label(row)} 접수", user.username)
    return row


async def add_comment(session: AsyncSession, row: DataRequest, user, author: str, body: str) -> None:
    session.add(_event(row, "COMMENT", user, author, body=body))
    row.updated_at = _now()
    await session.flush()
    if user.username == row.requester:
        targets = await _handlers_or_managers(session, row)
    else:
        targets = [row.requester, row.assignee]
    await notify(session, targets, row, f"{_label(row)} 새 의견", user.username)


async def change_status(session: AsyncSession, row: DataRequest, user, author: str, status: str, body: str | None,
                        result_dataset_id: int | None) -> None:
    if row.status not in OPEN_STATUSES:
        raise HTTPException(status_code=409, detail="이미 끝난 요청입니다. 신청자가 재검토를 요청하면 다시 처리할 수 있습니다.")
    if status in CLOSED_STATUSES and not html_to_plain(body):
        raise HTTPException(status_code=422, detail="완료 · 반려할 때는 답변을 적어 주세요.")
    if result_dataset_id is not None:
        if status != "DONE":
            raise HTTPException(status_code=422, detail="등록 데이터셋은 제공 완료할 때만 연결합니다.")
        if await _dataset_name(session, result_dataset_id) is None:
            raise HTTPException(status_code=404, detail="연결할 데이터셋을 찾을 수 없습니다.")
        row.result_dataset_id = result_dataset_id
    prev = row.status
    row.status = status
    row.closed_at = _now() if status in CLOSED_STATUSES else None
    if not row.assignee:
        row.assignee = user.username          # 먼저 손댄 관리자가 담당이 된다
    session.add(_event(row, "STATUS", user, author, body=body, from_status=prev, to_status=status))
    await session.flush()
    await notify(session, [row.requester], row, f"{_label(row)} — {STATUS_LABEL[status]}", user.username)


async def assign(session: AsyncSession, row: DataRequest, user, author: str, assignee: str | None) -> None:
    if row.status not in OPEN_STATUSES:
        raise HTTPException(status_code=409, detail="끝난 요청은 담당을 바꾸지 않습니다.")
    if assignee:
        from app.usermgr.models import ArgusUser

        exists = (await session.execute(select(ArgusUser.id).where(ArgusUser.username == assignee))).scalar()
        if exists is None:
            raise HTTPException(status_code=422, detail=f"사용자 '{assignee}' 를 찾을 수 없습니다.")
    row.assignee = assignee
    session.add(_event(row, "ASSIGN", user, author, body=assignee))
    await session.flush()
    if assignee:
        await notify(session, [assignee], row, f"{_label(row)} 담당 지정", user.username)


async def cancel(session: AsyncSession, row: DataRequest, user, author: str) -> None:
    if row.status != "SUBMITTED":
        raise HTTPException(status_code=409, detail="접수 상태에서만 취소할 수 있습니다. 처리 중이면 의견으로 알려 주세요.")
    row.status = "CANCELLED"
    session.add(_event(row, "CANCEL", user, author, from_status="SUBMITTED", to_status="CANCELLED"))
    await session.flush()


def reopen_until(row: DataRequest) -> datetime | None:
    closed = _aware(row.closed_at)
    if row.status not in CLOSED_STATUSES or closed is None:
        return None
    return closed + timedelta(days=REOPEN_DAYS)


async def reopen(session: AsyncSession, row: DataRequest, user, author: str, body: str) -> None:
    until = reopen_until(row)
    if until is None or _now() > until:
        raise HTTPException(status_code=409, detail=f"완료 · 반려 뒤 {REOPEN_DAYS}일 안에만 재검토를 요청할 수 있습니다.")
    prev = row.status
    row.status = "SUBMITTED"
    row.closed_at = None
    session.add(_event(row, "REOPEN", user, author, body=body, from_status=prev, to_status="SUBMITTED"))
    await session.flush()
    await notify(session, await _handlers_or_managers(session, row), row, f"{_label(row)} 재검토 요청", user.username)


# --------------------------------------------------------------------------- 읽기

async def list_requests(session: AsyncSession, *, scope: str, user, is_manager: bool, status: str | None = None,
                        q: str | None = None, page: int = 1, page_size: int = 20) -> RequestPage:
    stmt = select(DataRequest)
    if scope == "mine":
        stmt = stmt.where(DataRequest.requester == user.username)
    elif scope == "inbox":
        if not is_manager:
            stmt = stmt.where(DataRequest.assignee == user.username)
        stmt = stmt.where(DataRequest.status != "CANCELLED")
    else:
        raise HTTPException(status_code=422, detail="scope 는 mine · inbox 중 하나입니다.")
    if status == "OPEN":
        stmt = stmt.where(DataRequest.status.in_(OPEN_STATUSES))
    elif status == "CLOSED":
        stmt = stmt.where(DataRequest.status.in_(CLOSED_STATUSES))
    elif status:
        stmt = stmt.where(DataRequest.status == status)
    if q and q.strip():
        from app.core.sql import LIKE_ESCAPE, like_contains

        pattern = like_contains(q.strip())
        stmt = stmt.where(or_(DataRequest.title.ilike(pattern, escape=LIKE_ESCAPE),
                              DataRequest.req_code.ilike(pattern, escape=LIKE_ESCAPE)))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
    rows = (await session.execute(
        stmt.order_by(DataRequest.id.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return RequestPage(total=total, page=page, page_size=page_size, items=[RequestItem.model_validate(r) for r in rows])


async def inbox_open_count(session: AsyncSession, user, is_manager: bool) -> int:
    return (await list_requests(session, scope="inbox", user=user, is_manager=is_manager, status="OPEN", page_size=1)).total


def can_handle(row: DataRequest, username: str, is_manager: bool) -> bool:
    return is_manager or (row.assignee is not None and row.assignee == username)


async def detail(session: AsyncSession, row: DataRequest, user, *, is_manager: bool) -> RequestDetail:
    await session.refresh(row)          # 커밋 · onupdate 로 만료된 칸(updated_at 등)을 다시 읽는다
    me = user.username
    is_requester = row.requester == me
    handler = can_handle(row, me, is_manager)
    if not (is_requester or handler):
        raise HTTPException(status_code=404, detail="요청을 찾을 수 없습니다.")
    events = (await session.execute(select(DataRequestEvent).where(DataRequestEvent.request_id == row.id)
                                    .order_by(DataRequestEvent.id))).scalars().all()
    until = reopen_until(row)
    is_open = row.status in OPEN_STATUSES
    return RequestDetail.model_validate(row).model_copy(update={
        "events": [RequestEventItem.model_validate(e) for e in events],
        "result_dataset_name": await _dataset_name(session, row.result_dataset_id) if row.result_dataset_id else None,
        "is_requester": is_requester,
        "can_handle": handler and is_open,
        "can_assign": is_manager and is_open,
        "can_comment": row.status != "CANCELLED",
        "can_cancel": is_requester and row.status == "SUBMITTED",
        "can_reopen": is_requester and until is not None and _now() <= until,
        "reopen_until": until,
    })
