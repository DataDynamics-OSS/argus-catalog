"""마이페이지 — 관심 데이터 · 내가 소유한 데이터(TODO-UI-008, 목업 13 · 14).

- 관심 데이터: 데이터셋 · 오픈 API · MLflow 모델 · AI 에이전트를 담고 마이페이지에서 모아 본다.
  대상이 지워졌으면 목록을 읽을 때 담은 기록도 지운다.
- 내가 소유한 데이터: 생성자이거나 소유자 목록에 오른 데이터셋(``owned_dataset_ids``)마다 품질 점수 · AI-Ready ·
  이용 권한 보유자 수 · 평점 · 처리할 신고 · 최근 7일 이용 신청을 한 번에 모은다(내 데이터 관리 홈 · 소유 데이터 표).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import AccessRequest, DatasetGrant
from app.agents.models import AIAgent
from app.apis.models import CatalogApi
from app.catalog.dataset_owner import owned_dataset_ids
from app.catalog.models import Dataset, Datasource
from app.comments.models import Comment
from app.comments.service import OPEN_STATUSES, REPORT_CATEGORIES
from app.hub.models import UserFavorite
from app.models.models import RegisteredModel
from app.quality.models import QualityScore

FAVORITE_TYPES = ("dataset", "api", "model", "agent")
MAX_FAVORITES = 500
MAX_OWNED = 300
WEEK = timedelta(days=7)


@dataclass
class _Target:
    model: type
    key_col: object
    name_cols: tuple


def _target(kind: str) -> _Target:
    if kind == "dataset":
        return _Target(Dataset, Dataset.id, (Dataset.display_name, Dataset.name))
    if kind == "api":
        return _Target(CatalogApi, CatalogApi.name, (CatalogApi.display_name, CatalogApi.name))
    if kind == "model":
        return _Target(RegisteredModel, RegisteredModel.name, (RegisteredModel.name, RegisteredModel.name))
    if kind == "agent":
        return _Target(AIAgent, AIAgent.name, (AIAgent.display_name, AIAgent.name))
    raise HTTPException(status_code=422, detail=f"관심 데이터 종류가 아닙니다: {kind}")


async def _resolve(session: AsyncSession, kind: str, keys: list[str]) -> dict[str, dict]:
    """종류마다 키 → {name, description, updated_at}. 없거나(지워짐) 데이터셋이 removed 면 빠진다."""
    t = _target(kind)
    vals = [int(k) for k in keys if k.isdigit()] if kind == "dataset" else list(keys)
    if not vals:
        return {}
    cols = [t.key_col, *t.name_cols, t.model.description, t.model.updated_at]
    stmt = select(*cols).where(t.key_col.in_(vals))
    if kind == "dataset":
        stmt = stmt.where(Dataset.status != "removed")
    elif kind == "model":
        stmt = stmt.where(RegisteredModel.status != "deleted")
    out = {}
    for key, label, name, desc, updated in (await session.execute(stmt)).all():
        out[str(key)] = {"name": label or name, "description": desc, "updated_at": updated}
    return out


async def list_favorites(session: AsyncSession, username: str, kinds: tuple[str, ...] = FAVORITE_TYPES) -> list[dict]:
    """담은 순서 역순. kinds 는 메뉴 권한으로 볼 수 있는 종류 — 막힌 종류는 지우지 않고 감춘다."""
    rows = list((await session.execute(
        select(UserFavorite).where(UserFavorite.username == username, UserFavorite.target_type.in_(kinds)).order_by(UserFavorite.created_at.desc(), UserFavorite.id.desc())
    )).scalars())
    found: dict[tuple[str, str], dict] = {}
    for kind in kinds:
        keys = [r.target_key for r in rows if r.target_type == kind]
        if keys:
            for k, v in (await _resolve(session, kind, keys)).items():
                found[(kind, k)] = v
    gone = [r.id for r in rows if (r.target_type, r.target_key) not in found]
    if gone:
        await session.execute(delete(UserFavorite).where(UserFavorite.id.in_(gone)))
        await session.commit()
    return [
        {"target_type": r.target_type, "target_key": r.target_key, "created_at": r.created_at, **found[(r.target_type, r.target_key)]}
        for r in rows if (r.target_type, r.target_key) in found
    ]


async def is_favorite(session: AsyncSession, username: str, kind: str, key: str) -> bool:
    _target(kind)
    return (await session.execute(select(UserFavorite.id).where(
        UserFavorite.username == username, UserFavorite.target_type == kind, UserFavorite.target_key == key))).first() is not None


async def add_favorite(session: AsyncSession, username: str, kind: str, key: str) -> None:
    if not await _resolve(session, kind, [key]):
        raise HTTPException(status_code=404, detail="대상을 찾을 수 없습니다.")
    if await is_favorite(session, username, kind, key):
        return
    count = (await session.execute(select(func.count()).select_from(UserFavorite).where(UserFavorite.username == username))).scalar_one()
    if count >= MAX_FAVORITES:
        raise HTTPException(status_code=409, detail=f"관심 데이터는 {MAX_FAVORITES}개까지 담을 수 있습니다.")
    session.add(UserFavorite(username=username, target_type=kind, target_key=key))
    await session.commit()


async def remove_favorite(session: AsyncSession, username: str, kind: str, key: str) -> None:
    _target(kind)
    await session.execute(delete(UserFavorite).where(
        UserFavorite.username == username, UserFavorite.target_type == kind, UserFavorite.target_key == key))
    await session.commit()


# ---------------------------------------------------------------------------- 내가 소유한 데이터

async def owned_count(session: AsyncSession, username: str) -> int:
    """소유 데이터셋 수(지워진 것 빼고) — 마이페이지 왼쪽 메뉴에서 "내 데이터 관리"를 보일지 정한다."""
    ids = await owned_dataset_ids(session, username)
    if not ids:
        return 0
    return int((await session.execute(
        select(func.count()).select_from(Dataset).where(Dataset.id.in_(ids), Dataset.status != "removed"))).scalar_one())


async def owned_datasets(session: AsyncSession, username: str) -> dict:
    """소유 데이터셋 표 — 이름순, 최대 MAX_OWNED 건(total 은 전체 수)."""
    ids = await owned_dataset_ids(session, username)
    if not ids:
        return {"items": [], "total": 0}
    rows = (await session.execute(
        select(Dataset.id, Dataset.name, Dataset.display_name, Dataset.updated_at, Datasource.type)
        .join(Datasource, Datasource.id == Dataset.datasource_id)
        .where(Dataset.id.in_(ids), Dataset.status != "removed")
        .order_by(func.coalesce(Dataset.display_name, Dataset.name))
    )).all()
    total = len(rows)
    rows = rows[:MAX_OWNED]
    sel = [r.id for r in rows]

    # 최근 품질 점수 — 데이터셋마다 가장 늦은 scored_at
    latest = select(QualityScore.dataset_id, func.max(QualityScore.id).label("mid")).where(
        QualityScore.dataset_id.in_(sel)).group_by(QualityScore.dataset_id).subquery()
    quality = {d: (float(s), int(f or 0)) for d, s, f in (await session.execute(
        select(QualityScore.dataset_id, QualityScore.score, QualityScore.failed_rules)
        .join(latest, and_(latest.c.dataset_id == QualityScore.dataset_id, latest.c.mid == QualityScore.id))
    )).all()}
    holders = dict((await session.execute(
        select(DatasetGrant.dataset_id, func.count(func.distinct(DatasetGrant.grantee)))
        .where(DatasetGrant.dataset_id.in_(sel), DatasetGrant.status == "ACTIVE").group_by(DatasetGrant.dataset_id)
    )).all())
    since = datetime.now(UTC) - WEEK
    week = dict((await session.execute(
        select(AccessRequest.dataset_id, func.count()).where(AccessRequest.dataset_id.in_(sel), AccessRequest.created_at >= since)
        .group_by(AccessRequest.dataset_id)
    )).all())
    reports = dict((await session.execute(
        select(Comment.entity_id, func.count()).where(
            Comment.entity_type == "dataset", Comment.entity_id.in_([str(i) for i in sel]), Comment.parent_id.is_(None),
            Comment.is_deleted.is_(False), Comment.category.in_(REPORT_CATEGORIES), Comment.status.in_(OPEN_STATUSES))
        .group_by(Comment.entity_id)
    )).all())
    from app.hub.service import _ai_ready_map, _rating_map

    ai = await _ai_ready_map(session, sel)
    ratings = await _rating_map(session, sel)
    items = []
    for r in rows:
        q = quality.get(r.id)
        rt = ratings.get(r.id)
        items.append({
            "id": r.id, "name": r.name, "display_name": r.display_name, "datasource_type": r.type, "updated_at": r.updated_at,
            "quality_score": q[0] if q else None, "quality_failed": q[1] if q else 0, "ai_ready": bool(ai.get(r.id)),
            "holders": int(holders.get(r.id, 0)), "rating_avg": rt[0] if rt else None, "rating_count": rt[1] if rt else 0,
            "open_reports": int(reports.get(str(r.id), 0)), "week_requests": int(week.get(r.id, 0)),
        })
    return {"items": items, "total": total}
