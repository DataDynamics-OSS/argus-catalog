# SPDX-License-Identifier: Apache-2.0
"""품질 워커 진입점.

    python -m quality_worker.main --config <설정 디렉터리>          # 서비스로 계속 실행
    python -m quality_worker.main --config <설정 디렉터리> --once   # 대기 실행 하나만 처리하고 종료

서비스 실행은 bin/start.sh·bin/run.sh(systemd) 가 한다.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import socket
import sys
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from quality_worker import __version__, health
from quality_worker.catalog_client import CatalogClient
from quality_worker.config import Settings, load_settings
from quality_worker.runner import Runner

logger = logging.getLogger("quality_worker")


def setup_logging(settings: Settings, log_file: Path | None) -> None:
    """루트 로거 설정. ``log_file`` 이 있으면 콘솔 대신 그 파일에 쓴다(daily 면 자정마다 회전)."""
    level = logging.getLevelName(str(settings.log_level).strip().upper())
    handlers: list[logging.Handler] | None = None
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        if settings.log_rolling_type.strip().lower() == "daily":
            handler: logging.Handler = TimedRotatingFileHandler(
                log_file, when="midnight", backupCount=settings.log_rolling_backup_count, encoding="utf-8")
        else:
            handler = logging.FileHandler(log_file, encoding="utf-8")
        handlers = [handler]
    logging.basicConfig(
        level=level if isinstance(level, int) else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
        force=True,
    )
    # 요청마다 한 줄씩 찍는 httpx 로그는 폴링 때문에 너무 많다
    logging.getLogger("httpx").setLevel(logging.WARNING)


async def serve(settings: Settings, once: bool = False) -> int:
    worker_id = settings.resolved_worker_id()
    catalog = CatalogClient(settings, worker_id, socket.gethostname())
    runner = Runner(settings, catalog)
    if not settings.catalog_api_key:
        logger.warning("카탈로그 API 키가 없습니다. 카탈로그 설정 > API 키에서 발급해(범위 catalog:write, 역할 관리자) "
                       "ARGUS_CATALOG_API_KEY 또는 catalog.api_key 로 지정하세요.")
    try:
        if once:
            return 0 if await runner.run_once() or runner.catalog_error is None else 1

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:  # Windows
                pass
        server = await health.serve(settings.health_host, settings.health_port, runner, worker_id)
        logger.info("품질 워커 기동: %s v%s (카탈로그 %s, 폴링 %g초, 상태 확인 http://%s:%d/health)",
                    worker_id, __version__, settings.catalog_base_url, settings.poll_seconds,
                    settings.health_host, settings.health_port)
        try:
            await runner.run_forever(stop)
        finally:
            server.close()
            await catalog.leave()
        logger.info("품질 워커 종료: %s", worker_id)
        return 0
    finally:
        await catalog.aclose()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="quality-worker", description="Argus Catalog 품질 진단 워커")
    parser.add_argument("--config", help="설정 디렉터리(config.yml·config.properties). "
                                         "기본: $ARGUS_CATALOG_QUALITY_WORKER_CONFIG_DIR 또는 /etc/argus-catalog-quality-worker")
    parser.add_argument("--once", action="store_true", help="대기 실행 하나만 처리하고 종료(콘솔에 로그)")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    try:
        settings = load_settings(args.config)
        settings.validate()
    except Exception as e:  # noqa: BLE001
        print(f"설정 오류: {e}", file=sys.stderr)
        sys.exit(2)
    setup_logging(settings, None if args.once else settings.log_file())
    try:
        sys.exit(asyncio.run(serve(settings, once=args.once)))
    except OSError as e:
        # 상태 확인 포트를 다른 프로세스가 쓰고 있을 때 등
        logger.error("기동 실패: %s", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
