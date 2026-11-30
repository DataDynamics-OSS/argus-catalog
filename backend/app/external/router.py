# SPDX-License-Identifier: Apache-2.0
"""외부 시스템(Schema Registry, 데이터 파이프라인 등) 용 dataset 메타데이터/Avro 스키마 API.

dataset_id(int) 와 URN(string) 양쪽 식별자를 모두 지원하며, TTL 캐시(``app.external.cache``)
를 사이에 끼워 서버 부하를 줄인다. URN 예: ``urn:argus:dataset:sakila-mysql:sakila.actor``.
캐시 진단 정보는 응답 본문 대신 ``X-Cache-*`` 헤더로 분리해 표준 Avro record 호환성을 유지한다.
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import OptionalUser, TokenUser
from app.core.config import settings
from app.core.database import get_session
from app.external.cache import get_cache
from app.external.schemas import CacheConfigResponse, CacheConfigUpdate
from app.external.service import (
    _resolve_dataset_id,
    get_dataset_avro_schema,
    get_dataset_metadata,
)
from app.permissions.router import require_feature_granted

logger = logging.getLogger(__name__)

# 캐시 관리 — 관리자, 또는 위임 기능 settings.cache(명시 허용형)를 받은 역할(TODO-123)
CacheManager = Annotated[TokenUser, Depends(require_feature_granted("settings.cache"))]
router = APIRouter(prefix="/external", tags=["external"])


def _no_cache(no_cache: bool) -> bool:
    """전역 설정이 캐시를 꺼 두었으면 호출자 요청과 무관하게 강제로 no-cache 처리."""
    if not settings.cache_enabled and not no_cache:
        return True
    return no_cache


def _avro_response(avro: dict, hit: bool) -> JSONResponse:
    """Avro 본문은 표준 record 만, 캐시 진단은 ``X-Cache-*`` 헤더로 분리."""
    cache = get_cache()
    headers = {
        "X-Cache-Hit": "true" if hit else "false",
        "X-Cache-Ttl-Seconds": str(cache.ttl_seconds),
    }
    return JSONResponse(content=avro, headers=headers)


# ---------------------------------------------------------------------------
# URN(문자열) 기준 — 주 외부 API
# ---------------------------------------------------------------------------


@router.get("/metadata")
async def get_metadata_by_urn(
    urn: str = Query(..., description="Dataset URN, e.g. urn:argus:dataset:sakila-mysql:sakila.actor"),
    no_cache: bool = Query(False),
    user: OptionalUser = None,
    session: AsyncSession = Depends(get_session),
):
    """URN 으로 dataset 메타데이터를 조회한다.

    성능: 첫 호출 ~20ms(DB), 두 번째 이후 호출 < 1ms(캐시).
    URN→ID 매핑도 캐시된다. 응답 본문의 ``_cache`` 에 캐시 적중 여부가 들어간다. 없으면 404.
    """
    logger.debug("외부 메타데이터 조회(URN): urn=%s no_cache=%s", urn, no_cache)
    result = await get_dataset_metadata(session, urn, no_cache=_no_cache(no_cache))
    if result is None:
        logger.warning("외부 메타데이터 조회 대상 없음: urn=%s", urn)
        raise HTTPException(status_code=404, detail=f"데이터셋을(를) 찾을 수 없습니다: {urn}")
    return result


@router.get("/avro-schema")
async def get_avro_by_urn(
    urn: str = Query(..., description="Dataset URN"),
    no_cache: bool = Query(False),
    user: OptionalUser = None,
    session: AsyncSession = Depends(get_session),
):
    """URN 으로 Avro 스키마를 조회한다.

    표준 Avro record 만 본문에 반환. 캐시 진단은 ``X-Cache-*`` 응답 헤더로 노출.
    """
    logger.debug("외부 Avro 스키마 조회(URN): urn=%s no_cache=%s", urn, no_cache)
    result = await get_dataset_avro_schema(session, urn, no_cache=_no_cache(no_cache))
    if result is None:
        logger.warning("외부 Avro 스키마 조회 대상 없음: urn=%s", urn)
        raise HTTPException(status_code=404, detail=f"데이터셋을(를) 찾을 수 없습니다: {urn}")
    avro, hit = result
    return _avro_response(avro, hit)


# ---------------------------------------------------------------------------
# AI-Ready 내보내기 — DCAT · Croissant JSON-LD, 데이터 카드 (TODO-096 3단계)
# 캐시하지 않는다(메타데이터·점검 결과를 고치면 바로 반영되게). 데이터셋 ID 와 URN 둘 다 받는다.
# ---------------------------------------------------------------------------

_JSONLD = "application/ld+json"


async def _ai_ready_target(session: AsyncSession, identifier: str | int) -> int:
    resolved = await _resolve_dataset_id(session, identifier)
    if resolved is None:
        raise HTTPException(status_code=404, detail="데이터셋을(를) 찾을 수 없습니다.")
    return resolved[0]


async def _base(request: Request, session: AsyncSession) -> str:
    """내보내기에 넣을 이 서버의 주소 — 설정 › AI-Ready › 외부 공개 주소."""
    from app.catalog.public_url import public_base

    return await public_base(session, request)


async def _export(kind: str, request: Request, session: AsyncSession, identifier: str | int):
    from app.catalog import ai_ready_export

    dataset_id = await _ai_ready_target(session, identifier)
    base = await _base(request, session)
    if kind == "dcat":
        return JSONResponse(await ai_ready_export.build_dcat(session, dataset_id, base), media_type=_JSONLD)
    if kind == "croissant":
        return JSONResponse(await ai_ready_export.build_croissant(session, dataset_id, base), media_type=_JSONLD)
    text = await ai_ready_export.build_data_card(session, dataset_id, base)
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")


@router.get("/dcat/catalog")
async def get_dcat_catalog(
    request: Request,
    page: int = Query(1, ge=1),
    size: int = Query(100, ge=1, le=500),
    user: OptionalUser = None,
    session: AsyncSession = Depends(get_session),
):
    """활성 데이터셋 전체의 DCAT 카탈로그(JSON-LD, 쪽 단위) — 포털 수확용. 다음 쪽은 ``argus:next``."""
    from app.catalog import ai_ready_export

    body = await ai_ready_export.build_dcat_catalog(session, await _base(request, session), page=page, size=size)
    return JSONResponse(body, media_type=_JSONLD)


@router.get("/dcat")
async def get_dcat_by_urn(request: Request, urn: str = Query(...), user: OptionalUser = None,
                          session: AsyncSession = Depends(get_session)):
    """URN 으로 데이터셋 DCAT JSON-LD."""
    return await _export("dcat", request, session, urn)


@router.get("/croissant")
async def get_croissant_by_urn(request: Request, urn: str = Query(...), user: OptionalUser = None,
                               session: AsyncSession = Depends(get_session)):
    """URN 으로 데이터셋 Croissant 1.0 JSON-LD."""
    return await _export("croissant", request, session, urn)


@router.get("/data-card")
async def get_data_card_by_urn(request: Request, urn: str = Query(...), user: OptionalUser = None,
                               session: AsyncSession = Depends(get_session)):
    """URN 으로 데이터 카드(Markdown, 가이드라인 부록 5)."""
    return await _export("data-card", request, session, urn)


@router.get("/datasets/{dataset_id}/dcat")
async def get_dcat_by_id(dataset_id: int, request: Request, user: OptionalUser = None,
                         session: AsyncSession = Depends(get_session)):
    """데이터셋 DCAT JSON-LD — DCAT v3 + 가이드라인 표 9~12 속성."""
    return await _export("dcat", request, session, dataset_id)


@router.get("/datasets/{dataset_id}/croissant")
async def get_croissant_by_id(dataset_id: int, request: Request, user: OptionalUser = None,
                              session: AsyncSession = Depends(get_session)):
    """데이터셋 Croissant 1.0 JSON-LD(+RAI)."""
    return await _export("croissant", request, session, dataset_id)


@router.get("/datasets/{dataset_id}/data-card")
async def get_data_card_by_id(dataset_id: int, request: Request, user: OptionalUser = None,
                              session: AsyncSession = Depends(get_session)):
    """데이터 카드(Markdown, 가이드라인 부록 5)."""
    return await _export("data-card", request, session, dataset_id)


# ---------------------------------------------------------------------------
# dataset_id(int) 기준 — 하위 호환
# ---------------------------------------------------------------------------


@router.get("/datasets/{dataset_id}/metadata")
async def get_metadata_by_id(
    dataset_id: int,
    no_cache: bool = Query(False),
    user: OptionalUser = None,
    session: AsyncSession = Depends(get_session),
):
    """내부 ID 로 dataset 메타데이터를 조회한다. 없으면 404."""
    logger.debug("외부 메타데이터 조회(ID): dataset_id=%d no_cache=%s", dataset_id, no_cache)
    result = await get_dataset_metadata(session, dataset_id, no_cache=_no_cache(no_cache))
    if result is None:
        logger.warning("외부 메타데이터 조회 대상 없음: dataset_id=%d", dataset_id)
        raise HTTPException(status_code=404, detail="데이터셋을(를) 찾을 수 없습니다.")
    return result


@router.get("/datasets/{dataset_id}/avro-schema")
async def get_avro_by_id(
    dataset_id: int,
    no_cache: bool = Query(False),
    user: OptionalUser = None,
    session: AsyncSession = Depends(get_session),
):
    """내부 ID 로 Avro 스키마를 조회한다. 없으면 404."""
    logger.debug("외부 Avro 스키마 조회(ID): dataset_id=%d no_cache=%s", dataset_id, no_cache)
    result = await get_dataset_avro_schema(session, dataset_id, no_cache=_no_cache(no_cache))
    if result is None:
        logger.warning("외부 Avro 스키마 조회 대상 없음: dataset_id=%d", dataset_id)
        raise HTTPException(status_code=404, detail="데이터셋을(를) 찾을 수 없습니다.")
    avro, hit = result
    return _avro_response(avro, hit)


# ---------------------------------------------------------------------------
# 캐시 관리
# ---------------------------------------------------------------------------


@router.delete("/datasets/{dataset_id}/cache")
async def invalidate_by_id(
    _guard: CacheManager,
    dataset_id: int,
    user: OptionalUser = None,
    session: AsyncSession = Depends(get_session),
):
    """ID 로 지정한 dataset 의 캐시 데이터를 무효화한다(관리자 전용).

    서비스는 URN 기준 키(``metadata:{urn}`` / ``avro:{urn}``)로 적재하므로 ID 로 정규 URN 을
    조회해 그 키를 지운다. dataset 이 없으면 지울 항목이 없으므로 0 을 반환한다.
    """
    cache = get_cache()
    resolved = await _resolve_dataset_id(session, dataset_id)
    count = 0
    if resolved is not None:
        _, urn = resolved
        count += int(await cache.invalidate(f"metadata:{urn}"))
        count += int(await cache.invalidate(f"avro:{urn}"))
    else:
        logger.warning("캐시 무효화 대상 dataset 없음: dataset_id=%d", dataset_id)
    logger.info("dataset id 기준 캐시 무효화: dataset_id=%d, entries=%d", dataset_id, count)
    return {"invalidated": count, "dataset_id": dataset_id}


@router.delete("/cache")
async def clear_cache(_guard: CacheManager, user: OptionalUser = None):
    """전체 캐시를 비운다. 운영 중 dataset 일괄 재동기화 후 사용."""
    cache = get_cache()
    cleared = await cache.clear()
    logger.info("캐시 비움: entries=%d", cleared)
    return {"cleared": cleared}


@router.get("/cache/stats")
async def cache_stats(_admin: CacheManager):
    """캐시 크기·적중률 등 통계 조회 — 관리자 전용(설정 > 캐시, DEF-127)."""
    cache = get_cache()
    return await cache.stats()


@router.get("/cache/config", response_model=CacheConfigResponse)
async def get_cache_config(_admin: CacheManager):
    """현재 캐시 설정(최대 크기·TTL·사용 여부)과 항목 수 조회 — 관리자 전용(설정 > 캐시, DEF-127)."""
    cache = get_cache()
    return CacheConfigResponse(
        max_size=cache.max_size,
        ttl_seconds=cache.ttl_seconds,
        enabled=settings.cache_enabled,
        current_size=(await cache.stats())["size"],
    )


@router.put("/cache/config", response_model=CacheConfigResponse)
async def update_cache_config(body: CacheConfigUpdate, _admin: CacheManager):
    """캐시 설정 변경 — 관리자 전용(설정 > 캐시). 메모리에만 반영되어 재기동 시 config 값으로 돌아간다."""
    before = {"max_size": settings.cache_max_size, "ttl_seconds": settings.cache_ttl_seconds,
              "enabled": settings.cache_enabled}
    settings.cache_max_size = body.max_size
    settings.cache_ttl_seconds = body.ttl_seconds
    settings.cache_enabled = body.enabled
    after = {"max_size": body.max_size, "ttl_seconds": body.ttl_seconds, "enabled": body.enabled}
    changes = {k: {"old": before[k], "new": after[k]} for k in after if before[k] != after[k]}
    if changes:
        from app.audit.service import record
        await record(None, _admin, "settings", "settings.cache", target="cache",
                     summary=f"cache 설정 변경: {', '.join(changes)}", detail={"changes": changes})

    cache = get_cache()
    await cache.reconfigure(max_size=body.max_size, ttl_seconds=body.ttl_seconds)

    logger.info(
        "캐시 설정 갱신: max_size=%d, ttl=%ds, enabled=%s",
        body.max_size,
        body.ttl_seconds,
        body.enabled,
    )
    return CacheConfigResponse(
        max_size=body.max_size,
        ttl_seconds=body.ttl_seconds,
        enabled=body.enabled,
        current_size=(await cache.stats())["size"],
    )
