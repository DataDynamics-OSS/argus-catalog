"""사용자 포털(데이터 허브) 검색 — 목업 01 "데이터 목록"의 검색 조건 · 탭 건수 · 정렬 · 카드(TODO-UI-003).

관리 콘솔의 목록 · 통합 검색 API 는 그대로 두고, 포털이 한 번에 쓰는 조회를 여기 모은다.

검색 조건이 종류에 맞지 않으면 그 종류는 결과에서 빠진다 — 예: 분류 체계 · 데이터 소스 유형 · AI-Ready 는 데이터셋에만 있으므로
고르면 API · 모델 · 에이전트는 0건. 형식은 데이터셋(테이블 · 뷰 · 파일 형식)과 API(REST · GraphQL …)에 함께 쓴다.
소유 부서는 데이터셋은 데이터 소스 → 시스템 → 조직으로, API · 에이전트 · MCP 서버는 적힌 부서 이름이 조직 이름과 같은지로 본다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import AccessRequest
from app.agents.models import AIAgent
from app.apis.models import CatalogApi
from app.catalog.models import (
    Category,
    Dataset,
    DatasetCategory,
    DatasetTag,
    Datasource,
    Organization,
    System,
    Tag,
    Taxonomy,
)
from app.core.sql import LIKE_ESCAPE, like_contains
from app.hub.schemas import (
    FacetCategory,
    FacetOrg,
    FacetTaxonomy,
    FacetValue,
    HubAssetItem,
    HubCategoryRef,
    HubDatasetItem,
    HubFacets,
    HubSection,
)
from app.mcp_servers.models import McpServer
from app.models.models import RegisteredModel
from app.oci_hub.models import OciModel
from app.ratings.models import DatasetRating

logger = logging.getLogger(__name__)

TABS = ("all", "dataset", "api", "model", "agent")
TYPES = ("dataset", "api", "model", "agent")
SORTS = ("relevance", "views", "updated", "rating")

# 검색어가 있을 때 연관도 후보로 받는 데이터셋 수 상한
MAX_CANDIDATES = 500
# "전체" 탭에서 종류마다 보이는 카드 수
PREVIEW = 5

API_PROTOCOLS = frozenset({"REST", "GRAPHQL", "GRPC", "SOAP", "WEBHOOK", "ASYNCAPI"})
FORMAT_LABEL = {
    "TABLE": "테이블", "VIEW": "뷰", "MATERIALIZED_VIEW": "구체화 뷰", "EXTERNAL": "외부 테이블",
    "CSV": "CSV", "PARQUET": "Parquet", "JSON": "JSON", "ORC": "ORC", "AVRO": "Avro", "DELTA": "Delta",
    "ICEBERG": "Iceberg", "TEXT": "텍스트", "XLSX": "엑셀",
    "REST": "REST", "GRAPHQL": "GraphQL", "GRPC": "gRPC", "SOAP": "SOAP", "WEBHOOK": "Webhook", "ASYNCAPI": "AsyncAPI",
}
PLATFORM_LABEL = {
    "mysql": "MySQL", "postgresql": "PostgreSQL", "hive": "Hive", "iceberg": "Iceberg", "oracle": "Oracle",
    "kafka": "Kafka", "s3": "S3", "trino": "Trino", "impala": "Impala", "mssql": "SQL Server", "mariadb": "MariaDB",
    "greenplum": "Greenplum", "starrocks": "StarRocks", "hdfs": "HDFS", "federation": "외부 카탈로그",
}

# 포털에 보이는 상태 — 초안 · 폐기는 뺀다
API_VISIBLE = ("published", "deprecated")
AGENT_VISIBLE = ("active", "deprecated")
OCI_HIDDEN = ("draft", "archived")
MLFLOW_HIDDEN = ("deleted", "archived")

# 데이터셋 형식 — 파일 형식(data_format · storage_format)이 있으면 그것, 없으면 테이블 · 뷰 구분
DATASET_FORMAT = func.upper(func.coalesce(
    func.nullif(Dataset.data_format, ""), func.nullif(Dataset.storage_format, ""), Dataset.table_type,
))


def _csv(v: str | None) -> list[str]:
    return [x.strip() for x in (v or "").split(",") if x.strip()]


def _ints(v: str | None) -> frozenset[int]:
    out = set()
    for x in _csv(v):
        try:
            out.add(int(x))
        except ValueError:
            continue
    return frozenset(out)


def format_label(value: str) -> str:
    return FORMAT_LABEL.get(value.upper(), value)


def platform_label(value: str) -> str:
    return PLATFORM_LABEL.get(value.lower(), value)


@dataclass(frozen=True)
class HubFilter:
    """검색어와 검색 조건. 비어 있는 조건은 거르지 않는다."""
    q: str = ""
    types: frozenset[str] = frozenset()
    categories: frozenset[int] = frozenset()
    # 분류 조건의 "none" — 분류가 하나도 없는 데이터셋(분류 조건끼리는 또는)
    uncategorized: bool = False
    platforms: frozenset[str] = frozenset()     # 데이터 소스 유형(소문자)
    formats: frozenset[str] = frozenset()       # 형식(대문자)
    orgs: frozenset[int] = frozenset()          # 조직 id(하위 조직 포함으로 넓혀 쓴다)
    ai_ready: bool = False

    @classmethod
    def from_query(cls, q: str | None, types: str | None, category: str | None, platform: str | None,
                   fmt: str | None, org: str | None, ai_ready: bool) -> "HubFilter":
        return cls(
            q=(q or "").strip(),
            types=frozenset(t for t in _csv(types) if t in TYPES),
            categories=_ints(category),
            uncategorized="none" in _csv(category),
            platforms=frozenset(p.lower() for p in _csv(platform)),
            formats=frozenset(f.upper() for f in _csv(fmt)),
            orgs=_ints(org),
            ai_ready=ai_ready,
        )

    @property
    def dataset_formats(self) -> frozenset[str]:
        return self.formats - API_PROTOCOLS

    @property
    def api_formats(self) -> frozenset[str]:
        return self.formats & API_PROTOCOLS

    def allows(self, kind: str) -> bool:
        """이 종류가 검색 조건을 만족할 수 있는가 — 맞지 않는 조건이 하나라도 있으면 그 종류는 0건."""
        if self.types and kind not in self.types:
            return False
        if kind != "dataset" and (self.categories or self.uncategorized or self.platforms or self.ai_ready):
            return False
        if self.formats:
            if kind == "dataset" and not self.dataset_formats:
                return False
            if kind == "api" and not self.api_formats:
                return False
            if kind in ("model", "agent"):
                return False
        if self.orgs and kind == "model":
            return False  # 모델에는 부서가 없다
        return True


@dataclass
class _OrgScope:
    ids: set[int] = field(default_factory=set)
    names: set[str] = field(default_factory=set)


async def _org_scope(session: AsyncSession, org_ids: frozenset[int]) -> _OrgScope:
    """고른 조직과 그 하위 조직의 id · 이름."""
    if not org_ids:
        return _OrgScope()
    from app.catalog.topology_service import _descendant_org_ids

    ids: set[int] = set(org_ids)
    for oid in org_ids:
        ids |= await _descendant_org_ids(session, oid)
    names = set((await session.execute(select(Organization.name).where(Organization.id.in_(ids)))).scalars())
    return _OrgScope(ids=ids, names=names)


@dataclass(frozen=True)
class _Cat:
    id: int
    taxonomy_id: int
    taxonomy: str
    parent_id: int | None
    name: str


async def _category_index(session: AsyncSession) -> dict[int, _Cat]:
    """분류 전체(분류 체계 이름 포함) — 경로를 만들 때 쓴다. 분류는 많아야 수백 개라 한 번에 읽는다."""
    rows = await session.execute(
        select(Category.id, Category.taxonomy_id, Taxonomy.name, Category.parent_id, Category.name)
        .join(Taxonomy, Taxonomy.id == Category.taxonomy_id)
    )
    return {r[0]: _Cat(*r) for r in rows}


def _category_ref(index: dict[int, _Cat], cid: int) -> HubCategoryRef | None:
    """최상위 → 이 분류 경로. 순환이 있어도 멈춘다."""
    c = index.get(cid)
    if c is None:
        return None
    chain: list[_Cat] = []
    seen: set[int] = set()
    cur: _Cat | None = c
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        chain.append(cur)
        cur = index.get(cur.parent_id) if cur.parent_id is not None else None
    chain.reverse()
    return HubCategoryRef(id=c.id, taxonomy_id=c.taxonomy_id, taxonomy=c.taxonomy,
                          path=[x.name for x in chain], path_ids=[x.id for x in chain])


async def _category_scope(session: AsyncSession, category_ids: frozenset[int]) -> set[int]:
    from app.catalog.taxonomy_service import _descendant_category_ids

    out: set[int] = set(category_ids)
    for cid in category_ids:
        out |= await _descendant_category_ids(session, cid)
    return out


# ---------------------------------------------------------------------------
# 데이터셋
# ---------------------------------------------------------------------------

async def _dataset_ids(session: AsyncSession, f: HubFilter, org: _OrgScope) -> tuple[list[int], dict[int, float]]:
    """조건에 맞는 데이터셋 id 전부와 연관도 점수(검색어가 있을 때)."""
    stmt = (
        select(Dataset.id)
        .join(Datasource, Datasource.id == Dataset.datasource_id)
        .where(Dataset.status != "removed")
    )
    scores: dict[int, float] = {}
    if f.q:
        from app.search import service as search_service

        found = await search_service.hybrid_search(session, f.q, limit=MAX_CANDIDATES, threshold=0.3)
        scores = {ds_id: score for ds_id, score, _ in found}
        if not scores:
            return [], {}
        stmt = stmt.where(Dataset.id.in_(scores.keys()))
    if f.categories or f.uncategorized:
        conds = []
        if f.categories:
            cats = await _category_scope(session, f.categories)
            conds.append(Dataset.id.in_(select(DatasetCategory.dataset_id).where(DatasetCategory.category_id.in_(cats))))
        if f.uncategorized:
            conds.append(Dataset.id.notin_(select(DatasetCategory.dataset_id)))
        stmt = stmt.where(or_(*conds))
    if f.platforms:
        stmt = stmt.where(func.lower(Datasource.type).in_(f.platforms))
    if f.dataset_formats:
        stmt = stmt.where(DATASET_FORMAT.in_(f.dataset_formats))
    if f.orgs:
        stmt = stmt.where(Datasource.system_id.in_(select(System.id).where(System.org_id.in_(org.ids or {-1}))))
    ids = list((await session.execute(stmt)).scalars())
    if f.ai_ready and ids:
        met = await _ai_ready_map(session, ids)
        ids = [i for i in ids if met.get(i)]
    return ids, scores


async def _ai_ready_map(session: AsyncSession, ids: list[int]) -> dict[int, bool]:
    """데이터셋마다 AI-Ready 최소 요건 충족 여부. 판정이 실패하면 모두 False(목록은 그대로 보인다)."""
    if not ids:
        return {}
    from app.catalog import ai_ready_check

    try:
        datasets = list((await session.execute(select(Dataset).where(Dataset.id.in_(ids)))).scalars())
        result = await ai_ready_check.min_requirements_for(session, datasets)
        return {i: bool(r.get("met")) for i, r in result.items()}
    except Exception as e:  # 판정 재료가 빠진 오래된 데이터 등 — 목록을 막지 않는다
        logger.warning("AI-Ready 일괄 판정 실패: %s", e)
        return {}


async def _rating_map(session: AsyncSession, ids: list[int]) -> dict[int, tuple[float, int]]:
    if not ids:
        return {}
    rows = await session.execute(
        select(DatasetRating.dataset_id, func.avg(DatasetRating.rating), func.count())
        .where(DatasetRating.dataset_id.in_(ids)).group_by(DatasetRating.dataset_id)
    )
    return {d: (float(avg), int(n)) for d, avg, n in rows}


async def _sorted_dataset_ids(session: AsyncSession, ids: list[int], scores: dict[int, float], sort: str) -> list[int]:
    """정렬 — 정확도(검색어가 없으면 최신) · 조회수 · 최신 · 평점. 같으면 최신, 이름 순."""
    if not ids:
        return []
    rows = (await session.execute(
        select(Dataset.id, Dataset.view_count, Dataset.updated_at, Dataset.name).where(Dataset.id.in_(ids))
    )).all()
    meta = {r.id: r for r in rows}

    def updated(i: int) -> float:
        u = meta[i].updated_at
        return u.timestamp() if u else 0.0

    if sort == "relevance" and scores:
        key = lambda i: (-scores.get(i, 0.0), -updated(i), meta[i].name)  # noqa: E731
    elif sort == "views":
        key = lambda i: (-(meta[i].view_count or 0), -updated(i), meta[i].name)  # noqa: E731
    elif sort == "rating":
        ratings = await _rating_map(session, ids)
        key = lambda i: (-ratings.get(i, (0.0, 0))[0], -ratings.get(i, (0.0, 0))[1], -updated(i), meta[i].name)  # noqa: E731
    else:
        key = lambda i: (-updated(i), meta[i].name)  # noqa: E731
    return sorted((i for i in ids if i in meta), key=key)


async def _dataset_items(session: AsyncSession, ids: list[int], scores: dict[int, float]) -> list[HubDatasetItem]:
    """카드에 필요한 값을 묶음 조회로 채운다(쪽 하나 분량)."""
    if not ids:
        return []
    from app.search import service as search_service

    base = {r.id: r for r in (await session.execute(
        select(Dataset.id, Dataset.view_count, DATASET_FORMAT.label("fmt")).where(Dataset.id.in_(ids))
    )).all()}

    cats: dict[int, list[str]] = {}
    refs: dict[int, list[HubCategoryRef]] = {}
    index = await _category_index(session)
    for ds_id, cid in await session.execute(
        select(DatasetCategory.dataset_id, Category.id)
        .join(Category, Category.id == DatasetCategory.category_id)
        .join(Taxonomy, Taxonomy.id == Category.taxonomy_id)
        .where(DatasetCategory.dataset_id.in_(ids))
        .order_by(Taxonomy.sort_order, Taxonomy.id, Category.sort_order, Category.name)
    ):
        ref = _category_ref(index, cid)
        if ref is None:
            continue
        cats.setdefault(ds_id, []).append(ref.path[-1])
        refs.setdefault(ds_id, []).append(ref)

    orgs = dict((await session.execute(
        select(Dataset.id, Organization.name)
        .join(Datasource, Datasource.id == Dataset.datasource_id)
        .join(System, System.id == Datasource.system_id)
        .join(Organization, Organization.id == System.org_id)
        .where(Dataset.id.in_(ids))
    )).all())

    tags: dict[int, list[str]] = {}
    for ds_id, name in await session.execute(
        select(DatasetTag.dataset_id, Tag.name).join(Tag, Tag.id == DatasetTag.tag_id)
        .where(DatasetTag.dataset_id.in_(ids)).order_by(Tag.name)
    ):
        tags.setdefault(ds_id, []).append(name)

    requests = dict((await session.execute(
        select(AccessRequest.dataset_id, func.count())
        .where(AccessRequest.dataset_id.in_(ids), AccessRequest.status != "CANCELLED")
        .group_by(AccessRequest.dataset_id)
    )).all())
    ratings = await _rating_map(session, ids)
    ai_ready = await _ai_ready_map(session, ids)

    out: list[HubDatasetItem] = []
    for i in ids:
        s = await search_service._build_dataset_summary(session, i)
        if s is None or i not in base:
            continue
        fmt = base[i].fmt
        rating = ratings.get(i)
        out.append(HubDatasetItem(
            id=i, name=s.name, display_name=s.display_name, summary=s.summary, description=s.description,
            datasource_name=s.datasource_name, datasource_type=s.datasource_type, catalog_name=s.catalog_name,
            format=format_label(fmt) if fmt else None,
            categories=cats.get(i, [])[:3], category_refs=refs.get(i, [])[:3], org_name=orgs.get(i), tags=tags.get(i, [])[:5],
            view_count=base[i].view_count or 0, request_count=int(requests.get(i, 0)),
            rating_avg=round(rating[0], 1) if rating else None, rating_count=rating[1] if rating else 0,
            ai_ready=ai_ready.get(i, False), schema_field_count=s.schema_field_count, updated_at=s.updated_at,
            score=round(scores[i], 4) if i in scores else None,
        ))
    return out


# ---------------------------------------------------------------------------
# 데이터셋 밖의 자산(API · AI 모델 · AI Agent · MCP 서버)
# ---------------------------------------------------------------------------

def _like(q: str, *cols):
    pattern = like_contains(q)
    return or_(*(c.ilike(pattern, escape=LIKE_ESCAPE) for c in cols))


def _tags(v) -> list[str]:
    return [str(t) for t in v][:5] if isinstance(v, list) else []


async def _api_items(session: AsyncSession, f: HubFilter, org: _OrgScope) -> list[HubAssetItem]:
    stmt = select(CatalogApi).where(CatalogApi.status.in_(API_VISIBLE))
    if f.q:
        stmt = stmt.where(_like(f.q, CatalogApi.name, CatalogApi.display_name, CatalogApi.description))
    if f.api_formats:
        stmt = stmt.where(func.upper(CatalogApi.protocol).in_(f.api_formats))
    if f.orgs:
        stmt = stmt.where(CatalogApi.department.in_(org.names or {""}))
    rows = (await session.execute(stmt)).scalars().all()
    return [HubAssetItem(
        kind="api", id=a.id, name=a.name, display_name=a.display_name, description=a.description,
        format=format_label(a.protocol) if a.protocol else None, category=a.category, org_name=a.department,
        owner=a.owner_email, status=a.status, tags=_tags(a.tags), updated_at=a.updated_at,
    ) for a in rows]


async def _model_items(session: AsyncSession, f: HubFilter, allow_mlflow: bool, allow_oci: bool) -> list[HubAssetItem]:
    out: list[HubAssetItem] = []
    if allow_mlflow:
        stmt = select(RegisteredModel).where(RegisteredModel.status.notin_(MLFLOW_HIDDEN))
        if f.q:
            stmt = stmt.where(_like(f.q, RegisteredModel.name, RegisteredModel.description))
        out += [HubAssetItem(
            kind="mlflow", id=m.id, name=m.name, description=m.description, format="MLflow",
            owner=m.owner, status=m.status, updated_at=m.updated_at,
        ) for m in (await session.execute(stmt)).scalars()]
    if allow_oci:
        stmt = select(OciModel).where(OciModel.status.notin_(OCI_HIDDEN))
        if f.q:
            stmt = stmt.where(_like(f.q, OciModel.name, OciModel.display_name, OciModel.description))
        out += [HubAssetItem(
            kind="oci", id=m.id, name=m.name, display_name=m.display_name, description=m.description,
            format="OCI", category=m.task, owner=m.owner, status=m.status, updated_at=m.updated_at,
        ) for m in (await session.execute(stmt)).scalars()]
    return out


async def _agent_items(session: AsyncSession, f: HubFilter, org: _OrgScope,
                       allow_agent: bool, allow_mcp: bool) -> list[HubAssetItem]:
    out: list[HubAssetItem] = []
    for allowed, model, kind in ((allow_agent, AIAgent, "agent"), (allow_mcp, McpServer, "mcp")):
        if not allowed:
            continue
        stmt = select(model).where(model.status.in_(AGENT_VISIBLE))
        if f.q:
            stmt = stmt.where(_like(f.q, model.name, model.display_name, model.description))
        if f.orgs:
            stmt = stmt.where(model.department.in_(org.names or {""}))
        out += [HubAssetItem(
            kind=kind, id=m.id, name=m.name, display_name=m.display_name, description=m.description,
            format="AI Agent" if kind == "agent" else "MCP", category=m.category, org_name=m.department,
            status=m.status, tags=_tags(m.tags), updated_at=m.updated_at,
        ) for m in (await session.execute(stmt)).scalars()]
    return out


def _sort_assets(items: list[HubAssetItem], sort: str) -> list[HubAssetItem]:
    """자산은 조회수 · 평점이 없어 최신순(이름순 보조)으로 늘어놓는다."""
    def key(a: HubAssetItem):
        return (-(a.updated_at.timestamp() if a.updated_at else 0.0), (a.display_name or a.name).lower())
    return sorted(items, key=key)


# ---------------------------------------------------------------------------
# 검색
# ---------------------------------------------------------------------------

@dataclass
class Allowed:
    """메뉴 권한으로 열린 종류."""
    dataset: bool = True
    api: bool = True
    mlflow: bool = True
    oci: bool = True
    agent: bool = True
    mcp: bool = True


async def search(session: AsyncSession, f: HubFilter, *, tab: str, sort: str, page: int, page_size: int,
                 allowed: Allowed) -> dict:
    org = await _org_scope(session, f.orgs)

    ds_ids: list[int] = []
    scores: dict[int, float] = {}
    if allowed.dataset and f.allows("dataset"):
        ds_ids, scores = await _dataset_ids(session, f, org)

    apis = await _api_items(session, f, org) if allowed.api and f.allows("api") else []
    models = await _model_items(session, f, allowed.mlflow, allowed.oci) if f.allows("model") else []
    agents = await _agent_items(session, f, org, allowed.agent, allowed.mcp) if f.allows("agent") else []

    counts = {"dataset": len(ds_ids), "api": len(apis), "model": len(models), "agent": len(agents)}
    counts["all"] = sum(counts.values())

    def window(n: int, kind: str) -> tuple[int, int]:
        """이 종류에서 보일 범위 — 전체 탭은 앞 몇 개, 종류 탭은 그 쪽."""
        if tab == "all":
            return 0, PREVIEW
        if tab != kind:
            return 0, 0
        start = (page - 1) * page_size
        return start, start + page_size

    s, e = window(counts["dataset"], "dataset")
    ds_page = (await _sorted_dataset_ids(session, ds_ids, scores, sort))[s:e] if e > s else []
    sections = {"datasets": HubSection(total=counts["dataset"], items=await _dataset_items(session, ds_page, scores))}
    for key, kind, items in (("apis", "api", apis), ("models", "model", models), ("agents", "agent", agents)):
        s, e = window(len(items), kind)
        sections[key] = HubSection(total=len(items), items=_sort_assets(items, sort)[s:e] if e > s else [])
    return {"counts": counts, **sections}


# ---------------------------------------------------------------------------
# 검색 조건 선택지
# ---------------------------------------------------------------------------

async def facets(session: AsyncSession, *, include_api: bool) -> HubFacets:
    active = Dataset.status != "removed"

    # 분류마다 하위 분류까지 합친 데이터셋 수 — 한 데이터셋이 여러 하위 분류에 있어도 한 번
    index = await _category_index(session)
    members: dict[int, set[int]] = {}
    for cid, ds_id in await session.execute(
        select(DatasetCategory.category_id, DatasetCategory.dataset_id)
        .join(Dataset, Dataset.id == DatasetCategory.dataset_id).where(active)
    ):
        ref = _category_ref(index, cid)
        for anc in (ref.path_ids if ref else [cid]):
            members.setdefault(anc, set()).add(ds_id)
    cat_counts = {cid: len(ds) for cid, ds in members.items()}
    dataset_total = int((await session.execute(select(func.count()).select_from(Dataset).where(active))).scalar_one())
    categorized = int((await session.execute(
        select(func.count(func.distinct(DatasetCategory.dataset_id)))
        .join(Dataset, Dataset.id == DatasetCategory.dataset_id).where(active)
    )).scalar_one())
    taxonomies: list[FacetTaxonomy] = []
    tax_rows = (await session.execute(select(Taxonomy).order_by(Taxonomy.sort_order, Taxonomy.name))).scalars().all()
    for t in tax_rows:
        cats = (await session.execute(
            select(Category).where(Category.taxonomy_id == t.id).order_by(Category.sort_order, Category.name)
        )).scalars().all()
        taxonomies.append(FacetTaxonomy(id=t.id, name=t.name, categories=[
            FacetCategory(id=c.id, name=c.name, parent_id=c.parent_id, count=int(cat_counts.get(c.id, 0)),
                          description=c.description) for c in cats
        ]))

    platforms = [
        FacetValue(value=p.lower(), label=platform_label(p), count=int(n))
        for p, n in (await session.execute(
            select(Datasource.type, func.count()).join(Dataset, Dataset.datasource_id == Datasource.id)
            .where(active).group_by(Datasource.type).order_by(func.count().desc())
        )).all()
    ]

    fmt_rows = (await session.execute(
        select(DATASET_FORMAT, func.count()).where(active, DATASET_FORMAT.isnot(None))
        .group_by(DATASET_FORMAT).order_by(func.count().desc())
    )).all()
    formats = [FacetValue(value=v, label=format_label(v), count=int(n)) for v, n in fmt_rows if v]
    if include_api:
        api_rows = (await session.execute(
            select(func.upper(CatalogApi.protocol), func.count())
            .where(CatalogApi.status.in_(API_VISIBLE), CatalogApi.protocol.isnot(None))
            .group_by(func.upper(CatalogApi.protocol)).order_by(func.count().desc())
        )).all()
        formats += [FacetValue(value=v, label=format_label(v), count=int(n)) for v, n in api_rows if v]

    orgs = [FacetOrg(id=o.id, name=o.name, parent_id=o.parent_id) for o in (await session.execute(
        select(Organization).order_by(Organization.sort_order, Organization.name)
    )).scalars()]

    return HubFacets(taxonomies=taxonomies, platforms=platforms, formats=formats, orgs=orgs,
                     uncategorized=max(0, dataset_total - categorized), dataset_total=dataset_total)


# ---------------------------------------------------------------------------
# 조회수
# ---------------------------------------------------------------------------

# 같은 사람이 같은 데이터셋을 이 시간 안에 다시 열면 세지 않는다(프로세스 메모리 — 워커마다 따로 센다)
VIEW_DEDUPE_SECONDS = 30 * 60
_recent_views: dict[tuple[str, int], float] = {}
_MAX_RECENT = 50_000


def should_count_view(viewer: str, dataset_id: int, now: float) -> bool:
    """중복 조회를 거른다. 오래된 기록은 넘치기 전에 지운다."""
    key = (viewer, dataset_id)
    last = _recent_views.get(key)
    if last is not None and now - last < VIEW_DEDUPE_SECONDS:
        return False
    if len(_recent_views) >= _MAX_RECENT:
        cutoff = now - VIEW_DEDUPE_SECONDS
        for k in [k for k, t in _recent_views.items() if t < cutoff]:
            del _recent_views[k]
        if len(_recent_views) >= _MAX_RECENT:
            _recent_views.clear()
    _recent_views[key] = now
    return True


async def increment_view(session: AsyncSession, dataset_id: int) -> int | None:
    """조회수 1 올리기 — 수정일(updated_at)은 그대로 둔다. 데이터셋이 없으면 None."""
    result = await session.execute(
        update(Dataset)
        .where(Dataset.id == dataset_id, Dataset.status != "removed")
        .values(view_count=func.coalesce(Dataset.view_count, 0) + 1, updated_at=Dataset.updated_at)
        .returning(Dataset.view_count)
    )
    row = result.first()
    return int(row[0]) if row else None

