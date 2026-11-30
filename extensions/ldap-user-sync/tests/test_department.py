# SPDX-License-Identifier: Apache-2.0
"""부서 해소 체인(resolve_department) + DN ou 파싱 단위테스트 — LDAP 불요(순수 로직).

조직마다 부서 저장 위치가 다른 점을 흡수하는 우선순위 체인(속성→DN-OU→그룹)을 검증한다.
"""

from ldap_user_sync.config import _parse_department_sources
from ldap_user_sync.ldap_client import _dn_ous, resolve_department


# ---------------------------------------------------------------------------
# DN 의 ou 컴포넌트 파싱
# ---------------------------------------------------------------------------

def test_dn_ous_order_inner_to_outer():
    dn = "uid=alice,ou=Eng,ou=people,dc=ex,dc=com"
    assert _dn_ous(dn) == ["Eng", "people"]


def test_dn_ous_none():
    assert _dn_ous(None) == []
    assert _dn_ous("uid=bob,dc=ex,dc=com") == []


# ---------------------------------------------------------------------------
# 소스 체인 우선순위
# ---------------------------------------------------------------------------

def test_attribute_source_wins_first():
    sources = [
        {"type": "attribute", "attribute": "departmentNumber"},
        {"type": "dn_ou", "index": 0},
    ]
    dept = resolve_department(
        "uid=a,ou=Eng,dc=x", {"departmentNumber": ["Finance"]}, "a", sources
    )
    assert dept == "Finance"


def test_falls_back_to_dn_ou_when_attribute_empty():
    sources = [
        {"type": "attribute", "attribute": "departmentNumber"},
        {"type": "dn_ou", "index": 0},
    ]
    dept = resolve_department("uid=a,ou=Eng,ou=people,dc=x", {}, "a", sources)
    assert dept == "Eng"


def test_group_source_match_by_dn():
    sources = [
        {"type": "attribute", "attribute": "departmentNumber"},
        {"type": "group", "match": "dn",
         "_index": {"uid=a,ou=people,dc=x": "Platform"}},
    ]
    dept = resolve_department("uid=a,ou=people,dc=x", {}, "a", sources)
    assert dept == "Platform"


def test_group_source_match_by_uid():
    sources = [{"type": "group", "match": "uid", "_index": {"alice": "Sales"}}]
    dept = resolve_department("uid=alice,dc=x", {}, "alice", sources)
    assert dept == "Sales"


def test_none_when_no_source_yields():
    sources = [
        {"type": "attribute", "attribute": "departmentNumber"},
        {"type": "dn_ou", "index": 5},
        {"type": "group", "match": "dn", "_index": {}},
    ]
    assert resolve_department("uid=a,dc=x", {}, "a", sources) is None


# ---------------------------------------------------------------------------
# 설정 파싱(하위호환 + 그룹 소스 정규화)
# ---------------------------------------------------------------------------

def test_parse_default_backcompat_single_attribute():
    sources = _parse_department_sources({}, {"department": "departmentNumber"})
    assert sources == [{"type": "attribute", "attribute": "departmentNumber"}]


def test_parse_chain_with_group():
    lc = {"department": {"sources": [
        {"attribute": "department"},
        {"dn_ou": 1},
        {"group": {"base_dn": "ou=g,dc=x", "member_attr": "memberUid", "match": "uid"}},
    ]}}
    sources = _parse_department_sources(lc, {"department": "department"})
    assert sources[0] == {"type": "attribute", "attribute": "department"}
    assert sources[1] == {"type": "dn_ou", "index": 1}
    assert sources[2]["type"] == "group"
    assert sources[2]["member_attr"] == "memberUid" and sources[2]["match"] == "uid"
    assert sources[2]["name_attr"] == "cn"  # 기본값
