# SPDX-License-Identifier: Apache-2.0
"""애플리케이션 설정.

설정 디렉터리(env ``ARGUS_CATALOG_METADATA_SYNC_CONFIG_DIR``, 기본
``/etc/argus-catalog-metadata-sync``)의 두 파일을 모듈 import 시점에 읽는다.

1. config.properties — Java 스타일 key=value 변수 정의
2. config.yml — Spring Boot 스타일 ``${variable:default}`` 자리표시자를 쓰는 본 설정

전역 ``settings`` 싱글톤을 노출하며, ``init_settings()`` 로 다른 경로에서 다시 읽을 수 있다.
"""

import copy
import os
from pathlib import Path
from urllib.parse import quote

from sync.core.config_loader import load_config

_CONFIG_DIR = Path(
    os.environ.get("ARGUS_CATALOG_METADATA_SYNC_CONFIG_DIR", "/etc/argus-catalog-metadata-sync")
)
_yaml_path: Path = _CONFIG_DIR / "config.yml"
_properties_path: Path = _CONFIG_DIR / "config.properties"
_raw: dict = load_config(config_dir=_CONFIG_DIR)


def _get(section: str, key: str, default=None):
    """``_raw[section][key]`` 조회(없으면 default)."""
    return _raw.get(section, {}).get(key, default)


def _get_nested(section: str, subsection: str, key: str, default=None):
    return _raw.get(section, {}).get(subsection, {}).get(key, default)


def _get_deep(section: str, sub1: str, sub2: str, key: str, default=None):
    return _raw.get(section, {}).get(sub1, {}).get(sub2, {}).get(key, default)


def _to_bool(value) -> bool:
    """bool 변환 — 문자열은 ``true``/``1``/``yes``(대소문자 무시)만 True."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() in ("true", "1", "yes")
    return bool(value)


def _to_int(value, default: int) -> int:
    """정수 변환. 빈 문자열/미해결 placeholder 등 변환 실패 시 default 로 안전하게 폴백."""
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def snapshot_settings(source):
    """어댑터 생성 시점의 설정 스냅샷(깊은 복사).

    API 의 ``update_*_connection`` 은 전역 ``settings`` 를 제자리에서 바꾼 뒤 새 어댑터를
    만들어 교체한다. 어댑터가 전역 객체를 그대로 들고 있으면, 교체 전부터 **실행 중인**
    sync 가 도중에 바뀐 값(호스트·DB 목록·origin 등)을 섞어 읽는다. 생성 시점 값으로 고정해
    실행 하나가 일관된 설정을 보게 한다. 복사할 수 없는 객체(테스트 더블 등)는 원본을 쓴다.
    """
    for fn in (copy.deepcopy, copy.copy):
        try:
            return fn(source)
        except Exception:
            continue
    return source


class Settings:
    """config.yml + config.properties 에서 읽은 전역 애플리케이션 설정.

    비밀번호·토큰 류 필드가 있으므로 객체를 통째로 로그에 남기지 않는다.
    """

    def __init__(self) -> None:
        self.app_name: str = _get("app", "name", "argus-catalog-metadata-sync")
        self.app_version: str = _get("app", "version", "0.1.0")
        self.debug: bool = _to_bool(_get("app", "debug", False))

        self.host: str = _get("server", "host", "0.0.0.0")
        self.port: int = _to_int(_get("server", "port", 4610), 4610)

        self.log_level: str = _get("logging", "level", "INFO")
        self.log_dir: Path = Path(_get("logging", "dir", "logs"))
        self.log_filename: str = _get("logging", "filename", "argus-catalog-metadata-sync.log")
        self.log_rolling_type: str = _get_nested("logging", "rolling", "type", "daily")
        self.log_rolling_backup_count: int = int(
            _get_nested("logging", "rolling", "backup_count", 30)
        )

        self.config_dir: Path = _CONFIG_DIR
        self.config_yaml_path: Path = _yaml_path
        self.config_properties_path: Path = _properties_path

        self.cors_origins: list[str] = _get("cors", "origins", ["*"])

        # API 보안 — sync_api_token 이 설정되면 /health·API 문서를 제외한 모든 엔드포인트에
        # X-API-Token(또는 Authorization: Bearer) 을 강제한다. env ARGUS_METADATA_SYNC_API_TOKEN
        # 우선. 미설정(빈 문자열)이면 무인증(기존 동작 유지)이며 기동 시 경고 로그를 남긴다.
        self.sync_api_token: str = (
            os.environ.get("ARGUS_METADATA_SYNC_API_TOKEN") or _get("server", "api_token", "")
            or ""
        )
        # 수집 작업(/v2/jobs) 동시 실행 워커 수 — 데이터 소스당 1개, 전체 이 수만큼.
        self.job_workers: int = int(_get("server", "job_workers", 4) or 4)
        # 외부 수집 훅 적재 경로(/collector/*/query)까지 토큰을 요구할지. 훅들이 헤더를
        # 보내지 못하는 배포가 있어 기본 false(토큰 설정 시에도 적재 경로만 예외).
        self.api_token_protect_ingest: bool = _to_bool(
            _get("server", "api_token_protect_ingest", False)
        )
        # 수집 hook 공유 토큰 — 설정 시 POST /collector/{platform}/query 는 이 토큰
        # (X-Argus-Collector-Token)만 검사한다. hook 4종 모두 헤더 전송을 지원한다.
        # 미설정이면 적재 경로는 api_token_protect_ingest 규칙을 따른다. env ARGUS_METADATA_SYNC_COLLECTOR_TOKEN 우선.
        self.collector_token: str = (
            os.environ.get("ARGUS_METADATA_SYNC_COLLECTOR_TOKEN") or _get("server", "collector_token", "")
            or ""
        )

        # Database
        self.db_type: str = _get("database", "type", "postgresql")
        self.db_host: str = _get("database", "host", "localhost")
        self.db_port: int = _to_int(_get("database", "port", 5432), 5432)
        self.db_name: str = _get("database", "name", "argus_catalog")
        self.db_username: str = _get("database", "username", "argus")
        self.db_password: str = _get("database", "password", "argus")
        self.db_pool_size: int = int(_get_nested("database", "pool", "size", 5))
        self.db_pool_max_overflow: int = int(_get_nested("database", "pool", "max_overflow", 10))
        self.db_pool_recycle: int = int(_get_nested("database", "pool", "recycle", 3600))
        self.db_echo: bool = _to_bool(_get("database", "echo", False))

        # Catalog Server
        self.catalog_base_url: str = _get("catalog", "base_url",
                                          "http://localhost:4600/api/v1/catalog")
        self.catalog_timeout: int = int(_get("catalog", "timeout", 30))
        # 카탈로그 API 키(권장, TODO-056) — 설정 > API 키에서 발급(범위 catalog:write, 역할 관리자). env ARGUS_CATALOG_API_KEY 우선.
        # 있으면 아래 토큰·자격증명은 쓰지 않는다.
        self.catalog_api_key: str = (
            os.environ.get("ARGUS_CATALOG_API_KEY") or _get("catalog", "api_key", "") or ""
        )
        # 카탈로그 서버 푸시용 Bearer 토큰 (env ARGUS_CATALOG_TOKEN 이 우선). 정적 토큰은
        # 만료되므로, 아래 자격증명이 있으면 로그인+자동 refresh 를 우선 사용한다.
        self.catalog_token: str = _get("catalog", "token", "")
        # 카탈로그 자동 인증 자격증명 — 있으면 /auth/login + /auth/refresh 로 토큰을 자동 갱신.
        # env ARGUS_CATALOG_USERNAME/PASSWORD 우선. 기본값 없음 — 예전의 암묵적 admin/admin
        # 기본값은 제거했다(명시적으로 설정해야 하며, admin/admin 을 명시하면 경고 로그).
        self.catalog_username: str = (
            os.environ.get("ARGUS_CATALOG_USERNAME") or _get("catalog", "username", "") or ""
        )
        self.catalog_password: str = (
            os.environ.get("ARGUS_CATALOG_PASSWORD") or _get("catalog", "password", "") or ""
        )

        # Hive Datasource
        hive_raw = _raw.get("datasources", {}).get("hive", {})
        self.hive_enabled: bool = _to_bool(hive_raw.get("enabled", True))
        # catalog 의 어떤 datasource 행과 매칭할지. 기본 "hive" 는 type fallback 대상.
        self.hive_datasource_id: str = hive_raw.get("datasource_id", "hive")
        self.hive_metastore_host: str = hive_raw.get("metastore_host", "localhost")
        self.hive_metastore_port: int = int(hive_raw.get("metastore_port", 9083))
        krb = hive_raw.get("kerberos", {})
        self.hive_kerberos_enabled: bool = _to_bool(krb.get("enabled", False))
        self.hive_kerberos_principal: str = krb.get("principal", "")
        self.hive_kerberos_keytab: str = krb.get("keytab", "")
        self.hive_databases: list[str] = hive_raw.get("databases", [])
        self.hive_exclude_databases: list[str] = hive_raw.get(
            "exclude_databases", ["sys", "information_schema"]
        )
        sched = hive_raw.get("schedule", {})
        self.hive_schedule_interval_minutes: int = int(sched.get("interval_minutes", 60))
        self.hive_schedule_enabled: bool = _to_bool(sched.get("enabled", True))
        self.hive_origin: str = hive_raw.get("origin", "PROD")
        self.hive_sync_mode: str = hive_raw.get("sync_mode", "thrift")  # "thrift" or "sql"

        # SQL mode: Hive Metastore backend RDBMS connection
        hive_db = hive_raw.get("metastore_db", {})
        self.hive_metastore_db_type: str = hive_db.get("type", "mysql")
        self.hive_metastore_db_host: str = hive_db.get("host", "localhost")
        self.hive_metastore_db_port: int = int(hive_db.get("port", 3306))
        self.hive_metastore_db_name: str = hive_db.get("name", "hive")
        self.hive_metastore_db_username: str = hive_db.get("username", "hive")
        self.hive_metastore_db_password: str = hive_db.get("password", "hive")
        # HMS 3.x 다중 카탈로그(DBS.CTLG_NAME) 중 동기화할 카탈로그. HMS 2.x 에서는 무시된다.
        self.hive_metastore_catalog: str = hive_db.get("catalog", "hive") or "hive"

        # Kudu Datasource
        kudu_raw = _raw.get("datasources", {}).get("kudu", {})
        self.kudu_enabled: bool = _to_bool(kudu_raw.get("enabled", False))
        # catalog 의 어떤 datasource 행과 매칭할지. 기본 "kudu" 는 type fallback 대상.
        self.kudu_datasource_id: str = kudu_raw.get("datasource_id", "kudu")
        self.kudu_master_addresses: str = kudu_raw.get("master_addresses", "localhost:7051")
        self.kudu_table_filter: str = kudu_raw.get("table_filter", "")
        self.kudu_default_database: str = kudu_raw.get("default_database", "default")
        self.kudu_parse_impala_naming: bool = _to_bool(
            kudu_raw.get("parse_impala_naming", True)
        )
        # Kerberos authentication
        krb = kudu_raw.get("kerberos", {})
        self.kudu_kerberos_enabled: bool = _to_bool(krb.get("enabled", False))
        self.kudu_kerberos_principal: str = krb.get("principal", "")
        self.kudu_kerberos_keytab: str = krb.get("keytab", "")
        self.kudu_sasl_protocol_name: str = krb.get("sasl_protocol_name", "kudu")
        # TLS / Encryption
        tls = kudu_raw.get("tls", {})
        self.kudu_require_authentication: bool = _to_bool(tls.get("require_authentication", False))
        self.kudu_encryption_policy: str = tls.get("encryption_policy", "optional")
        self.kudu_trusted_certificates: list[str] = tls.get("trusted_certificates", [])

        self.kudu_origin: str = kudu_raw.get("origin", "PROD")
        kudu_sched = kudu_raw.get("schedule", {})
        self.kudu_schedule_interval_minutes: int = int(
            kudu_sched.get("interval_minutes", 60)
        )
        self.kudu_schedule_enabled: bool = _to_bool(kudu_sched.get("enabled", True))

        # Greenplum Datasource
        gp_raw = _raw.get("datasources", {}).get("greenplum", {})
        self.greenplum_enabled: bool = _to_bool(gp_raw.get("enabled", False))
        # catalog 의 어떤 datasource 행과 매칭할지. 기본 "greenplum" 은 type fallback 대상.
        self.greenplum_datasource_id: str = gp_raw.get("datasource_id", "greenplum")
        self.greenplum_host: str = gp_raw.get("host", "localhost")
        self.greenplum_port: int = int(gp_raw.get("port", 5432))
        self.greenplum_database: str = gp_raw.get("database", "")
        self.greenplum_username: str = gp_raw.get("username", "gpadmin")
        self.greenplum_password: str = gp_raw.get("password", "")
        self.greenplum_databases: list[str] = gp_raw.get("databases", [])
        self.greenplum_exclude_databases: list[str] = gp_raw.get(
            "exclude_databases", ["template0", "template1", "postgres"]
        )
        self.greenplum_schemas: list[str] = gp_raw.get("schemas", [])
        self.greenplum_exclude_schemas: list[str] = gp_raw.get(
            "exclude_schemas",
            ["pg_catalog", "information_schema", "gp_toolkit", "pg_toast"],
        )
        self.greenplum_origin: str = gp_raw.get("origin", "PROD")
        gp_sched = gp_raw.get("schedule", {})
        self.greenplum_schedule_interval_minutes: int = int(
            gp_sched.get("interval_minutes", 60)
        )
        self.greenplum_schedule_enabled: bool = _to_bool(
            gp_sched.get("enabled", True)
        )

        # MySQL Datasource
        my_raw = _raw.get("datasources", {}).get("mysql", {})
        self.mysql_enabled: bool = _to_bool(my_raw.get("enabled", False))
        # catalog 의 어떤 datasource 행과 매칭할지. 기본 "mysql" 은 type fallback 대상.
        self.mysql_datasource_id: str = my_raw.get("datasource_id", "mysql")
        self.mysql_host: str = my_raw.get("host", "localhost")
        self.mysql_port: int = int(my_raw.get("port", 3306))
        self.mysql_username: str = my_raw.get("username", "root")
        self.mysql_password: str = my_raw.get("password", "")
        self.mysql_databases: list[str] = my_raw.get("databases", [])
        self.mysql_exclude_databases: list[str] = my_raw.get(
            "exclude_databases",
            ["information_schema", "mysql", "performance_schema", "sys"],
        )
        self.mysql_origin: str = my_raw.get("origin", "PROD")
        my_sched = my_raw.get("schedule", {})
        self.mysql_schedule_interval_minutes: int = int(
            my_sched.get("interval_minutes", 60)
        )
        self.mysql_schedule_enabled: bool = _to_bool(my_sched.get("enabled", True))

        # PostgreSQL Datasource
        pg_raw = _raw.get("datasources", {}).get("postgresql", {})
        self.postgresql_enabled: bool = _to_bool(pg_raw.get("enabled", False))
        # catalog 의 어떤 datasource 행과 매칭할지 결정. 기본값 "postgresql" 은
        # ``get_datasource_by_name`` 의 type fallback 으로 매칭되지만, 같은 type 의
        # 행이 여러 개 등록된 경우 명시적으로 datasource_id 를 지정해야 한다.
        self.postgresql_datasource_id: str = pg_raw.get("datasource_id", "postgresql")
        self.postgresql_host: str = pg_raw.get("host", "localhost")
        self.postgresql_port: int = int(pg_raw.get("port", 5432))
        self.postgresql_database: str = pg_raw.get("database", "")
        self.postgresql_username: str = pg_raw.get("username", "postgres")
        self.postgresql_password: str = pg_raw.get("password", "")
        self.postgresql_databases: list[str] = pg_raw.get("databases", [])
        self.postgresql_exclude_databases: list[str] = pg_raw.get(
            "exclude_databases", ["template0", "template1", "postgres"]
        )
        self.postgresql_schemas: list[str] = pg_raw.get("schemas", [])
        self.postgresql_exclude_schemas: list[str] = pg_raw.get(
            "exclude_schemas", ["pg_catalog", "information_schema", "pg_toast"],
        )
        self.postgresql_origin: str = pg_raw.get("origin", "PROD")
        pg_sched = pg_raw.get("schedule", {})
        self.postgresql_schedule_interval_minutes: int = int(
            pg_sched.get("interval_minutes", 60)
        )
        self.postgresql_schedule_enabled: bool = _to_bool(pg_sched.get("enabled", True))

        # Oracle Datasource
        ora_raw = _raw.get("datasources", {}).get("oracle", {})
        self.oracle_enabled: bool = _to_bool(ora_raw.get("enabled", False))
        # 같은 type 의 datasource 행이 여러 개일 수 있어 settings 의 datasource_id 우선.
        self.oracle_datasource_id: str = ora_raw.get("datasource_id", "oracle")
        self.oracle_host: str = ora_raw.get("host", "localhost")
        self.oracle_port: int = int(ora_raw.get("port", 1521))
        self.oracle_service_name: str = ora_raw.get("service_name", "")
        self.oracle_sid: str = ora_raw.get("sid", "ORCL")
        self.oracle_username: str = ora_raw.get("username", "system")
        self.oracle_password: str = ora_raw.get("password", "")
        self.oracle_schemas: list[str] = ora_raw.get("schemas", [])
        self.oracle_exclude_schemas: list[str] = ora_raw.get(
            "exclude_schemas",
            ["SYS", "SYSTEM", "DBSNMP", "APPQOSSYS", "OUTLN", "XDB",
             "WMSYS", "CTXSYS", "MDSYS", "ORDDATA", "ORDSYS", "OLAPSYS"],
        )
        self.oracle_origin: str = ora_raw.get("origin", "PROD")
        ora_sched = ora_raw.get("schedule", {})
        self.oracle_schedule_interval_minutes: int = int(
            ora_sched.get("interval_minutes", 60)
        )
        self.oracle_schedule_enabled: bool = _to_bool(ora_sched.get("enabled", True))

        # MSSQL Datasource
        ms_raw = _raw.get("datasources", {}).get("mssql", {})
        self.mssql_enabled: bool = _to_bool(ms_raw.get("enabled", False))
        # catalog 의 어떤 datasource 행과 매칭할지. 기본 "mssql" 은 type fallback 대상.
        self.mssql_datasource_id: str = ms_raw.get("datasource_id", "mssql")
        self.mssql_host: str = ms_raw.get("host", "localhost")
        self.mssql_port: int = int(ms_raw.get("port", 1433))
        self.mssql_database: str = ms_raw.get("database", "")
        self.mssql_username: str = ms_raw.get("username", "sa")
        self.mssql_password: str = ms_raw.get("password", "")
        self.mssql_databases: list[str] = ms_raw.get("databases", [])
        self.mssql_exclude_databases: list[str] = ms_raw.get(
            "exclude_databases", ["master", "tempdb", "model", "msdb"],
        )
        self.mssql_schemas: list[str] = ms_raw.get("schemas", [])
        self.mssql_exclude_schemas: list[str] = ms_raw.get("exclude_schemas", [])
        self.mssql_origin: str = ms_raw.get("origin", "PROD")
        ms_sched = ms_raw.get("schedule", {})
        self.mssql_schedule_interval_minutes: int = int(
            ms_sched.get("interval_minutes", 60)
        )
        self.mssql_schedule_enabled: bool = _to_bool(ms_sched.get("enabled", True))

        # Trino Datasource (metadata sync)
        tr_raw = _raw.get("datasources", {}).get("trino", {})
        self.trino_sync_enabled: bool = _to_bool(tr_raw.get("enabled", False))
        # 같은 type 의 datasource 행이 여러 개일 수 있어 settings 의 datasource_id 우선.
        self.trino_datasource_id: str = tr_raw.get("datasource_id", "trino")
        self.trino_host: str = tr_raw.get("host", "localhost")
        self.trino_port: int = int(tr_raw.get("port", 8080))
        self.trino_username: str = tr_raw.get("username", "trino")
        self.trino_password: str = tr_raw.get("password", "")
        self.trino_http_scheme: str = tr_raw.get("http_scheme", "https")
        self.trino_catalogs: list[str] = tr_raw.get("catalogs", [])
        self.trino_exclude_catalogs: list[str] = tr_raw.get(
            "exclude_catalogs", ["system", "jmx"]
        )
        self.trino_exclude_schemas: list[str] = tr_raw.get(
            "exclude_schemas", ["information_schema"]
        )
        self.trino_origin: str = tr_raw.get("origin", "PROD")
        tr_sched = tr_raw.get("schedule", {})
        self.trino_schedule_interval_minutes: int = int(
            tr_sched.get("interval_minutes", 60)
        )
        self.trino_schedule_enabled: bool = _to_bool(tr_sched.get("enabled", True))

        # StarRocks Datasource (metadata sync)
        sr_raw = _raw.get("datasources", {}).get("starrocks", {})
        self.starrocks_sync_enabled: bool = _to_bool(sr_raw.get("enabled", False))
        # catalog 의 어떤 datasource 행과 매칭할지. 기본 "starrocks" 는 type fallback 대상.
        self.starrocks_datasource_id: str = sr_raw.get("datasource_id", "starrocks")
        self.starrocks_host: str = sr_raw.get("host", "localhost")
        self.starrocks_port: int = int(sr_raw.get("port", 9030))
        self.starrocks_username: str = sr_raw.get("username", "root")
        self.starrocks_password: str = sr_raw.get("password", "")
        self.starrocks_databases: list[str] = sr_raw.get("databases", [])
        self.starrocks_exclude_databases: list[str] = sr_raw.get(
            "exclude_databases",
            ["information_schema", "_statistics_", "starrocks_monitor"],
        )
        self.starrocks_origin: str = sr_raw.get("origin", "PROD")
        sr_sched = sr_raw.get("schedule", {})
        self.starrocks_schedule_interval_minutes: int = int(
            sr_sched.get("interval_minutes", 60)
        )
        self.starrocks_schedule_enabled: bool = _to_bool(
            sr_sched.get("enabled", True)
        )

        # Iceberg REST Catalog Datasource (Polaris / Nessie / Lakekeeper / Tabular 등)
        # — REST Catalog 스펙(/v1/namespaces, /v1/tables ...)을 따르는 모든 구현 지원.
        ice_raw = _raw.get("datasources", {}).get("iceberg_rest", {})
        if not ice_raw:
            # config.yml 에서 ``iceberg-rest`` 키를 쓰는 경우도 허용 (YAML 키 표기 유연성)
            ice_raw = _raw.get("datasources", {}).get("iceberg-rest", {})
        self.iceberg_rest_enabled: bool = _to_bool(ice_raw.get("enabled", False))
        # REST Catalog endpoint — 끝에 /v1 가 붙은 형태든 아니든 pyiceberg 가 정규화.
        self.iceberg_rest_uri: str = ice_raw.get("uri", "http://localhost:8181/api/catalog")
        # 카탈로그 한 행에 대응하는 데이터 소스 식별자. catalog_datasources.datasource_id 와 일치해야 함.
        self.iceberg_rest_datasource_id: str = ice_raw.get("datasource_id", "iceberg-rest")
        # 다중 카탈로그(Polaris) 인 경우 사용할 카탈로그 이름. 단일이면 빈 문자열.
        self.iceberg_rest_warehouse: str = ice_raw.get("warehouse", "")
        # 인증: none / oauth2 / bearer (Polaris 는 oauth2)
        auth = ice_raw.get("auth", {})
        self.iceberg_rest_auth_type: str = auth.get("type", "none")
        self.iceberg_rest_auth_token: str = auth.get("token", "")
        self.iceberg_rest_auth_credential: str = auth.get("credential", "")  # "<client_id>:<secret>"
        self.iceberg_rest_auth_scope: str = auth.get("scope", "PRINCIPAL_ROLE:ALL")
        # 필터링
        self.iceberg_rest_namespaces: list[str] = ice_raw.get("namespaces", [])
        self.iceberg_rest_exclude_namespaces: list[str] = ice_raw.get(
            "exclude_namespaces", []
        )
        # 추가 클라이언트 옵션을 통과시키기 위한 사전 (s3.endpoint, s3.access-key-id 등)
        self.iceberg_rest_extra_properties: dict = ice_raw.get("properties", {}) or {}
        self.iceberg_rest_origin: str = ice_raw.get("origin", "PROD")
        ice_sched = ice_raw.get("schedule", {})
        self.iceberg_rest_schedule_interval_minutes: int = int(
            ice_sched.get("interval_minutes", 60)
        )
        self.iceberg_rest_schedule_enabled: bool = _to_bool(ice_sched.get("enabled", True))

        # Impala Datasource (query collection via Cloudera Manager API)
        impala_raw = _raw.get("datasources", {}).get("impala", {})
        self.impala_enabled: bool = _to_bool(impala_raw.get("enabled", False))
        self.impala_datasource_id: str = impala_raw.get("datasource_id", "")
        cm = impala_raw.get("cloudera_manager", {})
        self.impala_cm_host: str = cm.get("host", "localhost")
        self.impala_cm_port: int = int(cm.get("port", 7180))
        self.impala_cm_username: str = cm.get("username", "admin")
        self.impala_cm_password: str = cm.get("password", "admin")
        self.impala_cm_cluster_name: str = cm.get("cluster_name", "cluster")
        self.impala_cm_service_name: str = cm.get("service_name", "impala")
        self.impala_cm_api_version: int = int(cm.get("api_version", 19))
        tls = cm.get("tls", {})
        self.impala_cm_tls_enabled: bool = _to_bool(tls.get("enabled", False))
        self.impala_cm_tls_verify: bool = _to_bool(tls.get("verify", True))
        impala_sched = impala_raw.get("schedule", {})
        self.impala_schedule_interval_minutes: int = int(
            impala_sched.get("interval_minutes", 5)
        )
        self.impala_schedule_enabled: bool = _to_bool(impala_sched.get("enabled", True))

        # Impala profile analysis settings
        impala_profile = impala_raw.get("profile", {})
        self.impala_daemon_http_port: int = int(impala_profile.get("daemon_http_port", 25000))
        self.impala_daemon_tls_enabled: bool = _to_bool(
            impala_profile.get("daemon_tls_enabled", False)
        )
        self.impala_profile_fetch_timeout: int = int(
            impala_profile.get("fetch_timeout", 30)
        )

    @property
    def database_url(self) -> str:
        """설정으로 SQLAlchemy DB URL 을 만든다(postgresql / mariadb·mysql / 그 외 sqlite).

        자격증명에 ``@ : / ?`` 등 특수문자가 있어도 URL 파싱이 깨지지 않도록
        username/password 를 percent-encode 한다.
        """
        user = quote(str(self.db_username), safe="")
        pwd = quote(str(self.db_password), safe="")
        if self.db_type == "postgresql":
            return (
                f"postgresql+psycopg2://{user}:{pwd}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}"
            )
        elif self.db_type == "mariadb" or self.db_type == "mysql":
            return (
                f"mysql+pymysql://{user}:{pwd}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}"
            )
        else:
            return f"sqlite:///{self.db_name}"


def init_settings(
    yaml_path: str | None = None,
    properties_path: str | None = None,
) -> None:
    """지정한 설정 파일 경로로 ``_raw`` 를 다시 읽고 전역 ``settings`` 를 제자리 재초기화한다.

    경로를 생략한 파일은 ``_CONFIG_DIR`` 의 기본 파일명을 쓴다.
    """
    global _raw, _yaml_path, _properties_path
    if yaml_path:
        _yaml_path = Path(yaml_path)
    if properties_path:
        _properties_path = Path(properties_path)
    _raw = load_config(
        config_dir=_CONFIG_DIR,
        yaml_path=yaml_path,
        properties_path=properties_path,
    )
    settings.__init__()


settings = Settings()
