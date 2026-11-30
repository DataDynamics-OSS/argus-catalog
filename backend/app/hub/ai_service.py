# SPDX-License-Identifier: Apache-2.0
"""사용자 포털 "AI 모델·에이전트" 목록 — MLflow · OCI 모델 · AI Agent · MCP 서버 검색 · 필터(TODO-UI-006).

설계: design/user-portal/ai-catalog.md. 자산은 수백~수천 건이라 종류마다 한 번 읽고, 숫자(버전 · 내려받기 · 도구 · 리소스 ·
데이터 접근)는 종류마다 GROUP BY 한 번으로 붙인 뒤 메모리에서 거르고 센다(데이터 목록의 자산 처리와 같은 방식).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import AIAgent, AIAgentDataAccess, AIAgentTool
from app.hub.schemas import HubAiCard, HubAiFacetValue, HubAiSearchResponse
from app.hub.service import AGENT_VISIBLE, MLFLOW_HIDDEN, OCI_HIDDEN
from app.mcp_servers.models import McpServer, McpServerResource, McpServerTool
from app.models.models import ModelCard, ModelDownloadLog, ModelVersion, RegisteredModel
from app.oci_hub.models import OciModel, OciModelDownloadLog

KINDS = ("mlflow", "oci", "agent", "mcp")
TABS = ("all", *KINDS)
SORTS = ("updated", "name", "downloads")

# 필터 키 → 그 필터가 뜻이 있는 종류(다른 종류 카드는 그 필터를 고르면 빠진다)
FACETS: dict[str, tuple[str, ...]] = {
    "dept": KINDS,
    "category": KINDS,
    "stage": ("mlflow",),
    "status": ("oci", "agent", "mcp"),
    "framework": KINDS,
    "license": ("mlflow", "oci", "mcp"),
    "risk": ("agent",),
    "autonomy": ("agent",),
}


@dataclass(frozen=True)
class AiFilter:
    q: str = ""
    picked: dict[str, frozenset[str]] = field(default_factory=dict)

    @classmethod
    def from_query(cls, q: str | None, **values: str | None) -> AiFilter:
        picked = {}
        for key, raw in values.items():
            if key in FACETS and raw:
                vals = frozenset(v.strip() for v in raw.split(",") if v.strip())
                if vals:
                    picked[key] = vals
        return cls(q=(q or "").strip(), picked=picked)


def _norm(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


def _attr(card: HubAiCard, key: str) -> str | None:
    return {
        "dept": card.department, "category": card.category, "stage": card.stage, "status": card.status,
        "framework": card.framework, "license": card.license, "risk": card.risk_tier, "autonomy": card.autonomy_level,
    }[key]


def _matches_q(card: HubAiCard, q: str) -> bool:
    if not q:
        return True
    needle = q.lower()
    hay = (card.name, card.display_name, card.description, card.department, card.category, card.framework, *card.tags)
    return any(needle in h.lower() for h in hay if h)


def _passes(card: HubAiCard, f: AiFilter, skip: str | None = None) -> bool:
    if not _matches_q(card, f.q):
        return False
    for key, vals in f.picked.items():
        if key == skip:
            continue
        if card.kind not in FACETS[key] or _attr(card, key) not in vals:
            return False
    return True


def _sort(cards: list[HubAiCard], sort: str) -> list[HubAiCard]:
    def label(c: HubAiCard) -> str:
        return (c.display_name or c.name).lower()

    def ts(c: HubAiCard) -> float:
        return c.updated_at.timestamp() if isinstance(c.updated_at, datetime) else 0.0

    if sort == "name":
        return sorted(cards, key=label)
    if sort == "downloads":
        return sorted(cards, key=lambda c: (-(c.downloads or 0), -ts(c), label(c)))
    return sorted(cards, key=lambda c: (-ts(c), label(c)))


# --------------------------------------------------------------------------- 종류별 읽기

async def _counts(session: AsyncSession, col, key, where=None) -> dict:
    stmt = select(key, func.count(col)).group_by(key)
    if where is not None:
        stmt = stmt.where(where)
    return {k: int(n) for k, n in (await session.execute(stmt)).all()}


async def _user_departments(session: AsyncSession, usernames: Iterable[str | None]) -> dict[str, str]:
    names = {u for u in usernames if u}
    if not names:
        return {}
    from app.usermgr.models import ArgusUser

    rows = await session.execute(select(ArgusUser.username, ArgusUser.department).where(ArgusUser.username.in_(names)))
    return {u: d for u, d in rows.all() if d}


async def _mlflow_cards(session: AsyncSession) -> list[HubAiCard]:
    models = (await session.execute(
        select(RegisteredModel).where(RegisteredModel.status.notin_(MLFLOW_HIDDEN)))).scalars().all()
    if not models:
        return []
    ids = [m.id for m in models]
    cards = {c.model_id: c for c in (await session.execute(select(ModelCard).where(ModelCard.model_id.in_(ids)))).scalars()}
    versions = await _counts(session, ModelVersion.id, ModelVersion.model_id, ModelVersion.model_id.in_(ids))
    # 최신 버전의 단계 — 버전 번호가 가장 큰 것
    latest = {}
    for mid, ver, stage in (await session.execute(
            select(ModelVersion.model_id, ModelVersion.version, ModelVersion.stage).where(ModelVersion.model_id.in_(ids)))).all():
        if mid not in latest or ver > latest[mid][0]:
            latest[mid] = (ver, stage)
    downloads = await _counts(session, ModelDownloadLog.id, ModelDownloadLog.model_name,
                              ModelDownloadLog.model_name.in_([m.name for m in models]))
    depts = await _user_departments(session, (m.owner for m in models))
    out = []
    for m in models:
        card = cards.get(m.id)
        ver, stage = latest.get(m.id, (None, None))
        out.append(HubAiCard(
            kind="mlflow", id=m.id, name=m.name, description=m.description, owner=m.owner,
            department=depts.get(m.owner or ""), category=None, status=m.status,
            stage=(stage or "NONE").upper() if ver is not None else None,
            framework=_norm(card.framework) if card else None, license=_norm(card.license) if card else None,
            latest_version=str(ver) if ver is not None else None, versions=versions.get(m.id, 0),
            downloads=downloads.get(m.name, 0), updated_at=m.updated_at,
        ))
    return out


async def _oci_cards(session: AsyncSession) -> list[HubAiCard]:
    models = (await session.execute(select(OciModel).where(OciModel.status.notin_(OCI_HIDDEN)))).scalars().all()
    if not models:
        return []
    from app.oci_hub.models import OciModelVersion

    ids = [m.id for m in models]
    latest = {mid: v for mid, v in (await session.execute(
        select(OciModelVersion.model_id, func.max(OciModelVersion.version))
        .where(OciModelVersion.model_id.in_(ids)).group_by(OciModelVersion.model_id))).all()}
    logged = await _counts(session, OciModelDownloadLog.id, OciModelDownloadLog.model_name,
                           OciModelDownloadLog.model_name.in_([m.name for m in models]))
    depts = await _user_departments(session, (m.owner for m in models))
    return [HubAiCard(
        kind="oci", id=m.id, name=m.name, display_name=m.display_name, description=m.description, owner=m.owner,
        department=depts.get(m.owner or ""), category=_norm(m.task), status=m.status,
        framework=_norm(m.framework), license=_norm(m.license),
        latest_version=str(latest[m.id]) if latest.get(m.id) is not None else None,
        versions=m.version_count or 0, downloads=max(m.download_count or 0, logged.get(m.name, 0)), updated_at=m.updated_at,
    ) for m in models]


async def _agent_cards(session: AsyncSession) -> list[HubAiCard]:
    agents = (await session.execute(select(AIAgent).where(AIAgent.status.in_(AGENT_VISIBLE)))).scalars().all()
    if not agents:
        return []
    ids = [a.id for a in agents]
    tools = await _counts(session, AIAgentTool.id, AIAgentTool.agent_id, AIAgentTool.agent_id.in_(ids))
    data = await _counts(session, AIAgentDataAccess.id, AIAgentDataAccess.agent_id, AIAgentDataAccess.agent_id.in_(ids))
    return [HubAiCard(
        kind="agent", id=a.id, name=a.name, display_name=a.display_name, description=a.description, owner=a.owner_email,
        department=_norm(a.department), category=_norm(a.category), status=a.status, framework=_norm(a.framework),
        latest_version=_norm(a.version), tools=tools.get(a.id, 0), data_access=data.get(a.id, 0),
        risk_tier=_norm(a.risk_tier), autonomy_level=_norm(a.autonomy_level),
        tags=[str(t) for t in a.tags][:5] if isinstance(a.tags, list) else [], updated_at=a.updated_at,
    ) for a in agents]


async def _mcp_cards(session: AsyncSession) -> list[HubAiCard]:
    servers = (await session.execute(select(McpServer).where(McpServer.status.in_(AGENT_VISIBLE)))).scalars().all()
    if not servers:
        return []
    ids = [s.id for s in servers]
    tools = await _counts(session, McpServerTool.id, McpServerTool.mcp_server_id,
                          McpServerTool.mcp_server_id.in_(ids) & McpServerTool.removed_at.is_(None))
    resources = await _counts(session, McpServerResource.id, McpServerResource.mcp_server_id,
                              McpServerResource.mcp_server_id.in_(ids) & McpServerResource.removed_at.is_(None))
    return [HubAiCard(
        kind="mcp", id=s.id, name=s.name, display_name=s.display_name, description=s.description, owner=s.owner_email,
        department=_norm(s.department), category=_norm(s.category), status=s.status, framework=_norm(s.framework),
        license=_norm(s.license), latest_version=_norm(s.version), tools=tools.get(s.id, 0), resources=resources.get(s.id, 0),
        transports=[str(t) for t in s.supported_transports] if isinstance(s.supported_transports, list) else [],
        tags=[str(t) for t in s.tags][:5] if isinstance(s.tags, list) else [], updated_at=s.updated_at,
    ) for s in servers]


_LOADERS = {"mlflow": _mlflow_cards, "oci": _oci_cards, "agent": _agent_cards, "mcp": _mcp_cards}


# --------------------------------------------------------------------------- 검색

def facet_values(cards: list[HubAiCard], f: AiFilter, tab: str) -> dict[str, list[HubAiFacetValue]]:
    """필터마다 값과 건수 — 지금 탭 · 검색어 · 다른 필터를 적용한 건수(자기 필터는 빼고 센다). 이 탭에 뜻 없는 필터는 뺀다."""
    out: dict[str, list[HubAiFacetValue]] = {}
    for key, kinds in FACETS.items():
        if tab != "all" and tab not in kinds:
            continue
        counter: Counter[str] = Counter()
        for c in cards:
            if (tab == "all" or c.kind == tab) and c.kind in kinds and _passes(c, f, skip=key):
                v = _attr(c, key)
                if v:
                    counter[v] += 1
        for v in f.picked.get(key, ()):   # 고른 값은 0건이어도 보여야 지울 수 있다
            counter.setdefault(v, 0)
        if counter:
            out[key] = [HubAiFacetValue(value=v, count=n) for v, n in sorted(counter.items(), key=lambda x: (-x[1], x[0].lower()))]
    return out


async def search(session: AsyncSession, f: AiFilter, *, tab: str, sort: str, page: int, page_size: int,
                 allowed: Iterable[str]) -> HubAiSearchResponse:
    kinds = [k for k in KINDS if k in set(allowed)]
    cards: list[HubAiCard] = []
    for k in kinds:
        cards += await _LOADERS[k](session)
    if tab != "all" and tab not in kinds:
        tab = "all"
    matched = [c for c in cards if _passes(c, f)]
    counts = {"all": len(matched), **{k: sum(1 for c in matched if c.kind == k) for k in kinds}}
    in_tab = _sort([c for c in matched if tab == "all" or c.kind == tab], sort)
    start = (page - 1) * page_size
    return HubAiSearchResponse(
        tab=tab, sort=sort, page=page, page_size=page_size, kinds=kinds, counts=counts, total=len(in_tab),
        items=in_tab[start:start + page_size], facets=facet_values(cards, f, tab),
    )
