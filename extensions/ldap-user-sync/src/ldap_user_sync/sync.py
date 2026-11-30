# SPDX-License-Identifier: Apache-2.0
"""동기화 엔진 — LDAP 와 catalog 를 비교해 실행 계획을 만들고(plan) 적용한다(execute).

``plan()`` 은 순수 함수(LDAP/HTTP 의존 없음)라 단위테스트가 쉽다. 비활성화는 **상태집합
(managed_state)에 있는 LDAP-관리 사용자**로 한정해 순수 local 계정을 보호한다.
"""

from __future__ import annotations

import logging
import re

from ldap_user_sync.config import SyncConfig
from ldap_user_sync.models import LdapUser, LocalUser, SyncPlan

logger = logging.getLogger(__name__)


def _norm(v) -> str:
    """None/공백을 동일하게 보기 위한 정규화."""
    return (v or "").strip()


def _initial_password(birth_date: str | None) -> str | None:
    """생년월일을 신규 사용자의 초기 비밀번호(YYYYMMDD 8자리)로 정규화한다.

    LDAP 마다 DOB 표기가 다를 수 있어(예: ``1985-03-01``, generalizedTime
    ``19850301000000Z``) 숫자만 추출해 앞 8자리를 취하고, YYYYMMDD 로서 타당한지
    (연 1900~2100·월 01~12·일 01~31) 가볍게 검증한다.

    초기 비밀번호는 사용자가 알 수 있는 값이어야 하므로(랜덤 불가), 생년월일을 쓴다.
    보안은 '최초 로그인 시 강제 변경(must_change_password)'으로 보강한다.
    값이 없거나 형식이 맞지 않으면 ``None`` 을 반환 → 호출 측에서 해당 사용자를 건너뛴다.
    """
    digits = re.sub(r"\D", "", birth_date or "")
    if len(digits) < 8:
        return None
    ymd = digits[:8]
    year, month, day = int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8])
    if not (1900 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31):
        return None
    return ymd


def _key(name: str | None) -> str:
    """username 비교 키 — 대소문자 무시(casefold).

    AD(sAMAccountName) 등은 대소문자를 구분하지 않아 ``jdoe`` → ``JDoe`` 처럼 표기만 바뀔 수 있다.
    catalog username 은 대소문자를 구분하므로 바이트 비교하면 '신규 추가(이메일 중복 409) +
    기존 계정 비활성화'가 되어 사용자가 잠긴다. 계획·상태파일·protected 비교는 모두 이 키로 한다.
    """
    return (name or "").casefold()


def _group_by_key(names) -> dict[str, list[str]]:
    """username 들을 비교 키로 묶는다(키당 원본 이름 목록, 정렬)."""
    out: dict[str, list[str]] = {}
    for n in names:
        out.setdefault(_key(n), []).append(n)
    return {k: sorted(v) for k, v in out.items()}


def plan(
    ldap_users: dict[str, LdapUser],
    local_users: list[LocalUser],
    managed_state: set[str],
    cfg: SyncConfig,
    sync_deactivated: set[str] | None = None,
    ldap_duplicates: set[str] | None = None,
) -> SyncPlan:
    """LDAP 와 local 을 비교해 추가/비활성/재활성/갱신 계획을 산출한다(순수 함수).

    ``sync_deactivated``: 이 도구가 비활성화한 username 집합(상태파일). 재활성화는 이 집합에
    한정한다 — 관리자가 의도적으로 비활성화한 계정이나 이름만 같은 local 계정을 되살리지 않기 위함.
    ``None``(구 상태파일)이면 하위호환으로 ``managed_state`` 를 기준으로 쓴다.

    ``ldap_duplicates``: LDAP 조회 단계에서 발견한 중복 username(비교 키). ``fetch_users`` 가
    같은 키의 두 번째 엔트리를 버리므로 여기서 함께 받아 충돌로 처리한다.

    username 은 대소문자 무시(``_key``)로 매칭한다. LDAP 이름이 기존 catalog 사용자와 대소문자만
    다르면 같은 사용자로 보고(추가·비활성화하지 않음) catalog username 은 그대로 둔다.
    같은 키가 LDAP 또는 catalog 안에서 둘 이상이면 어느 쪽인지 판단할 수 없으므로
    추가/비활성/재활성/갱신에서 모두 제외하고 ``conflicts`` 로 보고한다(fail-safe).
    """
    protected = {_key(n) for n in cfg.protected_usernames}
    managed = {_key(n) for n in managed_state}

    result = SyncPlan()

    # LDAP 측 키 — 대소문자만 다른 중복 엔트리 감지
    ldap_groups = _group_by_key(ldap_users)
    ldap_by_key = {k: ldap_users[v[0]] for k, v in ldap_groups.items()}
    conflicts: set[str] = set()
    for k, names in sorted(ldap_groups.items()):
        if len(names) > 1:
            conflicts.add(k)
            result.conflicts.append(f"LDAP 에 대소문자만 다른 username 중복: {names}")
    for k in sorted({_key(n) for n in (ldap_duplicates or set())}):
        if k not in conflicts:
            conflicts.add(k)
            result.conflicts.append(f"LDAP 에 같은 username 엔트리 중복: {k}")

    # catalog 측 키 — 대소문자만 다른 기존 계정이 둘 이상이면 매칭 불가
    local_groups: dict[str, list[LocalUser]] = {}
    for u in local_users:
        local_groups.setdefault(_key(u.username), []).append(u)
    for k, us in sorted(local_groups.items()):
        if len(us) > 1:
            conflicts.add(k)
            result.conflicts.append(
                f"catalog 에 대소문자만 다른 username 중복: {sorted(u.username for u in us)}")
    local_by_key = {k: us[0] for k, us in local_groups.items()}

    for msg in result.conflicts:
        logger.warning("%s — 추가/비활성/재활성/갱신에서 제외합니다.", msg)

    ldap_keys = set(ldap_by_key)
    active = {k for k, u in local_by_key.items() if u.status == "active"}
    inactive = {k for k, u in local_by_key.items() if u.status != "active"}
    excluded = protected | conflicts

    # 대소문자만 다른 매칭 — catalog username 은 바꾸지 않고 기록만 남긴다.
    for k in sorted((ldap_keys & set(local_by_key)) - excluded):
        lname, cname = ldap_by_key[k].username, local_by_key[k].username
        if lname != cname:
            logger.info("LDAP username '%s' 를 catalog 사용자 '%s' 와 같은 사용자로 매칭"
                        "(대소문자만 다름, catalog username 은 유지)", lname, cname)

    # 추가: LDAP 에 있고 local 에 전혀 없는 사용자. 이메일이 없으면 생성할 수 없으므로 건너뛴다.
    for k in sorted(ldap_keys - set(local_by_key) - excluded):
        lu = ldap_by_key[k]
        if not _norm(lu.email):
            result.add_skipped_no_email.append(lu.username)
            logger.warning("추가 건너뜀(이메일 없음): %s", lu.username)
            continue
        result.to_add.append(lu)

    # 비활성화: 과거 LDAP-관리(managed_state)였고 아직 active 인데 지금 LDAP 에서 사라진 사용자
    #   → 순수 local 계정(managed_state 에 없음)은 절대 대상이 되지 않는다.
    for k in sorted((managed & active) - ldap_keys - excluded):
        result.to_deactivate.append(local_by_key[k])

    # 대량 비활성화 가드 — LDAP 이 비었거나 비정상적으로 많은 사용자가 한 번에 사라지면 보류.
    if result.to_deactivate and not cfg.allow_mass_deactivation:
        base = len((managed & active) - protected)
        allowed = max(cfg.deactivate_always_allow, int(base * cfg.max_deactivate_ratio))
        n = len(result.to_deactivate)
        reason = None
        if not ldap_users:
            reason = f"LDAP 사용자 0명 조회 — 비활성화 대상 {n}명 전체 보류"
        elif n > allowed:
            reason = (f"비활성화 대상 {n}명이 허용치 {allowed}명(관리 사용자 {base}명 × "
                      f"{cfg.max_deactivate_ratio:g}, 최소 {cfg.deactivate_always_allow})을 초과 — 전체 보류")
        if reason:
            result.deactivation_blocked, result.to_deactivate = result.to_deactivate, []
            result.guard_reason = reason

    # 재활성화: LDAP 에 다시 나타난 비활성 사용자 중 '이 도구가 비활성화한' 계정만
    if cfg.reactivate_returning:
        reactivatable = {_key(n) for n in (sync_deactivated if sync_deactivated is not None else managed_state)}
        for k in sorted((ldap_keys & inactive & reactivatable) - excluded):
            result.to_reactivate.append(local_by_key[k])

    # 갱신: 기존 active 사용자의 부서/조직이 LDAP 과 다르면 반영
    if cfg.update_existing:
        for k in sorted((ldap_keys & active) - excluded):
            lu = ldap_by_key[k]
            cur = local_by_key[k]
            changed: dict = {}
            if _norm(lu.department) and _norm(lu.department) != _norm(cur.department):
                changed["department"] = lu.department
            if _norm(lu.organization) and _norm(lu.organization) != _norm(cur.organization):
                changed["organization"] = lu.organization
            if changed:
                result.to_update.append((cur, changed))

    # 다음 상태집합 = 기존 managed ∪ 이번에 본 LDAP 사용자(protected 제외). 비교 키로 저장한다.
    result.next_state = (managed | ldap_keys) - protected
    logger.debug("동기화 계획: add=%d deactivate=%d reactivate=%d update=%d blocked=%d conflicts=%d "
                 "no_email=%d next_state=%d", len(result.to_add), len(result.to_deactivate),
                 len(result.to_reactivate), len(result.to_update), len(result.deactivation_blocked),
                 len(result.conflicts), len(result.add_skipped_no_email), len(result.next_state))
    return result


def execute(client, plan_: SyncPlan, cfg: SyncConfig) -> dict:
    """계획을 catalog API 로 실제 적용한다. 반환: 액션별 성공 건수 리포트.

    ``client`` 는 ``CatalogClient`` 호환 객체(add_user/deactivate_user/activate_user/update_user).
    액션 하나의 실패는 ``errors`` 로 세고 나머지는 계속 적용한다. ``skipped`` = 생년월일이 없어
    추가하지 못한 수, ``deactivated_usernames``/``reactivated_usernames`` 는 상태파일 갱신용.
    """
    report = {"added": 0, "skipped": 0, "deactivated": 0, "reactivated": 0, "updated": 0, "errors": 0,
              # 상태파일의 '도구가 비활성화한 계정' 집합 갱신용
              "deactivated_usernames": [], "reactivated_usernames": []}

    for u in plan_.to_add:
        # 초기 비밀번호 = 생년월일(YYYYMMDD). 누락/형식 불량이면 추가를 건너뛴다.
        initial_pw = _initial_password(u.birth_date)
        if initial_pw is None:
            report["skipped"] += 1
            logger.warning("추가 건너뜀(생년월일 없음/형식 오류): %s", u.username)
            continue
        try:
            # must_change_password=True → 최초 로그인 시 강제 비밀번호 변경
            client.add_user(u, cfg.default_role, initial_pw, must_change_password=True)
            report["added"] += 1
            logger.info("추가: %s (%s, 초기비번=생년월일·최초 로그인 시 변경)", u.username, u.department or "-")
        except Exception as e:
            report["errors"] += 1
            logger.error("추가 실패: %s — %s", u.username, e)

    for cur in plan_.to_deactivate:
        try:
            if client.deactivate_user(cur.id):
                report["deactivated"] += 1
                report["deactivated_usernames"].append(cur.username)
                logger.info("비활성화: %s", cur.username)
        except Exception as e:
            report["errors"] += 1
            logger.error("비활성화 실패: %s — %s", cur.username, e)

    for cur in plan_.to_reactivate:
        try:
            client.activate_user(cur.id)
            report["reactivated"] += 1
            report["reactivated_usernames"].append(cur.username)
            logger.info("재활성화: %s", cur.username)
        except Exception as e:
            report["errors"] += 1
            logger.error("재활성화 실패: %s — %s", cur.username, e)

    for cur, fields in plan_.to_update:
        try:
            client.update_user(cur.id, fields)
            report["updated"] += 1
            logger.info("갱신: %s %s", cur.username, fields)
        except Exception as e:
            report["errors"] += 1
            logger.error("갱신 실패: %s — %s", cur.username, e)

    logger.info("동기화 적용 완료: added=%d skipped=%d deactivated=%d reactivated=%d updated=%d errors=%d",
                report["added"], report["skipped"], report["deactivated"], report["reactivated"],
                report["updated"], report["errors"])
    return report


def next_sync_deactivated(
    prev: set[str] | None,
    managed_state: set[str],
    local_users: list[LocalUser],
    report: dict | None,
) -> set[str]:
    """다음 상태파일에 저장할 '이 도구가 비활성화한 계정' 집합을 계산한다.

    - 이번에 비활성화한 계정은 추가, 재활성화한 계정은 제거.
    - 그 사이 관리자가 수동으로 다시 활성화한 계정(현재 active)은 제거.
    - 구 상태파일(``prev is None``)이면 '관리 대상이면서 현재 비활성'인 계정으로 시작한다
      (과거 버전은 이 정보를 저장하지 않았으므로 기존 재활성화 동작을 최대한 보존).
    """
    # plan() 과 동일하게 대소문자 무시 비교 키로 다룬다(상태파일도 키로 저장).
    inactive_now = {_key(u.username) for u in local_users if u.status != "active"}
    managed = {_key(n) for n in managed_state}
    base = {_key(n) for n in prev} if prev is not None else (managed & inactive_now)
    deact = {_key(n) for n in (report or {}).get("deactivated_usernames", [])}
    react = {_key(n) for n in (report or {}).get("reactivated_usernames", [])}
    return ((base & inactive_now) | deact) - react
