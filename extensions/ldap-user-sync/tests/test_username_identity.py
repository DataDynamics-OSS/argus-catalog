# SPDX-License-Identifier: Apache-2.0
"""username 동일성 회귀 테스트 — 대소문자 무시 매칭, 중복 감지, 이메일 없는 엔트리 보존."""

from types import SimpleNamespace

from ldap_user_sync import ldap_client
from ldap_user_sync.config import LdapConfig, SyncConfig, _ATTR_PRESETS, _parse_department_sources
from ldap_user_sync.models import LdapUser, LocalUser
from ldap_user_sync.sync import next_sync_deactivated, plan


def _cfg(**kw):
    return SyncConfig(**{"protected_usernames": ["admin"], **kw})


def _ldap(name, email=None, dept=None):
    return LdapUser(username=name, email=f"{name.lower()}@ex.com" if email is None else email,
                    department=dept, birth_date="19850301")


def _local(uid, name, status="active", dept=None):
    return LocalUser(id=uid, username=name, email=f"{name.lower()}@ex.com", status=status, department=dept)


def _names(users):
    return [u.username for u in users]


# --- 대소문자만 다른 username(AD rename) ---------------------------------------------

def test_case_only_rename_matches_existing_user():
    # AD 에서 jdoe → JDoe 로 표기만 변경 — 추가(409)·비활성화(잠김) 없이 같은 사용자로 갱신
    ldap = {"JDoe": _ldap("JDoe", dept="Sales"), "bob": _ldap("bob")}
    local = [_local(1, "jdoe", dept="Eng"), _local(2, "bob")]
    p = plan(ldap, local, managed_state={"jdoe", "bob"}, cfg=_cfg())
    assert p.to_add == [] and p.to_deactivate == [] and p.conflicts == []
    assert [(cur.username, f) for cur, f in p.to_update] == [("jdoe", {"department": "Sales"})]


def test_case_only_rename_reactivates_sync_deactivated_user():
    ldap = {"JDoe": _ldap("JDoe")}
    local = [_local(1, "jdoe", status="inactive")]
    p = plan(ldap, local, managed_state={"jdoe"}, cfg=_cfg(), sync_deactivated={"jdoe"})
    assert _names(p.to_reactivate) == ["jdoe"] and p.to_add == []


def test_protected_and_state_names_are_case_insensitive():
    # protected 'admin' 은 'Admin' 으로 저장돼 있어도 보호, 상태파일의 'Bob' 은 local 'bob' 과 같은 사용자
    ldap = {"carol": _ldap("carol")}
    local = [_local(1, "Admin"), _local(2, "bob"), _local(3, "carol")]
    p = plan(ldap, local, managed_state={"ADMIN", "Bob", "carol"}, cfg=_cfg())
    assert _names(p.to_deactivate) == ["bob"]
    assert "admin" not in p.next_state
    # 상태집합은 비교 키(casefold)로 저장 — 같은 사용자가 대소문자별로 중복 누적되지 않음
    assert p.next_state == {"bob", "carol"}


def test_next_sync_deactivated_is_case_insensitive():
    local = [_local(1, "jdoe", "inactive"), _local(2, "Bob", "inactive")]
    report = {"deactivated_usernames": ["Bob"], "reactivated_usernames": []}
    assert next_sync_deactivated({"JDoe"}, set(), local, report) == {"jdoe", "bob"}


# --- 중복 감지(fail-safe) --------------------------------------------------------------

def test_ldap_case_duplicates_are_reported_and_skipped():
    ldap = {"Kim": _ldap("Kim"), "kim": _ldap("kim"), "lee": _ldap("lee")}
    local = [_local(1, "lee")]
    p = plan(ldap, local, managed_state={"kim", "lee"}, cfg=_cfg())
    assert p.to_add == [] and p.to_deactivate == []
    assert len(p.conflicts) == 1 and "Kim" in p.conflicts[0]


def test_ldap_exact_duplicates_from_fetch_are_skipped():
    # fetch_users 가 보고한 중복(첫 엔트리만 남김) — 신규 추가하지 않는다
    ldap = {"park": _ldap("park")}
    p = plan(ldap, [], managed_state=set(), cfg=_cfg(), ldap_duplicates={"Park"})
    assert p.to_add == [] and len(p.conflicts) == 1


def test_catalog_case_duplicates_are_reported_and_skipped():
    # catalog 에 jdoe/JDoe 가 둘 다 있으면 어느 쪽인지 모르므로 비활성/갱신 모두 제외
    ldap = {"other": _ldap("other")}
    local = [_local(1, "jdoe"), _local(2, "JDoe"), _local(3, "other")]
    p = plan(ldap, local, managed_state={"jdoe", "other"}, cfg=_cfg())
    assert p.to_deactivate == [] and p.to_add == []
    assert len(p.conflicts) == 1 and "JDoe" in p.conflicts[0]


# --- 이메일 없는 LDAP 엔트리 -----------------------------------------------------------

def test_present_user_without_email_is_not_deactivated_but_updated():
    ldap = {"u3": _ldap("u3", email="", dept="Sales"), "u4": _ldap("u4")}
    local = [_local(1, "u3", dept="Eng"), _local(2, "u4")]
    p = plan(ldap, local, managed_state={"u3", "u4"}, cfg=_cfg())
    assert p.to_deactivate == []
    assert [(c.username, f) for c, f in p.to_update] == [("u3", {"department": "Sales"})]


def test_new_user_without_email_is_not_added():
    p = plan({"newbie": _ldap("newbie", email="")}, [], managed_state=set(), cfg=_cfg())
    assert p.to_add == [] and p.add_skipped_no_email == ["newbie"]
    assert "newbie" in p.next_state


# --- fetch_users(가짜 ldap3 연결) ----------------------------------------------------

class _FakeConn:
    def __init__(self, entries):
        self._entries = entries
        self.result = {"result": 0}
        self.extend = SimpleNamespace(standard=SimpleNamespace(paged_search=self._search))

    def _search(self, **_kw):
        return iter(self._entries)

    def unbind(self):
        pass


def _entry(dn, uid, mail=None):
    attrs = {"uid": [uid], "cn": [uid], "sn": ["S"]}
    if mail is not None:
        attrs["mail"] = [mail] if mail else []
    return {"type": "searchResEntry", "dn": dn, "attributes": attrs}


def test_fetch_users_keeps_no_email_entries_and_reports_duplicates(monkeypatch):
    entries = [
        _entry("uid=alice,ou=p", "alice", "alice@ex.com"),
        _entry("uid=nomail,ou=p", "nomail", ""),          # 이메일 빈 값
        _entry("uid=nomail2,ou=p", "nomail2"),            # 이메일 속성 없음
        _entry("uid=Alice,ou=q", "Alice", "a2@ex.com"),   # 대소문자만 다른 중복
        _entry("uid=x,ou=p", "", "x@ex.com"),             # username 없음 → skip
    ]
    monkeypatch.setattr(ldap_client, "_connect", lambda cfg: _FakeConn(entries))
    attrs = dict(_ATTR_PRESETS["openldap"])
    cfg = LdapConfig(server_url="ldap://x", base_dn="ou=p", attributes=attrs,
                     department_sources=_parse_department_sources({}, attrs))
    dups: set[str] = set()
    users = ldap_client.fetch_users(cfg, dups)
    assert sorted(users) == ["alice", "nomail", "nomail2"]
    assert users["alice"].email == "alice@ex.com"      # 첫 엔트리 유지(덮어쓰지 않음)
    assert users["nomail"].email == "" and users["nomail2"].email == ""
    assert dups == {"alice"}
