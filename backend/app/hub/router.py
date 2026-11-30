"""사용자 포털(데이터 허브) API — 데이터 목록 검색 · 검색 조건 선택지 · 데이터셋 조회수(TODO-UI-003).

관리 콘솔의 목록 · 통합 검색과 같은 메뉴 권한을 따른다 — 막힌 메뉴의 종류는 0건으로 돌려준다.
"""

import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser, OptionalUser
from app.core.database import get_session
from app.embedding.registry import get_provider
from app.hub import ai_service, mine, service
from app.hub.schemas import (
    FavoriteItem,
    FavoriteState,
    HubAiSearchResponse,
    HubFacets,
    HubSearchResponse,
    OwnedDatasetPage,
)
from app.permissions.router import check_menu

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/hub", tags=["hub"])


async def _allowed(session: AsyncSession, current) -> service.Allowed:
    return service.Allowed(
        dataset=await check_menu(session, current, "datasets"),
        api=await check_menu(session, current, "apis"),
        mlflow=await check_menu(session, current, "models"),
        oci=await check_menu(session, current, "oci-hub"),
        agent=await check_menu(session, current, "ai-agents"),
        mcp=await check_menu(session, current, "mcp-servers"),
    )


@router.get("/search", response_model=HubSearchResponse)
async def hub_search(
    current: OptionalUser,
    q: str | None = Query(None, max_length=500, description="검색어 — 데이터셋은 키워드(+임베딩이 있으면 의미) 검색"),
    tab: str = Query("all", pattern="^(all|dataset|api|model|agent)$",
                     description="all 이면 종류마다 앞 몇 건, 종류를 고르면 그 종류만 쪽 단위로"),
    types: str | None = Query(None, max_length=100, description="자산 유형(dataset,api,model,agent 쉼표) — 비면 모두"),
    category: str | None = Query(None, max_length=2000, description="분류 id(쉼표) — 하위 분류 포함, 데이터셋만"),
    platform: str | None = Query(None, max_length=500, description="데이터 소스 유형(쉼표, 예: mysql,hive) — 데이터셋만"),
    format: str | None = Query(None, max_length=500, description="형식(쉼표, 예: TABLE,CSV,REST) — 데이터셋 · API"),
    org: str | None = Query(None, max_length=500, description="소유 부서(조직 id 쉼표) — 하위 조직 포함"),
    ai_ready: bool = Query(False, description="AI-Ready 최소 요건을 충족한 데이터셋만"),
    sort: str = Query("relevance", pattern="^(relevance|views|updated|rating)$",
                      description="정확도(검색어가 없으면 최신) · 조회수 · 최신 · 평점(데이터셋만, 다른 자산은 최신순)"),
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
):
    """포털 데이터 목록 — 검색 조건 · 자산 유형별 건수 · 정렬 · 쪽."""
    f = service.HubFilter.from_query(q, types, category, platform, format, org, ai_ready)
    logger.info("GET /hub/search: q='%s' tab=%s sort=%s page=%d filter=%s", f.q, tab, sort, page, f)
    allowed = await _allowed(session, current)
    result = await service.search(session, f, tab=tab, sort=sort, page=page, page_size=page_size, allowed=allowed)
    provider = await get_provider() if f.q else None
    return HubSearchResponse(
        query=f.q, tab=tab, sort=sort, page=page, page_size=page_size,
        provider=provider.provider_name() if provider else None, **result,
    )


@router.get("/search/facets", response_model=HubFacets)
async def hub_search_facets(current: OptionalUser, session: AsyncSession = Depends(get_session)):
    """검색 조건 선택지 — 분류 체계 · 데이터 소스 유형 · 형식 · 소유 부서(값마다 건수)."""
    return await service.facets(session, include_api=await check_menu(session, current, "apis"))


@router.post("/datasets/{dataset_id}/view")
async def record_dataset_view(dataset_id: int, request: Request, current: OptionalUser,
                              session: AsyncSession = Depends(get_session)):
    """데이터셋 상세를 열었음을 센다(포털 · 관리 콘솔 상세가 부른다). 같은 사람이 30분 안에 다시 열면 세지 않는다."""
    if not await check_menu(session, current, "datasets"):
        raise HTTPException(status_code=403, detail="데이터셋 메뉴 권한이 없습니다.")
    viewer = current.username if current else f"ip:{request.client.host if request.client else '-'}"
    if not service.should_count_view(viewer, dataset_id, time.monotonic()):
        return {"counted": False}
    count = await service.increment_view(session, dataset_id)
    if count is None:
        raise HTTPException(status_code=404, detail="데이터셋을 찾을 수 없습니다.")
    await session.commit()
    return {"counted": True, "view_count": count}


@router.get("/ai/search", response_model=HubAiSearchResponse)
async def hub_ai_search(
    current: OptionalUser,
    tab: str = Query("all", description="all · mlflow · oci · agent · mcp"),
    q: str | None = Query(None, max_length=200),
    dept: str | None = Query(None, description="소유 부서(쉼표로 여럿)"),
    category: str | None = Query(None, description="분류 — Agent · MCP category, OCI task"),
    stage: str | None = Query(None, description="MLflow 최신 버전 단계"),
    status: str | None = Query(None, description="OCI · Agent · MCP 상태"),
    framework: str | None = None,
    license: str | None = None,  # noqa: A002 — 쿼리 이름
    risk: str | None = Query(None, description="Agent 위험 등급"),
    autonomy: str | None = Query(None, description="Agent 자율 수준"),
    sort: str = Query("updated", description="updated · name · downloads"),
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    """AI 모델·에이전트 목록(TODO-UI-006) — 종류별 건수 · 카드 · 필터 값과 건수. 메뉴 권한이 막힌 종류는 빠진다."""
    allowed = await _allowed(session, current)
    kinds = [k for k in ai_service.KINDS if getattr(allowed, k)]
    f = ai_service.AiFilter.from_query(q, dept=dept, category=category, stage=stage, status=status, framework=framework,
                                       license=license, risk=risk, autonomy=autonomy)
    return await ai_service.search(
        session, f, tab=tab if tab in ai_service.TABS else "all", sort=sort if sort in ai_service.SORTS else "updated",
        page=page, page_size=page_size, allowed=kinds)


# ---------------------------------------------------------------------------- 마이페이지(TODO-UI-008)

def _person(current) -> str:
    """사람만 — API 키는 개인 화면을 쓰지 않는다."""
    if getattr(current, "api_key_id", None):
        raise HTTPException(status_code=403, detail="API 키로는 쓸 수 없습니다.")
    return current.username


async def _favorite_kinds(session: AsyncSession, current) -> tuple[str, ...]:
    a = await _allowed(session, current)
    allowed = {"dataset": a.dataset, "api": a.api, "model": a.mlflow, "agent": a.agent}
    return tuple(k for k in mine.FAVORITE_TYPES if allowed[k])


@router.get("/me/favorites", response_model=list[FavoriteItem])
async def my_favorites(current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """관심 데이터 — 최근에 담은 순. 메뉴 권한이 막힌 종류는 보이지 않는다."""
    return await mine.list_favorites(session, _person(current), await _favorite_kinds(session, current))


@router.get("/me/favorites/{target_type}/{target_key}", response_model=FavoriteState)
async def favorite_state(target_type: str, target_key: str, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    return {"favorite": await mine.is_favorite(session, _person(current), target_type, target_key)}


@router.put("/me/favorites/{target_type}/{target_key}", response_model=FavoriteState)
async def add_favorite(target_type: str, target_key: str, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """관심 데이터에 담기(이미 있으면 그대로). 대상이 없거나 그 종류의 메뉴 권한이 없으면 404 · 403."""
    who = _person(current)
    if target_type in mine.FAVORITE_TYPES and target_type not in await _favorite_kinds(session, current):
        raise HTTPException(status_code=403, detail="이 종류의 메뉴 권한이 없습니다.")
    await mine.add_favorite(session, who, target_type, target_key)
    return {"favorite": True}


@router.delete("/me/favorites/{target_type}/{target_key}", response_model=FavoriteState)
async def remove_favorite(target_type: str, target_key: str, current: CurrentUser, session: AsyncSession = Depends(get_session)):
    await mine.remove_favorite(session, _person(current), target_type, target_key)
    return {"favorite": False}


@router.get("/me/datasets/count")
async def my_datasets_count(current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """소유 데이터셋 수 — 마이페이지 메뉴용(표 재료를 모으지 않는다)."""
    return {"count": await mine.owned_count(session, _person(current))}


@router.get("/me/datasets", response_model=OwnedDatasetPage)
async def my_datasets(current: CurrentUser, session: AsyncSession = Depends(get_session)):
    """내가 소유한 데이터셋(생성자 · 소유자 목록) — 품질 · AI-Ready · 보유자 · 평점 · 처리할 신고 · 최근 7일 이용 신청."""
    return await mine.owned_datasets(session, _person(current))
