# SPDX-License-Identifier: Apache-2.0
"""CLI entry point for Argus Catalog Metadata Sync.

metadata-sync 는 **메타데이터(스키마/테이블/컬럼) 동기화** 서비스/CLI 다.

Usage:
    metadata-sync                  # 설정 파일의 데이터 소스를 batch 동기화 후 종료 (기본)
    metadata-sync --datasource hive  # 특정 datasource 만
    metadata-sync --mode server    # API 서버 — 카탈로그 화면 수집·연결 테스트(/v2/*)를 받는다

``--mode server`` 는 카탈로그 서버가 화면 수집·연결 테스트 작업을 보내는 ``/v2/*`` API 를 연다(상시 구동 필요).
같은 서버의 쿼리 수집 경로(``/collector/{platform}/query``)만 deprecated 로, ``argus-catalog-query-service`` 가 맡는다.
"""

import argparse
import logging
import sys
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from sync.core.catalog_client import CatalogClient
from sync.core.config import settings, init_settings
from sync.datasources.hive.sync import HiveMetastoreSync


def setup_logging(level: str = "INFO", log_file: Path | None = None) -> None:
    """루트 로거를 설정한다. level 은 설정 파일의 logging.level(모르는 값이면 INFO).

    ``log_file`` 이 주어지면 콘솔 대신 그 파일에 쓴다(logging.rolling.type=daily 면 자정마다
    회전하고 backup_count 개를 남긴다). 디렉터리가 없으면 만든다.
    """
    resolved = logging.getLevelName(str(level).strip().upper())
    invalid = not isinstance(resolved, int)
    handlers: list[logging.Handler] | None = None
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        if str(settings.log_rolling_type).strip().lower() == "daily":
            handler: logging.Handler = TimedRotatingFileHandler(
                log_file, when="midnight", backupCount=settings.log_rolling_backup_count,
                encoding="utf-8",
            )
        else:
            handler = logging.FileHandler(log_file, encoding="utf-8")
        handlers = [handler]
    logging.basicConfig(
        level=logging.INFO if invalid else resolved,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
    )
    if invalid:
        logging.warning("알 수 없는 logging.level=%r — INFO 로 설정합니다", level)


def server_log_file() -> Path | None:
    """server 모드 로그 파일 경로(logging.dir/logging.filename). filename 이 비어 있으면 None(콘솔).

    dir 이 상대 경로면 현재 디렉터리 기준이다(bin/*.sh·systemd 는 설치 디렉터리에서 실행한다).
    """
    filename = str(settings.log_filename or "").strip()
    if not filename:
        return None
    return Path(settings.log_dir) / filename


def run_server(log_to_file: bool = False) -> None:
    """FastAPI sync API 서버(``sync.api:app``)를 uvicorn 으로 띄운다(블로킹).

    ``log_to_file`` 이면 uvicorn 이 자체 로깅을 설정하지 않게 해 uvicorn 로그도 루트 로거(로그 파일)로 보낸다.

    카탈로그 화면 수집·연결 테스트는 이 서버의 ``/v2/*`` 작업 API 가 처리한다. 쿼리 수집 경로
    (``/collector/{platform}/query``)만 deprecated 로 argus-catalog-query-service 가 맡는다(DEF-071).
    """
    logging.info(
        "metadata-sync API 서버 시작 — 화면 수집·연결 테스트(/v2/*) 처리. "
        "쿼리 수집(/collector/*/query)은 deprecated 이며 argus-catalog-query-service 를 사용하세요."
    )
    import uvicorn

    uvicorn.run(
        "sync.api:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        log_config=None if log_to_file else uvicorn.config.LOGGING_CONFIG,
    )


def run_batch(datasource: str | None = None) -> int:
    """1회 sync 를 실행한다. 모두 성공하면 0, 하나라도 실패하면 1 을 반환한다.

    Args:
        datasource: 동기화할 datasource 키(hive/kudu/greenplum/mysql/postgresql/oracle/mssql/
            trino/starrocks/iceberg-rest). None 이면 설정에서 enabled 인 것 전부.
    """
    from sync.core.auth import catalog_credentials_warning

    warning = catalog_credentials_warning(settings)
    if warning:
        logging.warning(warning)
    client = CatalogClient(settings)
    exit_code = 0

    datasources_to_sync = []
    if datasource:
        datasources_to_sync = [datasource]
    else:
        # Sync all enabled datasources
        if settings.hive_enabled:
            datasources_to_sync.append("hive")
        if settings.kudu_enabled:
            datasources_to_sync.append("kudu")
        if settings.greenplum_enabled:
            datasources_to_sync.append("greenplum")
        if settings.mysql_enabled:
            datasources_to_sync.append("mysql")
        if settings.postgresql_enabled:
            datasources_to_sync.append("postgresql")
        if settings.oracle_enabled:
            datasources_to_sync.append("oracle")
        if settings.mssql_enabled:
            datasources_to_sync.append("mssql")
        if settings.trino_sync_enabled:
            datasources_to_sync.append("trino")
        if settings.starrocks_sync_enabled:
            datasources_to_sync.append("starrocks")
        if settings.iceberg_rest_enabled:
            datasources_to_sync.append("iceberg-rest")

    if not datasources_to_sync:
        logging.warning("No datasources enabled for sync")
        return 0
    logging.info("batch 동기화 시작: datasources=%s", ",".join(datasources_to_sync))

    for p in datasources_to_sync:
        if p == "hive":
            sync = HiveMetastoreSync(client, settings)
            logging.info("Starting batch sync for Hive Metastore")
            try:
                if not sync.connect():
                    logging.error("Failed to connect to Hive Metastore")
                    exit_code = 1
                    continue
                result = sync.sync()
                logging.info(
                    "Hive sync result: created=%d, updated=%d, failed=%d",
                    result.created, result.updated, result.failed,
                )
                if not result.success:
                    exit_code = 1
            finally:
                sync.disconnect()
        elif p == "kudu":
            from sync.datasources.kudu.sync import KuduMetadataSync

            sync = KuduMetadataSync(client, settings)
            logging.info("Starting batch sync for Kudu")
            try:
                if not sync.connect():
                    logging.error("Failed to connect to Kudu")
                    exit_code = 1
                    continue
                result = sync.sync()
                logging.info(
                    "Kudu sync result: created=%d, updated=%d, failed=%d",
                    result.created, result.updated, result.failed,
                )
                if not result.success:
                    exit_code = 1
            finally:
                sync.disconnect()
        elif p == "greenplum":
            from sync.datasources.greenplum.sync import GreenplumMetadataSync

            sync = GreenplumMetadataSync(client, settings)
            logging.info("Starting batch sync for Greenplum")
            try:
                if not sync.connect():
                    logging.error("Failed to connect to Greenplum")
                    exit_code = 1
                    continue
                result = sync.sync()
                logging.info(
                    "Greenplum sync result: created=%d, updated=%d, failed=%d",
                    result.created, result.updated, result.failed,
                )
                if not result.success:
                    exit_code = 1
            finally:
                sync.disconnect()
        elif p in ("mysql", "postgresql", "oracle", "mssql", "trino", "starrocks", "iceberg-rest"):
            sync_classes = {
                "mysql": ("sync.datasources.mysql.sync", "MysqlMetadataSync"),
                "postgresql": ("sync.datasources.postgresql.sync", "PostgresqlMetadataSync"),
                "oracle": ("sync.datasources.oracle.sync", "OracleMetadataSync"),
                "mssql": ("sync.datasources.mssql.sync", "MssqlMetadataSync"),
                "trino": ("sync.datasources.trino.sync", "TrinoMetadataSync"),
                "starrocks": ("sync.datasources.starrocks.sync", "StarrocksMetadataSync"),
                "iceberg-rest": ("sync.datasources.iceberg_rest.sync", "IcebergRestMetadataSync"),
            }
            module_path, class_name = sync_classes[p]
            import importlib
            mod = importlib.import_module(module_path)
            sync_cls = getattr(mod, class_name)

            sync = sync_cls(client, settings)
            logging.info("Starting batch sync for %s", p)
            try:
                if not sync.connect():
                    logging.error("Failed to connect to %s", p)
                    exit_code = 1
                    continue
                result = sync.sync()
                logging.info(
                    "%s sync result: created=%d, updated=%d, failed=%d",
                    p, result.created, result.updated, result.failed,
                )
                if not result.success:
                    exit_code = 1
            finally:
                sync.disconnect()
        else:
            logging.warning("Unknown datasource: %s", p)
            exit_code = 1

    logging.info("batch 동기화 종료: datasources=%d exit_code=%d", len(datasources_to_sync), exit_code)
    return exit_code


def main() -> None:
    """CLI 진입점(``metadata-sync``) — 인자를 해석해 server 또는 batch 모드로 실행한다."""
    parser = argparse.ArgumentParser(description="Argus Catalog Metadata Sync")
    parser.add_argument(
        "--mode",
        choices=["server", "batch"],
        default="batch",
        help="실행 모드: 'batch'(기본) 메타데이터 1회 동기화 후 종료, "
             "'server' API 서버 — 카탈로그 화면 수집·연결 테스트 처리",
    )
    parser.add_argument(
        "--datasource",
        help="Datasource to sync (batch mode only). If omitted, syncs all enabled datasources.",
    )
    parser.add_argument(
        "--config",
        help="Path to config directory containing config.yml and config.properties",
    )
    args = parser.parse_args()

    # 설정을 먼저 읽어야 logging.level 을 반영할 수 있다
    if args.config:
        init_settings(
            yaml_path=f"{args.config}/config.yml",
            properties_path=f"{args.config}/config.properties",
        )

    # server 모드는 logging.dir 의 파일에 쓴다(bin/start.sh·systemd). batch 는 cron·터미널용이라 콘솔에 쓴다
    log_file = server_log_file() if args.mode == "server" else None
    setup_logging(settings.log_level, log_file)
    if args.config:
        logging.info("설정 디렉터리 지정: %s", args.config)

    if args.mode == "server":
        run_server(log_to_file=log_file is not None)
    elif args.mode == "batch":
        code = run_batch(args.datasource)
        sys.exit(code)
    # 관계 분석(analyze/rollup)은 별도 패키지로 분리됨:
    #   python -m argus_relationship_analyzer {analyze|rollup}


if __name__ == "__main__":
    main()
