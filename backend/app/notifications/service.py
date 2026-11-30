# SPDX-License-Identifier: Apache-2.0
"""사용자별 받은 알림(내 알림) — 댓글 멘션(TODO-081)과 알림 규칙이 그 사용자에게 보낸 알림(TODO-159).

알림 메뉴는 알림 메뉴 권한이 있는 사람이 함께 보는 목록이다. 여기는 받은 사람 본인만 보는 함이다.
커밋은 호출자가 한다.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timezone
from urllib.parse import quote

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.notifications.models import UserNotification

logger = logging.getLogger(__name__)

MENTION = "MENTION"
ALERT = "ALERT"
_TITLE_MAX = 500
_SNIPPET = 60

# TipTap Mention 출력: <span data-type="mention" data-id="username" data-label="표시명">@표시명</span> — 속성 순서는 다를 수 있다
_SPAN_OPEN = re.compile(r"<span\b[^>]*>", re.IGNORECASE)
_DATA_TYPE_MENTION = re.compile(r"""\bdata-type\s*=\s*["']mention["']""", re.IGNORECASE)
_DATA_ID = re.compile(r"""\bdata-id\s*=\s*["']([^"']*)["']""", re.IGNORECASE)


def mentioned_usernames(content: str | None) -> list[str]:
    """리치 텍스트 HTML 에서 멘션한 사용자 username — 처음 나온 순서, 중복 없이."""
    found: list[str] = []
    for tag in _SPAN_OPEN.findall(content or ""):
        if not _DATA_TYPE_MENTION.search(tag):
            continue
        m = _DATA_ID.search(tag)
        name = html.unescape(m.group(1)).strip() if m else ""
        if name and name not in found:
            found.append(name)
    return found


def _snippet(text: str | None, limit: int = _SNIPPET) -> str:
    one = " ".join((text or "").split())
    return one if len(one) <= limit else one[: limit - 1] + "…"


def _display(author_name: str | None) -> str:
    """댓글 작성자 표시명 "성이름(username)" → "성이름"(이름 없으면 username)."""
    name = (author_name or "").strip()
    m = re.match(r"^(.+?)\(([^()]+)\)\s*$", name)
    return m.group(1).strip() if m else name


async def _active_usernames(session: AsyncSession, names: list[str]) -> set[str]:
    """그중 활성 사용자 계정이 있는 username."""
    if not names:
        return set()
    from app.usermgr.models import ArgusUser

    rows = await session.execute(
        select(ArgusUser.username).where(ArgusUser.username.in_(names), ArgusUser.status == "active"))
    return {u for (u,) in rows.all()}


async def comment_target(session: AsyncSession, entity_type: str, entity_id: str,
                         comment_id: int) -> tuple[str, str | None]:
    """댓글이 달린 대상의 (이름, 화면 경로). 데이터셋은 그 댓글로 바로 간다(?comment=)."""
    if entity_type == "dataset" and str(entity_id).isdigit():
        from app.catalog.models import Dataset

        ds = await session.get(Dataset, int(entity_id))
        name = (ds.display_name or ds.name) if ds is not None else f"데이터셋 {entity_id}"
        return f"데이터셋 '{name}'", f"/console/datasets/{entity_id}?tab=comments&comment={comment_id}"
    if entity_type == "model":
        return f"모델 '{entity_id}'", f"/console/models/{quote(str(entity_id), safe='')}?tab=activity"
    if entity_type == "oci-model":
        return f"OCI 모델 '{entity_id}'", f"/console/oci-hub/{quote(str(entity_id), safe='')}?tab=activity"
    if entity_type == "use-case" and str(entity_id).isdigit():
        from app.board.models import UseCase

        row = await session.get(UseCase, int(entity_id))
        title = row.title if row is not None else entity_id
        return f"활용 사례 '{title}'", f"/portal/use-cases/{entity_id}"
    return f"{entity_type} '{entity_id}'", None


async def _guarded(session: AsyncSession, what: str, work):
    """내 알림 쓰기는 본 작업(댓글 저장 · 알림 전달)을 막지 않는다 — 실패하면 savepoint 만 되돌리고 경고를 남긴다.

    새 DDL(``argus_user_notification``)을 아직 적용하지 않은 DB 에서도 댓글 · 알림이 그대로 동작하게.
    """
    try:
        async with session.begin_nested():
            return await work()
    except Exception as e:  # noqa: BLE001
        logger.warning("내 알림 기록 실패(%s): %s", what, e)
        return None


async def notify_mentions(session: AsyncSession, comment, previous_content: str | None = None,
                          actor_username: str | None = None) -> list[str]:
    """댓글에서 새로 멘션한 사용자에게 알린다 — 수정이면 예전 본문에 없던 멘션만. 본인 · 없는 · 비활성 사용자는 뺀다.

    알린 username 목록을 돌려준다. 기록에 실패하면 빈 목록(댓글 저장은 계속).
    """
    if not mentioned_usernames(comment.content):
        return []
    return await _guarded(session, f"comment_id={comment.id}",
                          lambda: _notify_mentions(session, comment, previous_content, actor_username)) or []


async def _notify_mentions(session: AsyncSession, comment, previous_content: str | None,
                           actor_username: str | None) -> list[str]:
    before = set(mentioned_usernames(previous_content))
    names = [n for n in mentioned_usernames(comment.content) if n not in before and n != actor_username]
    targets = await _active_usernames(session, names)
    names = [n for n in names if n in targets]
    if not names:
        return []
    target, link = await comment_target(session, comment.entity_type, comment.entity_id, comment.id)
    actor = _display(comment.author_name) or actor_username or "누군가"
    title = f"{actor} 님이 {target} 댓글에서 회원님을 언급했습니다: {_snippet(comment.content_plain)}"
    for name in names:
        session.add(UserNotification(
            recipient=name, kind=MENTION, title=title[:_TITLE_MAX], link=link, actor=actor[:200],
            source_type="comment", source_id=str(comment.id)))
    await session.flush()
    logger.info("댓글 멘션 알림 %d건: comment_id=%s", len(names), comment.id)
    return names


def _alert_link(alert) -> str | None:
    """알림 규칙 알림의 화면 경로 — 품질 진단 작업이면 그 리포트, 신고 관련이면 그 댓글, 아니면 대상 데이터셋."""
    import json

    try:
        detail = json.loads(alert.change_detail) if alert.change_detail else {}
    except ValueError:
        detail = {}
    # 품질 진단 작업 알림은 그 작업 실행의 리포트로(TODO-089)
    if isinstance(detail, dict) and getattr(alert, "entity_type", None) == "quality_job" and detail.get("job_run_id"):
        return f"/console/quality-runs?tab=report&job={detail.get('job_id')}&run={detail['job_run_id']}"
    ds_id = alert.source_dataset_id or alert.affected_dataset_id
    if not ds_id:
        return None
    if isinstance(detail, dict) and detail.get("comment_id"):
        return f"/console/datasets/{ds_id}?tab=comments&comment={detail['comment_id']}"
    return f"/console/datasets/{ds_id}"


async def add_alert_notifications(session: AsyncSession, alert, recipients: list[str]) -> int:
    """알림 규칙이 IN_APP 으로 보낸 알림을 받는 사람들의 내 알림에도 넣는다(TODO-159). 사용자 계정이 아닌 수신자는 뺀다.

    기록에 실패해도 알림 전달은 계속한다(0)."""
    if not recipients:
        return 0
    return await _guarded(session, f"alert_id={alert.id}",
                          lambda: _add_alert_notifications(session, alert, recipients)) or 0


async def _add_alert_notifications(session: AsyncSession, alert, recipients: list[str]) -> int:
    users = await _active_usernames(session, recipients)
    made = 0
    for name in recipients:
        if name not in users:
            continue
        session.add(UserNotification(
            recipient=name, kind=ALERT, title=(alert.change_summary or "알림")[:_TITLE_MAX], link=_alert_link(alert),
            source_type="alert", source_id=str(alert.id)))
        made += 1
    await session.flush()
    return made


async def unread_count(session: AsyncSession, username: str) -> int:
    return int((await session.execute(
        select(func.count()).select_from(UserNotification)
        .where(UserNotification.recipient == username, UserNotification.read_at.is_(None))
    )).scalar() or 0)


async def list_notifications(session: AsyncSession, username: str, *, unread_only: bool = False,
                             limit: int = 30) -> list[UserNotification]:
    """본인 알림 — 최근 순."""
    stmt = select(UserNotification).where(UserNotification.recipient == username)
    if unread_only:
        stmt = stmt.where(UserNotification.read_at.is_(None))
    stmt = stmt.order_by(UserNotification.id.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def mark_read(session: AsyncSession, username: str, ids: list[int] | None = None) -> int:
    """읽음으로 — ``ids`` 가 None 이면 모두. 본인 것만 바꾼다. 바꾼 수."""
    stmt = (update(UserNotification)
            .where(UserNotification.recipient == username, UserNotification.read_at.is_(None))
            .values(read_at=datetime.now(timezone.utc)))
    if ids is not None:
        stmt = stmt.where(UserNotification.id.in_(ids))
    result = await session.execute(stmt)
    return result.rowcount or 0
