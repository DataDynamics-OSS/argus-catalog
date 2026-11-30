# SPDX-License-Identifier: Apache-2.0
"""FastAPI 수집 서비스 — 엔진 collector 이벤트를 query_history 에 저장만 한다.

설계 원칙: **수집 API 는 파싱하지 않는다.** 받은 페이로드를 빠짐없이 저장하고 즉시 응답한다.
lineage/relationship 은 내장 스케줄러 배치(``query_service.batch``)가 query_history 를 읽어 처리한다.
``store_query_history=False`` 면 저장도 생략(ack 만).
"""

from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy.exc import DataError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from query_service.batch.runner import BatchAlreadyRunning, run_all
from query_service.batch.scheduler import BatchScheduler
from query_service.collectors.hive import HiveQueryEvent, save_query_event
from query_service.collectors.impala import ImpalaQueryEvent, save_impala_query_event
from query_service.collectors.starrocks import save_starrocks_query_event
from query_service.collectors.trino import save_trino_query_event
from query_service.config import settings
from query_service.database import init_db

logger = logging.getLogger(__name__)

_scheduler: BatchScheduler | None = None
_impala_collector = None

# 라우트 핸들러는 동기 I/O(SQLAlchemy 저장·배치·CM 프로파일 fetch)를 하므로 일반 ``def`` 로 둔다 —
# FastAPI 가 threadpool 에서 실행해 이벤트 루프(/health·다른 수집 요청)를 막지 않는다.
# I/O 없는 /health, 미들웨어, lifespan 만 ``async def``.


def _start_impala_cm_poller():
    """설정 시 Cloudera Manager pull 수집기를 띄운다.

    push Java Agent 와 같은 Impala 를 동시에 수집하면 같은 쿼리가 두 번 저장될 수 있다(join_count 2배).
    Agent 가 실제 query id(``queryId``)를 보내면 자동 병합되고, 구 Agent 는 휴리스틱 병합만 되므로
    플랫폼당 수집 경로 하나를 권장한다(기동 시 경고).
    """
    if not settings.impala_cm_enabled:
        return None
    logger.warning(
        "Impala CM 폴러 활성화(datasource=%r) — 같은 Impala 에 Java Agent 도 붙어 있으면 같은 쿼리가 "
        "중복 저장될 수 있습니다. 플랫폼당 수집 경로 하나를 권장합니다(병행 시 Agent 의 platformId 를 "
        "ARGUS_QS_IMPALA_CM_DATASOURCE_ID 와 같게 설정해야 병합됨).",
        settings.impala_cm_datasource_id,
    )
    from query_service.collectors.impala_cm import ImpalaQueryCollector
    from query_service.collectors.impala_scheduler import ImpalaCollectorScheduler

    collector = ImpalaQueryCollector(
        cm_host=settings.impala_cm_host,
        cm_port=settings.impala_cm_port,
        cm_username=settings.impala_cm_username,
        cm_password=settings.impala_cm_password,
        cluster_name=settings.impala_cm_cluster_name,
        service_name=settings.impala_cm_service_name,
        datasource_id=settings.impala_cm_datasource_id,
        tls_enabled=settings.impala_cm_tls_enabled,
        tls_verify=settings.impala_cm_tls_verify,
        api_version=settings.impala_cm_api_version,
    )
    sched = ImpalaCollectorScheduler(collector, settings.impala_cm_interval_minutes)
    sched.start()
    return sched


@asynccontextmanager
async def lifespan(app: FastAPI):
    """기동 시 DB 초기화·토큰 미설정 경고·배치 스케줄러/Impala CM 폴러 시작, 종료 시 정지."""
    global _scheduler, _impala_collector
    init_db(settings)
    logger.info("query-service started (store_query_history=%s)", settings.store_query_history)
    if not settings.collector_token:
        logger.warning("ARGUS_QS_COLLECTOR_TOKEN 미설정 — 수집 엔드포인트가 무인증입니다(누구나 쿼리 이력 주입 가능).")
    if not settings.api_token:
        logger.warning("ARGUS_QS_API_TOKEN 미설정 — /batch/run·Impala 프로파일 엔드포인트가 무인증입니다.")
    if settings.batch_enabled and settings.batch_interval_minutes > 0:
        _scheduler = BatchScheduler(settings.batch_interval_minutes, lambda: run_all(settings))
        _scheduler.start()
    else:
        logger.info("내장 배치 스케줄러 비활성 — 수동 /batch/run 만 사용: enabled=%s interval_min=%d",
                    settings.batch_enabled, settings.batch_interval_minutes)
    _impala_collector = _start_impala_cm_poller()
    yield
    logger.info("query-service 종료 중 — 스케줄러·폴러 정지")
    if _scheduler is not None:
        _scheduler.stop()
    if _impala_collector is not None:
        _impala_collector.stop()


app = FastAPI(title="argus-catalog-query-service", lifespan=lifespan)

COLLECTOR_TOKEN_HEADER = "X-Argus-Collector-Token"
API_TOKEN_HEADER = "X-API-Token"
_INGEST_PATHS = frozenset(
    f"/collector/{p}/query" for p in ("hive", "impala", "trino", "starrocks")
)
_PUBLIC_PATHS = frozenset({"/health", "/docs", "/redoc", "/openapi.json"})


def _token_ok(given: str | None, expected: str) -> bool:
    """헤더 토큰이 기대값과 같은지 — 타이밍 공격을 피하려고 상수 시간 비교(hmac.compare_digest)."""
    return bool(given) and hmac.compare_digest(given.encode(), expected.encode())


@app.middleware("http")
async def _auth_guard(request: Request, call_next):
    """수집 엔드포인트는 collector 토큰, 그 외(배치·Impala 프로파일)는 API 토큰을 요구한다.

    각 토큰이 비어 있으면 그 범위는 무인증(하위호환). /health·문서는 항상 공개.
    """
    path = request.url.path
    if request.method == "OPTIONS" or path in _PUBLIC_PATHS:
        return await call_next(request)
    if request.method == "POST" and path in _INGEST_PATHS:
        expected, header = settings.collector_token, COLLECTOR_TOKEN_HEADER
    else:
        expected, header = settings.api_token, API_TOKEN_HEADER
    if expected and not _token_ok(request.headers.get(header), expected):
        # 토큰 값은 남기지 않고 헤더 존재 여부만 기록
        logger.warning("인증 실패 — 401 반환: method=%s path=%s header=%s present=%s",
                       request.method, path, header, header in request.headers)
        return JSONResponse(status_code=401, content={"detail": f"Invalid or missing {header}"})
    return await call_next(request)


@app.get("/health")
async def health():
    return {"status": "ok", "store_query_history": settings.store_query_history}


# ---------------------------------------------------------------------------
# 수집 엔드포인트 (저장 전용 — 인라인 파싱 없음)
# ---------------------------------------------------------------------------

# 수집 이벤트 입력 오류(필수 필드 누락·타입 불일치·컬럼 길이 초과)는 hook 쪽 문제이므로 422 —
# 500 은 서버 장애로 오인돼 재시도·알람을 부른다. pydantic ValidationError 는 ValueError 하위.
_BAD_EVENT_ERRORS = (ValueError, TypeError, DataError)


def _store(save, *args):
    """수집 이벤트 저장 공통 처리 — 입력 오류는 422 로 변환하고 저장된 행의 id·queryId 를 반환."""
    try:
        record = save(*args)
    except _BAD_EVENT_ERRORS as e:
        logger.warning("Rejected invalid query event: %s", str(e)[:300])
        raise HTTPException(status_code=422, detail=f"Invalid query event: {str(e)[:300]}")
    logger.debug("쿼리 이벤트 저장: id=%s query_id=%s", record.id, record.query_id)
    return {"status": "ok", "id": record.id, "queryId": record.query_id}


@app.post("/collector/hive/query")
def collect_hive_query(event: HiveQueryEvent):
    if not settings.store_query_history:
        return {"status": "ok", "stored": False}
    return _store(save_query_event, event)


@app.post("/collector/impala/query")
def collect_impala_query(event: dict):
    if not settings.store_query_history:
        return {"status": "ok", "stored": False}
    return _store(lambda: save_impala_query_event(ImpalaQueryEvent(**event)))


@app.post("/collector/trino/query")
def collect_trino_query(event: dict):
    if not settings.store_query_history:
        return {"status": "ok", "stored": False}
    return _store(save_trino_query_event, event)


@app.post("/collector/starrocks/query")
def collect_starrocks_query(event: dict):
    if not settings.store_query_history:
        return {"status": "ok", "stored": False}
    return _store(save_starrocks_query_event, event)


# ---------------------------------------------------------------------------
# 배치 수동 트리거 (스케줄러와 병행)
# ---------------------------------------------------------------------------

@app.post("/batch/run")
def batch_run():
    """write-lineage + relationship 배치를 즉시 1회 실행한다. 실행 중(스케줄/수동)이면 409."""
    logger.info("배치 수동 실행 요청")
    try:
        return run_all(settings)
    except BatchAlreadyRunning:
        logger.warning("배치 수동 실행 거부 — 다른 배치 실행 중(409)")
        raise HTTPException(status_code=409, detail="Batch already running")


# ---------------------------------------------------------------------------
# Impala 런타임 프로파일/병목 분석
# ---------------------------------------------------------------------------

class ProfileAnalyzeRequest(BaseModel):
    profile_text: str


@app.get("/collector/impala/queries/{query_id}/profile")
def get_impala_query_profile(query_id: str):
    """해당 Impala 쿼리의 런타임 프로파일 원문 텍스트를 조회한다.

    CM 미설정이면 503, 프로파일을 못 찾으면 404.
    """
    fetcher = _create_profile_fetcher()
    if not fetcher:
        logger.warning("Impala CM 미설정 — 프로파일 조회 불가(503): query_id=%s", query_id)
        raise HTTPException(status_code=503, detail="Impala CM is not configured")
    profile_text = fetcher.fetch_profile(query_id, coordinator_host=_lookup_coordinator(query_id))
    if not profile_text:
        logger.warning("Impala 프로파일 없음(404): query_id=%s", query_id)
        raise HTTPException(status_code=404, detail=f"Profile not found for query {query_id}")
    return {"query_id": query_id, "profile": profile_text}


@app.post("/collector/impala/queries/{query_id}/analyze")
def analyze_impala_query(query_id: str):
    """해당 Impala 쿼리의 프로파일을 가져와 병목 탐지 분석 결과를 반환한다.

    CM 미설정이면 503, 프로파일을 못 찾으면 404.
    """
    fetcher = _create_profile_fetcher()
    if not fetcher:
        logger.warning("Impala CM 미설정 — 병목 분석 불가(503): query_id=%s", query_id)
        raise HTTPException(status_code=503, detail="Impala CM is not configured")
    profile_text = fetcher.fetch_profile(query_id, coordinator_host=_lookup_coordinator(query_id))
    if not profile_text:
        logger.warning("Impala 프로파일 없음 — 병목 분석 불가(404): query_id=%s", query_id)
        raise HTTPException(status_code=404, detail=f"Profile not found for query {query_id}")
    return _analyze_profile_text(query_id, profile_text)


@app.post("/collector/impala/profile/analyze")
def analyze_impala_profile_text(req: ProfileAnalyzeRequest):
    """직접 제출한 Impala 프로파일 원문 텍스트를 파싱·분석한다."""
    if not req.profile_text.strip():
        logger.warning("빈 프로파일 텍스트 제출 — 400 반환")
        raise HTTPException(status_code=400, detail="profile_text is empty")
    return _analyze_profile_text("user-submitted", req.profile_text)


def _create_profile_fetcher():
    """현재 settings 기반 ImpalaProfileFetcher 생성. CM 미설정이면 None."""
    if not settings.impala_cm_enabled:
        return None
    from query_service.collectors.impala_profile_fetcher import ImpalaProfileFetcher
    return ImpalaProfileFetcher(
        cm_host=settings.impala_cm_host,
        cm_port=settings.impala_cm_port,
        cm_username=settings.impala_cm_username,
        cm_password=settings.impala_cm_password,
        cluster_name=settings.impala_cm_cluster_name,
        service_name=settings.impala_cm_service_name,
        api_version=settings.impala_cm_api_version,
        tls_enabled=settings.impala_cm_tls_enabled,
        tls_verify=settings.impala_cm_tls_verify,
        daemon_http_port=settings.impala_daemon_http_port,
        daemon_tls_enabled=settings.impala_daemon_tls_enabled,
        fetch_timeout=settings.impala_profile_fetch_timeout,
    )


def _lookup_coordinator(query_id: str) -> str | None:
    """프로파일 fetcher 가 접근할 coordinator 호스트를 query_history 에서 조회."""
    from query_service.collectors.models import ImpalaQueryHistory
    from query_service.database import get_session
    session = get_session()
    try:
        row = (
            session.query(ImpalaQueryHistory.coordinator_host)
            .filter_by(query_id=query_id)
            .first()
        )
        return row[0] if row else None
    finally:
        session.close()


def _analyze_profile_text(query_id: str, profile_text: str) -> dict:
    """Impala 런타임 프로파일 텍스트를 파싱하여 병목 탐지 결과 dict 로 반환."""
    from query_service.collectors.impala_bottleneck import BottleneckDetector
    from query_service.collectors.impala_profile_parser import ImpalaProfileParser
    profile = ImpalaProfileParser().parse(profile_text)
    if not profile.query_id:
        profile.query_id = query_id
    logger.debug("Impala 프로파일 파싱 완료 — 병목 분석 시작: query_id=%s text_len=%d",
                 query_id, len(profile_text))
    return BottleneckDetector().analyze(profile).to_dict()
