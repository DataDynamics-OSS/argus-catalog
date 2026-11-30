# SPDX-License-Identifier: Apache-2.0
"""속성 별칭/OID/대소문자 매핑 회귀 테스트(3차 리뷰 L1).

스키마 검사는 별칭(userid·gn)·OID 를 통과시키지만 서버는 결과를 정식 이름(uid·givenName)으로
돌려준다 — 설정 이름 그대로 결과를 찾으면 값이 조용히 사라졌다(username 별칭 → 사용자 0명).
"""

from types import SimpleNamespace

from ldap3 import OFFLINE_SLAPD_2_4, Connection, Server

from ldap_user_sync import ldap_client
from ldap_user_sync.config import LdapConfig, _ATTR_PRESETS, _parse_department_sources


def _offline_types():
    server = Server("offline", get_info=OFFLINE_SLAPD_2_4)
    Connection(server)
    return server.schema.attribute_types


class _FakeConn:
    """결과를 항상 정식 이름 키로 돌려주는 서버 대역(OpenLDAP 동작)."""

    def __init__(self, entries, types):
        self._entries = entries
        self.result = {"result": 0}
        self.requested = None
        self.server = SimpleNamespace(schema=SimpleNamespace(attribute_types=types) if types else None)
        self.extend = SimpleNamespace(standard=SimpleNamespace(paged_search=self._search))

    def _search(self, **kw):
        self.requested = list(kw["attributes"])
        return iter(self._entries)

    def unbind(self):
        pass


def _entry(uid, **extra):
    a = {"uid": [uid], "mail": [f"{uid}@ex.com"], "sn": ["Last"], "givenName": ["First"],
         "departmentNumber": ["Eng"]}
    a.update(extra)
    return {"type": "searchResEntry", "dn": f"uid={uid},ou=p", "attributes": a}


def _cfg(**overrides):
    attrs = {**_ATTR_PRESETS["openldap"], "birth_date": "", **overrides}
    return LdapConfig(server_url="ldap://x", base_dn="ou=p", attributes=attrs,
                      department_sources=_parse_department_sources({}, attrs))


def _fetch(monkeypatch, cfg, types="offline", entries=None):
    conn = _FakeConn(entries or [_entry("alice")], _offline_types() if types == "offline" else types)
    monkeypatch.setattr(ldap_client, "_connect", lambda c: conn)
    return ldap_client.fetch_users(cfg)


def test_username_alias_resolves_to_canonical(monkeypatch):
    users = _fetch(monkeypatch, _cfg(username="userid"))
    assert list(users) == ["alice"]


def test_given_name_and_surname_aliases(monkeypatch):
    u = _fetch(monkeypatch, _cfg(first_name="gn", last_name="surname"))["alice"]
    assert (u.first_name, u.last_name) == ("First", "Last")


def test_oid_mapping(monkeypatch):
    users = _fetch(monkeypatch, _cfg(username="0.9.2342.19200300.100.1.1", email="0.9.2342.19200300.100.1.3"))
    assert users["alice"].email == "alice@ex.com"


def test_case_insensitive_mapping(monkeypatch):
    u = _fetch(monkeypatch, _cfg(username="UID", email="Mail"))["alice"]
    assert u.email == "alice@ex.com"


def test_department_attribute_alias(monkeypatch):
    # department 소스 속성도 같은 정규화를 거친다(결과 키가 대소문자만 달라도 OK)
    u = _fetch(monkeypatch, _cfg(department="DEPARTMENTNUMBER"))["alice"]
    assert u.department == "Eng"


def test_works_without_schema(monkeypatch):
    # 스키마를 못 읽으면 설정 이름(대소문자 무시) 그대로 찾는다
    u = _fetch(monkeypatch, _cfg(username="UID"), types=None)["alice"]
    assert u.username == "alice"


def test_option_tag_preserved():
    conn = _FakeConn([], _offline_types())
    keys = ldap_client._result_keys(conn, ["gn;lang-ko"])
    assert keys["gn;lang-ko"][0] == "givenname;lang-ko"
    mapped = ldap_client._mapped_attributes({"givenName;lang-ko": ["길동"]}, keys)
    assert mapped == {"gn;lang-ko": ["길동"]}
