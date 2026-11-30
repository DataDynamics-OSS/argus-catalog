# SPDX-License-Identifier: Apache-2.0
"""메타데이터 sync 데몬의 REST 관리 API.

각 데이터 소스(Hive/Kudu/Greenplum/MySQL/PostgreSQL/Oracle/MSSQL/Trino/StarRocks/Iceberg REST/
Impala) 별로 (1) 스케줄러 등록/조회, (2) 연결 설정 갱신 및 테스트, (3) 수동 sync 트리거,
(4) 외부 audit hook(쿼리 이력/lineage) 수신을 처리한다. 데이터 소스 등록은 시작 시
``_init_datasources`` 에서 ``settings.<datasource>_enabled`` 플래그 기반으로 일괄 수행하고,
연결 설정 변경 엔드포인트는 sync 객체를 재생성한 뒤 스케줄러 ``replace`` 로 교체한다(키가
바뀌었으면 같은 타입의 옛 키 잡을 먼저 제거).
"""

import asyncio
import hmac
import logging
import threading
import time
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import DataError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import AfterValidator, BaseModel, Field
from starlette.responses import JSONResponse

from sync.core.base import ALLOWED_ORIGINS, normalize_origin
from sync.core.catalog_client import CatalogClient
from sync.core.config import settings
from sync.core.database import init_db
from sync.core.scheduler import SyncScheduler
from sync import __version__
from sync.datasources.hive.query_history import HiveQueryEvent, save_query_event
from sync.datasources.hive.sync import HiveMetastoreSync

logger = logging.getLogger(__name__)

# Global state
_scheduler = SyncScheduler()
_impala_scheduler = None
# 데이터 소스별 수집 작업(/v2/jobs) — 카탈로그 백엔드가 접속 정보·범위를 담아 보낸다
from sync.jobs.manager import JobManager  # noqa: E402

_jobs = JobManager(settings, lambda s: CatalogClient(s), max_workers=settings.job_workers)
_start_time: float = 0.0
_recompute_lock = threading.Lock()  # 관계 재계산 수동 트리거 중복 실행 방지

# 라우트 핸들러는 동기 I/O(SQLAlchemy·requests·원천 커넥션·전체 sync/재계산)를 하므로 일반
# ``def`` 로 둔다 — FastAPI 가 threadpool 에서 실행해 이벤트 루프(/health·수집 hook)를 막지 않는다.
# I/O 없는 /health, 미들웨어, lifespan 만 ``async def``.


def _init_datasources() -> None:
    """활성화된(``*_enabled = True``) 데이터 소스들을 스케줄러에 일괄 등록.

    Impala 만 쿼리 수집 전용이라 별도 스케줄러(``_impala_scheduler``) 를 사용한다.
    """
    global _impala_scheduler
    client = CatalogClient(settings)
    logger.info("Initializing datasource syncs")

    # Hive
    if settings.hive_enabled:
        hive_sync = HiveMetastoreSync(client, settings)
        _scheduler.register(
            hive_sync,
            interval_minutes=settings.hive_schedule_interval_minutes,
            enabled=settings.hive_schedule_enabled,
        )

    # Kudu
    if settings.kudu_enabled:
        from sync.datasources.kudu.sync import KuduMetadataSync

        kudu_sync = KuduMetadataSync(client, settings)
        _scheduler.register(
            kudu_sync,
            interval_minutes=settings.kudu_schedule_interval_minutes,
            enabled=settings.kudu_schedule_enabled,
        )

    # Greenplum
    if settings.greenplum_enabled:
        from sync.datasources.greenplum.sync import GreenplumMetadataSync

        gp_sync = GreenplumMetadataSync(client, settings)
        _scheduler.register(
            gp_sync,
            interval_minutes=settings.greenplum_schedule_interval_minutes,
            enabled=settings.greenplum_schedule_enabled,
        )

    # MySQL
    if settings.mysql_enabled:
        from sync.datasources.mysql.sync import MysqlMetadataSync

        mysql_sync = MysqlMetadataSync(client, settings)
        _scheduler.register(
            mysql_sync,
            interval_minutes=settings.mysql_schedule_interval_minutes,
            enabled=settings.mysql_schedule_enabled,
        )

    # PostgreSQL
    if settings.postgresql_enabled:
        from sync.datasources.postgresql.sync import PostgresqlMetadataSync

        pg_sync = PostgresqlMetadataSync(client, settings)
        _scheduler.register(
            pg_sync,
            interval_minutes=settings.postgresql_schedule_interval_minutes,
            enabled=settings.postgresql_schedule_enabled,
        )

    # Oracle
    if settings.oracle_enabled:
        from sync.datasources.oracle.sync import OracleMetadataSync

        oracle_sync = OracleMetadataSync(client, settings)
        _scheduler.register(
            oracle_sync,
            interval_minutes=settings.oracle_schedule_interval_minutes,
            enabled=settings.oracle_schedule_enabled,
        )

    # MSSQL
    if settings.mssql_enabled:
        from sync.datasources.mssql.sync import MssqlMetadataSync

        mssql_sync = MssqlMetadataSync(client, settings)
        _scheduler.register(
            mssql_sync,
            interval_minutes=settings.mssql_schedule_interval_minutes,
            enabled=settings.mssql_schedule_enabled,
        )

    # Trino (metadata sync)
    if settings.trino_sync_enabled:
        from sync.datasources.trino.sync import TrinoMetadataSync

        trino_sync = TrinoMetadataSync(client, settings)
        _scheduler.register(
            trino_sync,
            interval_minutes=settings.trino_schedule_interval_minutes,
            enabled=settings.trino_schedule_enabled,
        )

    # StarRocks (metadata sync)
    if settings.starrocks_sync_enabled:
        from sync.datasources.starrocks.sync import StarrocksMetadataSync

        sr_sync = StarrocksMetadataSync(client, settings)
        _scheduler.register(
            sr_sync,
            interval_minutes=settings.starrocks_schedule_interval_minutes,
            enabled=settings.starrocks_schedule_enabled,
        )

    # Iceberg REST Catalog (Polaris / Nessie / Lakekeeper 등)
    if settings.iceberg_rest_enabled:
        from sync.datasources.iceberg_rest.sync import IcebergRestMetadataSync

        ice_sync = IcebergRestMetadataSync(client, settings)
        _scheduler.register(
            ice_sync,
            interval_minutes=settings.iceberg_rest_schedule_interval_minutes,
            enabled=settings.iceberg_rest_schedule_enabled,
        )

    # Impala (query collection via Cloudera Manager API)
    if settings.impala_enabled:
        from sync.datasources.impala.collector import ImpalaQueryCollector
        from sync.datasources.impala.scheduler import ImpalaCollectorScheduler

        collector = ImpalaQueryCollector(
            cm_host=settings.impala_cm_host,
            cm_port=settings.impala_cm_port,
            cm_username=settings.impala_cm_username,
            cm_password=settings.impala_cm_password,
            cluster_name=settings.impala_cm_cluster_name,
            service_name=settings.impala_cm_service_name,
            datasource_id=settings.impala_datasource_id,
            tls_enabled=settings.impala_cm_tls_enabled,
            tls_verify=settings.impala_cm_tls_verify,
            api_version=settings.impala_cm_api_version,
        )
        _impala_scheduler = ImpalaCollectorScheduler(
            collector=collector,
            interval_minutes=settings.impala_schedule_interval_minutes,
        )

    logger.info("데이터 소스 sync 등록 완료: registered=%d impala_collector=%s",
                len(_scheduler._syncs), _impala_scheduler is not None)


def _warn_insecure_settings() -> None:
    """보안상 위험한 설정으로 기동할 때 경고 로그를 남긴다(기동은 막지 않음)."""
    if not settings.sync_api_token:
        logger.warning(
            "server.api_token 이 설정되지 않아 관리 API(수동 sync·연결 변경·discover 등)가 "
            "인증 없이 노출됩니다. 운영 환경에서는 server.api_token(또는 "
            "ARGUS_METADATA_SYNC_API_TOKEN)을 설정하세요."
        )
    if getattr(settings, "collector_token", ""):
        pass  # 적재 경로는 collector_token 으로 보호
    elif settings.sync_api_token and getattr(settings, "api_token_protect_ingest", False):
        pass  # 적재 경로도 API 토큰으로 보호
    else:
        logger.warning(
            "수집 훅 적재 경로(/collector/*/query)가 인증 없이 열려 있습니다(누구나 쿼리 이력 주입 가능). "
            "server.collector_token(훅의 X-Argus-Collector-Token 과 같은 값)을 설정하세요."
        )
    from sync.core.auth import catalog_credentials_warning
    warning = catalog_credentials_warning(settings)
    if warning:
        logger.warning(warning)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI lifecycle: DB 초기화 → 데이터 소스 등록 → 스케줄러 기동 / 종료 시 역순 정지."""
    global _start_time
    _start_time = time.monotonic()
    logger.info("metadata-sync API 서버 시작: version=%s", __version__)
    _warn_insecure_settings()
    init_db(settings)
    _init_datasources()
    _scheduler.start()
    _jobs.start()
    if _impala_scheduler and settings.impala_schedule_enabled:
        _impala_scheduler.start()
        logger.info("Impala collector scheduler started")
    yield
    logger.info("Shutting down schedulers")
    if _impala_scheduler:
        _impala_scheduler.stop()
    _scheduler.stop()
    _jobs.stop()
    logger.info("metadata-sync API 서버 종료")


app = FastAPI(
    title="Argus Catalog Metadata Sync",
    version=__version__,
    lifespan=lifespan,
)

# CORS — cors_origins 설정 반영. "*" + credentials 동시 사용은 브라우저가 거부하므로 분기.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=("*" not in settings.cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)


# 인증 없이 열어 두는 경로 — 헬스체크와 API 문서(스키마만 노출, 데이터 없음).
_PUBLIC_PATHS = frozenset({"/health", "/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"})
# 외부 수집 훅(Hive hook / Impala agent / Trino listener / StarRocks plugin)이 호출하는
# 적재 경로. ``server.collector_token`` 이 설정되면 이 경로는 ``X-Argus-Collector-Token`` 만
# 검사한다(훅 4종 모두 이 헤더 전송 지원). 미설정이면 기본은 API 토큰 검사에서 제외하고,
# ``server.api_token_protect_ingest: true`` 로 켜면 이 경로도 API 토큰을 요구한다.
_INGEST_PATHS = frozenset({
    "/collector/hive/query",
    "/collector/impala/query",
    "/collector/trino/query",
    "/collector/starrocks/query",
})


def _requires_api_token(method: str, path: str) -> bool:
    """이 요청이 API 토큰 검사 대상인지(토큰이 설정된 경우에 한해 호출)."""
    if method == "OPTIONS":  # CORS preflight
        return False
    if path in _PUBLIC_PATHS:
        return False
    if path in _INGEST_PATHS and method == "POST":
        return bool(getattr(settings, "api_token_protect_ingest", False))
    return True


def _extract_api_token(request) -> str:
    """``X-API-Token`` 헤더, 없으면 ``Authorization: Bearer`` 값을 꺼낸다(없으면 빈 문자열)."""
    token = request.headers.get("X-API-Token")
    if token:
        return token
    auth = request.headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""

COLLECTOR_TOKEN_HEADER = "X-Argus-Collector-Token"


def _token_ok(given: str | None, expected: str) -> bool:
    """상수 시간 비교(``hmac.compare_digest``)로 토큰 일치 여부 — 타이밍 공격 방지."""
    return bool(given) and hmac.compare_digest(given.encode(), expected.encode())


@app.middleware("http")
async def _api_token_guard(request, call_next):
    """토큰 인증 — 각 토큰이 미설정이면 그 범위는 무인증(기존 동작 유지, 기동 시 경고).

    - 수집 적재 경로(``POST /collector/{platform}/query``): ``server.collector_token`` 이 설정돼 있으면
      ``X-Argus-Collector-Token`` 만 검사한다(관리 토큰을 hook 에 배포하지 않도록 범위 분리).
      미설정이면 아래 API 토큰 규칙(``api_token_protect_ingest``)을 따른다.
    - 그 외: ``server.api_token`` 설정 시 헬스체크·문서 외 모든 엔드포인트에 강제한다. 읽기(GET)도
      원본 테이블 목록(discover)·쿼리 프로파일 등 데이터를 노출하므로 예외를 두지 않는다.
      토큰은 ``X-API-Token`` 또는 ``Authorization: Bearer`` 로 전달.
    """
    method, path = request.method, request.url.path
    collector_token = getattr(settings, "collector_token", "") or ""
    if method == "POST" and path in _INGEST_PATHS and collector_token:
        if not _token_ok(request.headers.get(COLLECTOR_TOKEN_HEADER), collector_token):
            logger.warning("수집 토큰 인증 실패(401): method=%s path=%s client=%s", method, path,
                           request.client.host if request.client else None)
            return JSONResponse(
                status_code=401,
                content={"detail": f"Invalid or missing {COLLECTOR_TOKEN_HEADER}"},
            )
        return await call_next(request)
    expected = settings.sync_api_token or ""
    if expected and _requires_api_token(method, path):
        if not _token_ok(_extract_api_token(request), expected):
            logger.warning("API 토큰 인증 실패(401): method=%s path=%s client=%s", method, path,
                           request.client.host if request.client else None)
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid or missing X-API-Token"},
            )
    return await call_next(request)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    """헬스체크 — 상태·서비스명·가동 시간(초)·버전. 인증 없이 공개."""
    uptime_seconds = int(time.monotonic() - _start_time)
    return {
        "status": "ok",
        "service": "argus-catalog-metadata-sync",
        "uptime": uptime_seconds,
        "version": __version__,
    }


# ---------------------------------------------------------------------------
# v2 — 데이터 소스별 연결 테스트·수집 작업 (design/datasource-sync-scope-design.md §5.2)
# ---------------------------------------------------------------------------

class V2TestRequest(BaseModel):
    type: str
    config: dict = {}


class V2JobRequest(BaseModel):
    job_id: int = Field(ge=1)
    type: str
    datasource_key: str = Field(min_length=1, max_length=200)
    config: dict = {}
    scope: dict


@app.post("/v2/test")
async def v2_test(req: V2TestRequest):
    """받은 접속 정보로 원본 연결만 확인한다(수집·카탈로그 접근 없음). 실패해도 200 + ok=false."""
    from sync.jobs.adapters import JobConfigError, build_job_sync

    def _test() -> dict:
        start = time.monotonic()
        try:
            sync = build_job_sync(None, settings, req.type, req.config, "connection-test", None,
                                  require_scope=False)
        except JobConfigError as e:
            return {"ok": False, "message": str(e)}
        try:
            if not sync.connect():
                # 어댑터가 실패 사유를 분류해 두었으면(connect_error) 그 문구를 쓴다
                reason = getattr(sync, "connect_error", None)
                return {"ok": False, "message": reason or "연결하지 못했습니다 — 주소·포트·인증 정보를 확인하세요."}
            return {"ok": True, "message": "연결 성공", "latency_ms": int((time.monotonic() - start) * 1000)}
        except Exception as e:  # noqa: BLE001 — 사유 분류만 응답, 상세는 로그
            logger.warning("v2 연결 테스트 예외: type=%s err=%r", req.type, e)
            return {"ok": False, "message": f"연결하지 못했습니다 ({type(e).__name__})."}
        finally:
            try:
                sync.disconnect()
            except Exception:  # noqa: BLE001
                pass

    # 드라이버 호출이 blocking 이라 워커 스레드에서, 15초 넘으면 시간 초과로 응답
    try:
        return await asyncio.wait_for(asyncio.to_thread(_test), timeout=15)
    except asyncio.TimeoutError:
        logger.warning("v2 연결 테스트 시간 초과: type=%s", req.type)
        return {"ok": False, "message": "연결 시간이 초과되었습니다(15초)."}


class V2BrowseRequest(BaseModel):
    type: str = Field(min_length=1, max_length=50)
    config: dict = {}
    path: list[str] = Field(default_factory=list, max_length=10)


@app.post("/v2/browse")
async def v2_browse(req: V2BrowseRequest):
    """받은 접속 정보로 원본을 열어 ``path`` 바로 아래 컨테이너 목록을 돌려준다(수집 범위 선택용).

    설정 오류 422, 연결 실패 502, 30초 넘으면 504.
    """
    from sync.jobs.adapters import JobConfigError, build_job_sync
    from sync.jobs.browse import browse

    def _browse() -> list[dict]:
        sync = build_job_sync(None, settings, req.type, req.config, "browse", None, require_scope=False)
        try:
            if not sync.connect():
                raise ConnectionError(getattr(sync, "connect_error", None)
                                      or "연결하지 못했습니다 — 주소·포트·인증 정보를 확인하세요.")
            return browse(sync, req.type, req.path)
        finally:
            try:
                sync.disconnect()
            except Exception:  # noqa: BLE001
                pass

    try:
        items = await asyncio.wait_for(asyncio.to_thread(_browse), timeout=30)
    except JobConfigError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except ConnectionError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except asyncio.TimeoutError:
        logger.warning("v2 탐색 시간 초과: type=%s path=%s", req.type, req.path)
        raise HTTPException(status_code=504, detail="원본 탐색 시간이 초과되었습니다(30초).")
    except Exception as e:  # noqa: BLE001 — 사유 분류만 응답, 상세는 로그
        logger.warning("v2 탐색 실패: type=%s path=%s err=%r", req.type, req.path, e)
        raise HTTPException(status_code=502, detail=f"원본을 탐색하지 못했습니다 ({type(e).__name__}).")
    return {"items": items}


@app.post("/v2/jobs", status_code=202)
def v2_submit_job(req: V2JobRequest):
    """수집 작업을 큐에 넣고 바로 202. 같은 job_id 는 기존 상태를 돌려준다. 설정 오류 422, 같은 데이터 소스 실행 중 409."""
    from sync.jobs.adapters import JobConfigError
    from sync.jobs.manager import DatasourceBusyError

    try:
        job, created = _jobs.submit(req.job_id, req.type, req.datasource_key, req.config, req.scope)
    except JobConfigError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except DatasourceBusyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {**job.public(), "accepted": created}


@app.get("/v2/jobs")
def v2_list_jobs():
    """보관 중인 작업 목록(실행 중·대기·최근 종료). 접속 정보는 담지 않는다."""
    return [j.public() for j in _jobs.list()]


@app.get("/v2/jobs/{job_id}")
def v2_get_job(job_id: int):
    """작업 상태·진행률. 없으면 404(재시작으로 사라졌거나 보관 시간이 지남)."""
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return job.public()


@app.delete("/v2/jobs/{job_id}")
def v2_cancel_job(job_id: int):
    """취소 요청 — 다음 테이블로 넘어갈 때 멈춘다. 없으면 404."""
    job = _jobs.cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return job.public()


@app.get("/v2/status")
def v2_status():
    """작업 서비스 상태 — 워커 수·실행 중·대기·버전(관리 화면 상단 표시용)."""
    return {**_jobs.status(), "version": __version__}


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

@app.get("/sync/status")
def get_all_status():
    """등록된 모든 데이터 소스의 sync 상태."""
    return _scheduler.get_all_status()


@app.get("/sync/{datasource}/status")
def get_datasource_status(datasource: str):
    """특정 데이터 소스의 sync 상태. 미등록이면 404."""
    status = _scheduler.get_status(datasource)
    if not status["registered"]:
        logger.debug("미등록 데이터 소스 상태 조회: datasource=%s", datasource)
        raise HTTPException(status_code=404, detail=f"Datasource '{datasource}' is not registered")
    return status


# ---------------------------------------------------------------------------
# Trigger sync
# ---------------------------------------------------------------------------

@app.post("/sync/{datasource}/run")
async def trigger_sync(datasource: str):
    """데이터 소스의 메타데이터 sync 를 즉시 실행하고 결과를 반환한다(미등록이면 404).

    원본 DB 드라이버·카탈로그 HTTP 호출이 모두 동기(blocking)이므로 워커 스레드에서
    실행한다 — 이벤트 루프에서 직접 돌리면 sync 가 끝날 때까지 서버 전체가 멈춘다.
    """
    logger.info("Manual sync triggered: datasource=%s", datasource)
    result = await asyncio.to_thread(_scheduler.run_now, datasource)
    if result is None:
        logger.warning("Manual sync requested for unregistered datasource: %s", datasource)
        raise HTTPException(status_code=404, detail=f"Datasource '{datasource}' is not registered")
    return result.to_dict()


# ---------------------------------------------------------------------------
# Discover
# ---------------------------------------------------------------------------

@app.get("/sync/{datasource}/discover")
async def discover(datasource: str):
    """sync 없이 데이터 소스의 테이블 목록을 탐색한다. 미등록 404, 연결 실패 502."""
    if datasource not in _scheduler._syncs:
        logger.debug("미등록 데이터 소스 discover 요청: datasource=%s", datasource)
        raise HTTPException(status_code=404, detail=f"Datasource '{datasource}' is not registered")
    registered = _scheduler._syncs[datasource]
    # 스케줄러에 등록된 인스턴스를 그대로 쓰면 진행 중인 sync 의 연결을 disconnect 로 끊을 수
    # 있으므로 같은 설정으로 별도 인스턴스를 만든다(모든 어댑터 생성자는 (client, settings)).
    sync = type(registered)(registered.client, registered.settings)

    def _discover() -> list[dict] | None:
        try:
            if not sync.connect():
                return None
            return sync.discover()
        finally:
            sync.disconnect()

    # blocking 드라이버 호출 → 워커 스레드에서 실행해 이벤트 루프를 막지 않는다.
    tables = await asyncio.to_thread(_discover)
    if tables is None:
        logger.warning("discover 실패 — 데이터 소스 연결 불가: datasource=%s", datasource)
        raise HTTPException(status_code=502, detail="Failed to connect to data source")
    logger.debug("discover 완료: datasource=%s count=%d", datasource, len(tables))
    return {"datasource": datasource, "tables": tables, "count": len(tables)}


# ---------------------------------------------------------------------------
# Schedule configuration
# ---------------------------------------------------------------------------

def _validate_origin(value: str) -> str:
    """연결 설정의 origin — 카탈로그가 받는 값(PROD/DEV/STAGING)만 허용(대소문자 무시).

    잘못된 값을 그대로 저장하면 이후 모든 dataset 생성이 카탈로그에서 422 로 실패하므로
    API 단계에서 422 로 거절한다.
    """
    normalized = normalize_origin(value)
    if normalized is None:
        raise ValueError(f"origin must be one of {', '.join(ALLOWED_ORIGINS)}")
    return normalized


Origin = Annotated[str, AfterValidator(_validate_origin)]


def _registered_key_of(sync_cls) -> str | None:
    """같은 어댑터 타입으로 등록된 스케줄러 키(타입당 인스턴스 하나)."""
    for name, existing in list(_scheduler._syncs.items()):
        if type(existing) is sync_cls:
            return name
    return None


def _connection_updated(new_sync, label: str) -> dict:
    """연결 설정 변경 응답 — 이후 ``/sync/{datasource}/…`` 에 쓸 등록 키를 함께 돌려준다(TODO-008).

    키는 설정한 ``datasource_id``(비우면 타입 이름)이며 스케줄러 등록 키와 같다.
    """
    return {
        "status": "ok",
        "message": f"{label} connection updated",
        "datasource": new_sync.datasource_name,
    }


def _current_schedule(new_sync) -> dict:
    """연결 설정 변경 시 이어받을 스케줄 — 현재 등록된 잡의 interval/enabled 가 우선.

    API(``PUT /sync/{ds}/schedule``) 로 바꾼 스케줄이 연결 변경 때 설정 파일 값으로 되돌아가
    비활성화한 스케줄이 몰래 재활성화되지 않도록 한다. 미등록이면 설정값.
    """
    key = _registered_key_of(type(new_sync))
    current = _scheduler.get_schedule(key) if key else None
    if current:
        return {"interval_minutes": current["interval_minutes"], "enabled": current["enabled"]}
    prefix = new_sync.settings_prefix
    return {
        "interval_minutes": getattr(settings, f"{prefix}_schedule_interval_minutes"),
        "enabled": getattr(settings, f"{prefix}_schedule_enabled"),
    }


def _persist_schedule(datasource: str, interval_minutes: int, enabled: bool) -> None:
    """스케줄 변경을 런타임 settings 에도 반영 — 이후 재등록·조회가 같은 값을 보도록."""
    sync = _scheduler._syncs.get(datasource)
    prefix = getattr(sync, "settings_prefix", "") if sync is not None else ""
    if not prefix or not hasattr(settings, f"{prefix}_schedule_enabled"):
        logger.debug("스케줄 settings 반영 생략(설정 접두사 없음): datasource=%s", datasource)
        return
    setattr(settings, f"{prefix}_schedule_interval_minutes", interval_minutes)
    setattr(settings, f"{prefix}_schedule_enabled", enabled)

class ScheduleUpdate(BaseModel):
    """스케줄 변경 요청 — interval 0 이면 enabled 여도 타이머를 걸지 않는다."""

    interval_minutes: int = Field(ge=0)
    enabled: bool


@app.put("/sync/{datasource}/schedule")
def update_schedule(datasource: str, req: ScheduleUpdate):
    """데이터 소스의 sync 스케줄을 바꾼다(즉시 반영 + 런타임 settings 반영). 미등록이면 404."""
    if not _scheduler.update_schedule(datasource, req.interval_minutes, req.enabled):
        logger.warning("Schedule update for unregistered datasource: %s", datasource)
        raise HTTPException(status_code=404, detail=f"Datasource '{datasource}' is not registered")
    _persist_schedule(datasource, req.interval_minutes, req.enabled)

    logger.info(
        "Schedule updated: datasource=%s, interval_minutes=%d, enabled=%s",
        datasource, req.interval_minutes, req.enabled,
    )
    return {
        "status": "ok",
        "datasource": datasource,
        "interval_minutes": req.interval_minutes,
        "enabled": req.enabled,
    }


@app.get("/sync/{datasource}/schedule")
def get_schedule(datasource: str):
    """데이터 소스의 현재 sync 스케줄. 미등록이면 404.

    스케줄러에 등록된 키(타입 문자열 또는 설정한 datasource_id) 기준으로 실제 적용 중인 값을
    돌려준다 — API 로 바꾼 스케줄도 반영된다.
    """
    current = _scheduler.get_schedule(datasource)
    if current is None:
        raise HTTPException(status_code=404, detail=f"Datasource '{datasource}' is not registered")
    return current


# ---------------------------------------------------------------------------
# Connection configuration
# ---------------------------------------------------------------------------

class HiveConnectionUpdate(BaseModel):
    # catalog 의 ``catalog_datasources.datasource_id`` 와 매칭. 비우면 type fallback.
    datasource_id: str = "hive"
    metastore_host: str
    metastore_port: int = 9083
    kerberos_enabled: bool = False
    kerberos_principal: str = ""
    kerberos_keytab: str = ""
    databases: list[str] = []
    exclude_databases: list[str] = ["sys", "information_schema"]
    origin: Origin = "PROD"


@app.put("/sync/hive/connection")
def update_hive_connection(req: HiveConnectionUpdate):
    """Hive Metastore 연결 설정을 런타임 settings 에 반영하고 sync 어댑터를 교체한다."""
    settings.hive_datasource_id = req.datasource_id or "hive"
    settings.hive_metastore_host = req.metastore_host
    settings.hive_metastore_port = req.metastore_port
    settings.hive_kerberos_enabled = req.kerberos_enabled
    settings.hive_kerberos_principal = req.kerberos_principal
    settings.hive_kerberos_keytab = req.kerberos_keytab
    settings.hive_databases = req.databases
    settings.hive_exclude_databases = req.exclude_databases
    settings.hive_origin = req.origin

    # 신규 설정으로 sync 객체를 재생성한 뒤 replace 로 교체(키가 바뀌면 옛 키 잡은 제거)
    client = CatalogClient(settings)
    hive_sync = HiveMetastoreSync(client, settings)
    _scheduler.replace(hive_sync, **_current_schedule(hive_sync))
    logger.info(
        "Hive connection updated: host=%s, port=%d, kerberos=%s",
        req.metastore_host, req.metastore_port, req.kerberos_enabled,
    )

    return _connection_updated(hive_sync, "Hive")


@app.post("/sync/hive/test")
def test_hive_connection():
    """현재 설정으로 Hive Metastore 연결을 시험하고 DB 목록·테이블 수를 돌려준다(예외 시 502)."""
    client = CatalogClient(settings)
    hive_sync = HiveMetastoreSync(client, settings)
    try:
        connected = hive_sync.connect()
        if connected:
            dbs = hive_sync.discover()
            db_names = list({d["database"] for d in dbs})
            return {
                "status": "ok",
                "message": "Connection successful",
                "databases": sorted(db_names),
                "tables_count": len(dbs),
            }
        logger.warning("Hive connection test failed: host=%s", settings.hive_metastore_host)
        return {"status": "error", "message": "Failed to connect"}
    except Exception as e:
        logger.exception("Hive connection test raised exception")
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        hive_sync.disconnect()


# ---------------------------------------------------------------------------
# Kudu connection configuration
# ---------------------------------------------------------------------------

class KuduConnectionUpdate(BaseModel):
    # catalog 의 ``catalog_datasources.datasource_id`` 와 매칭. 비우면 type fallback.
    datasource_id: str = "kudu"
    master_addresses: str = "localhost:7051"
    table_filter: str = ""
    default_database: str = "default"
    parse_impala_naming: bool = True
    origin: Origin = "PROD"
    kerberos_enabled: bool = False
    kerberos_principal: str = ""
    kerberos_keytab: str = ""
    sasl_protocol_name: str = "kudu"
    require_authentication: bool = False
    encryption_policy: str = "optional"
    trusted_certificates: list[str] = []


@app.put("/sync/kudu/connection")
def update_kudu_connection(req: KuduConnectionUpdate):
    """Kudu 연결 설정을 런타임 settings 에 반영하고 sync 어댑터를 교체한다."""
    settings.kudu_datasource_id = req.datasource_id or "kudu"
    settings.kudu_master_addresses = req.master_addresses
    settings.kudu_table_filter = req.table_filter
    settings.kudu_default_database = req.default_database
    settings.kudu_parse_impala_naming = req.parse_impala_naming
    settings.kudu_origin = req.origin
    settings.kudu_kerberos_enabled = req.kerberos_enabled
    settings.kudu_kerberos_principal = req.kerberos_principal
    settings.kudu_kerberos_keytab = req.kerberos_keytab
    settings.kudu_sasl_protocol_name = req.sasl_protocol_name
    settings.kudu_require_authentication = req.require_authentication
    settings.kudu_encryption_policy = req.encryption_policy
    settings.kudu_trusted_certificates = req.trusted_certificates

    # 새 설정으로 sync 재등록
    from sync.datasources.kudu.sync import KuduMetadataSync

    client = CatalogClient(settings)
    kudu_sync = KuduMetadataSync(client, settings)
    _scheduler.replace(kudu_sync, **_current_schedule(kudu_sync))
    logger.info(
        "Kudu connection updated: masters=%s, kerberos=%s",
        req.master_addresses, req.kerberos_enabled,
    )

    return _connection_updated(kudu_sync, "Kudu")


@app.post("/sync/kudu/test")
def test_kudu_connection():
    """현재 설정으로 Kudu master 연결을 시험하고 테이블 수를 돌려준다(예외 시 502)."""
    from sync.datasources.kudu.sync import KuduMetadataSync

    client = CatalogClient(settings)
    kudu_sync = KuduMetadataSync(client, settings)
    try:
        connected = kudu_sync.connect()
        if connected:
            tables = kudu_sync.discover()
            return {
                "status": "ok",
                "message": "Connection successful",
                "tables_count": len(tables),
            }
        logger.warning("Kudu connection test failed: masters=%s", settings.kudu_master_addresses)
        return {"status": "error", "message": "Failed to connect"}
    except Exception as e:
        logger.exception("Kudu connection test raised exception")
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        kudu_sync.disconnect()


# ---------------------------------------------------------------------------
# Greenplum connection configuration
# ---------------------------------------------------------------------------

class GreenplumConnectionUpdate(BaseModel):
    # catalog 의 ``catalog_datasources.datasource_id`` 와 매칭. 비우면 type fallback.
    datasource_id: str = "greenplum"
    host: str = "localhost"
    port: int = 5432
    database: str = ""
    username: str = "gpadmin"
    password: str = ""
    databases: list[str] = []
    exclude_databases: list[str] = ["template0", "template1", "postgres"]
    schemas: list[str] = []
    exclude_schemas: list[str] = [
        "pg_catalog", "information_schema", "gp_toolkit", "pg_toast",
    ]
    origin: Origin = "PROD"


@app.put("/sync/greenplum/connection")
def update_greenplum_connection(req: GreenplumConnectionUpdate):
    """Greenplum 연결 설정을 런타임 settings 에 반영하고 sync 어댑터를 교체한다."""
    settings.greenplum_datasource_id = req.datasource_id or "greenplum"
    settings.greenplum_host = req.host
    settings.greenplum_port = req.port
    settings.greenplum_database = req.database
    settings.greenplum_username = req.username
    settings.greenplum_password = req.password
    settings.greenplum_databases = req.databases
    settings.greenplum_exclude_databases = req.exclude_databases
    settings.greenplum_schemas = req.schemas
    settings.greenplum_exclude_schemas = req.exclude_schemas
    settings.greenplum_origin = req.origin

    # 새 설정으로 sync 재등록
    from sync.datasources.greenplum.sync import GreenplumMetadataSync

    client = CatalogClient(settings)
    gp_sync = GreenplumMetadataSync(client, settings)
    _scheduler.replace(gp_sync, **_current_schedule(gp_sync))
    logger.info(
        "Greenplum connection updated: host=%s, port=%d, user=%s",
        req.host, req.port, req.username,
    )

    return _connection_updated(gp_sync, "Greenplum")


@app.post("/sync/greenplum/test")
def test_greenplum_connection():
    """현재 설정으로 Greenplum 연결을 시험하고 DB 목록·테이블 수를 돌려준다(예외 시 502)."""
    from sync.datasources.greenplum.sync import GreenplumMetadataSync

    client = CatalogClient(settings)
    gp_sync = GreenplumMetadataSync(client, settings)
    try:
        connected = gp_sync.connect()
        if connected:
            tables = gp_sync.discover()
            db_names = sorted({t["database"] for t in tables})
            return {
                "status": "ok",
                "message": "Connection successful",
                "databases": db_names,
                "tables_count": len(tables),
            }
        logger.warning("Greenplum connection test failed: host=%s", settings.greenplum_host)
        return {"status": "error", "message": "Failed to connect"}
    except Exception as e:
        logger.exception("Greenplum connection test raised exception")
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        gp_sync.disconnect()


# ---------------------------------------------------------------------------
# Iceberg REST Catalog connection configuration
# ---------------------------------------------------------------------------

class IcebergRestAuthUpdate(BaseModel):
    type: str = "none"          # "none" / "oauth2" / "bearer"
    token: str = ""             # bearer 토큰 (type=bearer 일 때)
    credential: str = ""        # "<client_id>:<secret>" (type=oauth2 일 때)
    scope: str = "PRINCIPAL_ROLE:ALL"


class IcebergRestConnectionUpdate(BaseModel):
    uri: str = "http://localhost:8181/api/catalog"
    datasource_id: str = "iceberg-rest"
    warehouse: str = ""
    auth: IcebergRestAuthUpdate = IcebergRestAuthUpdate()
    namespaces: list[str] = []
    exclude_namespaces: list[str] = []
    properties: dict[str, str] = {}
    origin: Origin = "PROD"


@app.put("/sync/iceberg-rest/connection")
def update_iceberg_rest_connection(req: IcebergRestConnectionUpdate):
    """Iceberg REST Catalog 연결 설정을 런타임 settings 에 반영하고 sync 어댑터를 교체한다."""
    settings.iceberg_rest_uri = req.uri
    settings.iceberg_rest_datasource_id = req.datasource_id or "iceberg-rest"
    settings.iceberg_rest_warehouse = req.warehouse
    settings.iceberg_rest_auth_type = req.auth.type
    settings.iceberg_rest_auth_token = req.auth.token
    settings.iceberg_rest_auth_credential = req.auth.credential
    settings.iceberg_rest_auth_scope = req.auth.scope
    settings.iceberg_rest_namespaces = req.namespaces
    settings.iceberg_rest_exclude_namespaces = req.exclude_namespaces
    settings.iceberg_rest_extra_properties = req.properties
    settings.iceberg_rest_origin = req.origin

    from sync.datasources.iceberg_rest.sync import IcebergRestMetadataSync

    client = CatalogClient(settings)
    ice_sync = IcebergRestMetadataSync(client, settings)
    _scheduler.replace(ice_sync, **_current_schedule(ice_sync))
    logger.info(
        "Iceberg REST connection updated: uri=%s, datasource_id=%s, auth_type=%s",
        req.uri, req.datasource_id, req.auth.type,
    )
    return _connection_updated(ice_sync, "Iceberg REST")


@app.post("/sync/iceberg-rest/test")
def test_iceberg_rest_connection():
    """현재 설정으로 Iceberg REST Catalog 연결을 시험하고 namespace 목록·테이블 수를 돌려준다."""
    from sync.datasources.iceberg_rest.sync import IcebergRestMetadataSync

    client = CatalogClient(settings)
    ice_sync = IcebergRestMetadataSync(client, settings)
    try:
        if not ice_sync.connect():
            logger.warning("Iceberg REST connection test failed: uri=%s", settings.iceberg_rest_uri)
            return {"status": "error", "message": "Failed to connect"}
        tables = ice_sync.discover()
        ns = sorted({t["database"] for t in tables})
        return {
            "status": "ok",
            "message": "Connection successful",
            "namespaces": ns,
            "tables_count": len(tables),
        }
    except Exception as e:
        logger.exception("Iceberg REST connection test raised exception")
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        ice_sync.disconnect()


# ---------------------------------------------------------------------------
# StarRocks connection configuration
# ---------------------------------------------------------------------------

class StarrocksConnectionUpdate(BaseModel):
    # catalog 의 ``catalog_datasources.datasource_id`` 와 매칭. 비우면 type fallback.
    datasource_id: str = "starrocks"
    host: str = "localhost"
    port: int = 9030
    username: str = "root"
    password: str = ""
    databases: list[str] = []
    exclude_databases: list[str] = [
        "information_schema", "_statistics_", "starrocks_monitor",
    ]
    origin: Origin = "PROD"


@app.put("/sync/starrocks/connection")
def update_starrocks_connection(req: StarrocksConnectionUpdate):
    """StarRocks 연결 설정을 런타임 settings 에 반영하고 sync 어댑터를 교체한다."""
    settings.starrocks_datasource_id = req.datasource_id or "starrocks"
    settings.starrocks_host = req.host
    settings.starrocks_port = req.port
    settings.starrocks_username = req.username
    settings.starrocks_password = req.password
    settings.starrocks_databases = req.databases
    settings.starrocks_exclude_databases = req.exclude_databases
    settings.starrocks_origin = req.origin

    from sync.datasources.starrocks.sync import StarrocksMetadataSync

    client = CatalogClient(settings)
    sr_sync = StarrocksMetadataSync(client, settings)
    _scheduler.replace(sr_sync, **_current_schedule(sr_sync))
    logger.info(
        "StarRocks connection updated: host=%s, port=%d, user=%s",
        req.host, req.port, req.username,
    )
    return _connection_updated(sr_sync, "StarRocks")


@app.post("/sync/starrocks/test")
def test_starrocks_connection():
    """현재 설정으로 StarRocks 연결을 시험하고 DB 목록·테이블 수를 돌려준다(예외 시 502)."""
    from sync.datasources.starrocks.sync import StarrocksMetadataSync

    client = CatalogClient(settings)
    sr_sync = StarrocksMetadataSync(client, settings)
    try:
        if not sr_sync.connect():
            logger.warning("StarRocks connection test failed: host=%s", settings.starrocks_host)
            return {"status": "error", "message": "Failed to connect"}
        tables = sr_sync.discover()
        dbs = sorted({t["database"] for t in tables})
        return {
            "status": "ok",
            "message": "Connection successful",
            "databases": dbs,
            "tables_count": len(tables),
        }
    except Exception as e:
        logger.exception("StarRocks connection test raised exception")
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        sr_sync.disconnect()


# ---------------------------------------------------------------------------
# Trino connection configuration
# ---------------------------------------------------------------------------

class TrinoConnectionUpdate(BaseModel):
    # catalog 의 ``catalog_datasources.datasource_id`` 와 매칭. 비우면 type fallback.
    datasource_id: str = "trino"
    host: str = "localhost"
    port: int = 8080
    username: str = "trino"
    password: str = ""
    http_scheme: str = "https"
    catalogs: list[str] = []
    exclude_catalogs: list[str] = ["system", "jmx"]
    exclude_schemas: list[str] = ["information_schema"]
    origin: Origin = "PROD"


@app.put("/sync/trino/connection")
def update_trino_connection(req: TrinoConnectionUpdate):
    """Trino 연결 설정을 런타임 settings 에 반영하고 sync 어댑터를 교체한다."""
    settings.trino_datasource_id = req.datasource_id or "trino"
    settings.trino_host = req.host
    settings.trino_port = req.port
    settings.trino_username = req.username
    settings.trino_password = req.password
    settings.trino_http_scheme = req.http_scheme
    settings.trino_catalogs = req.catalogs
    settings.trino_exclude_catalogs = req.exclude_catalogs
    settings.trino_exclude_schemas = req.exclude_schemas
    settings.trino_origin = req.origin

    from sync.datasources.trino.sync import TrinoMetadataSync

    client = CatalogClient(settings)
    tr_sync = TrinoMetadataSync(client, settings)
    _scheduler.replace(tr_sync, **_current_schedule(tr_sync))
    logger.info(
        "Trino connection updated: host=%s, port=%d, user=%s",
        req.host, req.port, req.username,
    )
    return _connection_updated(tr_sync, "Trino")


@app.post("/sync/trino/test")
def test_trino_connection():
    """현재 설정으로 Trino 연결을 시험하고 테이블 수를 돌려준다(예외 시 502)."""
    from sync.datasources.trino.sync import TrinoMetadataSync

    client = CatalogClient(settings)
    tr_sync = TrinoMetadataSync(client, settings)
    try:
        if not tr_sync.connect():
            logger.warning("Trino connection test failed: host=%s", settings.trino_host)
            return {"status": "error", "message": "Failed to connect"}
        tables = tr_sync.discover()
        return {
            "status": "ok",
            "message": "Connection successful",
            "tables_count": len(tables),
        }
    except Exception as e:
        logger.exception("Trino connection test raised exception")
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        tr_sync.disconnect()


# ---------------------------------------------------------------------------
# Oracle connection configuration
# ---------------------------------------------------------------------------

class OracleConnectionUpdate(BaseModel):
    # catalog 의 ``catalog_datasources.datasource_id`` 와 매칭. 비우면 type fallback.
    datasource_id: str = "oracle"
    host: str = "localhost"
    port: int = 1521
    service_name: str = ""
    sid: str = "ORCL"
    username: str = "system"
    password: str = ""
    schemas: list[str] = []
    origin: Origin = "PROD"


@app.put("/sync/oracle/connection")
def update_oracle_connection(req: OracleConnectionUpdate):
    """Oracle 연결 설정을 런타임 settings 에 반영하고 sync 어댑터를 교체한다."""
    settings.oracle_datasource_id = req.datasource_id or "oracle"
    settings.oracle_host = req.host
    settings.oracle_port = req.port
    settings.oracle_service_name = req.service_name
    settings.oracle_sid = req.sid
    settings.oracle_username = req.username
    settings.oracle_password = req.password
    settings.oracle_schemas = req.schemas
    settings.oracle_origin = req.origin

    from sync.datasources.oracle.sync import OracleMetadataSync

    client = CatalogClient(settings)
    ora_sync = OracleMetadataSync(client, settings)
    _scheduler.replace(ora_sync, **_current_schedule(ora_sync))
    logger.info(
        "Oracle connection updated: host=%s, port=%d, user=%s",
        req.host, req.port, req.username,
    )
    return _connection_updated(ora_sync, "Oracle")


@app.post("/sync/oracle/test")
def test_oracle_connection():
    """현재 설정으로 Oracle 연결을 시험하고 테이블 수를 돌려준다(예외 시 502)."""
    from sync.datasources.oracle.sync import OracleMetadataSync

    client = CatalogClient(settings)
    ora_sync = OracleMetadataSync(client, settings)
    try:
        if not ora_sync.connect():
            logger.warning("Oracle connection test failed: host=%s", settings.oracle_host)
            return {"status": "error", "message": "Failed to connect"}
        tables = ora_sync.discover()
        return {
            "status": "ok",
            "message": "Connection successful",
            "tables_count": len(tables),
        }
    except Exception as e:
        logger.exception("Oracle connection test raised exception")
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        ora_sync.disconnect()


# ---------------------------------------------------------------------------
# MySQL connection configuration
# ---------------------------------------------------------------------------

class MysqlConnectionUpdate(BaseModel):
    # catalog 의 ``catalog_datasources.datasource_id`` 와 매칭. 비우면 type fallback.
    datasource_id: str = "mysql"
    host: str = "localhost"
    port: int = 3306
    username: str = "root"
    password: str = ""
    databases: list[str] = []
    exclude_databases: list[str] = ["information_schema", "mysql", "performance_schema", "sys"]
    origin: Origin = "PROD"


@app.put("/sync/mysql/connection")
def update_mysql_connection(req: MysqlConnectionUpdate):
    """MySQL/MariaDB 연결 설정을 런타임 settings 에 반영하고 sync 어댑터를 교체한다."""
    settings.mysql_datasource_id = req.datasource_id or "mysql"
    settings.mysql_host = req.host
    settings.mysql_port = req.port
    settings.mysql_username = req.username
    settings.mysql_password = req.password
    settings.mysql_databases = req.databases
    settings.mysql_exclude_databases = req.exclude_databases
    settings.mysql_origin = req.origin

    from sync.datasources.mysql.sync import MysqlMetadataSync

    client = CatalogClient(settings)
    my_sync = MysqlMetadataSync(client, settings)
    _scheduler.replace(my_sync, **_current_schedule(my_sync))
    logger.info(
        "MySQL connection updated: host=%s, port=%d, user=%s",
        req.host, req.port, req.username,
    )
    return _connection_updated(my_sync, "MySQL")


@app.post("/sync/mysql/test")
def test_mysql_connection():
    """현재 설정으로 MySQL/MariaDB 연결을 시험하고 DB 목록·테이블 수를 돌려준다(예외 시 502)."""
    from sync.datasources.mysql.sync import MysqlMetadataSync

    client = CatalogClient(settings)
    my_sync = MysqlMetadataSync(client, settings)
    try:
        if not my_sync.connect():
            logger.warning("MySQL connection test failed: host=%s", settings.mysql_host)
            return {"status": "error", "message": "Failed to connect"}
        tables = my_sync.discover()
        dbs = sorted({t["database"] for t in tables})
        return {
            "status": "ok",
            "message": "Connection successful",
            "databases": dbs,
            "tables_count": len(tables),
        }
    except Exception as e:
        logger.exception("MySQL connection test raised exception")
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        my_sync.disconnect()


# ---------------------------------------------------------------------------
# PostgreSQL connection configuration
# ---------------------------------------------------------------------------

class PostgresqlConnectionUpdate(BaseModel):
    # catalog 의 ``catalog_datasources.datasource_id`` 와 매칭. 같은 type 의 행이 여러
    # 개 있을 때 어떤 것을 sync 대상으로 삼을지 명시. 비우면 type 매칭 fallback.
    datasource_id: str = "postgresql"
    host: str = "localhost"
    port: int = 5432
    database: str = ""
    username: str = "postgres"
    password: str = ""
    databases: list[str] = []
    exclude_databases: list[str] = ["template0", "template1", "postgres"]
    schemas: list[str] = []
    exclude_schemas: list[str] = ["pg_catalog", "information_schema", "pg_toast"]
    origin: Origin = "PROD"


@app.put("/sync/postgresql/connection")
def update_postgresql_connection(req: PostgresqlConnectionUpdate):
    """PostgreSQL 연결 설정을 런타임 settings 에 반영하고 sync 어댑터를 교체한다."""
    settings.postgresql_datasource_id = req.datasource_id or "postgresql"
    settings.postgresql_host = req.host
    settings.postgresql_port = req.port
    settings.postgresql_database = req.database
    settings.postgresql_username = req.username
    settings.postgresql_password = req.password
    settings.postgresql_databases = req.databases
    settings.postgresql_exclude_databases = req.exclude_databases
    settings.postgresql_schemas = req.schemas
    settings.postgresql_exclude_schemas = req.exclude_schemas
    settings.postgresql_origin = req.origin

    from sync.datasources.postgresql.sync import PostgresqlMetadataSync

    client = CatalogClient(settings)
    pg_sync = PostgresqlMetadataSync(client, settings)
    _scheduler.replace(pg_sync, **_current_schedule(pg_sync))
    logger.info(
        "PostgreSQL connection updated: datasource_id=%s, host=%s, port=%d, user=%s",
        settings.postgresql_datasource_id, req.host, req.port, req.username,
    )
    return _connection_updated(pg_sync, "PostgreSQL")


@app.post("/sync/postgresql/test")
def test_postgresql_connection():
    """현재 설정으로 PostgreSQL 연결을 시험하고 DB 목록·테이블 수를 돌려준다(예외 시 502)."""
    from sync.datasources.postgresql.sync import PostgresqlMetadataSync

    client = CatalogClient(settings)
    pg_sync = PostgresqlMetadataSync(client, settings)
    try:
        if not pg_sync.connect():
            logger.warning("PostgreSQL connection test failed: host=%s", settings.postgresql_host)
            return {"status": "error", "message": "Failed to connect"}
        tables = pg_sync.discover()
        dbs = sorted({t["database"] for t in tables})
        return {
            "status": "ok",
            "message": "Connection successful",
            "databases": dbs,
            "tables_count": len(tables),
        }
    except Exception as e:
        logger.exception("PostgreSQL connection test raised exception")
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        pg_sync.disconnect()


# ---------------------------------------------------------------------------
# Hive Query History Collection
# ---------------------------------------------------------------------------

# 수집 이벤트 입력 오류(필수 필드 누락·타입 불일치·컬럼 길이 초과)는 hook 쪽 문제이므로 4xx 로
# 돌려준다 — 500 은 서버 장애로 오인돼 재시도·알람을 부른다. pydantic ValidationError 는 ValueError.
_BAD_EVENT_ERRORS = (ValueError, TypeError, DataError)


def _bad_event(e: Exception) -> HTTPException:
    """잘못된 수집 이벤트 예외를 422 HTTPException 으로 변환(메시지는 300자로 자름)."""
    logger.warning("Rejected invalid query event: %s", str(e)[:300])
    return HTTPException(status_code=422, detail=f"Invalid query event: {str(e)[:300]}")


@app.post("/collector/hive/query")
def collect_hive_query(event: HiveQueryEvent):
    """Hive QueryAuditHook 의 쿼리 감사 이벤트를 받아 즉시 저장하고, 성공 쿼리는 lineage 를 파싱한다.

    입력 오류는 422, 저장 실패는 500. lineage 파싱 실패는 저장 결과에 영향을 주지 않는다.
    """
    try:
        record = save_query_event(event)
        lineage_count = 0

        # Parse lineage for successful queries that have SQL text
        if event.status == "SUCCESS" and event.query:
            try:
                from sync.datasources.hive.lineage_service import process_query_lineage

                lineage_records = process_query_lineage(
                    query_hist_id=record.id,
                    query_id=event.queryId,
                    sql=event.query,
                    hook_inputs=event.inputs,
                    hook_outputs=event.outputs,
                    output_columns=event.outputColumns,
                )
                lineage_count = len(lineage_records)
            except Exception as e:
                # Lineage failure should not block query history collection
                logger.warning("Lineage parsing failed for query %s: %s", event.queryId, e)

        # 관계 분석은 별도 잡(analyzer)이 query_history 를 파싱해 처리한다 — collector 는 저장만.
        return {
            "status": "ok",
            "id": record.id,
            "queryId": record.query_id,
            "lineageCount": lineage_count,
        }
    except _BAD_EVENT_ERRORS as e:
        raise _bad_event(e)
    except Exception as e:
        logger.exception("Failed to save Hive query event")
        raise HTTPException(status_code=500, detail=f"Failed to save query event: {e}")


# ---------------------------------------------------------------------------
# Impala Query Collection (from Java Agent)
# ---------------------------------------------------------------------------

@app.post("/collector/impala/query")
def collect_impala_query(event: dict):
    """Impala Java Agent 의 쿼리 이벤트를 받아 즉시 저장하고, SQL 이 있으면 lineage 를 파싱한다."""
    from sync.datasources.impala.query_history import ImpalaQueryEvent, save_impala_query_event

    try:
        parsed_event = ImpalaQueryEvent(**event)
        record = save_impala_query_event(parsed_event)
        logger.debug("Impala 쿼리 이벤트 저장: id=%s query_id=%s", record.id, record.query_id)
        lineage_count = 0

        # Parse lineage if query text is available
        if record.statement:
            try:
                from sync.datasources.impala.lineage_service import process_impala_query_lineage
                lineage_count = process_impala_query_lineage(record)
            except Exception as e:
                logger.warning("Impala lineage parsing failed for query %s: %s", record.query_id, e)

        # 관계 분석은 별도 잡(analyzer)이 처리 — collector 는 저장만.
        return {
            "status": "ok",
            "id": record.id,
            "queryId": record.query_id,
            "lineageCount": lineage_count,
        }
    except _BAD_EVENT_ERRORS as e:
        raise _bad_event(e)
    except Exception as e:
        logger.exception("Failed to save Impala query event")
        raise HTTPException(status_code=500, detail=f"Failed to save query event: {e}")


# ---------------------------------------------------------------------------
# Trino Query Collection (from EventListener plugin)
# ---------------------------------------------------------------------------

@app.post("/collector/trino/query")
def collect_trino_query(event: dict):
    """Trino EventListener 의 쿼리 이벤트를 저장하고, FINISHED 쿼리는 네이티브 I/O 메타로 lineage 를 저장한다."""
    from sync.datasources.trino.query_history import save_trino_query_event, save_trino_lineage

    try:
        record = save_trino_query_event(event)
        logger.debug("Trino 쿼리 이벤트 저장: id=%s query_id=%s state=%s",
                     record.id, record.query_id, record.query_state)
        lineage_count = 0

        # Trino provides native input/output metadata — no SQL parsing needed
        if record.query_state == "FINISHED":
            try:
                lineage_count = save_trino_lineage(record)
            except Exception as e:
                logger.warning("Trino lineage failed for query %s: %s", record.query_id, e)

        # 관계 분석은 별도 잡(analyzer)이 처리 — collector 는 저장만.
        return {
            "status": "ok",
            "id": record.id,
            "queryId": record.query_id,
            "lineageCount": lineage_count,
        }
    except _BAD_EVENT_ERRORS as e:
        raise _bad_event(e)
    except Exception as e:
        logger.exception("Failed to save Trino query event")
        raise HTTPException(status_code=500, detail=f"Failed to save query event: {e}")


# ---------------------------------------------------------------------------
# StarRocks Query Collection (from AuditPlugin)
# ---------------------------------------------------------------------------

@app.post("/collector/starrocks/query")
def collect_starrocks_query(event: dict):
    """StarRocks AuditPlugin 의 쿼리 이벤트를 저장한다(lineage 는 처리하지 않음)."""
    from sync.datasources.starrocks.query_history import save_starrocks_query_event

    try:
        record = save_starrocks_query_event(event)
        logger.debug("StarRocks 쿼리 이벤트 저장: id=%s query_id=%s", record.id, record.query_id)
        # 관계 분석은 별도 잡(analyzer)이 처리 — collector 는 저장만.
        return {
            "status": "ok",
            "id": record.id,
            "queryId": record.query_id,
        }
    except _BAD_EVENT_ERRORS as e:
        raise _bad_event(e)
    except Exception as e:
        logger.exception("Failed to save StarRocks query event")
        raise HTTPException(status_code=500, detail=f"Failed to save query event: {e}")


# ---------------------------------------------------------------------------
# Column relationship recompute (수집된 모든 query history 재분석)
# ---------------------------------------------------------------------------

@app.post("/collector/relationships/recompute")
def recompute_relationships(reset: bool = True):
    """관계 분석 파이프라인을 즉시 1회 실행한다 — analyze(관측치) → rollup(집계).

    평소에는 analyze/rollup 잡이 CronJob 으로 주기 실행되며, 이 엔드포인트는 즉시 재구축
    트리거(UI '전체 재계산')다. rollup 이 관측치 전체를 authoritative 재집계하므로 reset 은
    무의미(항상 재구축)하다.
    """
    from argus_relationship_analyzer import AnalyzerSettings, run_analyze, run_rollup
    # 같은 프로세스 내 중복 실행 방지 — 실행 중이면 기다리지 않고 409.
    if not _recompute_lock.acquire(blocking=False):
        logger.warning("관계 재계산이 이미 실행 중이라 요청 거절(409)")
        raise HTTPException(status_code=409, detail="Relationship recompute already running")
    try:
        logger.info("관계 재계산 시작(analyze → rollup)")
        started = time.monotonic()
        a_settings = AnalyzerSettings(database_url=settings.database_url)
        analyzed = run_analyze(a_settings)
        rolled = run_rollup(a_settings)
        logger.info("관계 재계산 완료: elapsed=%.1fs", time.monotonic() - started)
        return {"analyze": analyzed, "rollup": rolled}
    except Exception as e:
        logger.exception("Relationship recompute failed")
        raise HTTPException(status_code=500, detail=f"Recompute failed: {e}")
    finally:
        _recompute_lock.release()


# ---------------------------------------------------------------------------
# Impala Query Profile Analysis
# ---------------------------------------------------------------------------

class ProfileAnalyzeRequest(BaseModel):
    """직접 제출하는 Impala 런타임 프로파일 텍스트."""

    profile_text: str


@app.get("/collector/impala/queries/{query_id}/profile")
def get_impala_query_profile(query_id: str):
    """Impala 쿼리의 원본 런타임 프로파일 텍스트. Impala 미설정 503, 프로파일 없음 404."""
    fetcher = _create_profile_fetcher()
    if not fetcher:
        logger.warning("Impala 미설정 상태에서 프로파일 조회 요청(503): query_id=%s", query_id)
        raise HTTPException(status_code=503, detail="Impala datasource is not configured")

    coordinator = _lookup_coordinator(query_id)
    logger.debug("Impala 프로파일 조회: query_id=%s coordinator=%s", query_id, coordinator)
    profile_text = fetcher.fetch_profile(query_id, coordinator_host=coordinator)
    if not profile_text:
        logger.warning("Impala 프로파일을 찾지 못함(404): query_id=%s", query_id)
        raise HTTPException(status_code=404, detail=f"Profile not found for query {query_id}")

    return {"query_id": query_id, "profile": profile_text}


@app.post("/collector/impala/queries/{query_id}/analyze")
def analyze_impala_query(query_id: str):
    """Impala 쿼리의 프로파일을 가져와 병목 탐지를 수행한다. Impala 미설정 503, 프로파일 없음 404."""
    fetcher = _create_profile_fetcher()
    if not fetcher:
        logger.warning("Impala 미설정 상태에서 프로파일 분석 요청(503): query_id=%s", query_id)
        raise HTTPException(status_code=503, detail="Impala datasource is not configured")

    coordinator = _lookup_coordinator(query_id)
    logger.debug("Impala 프로파일 분석: query_id=%s coordinator=%s", query_id, coordinator)
    profile_text = fetcher.fetch_profile(query_id, coordinator_host=coordinator)
    if not profile_text:
        logger.warning("Impala 프로파일을 찾지 못함(404): query_id=%s", query_id)
        raise HTTPException(status_code=404, detail=f"Profile not found for query {query_id}")

    return _analyze_profile_text(query_id, profile_text)


@app.post("/collector/impala/profile/analyze")
def analyze_impala_profile_text(req: ProfileAnalyzeRequest):
    """직접 제출한 Impala 프로파일 텍스트를 분석한다. 빈 텍스트면 400."""
    if not req.profile_text.strip():
        logger.warning("빈 프로파일 텍스트 분석 요청 거절(400)")
        raise HTTPException(status_code=400, detail="profile_text is empty")
    return _analyze_profile_text("user-submitted", req.profile_text)


def _create_profile_fetcher():
    """현재 settings 기반으로 ``ImpalaProfileFetcher`` 생성. Impala 가 꺼져 있으면 ``None``."""
    if not settings.impala_enabled:
        return None

    from sync.datasources.impala.profile_fetcher import ImpalaProfileFetcher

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
    """쿼리 이력 테이블에서 해당 쿼리가 실행된 coordinator 호스트를 조회한다.

    프로파일 fetcher 는 쿼리를 처리한 coordinator 노드에 직접 접근해야 하므로 필요.
    """
    from sync.core.database import get_session
    from sync.datasources.impala.models import ImpalaQueryHistory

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
    from sync.datasources.impala.bottleneck_detector import BottleneckDetector
    from sync.datasources.impala.profile_parser import ImpalaProfileParser

    parser = ImpalaProfileParser()
    profile = parser.parse(profile_text)

    if not profile.query_id:
        profile.query_id = query_id

    detector = BottleneckDetector()
    report = detector.analyze(profile)
    logger.debug("Impala 프로파일 분석 완료: query_id=%s profile_len=%d", query_id, len(profile_text))

    return report.to_dict()
