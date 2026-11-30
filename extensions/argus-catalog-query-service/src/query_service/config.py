# SPDX-License-Identifier: Apache-2.0
"""서비스 설정 — DB 연결, 수집 저장 옵션, 배치 주기.

DB 환경변수(``ARGUS_DB_*``)는 argus-relationship-analyzer 의 ``AnalyzerSettings`` 와
동일하게 맞춘다 — 두 컴포넌트가 같은 카탈로그 DB 를 공유하기 때문이다.
``database_url`` 을 직접 주입하면(테스트 등) 그것이 우선한다.
"""

from __future__ import annotations

import os
from urllib.parse import quote


def _bool(value, default: bool = False) -> bool:
    """환경변수 문자열을 bool 로 — "1/true/yes/on"(대소문자 무시)만 True, 미설정이면 default."""
    if value is None:
        return default
    return str(value).lower() in ("1", "true", "yes", "on")


def _int(value, default: int) -> int:
    """환경변수 문자열을 int 로 — 미설정·숫자 아님이면 default."""
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


class ServiceSettings:
    """query-service 전역 설정 (환경변수 기반, database_url 직접 주입 가능)."""

    def __init__(self, database_url: str | None = None) -> None:
        self._url = database_url

        # DB — analyzer 와 동일 env 네이밍(같은 카탈로그 DB 공유)
        self.db_type: str = os.environ.get("ARGUS_DB_TYPE", "postgresql")
        self.db_host: str = os.environ.get("ARGUS_DB_HOST", "localhost")
        _default_port = "3306" if self.db_type in ("mariadb", "mysql") else "5432"
        self.db_port: str = os.environ.get("ARGUS_DB_PORT", _default_port)
        self.db_name: str = os.environ.get("ARGUS_DB_NAME", "argus_catalog")
        self.db_username: str = os.environ.get("ARGUS_DB_USER", "argus")
        self.db_password: str = os.environ.get("ARGUS_DB_PASSWORD", "argus")
        self.db_pool_size: int = _int(os.environ.get("ARGUS_DB_POOL_SIZE"), 5)
        self.db_pool_max_overflow: int = _int(os.environ.get("ARGUS_DB_POOL_MAX_OVERFLOW"), 10)
        self.db_pool_recycle: int = _int(os.environ.get("ARGUS_DB_POOL_RECYCLE"), 3600)
        self.db_echo: bool = _bool(os.environ.get("ARGUS_DB_ECHO"), False)

        # HTTP 서버
        self.host: str = os.environ.get("ARGUS_QS_HOST", "0.0.0.0")
        self.port: int = _int(os.environ.get("ARGUS_QS_PORT"), 4620)

        # 인증 — 비어 있으면 해당 범위는 무인증(기존 동작 유지, 기동 시 경고).
        #  · collector_token: 수집 hook 이 ``X-Argus-Collector-Token`` 헤더로 보내는 공유 토큰
        #    (POST /collector/{hive,impala,trino,starrocks}/query)
        #  · api_token: 그 외 관리 엔드포인트(/batch/run, Impala 프로파일 조회·분석)의 ``X-API-Token``
        self.collector_token: str = os.environ.get("ARGUS_QS_COLLECTOR_TOKEN", "")
        self.api_token: str = os.environ.get("ARGUS_QS_API_TOKEN", "")

        # 수집 저장 옵션 — 끄면 수집 이벤트를 저장하지 않는다(배치 입력도 사라짐).
        self.store_query_history: bool = _bool(
            os.environ.get("ARGUS_QS_STORE_QUERY_HISTORY"), True
        )

        # 내장 배치 스케줄러 주기 (분). 0 이면 스케줄러 비활성(수동 /batch/run 만).
        self.batch_interval_minutes: int = _int(
            os.environ.get("ARGUS_QS_BATCH_INTERVAL_MINUTES"), 10
        )
        self.batch_enabled: bool = _bool(os.environ.get("ARGUS_QS_BATCH_ENABLED"), True)
        # lineage 배치: 수집 후 이 시간(초)이 지난 행만 처리(커밋 순서 역전 대비). 0 이면 즉시.
        self.lineage_ingest_grace_sec: int = _int(
            os.environ.get("ARGUS_QS_LINEAGE_INGEST_GRACE_SEC"), 120
        )
        # lineage 배치: Hive RUNNING 행에서 워터마크를 멈추는 최대 시간(초). 초과한 RUNNING 행은
        # 종료 이벤트 유실로 보고 건너뛴다(기본 24h).
        self.lineage_running_grace_sec: int = _int(
            os.environ.get("ARGUS_QS_LINEAGE_RUNNING_GRACE_SEC"), 86400
        )

        # Impala Cloudera Manager 폴러 (선택적 pull 수집 — push Java Agent 와 병행 가능)
        self.impala_cm_enabled: bool = _bool(os.environ.get("ARGUS_QS_IMPALA_CM_ENABLED"), False)
        self.impala_cm_host: str = os.environ.get("ARGUS_QS_IMPALA_CM_HOST", "localhost")
        self.impala_cm_port: int = _int(os.environ.get("ARGUS_QS_IMPALA_CM_PORT"), 7180)
        self.impala_cm_username: str = os.environ.get("ARGUS_QS_IMPALA_CM_USERNAME", "admin")
        self.impala_cm_password: str = os.environ.get("ARGUS_QS_IMPALA_CM_PASSWORD", "admin")
        self.impala_cm_cluster_name: str = os.environ.get("ARGUS_QS_IMPALA_CM_CLUSTER", "cluster")
        self.impala_cm_service_name: str = os.environ.get("ARGUS_QS_IMPALA_CM_SERVICE", "impala")
        self.impala_cm_api_version: int = _int(os.environ.get("ARGUS_QS_IMPALA_CM_API_VERSION"), 19)
        self.impala_cm_tls_enabled: bool = _bool(os.environ.get("ARGUS_QS_IMPALA_CM_TLS"), False)
        self.impala_cm_tls_verify: bool = _bool(os.environ.get("ARGUS_QS_IMPALA_CM_TLS_VERIFY"), True)
        self.impala_cm_datasource_id: str = os.environ.get("ARGUS_QS_IMPALA_CM_DATASOURCE_ID", "")
        self.impala_cm_interval_minutes: int = _int(
            os.environ.get("ARGUS_QS_IMPALA_CM_INTERVAL_MINUTES"), 5
        )

        # Impala 런타임 프로파일/병목 분석 (profile 엔드포인트용)
        self.impala_daemon_http_port: int = _int(
            os.environ.get("ARGUS_QS_IMPALA_DAEMON_HTTP_PORT"), 25000
        )
        self.impala_daemon_tls_enabled: bool = _bool(
            os.environ.get("ARGUS_QS_IMPALA_DAEMON_TLS"), False
        )
        self.impala_profile_fetch_timeout: int = _int(
            os.environ.get("ARGUS_QS_IMPALA_PROFILE_FETCH_TIMEOUT"), 30
        )

    @property
    def database_url(self) -> str:
        """SQLAlchemy 연결 URL — 주입된 URL 우선, 아니면 db_type 별로 조립(사용자·비밀번호는 URL 인코딩).

        postgresql/mariadb/mysql 외의 db_type 은 ``db_name`` 을 sqlite 파일 경로로 쓴다.
        비밀번호가 들어 있으므로 로그에 그대로 남기지 않는다.
        """
        if self._url:
            return self._url
        user = quote(str(self.db_username), safe="")
        pwd = quote(str(self.db_password), safe="")
        if self.db_type == "postgresql":
            return f"postgresql+psycopg2://{user}:{pwd}@{self.db_host}:{self.db_port}/{self.db_name}"
        if self.db_type in ("mariadb", "mysql"):
            return f"mysql+pymysql://{user}:{pwd}@{self.db_host}:{self.db_port}/{self.db_name}"
        return f"sqlite:///{self.db_name}"


settings = ServiceSettings()
