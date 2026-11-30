# SPDX-License-Identifier: Apache-2.0
"""Impala 런타임 프로파일 조회기.

Impala 쿼리의 텍스트 런타임 프로파일을 두 출처에서 가져온다.

1. **Impala daemon HTTP API**(실행 중·최근 쿼리에 우선)
   ``GET http(s)://<coordinator>:<daemon_http_port, 기본 25000>/query_profile?query_id=<qid>&format=text``

2. **Cloudera Manager REST API**(과거 쿼리용 대체 경로)
   ``GET /api/v{ver}/clusters/{c}/services/{s}/impalaQueries/{qid}?format=text``

ImpalaQueryHistory 에 저장된 coordinator 호스트를 알면 daemon 을 먼저 시도하고, 실패하면 CM 으로 대체한다.
"""

from __future__ import annotations

import logging

import requests
import urllib3

logger = logging.getLogger(__name__)


class ImpalaProfileFetcher:
    """daemon 또는 Cloudera Manager 에서 Impala 런타임 프로파일을 가져온다."""

    def __init__(
        self,
        cm_host: str = "localhost",
        cm_port: int = 7180,
        cm_username: str = "admin",
        cm_password: str = "admin",
        cluster_name: str = "cluster",
        service_name: str = "impala",
        api_version: int = 19,
        tls_enabled: bool = False,
        tls_verify: bool = True,
        daemon_http_port: int = 25000,
        daemon_tls_enabled: bool = False,
        fetch_timeout: int = 30,
    ) -> None:
        # Cloudera Manager settings
        scheme = "https" if tls_enabled else "http"
        self.cm_base_url = f"{scheme}://{cm_host}:{cm_port}/api/v{api_version}"
        self.cluster_name = cluster_name
        self.service_name = service_name
        self.cm_auth = (cm_username, cm_password)
        self.cm_verify = tls_verify if tls_enabled else True

        # Impala daemon settings — daemon TLS 도 동일 tls_verify 설정을 따른다.
        self.daemon_http_port = daemon_http_port
        self.daemon_scheme = "https" if daemon_tls_enabled else "http"
        self.daemon_verify = tls_verify if daemon_tls_enabled else True

        self.timeout = fetch_timeout

        if (tls_enabled or daemon_tls_enabled) and not tls_verify:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    def fetch_profile(
        self,
        query_id: str,
        coordinator_host: str | None = None,
    ) -> str | None:
        """쿼리의 런타임 프로파일 텍스트를 가져온다.

        coordinator_host 를 알면 daemon HTTP API 를 먼저 시도하고, 실패하면 CM API 로 대체한다.

        Returns:
            프로파일 텍스트. 두 출처 모두 실패하면 None.
        """
        # Try daemon API first
        if coordinator_host:
            profile = self._fetch_from_daemon(coordinator_host, query_id)
            if profile:
                return profile
            logger.debug(
                "Daemon fetch failed for %s on %s, trying CM API",
                query_id, coordinator_host,
            )

        # Fallback to CM API
        profile = self._fetch_from_cm(query_id)
        if profile is None:
            logger.warning("Impala 프로파일 조회 실패(daemon·CM 모두): query_id=%s", query_id)
        return profile

    def _fetch_from_daemon(self, host: str, query_id: str) -> str | None:
        """Impala daemon 웹 UI 엔드포인트에서 프로파일을 가져온다(200 이 아니거나 "not found" 면 None)."""
        url = (
            f"{self.daemon_scheme}://{host}:{self.daemon_http_port}"
            f"/query_profile"
        )
        try:
            resp = requests.get(
                url,
                params={"query_id": query_id, "format": "text"},
                timeout=self.timeout,
                verify=self.daemon_verify,
            )
            if resp.status_code == 200:
                text = resp.text.strip()
                if text and "not found" not in text.lower():
                    return text
            return None
        except requests.RequestException as e:
            logger.debug("Failed to fetch profile from daemon %s: %s", host, e)
            return None

    def _fetch_from_cm(self, query_id: str) -> str | None:
        """CM REST API 에서 프로파일을 가져온다(JSON 이면 profile/runtimeProfile 필드, 아니면 본문)."""
        url = (
            f"{self.cm_base_url}/clusters/{self.cluster_name}"
            f"/services/{self.service_name}/impalaQueries/{query_id}"
        )
        try:
            resp = requests.get(
                url,
                params={"format": "text"},
                auth=self.cm_auth,
                verify=self.cm_verify,
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else None
                if data:
                    # CM returns JSON with a "profile" field containing the text
                    return data.get("profile") or data.get("runtimeProfile")
                # If response is plain text
                text = resp.text.strip()
                if text:
                    return text
            else:
                logger.debug("CM 프로파일 응답 비정상: query_id=%s status=%d",
                             query_id, resp.status_code)
            return None
        except requests.RequestException as e:
            logger.debug("Failed to fetch profile from CM for %s: %s", query_id, e)
            return None
