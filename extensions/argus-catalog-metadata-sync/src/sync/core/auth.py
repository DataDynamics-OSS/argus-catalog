# SPDX-License-Identifier: Apache-2.0
"""카탈로그 인증 — API 키(기본) 또는 토큰 자동 갱신(이전 방식).

API 키(``catalog.api_key`` / env ``ARGUS_CATALOG_API_KEY``)가 있으면 그대로 ``Bearer`` 로 보낸다(만료·갱신 없음).
아래는 키가 없을 때의 이전 방식이다 — 다음 릴리스에서 사용자 이름·비밀번호 로그인은 없앤다.


정적 토큰은 keycloak/로컬 JWT 모두 분 단위로 만료되므로, 자격증명(username/password)이
있으면 ``/auth/login`` 으로 토큰을 받고 만료 전 ``/auth/refresh`` 로 자동 갱신한다.
모든 CatalogClient 가 공유하는 싱글톤(스레드 안전)이라 로그인/갱신은 1회만 일어난다.
자격증명이 없으면 정적 토큰(``ARGUS_CATALOG_TOKEN``)을 그대로 쓴다(레거시, 만료됨).
"""

from __future__ import annotations

import logging
import os
import threading
import time

import requests

logger = logging.getLogger(__name__)

_REFRESH_SKEW = 30  # 만료 N초 전에 미리 갱신


class CatalogTokenProvider:
    """카탈로그 API 용 Bearer 토큰을 발급·캐시·자동 갱신하는 스레드 안전 프로바이더.

    자격증명(``catalog_username``/``catalog_password``)이 있으면 로그인/refresh 로 토큰을
    관리하고, 없으면 정적 토큰(``ARGUS_CATALOG_TOKEN`` 환경변수 → ``settings.catalog_token``)을
    그대로 돌려준다.
    """

    def __init__(self, settings):
        base = settings.catalog_base_url.rstrip("/")
        # catalog base (…/api/v1/catalog) → auth base (…/api/v1/auth)
        if base.endswith("/catalog"):
            self._auth_base = base[: -len("/catalog")] + "/auth"
        else:
            self._auth_base = base.rsplit("/", 1)[0] + "/auth"
        self._timeout = getattr(settings, "catalog_timeout", 30)
        self._api_key = getattr(settings, "catalog_api_key", "") or ""
        self._static = os.environ.get("ARGUS_CATALOG_TOKEN") or getattr(settings, "catalog_token", "")
        self._user = getattr(settings, "catalog_username", "") or ""
        self._pass = getattr(settings, "catalog_password", "") or ""
        self._lock = threading.Lock()
        self._access = ""
        self._refresh = ""
        self._access_exp = 0.0
        self._refresh_exp = 0.0

    @property
    def _has_creds(self) -> bool:
        return bool(self._user and self._pass)

    def get_token(self) -> str:
        """유효한 access 토큰을 돌려준다.

        순서: 캐시된 access 토큰(만료 ``_REFRESH_SKEW`` 초 전까지) → refresh 토큰으로 갱신 →
        재로그인 → 모두 실패하면 남아 있는 access 또는 정적 토큰으로 폴백(빈 문자열일 수 있음).
        """
        if self._api_key:
            return self._api_key
        if not self._has_creds:
            return self._static  # 자격증명 없음 → 정적 토큰(레거시)
        with self._lock:
            now = time.time()
            if self._access and now < self._access_exp - _REFRESH_SKEW:
                return self._access
            if self._refresh and now < self._refresh_exp - _REFRESH_SKEW and self._do_refresh():
                return self._access
            if self._do_login():
                return self._access
            return self._access or self._static  # 실패 시 정적 폴백

    def invalidate(self) -> None:
        """401 등으로 토큰이 거부되면 호출 — 다음 요청에서 재인증."""
        with self._lock:
            self._access = ""
            self._access_exp = 0.0
        logger.debug("카탈로그 access 토큰 무효화 — 다음 요청에서 재인증")

    def _do_login(self) -> bool:
        """``/auth/login`` 으로 토큰을 새로 받는다. 성공 여부를 반환(예외는 삼키고 경고 로그)."""
        logger.debug("카탈로그 로그인 시도: auth_base=%s user=%s", self._auth_base, self._user)
        try:
            r = requests.post(
                f"{self._auth_base}/login",
                json={"username": self._user, "password": self._pass},
                timeout=self._timeout,
            )
            r.raise_for_status()
            self._store(r.json())
            logger.info("Catalog token obtained via login (user=%s)", self._user)
            return True
        except Exception as e:
            logger.warning("Catalog login failed: %s", e)
            return False

    def _do_refresh(self) -> bool:
        """refresh 토큰으로 access 토큰을 갱신한다. 실패하면 False(호출부가 재로그인)."""
        try:
            r = requests.post(
                f"{self._auth_base}/refresh",
                json={"refresh_token": self._refresh},
                timeout=self._timeout,
            )
            r.raise_for_status()
            self._store(r.json())
            logger.debug("카탈로그 토큰 refresh 성공")
            return True
        except Exception as e:
            logger.info("Catalog token refresh failed, will re-login: %s", e)
            return False

    def _store(self, d: dict) -> None:
        """토큰 응답을 저장한다. 만료 필드가 없으면 access 300초 / refresh 1800초로 가정."""
        now = time.time()
        self._access = d.get("access_token", "") or ""
        self._refresh = d.get("refresh_token", "") or self._refresh
        self._access_exp = now + int(d.get("expires_in", 300) or 300)
        self._refresh_exp = now + int(d.get("refresh_expires_in", 1800) or 1800)


_DEFAULT_CREDENTIALS = {("admin", "admin")}


def catalog_credentials_warning(settings) -> str | None:
    """카탈로그 인증 설정이 위험하거나 비어 있으면 경고 문구를, 정상이면 None 을 돌려준다."""
    if getattr(settings, "catalog_api_key", ""):
        return None
    user = getattr(settings, "catalog_username", "") or ""
    pwd = getattr(settings, "catalog_password", "") or ""
    static = os.environ.get("ARGUS_CATALOG_TOKEN") or getattr(settings, "catalog_token", "")
    if (user, pwd) in _DEFAULT_CREDENTIALS:
        return (
            "카탈로그 인증에 기본 자격증명(admin/admin)이 설정되어 있습니다. 사용자 이름·비밀번호 접속은 "
            "이전 방식(다음 릴리스에서 제거)입니다 — 카탈로그 설정 > API 키에서 키(범위 catalog:write, "
            "역할 관리자)를 발급해 ARGUS_CATALOG_API_KEY 로 지정하세요."
        )
    if user and pwd:
        return (
            "카탈로그에 사용자 이름·비밀번호로 접속합니다(이전 방식, 다음 릴리스에서 제거). 카탈로그 설정 > API 키에서 "
            "키(범위 catalog:write, 역할 관리자)를 발급해 ARGUS_CATALOG_API_KEY 로 지정하세요."
        )
    if not static:
        return (
            "카탈로그 인증 정보가 없습니다(ARGUS_CATALOG_API_KEY 권장, 또는 catalog.username/password·ARGUS_CATALOG_TOKEN). "
            "카탈로그 API 호출이 401 로 실패합니다 — 예전의 암묵적 admin/admin 기본값은 "
            "제거되었으므로 명시적으로 설정하세요."
        )
    return None


_provider: CatalogTokenProvider | None = None
_provider_lock = threading.Lock()


def get_token_provider(settings) -> CatalogTokenProvider:
    """프로세스 단위 싱글톤 토큰 프로바이더(double-checked locking).

    최초 호출의 ``settings`` 로만 생성되며, 이후 호출의 ``settings`` 는 무시된다.
    """
    global _provider
    if _provider is None:
        with _provider_lock:
            if _provider is None:
                _provider = CatalogTokenProvider(settings)
    return _provider


class BearerAuth(requests.auth.AuthBase):
    """요청마다 프로바이더에서 최신(자동 갱신) 토큰을 받아 Authorization 헤더로 주입."""

    def __init__(self, provider: CatalogTokenProvider):
        self._provider = provider

    def __call__(self, r):
        tok = self._provider.get_token()
        if tok:
            r.headers["Authorization"] = f"Bearer {tok}"
        return r
