# SPDX-License-Identifier: Apache-2.0
"""상태 확인용 HTTP — ``GET /health`` 하나만 답한다.

bin/status.sh·systemd·컨테이너 헬스체크가 "프로세스가 살아 루프를 돌고 있는가" 를 보는 데 쓴다. 진단 요청은
받지 않는다(진단은 카탈로그의 대기열로만 들어온다). 의존성을 늘리지 않으려고 asyncio 스트림으로 직접 답한다.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

from quality_worker import __version__

logger = logging.getLogger(__name__)


def snapshot(runner, worker_id: str) -> dict:
    now = time.time()
    return {
        "status": "ok",
        "service": "argus-catalog-quality-worker",
        "version": __version__,
        "worker_id": worker_id,
        "uptime": int(now - runner.started),
        "current_run_id": runner.current_run_id,
        "runs_done": runner.runs_done,
        "catalog": {
            # 마지막으로 카탈로그 요청이 성공한 뒤 지난 시간(초). 한 번도 성공하지 못했으면 null
            "last_ok_seconds": None if runner.catalog_ok_at is None else int(now - runner.catalog_ok_at),
            "error": runner.catalog_error,
        },
    }


async def serve(host: str, port: int, runner, worker_id: str) -> asyncio.AbstractServer:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request = await asyncio.wait_for(reader.readline(), timeout=5)
            parts = request.decode("latin-1", "replace").split()
            path = parts[1].split("?")[0] if len(parts) >= 2 else ""
            if len(parts) >= 2 and parts[0] in ("GET", "HEAD") and path.rstrip("/") in ("/health", ""):
                status, body = "200 OK", json.dumps(snapshot(runner, worker_id), ensure_ascii=False).encode()
            else:
                status, body = "404 Not Found", b'{"detail":"Not Found"}'
            head = (f"HTTP/1.1 {status}\r\nContent-Type: application/json; charset=utf-8\r\n"
                    f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()
            writer.write(head + (b"" if parts[:1] == ["HEAD"] else body))
            await writer.drain()
        except Exception as e:  # noqa: BLE001 — 상태 확인 요청 하나가 워커에 영향을 주지 않게
            logger.debug("상태 확인 요청 처리 실패: %r", e)
        finally:
            writer.close()

    return await asyncio.start_server(handle, host, port)
