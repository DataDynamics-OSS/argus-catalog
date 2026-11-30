# SPDX-License-Identifier: Apache-2.0
"""ldap-user-sync — OpenLDAP/Active Directory ↔ Argus Catalog 사용자 동기화 배치 CLI.

LDAP 을 사용자 원천(source of truth)으로 삼아:
- LDAP 에 새로 생긴 사용자를 catalog 에 추가(부서 정보 포함)
- LDAP 에서 사라진 사용자(단, 이 도구가 관리하던 LDAP 출신만)를 catalog 에서 비활성화

모든 변경은 catalog REST API 를 관리자 권한으로 호출해 수행하며, 토큰 만료는 자동 갱신한다.
"""

__version__ = "1.0.0"
