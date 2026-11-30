# SPDX-License-Identifier: Apache-2.0
"""LDAP 커넥터 — OpenLDAP/Active Directory 사용자를 읽어 ``LdapUser`` 로 매핑한다.

``ldap3`` 를 사용(순수 파이썬, 시스템 라이브러리 불요). 설정의 ``attributes`` 매핑
(catalog 필드 → LDAP 속성)에 따라 엔트리를 변환하며, paged search 로 대량 사용자도 처리한다.
``username`` 이 없는 엔트리는 동기화 키가 없으므로 skip 한다. ``email`` 만 빈 엔트리는
'LDAP 에 존재'로 유지한다(빼면 기존 사용자가 비활성화됨) — 신규 추가만 계획 단계에서 건너뛴다.
username 은 대소문자 무시로 중복을 감지하며, 중복 엔트리는 첫 엔트리만 남기고 호출 측에 알린다.
"""

from __future__ import annotations

import logging

from ldap3 import ALL, SUBTREE, Connection, Server, Tls
import ssl

from ldap_user_sync.config import LdapConfig
from ldap_user_sync.models import LdapUser

logger = logging.getLogger(__name__)


def _first(values) -> str | None:
    """ldap3 속성 값(보통 리스트)에서 첫 문자열을 꺼낸다."""
    if values is None:
        return None
    if isinstance(values, (list, tuple)):
        return str(values[0]) if values else None
    s = str(values)
    return s or None


def _dn_ous(dn: str | None) -> list[str]:
    """DN 에서 ``ou=`` 컴포넌트 값을 안쪽→바깥쪽 순서로 추출한다.

    예: ``uid=alice,ou=Eng,ou=people,dc=ex,dc=com`` → ``["Eng", "people"]`` (index 0=Eng).
    참고: 콤마 이스케이프(``\\,``)가 포함된 DN 은 단순 분리라 정확하지 않을 수 있다(드묾).
    """
    if not dn:
        return []
    out: list[str] = []
    for rdn in dn.split(","):
        key, sep, val = rdn.partition("=")
        if sep and key.strip().lower() == "ou":
            out.append(val.strip())
    return out


def resolve_department(
    dn: str | None, attrs: dict, username: str, sources: list[dict],
) -> str | None:
    """부서명을 소스 우선순위대로 시도해 첫 번째로 값이 나오는 것을 반환한다.

    ``group`` 소스는 ``src["_index"]``(member→그룹명 사전, 사전 로드)를 사용한다.
    """
    for src in sources:
        t = src.get("type")
        if t == "attribute":
            v = _first(attrs.get(src["attribute"]))
            if v:
                return v
        elif t == "dn_ou":
            ous = _dn_ous(dn)
            i = src.get("index", 0)
            if 0 <= i < len(ous):
                return ous[i]
        elif t == "group":
            idx = src.get("_index", {})
            key = (dn or "").lower() if src.get("match") == "dn" else (username or "").lower()
            v = idx.get(key)
            if v:
                return v
    return None


def _check_search_result(conn: Connection, what: str) -> None:
    """검색 종료 후 결과 코드를 확인한다 — 0(success) 이 아니면 부분 결과로 보고 중단.

    paged search 가 size/time limit·busy·중간 오류로 끝나면 생성기는 조용히 종료될 수 있다.
    부분 목록으로 진행하면 누락된 사용자가 대량 비활성화되므로 반드시 실패로 처리한다.
    """
    res = conn.result or {}
    code = res.get("result", 0)
    if code != 0:
        raise RuntimeError(
            f"LDAP {what} 검색이 완전히 끝나지 않았습니다(result={code} "
            f"{res.get('description')}: {res.get('message')}). 부분 결과로는 동기화하지 않습니다."
        )


def _build_group_index(conn: Connection, src: dict) -> dict[str, str]:
    """그룹을 검색해 ``{멤버값(소문자): 그룹명}`` 사전을 만든다(부서=그룹명).

    멤버값은 ``match`` 에 따라 사용자 DN(groupOfNames.member) 또는 username(posixGroup.memberUid).
    한 멤버가 여러 그룹이면 첫 그룹을 채택한다.
    """
    idx: dict[str, str] = {}
    keys = _result_keys(conn, [src["member_attr"], src["name_attr"]])  # 별칭/OID 매핑 대응
    entries = conn.extend.standard.paged_search(
        search_base=src["base_dn"],
        search_filter=src["filter"],
        search_scope=SUBTREE,
        attributes=[src["member_attr"], src["name_attr"]],
        paged_size=500,
        generator=True,
    )
    for entry in entries:
        if entry.get("type") != "searchResEntry":
            continue
        a = _mapped_attributes(entry.get("attributes", {}), keys)
        name = _first(a.get(src["name_attr"]))
        if not name:
            continue
        members = a.get(src["member_attr"]) or []
        if not isinstance(members, (list, tuple)):
            members = [members]
        for m in members:
            idx.setdefault(str(m).lower(), name)  # 첫 그룹 우선
    _check_search_result(conn, f"그룹({src['base_dn']})")
    return idx


# catalog(usermgr) 스키마의 필드 최대 길이(backend/app/usermgr/schemas.py UserAddRequest·
# UserModifyRequest 및 models.ArgusUser 컬럼). 초과 값은 422 로 거부돼 해당 사용자가 매 실행마다
# 실패하므로, LDAP 값을 매핑 단계에서 잘라(WARNING) 계획 비교도 잘린 값 기준으로 안정되게 한다.
_FIELD_MAX_LEN: dict[str, int] = {
    "first_name": 100,
    "last_name": 100,
    "department": 100,
    "organization": 100,
    "phone": 30,
}
_USERNAME_MAX_LEN = 100
_EMAIL_MAX_LEN = 255

# username/email 은 동기화 키·필수 필드라 스키마에 없으면 진행할 수 없다(나머지는 선택 속성).
_REQUIRED_FIELDS = ("username", "email")


def _clamp(field_key: str, value: str | None, username: str) -> str | None:
    """``value`` 가 catalog 최대 길이를 넘으면 잘라서 반환한다(WARNING 로그)."""
    limit = _FIELD_MAX_LEN.get(field_key)
    if value is None or limit is None or len(value) <= limit:
        return value
    logger.warning("LDAP 값이 catalog 최대 길이(%d)를 초과해 잘라냅니다: user=%s field=%s len=%d",
                   limit, username, field_key, len(value))
    return value[:limit]


def _schema_attribute_types(conn: Connection):
    """서버 스키마의 attributeTypes(대소문자·별칭 무시 조회 가능) — 스키마를 못 읽었으면 None."""
    schema = getattr(getattr(conn, "server", None), "schema", None)
    types = getattr(schema, "attribute_types", None) if schema is not None else None
    return types or None


def _select_known_attributes(
    conn: Connection, wanted: list[str], required: set[str],
) -> list[str]:
    """서버 스키마에 정의된 속성만 남긴다.

    ldap3 는 스키마를 읽은 연결(get_info=ALL)에서 스키마에 없는 속성을 요청하면 검색 전체를
    ``LDAPAttributeError`` 로 중단한다. 비표준 보조 스키마 속성(예: OpenLDAP 프리셋의
    ``schacDateOfBirth``)이 없는 서버에서 매 실행이 실패하지 않도록, 선택 속성은 WARNING 후
    제외하고 계속한다(그 필드는 값 없음으로 처리). 필수 속성(username/email)이 없으면 설정 오류로
    명확히 실패한다. 스키마를 읽지 못한 경우(권한 등)는 검사 없이 그대로 요청한다.
    """
    types = _schema_attribute_types(conn)
    if types is None:
        return wanted
    kept: list[str] = []
    for attr in wanted:
        base = attr.split(";", 1)[0]  # 옵션 태그(;lang-ko 등)는 제외하고 검사
        if base in types:
            kept.append(attr)
        elif attr in required:
            raise RuntimeError(
                f"LDAP 서버 스키마에 필수 속성 '{attr}' 이(가) 없습니다 — "
                "ldap.attributes 의 username/email 매핑을 확인하세요."
            )
        else:
            logger.warning("LDAP 서버 스키마에 없는 속성 '%s' 는 요청에서 제외합니다"
                           "(해당 필드는 값 없음 — ldap.attributes 로 다른 속성을 지정 가능).", attr)
    return kept


def _result_keys(conn: Connection, attrs: list[str]) -> dict[str, list[str]]:
    """설정에 쓴 속성 이름 → 검색 결과에서 찾아볼 키 후보(소문자, 정식 이름 우선).

    서버는 별칭(``userid``·``gn``)이나 OID 로 요청해도 결과를 스키마의 정식 이름(``uid``·
    ``givenName``)으로 돌려줄 수 있다. 설정 이름 그대로 결과를 찾으면 값이 조용히 사라지므로
    (username 별칭 → 사용자 0명), 스키마로 정식 이름·모든 별칭·OID 를 후보로 만든다. 옵션 태그
    (``;lang-ko``)는 유지한다. 스키마를 읽지 못했으면 설정 이름(대소문자 무시)만 쓴다.
    """
    types = _schema_attribute_types(conn)
    out: dict[str, list[str]] = {}
    for attr in attrs:
        base, sep, opts = attr.partition(";")
        names: list[str] = []
        if types is not None:
            try:
                at = types[base]
            except Exception:  # noqa: BLE001 — 스키마에 없는 이름(선택 속성 제외 후엔 드묾)
                at = None
            names = list(getattr(at, "name", None) or [])
            oid = getattr(at, "oid", None)
            if oid:
                names.append(oid)
        cands: list[str] = []
        for n in [*names, base]:
            k = (str(n) + sep + opts).lower()
            if k not in cands:
                cands.append(k)
        out[attr] = cands
    return out


def _mapped_attributes(entry_attrs: dict, keys: dict[str, list[str]]) -> dict:
    """엔트리 속성을 '설정에 쓴 속성 이름' 키로 다시 매핑한다(대소문자·별칭·OID 무시)."""
    lowered = {str(k).lower(): v for k, v in (entry_attrs or {}).items()}
    out: dict = {}
    for attr, cands in keys.items():
        for k in cands:
            if k in lowered:
                out[attr] = lowered[k]
                break
    return out


def _connect(cfg: LdapConfig) -> Connection:
    """LDAP 서버에 연결·bind 한 Connection 을 반환한다(StartTLS 는 bind 전에).

    StartTLS·bind 실패는 RuntimeError. 스키마를 읽기 위해 ``get_info=ALL`` 로 연결한다.
    """
    logger.debug("LDAP 연결 시도: server=%s ssl=%s starttls=%s bind_dn_set=%s",
                 cfg.server_url, cfg.use_ssl, cfg.start_tls, bool(cfg.bind_dn))
    tls = None
    if cfg.use_ssl or cfg.start_tls:
        # 서버 인증서는 항상 검증한다(CERT_REQUIRED). 사내 CA 면 ca_certs_file 로 CA 번들을 지정.
        tls = Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=cfg.ca_certs_file or None)
    server = Server(cfg.server_url, use_ssl=cfg.use_ssl, get_info=ALL, tls=tls)
    conn = Connection(
        server,
        user=cfg.bind_dn or None,
        password=cfg.bind_password or None,
        auto_bind=False,
        # 검색 오류(size/time limit·busy 등)를 조용한 생성기 종료가 아니라 예외로 받는다.
        raise_exceptions=True,
    )
    # StartTLS 는 반드시 bind '전'에 — 그래야 bind DN·비밀번호가 암호화된 채널로 전송된다.
    conn.open()
    if cfg.start_tls and not conn.start_tls():
        raise RuntimeError(f"LDAP StartTLS 실패: {conn.result}")
    if not conn.bind():
        raise RuntimeError(f"LDAP bind 실패: {conn.result}")
    logger.info("LDAP bind 성공: %s (tls=%s)", cfg.server_url,
                "ssl" if cfg.use_ssl else ("starttls" if cfg.start_tls else "none"))
    return conn


def fetch_users(cfg: LdapConfig, duplicates: set[str] | None = None) -> dict[str, LdapUser]:
    """LDAP 에서 사용자를 읽어 ``{username: LdapUser}`` 로 반환한다.

    ``duplicates`` 를 넘기면 대소문자 무시로 같은 username 을 가진 엔트리가 둘 이상일 때 그 비교 키
    (casefold)를 채운다. 조용히 덮어쓰지 않고 첫 엔트리만 남기며, ``sync.plan`` 이 해당 사용자를
    모든 액션에서 제외하도록 그대로 넘겨야 한다.
    """
    attr_map = cfg.attributes
    # 요청 속성: 기본 필드 매핑 + 부서 'attribute' 소스가 참조하는 속성.
    #   값이 빈 매핑(예: AD birth_date 미지정)은 LDAP 검색에서 제외한다.
    wanted = {v for k, v in attr_map.items() if k != "department" and v}
    wanted |= {s["attribute"] for s in cfg.department_sources if s.get("type") == "attribute"}
    wanted_attrs = sorted(wanted)
    required = {attr_map[k] for k in _REQUIRED_FIELDS if attr_map.get(k)}

    logger.debug("LDAP 사용자 검색 준비: base_dn=%s filter=%s attrs=%s",
                 cfg.base_dn, cfg.user_filter, wanted_attrs)
    conn = _connect(cfg)
    users: dict[str, LdapUser] = {}
    seen: dict[str, str] = {}  # 비교 키(casefold) → 처음 본 엔트리 DN
    dups: set[str] = set()
    skipped = 0
    no_email = 0
    try:
        wanted_attrs = _select_known_attributes(conn, wanted_attrs, required)
        result_keys = _result_keys(conn, wanted_attrs)
        # 그룹 소스가 있으면 멤버→그룹명 인덱스를 미리 1회 로드.
        for src in cfg.department_sources:
            if src.get("type") == "group":
                src["_index"] = _build_group_index(conn, src)
                logger.info("그룹 인덱스 로드: %d개 멤버(%s)", len(src["_index"]), src["base_dn"])

        entries = conn.extend.standard.paged_search(
            search_base=cfg.base_dn,
            search_filter=cfg.user_filter,
            search_scope=SUBTREE,
            attributes=wanted_attrs,
            paged_size=cfg.page_size,
            generator=True,
        )
        for entry in entries:
            if entry.get("type") != "searchResEntry":
                continue
            # 결과 키(서버 정식 이름)를 설정의 속성 이름으로 정규화 — 별칭/OID/대소문자 매핑 지원.
            attrs = _mapped_attributes(entry.get("attributes", {}), result_keys)

            def g(field_key: str) -> str | None:
                ldap_attr = attr_map.get(field_key)
                return _first(attrs.get(ldap_attr)) if ldap_attr else None

            username = g("username")
            email = g("email")
            if not username:
                skipped += 1
                logger.debug("LDAP 엔트리 skip(username 누락): %s", entry.get("dn"))
                continue
            if len(username) > _USERNAME_MAX_LEN:
                # username 은 동기화 키라 잘라서 쓸 수 없다(다른 사용자와 충돌 위험) — skip.
                skipped += 1
                logger.warning("LDAP 엔트리 skip(username 이 catalog 최대 길이 %d 초과): %s",
                               _USERNAME_MAX_LEN, entry.get("dn"))
                continue
            if email and len(email) > _EMAIL_MAX_LEN:
                # 잘린 이메일은 유효하지 않으므로 '이메일 없음'으로 취급(존재 유지, 신규 추가만 불가).
                logger.warning("LDAP 이메일이 catalog 최대 길이(%d) 초과 — 이메일 없음으로 처리: %s",
                               _EMAIL_MAX_LEN, entry.get("dn"))
                email = None
            key = username.casefold()
            if key in seen:
                dups.add(key)
                logger.warning("LDAP username 중복(대소문자 무시): %s — %s 와 충돌, 첫 엔트리만 사용",
                               entry.get("dn"), seen[key])
                continue
            seen[key] = entry.get("dn")
            if not email:
                # 존재로 간주(비활성화 방지)하되 신규 추가는 불가 — 계획 단계에서 건너뛴다.
                no_email += 1
                logger.warning("LDAP 엔트리 이메일 없음(존재로 유지, 신규 추가 불가): %s", entry.get("dn"))

            # 부서는 소스 체인(속성→DN-OU→그룹)으로 해소 — 조직별 저장 방식 차이를 흡수.
            department = resolve_department(
                entry.get("dn"), attrs, username, cfg.department_sources
            )
            users[username] = LdapUser(
                username=username,
                email=email or "",
                first_name=_clamp("first_name", g("first_name"), username) or "",
                last_name=_clamp("last_name", g("last_name"), username) or "",
                department=_clamp("department", department, username),
                organization=_clamp("organization", g("organization"), username),
                phone=_clamp("phone", g("phone"), username),
                birth_date=g("birth_date"),
            )
        _check_search_result(conn, f"사용자({cfg.base_dn})")
    finally:
        conn.unbind()

    if duplicates is not None:
        duplicates |= dups
    logger.info("LDAP 사용자 %d명 로드(skip %d명, 이메일 없음 %d명, 중복 %d건)",
                len(users), skipped, no_email, len(dups))
    return users
