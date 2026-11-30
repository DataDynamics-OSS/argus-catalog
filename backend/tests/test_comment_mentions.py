# SPDX-License-Identifier: Apache-2.0
"""댓글 @멘션 → 내 알림(TODO-081)과 내 알림 API(TODO-159) 테스트 (in-memory SQLite)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.comments import service
from app.comments.models import Comment
from app.comments.schemas import CommentCreate, CommentUpdate
from app.notifications import router as notif_router
from app.notifications import service as notif
from app.notifications.models import UserNotification
from app.usermgr.models import ArgusRole, ArgusUser


def _mention(username: str, label: str) -> str:
    return f'<span class="mention" data-type="mention" data-id="{username}" data-label="{label}">@{label}</span>'


def test_mentioned_usernames_parses_tiptap_spans() -> None:
    html = (f"<p>{_mention('kim', '김철수')} 확인 부탁 "
            '<span data-id="lee" data-type="mention">@이영희</span> '
            f"{_mention('kim', '김철수')} <span data-id=\"x\">아님</span> "
            '<span data-type="mention" data-id="a&amp;b">@x</span></p>')
    assert notif.mentioned_usernames(html) == ["kim", "lee", "a&b"]
    assert notif.mentioned_usernames(None) == [] and notif.mentioned_usernames("<p>@kim</p>") == []


def _user(name: str, status: str = "active") -> ArgusUser:
    return ArgusUser(username=name, email=f"{name}@example.com", first_name="", last_name=name, password_hash="x",
                     status=status, role_id=1)


async def _setup():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        for t in (Comment, ArgusRole, ArgusUser, UserNotification):
            await conn.run_sync(lambda sc, t=t: t.__table__.create(sc))
    make = async_sessionmaker(engine, expire_on_commit=False)
    async with make() as s:
        s.add(ArgusRole(id=1, role_id="argus-user", name="사용자"))
        s.add_all([_user("kim"), _user("lee"), _user("park", status="inactive"), _user("me")])
        await s.commit()
    return engine, make


async def _notes(make, who: str | None = None) -> list[UserNotification]:
    async with make() as s:
        stmt = select(UserNotification).order_by(UserNotification.id)
        if who:
            stmt = stmt.where(UserNotification.recipient == who)
        return list((await s.execute(stmt)).scalars().all())


async def _flow() -> None:
    engine, make = await _setup()
    author = SimpleNamespace(username="me", last_name="나", first_name="", email="")
    body = (f"<p>{_mention('kim', '김')} {_mention('park', '박')} {_mention('ghost', '유령')} "
            f"{_mention('me', '나')} 봐 주세요</p>")
    async with make() as s:
        c = await service.create_comment(s, CommentCreate(entity_type="model", entity_id="fraud model", content=body),
                                         author=author)
    rows = await _notes(make)
    # 비활성 · 없는 사용자 · 본인은 빼고 kim 만
    assert [(r.recipient, r.kind, r.source_id) for r in rows] == [("kim", "MENTION", str(c.id))]
    assert rows[0].link == "/console/models/fraud%20model?tab=activity"
    assert rows[0].title.startswith("나 님이 모델 'fraud model' 댓글에서 회원님을 언급했습니다: ")
    assert rows[0].actor == "나" and rows[0].read_at is None

    # 수정: 새로 멘션한 lee 만(kim 은 이미 알림)
    async with make() as s:
        await service.update_comment(s, c.id, CommentUpdate(content=body + f"<p>{_mention('lee', '이')}</p>"), "me")
    assert [r.recipient for r in await _notes(make)] == ["kim", "lee"]

    # 내 알림 API — 본인 것만
    kim = SimpleNamespace(username="kim")
    async with make() as s:
        page = await notif_router.my_notifications(kim, unread_only=False, limit=30, session=s)
        assert page.unread == 1 and [i.kind for i in page.items] == ["MENTION"]
        lee_id = (await _notes(make, "lee"))[0].id
        with pytest.raises(HTTPException) as e:
            await notif_router.mark_one_read(kim, lee_id, session=s)   # 남의 알림
        assert e.value.status_code == 404
        res = await notif_router.mark_one_read(kim, page.items[0].id, session=s)
        assert (res.updated, res.unread) == (1, 0)
        assert (await notif_router.my_notifications(kim, unread_only=True, limit=30, session=s)).items == []
    async with make() as s:
        res = await notif_router.mark_all_read(SimpleNamespace(username="lee"), session=s)
        assert (res.updated, res.unread) == (1, 0)
    await engine.dispose()


def test_comment_mentions_notify_and_my_notifications() -> None:
    asyncio.run(_flow())


async def _alert_flow() -> None:
    engine, make = await _setup()
    async with make() as s:
        alert = SimpleNamespace(id=7, change_summary="오류 신고 해결: 주문 — #3", source_dataset_id=5,
                                affected_dataset_id=None, change_detail='{"comment_id": 3}')
        assert await notif.add_alert_notifications(s, alert, ["kim", "ops@example.com", "park"]) == 1
        await s.commit()
    rows = await _notes(make)
    assert [(r.recipient, r.kind, r.link) for r in rows] == [
        ("kim", "ALERT", "/console/datasets/5?tab=comments&comment=3")]
    await engine.dispose()


def test_alert_recipients_get_my_notifications() -> None:
    asyncio.run(_alert_flow())


async def _without_table() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        for t in (Comment, ArgusRole, ArgusUser):   # 새 DDL 을 적용하지 않은 DB — 내 알림 테이블 없음
            await conn.run_sync(lambda sc, t=t: t.__table__.create(sc))
    make = async_sessionmaker(engine, expire_on_commit=False)
    async with make() as s:
        s.add(ArgusRole(id=1, role_id="argus-user", name="사용자"))
        s.add(_user("kim"))
        await s.commit()
    async with make() as s:
        c = await service.create_comment(s, CommentCreate(entity_type="model", entity_id="m",
                                                          content=f"<p>{_mention('kim', '김')}</p>"))
    async with make() as s:
        assert (await s.get(Comment, c.id)) is not None   # 댓글은 저장된다
    await engine.dispose()


def test_mention_failure_does_not_block_comment() -> None:
    asyncio.run(_without_table())
