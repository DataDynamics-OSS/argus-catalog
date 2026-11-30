# SPDX-License-Identifier: Apache-2.0
"""diff 엔진(sync.plan) 단위테스트 — LDAP/HTTP 의존 없는 순수함수 검증.

핵심 안전성: 순수 local 계정(상태집합에 없는, LDAP 과 무관한 계정)은 절대 비활성화되지 않는다.
"""

from ldap_user_sync.config import SyncConfig
from ldap_user_sync.models import LdapUser, LocalUser
from ldap_user_sync.sync import _initial_password, plan


def _cfg(**kw):
    base = dict(default_role="argus-user", protected_usernames=["admin"],
               state_file="x", reactivate_returning=True, update_existing=True, dry_run=False)
    base.update(kw)
    return SyncConfig(**base)


def _ldap(username, dept=None, org=None):
    return LdapUser(username=username, email=f"{username}@ex.com", first_name="F",
                    last_name="L", department=dept, organization=org)


def _local(uid, username, status="active", dept=None, org=None):
    return LocalUser(id=uid, username=username, email=f"{username}@ex.com",
                     status=status, department=dept, organization=org, role="argus-user")


def test_add_new_ldap_user():
    ldap = {"alice": _ldap("alice", dept="Eng")}
    p = plan(ldap, [], managed_state=set(), cfg=_cfg())
    assert [u.username for u in p.to_add] == ["alice"]
    assert p.to_add[0].department == "Eng"
    assert not p.to_deactivate


def test_deactivate_only_managed_missing_from_ldap():
    # bob 은 과거 LDAP-관리(managed)였고 active 인데 지금 LDAP 에 없음 → 비활성화
    # (LDAP 이 완전히 비면 가드가 보류하므로 다른 사용자가 조회되는 정상 상황으로 구성)
    ldap = {"alice": _ldap("alice")}
    local = [_local(1, "bob"), _local(2, "alice")]
    p = plan(ldap, local, managed_state={"bob", "alice"}, cfg=_cfg())
    assert [u.username for u in p.to_deactivate] == ["bob"]
    assert p.guard_reason is None


def test_pure_local_account_never_deactivated():
    # admin 은 LDAP 과 무관(managed_state 에 없음) → LDAP 에 없어도 비활성화 금지
    ldap = {}
    local = [_local(1, "admin"), _local(2, "carol")]
    p = plan(ldap, local, managed_state=set(), cfg=_cfg())
    assert p.to_deactivate == []


def test_protected_username_excluded():
    # admin 이 managed_state 에 들어가 있어도 protected 라 비활성화 제외
    ldap = {}
    local = [_local(1, "admin")]
    p = plan(ldap, local, managed_state={"admin"}, cfg=_cfg())
    assert p.to_deactivate == []
    # protected 는 다음 상태집합에서도 빠진다
    assert "admin" not in p.next_state


def test_reactivate_returning_user():
    ldap = {"dave": _ldap("dave")}
    local = [_local(1, "dave", status="inactive")]
    p = plan(ldap, local, managed_state={"dave"}, cfg=_cfg())
    assert [u.username for u in p.to_reactivate] == ["dave"]
    assert not p.to_add  # 이미 존재하므로 추가 아님


def test_reactivate_disabled_by_config():
    ldap = {"dave": _ldap("dave")}
    local = [_local(1, "dave", status="inactive")]
    p = plan(ldap, local, managed_state={"dave"}, cfg=_cfg(reactivate_returning=False))
    assert p.to_reactivate == []


def test_update_department_change():
    ldap = {"erin": _ldap("erin", dept="Sales")}
    local = [_local(1, "erin", dept="Eng")]
    p = plan(ldap, local, managed_state={"erin"}, cfg=_cfg())
    assert len(p.to_update) == 1
    cur, fields = p.to_update[0]
    assert cur.username == "erin" and fields == {"department": "Sales"}


def test_no_update_when_department_same():
    ldap = {"erin": _ldap("erin", dept="Eng")}
    local = [_local(1, "erin", dept="Eng")]
    p = plan(ldap, local, managed_state={"erin"}, cfg=_cfg())
    assert p.to_update == []


def test_next_state_accumulates_ldap_usernames():
    ldap = {"alice": _ldap("alice"), "bob": _ldap("bob")}
    p = plan(ldap, [], managed_state={"carol"}, cfg=_cfg())
    assert p.next_state == {"alice", "bob", "carol"}


# --- 초기 비밀번호(생년월일 → YYYYMMDD) 정규화 -----------------------------

def test_initial_password_plain_yyyymmdd():
    assert _initial_password("19850301") == "19850301"


def test_initial_password_strips_separators_and_time():
    # 구분자/시간 부분이 섞여도 숫자만 추출해 앞 8자리(YYYYMMDD) 사용
    assert _initial_password("1985-03-01") == "19850301"
    assert _initial_password("19850301000000Z") == "19850301"


def test_initial_password_missing_or_invalid_returns_none():
    assert _initial_password(None) is None
    assert _initial_password("") is None
    assert _initial_password("1985") is None        # 너무 짧음
    assert _initial_password("19851301") is None     # 월 13 → 무효
    assert _initial_password("19850300") is None     # 일 00 → 무효
