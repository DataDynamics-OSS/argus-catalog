# SPDX-License-Identifier: Apache-2.0
"""워커 설정 — ``config.yml`` + ``config.properties`` (환경변수가 우선)."""

from __future__ import annotations

import os
import socket
from dataclasses import dataclass
from pathlib import Path

from quality_worker.config_loader import DEFAULT_CONFIG_DIR, load_config

CONFIG_DIR_ENV = "ARGUS_CATALOG_QUALITY_WORKER_CONFIG_DIR"
API_KEY_ENV = "ARGUS_CATALOG_API_KEY"
BASE_URL_ENV = "ARGUS_CATALOG_BASE_URL"
_TRUE = ("true", "1", "yes", "on")


def _bool(value, default: bool) -> bool:
    if value is None or str(value).strip() == "":
        return default
    return str(value).strip().lower() in _TRUE


def _number(value, default: float, name: str, minimum: float) -> float:
    if value is None or str(value).strip() == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{name} 는 숫자여야 합니다: {value!r}") from e
    if number < minimum:
        raise ValueError(f"{name} 는 {minimum:g} 이상이어야 합니다: {value!r}")
    return number


@dataclass
class Settings:
    health_host: str = "127.0.0.1"
    health_port: int = 4630
    log_level: str = "INFO"
    log_dir: str = "logs"
    log_filename: str = ""
    log_rolling_type: str = "daily"
    log_rolling_backup_count: int = 30
    catalog_base_url: str = "http://localhost:4600/api/v1"
    catalog_api_key: str = ""
    catalog_timeout: float = 30.0
    catalog_verify_ssl: bool = True
    worker_id: str = ""
    poll_seconds: float = 5.0
    heartbeat_seconds: float = 5.0
    trino_verify_ssl: bool = False
    trino_request_timeout: float = 30.0
    # 원천 직접 진단(Trino 연결이 없는 데이터셋) — 한 실행에서 읽을 최대 행 수, 한 번에 가져올 행 수, 타임아웃(초)
    direct_max_rows: int = 5_000_000
    direct_fetch_size: int = 5000
    direct_connect_timeout: float = 10.0
    direct_query_timeout: float = 3600.0
    # 커스텀 Python 플러그인 디렉터리(<module>.py) — 상대 경로는 워커를 실행한 디렉터리 기준
    direct_checks_dir: str = "custom_checks"

    def log_file(self) -> Path | None:
        """로그 파일 경로. ``logging.filename`` 이 비어 있으면 None(콘솔)."""
        filename = str(self.log_filename or "").strip()
        return Path(self.log_dir) / filename if filename else None

    def resolved_worker_id(self) -> str:
        return self.worker_id.strip() or f"{socket.gethostname()}-{os.getpid()}"

    def validate(self) -> None:
        """기동 전에 확인할 것 — 틀리면 ``ValueError``."""
        if not self.catalog_base_url.startswith(("http://", "https://")):
            raise ValueError(f"catalog.base_url 은 http:// 또는 https:// 로 시작해야 합니다: {self.catalog_base_url!r}")
        if not 0 < self.health_port < 65536:
            raise ValueError(f"server.port 가 올바르지 않습니다: {self.health_port}")


def load_settings(config_dir: str | Path | None = None) -> Settings:
    """설정 디렉터리(인자 → 환경변수 → ``/etc/argus-catalog-quality-worker``)에서 설정을 읽는다."""
    base = Path(config_dir or os.environ.get(CONFIG_DIR_ENV) or DEFAULT_CONFIG_DIR)
    raw = load_config(config_dir=base)

    def get(section: str, key: str, default=None):
        value = (raw.get(section) or {}).get(key)
        return default if value is None else value

    logging_cfg = raw.get("logging") or {}
    rolling = logging_cfg.get("rolling") or {}
    return Settings(
        health_host=str(get("server", "host", "127.0.0.1")),
        health_port=int(_number(get("server", "port"), 4630, "server.port", 1)),
        log_level=str(logging_cfg.get("level") or "INFO"),
        log_dir=str(logging_cfg.get("dir") or "logs"),
        log_filename=str(logging_cfg.get("filename") or ""),
        log_rolling_type=str(rolling.get("type") or "daily"),
        log_rolling_backup_count=int(_number(rolling.get("backup_count"), 30, "logging.rolling.backup_count", 0)),
        catalog_base_url=str(
            os.environ.get(BASE_URL_ENV) or get("catalog", "base_url", "http://localhost:4600/api/v1")
        ).strip().rstrip("/"),
        catalog_api_key=(os.environ.get(API_KEY_ENV) or str(get("catalog", "api_key", "") or "")).strip(),
        catalog_timeout=_number(get("catalog", "timeout"), 30.0, "catalog.timeout", 1),
        catalog_verify_ssl=_bool(get("catalog", "verify_ssl"), True),
        worker_id=str(get("worker", "id", "") or ""),
        poll_seconds=_number(get("worker", "poll_seconds"), 5.0, "worker.poll_seconds", 1),
        heartbeat_seconds=_number(get("worker", "heartbeat_seconds"), 5.0, "worker.heartbeat_seconds", 1),
        trino_verify_ssl=_bool(get("trino", "verify_ssl"), False),
        trino_request_timeout=_number(get("trino", "request_timeout"), 30.0, "trino.request_timeout", 1),
        direct_max_rows=int(_number(get("direct", "max_rows"), 5_000_000, "direct.max_rows", 1)),
        direct_fetch_size=int(_number(get("direct", "fetch_size"), 5000, "direct.fetch_size", 1)),
        direct_connect_timeout=_number(get("direct", "connect_timeout"), 10.0, "direct.connect_timeout", 1),
        direct_query_timeout=_number(get("direct", "query_timeout"), 3600.0, "direct.query_timeout", 1),
        direct_checks_dir=str(get("direct", "checks_dir", "custom_checks") or "custom_checks"),
    )
