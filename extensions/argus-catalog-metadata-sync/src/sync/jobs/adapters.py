# SPDX-License-Identifier: Apache-2.0
"""카탈로그 화면의 데이터 소스 설정(``config_json``) → 어댑터 설정 변환.

카탈로그 화면의 설정 키(``datasource-configs.ts``)와 어댑터가 읽는 ``settings.<prefix>_*`` 속성 이름이 달라
유형별로 옮겨 적는다. 전역 ``settings`` 는 건드리지 않고 복사본에만 쓴다 — 작업마다 접속 정보가 다르고,
설정 파일 기반 스케줄 동기화와 섞이면 안 되기 때문이다.

범위(scope)는 컨테이너(DB·스키마·네임스페이스·Trino 카탈로그) 목록으로 어댑터의 대상 컨테이너를 정하고,
일부 테이블·제외 패턴은 어댑터가 테이블마다 판정한다(``sync.jobs.scope``)::

    {"include_all": false, "include": [{"path": ["analytics"]}, {"path": ["sales", "emea"], "tables": ["invoices"]}],
     "exclude": [{"table_pattern": "tmp_*"}]}
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from sync.core.config import snapshot_settings
from sync.jobs.scope import ScopeError, ScopeRules, parse_scope

logger = logging.getLogger(__name__)


class JobConfigError(ValueError):
    """작업 요청의 유형·설정·범위가 올바르지 않음 — API 에서 422."""


def _text(config: dict, key: str, default: str = "") -> str:
    value = config.get(key)
    return default if value is None else str(value).strip()


def _int(config: dict, key: str, default: int) -> int:
    value = config.get(key)
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise JobConfigError(f"'{key}' 는 숫자여야 합니다.") from None


def _bool(config: dict, key: str, default: bool = False) -> bool:
    value = config.get(key)
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def _list(value: Any) -> list[str]:
    """쉼표 구분 문자열 또는 목록 → 빈 값을 뺀 문자열 목록."""
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else str(value).split(",")
    return [str(v).strip() for v in items if str(v).strip()]


def _properties(value: Any) -> dict[str, str]:
    """``{"k": "v"}`` 또는 ``k=v`` 를 쉼표·줄바꿈으로 나열한 문자열 → dict."""
    if not value:
        return {}
    if isinstance(value, dict):
        return {str(k).strip(): str(v) for k, v in value.items() if str(k).strip()}
    out: dict[str, str] = {}
    for part in str(value).replace("\n", ",").split(","):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k.strip():
            out[k.strip()] = v.strip()
    return out


def scope_containers(scope: dict | None) -> list[str]:
    """범위 → 수집할 컨테이너 경로(점 표기) 목록. ``include_all`` 이면 빈 목록(=전체).

    일부 테이블(``tables``)·제외 패턴(``exclude``)은 어댑터가 테이블마다 ``_in_scope`` 로 판정한다(3단계).
    """
    rules = _rules(scope)
    return [] if rules.include_all else list(rules.containers)


def _rules(scope: dict | None) -> ScopeRules:
    try:
        return parse_scope(scope)
    except ScopeError as e:
        raise JobConfigError(str(e)) from None


def _auth_kerberos(config: dict) -> tuple[bool, str, str]:
    on = _text(config, "auth_type").upper() == "KERBEROS"
    return on, _text(config, "kerberos_principal"), _text(config, "kerberos_keytab")


# ---------------------------------------------------------------------------
# 유형별 설정 적용 — (settings 복사본, config, containers, datasource_key) → 어댑터 클래스
# ---------------------------------------------------------------------------

def _apply_iceberg(s, config: dict, containers: list[str], key: str):
    uri = _text(config, "uri")
    if not uri:
        raise JobConfigError("Catalog URI 를 입력하세요.")
    s.iceberg_rest_uri = uri
    s.iceberg_rest_datasource_id = key
    s.iceberg_rest_warehouse = _text(config, "warehouse")
    auth = _text(config, "auth_type", "NONE").lower()
    s.iceberg_rest_auth_type = {"oauth2": "oauth2", "bearer": "bearer"}.get(auth, "none")
    s.iceberg_rest_auth_credential = _text(config, "credential")
    s.iceberg_rest_auth_scope = _text(config, "scope", "PRINCIPAL_ROLE:ALL") or "PRINCIPAL_ROLE:ALL"
    s.iceberg_rest_auth_token = _text(config, "token")
    s.iceberg_rest_namespaces = containers
    s.iceberg_rest_exclude_namespaces = _list(config.get("exclude_namespaces"))
    props = _properties(config.get("properties"))
    # S3 자격증명 전용 칸(비밀값은 카탈로그에서 암호화·마스킹) — 있으면 Catalog Properties 보다 우선
    if _text(config, "s3_access_key_id"):
        props["s3.access-key-id"] = _text(config, "s3_access_key_id")
    if _text(config, "s3_secret_access_key"):
        props["s3.secret-access-key"] = _text(config, "s3_secret_access_key")
    s.iceberg_rest_extra_properties = props
    from sync.datasources.iceberg_rest.sync import IcebergRestMetadataSync
    return IcebergRestMetadataSync


def _apply_iceberg_hadoop(s, config: dict, containers: list[str], key: str):
    warehouse = _text(config, "warehouse")
    if not warehouse:
        raise JobConfigError("Warehouse 경로를 입력하세요.")
    # 대상·제외 네임스페이스와 데이터 소스 키는 REST 어댑터 설정을 그대로 쓴다(같은 변환 코드)
    s.iceberg_rest_datasource_id = key
    s.iceberg_rest_namespaces = containers
    s.iceberg_rest_exclude_namespaces = _list(config.get("exclude_namespaces"))
    s.iceberg_hadoop_warehouse = warehouse
    s.iceberg_hadoop_s3_endpoint = _text(config, "s3_endpoint")
    s.iceberg_hadoop_s3_region = _text(config, "s3_region")
    s.iceberg_hadoop_s3_access_key_id = _text(config, "s3_access_key_id")
    s.iceberg_hadoop_s3_secret_access_key = _text(config, "s3_secret_access_key")
    s.iceberg_hadoop_webhdfs_url = _text(config, "webhdfs_url")
    s.iceberg_hadoop_hdfs_user = _text(config, "hdfs_user")
    (s.iceberg_hadoop_kerberos_enabled, s.iceberg_hadoop_kerberos_principal,
     s.iceberg_hadoop_kerberos_keytab) = _auth_kerberos(config)
    from sync.datasources.iceberg_hadoop.sync import IcebergHadoopMetadataSync
    return IcebergHadoopMetadataSync


def _apply_hive(s, config: dict, containers: list[str], key: str):
    host = _text(config, "metastore_host")
    if not host:
        raise JobConfigError("Metastore Host 를 입력하세요.")
    s.hive_datasource_id = key
    s.hive_metastore_host = host
    s.hive_metastore_port = _int(config, "metastore_port", 9083)
    s.hive_kerberos_enabled, s.hive_kerberos_principal, s.hive_kerberos_keytab = _auth_kerberos(config)
    s.hive_databases = containers
    # 화면에서 전체를 고르더라도 시스템 DB 는 기존 기본값대로 제외한다
    s.hive_exclude_databases = ["sys", "information_schema"]
    s.hive_sync_mode = "thrift"
    from sync.datasources.hive.sync import HiveMetastoreSync
    return HiveMetastoreSync


def _apply_trino(s, config: dict, containers: list[str], key: str):
    host = _text(config, "host")
    if not host:
        raise JobConfigError("Host 를 입력하세요.")
    s.trino_datasource_id = key
    s.trino_host = host
    s.trino_port = _int(config, "port", 8443)
    s.trino_username = _text(config, "username", "trino") or "trino"
    s.trino_password = _text(config, "password")
    s.trino_http_scheme = "https" if _bool(config, "use_ssl", True) else "http"
    s.trino_catalogs = containers
    s.trino_exclude_catalogs = ["system", "jmx"]
    s.trino_exclude_schemas = ["information_schema"]
    from sync.datasources.trino.sync import TrinoMetadataSync
    return TrinoMetadataSync


def _apply_kudu(s, config: dict, containers: list[str], key: str):
    masters = _text(config, "master_addresses")
    if not masters:
        raise JobConfigError("Master Addresses 를 입력하세요.")
    if containers:
        # Kudu 는 DB 계층이 없다(Impala 명명 규칙 ``impala::db.table`` 만 있음) — 1단계는 전체만
        raise JobConfigError("Kudu 는 아직 전체 수집만 지원합니다.")
    s.kudu_datasource_id = key
    s.kudu_master_addresses = masters
    s.kudu_kerberos_enabled, s.kudu_kerberos_principal, s.kudu_kerberos_keytab = _auth_kerberos(config)
    from sync.datasources.kudu.sync import KuduMetadataSync
    return KuduMetadataSync


def _apply_starrocks(s, config: dict, containers: list[str], key: str):
    host = _text(config, "host")
    if not host:
        raise JobConfigError("Host 를 입력하세요.")
    s.starrocks_datasource_id = key
    s.starrocks_host = host
    s.starrocks_port = _int(config, "port", 9030)
    s.starrocks_username = _text(config, "username", "root") or "root"
    s.starrocks_password = _text(config, "password")
    s.starrocks_databases = containers
    from sync.datasources.starrocks.sync import StarrocksMetadataSync
    return StarrocksMetadataSync


def _apply_greenplum(s, config: dict, containers: list[str], key: str):
    host = _text(config, "host")
    if not host:
        raise JobConfigError("Host 를 입력하세요.")
    s.greenplum_datasource_id = key
    s.greenplum_host = host
    s.greenplum_port = _int(config, "port", 5432)
    s.greenplum_database = _text(config, "database")
    s.greenplum_username = _text(config, "username", "gpadmin") or "gpadmin"
    s.greenplum_password = _text(config, "password")
    # 접속 DB 하나의 스키마가 수집 단위다
    s.greenplum_databases = [s.greenplum_database] if s.greenplum_database else []
    s.greenplum_schemas = containers
    from sync.datasources.greenplum.sync import GreenplumMetadataSync
    return GreenplumMetadataSync


def _apply_oracle(s, config: dict, containers: list[str], key: str):
    host = _text(config, "host")
    if not host:
        raise JobConfigError("Host 를 입력하세요.")
    service_name, sid = _text(config, "service_name"), _text(config, "sid")
    if not (service_name or sid):
        raise JobConfigError("Service Name 또는 SID 를 입력하세요.")
    s.oracle_datasource_id = key
    s.oracle_host = host
    s.oracle_port = _int(config, "port", 1521)
    # 어댑터는 service_name 이 있으면 그것을, 없으면 SID 를 쓴다
    s.oracle_service_name = service_name
    s.oracle_sid = sid
    s.oracle_username = _text(config, "username")
    s.oracle_password = _text(config, "password")
    # 스키마(owner)가 수집 단위다. 전체를 고르면 Oracle 관리 계정을 뺀 전체(설정 파일의 제외 목록 유지)
    s.oracle_schemas = containers
    from sync.datasources.oracle.sync import OracleMetadataSync
    return OracleMetadataSync


def _apply_mssql(s, config: dict, containers: list[str], key: str):
    host = _text(config, "host")
    if not host:
        raise JobConfigError("Host 를 입력하세요.")
    s.mssql_datasource_id = key
    s.mssql_host = host
    s.mssql_port = _int(config, "port", 1433)
    s.mssql_username = _text(config, "username")
    s.mssql_password = _text(config, "password")
    # 화면의 Database 는 처음 접속할 DB 일 뿐 수집 대상을 하나로 묶지 않는다 — 대상 DB 는 범위가 정한다.
    # (``mssql_database`` 를 채우면 어댑터가 그 DB 하나만 수집한다)
    s.mssql_connect_database = _text(config, "database")
    s.mssql_database = ""
    s.mssql_databases = containers
    s.mssql_schemas = []
    from sync.datasources.mssql.sync import MssqlMetadataSync
    return MssqlMetadataSync


_APPLIERS: dict[str, Callable] = {
    "iceberg-rest": _apply_iceberg,
    "iceberg-hadoop": _apply_iceberg_hadoop,
    "hive": _apply_hive,
    "trino": _apply_trino,
    "kudu": _apply_kudu,
    "starrocks": _apply_starrocks,
    "greenplum": _apply_greenplum,
    "oracle": _apply_oracle,
    "mssql": _apply_mssql,
}

#: 작업 API 로 수집할 수 있는 유형. mysql·postgresql 은 카탈로그 백엔드 내장 sync 가 담당한다.
JOB_TYPES = frozenset(_APPLIERS)


def _prepare(base_settings, ds_type: str, config: dict, datasource_key: str,
             scope: dict | None, require_scope: bool):
    t = (ds_type or "").strip().lower()
    applier = _APPLIERS.get(t)
    if applier is None:
        raise JobConfigError(f"이 유형({ds_type})은 수집 작업을 지원하지 않습니다.")
    if not datasource_key:
        raise JobConfigError("datasource_key 가 필요합니다.")
    containers = scope_containers(scope) if require_scope else []
    job_settings = snapshot_settings(base_settings)
    sync_cls = applier(job_settings, config or {}, containers, datasource_key)
    logger.debug("작업 설정 준비: type=%s datasource=%s containers=%d", t, datasource_key, len(containers))
    return sync_cls, job_settings


def validate_job(base_settings, ds_type: str, config: dict, datasource_key: str, scope: dict | None) -> None:
    """요청 단계 검증 — 유형·필수 설정·범위. 어댑터는 만들지 않는다(접속 없음). 오류는 ``JobConfigError``."""
    _prepare(base_settings, ds_type, config, datasource_key, scope, True)


def build_job_sync(client, base_settings, ds_type: str, config: dict, datasource_key: str,
                   scope: dict | None, *, require_scope: bool = True):
    """작업 하나를 위한 어댑터 인스턴스를 만든다(전역 설정 불변).

    ``require_scope=False`` 는 연결 테스트처럼 범위가 필요 없는 경우 — 범위 없이 전체로 만든다.
    """
    sync_cls, job_settings = _prepare(base_settings, ds_type, config, datasource_key, scope, require_scope)
    sync = sync_cls(client, job_settings)
    if require_scope:
        sync.scope_rules = _rules(scope)
    return sync
