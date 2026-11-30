# SPDX-License-Identifier: Apache-2.0
"""스키마에 없는 속성(예: schacDateOfBirth) 비치명 처리와 catalog 길이 제한 절단 회귀 테스트."""

import logging
from types import SimpleNamespace

import pytest

from ldap_user_sync import ldap_client
from ldap_user_sync.config import LdapConfig, _ATTR_PRESETS, _parse_department_sources


class _CaseInsensitiveTypes(dict):
    """ldap3 schema.attribute_types 처럼 대소문자 무시 멤버십을 갖는 최소 대역."""

    def __contains__(self, key):
        return str(key).lower() in {k.lower() for k in self.keys()}


# 기본 OpenLDAP(core/cosine/inetorgperson) — SCHAC 미설치
_STOCK_OPENLDAP = _CaseInsensitiveTypes.fromkeys(
    ["uid", "mail", "givenName", "sn", "cn", "departmentNumber", "o", "telephoneNumber"]
)


class _FakeConn:
    def __init__(self, entries, attribute_types=None):
        self._entries = entries
        self.requested: list[str] | None = None
        self.result = {"result": 0}
        schema = SimpleNamespace(attribute_types=attribute_types) if attribute_types else None
        self.server = SimpleNamespace(schema=schema)
        self.extend = SimpleNamespace(standard=SimpleNamespace(paged_search=self._search))

    def _search(self, **kw):
        self.requested = list(kw["attributes"])
        # 실제 ldap3 와 같이 스키마에 없는 속성을 요청하면 검색 전체가 실패한다.
        types = getattr(self.server.schema, "attribute_types", None)
        if types:
            for a in self.requested:
                if a not in types:
                    raise RuntimeError(f"invalid attribute type in attribute list: {a}")
        return iter(self._entries)

    def unbind(self):
        pass


def _cfg(**overrides):
    attrs = {**_ATTR_PRESETS["openldap"], **overrides}
    return LdapConfig(server_url="ldap://x", base_dn="ou=p", attributes=attrs,
                      department_sources=_parse_department_sources({}, attrs))


def _entry(uid, **attrs):
    a = {"uid": [uid], "mail": [f"{uid}@ex.com"], "sn": ["S"]}
    a.update({k: [v] for k, v in attrs.items()})
    return {"type": "searchResEntry", "dn": f"uid={uid},ou=p", "attributes": a}


# --- L6: 비표준 속성 ---------------------------------------------------------------------

def test_stock_openldap_without_schac_does_not_abort(monkeypatch, caplog):
    conn = _FakeConn([_entry("alice", departmentNumber="Eng")], _STOCK_OPENLDAP)
    monkeypatch.setattr(ldap_client, "_connect", lambda cfg: conn)
    with caplog.at_level(logging.WARNING, logger="ldap_user_sync.ldap_client"):
        users = ldap_client.fetch_users(_cfg())
    assert users["alice"].department == "Eng"
    assert users["alice"].birth_date is None
    assert "schacDateOfBirth" not in conn.requested
    assert "uid" in conn.requested and "mail" in conn.requested
    assert any("schacDateOfBirth" in r.getMessage() for r in caplog.records)


def test_birth_date_still_requested_when_schema_has_it(monkeypatch):
    types = _CaseInsensitiveTypes(_STOCK_OPENLDAP, schacDateOfBirth=None)
    conn = _FakeConn([_entry("bob", schacDateOfBirth="19850301")], types)
    monkeypatch.setattr(ldap_client, "_connect", lambda cfg: conn)
    users = ldap_client.fetch_users(_cfg())
    assert "schacDateOfBirth" in conn.requested
    assert users["bob"].birth_date == "19850301"


def test_schema_check_is_case_insensitive_and_ignores_options(monkeypatch):
    conn = _FakeConn([_entry("carol")], _STOCK_OPENLDAP)
    kept = ldap_client._select_known_attributes(
        conn, ["UID", "mail", "cn;lang-ko", "schacDateOfBirth"], {"UID", "mail"})
    assert kept == ["UID", "mail", "cn;lang-ko"]


def test_missing_required_attribute_fails_clearly(monkeypatch):
    conn = _FakeConn([], _STOCK_OPENLDAP)
    monkeypatch.setattr(ldap_client, "_connect", lambda cfg: conn)
    with pytest.raises(RuntimeError, match="필수 속성 'sAMAccountName'"):
        ldap_client.fetch_users(_cfg(username="sAMAccountName"))


def test_no_schema_info_requests_everything(monkeypatch):
    conn = _FakeConn([_entry("dave")], attribute_types=None)
    monkeypatch.setattr(ldap_client, "_connect", lambda cfg: conn)
    ldap_client.fetch_users(_cfg())
    assert "schacDateOfBirth" in conn.requested


# --- L7: catalog 길이 제한 -----------------------------------------------------------------

def test_overlong_values_are_truncated_with_warning(monkeypatch, caplog):
    entry = _entry(
        "erin",
        telephoneNumber="+82-10-1234-5678 ext. 99999 (mobile)",   # 37자 > 30
        departmentNumber="D" * 150,
        o="O" * 120,
        givenName="G" * 101,
    )
    conn = _FakeConn([entry], _STOCK_OPENLDAP)
    monkeypatch.setattr(ldap_client, "_connect", lambda cfg: conn)
    with caplog.at_level(logging.WARNING, logger="ldap_user_sync.ldap_client"):
        u = ldap_client.fetch_users(_cfg())["erin"]
    assert u.phone == "+82-10-1234-5678 ext. 99999 (mobile)"[:30]
    assert len(u.phone) == 30
    assert u.department == "D" * 100
    assert u.organization == "O" * 100
    assert u.first_name == "G" * 100
    assert u.last_name == "S"   # 한도 이내 값은 그대로
    warned = {r.getMessage().split("field=")[1].split()[0]
              for r in caplog.records if "field=" in r.getMessage()}
    assert warned == {"phone", "department", "organization", "first_name"}


def test_overlong_username_is_skipped_and_overlong_email_treated_as_missing(monkeypatch):
    long_uid = "u" * 101
    long_mail = _entry("frank")
    long_mail["attributes"]["mail"] = ["f" * 250 + "@ex.com"]
    conn = _FakeConn([_entry(long_uid), long_mail], _STOCK_OPENLDAP)
    monkeypatch.setattr(ldap_client, "_connect", lambda cfg: conn)
    users = ldap_client.fetch_users(_cfg())
    assert long_uid not in users
    assert users["frank"].email == ""   # 존재는 유지(비활성화 방지), 신규 추가만 불가
