# SPDX-License-Identifier: Apache-2.0
"""CLI 진입점 — query-service 를 상시 서비스(FastAPI+스케줄러)로 띄운다.

Usage:
    query-service              # API 서버 + 내장 배치 스케줄러

로그는 ``ARGUS_QS_LOG_FILE`` 을 지정하면 그 파일(자정마다 회전, ``ARGUS_QS_LOG_BACKUP_COUNT`` 개 보관)에,
아니면 콘솔(stdout)에 쓴다. 레벨은 ``ARGUS_QS_LOG_LEVEL``(기본 INFO).
"""

from __future__ import annotations

import logging
import os
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

import uvicorn

from query_service.config import settings


def log_file_path() -> Path | None:
    """``ARGUS_QS_LOG_FILE`` 경로(상대 경로는 현재 디렉터리 기준). 비어 있으면 None(콘솔)."""
    value = os.environ.get("ARGUS_QS_LOG_FILE", "").strip()
    return Path(value) if value else None


def setup_logging() -> Path | None:
    """루트 로거를 설정하고 로그 파일 경로(콘솔이면 None)를 돌려준다."""
    level_name = os.environ.get("ARGUS_QS_LOG_LEVEL", "INFO").strip().upper()
    level = logging.getLevelName(level_name)
    invalid = not isinstance(level, int)
    log_file = log_file_path()
    handlers: list[logging.Handler] | None = None
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            backup_count = int(os.environ.get("ARGUS_QS_LOG_BACKUP_COUNT", "30"))
        except ValueError:
            backup_count = 30
        handlers = [
            TimedRotatingFileHandler(
                log_file, when="midnight", backupCount=backup_count, encoding="utf-8"
            )
        ]
    logging.basicConfig(
        level=logging.INFO if invalid else level,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
    )
    if invalid:
        logging.warning("알 수 없는 ARGUS_QS_LOG_LEVEL=%r — INFO 로 설정합니다", level_name)
    return log_file


def main() -> None:
    """uvicorn 으로 query_service.api:app 을 ARGUS_QS_HOST:ARGUS_QS_PORT(기본 0.0.0.0:4620)에 띄운다."""
    log_file = setup_logging()
    uvicorn.run(
        "query_service.api:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        # 로그 파일을 쓰면 uvicorn 이 자체 로깅을 설정하지 않게 해 uvicorn 로그도 같은 파일로 보낸다
        log_config=None if log_file is not None else uvicorn.config.LOGGING_CONFIG,
    )


if __name__ == "__main__":
    main()
