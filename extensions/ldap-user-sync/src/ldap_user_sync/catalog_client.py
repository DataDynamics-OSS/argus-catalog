# SPDX-License-Identifier: Apache-2.0
"""Argus Catalog REST 클라이언트 — API 키(권장) 또는 관리자 인증 + 토큰 자동 갱신 + usermgr API.

API 키(``catalog.api_key`` / env ``ARGUS_CATALOG_API_KEY``)가 있으면 그대로 Bearer 로 보낸다(로그인·갱신 없음).
아래 토큰 갱신은 키가 없을 때의 이전 방식이다(다음 릴리스에서 제거).

토큰 만료 대응이 핵심이다. ``/auth/login`` 으로 access(8h)/refresh(7d) 토큰을 받고, 매 요청마다
만료 30초 전이면 refresh, refresh 도 만료면 재로그인한다. 401 응답 시 토큰을 무효화하고 1회
재시도한다. → 긴 배치 중 토큰이 만료돼도 끊김 없이 진행된다.
(metadata-sync ``core/catalog_client.py`` 의 토큰 프로바이더 패턴을 미러링.)

모든 usermgr 호출은 관리자 권한이 필요하므로, 권한 부족(403)은 명확한 오류로 보고한다.
"""

from __future__ import annotations

import logging
import time

import requests

from ldap_user_sync.config import CatalogConfig
from ldap_user_sync.models import LdapUser, LocalUser

logger = logging.getLogger(__name__)

_REFRESH_SKEW = 30  # 만료 N초 전에 미리 갱신


class CatalogError(RuntimeError):
    """catalog API 호출 실패."""


class CatalogClient:
    """usermgr API 클라이언트 — 관리자 계정 로그인·토큰 갱신을 내부에서 처리한다."""

    def __init__(self, cfg: CatalogConfig) -> None:
        self._base = cfg.base_url.rstrip("/")
        self._api_key = cfg.api_key
        if not self._api_key:
            logger.warning("catalog 에 관리자 계정으로 로그인합니다(이전 방식, 다음 릴리스에서 제거) — 카탈로그 설정 > API 키에서 "
                           "역할 관리자·범위 catalog:write 키를 발급해 catalog.api_key 또는 ARGUS_CATALOG_API_KEY 로 지정하세요.")
        self._user = cfg.username
        self._pass = cfg.password
        self._timeout = cfg.timeout
        self._session = requests.Session()

        self._access = ""
        self._refresh = ""
        self._access_exp = 0.0
        self._refresh_exp = 0.0

    # ------------------------------------------------------------------ 토큰
    def _store(self, d: dict) -> None:
        """로그인/refresh 응답의 토큰과 만료 시각을 저장한다.

        응답에 만료 정보가 없으면 보수적으로 access 300초·refresh 1800초로 가정한다.
        refresh 응답에 새 refresh 토큰이 없으면 기존 것을 유지한다.
        """
        now = time.time()
        self._access = d.get("access_token", "") or ""
        self._refresh = d.get("refresh_token", "") or self._refresh
        self._access_exp = now + int(d.get("expires_in", 300) or 300)
        self._refresh_exp = now + int(d.get("refresh_expires_in", 1800) or 1800)

    def _do_login(self) -> bool:
        """관리자 계정으로 로그인 — 성공 여부만 반환하고 예외는 로그로 남긴다."""
        try:
            r = self._session.post(
                f"{self._base}/auth/login",
                json={"username": self._user, "password": self._pass},
                timeout=self._timeout,
            )
            r.raise_for_status()
            self._store(r.json())
            logger.info("catalog 로그인 성공(user=%s)", self._user)
            return True
        except Exception as e:
            logger.error("catalog 로그인 실패: %s", e)
            return False

    def _do_refresh(self) -> bool:
        """refresh 토큰으로 access 토큰 재발급 — 실패하면 False(호출 측이 재로그인)."""
        if not self._refresh:
            return False
        try:
            r = self._session.post(
                f"{self._base}/auth/refresh",
                json={"refresh_token": self._refresh},
                timeout=self._timeout,
            )
            r.raise_for_status()
            self._store(r.json())
            logger.debug("catalog 토큰 refresh 성공")
            return True
        except Exception as e:
            logger.warning("catalog 토큰 refresh 실패, 재로그인 시도: %s", e)
            return False

    def _get_token(self) -> str:
        """유효한 access 토큰 — 만료 임박이면 refresh, 그것도 안 되면 재로그인. 모두 실패면 CatalogError."""
        if self._api_key:
            return self._api_key
        now = time.time()
        if self._access and now < self._access_exp - _REFRESH_SKEW:
            return self._access
        if now < self._refresh_exp - _REFRESH_SKEW and self._do_refresh():
            return self._access
        if self._do_login():
            return self._access
        raise CatalogError("catalog 인증에 실패했습니다(자격증명/서버 확인).")

    def _invalidate(self) -> None:
        """access 토큰을 버려 다음 요청에서 refresh/재로그인하게 한다."""
        self._access = ""
        self._access_exp = 0.0

    # ---------------------------------------------------------------- 요청
    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        """Bearer 토큰을 붙여 요청한다. 401 이면 토큰을 버리고 1회 재시도, 403 이면 CatalogError.

        그 밖의 오류 응답은 그대로 반환하므로 호출자가 ``resp.ok`` 로 판단한다.
        """
        url = f"{self._base}{path}"
        for attempt in (1, 2):
            token = self._get_token()
            headers = {**kwargs.pop("headers", {}), "Authorization": f"Bearer {token}"}
            resp = self._session.request(
                method, url, headers=headers, timeout=self._timeout, **kwargs
            )
            if resp.status_code == 401 and attempt == 1 and not self._api_key:
                # 토큰 무효화 후 1회 재인증 재시도
                logger.warning("catalog 401 응답 — 토큰 재발급 후 재시도: %s %s", method, path)
                self._invalidate()
                continue
            if resp.status_code == 403:
                logger.warning("catalog 권한 부족(403): %s %s", method, path)
                raise CatalogError(
                    f"권한 부족(403): {method} {path} — 역할 관리자(argus-admin)·범위 catalog:write API 키(또는 관리자 계정)로 실행하세요."
                )
            return resp
        return resp  # 형식상 — 위에서 반환됨

    # ---------------------------------------------------------------- usermgr
    def list_local_users(self) -> list[LocalUser]:
        """전체 사용자 조회(page_size=0 → 전체)."""
        resp = self._request("GET", "/usermgr/users", params={"page_size": 0})
        if not resp.ok:
            raise CatalogError(f"사용자 목록 조회 실패: {resp.status_code} {resp.text[:200]}")
        items = resp.json().get("items", [])
        logger.debug("catalog 사용자 목록 조회: count=%d", len(items))
        return [
            LocalUser(
                id=int(u["id"]),
                username=u["username"],
                email=u.get("email", ""),
                status=u.get("status", "active"),
                department=u.get("department"),
                organization=u.get("organization"),
                role=u.get("role", ""),
            )
            for u in items
        ]

    def add_user(
        self, user: LdapUser, role: str, password: str,
        must_change_password: bool = False,
    ) -> dict:
        """신규 사용자 생성(부서/조직/전화 포함).

        ``must_change_password=True`` 면 catalog 가 해당 계정에 강제 변경 플래그를 세워
        최초 로그인 시 비밀번호 변경을 요구한다(LDAP 동기화 계정의 기본값).
        """
        payload = {
            "username": user.username,
            "email": user.email,
            "first_name": user.first_name or user.username,
            "last_name": user.last_name or user.username,
            "organization": user.organization,
            "department": user.department,
            "phone_number": user.phone,
            "password": password,
            "role": role,
            "must_change_password": must_change_password,
        }
        resp = self._request("POST", "/usermgr/users", json=payload)
        if not resp.ok:
            raise CatalogError(
                f"사용자 추가 실패({user.username}): {resp.status_code} {resp.text[:200]}"
            )
        return resp.json()

    def deactivate_user(self, user_id: int) -> bool:
        """비활성화. 마지막 관리자 보호(400) 등은 경고 후 False 반환(배치 중단 방지)."""
        resp = self._request("PUT", f"/usermgr/users/{user_id}/deactivate")
        if resp.status_code == 400:
            logger.warning("비활성화 차단(id=%d): %s", user_id, resp.text[:200])
            return False
        if not resp.ok:
            raise CatalogError(f"사용자 비활성화 실패(id={user_id}): {resp.status_code}")
        return True

    def activate_user(self, user_id: int) -> bool:
        """재활성화. 실패 응답이면 CatalogError."""
        resp = self._request("PUT", f"/usermgr/users/{user_id}/activate")
        if not resp.ok:
            raise CatalogError(f"사용자 활성화 실패(id={user_id}): {resp.status_code}")
        return True

    def update_user(self, user_id: int, fields: dict) -> bool:
        """사용자 필드 부분 수정(부서/조직 등). 실패 응답이면 CatalogError."""
        resp = self._request("PUT", f"/usermgr/users/{user_id}", json=fields)
        if not resp.ok:
            raise CatalogError(f"사용자 수정 실패(id={user_id}): {resp.status_code}")
        return True
