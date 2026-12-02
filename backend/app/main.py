# SPDX-License-Identifier: Apache-2.0
"""카탈로그 서버 - FastAPI 애플리케이션 진입점.

- ``app``: 미들웨어·예외 처리기·코어 라우터가 모두 붙은 FastAPI 인스턴스.
- ``lifespan``: 기동 시 로깅·시크릿 점검·플러그인·DB 초기화·시드·설정 로딩·외부 연결(S3/Temporal)과
  백그라운드 스케줄러(품질·페더레이션 HARVEST·MCP)를 띄우고, 종료 시 정리한다.
- ``run``: ``argus-catalog-server`` 콘솔 스크립트 진입점(설정 파일 경로 인자 → uvicorn 실행).
"""

import argparse
import asyncio
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler as _default_http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError, OperationalError, ProgrammingError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.access.router import router as access_router
from app.agents.router import router as agents_router
from app.ai.router import router as ai_router
from app.alert.router import router as alert_router
from app.apikeys.router import router as apikeys_router
from app.apis.router import router as apis_router
from app.audit.router import router as audit_router
from app.audit.service import ClientIpMiddleware
from app.auth.router import router as auth_router  # SSO 인증용 추가
from app.board.router import router as board_router
from app.catalog.catalogs_router import router as catalogs_router
from app.catalog.impala_profile_router import router as impala_profile_router
from app.catalog.router import router as catalog_router
from app.catalog.sync_runs_router import router as sync_runs_router
from app.catalog.taxonomy_router import router as taxonomy_router
from app.catalog.topology_router import router as topology_router
from app.change_mgmt.router import router as change_mgmt_router
from app.comments.router import router as comments_router
from app.core.auth_gate import ApiAuthGateMiddleware
from app.core.config import settings
from app.core.database import (
    close_database,
    init_database,
    migrate_platform_to_datasource,
    reconcile_schema,
)
from app.core.logging import setup_logging
from app.core.password_gate import PasswordChangeGateMiddleware
from app.core.rate_limit import TelemetryAdmissionMiddleware
from app.core.secrets import check_required_secrets
from app.core.security import SecurityHeadersMiddleware
from app.external.router import router as external_router
from app.federation.export_router import router as federation_export_router
from app.federation.router import router as federation_router
from app.filesystemmgr.router import router as filesystem_router
from app.hub.router import router as hub_router
from app.mcp_servers.router import deployments_router as mcp_deployments_router
from app.mcp_servers.router import servers_router as mcp_servers_router
from app.models.router import router as models_router
from app.models.store_router import router as model_store_router
from app.models.uc_compat import router as uc_compat_router
from app.notifications.router import router as notifications_router
from app.oci_hub.router import router as oci_hub_router
from app.quality.router import router as quality_router
from app.ratings.router import router as ratings_router
from app.schema_registry.router import router as schema_registry_router
from app.search.router import router as search_router
from app.settings.router import router as settings_router
from app.standard.router import router as standard_router
from app.support.router import router as support_router
from app.usermgr.router import router as usermgr_router

logger = logging.getLogger(__name__)
_start_time: float = 0.0

BANNER = r"""
_______                                  _________      _____       ______                  ________
___    |_____________ ____  _________    __  ____/_____ __  /______ ___  /____________ _    __  ___/______________   ______________
__  /| |_  ___/_  __ `/  / / /_  ___/    _  /    _  __ `/  __/  __ `/_  /_  __ \_  __ `/    _____ \_  _ \_  ___/_ | / /  _ \_  ___/
_  ___ |  /   _  /_/ // /_/ /_(__  )     / /___  / /_/ // /_ / /_/ /_  / / /_/ /  /_/ /     ____/ //  __/  /   __ |/ //  __/  /
/_/  |_/_/    _\__, / \__,_/ /____/      \____/  \__,_/ \__/ \__,_/ /_/  \____/_\__, /      /____/ \___//_/    _____/ \___//_/
              /____/                                                           /____/
"""


def _print_banner() -> None:
    """시작 배너와 버전·설정 파일 경로·데이터 디렉터리를 INFO 로 출력한다."""
    logger.info(BANNER)
    # 로고 아래 버전(단일 소스 app.__version__) — 아래 설정 라인들과 정렬된 라벨 형식.
    logger.info("버전              : %s", settings.app_version)
    logger.info("설정 YAML         : %s", settings.config_yaml_path)
    logger.info("설정 Properties   : %s", settings.config_properties_path)
    logger.info("데이터 디렉터리   : %s", settings.data_dir)


def _load_plugins_once(fastapi_app: FastAPI) -> None:
    """플러그인 라우터를 앱당 한 번만 등록한다.

    lifespan 은 테스트 등에서 같은 앱으로 여러 번 실행될 수 있으므로, 중복 등록을
    막기 위해 app.state 에 표시를 남긴다. 설치된 플러그인이 없으면 아무 것도 하지
    않으므로 OSS 기본 동작과 동일하다.
    """
    if getattr(fastapi_app.state, "plugins_loaded", False):
        logger.debug("플러그인 라우터는 이미 등록됨 — 건너뜀")
        return
    from app.plugins import load_plugin_routers

    load_plugin_routers(fastapi_app, enabled=settings.enabled_plugins)
    fastapi_app.state.plugins_loaded = True


@asynccontextmanager
async def lifespan(app: FastAPI):
    """서버 생명주기 — ``yield`` 이전은 기동 시퀀스, 이후는 종료 정리.

    S3·Temporal·OCI 가져오기 정리처럼 선택적인 외부 의존은 실패해도 WARNING 만 남기고 기동을 계속한다.
    ``check_required_secrets`` 는 운영 시크릿 미설정 시 예외로 기동을 중단시킨다.
    """
    global _start_time
    _start_time = time.monotonic()
    setup_logging()
    _print_banner()
    logger.info("카탈로그 서버 %s 기동 중", __version__)

    # 운영 시크릿 점검 — ARGUS_REQUIRE_SECRETS=true 인데 미설정·개발용 기본값·짧은 값이면 기동 중단
    check_required_secrets()

    # 플러그인 라우터 — 고객사별 커스텀 확장. entry_points "argus.plugins" 에 등록된
    # 패키지를 발견해 등록한다. 모듈 import 시점이 아니라 여기서 등록해야
    # `--config-yaml/--config-properties` 로 넘긴 설정(plugins.enabled)이 반영된다.
    # 코어 라우터는 import 시점에 이미 등록됐으므로 경로 충돌 시 코어가 우선한다.
    # NOTE: 아래 `import app.xxx.models` 가 지역 이름 `app` 을 모듈로 덮어쓰므로
    #       반드시 그 import 들보다 먼저 호출한다.
    _load_plugins_once(app)

    await init_database()

    import app.access.models  # noqa: F401
    import app.agents.models  # noqa: F401
    import app.ai.models  # noqa: F401
    import app.board.models  # noqa: F401
    import app.catalog.models  # noqa: F401
    import app.change_mgmt.models  # noqa: F401
    import app.comments.models  # noqa: F401
    import app.embedding.models  # noqa: F401
    import app.federation.models  # noqa: F401
    import app.hub.models  # noqa: F401
    import app.mcp_servers.models  # noqa: F401
    import app.models.models  # noqa: F401
    import app.notifications.models  # noqa: F401
    import app.oci_hub.models  # noqa: F401
    import app.permissions.models  # noqa: F401
    import app.ratings.models  # noqa: F401
    import app.schema_registry.models  # noqa: F401
    import app.settings.models  # noqa: F401
    import app.support.models  # noqa: F401
    import app.usermgr.models  # noqa: F401

    # 스키마 생성·변경은 SQL DDL(packaging/config/argus-catalog-*.sql)이 전담한다.
    # 아래 두 훅은 향후 스키마 후처리를 위해 비워둔 자리(현재 no-op)다.
    await migrate_platform_to_datasource()
    await reconcile_schema()
    logger.info("스키마는 SQL DDL 로 관리됨 (런타임 스키마 훅은 no-op)")

    # 서버가 쓰는 표·컬럼이 DB 에 있는지 확인 — 새 버전 DDL 을 적용하지 않은 DB 를 기동 때 알린다(기동은 계속)
    from app.core.database import Base, engine
    from app.core.schema_check import warn_schema_drift

    await warn_schema_drift(engine, Base.metadata, settings.db_type)

    # 기본 데이터 시드(seed)
    from app.catalog.service import seed_datasource_metadata
    from app.core.database import async_session
    from app.core.job_lock import job_lock
    from app.settings.service import (
        load_auth_settings,
        load_cors_settings,
        load_embedding_settings,
        load_llm_settings,
        load_metadata_sync_settings,
        load_os_settings,
        seed_configuration,
    )
    from app.usermgr.service import seed_admin_user, seed_roles

    # 프로세스 여럿(다중 워커·인스턴스)이 동시에 기동하면 시드가 같은 행을 함께 넣으려 하므로 하나씩 차례로 한다
    async with job_lock("startup_seed", wait=True), async_session() as session:
        await seed_datasource_metadata(session)
        await seed_roles(session)
        await seed_configuration(session)
        await load_os_settings(session)
        # 끊긴 OCI HuggingFace 가져오기(importing) 정리 — 진행 표시(heartbeat)가 오래 멈춘 것만 실패로 바꾼다.
        # 다른 프로세스가 진행 중인 가져오기는 heartbeat 가 살아 있어 건드리지 않는다(DEF-MDL-004). 실패해도 기동은 계속
        try:
            from app.oci_hub.service import fail_stale_imports
            await fail_stale_imports(session)
        except Exception as e:  # noqa: BLE001
            logger.warning("중단된 OCI 가져오기 정리 실패: %s", e)
        await load_embedding_settings(session)
        await load_llm_settings(session)
        await load_auth_settings(session)
        await load_cors_settings(session)
        await load_metadata_sync_settings(session)
        await seed_admin_user(session)
        # 나눈 기능 키(예: taxonomies.map)의 허용 이어받기 — 실패해도 기동은 계속(권한은 관리자 전용으로 남을 뿐)
        try:
            from app.permissions.router import seed_default_permissions
            await seed_default_permissions(session)
        except Exception as e:  # noqa: BLE001
            logger.warning("권한 행 보정 실패: %s", e)
    logger.info("기본 데이터 시드 및 DB 설정 로딩 완료")

    # 스키마 레지스트리 — Avro 입력이 바뀐 커밋 뒤 새 버전을 백그라운드로 미리 등록
    if settings.schema_registry_enabled and settings.schema_registry_register_on_change:
        from app.schema_registry.changes import start_background
        start_background(async_session)

    # S3 버킷 존재 보장
    try:
        from app.core.s3 import ensure_bucket
        await ensure_bucket()
        logger.info("S3 model-artifacts 버킷 확인 완료")
    except Exception as e:
        logger.warning("S3 버킷 확인 건너뜀 (MinIO 미가용 가능): %s", e)

    # 변경관리 워크플로우용 Temporal 클라이언트 연결 (선택 — 비활성/미가용이면 건너뜀)
    if settings.temporal_enabled:
        try:
            from app.change_mgmt import temporal_client
            await temporal_client.connect()
            logger.info("변경관리용 Temporal 클라이언트 연결됨")
        except Exception as e:
            logger.warning("Temporal 연결 건너뜀 (서버 미가용 가능): %s", e)
    else:
        logger.info("Temporal 비활성화됨 (temporal.enabled=false) — 변경관리 submit 사용 불가")

    # 백그라운드 작업은 역할(server.role)이 all·worker 인 프로세스만 돌린다. 프로세스가 여럿이어도 각 작업은 회차마다
    # DB 잠금(app.core.job_lock 등)을 잡은 하나만 실행한다.
    run_jobs = settings.role in ("all", "worker")
    logger.info("프로세스 역할: %s (백그라운드 작업 %s)", settings.role, "실행" if run_jobs else "안 함")
    tasks: list[asyncio.Task] = []

    # 데이터 표준(공통표준용어) → 품질 규칙 도메인 표 — 표준이 있으면 컬럼 이름의 도메인을 그것으로 정한다 (TODO-091)
    # 프로세스 안 조회 표를 채우는 일이라 역할과 관계없이 모든 프로세스에서 돈다.
    from app.quality.standard_domains import standard_domain_loop
    tasks.append(asyncio.create_task(standard_domain_loop()))

    if run_jobs:
        # 품질 진단 작업 스케줄러 — 주기가 된 작업의 Trino 진단을 대기열에 넣고 끝난 작업 실행을 마감 (TODO-089)
        from app.quality.jobs import job_scheduler_loop
        tasks.append(asyncio.create_task(job_scheduler_loop()))

        # 데이터 소스 수집 실행 점검 (응답 없음 판정·SYNC_STALE 알림·이력 정리)
        from app.catalog.sync_runs_service import sync_monitor_loop
        tasks.append(asyncio.create_task(sync_monitor_loop()))

        # AI-Ready 알림 점검 — 1시간마다 최소 요건 미충족·신고 처리 기한 (규칙이 있을 때만 판정)
        from app.catalog.ai_ready_alerts import alert_loop as ai_ready_alert_loop
        tasks.append(asyncio.create_task(ai_ready_alert_loop()))

        # 데이터셋 이용 권한 만료 점검 — 1시간마다 만료 처리 · 만료 예정 알림 (TODO-083 1-b)
        from app.access.expiry import expiry_loop as access_expiry_loop
        tasks.append(asyncio.create_task(access_expiry_loop()))

        # 에이전트 미터링 — 관측 캐시 컬럼 갱신 · 옛 호출 기록 일괄 집계 · 보존 기간 정리
        from app.agents.metering import metering_loop
        tasks.append(asyncio.create_task(metering_loop()))

        # API Try-it 호출 기록 보관 기간 정리 — 1시간마다 묶음 삭제 (DEF-API-002)
        from app.apis.service import invocation_purge_loop
        tasks.append(asyncio.create_task(invocation_purge_loop()))

    # 페더레이션 export 토큰 미설정 경고 — 인증 없이 메타데이터가 노출된다(샘플은 기본 차단).
    if not settings.federation_export_token:
        logger.warning(
            "페더레이션 export 토큰 미설정(ARGUS_FEDERATION_TOKEN) — /federation/export/* 메타데이터가 "
            "인증 없이 노출됩니다%s",
            "(샘플 포함: export_allow_anonymous_sample=true)"
            if settings.federation_export_allow_anonymous_sample else "(샘플은 차단)",
        )

    # 페더레이션 HARVEST 주기 스케줄러 (HARVEST/HYBRID peer 메타데이터 pull)
    if not run_jobs:
        pass
    elif settings.federation_harvest_enabled:
        from app.federation.scheduler import federation_harvest_loop
        tasks.append(asyncio.create_task(federation_harvest_loop()))
        logger.info("페더레이션 HARVEST 스케줄러 시작")
    else:
        logger.info("페더레이션 HARVEST 스케줄러 비활성화됨 (federation.harvest_enabled=false)")

    # MCP 배포 주기 수집·헬스 체크·감사 보존 정리 (ARGUS_MCP_SCHEDULER=off 로 끔)
    from app.mcp_servers import scheduler as mcp_scheduler
    if not run_jobs:
        pass
    elif mcp_scheduler.enabled():
        tasks.append(asyncio.create_task(mcp_scheduler.mcp_scheduler_loop()))
        logger.info("MCP 스케줄러 시작")
    else:
        logger.info("MCP 스케줄러 비활성화됨 (ARGUS_MCP_SCHEDULER=off)")

    logger.info("카탈로그 서버 기동 완료 (소요 %.2f초)", time.monotonic() - _start_time)
    yield
    # --- 종료 정리: 스케줄러 취소 → 임베딩/LLM 제공자 해제 → DB 연결 종료 ---
    logger.info("백그라운드 스케줄러 중지 중")
    for task in tasks:
        task.cancel()
    from app.ai.registry import shutdown_provider as shutdown_llm
    from app.embedding.registry import shutdown_provider as shutdown_embedding
    await shutdown_embedding()
    await shutdown_llm()
    from app.core.s3 import close_s3_clients
    await close_s3_clients()
    await close_database()
    logger.info("카탈로그 서버 종료 중")


app = FastAPI(
    title=settings.app_name,
    version=__version__,
    lifespan=lifespan,
)

# 미들웨어는 모두 순수 ASGI(TODO-086) — BaseHTTPMiddleware 는 요청마다 태스크·스트림을 만들어 비싸다.
# 나중에 추가한 것이 바깥이다: CORS → 보안 헤더 → 수집 동시 처리 상한 → 로그인 게이트 → 요청자 IP → 비밀번호 변경 게이트 → 라우터.
# 강제 비밀번호 변경 게이트(로컬 모드) — 화이트리스트 외 API 를 차단
app.add_middleware(PasswordChangeGateMiddleware)
# 관리 감사 로그용 요청자 IP(contextvar)
app.add_middleware(ClientIpMiddleware)
# /api/v1/* 로그인 게이트 — 사용자 토큰 없는 요청은 401 (자체 토큰을 쓰는 경로만 예외)
app.add_middleware(ApiAuthGateMiddleware)
# 텔레메트리 수집 동시 처리 상한 — 넘친 수집 요청은 로그인 게이트 · 라우팅보다 앞에서 503 으로 돌려보낸다(TODO-AGT-005).
# 보안 헤더 · CORS 안쪽이라 503 응답에도 그 헤더가 붙는다
app.add_middleware(TelemetryAdmissionMiddleware)
# 보안 헤더 — 게이트가 바로 돌려주는 401·403 응답에도 붙도록 게이트 바깥에 둔다
app.add_middleware(SecurityHeadersMiddleware)


_UC_PREFIX = "/api/2.1/unity-catalog"
_UC_ERROR_CODES = {
    400: "INVALID_PARAMETER_VALUE", 401: "UNAUTHENTICATED", 403: "PERMISSION_DENIED",
    404: "NOT_FOUND", 409: "ALREADY_EXISTS",
}


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Unity Catalog 호환 API(``/api/2.1/unity-catalog``) 의 오류는 UC 형식
    ``{"error_code", "message"}`` 로 돌려준다 — MLflow 클라이언트가 ``INTERNAL_ERROR`` 대신
    ``UNAUTHENTICATED`` 등으로 사유를 표시한다. 그 외 경로는 FastAPI 기본 처리.

    권한 거부(:class:`~app.core.auth.PermissionDenied`)는 응답 전에 감사 로그에 남긴다(DEF-159)."""
    from app.permissions.router import audit_permission_denied
    await audit_permission_denied(request, exc)
    if not request.url.path.startswith(_UC_PREFIX):
        return await _default_http_exception_handler(request, exc)
    logger.debug("UC 호환 API 오류 응답 변환: path=%s status=%d", request.url.path, exc.status_code)
    message = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
    if exc.status_code == 401:
        message += " MLflow 클라이언트는 MLFLOW_UC_OSS_TOKEN 환경변수에 Argus Catalog 액세스 토큰을 설정하세요."
    return JSONResponse(
        status_code=exc.status_code,
        content={"error_code": _UC_ERROR_CODES.get(exc.status_code, "INTERNAL_ERROR"), "message": message},
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(IntegrityError)
async def integrity_error_handler(request: Request, exc: IntegrityError):
    """DB 무결성 위반(FK 제약 등)을 500 대신 409 로 변환하는 안전망.

    삭제 시 하위 의존(FK RESTRICT/NO ACTION)으로 차단되는 경우, 개별 엔드포인트의
    사전 가드(분류·조직·용어 등)가 1차 방어다. 미처리로 새어나온 무결성 오류도 사용자에게
    500 이 아닌 '의존 관계로 처리할 수 없음(409)' 으로 안내한다(상세 사유는 로그로).
    """
    logger.warning("무결성 제약 위반 (%s %s): %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=409, content={"detail": _integrity_message(exc)})


@app.exception_handler(DataError)
async def data_error_handler(request: Request, exc: DataError):
    """DB 값 오류(길이 초과·형식 불일치 등)를 500 대신 400 으로 변환하는 안전망.

    입력 스키마의 길이 제한이 1차 방어이고, 빠진 곳에서 새어나온 오류만 여기서 잡는다.
    """
    logger.warning("DB 값 오류 (%s %s): %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=400, content={"detail": "입력 값이 허용 범위(길이·형식)를 벗어나 저장할 수 없습니다."})


@app.exception_handler(ProgrammingError)
@app.exception_handler(OperationalError)
async def schema_mismatch_handler(request: Request, exc: ProgrammingError | OperationalError):
    """표·컬럼이 없어서 난 오류면 원인을 알려 준다 — 새 버전 DDL 을 적용하지 않은 DB.

    화면이 "불러오지 못했습니다" 만 보여 주면 원인을 찾기 어렵다. 그 밖의 DB 오류는 기본 처리(500)에 맡긴다.
    """
    from app.core.schema_check import MISMATCH_MESSAGE, is_schema_mismatch

    if not is_schema_mismatch(exc):
        raise exc
    logger.error("DB 스키마 불일치 (%s %s): %s", request.method, request.url.path, exc.orig)
    return JSONResponse(status_code=500, content={"detail": MISMATCH_MESSAGE})


@app.exception_handler(PoolTimeoutError)
async def pool_timeout_handler(request: Request, exc: PoolTimeoutError):
    """DB 연결 풀을 기다리다 시간이 넘으면 500 대신 503 + ``Retry-After`` 로 알린다(DEF-AGT-006).

    서버 버그가 아니라 일시적인 과부하이므로, 부른 쪽(런타임·SDK)이 잠시 뒤 다시 시도할 수 있게 한다.
    """
    logger.warning("DB 연결 풀 대기 시간 초과 (%s %s): %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "서버가 바빠 요청을 처리하지 못했습니다. 잠시 뒤 다시 시도하세요."},
        headers={"Retry-After": "1"},
    )


def _integrity_message(exc: IntegrityError) -> str:
    """무결성 위반 종류(SQLSTATE)에 맞는 안내 문구. 중복과 의존 관계를 구분해 알린다."""
    orig = exc.orig
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    text = str(orig).lower()
    if code == "23505" or "duplicate key" in text or "unique constraint" in text:
        return "같은 이름(키)의 항목이 이미 있습니다. 다른 값을 사용하세요."
    if code == "23502" or "not-null" in text or "not null" in text:
        return "필수 값이 비어 있어 저장할 수 없습니다."
    return "다른 항목과 연결되어 있어 처리할 수 없습니다. 연결된 하위 항목을 먼저 정리하세요."


class DynamicCORSMiddleware:
    """요청 시점에 settings 에서 허용 origin 을 읽는 CORS 미들웨어.

    settings.cors_origins 가 변경된 경우에만 내부 CORSMiddleware 를 재생성한다.
    """

    def __init__(self, app):
        self.app = app
        self._inner = None
        self._origins_snapshot = None

    def _get_inner(self):
        """현재 허용 origin 으로 만든 CORSMiddleware 를 돌려준다(설정이 바뀐 경우에만 재생성)."""
        current = tuple(settings.cors_origins)
        if current != self._origins_snapshot:
            logger.info("CORS 허용 origin 적용: count=%d origins=%s", len(current), ", ".join(current))
            self._inner = CORSMiddleware(
                app=self.app,
                allow_origins=list(current),
                allow_credentials=True,
                allow_methods=["*"],
                allow_headers=["*"],
            )
            self._origins_snapshot = current
        return self._inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        await self._get_inner()(scope, receive, send)


# Starlette 는 나중에 추가한 미들웨어가 가장 바깥을 감싼다 — CORS 가 인증 게이트보다 먼저 처리되어
# 게이트가 돌려준 401/403 응답에도 CORS 헤더가 붙는다.
app.add_middleware(DynamicCORSMiddleware)

from fastapi import Depends as _Depends  # noqa: E402

from app.permissions.router import require_menu  # noqa: E402
from app.permissions.router import router as permissions_router


def _menu_guard(menu_key: str) -> list:
    """메뉴 권한 서버 강제 — 차단된 메뉴의 전용 API 를 403 (SERVER_ENFORCED_MENUS 와 일치)."""
    return [_Depends(require_menu(menu_key))]


# 스키마 레지스트리는 맨 앞에 — 기계 클라이언트가 자주 부르는 경로라, 라우트 수백 개를 순서대로 비교하는 비용(요청당 약 1ms)을
# 줄인다. 경로 접두어(/api/v1/schema-registry)가 고유해 다른 라우트와 겹치지 않는다.
app.include_router(schema_registry_router, prefix="/api/v1")
# 외부 연동 API(/external/*)도 자주 불리므로 앞쪽에 둔다 — 라우트는 순서대로 비교한다(TODO-086)
app.include_router(external_router, prefix="/api/v1")
app.include_router(permissions_router, prefix="/api/v1")
app.include_router(catalog_router, prefix="/api/v1")
app.include_router(agents_router, prefix="/api/v1", dependencies=_menu_guard("ai-agents"))
app.include_router(apis_router, prefix="/api/v1", dependencies=_menu_guard("apis"))
app.include_router(mcp_servers_router, prefix="/api/v1", dependencies=_menu_guard("mcp-servers"))
app.include_router(mcp_deployments_router, prefix="/api/v1", dependencies=_menu_guard("mcp-servers"))
app.include_router(topology_router, prefix="/api/v1")
app.include_router(catalogs_router, prefix="/api/v1")
app.include_router(sync_runs_router, prefix="/api/v1")
app.include_router(taxonomy_router, prefix="/api/v1")
app.include_router(comments_router, prefix="/api/v1")
app.include_router(ratings_router, prefix="/api/v1")  # 이용자 평가(TODO-096) — /catalog/datasets/{id}/ratings
app.include_router(notifications_router, prefix="/api/v1")  # 내 알림 — 본인 것만, 메뉴 권한 없음
app.include_router(filesystem_router, prefix="/api/v1")
app.include_router(models_router, prefix="/api/v1", dependencies=_menu_guard("models"))
app.include_router(model_store_router, prefix="/api/v1")
app.include_router(oci_hub_router, prefix="/api/v1", dependencies=_menu_guard("oci-hub"))
# /api/2.1/unity-catalog (추가 prefix 없음) — MLflow 클라이언트용 모델 API 도 MLflow 모델 메뉴 권한으로 막는다(DEF-119)
app.include_router(uc_compat_router, dependencies=_menu_guard("models"))
app.include_router(search_router, prefix="/api/v1")
app.include_router(hub_router, prefix="/api/v1")  # 사용자 포털 데이터 목록 · 조회수(TODO-UI-003)
app.include_router(board_router, prefix="/api/v1")  # 정보공유 — 공지사항 · 활용 사례 · FAQ(TODO-UI-004)
app.include_router(support_router, prefix="/api/v1")  # 데이터 요청 지원센터 — 제공 요청 · 오류 신고(TODO-UI-007)
app.include_router(quality_router, prefix="/api/v1")
app.include_router(settings_router, prefix="/api/v1")
app.include_router(standard_router, prefix="/api/v1")
app.include_router(usermgr_router, prefix="/api/v1")
app.include_router(apikeys_router, prefix="/api/v1")
app.include_router(audit_router, prefix="/api/v1")
app.include_router(ai_router, prefix="/api/v1")
app.include_router(alert_router, prefix="/api/v1", dependencies=_menu_guard("alerts"))
app.include_router(auth_router, prefix="/api/v1")  # SSO 인증용 추가
app.include_router(federation_router, prefix="/api/v1", dependencies=_menu_guard("federation"))
app.include_router(federation_export_router, prefix="/api/v1")
app.include_router(impala_profile_router, prefix="/api/v1")
app.include_router(change_mgmt_router, prefix="/api/v1")
app.include_router(access_router, prefix="/api/v1")  # 데이터셋 이용 신청(TODO-083)


# 호출이 가장 많은 경로 — 에이전트 런타임이 초당 수백~수천 번 부른다. Starlette 는 경로를 등록 순서대로 하나씩 맞춰 보므로
# (경로 700여 개 중 170번째쯤) 이 경로들을 맨 앞으로 옮겨 요청마다 드는 비교를 없앤다(TODO-AGT-005). 같은 메서드로 이
# 경로에 맞는 다른 라우트가 없어야 순서를 바꿔도 결과가 같다 — tests/test_agent_ingest_perf.py 가 확인한다.
HOT_ROUTES = (
    ("POST", "/api/v1/ai-agents/{name}/hook-events"),
    ("POST", "/api/v1/ai-agents/{name}/invocations"),
    ("POST", "/api/v1/ai-agents/{name}/invocations/batch"),
    ("GET", "/api/v1/ai-agents/{name}/policy"),
)


def _prioritize_hot_routes() -> None:
    hot = []
    for method, path in HOT_ROUTES:
        hot += [r for r in app.router.routes
                if getattr(r, "path", None) == path and method in (getattr(r, "methods", None) or ())]
    if hot:
        app.router.routes[:] = hot + [r for r in app.router.routes if r not in hot]


_prioritize_hot_routes()



@app.get("/health")
async def health():
    """헬스 체크 엔드포인트."""
    uptime_seconds = int(time.monotonic() - _start_time)
    return {
        "status": "ok",
        "service": "argus-catalog-server",
        "uptime": uptime_seconds,
        "version": __version__,
    }


def run() -> None:
    """콘솔 스크립트 진입점.

    ``--config-yaml``/``--config-properties`` 가 있으면 그 경로로 설정을 다시 읽고, 없으면 기본 위치의
    설정 파일이 하나라도 있어야 한다(둘 다 없으면 도움말을 출력하고 종료 코드 1).
    """
    parser = argparse.ArgumentParser(
        prog="argus-catalog-server",
        description="Catalog Server - Data catalog management server for Argus platform.",
    )
    parser.add_argument("--config-yaml", metavar="PATH", help="Path to YAML config file")
    parser.add_argument("--config-properties", metavar="PATH", help="Path to properties file")
    parser.add_argument("--role", choices=("all", "api", "worker"),
                        help="all: API + background jobs (default), api: API only, worker: background jobs only")
    parser.add_argument("--workers", type=int, metavar="N", help="Number of API worker processes")
    args = parser.parse_args()

    if args.role:
        os.environ["ARGUS_CATALOG_ROLE"] = args.role
    if args.config_yaml or args.config_properties:
        from app.core.config import init_settings
        # 다중 워커의 자식 프로세스도 같은 설정 파일을 읽도록 환경변수로 넘긴다
        if args.config_yaml:
            os.environ["ARGUS_CATALOG_SERVER_CONFIG_YAML"] = str(Path(args.config_yaml).resolve())
        if args.config_properties:
            os.environ["ARGUS_CATALOG_SERVER_CONFIG_PROPERTIES"] = str(Path(args.config_properties).resolve())
        init_settings(
            yaml_path=args.config_yaml,
            properties_path=args.config_properties,
        )
    elif args.role:
        settings.__init__()
    else:
        yaml_exists = settings.config_yaml_path.is_file()
        props_exists = settings.config_properties_path.is_file()
        if not yaml_exists and not props_exists:
            parser.print_help()
            print()
            print(
                f"Error: No configuration files found at default location:\n"
                f"  - {settings.config_yaml_path}\n"
                f"  - {settings.config_properties_path}\n"
            )
            sys.exit(1)

    if settings.role not in ("all", "api", "worker"):
        print(f"Error: server.role 은 all · api · worker 중 하나여야 합니다: {settings.role!r}")
        sys.exit(1)
    if settings.role == "worker":
        # HTTP 없이 기동 시퀀스와 백그라운드 작업만 — SIGTERM·SIGINT 로 끝낸다
        asyncio.run(_run_worker())
        return

    workers = args.workers or settings.workers
    if workers > 1:
        # 다중 워커는 자식 프로세스가 앱을 새로 import 해야 하므로 import 문자열로 넘긴다
        uvicorn.run(
            "app.main:app",
            host=settings.host,
            port=settings.port,
            workers=workers,
            log_level=settings.log_level.lower(),
        )
        return
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


async def _run_worker() -> None:
    """worker 역할: lifespan(기동 시퀀스 + 백그라운드 작업)만 돌리고 종료 신호를 기다린다."""
    import signal

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # pragma: no cover — Windows
            pass
    async with lifespan(app):
        logger.info("worker 역할로 실행 중 — HTTP 는 열지 않습니다")
        await stop.wait()


if __name__ == "__main__":
    run()
