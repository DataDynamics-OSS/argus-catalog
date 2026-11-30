# SPDX-License-Identifier: Apache-2.0
"""동기화에 쓰는 도메인 모델(dataclass).

- ``LdapUser``: LDAP 에서 읽어 매핑한 사용자.
- ``LocalUser``: catalog(`/usermgr/users`)에서 읽은 기존 사용자.
- ``SyncPlan``: diff 엔진이 산출한 실행 계획(추가/비활성/재활성/갱신 + 다음 상태집합).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class LdapUser:
    """LDAP 엔트리를 catalog 필드로 매핑한 사용자."""

    username: str
    # 비어 있을 수 있다("") — 기존 사용자의 존재 판정·갱신에는 쓰이고, 신규 추가만 건너뛴다.
    email: str
    first_name: str = ""
    last_name: str = ""
    department: str | None = None
    organization: str | None = None
    phone: str | None = None
    # 생년월일 원본값(LDAP 속성, 예: schacDateOfBirth=YYYYMMDD). 신규 사용자의
    # 초기 비밀번호 산출에 쓰인다. 값이 없으면 해당 사용자는 추가에서 건너뛴다.
    birth_date: str | None = None


@dataclass
class LocalUser:
    """catalog 에 이미 존재하는 사용자(목록 조회 결과)."""

    id: int
    username: str
    email: str
    status: str  # "active" | "inactive"
    department: str | None = None
    organization: str | None = None
    role: str = ""


@dataclass
class SyncPlan:
    """동기화 실행 계획. dry-run 시 이 계획만 출력하고 실제 호출은 생략한다."""

    to_add: list[LdapUser] = field(default_factory=list)
    to_deactivate: list[LocalUser] = field(default_factory=list)
    to_reactivate: list[LocalUser] = field(default_factory=list)
    # (대상 사용자, 변경할 필드 dict) — 부서/프로필 갱신
    to_update: list[tuple[LocalUser, dict]] = field(default_factory=list)
    # 이번 실행 후 저장할 LDAP-관리 username 집합(상태파일)
    next_state: set[str] = field(default_factory=set)
    # 대량 비활성화 가드에 걸려 이번에 적용하지 않은 비활성화 대상과 그 사유
    deactivation_blocked: list[LocalUser] = field(default_factory=list)
    guard_reason: str | None = None
    # username 충돌(대소문자만 다른 중복 등) 보고 — 해당 사용자는 모든 액션에서 제외됨
    conflicts: list[str] = field(default_factory=list)
    # LDAP 에 있으나 이메일이 비어 추가하지 못한 username(존재로 간주해 비활성화는 막음)
    add_skipped_no_email: list[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not (self.to_add or self.to_deactivate or self.to_reactivate or self.to_update)
