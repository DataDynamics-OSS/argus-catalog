# SPDX-License-Identifier: Apache-2.0
"""안전장치 회귀 테스트 — 대량 비활성화 가드, 재활성화 범위, 상태파일 원자 저장."""

import json

import pytest

from ldap_user_sync.config import SyncConfig
from ldap_user_sync.models import LdapUser, LocalUser
from ldap_user_sync.state import load_state, load_sync_deactivated, save_state
from ldap_user_sync.sync import next_sync_deactivated, plan


def _cfg(**kw):
    return SyncConfig(**{"protected_usernames": ["admin"], **kw})


def _ldap(name):
    return LdapUser(username=name, email=f"{name}@ex.com")


def _local(uid, name, status="active"):
    return LocalUser(id=uid, username=name, email=f"{name}@ex.com", status=status)


def _population(n):
    names = [f"u{i:03d}" for i in range(n)]
    return names, [_local(i, n_) for i, n_ in enumerate(names)]


# --- 대량 비활성화 가드 --------------------------------------------------------

def test_empty_ldap_result_blocks_all_deactivation():
    names, local = _population(3)
    p = plan({}, local, managed_state=set(names), cfg=_cfg())
    assert p.to_deactivate == []
    assert len(p.deactivation_blocked) == 3
    assert "0명" in p.guard_reason


def test_partial_ldap_result_over_ratio_is_blocked():
    # 관리 사용자 100명 중 40명이 '사라짐'(부분 결과 의심) → 허용치 max(5, 10)=10 초과 → 보류
    names, local = _population(100)
    ldap = {n: _ldap(n) for n in names[:60]}
    p = plan(ldap, local, managed_state=set(names), cfg=_cfg())
    assert p.to_deactivate == []
    assert len(p.deactivation_blocked) == 40
    assert "허용치 10명" in p.guard_reason


def test_small_departures_within_allowance_proceed():
    names, local = _population(100)
    ldap = {n: _ldap(n) for n in names[:93]}           # 7명 퇴사 ≤ 허용치 10
    p = plan(ldap, local, managed_state=set(names), cfg=_cfg())
    assert len(p.to_deactivate) == 7 and p.guard_reason is None


def test_small_population_uses_absolute_minimum():
    # 관리 사용자 10명 × 0.1 = 1 이지만 최소 허용치 5 → 4명 퇴사는 진행
    names, local = _population(10)
    ldap = {n: _ldap(n) for n in names[:6]}
    p = plan(ldap, local, managed_state=set(names), cfg=_cfg())
    assert len(p.to_deactivate) == 4 and p.guard_reason is None


def test_guard_can_be_overridden():
    names, local = _population(100)
    ldap = {n: _ldap(n) for n in names[:60]}
    p = plan(ldap, local, managed_state=set(names), cfg=_cfg(allow_mass_deactivation=True))
    assert len(p.to_deactivate) == 40 and p.guard_reason is None


def test_blocked_users_stay_in_managed_state():
    # 보류된 사용자는 다음 실행에서 다시 평가돼야 하므로 상태집합에서 빠지면 안 된다.
    names, local = _population(3)
    p = plan({}, local, managed_state=set(names), cfg=_cfg())
    assert p.next_state == set(names)


# --- 재활성화 범위 ---------------------------------------------------------------

def test_admin_deactivated_user_is_not_reactivated():
    # dave 는 LDAP 에 있지만 관리자가 의도적으로 비활성화(도구가 비활성화한 이력 없음) → 재활성화 금지
    ldap = {"dave": _ldap("dave")}
    local = [_local(1, "dave", status="inactive")]
    p = plan(ldap, local, managed_state={"dave"}, cfg=_cfg(), sync_deactivated=set())
    assert p.to_reactivate == []


def test_sync_deactivated_user_is_reactivated_on_return():
    ldap = {"dave": _ldap("dave")}
    local = [_local(1, "dave", status="inactive")]
    p = plan(ldap, local, managed_state={"dave"}, cfg=_cfg(), sync_deactivated={"dave"})
    assert [u.username for u in p.to_reactivate] == ["dave"]


def test_unmanaged_local_namesake_is_not_reactivated_with_legacy_state():
    # 구 상태파일(sync_deactivated=None) 이어도 managed 가 아닌 동명 local 계정은 되살리지 않는다.
    ldap = {"erin": _ldap("erin")}
    local = [_local(1, "erin", status="inactive")]
    p = plan(ldap, local, managed_state=set(), cfg=_cfg(), sync_deactivated=None)
    assert p.to_reactivate == []


def test_next_sync_deactivated_tracks_actions_and_manual_reactivation():
    local = [_local(1, "a", "inactive"), _local(2, "b", "active"), _local(3, "c", "inactive")]
    report = {"deactivated_usernames": ["b"], "reactivated_usernames": ["c"]}
    # prev: a(여전히 inactive → 유지), x(관리자가 수동 재활성화해 active/부재 → 제거), c(이번에 재활성화 → 제거)
    nxt = next_sync_deactivated({"a", "x", "c"}, set(), local, report)
    assert nxt == {"a", "b"}


def test_next_sync_deactivated_seeds_from_legacy_state():
    local = [_local(1, "a", "inactive"), _local(2, "b", "active")]
    assert next_sync_deactivated(None, {"a", "b"}, local, None) == {"a"}


# --- 상태파일 ----------------------------------------------------------------------

def test_state_roundtrip_and_legacy_file(tmp_path):
    f = tmp_path / "state.json"
    f.write_text(json.dumps({"managed_usernames": ["a"]}))
    assert load_state(f) == {"a"}
    assert load_sync_deactivated(f) is None          # 구 형식 → None(하위호환)
    save_state(f, {"a", "b"}, {"b"})
    assert load_state(f) == {"a", "b"}
    assert load_sync_deactivated(f) == {"b"}
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]  # 임시파일 잔존 없음


def test_corrupt_state_file_fails_instead_of_resetting(tmp_path):
    f = tmp_path / "state.json"
    f.write_text("{not json")
    with pytest.raises(RuntimeError):
        load_state(f)
