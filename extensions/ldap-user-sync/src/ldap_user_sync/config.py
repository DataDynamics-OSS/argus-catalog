# SPDX-License-Identifier: Apache-2.0
"""설정 로딩 — YAML + 시크릿 env 오버라이드.

YAML 값 안의 ``${ENV}`` / ``${ENV:-default}`` 플레이스홀더를 환경변수로 치환한다(시크릿을
파일에 평문 저장하지 않기 위함). ``directory_type`` 에 따라 OpenLDAP/AD 속성 기본 매핑을
적용하고, ``attributes`` 로 개별 오버라이드할 수 있다.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

# ${ENV} 또는 ${ENV:-default}
_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")


def _resolve_env(value):
    """문자열/딕셔너리/리스트를 재귀로 순회하며 ${ENV[:-default]} 를 치환한다."""
    if isinstance(value, str):
        def repl(m: re.Match) -> str:
            default = m.group(2) if m.group(2) is not None else ""
            return os.environ.get(m.group(1), default)
        return _ENV_RE.sub(repl, value)
    if isinstance(value, dict):
        return {k: _resolve_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_env(v) for v in value]
    return value


# directory_type 별 catalog 필드 → LDAP 속성 기본 매핑
_ATTR_PRESETS: dict[str, dict[str, str]] = {
    "openldap": {
        "username": "uid",
        "email": "mail",
        "first_name": "givenName",
        "last_name": "sn",
        "department": "departmentNumber",
        "organization": "o",
        "phone": "telephoneNumber",
        # 생년월일(YYYYMMDD). SCHAC 보조 스키마의 사실상 표준 속성.
        # 조직에 따라 dateOfBirth 등으로 attributes.birth_date 오버라이드 가능.
        # SCHAC 스키마가 없는 기본 OpenLDAP 서버에서는 스키마 검사로 요청에서 제외되고(WARNING)
        # 동기화는 계속된다(생년월일 없음 → 신규 추가만 건너뜀). ldap_client._select_known_attributes 참고.
        "birth_date": "schacDateOfBirth",
    },
    "active_directory": {
        "username": "sAMAccountName",
        "email": "mail",
        "first_name": "givenName",
        "last_name": "sn",
        "department": "department",
        "organization": "company",
        "phone": "telephoneNumber",
        # AD 에는 네이티브 생년월일 속성이 없다. 보통 extensionAttribute1~15 에 적재하므로
        # 환경에 맞게 attributes.birth_date 로 지정한다(미지정 시 DOB 없음 → 신규 추가 건너뜀).
        "birth_date": "",
    },
}


def _parse_department_sources(lc: dict, attributes: dict) -> list[dict]:
    """``ldap.department.sources`` 를 정규화한다.

    미지정 시 하위호환: ``attributes.department`` 단일 속성 소스를 쓴다(기존 동작).
    각 항목은 단일 키 dict 다: ``attribute`` | ``dn_ou`` | ``group``.
    """
    fallback = [{"type": "attribute", "attribute": attributes.get("department", "department")}]
    raw_sources = ((lc.get("department") or {}).get("sources")) or []
    out: list[dict] = []
    for item in raw_sources:
        if not isinstance(item, dict) or not item:
            continue
        key = next(iter(item))
        val = item[key]
        if key == "attribute":
            out.append({"type": "attribute", "attribute": str(val)})
        elif key == "dn_ou":
            out.append({"type": "dn_ou", "index": int(val) if val is not None else 0})
        elif key == "group":
            g = val or {}
            out.append({
                "type": "group",
                "base_dn": g.get("base_dn", ""),
                "filter": g.get("filter", "(objectClass=groupOfNames)"),
                "member_attr": g.get("member_attr", "member"),  # posixGroup: memberUid
                "name_attr": g.get("name_attr", "cn"),           # 그룹명 → 부서명
                "match": (g.get("match") or "dn").lower(),       # dn(멤버=DN) | uid(멤버=username)
            })
    return out or fallback


def _bool(v, default=False) -> bool:
    """YAML 값(bool/문자열)을 bool 로 — "1/true/yes/on" 만 True, None 이면 default."""
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "on")


@dataclass
class LdapConfig:
    """LDAP 접속·검색·속성 매핑 설정(``ldap:`` 섹션)."""

    directory_type: str = "openldap"
    server_url: str = "ldap://localhost:389"
    use_ssl: bool = False
    start_tls: bool = False
    # 서버 인증서를 검증할 CA 번들(PEM). 비우면 시스템 CA 사용. 사내 CA 로 발급된 인증서면 지정 필요.
    ca_certs_file: str = ""
    bind_dn: str = ""
    bind_password: str = ""
    base_dn: str = ""
    user_filter: str = "(objectClass=inetOrgPerson)"
    page_size: int = 500
    # catalog 필드 → LDAP 속성 (프리셋 + 오버라이드 머지 결과)
    attributes: dict[str, str] = field(default_factory=dict)
    # 부서명 해소 소스(우선순위 순). 조직마다 부서 저장 위치가 달라 체인으로 시도한다.
    #   {"type":"attribute","attribute":"department"} — 사용자 속성
    #   {"type":"dn_ou","index":0}                     — 사용자 DN 의 ou 컴포넌트(0=가장 안쪽)
    #   {"type":"group", base_dn/filter/member_attr/name_attr/match} — 그룹 멤버십→그룹명
    department_sources: list[dict] = field(default_factory=list)


@dataclass
class CatalogConfig:
    """catalog REST API 접속 설정(``catalog:`` 섹션) — API 키(권장) 또는 관리자 계정.

    ``api_key`` 가 있으면 계정 로그인 대신 그 키를 쓴다(역할 관리자·범위 catalog:write 로 발급). username/password 는 이전 방식.
    """

    base_url: str = "http://localhost:4600/api/v1"  # /auth, /usermgr 공통 prefix
    api_key: str = ""
    username: str = "admin"
    password: str = "admin"
    timeout: int = 30


@dataclass
class SyncConfig:
    """동기화 정책(``sync:`` 섹션) — 기본 역할·보호 계정·상태파일·대량 비활성화 가드 등."""

    default_role: str = "argus-user"
    protected_usernames: list[str] = field(default_factory=lambda: ["admin"])
    state_file: str = "./ldap-user-sync-state.json"
    reactivate_returning: bool = True
    update_existing: bool = True
    dry_run: bool = False
    # 대량 비활성화 가드: 한 번에 비활성화할 수 있는 수 = max(deactivate_always_allow,
    #   floor(LDAP-관리 active 사용자 수 × max_deactivate_ratio)). 초과하면 비활성화 전체를 보류한다.
    #   LDAP 검색이 부분 결과로 끝나도 사용자가 대량 비활성화되지 않게 하는 안전장치.
    max_deactivate_ratio: float = 0.1
    deactivate_always_allow: int = 5
    # true 면 가드를 끈다(대규모 퇴사 등 의도된 경우 1회성으로 --allow-mass-deactivation 권장)
    allow_mass_deactivation: bool = False


@dataclass
class Config:
    """전체 설정 묶음."""

    ldap: LdapConfig
    catalog: CatalogConfig
    sync: SyncConfig


def load_config(path: str | Path) -> Config:
    """YAML 설정 파일을 읽어 ``Config`` 로 변환한다(env 치환 + 속성 프리셋 머지)."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    raw = _resolve_env(raw)

    lc = raw.get("ldap", {}) or {}
    directory_type = (lc.get("directory_type") or "openldap").strip().lower()
    if directory_type not in _ATTR_PRESETS:
        logger.warning("알 수 없는 directory_type=%s — openldap 속성 프리셋을 사용합니다.", directory_type)
    preset = _ATTR_PRESETS.get(directory_type, _ATTR_PRESETS["openldap"])
    # 프리셋 위에 사용자 지정 attributes 를 덮어쓴다.
    attributes = {**preset, **(lc.get("attributes") or {})}

    ldap = LdapConfig(
        directory_type=directory_type,
        server_url=lc.get("server_url", LdapConfig.server_url),
        use_ssl=_bool(lc.get("use_ssl"), False),
        start_tls=_bool(lc.get("start_tls"), False),
        ca_certs_file=lc.get("ca_certs_file", "") or "",
        bind_dn=lc.get("bind_dn", ""),
        bind_password=lc.get("bind_password", ""),
        base_dn=lc.get("base_dn", ""),
        user_filter=lc.get("user_filter", LdapConfig.user_filter),
        page_size=int(lc.get("page_size", 500) or 500),
        attributes=attributes,
        department_sources=_parse_department_sources(lc, attributes),
    )

    cc = raw.get("catalog", {}) or {}
    catalog = CatalogConfig(
        base_url=str(cc.get("base_url", CatalogConfig.base_url)).rstrip("/"),
        api_key=str(cc.get("api_key", "") or os.environ.get("ARGUS_CATALOG_API_KEY", "") or "").strip(),
        username=cc.get("username", "admin"),
        password=cc.get("password", "admin"),
        timeout=int(cc.get("timeout", 30) or 30),
    )

    sc = raw.get("sync", {}) or {}
    sync = SyncConfig(
        default_role=sc.get("default_role", SyncConfig.default_role),
        protected_usernames=list(sc.get("protected_usernames") or ["admin"]),
        state_file=sc.get("state_file", SyncConfig.state_file),
        reactivate_returning=_bool(sc.get("reactivate_returning"), True),
        update_existing=_bool(sc.get("update_existing"), True),
        dry_run=_bool(sc.get("dry_run"), False),
        max_deactivate_ratio=float(sc.get("max_deactivate_ratio", SyncConfig.max_deactivate_ratio)),
        deactivate_always_allow=int(sc.get("deactivate_always_allow", SyncConfig.deactivate_always_allow)),
        allow_mass_deactivation=_bool(sc.get("allow_mass_deactivation"), False),
    )

    # 비밀번호·bind 자격증명은 남기지 않는다
    logger.debug("설정 로드: path=%s directory_type=%s server=%s base_dn=%s catalog=%s dry_run=%s",
                 path, directory_type, ldap.server_url, ldap.base_dn, catalog.base_url, sync.dry_run)
    return Config(ldap=ldap, catalog=catalog, sync=sync)
