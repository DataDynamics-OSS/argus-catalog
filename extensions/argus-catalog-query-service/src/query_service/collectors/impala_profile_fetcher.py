# SPDX-License-Identifier: Apache-2.0
"""Impala 런타임 프로파일 fetcher.

특정 Impala 쿼리의 텍스트 런타임 프로파일을 두 경로에서 가져온다:

1. **Impala daemon HTTP API** (실행 중/최근 쿼리에 우선)
   ``GET http://<coordinator>:25000/query_profile?query_id=<qid>``

2. **Cloudera Manager REST API** (과거 쿼리 폴백)
   ``GET /api/v{ver}/clusters/{c}/services/{s}/impalaQueries/{qid}?format=text``

쿼리를 처리한 coordinator 호스트(``ImpalaQueryHistory`` 에 저장됨)로 daemon 을 먼저 시도하고,
실패하면 Cloudera Manager 로 폴백한다.
"""

from __future__ import annotations

import logging

import requests
import urllib3

logger = logging.getLogger(__name__)


class ImpalaProfileFetcher:
    """Impala daemon 또는 Cloudera Manager 에서 런타임 프로파일을 가져온다."""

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
        # Cloudera Manager 접속 설정
        scheme = "https" if tls_enabled else "http"
        self.cm_base_url = f"{scheme}://{cm_host}:{cm_port}/api/v{api_version}"
        self.cluster_name = cluster_name
        self.service_name = service_name
        self.cm_auth = (cm_username, cm_password)
        self.cm_verify = tls_verify if tls_enabled else True

        # Impala daemon 접속 설정 — daemon TLS 도 동일 tls_verify 정책을 따른다.
        self.daemon_http_port = daemon_http_port
        self.daemon_scheme = "https" if daemon_tls_enabled else "http"
        self.daemon_verify = tls_verify if daemon_tls_enabled else True

        self.timeout = fetch_timeout

        # 인증서 검증을 끈 경우 InsecureRequestWarning 소음 억제.
        if (tls_enabled or daemon_tls_enabled) and not tls_verify:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    def fetch_profile(self, query_id: str, coordinator_host: str | None = None) -> str | None:
        """쿼리의 런타임 프로파일 텍스트를 가져온다.

        coordinator_host 를 알면 Impala daemon HTTP API 를 먼저 시도하고, 실패 시 Cloudera Manager
        API 로 폴백한다. 두 경로 모두 실패하면 None.
        """
        # 1순위: daemon API (coordinator 를 아는 경우)
        if coordinator_host:
            profile = self._fetch_from_daemon(coordinator_host, query_id)
            if profile:
                logger.debug("daemon 에서 프로파일 조회 성공: query_id=%s host=%s", query_id, coordinator_host)
                return profile
            logger.debug("daemon 조회 실패(%s, host=%s) → CM API 시도", query_id, coordinator_host)
        else:
            logger.debug("coordinator 미상 — CM API 로 바로 조회: query_id=%s", query_id)

        # 폴백: CM API
        return self._fetch_from_cm(query_id)

    def _fetch_from_daemon(self, host: str, query_id: str) -> str | None:
        """Impala daemon 웹 UI 의 ``/query_profile`` 엔드포인트에서 프로파일을 가져온다."""
        url = f"{self.daemon_scheme}://{host}:{self.daemon_http_port}/query_profile"
        try:
            resp = requests.get(
                url,
                params={"query_id": query_id, "format": "text"},
                timeout=self.timeout,
                verify=self.daemon_verify,
            )
            if resp.status_code == 200:
                text = resp.text.strip()
                # "not found" 안내 페이지를 프로파일로 오인하지 않도록 거른다.
                if text and "not found" not in text.lower():
                    return text
            logger.debug("daemon 응답에 프로파일 없음: host=%s status=%d", host, resp.status_code)
            return None
        except requests.RequestException as e:
            logger.debug("daemon %s 에서 프로파일 조회 실패: %s", host, e)
            return None

    def _fetch_from_cm(self, query_id: str) -> str | None:
        """Cloudera Manager REST API 에서 프로파일을 가져온다(과거 쿼리 폴백)."""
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
                # JSON 응답이면 profile/runtimeProfile 필드에 텍스트가 담겨 온다.
                data = (
                    resp.json()
                    if resp.headers.get("content-type", "").startswith("application/json")
                    else None
                )
                if data:
                    return data.get("profile") or data.get("runtimeProfile")
                # plain text 응답인 경우
                text = resp.text.strip()
                if text:
                    return text
            elif resp.status_code in (401, 403):
                logger.warning("CM 프로파일 조회 인증/권한 실패: query_id=%s status=%d", query_id, resp.status_code)
            else:
                logger.debug("CM 응답에 프로파일 없음: query_id=%s status=%d", query_id, resp.status_code)
            return None
        except requests.RequestException as e:
            logger.warning("CM 에서 %s 프로파일 조회 실패: %s", query_id, e)
            return None
