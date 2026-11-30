# SPDX-License-Identifier: Apache-2.0
"""카탈로그의 워커용 API(``/quality/worker/*``) 클라이언트.

워커는 카탈로그 DB 에 붙지 않는다. 대기 실행 가져오기·진행 보고·결과 제출을 모두 이 API 로 한다.
규칙을 SQL 로 바꾸고 결과를 판정·저장하는 일은 카탈로그가 하므로, 워커는 받은 쿼리를 실행해 행을 돌려주기만 한다.
"""

from __future__ import annotations

import logging

import httpx

from quality_worker import __version__
from quality_worker.config import Settings

logger = logging.getLogger(__name__)


class CatalogError(RuntimeError):
    """카탈로그가 요청을 거부했다(4xx·5xx). ``status`` 는 HTTP 상태 코드."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class RunGone(CatalogError):
    """이 실행은 더 이상 이 워커의 것이 아니다(취소·삭제·응답 없음 처리 뒤 다른 상태로 바뀜)."""


def _detail(resp: httpx.Response) -> str:
    try:
        detail = resp.json().get("detail")
    except Exception:  # noqa: BLE001 — 본문이 JSON 이 아닐 수 있다
        detail = None
    return str(detail) if detail else f"HTTP {resp.status_code}"


class CatalogClient:
    def __init__(self, settings: Settings, worker_id: str, hostname: str,
                 client: httpx.AsyncClient | None = None):
        self.worker_id = worker_id
        self.hostname = hostname
        self._base = settings.catalog_base_url + "/quality/worker"
        headers = {"User-Agent": f"argus-catalog-quality-worker/{__version__}"}
        if settings.catalog_api_key:
            headers["X-API-Key"] = settings.catalog_api_key
        self._client = client or httpx.AsyncClient(
            timeout=settings.catalog_timeout, verify=settings.catalog_verify_ssl)
        self._headers = headers

    async def aclose(self) -> None:
        await self._client.aclose()

    def _identity(self) -> dict:
        return {"worker_id": self.worker_id, "hostname": self.hostname, "version": __version__}

    async def _post(self, path: str, body: dict) -> dict:
        resp = await self._client.post(self._base + path, json=body, headers=self._headers)
        if resp.status_code == 409:
            raise RunGone(_detail(resp), 409)
        if resp.status_code >= 400:
            raise CatalogError(_detail(resp), resp.status_code)
        return resp.json() if resp.content else {}

    async def claim(self) -> dict | None:
        """대기 중인 실행 하나를 가져온다. 없으면 None. 부를 때마다 워커 생존도 함께 보고된다."""
        return (await self._post("/claim", self._identity())).get("job")

    async def heartbeat(self, run_id: int | None = None, **progress) -> dict:
        """생존·진행 보고. 응답 ``cancel`` 이 True 면 사용자가 취소를 요청한 것이다."""
        return await self._post("/heartbeat", {**self._identity(), "run_id": run_id, **progress})

    async def complete(self, run_id: int, results: list[dict], query_ids: list[str]) -> dict:
        """쿼리 결과를 제출한다. 카탈로그가 판정·저장하고 실행을 끝낸다."""
        return await self._post(f"/runs/{run_id}/complete",
                                {"worker_id": self.worker_id, "results": results, "query_ids": query_ids})

    async def samples(self, run_id: int, results: list[dict]) -> dict:
        """위반 샘플을 제출한다 — 카탈로그가 그 실행의 실패 결과에 붙인다."""
        return await self._post(f"/runs/{run_id}/samples", {"worker_id": self.worker_id, "results": results})

    async def finish(self, run_id: int, outcome: str, message: str | None = None,
                     query_ids: list[str] | None = None) -> dict:
        """결과 없이 끝낸다 — ``FAILED``·``CANCELLED``, 또는 대기열로 되돌리는 ``REQUEUE``."""
        return await self._post(f"/runs/{run_id}/finish", {
            "worker_id": self.worker_id, "outcome": outcome, "message": message, "query_ids": query_ids or []})

    async def leave(self) -> None:
        """워커 종료를 알린다(목록에서 뺀다). 실패해도 넘어간다."""
        try:
            await self._client.delete(f"{self._base}/{self.worker_id}", headers=self._headers)
        except httpx.HTTPError as e:
            logger.debug("워커 종료 알림 실패: %r", e)
