# SPDX-License-Identifier: Apache-2.0
"""정보공유 서비스 — 공지사항 · 활용 사례 · 자주 묻는 질문(TODO-UI-004)."""

import logging
from collections.abc import Iterable
from datetime import datetime, timezone

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.board.models import Faq, Notice, UseCase, UseCaseAsset
from app.board.schemas import (
    FaqUpsert,
    NoticeDetail,
    NoticeItem,
    NoticeNeighbor,
    NoticePage,
    NoticeUpsert,
    UseCaseAssetOut,
    UseCaseCategory,
    UseCaseDetail,
    UseCaseFacet,
    UseCaseItem,
    UseCasePage,
    UseCaseUpsert,
)
from app.catalog.models import Category, Dataset, Taxonomy
from app.core.html_sanitize import html_to_plain
from app.core.sql import LIKE_ESCAPE, like_contains

logger = logging.getLogger(__name__)

NOTICE_KIND = "NOTICE"          # 내 알림 kind — 중요 공지
_PLAIN_MAX = 20_000             # 검색용 평문 상한


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _plain(html: str | None) -> str | None:
    text = html_to_plain(html)
    return text[:_PLAIN_MAX] if text else None


def _search(q: str | None, *cols):
    q = (q or "").strip()
    if not q:
        return None
    pat = like_contains(q)
    return or_(*(c.ilike(pat, escape=LIKE_ESCAPE) for c in cols))


# ====================================================================== 공지사항

def _visible_notice(include_drafts: bool):
    return None if include_drafts else Notice.status == "PUBLISHED"


async def list_notices(session: AsyncSession, *, category: str | None, q: str | None, page: int, page_size: int,
                       include_drafts: bool = False, status: str | None = None) -> NoticePage:
    """목록 — 고정 공지는 쪽과 무관하게 맨 위(구분 · 검색 조건은 함께 적용), 나머지는 게시일 최근 순.

    ``status`` 는 게시 · 초안으로 좁힌다(관리 콘솔 › 포털 운영, TODO-UI-024) — 초안은 ``include_drafts`` 일 때만 보인다."""
    conds = []
    vis = _visible_notice(include_drafts)
    if vis is not None:
        conds.append(vis)
    counts_rows = await session.execute(
        select(Notice.category, func.count()).where(*conds).group_by(Notice.category))
    counts = {c: int(n) for c, n in counts_rows.all()}
    status_rows = await session.execute(
        select(Notice.status, func.count()).where(*conds).group_by(Notice.status))
    status_counts = {st: int(n) for st, n in status_rows.all()}

    if status:
        conds.append(Notice.status == status)
    if category:
        conds.append(Notice.category == category)
    s = _search(q, Notice.title, Notice.content_plain)
    if s is not None:
        conds.append(s)
    order = (func.coalesce(Notice.published_at, Notice.created_at).desc(), Notice.id.desc())

    pinned = (await session.execute(
        select(Notice).where(*conds, Notice.pinned.is_(True)).order_by(*order))).scalars().all()
    base = [*conds, Notice.pinned.is_(False)]
    total = int((await session.execute(select(func.count()).select_from(Notice).where(*base))).scalar() or 0)
    rows = (await session.execute(
        select(Notice).where(*base).order_by(*order).offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return NoticePage(pinned=[NoticeItem.model_validate(r) for r in pinned],
                      items=[NoticeItem.model_validate(r) for r in rows],
                      total=total, page=page, page_size=page_size, counts=counts, status_counts=status_counts)


async def get_notice(session: AsyncSession, notice_id: int) -> Notice | None:
    return await session.get(Notice, notice_id)


async def notice_detail(session: AsyncSession, row: Notice) -> NoticeDetail:
    """상세 + 이전(더 오래된) · 다음(더 새) 게시 글."""
    key = func.coalesce(Notice.published_at, Notice.created_at)
    mine = row.published_at or row.created_at
    detail = NoticeDetail.model_validate(row)
    if row.status != "PUBLISHED" or mine is None:
        return detail
    pub = Notice.status == "PUBLISHED"
    older = (await session.execute(
        select(Notice.id, Notice.title).where(pub, or_(key < mine, and_(key == mine, Notice.id < row.id)))
        .order_by(key.desc(), Notice.id.desc()).limit(1))).first()
    newer = (await session.execute(
        select(Notice.id, Notice.title).where(pub, or_(key > mine, and_(key == mine, Notice.id > row.id)))
        .order_by(key.asc(), Notice.id.asc()).limit(1))).first()
    detail.prev = NoticeNeighbor(id=older[0], title=older[1]) if older else None
    detail.next = NoticeNeighbor(id=newer[0], title=newer[1]) if newer else None
    return detail


def _apply_notice(row: Notice, req: NoticeUpsert) -> None:
    row.category = req.category
    row.title = req.title
    row.content = req.content
    row.content_plain = _plain(req.content)
    row.pinned = req.pinned
    row.important = req.important
    row.department = req.department
    row.status = req.status
    row.maint_start = req.maint_start
    row.maint_end = req.maint_end
    if req.status == "PUBLISHED" and row.published_at is None:
        row.published_at = _now()


async def create_notice(session: AsyncSession, req: NoticeUpsert, username: str, display: str) -> Notice:
    row = Notice(author=username, author_name=display, updated_by=username, view_count=0)
    _apply_notice(row, req)
    session.add(row)
    await session.flush()
    await notify_important(session, row)
    return row


async def update_notice(session: AsyncSession, row: Notice, req: NoticeUpsert, username: str) -> Notice:
    _apply_notice(row, req)
    row.updated_by = username
    await session.flush()
    await notify_important(session, row)
    return row


async def delete_notice(session: AsyncSession, row: Notice) -> None:
    await session.delete(row)
    await session.flush()


async def notify_important(session: AsyncSession, row: Notice) -> int:
    """게시된 중요 공지를 활성 사용자 전원의 내 알림에 한 번 넣는다(이미 보냈으면 다시 보내지 않음).

    알림 기록이 실패해도 공지 저장은 막지 않는다(세이브포인트)."""
    if row.status != "PUBLISHED" or not row.important or row.notified_at is not None:
        return 0
    from app.notifications.models import UserNotification
    from app.usermgr.models import ArgusUser

    try:
        async with session.begin_nested():
            names = (await session.execute(
                select(ArgusUser.username).where(ArgusUser.status == "active"))).scalars().all()
            session.add_all(UserNotification(
                recipient=n, kind=NOTICE_KIND, title=f"[공지] {row.title}"[:500], link=f"/portal/notices/{row.id}",
                actor=row.department or row.author_name, source_type="notice", source_id=str(row.id))
                for n in names)
            row.notified_at = _now()
            await session.flush()
        return len(names)
    except Exception:  # noqa: BLE001 — 알림은 부가 기능
        logger.exception("중요 공지 알림 기록 실패: notice_id=%s", row.id)
        return 0


async def maintenance_banner(session: AsyncSession, now: datetime | None = None) -> list[NoticeItem]:
    """지금 점검 기간 안인 게시된 점검 공지(시작 · 종료가 모두 있는 것만)."""
    now = now or _now()
    rows = (await session.execute(
        select(Notice).where(Notice.status == "PUBLISHED", Notice.category == "MAINT",
                             Notice.maint_start.is_not(None), Notice.maint_end.is_not(None),
                             Notice.maint_start <= now, Notice.maint_end > now)
        .order_by(Notice.maint_start))).scalars().all()
    return [NoticeItem.model_validate(r) for r in rows]


async def increment_view(session: AsyncSession, model, row_id: int) -> None:
    await session.execute(update(model).where(model.id == row_id)
                          .values(view_count=model.view_count + 1, updated_at=model.updated_at))


# ====================================================================== 활용 사례

async def _categories(session: AsyncSession) -> tuple[dict[int, tuple[int, int | None, str, int]], list[tuple[int, str]]]:
    """분류 전체 {id: (taxonomy_id, parent_id, name, sort_order)} 와 분류 체계 [(id, name)] — 정렬 순."""
    cats = {r[0]: (r[1], r[2], r[3], r[4]) for r in await session.execute(
        select(Category.id, Category.taxonomy_id, Category.parent_id, Category.name, Category.sort_order))}
    taxes = [(r[0], r[1]) for r in await session.execute(
        select(Taxonomy.id, Taxonomy.name).order_by(Taxonomy.sort_order, Taxonomy.id))]
    return cats, taxes


def _chain(cats: dict, cid: int) -> list[int]:
    """최상위 → 이 분류 id 경로(순환이 있어도 멈춘다). 없는 분류면 []."""
    out: list[int] = []
    seen: set[int] = set()
    cur: int | None = cid
    while cur is not None and cur in cats and cur not in seen:
        seen.add(cur)
        out.append(cur)
        cur = cats[cur][1]
    out.reverse()
    return out


def _category_out(cats: dict, cid: int | None) -> UseCaseCategory | None:
    if cid is None or cid not in cats:
        return None
    return UseCaseCategory(id=cid, name=cats[cid][2], path=" › ".join(cats[x][2] for x in _chain(cats, cid)))


async def _assets_for(session: AsyncSession, ids: Iterable[int]) -> dict[int, list[UseCaseAssetOut]]:
    ids = list(ids)
    if not ids:
        return {}
    rows = (await session.execute(
        select(UseCaseAsset).where(UseCaseAsset.use_case_id.in_(ids))
        .order_by(UseCaseAsset.use_case_id, UseCaseAsset.sort_order, UseCaseAsset.id))).scalars().all()
    ds_ids = {int(a.ref) for a in rows if a.kind == "dataset" and a.ref.isdigit()}
    alive: set[int] = set()
    if ds_ids:
        alive = set((await session.execute(
            select(Dataset.id).where(Dataset.id.in_(ds_ids), Dataset.status != "removed"))).scalars().all())
    out: dict[int, list[UseCaseAssetOut]] = {}
    for a in rows:
        exists = a.kind != "dataset" or (a.ref.isdigit() and int(a.ref) in alive)
        out.setdefault(a.use_case_id, []).append(
            UseCaseAssetOut(kind=a.kind, ref=a.ref, label=a.label, exists=exists))
    return out


def _descendants(cats: dict, root: int) -> set[int]:
    out = {root}
    changed = True
    while changed:
        changed = False
        for cid, (_t, parent, _n, _s) in cats.items():
            if parent in out and cid not in out:
                out.add(cid)
                changed = True
    return out


async def list_use_cases(session: AsyncSession, *, case_type: str | None, categories: list[int], q: str | None,
                         dataset_id: int | None, page: int, page_size: int, include_hidden: bool = False,
                         author: str | None = None, mine_only: bool = False, status: str | None = None) -> UseCasePage:
    """목록 + 유형별 · 업무 분야별 건수. 업무 분야는 첫 분류 체계(정렬 순)의 상위 분류이고, 하위 분류에 든 사례도 센다.

    ``categories`` 는 고른 분류(하위 포함, 여럿이면 OR). 숨긴 사례는 ``include_hidden``(관리 권한)이거나 ``author`` 본인 것만."""
    cats, taxes = await _categories(session)
    vis = [] if include_hidden else [or_(UseCase.status == "PUBLISHED", UseCase.author == author)
                                     if author else UseCase.status == "PUBLISHED"]

    # 건수(검색 조건과 무관 — 선택지 표시용)
    facet_rows = (await session.execute(select(UseCase.case_type, UseCase.category_id).where(*vis))).all()
    type_counts: dict[str, int] = {}
    for t, _c in facet_rows:
        type_counts[t] = type_counts.get(t, 0) + 1
    facets: list[UseCaseFacet] = []
    taxonomy_name = None
    if taxes:
        tax_id, taxonomy_name = taxes[0]
        tops = sorted(((cid, v) for cid, v in cats.items() if v[0] == tax_id and v[1] is None),
                      key=lambda x: (x[1][3], x[1][2]))
        top_of = {}
        for _t, c in facet_rows:
            if c is not None and c in cats:
                chain = _chain(cats, c)
                if chain:
                    top_of.setdefault(chain[0], 0)
                    top_of[chain[0]] += 1
        facets = [UseCaseFacet(id=cid, name=v[2], count=top_of.get(cid, 0)) for cid, v in tops]

    status_rows = await session.execute(select(UseCase.status, func.count()).where(*vis).group_by(UseCase.status))
    status_counts = {st: int(n) for st, n in status_rows.all()}

    conds = list(vis)
    if status:  # 게시 · 숨김으로 좁히기(관리 콘솔 › 포털 운영, TODO-UI-024) — 숨긴 사례는 보이는 사람에게만
        conds.append(UseCase.status == status)
    if mine_only:
        conds.append(UseCase.author == author)
    if case_type:
        conds.append(UseCase.case_type == case_type)
    if categories:
        scope: set[int] = set()
        for c in categories:
            if c in cats:
                scope |= _descendants(cats, c)
        conds.append(UseCase.category_id.in_(scope or {-1}))
    s = _search(q, UseCase.title, UseCase.summary, UseCase.content_plain, UseCase.team)
    if s is not None:
        conds.append(s)
    if dataset_id is not None:
        conds.append(UseCase.id.in_(select(UseCaseAsset.use_case_id)
                                    .where(UseCaseAsset.kind == "dataset", UseCaseAsset.ref == str(dataset_id))))

    total = int((await session.execute(select(func.count()).select_from(UseCase).where(*conds))).scalar() or 0)
    rows = (await session.execute(
        select(UseCase).where(*conds).order_by(UseCase.created_at.desc(), UseCase.id.desc())
        .offset((page - 1) * page_size).limit(page_size))).scalars().all()
    assets = await _assets_for(session, (r.id for r in rows))
    items = []
    for r in rows:
        item = UseCaseItem.model_validate(r, from_attributes=True)
        item.category = _category_out(cats, r.category_id)
        item.assets = assets.get(r.id, [])
        items.append(item)
    return UseCasePage(items=items, total=total, page=page, page_size=page_size, type_counts=type_counts,
                       categories=facets, taxonomy=taxonomy_name, status_counts=status_counts)


async def get_use_case(session: AsyncSession, case_id: int) -> UseCase | None:
    return await session.get(UseCase, case_id)


async def use_case_detail(session: AsyncSession, row: UseCase) -> UseCaseDetail:
    cats, _ = await _categories(session)
    detail = UseCaseDetail.model_validate(row, from_attributes=True)
    detail.category = _category_out(cats, row.category_id)
    detail.assets = (await _assets_for(session, [row.id])).get(row.id, [])
    return detail


async def _validate_category(session: AsyncSession, category_id: int | None) -> None:
    if category_id is None:
        return
    if (await session.get(Category, category_id)) is None:
        raise ValueError("업무 분야로 고른 분류를 찾을 수 없습니다.")


async def _replace_assets(session: AsyncSession, row: UseCase, req: UseCaseUpsert) -> None:
    await session.execute(delete(UseCaseAsset).where(UseCaseAsset.use_case_id == row.id))
    seen: set[tuple[str, str]] = set()
    order = 0
    for a in req.assets:
        key = (a.kind, a.ref.strip())
        if not key[1] or key in seen:
            continue
        if a.kind == "dataset" and not key[1].isdigit():
            raise ValueError("데이터셋은 id 로 넣어 주세요.")
        seen.add(key)
        session.add(UseCaseAsset(use_case_id=row.id, kind=a.kind, ref=key[1],
                                 label=(a.label or "").strip() or None, sort_order=order))
        order += 1


def _apply_use_case(row: UseCase, req: UseCaseUpsert) -> None:
    row.title = req.title
    row.summary = req.summary
    row.content = req.content
    row.content_plain = _plain(req.content)
    row.case_type = req.case_type
    row.category_id = req.category_id
    row.team = req.team
    row.link_url = req.link_url


async def create_use_case(session: AsyncSession, req: UseCaseUpsert, username: str, display: str) -> UseCase:
    await _validate_category(session, req.category_id)
    row = UseCase(author=username, author_name=display, status="PUBLISHED", view_count=0)
    _apply_use_case(row, req)
    session.add(row)
    await session.flush()
    await _replace_assets(session, row, req)
    await session.flush()
    return row


async def update_use_case(session: AsyncSession, row: UseCase, req: UseCaseUpsert) -> UseCase:
    await _validate_category(session, req.category_id)
    _apply_use_case(row, req)
    await _replace_assets(session, row, req)
    await session.flush()
    return row


USE_CASE_COMMENT_TYPE = "use-case"     # 사례 댓글의 entity_type


async def delete_use_case(session: AsyncSession, row: UseCase) -> None:
    """사례와 사용 데이터 · 댓글을 함께 지운다."""
    from app.comments.models import Comment

    await session.execute(delete(Comment).where(Comment.entity_type == USE_CASE_COMMENT_TYPE,
                                                Comment.entity_id == str(row.id)))
    await session.execute(delete(UseCaseAsset).where(UseCaseAsset.use_case_id == row.id))
    await session.delete(row)
    await session.flush()


# ====================================================================== 자주 묻는 질문

async def list_faq(session: AsyncSession, *, categories: list[str], q: str | None,
                   include_unpublished: bool = False) -> tuple[list[Faq], dict[str, int]]:
    """분야 · 검색으로 거른 질문(분야 · 순서 · id 순)과 분야별 건수(거르기 전)."""
    vis = [] if include_unpublished else [Faq.published.is_(True)]
    counts = {c: int(n) for c, n in (await session.execute(
        select(Faq.category, func.count()).where(*vis).group_by(Faq.category))).all()}
    conds = list(vis)
    if categories:
        conds.append(Faq.category.in_(categories))
    s = _search(q, Faq.question, Faq.answer_plain)
    if s is not None:
        conds.append(s)
    rows = (await session.execute(
        select(Faq).where(*conds).order_by(Faq.sort_order, Faq.category, Faq.id))).scalars().all()
    return list(rows), counts


async def get_faq(session: AsyncSession, faq_id: int) -> Faq | None:
    return await session.get(Faq, faq_id)


def _apply_faq(row: Faq, req: FaqUpsert) -> None:
    row.category = req.category
    row.question = req.question
    row.answer = req.answer
    row.answer_plain = _plain(req.answer)
    row.sort_order = req.sort_order
    row.published = req.published


async def create_faq(session: AsyncSession, req: FaqUpsert, username: str) -> Faq:
    row = Faq(author=username, view_count=0)
    _apply_faq(row, req)
    session.add(row)
    await session.flush()
    return row


async def update_faq(session: AsyncSession, row: Faq, req: FaqUpsert) -> Faq:
    _apply_faq(row, req)
    await session.flush()
    return row


async def delete_faq(session: AsyncSession, row: Faq) -> None:
    await session.delete(row)
    await session.flush()


# ====================================================================== 포털 운영(TODO-UI-024 2단계) — 여러 건 처리 · FAQ 순서

async def bulk_notices(session: AsyncSession, ids: list[int], action: str, username: str) -> tuple[int, list[int], int]:
    """공지 여러 건 — 게시 · 초안 · 고정 · 고정 풀기 · 삭제. 게시하면 중요 공지는 알림이 한 번 나간다(낱건 저장과 같다)."""
    done, missing, notified = 0, [], 0
    for nid in dict.fromkeys(ids):
        row = await session.get(Notice, nid)
        if row is None:
            missing.append(nid)
            continue
        if action == "delete":
            await delete_notice(session, row)
        else:
            if action == "publish":
                row.status = "PUBLISHED"
                if row.published_at is None:
                    row.published_at = _now()
            elif action == "draft":
                row.status = "DRAFT"
            elif action in ("pin", "unpin"):
                row.pinned = action == "pin"
            row.updated_by = username
            await session.flush()
            if action == "publish" and await notify_important(session, row):
                notified += 1
        done += 1
    return done, missing, notified


async def bulk_use_cases(session: AsyncSession, ids: list[int], action: str) -> tuple[int, list[int]]:
    """활용 사례 여러 건 — 게시 · 숨김 · 삭제."""
    done, missing = 0, []
    for cid in dict.fromkeys(ids):
        row = await session.get(UseCase, cid)
        if row is None:
            missing.append(cid)
            continue
        if action == "delete":
            await delete_use_case(session, row)
        else:
            row.status = "PUBLISHED" if action == "publish" else "HIDDEN"
            await session.flush()
        done += 1
    return done, missing


async def bulk_faq(session: AsyncSession, ids: list[int], action: str) -> tuple[int, list[int]]:
    """FAQ 여러 건 — 게시 · 내리기 · 삭제."""
    done, missing = 0, []
    for fid in dict.fromkeys(ids):
        row = await session.get(Faq, fid)
        if row is None:
            missing.append(fid)
            continue
        if action == "delete":
            await delete_faq(session, row)
        else:
            row.published = action == "publish"
            await session.flush()
        done += 1
    return done, missing


async def reorder_faq(session: AsyncSession, ids: list[int]) -> tuple[int, list[int]]:
    """받은 순서대로 순서 값을 1, 2, 3 … 으로 다시 매긴다. 목록에 없는 질문은 그 뒤로(원래 순서 유지)."""
    rows = {r.id: r for r in (await session.execute(select(Faq))).scalars().all()}
    missing = [i for i in ids if i not in rows]
    order = [i for i in ids if i in rows]
    rest = sorted((r for i, r in rows.items() if i not in set(order)), key=lambda r: (r.sort_order, r.category, r.id))
    for n, row in enumerate([rows[i] for i in order] + rest, start=1):
        row.sort_order = n
    await session.flush()
    return len(order), missing

