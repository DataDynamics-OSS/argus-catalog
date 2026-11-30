#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""ldap-user-sync 테스트용 LDIF fixture 생성기.

이 확장은 라이브 LDAP 서버에 접속해 사용자를 읽으므로, 테스트를 하려면 먼저
LDAP(OpenLDAP)에 사용자를 적재해야 한다. 이 스크립트는 두 개의 LDIF 를 만든다.

  1) seed.ldif    — 1차 sync 의 기준(baseline) 디렉터리 상태.
                    로컬 DB(argus_users)의 실제 사용자(admin 제외)를 그대로 옮긴 것.
  2) changed.ldif — 2차 sync 검증용으로 의도적으로 변형한 상태.
                    일부 삭제(→ 비활성화), 일부 추가(→ 신규 생성), 일부 부서 변경(→ 업데이트).

값(한글 이름·부서)이 non-ASCII 이므로 RFC 2849 에 맞춰 base64(`::`)로 인코딩한다.
fixture 안정성을 위해 DB 라이브 의존 없이 시드 데이터를 코드에 내장한다
(원본은 argus_catalog.argus_users 에서 추출, admin/로컬 전용 계정은 제외).

출력 위치는 repo 의 deploy/ 디렉터리다. OpenLDAP compose
(deploy/docker-compose.infra.openldap.{seed,changed}.yml)가 이 LDIF 를 시드로 마운트한다.

사용법:
    python gen_ldif.py            # deploy/seed.ldif, deploy/changed.ldif 재생성
"""
from __future__ import annotations

import base64
from pathlib import Path

# LDAP 디렉터리 좌표 — config.example.yml 과 일치시킨다.
SUFFIX = "dc=example,dc=com"
PEOPLE_OU = f"ou=people,{SUFFIX}"
ORG_NAME = "데이터다이나믹스"

# ── 시드 사용자: argus_users 에서 추출(admin id=1 은 로컬 전용·protected 라 제외) ──
# 생년월일(birth_date, YYYYMMDD)은 테스트용 임의값. ldap-user-sync 가 이 값을
# 신규 사용자의 초기 비밀번호로 쓰고, 최초 로그인 시 강제 변경하게 한다.
# (username, first_name, last_name, department, birth_date)
SEED_USERS = [
    ("iuhong", "이안", "홍", "물류데이터팀",   "19880312"),
    ("gwjang", "건우", "장", "배송관제팀",     "19910725"),
    ("nryu",   "나연", "류", "배송관제팀",     "19930208"),
    ("sbmoon", "수빈", "문", "풀필먼트팀",     "19870619"),
    ("jhyoon", "재호", "윤", "풀필먼트팀",     "19900101"),
    ("hyseo",  "하윤", "서", "SCM팀",          "19950430"),
    ("tkoh",   "태경", "오", "SCM팀",          "19861123"),
    ("ejcho",  "은지", "조", "물류운영팀",     "19920917"),
    ("khshin", "경호", "신", "물류운영팀",     "19890205"),
    ("sypark", "서연", "박", "공정데이터팀",   "19940628"),
    ("jwlee",  "지원", "이", "공정데이터팀",   "19851014"),
    ("mskim",  "민수", "김", "품질관리팀",     "19900822"),
    ("hjkang", "현주", "강", "품질관리팀",     "19930331"),
    ("swhan",  "성우", "한", "설비기술팀",     "19880709"),
    ("yjjung", "유진", "정", "설비기술팀",     "19960215"),
    ("dhchoi", "동혁", "최", "수율분석팀",     "19870528"),
    ("jypark", "지영", "박", "수율분석팀",     "19911204"),
    ("shlee",  "상현", "이", "반도체공정팀",   "19890916"),
    ("mjkim",  "민지", "김", "반도체공정팀",   "19940703"),
]

# ── 2차 sync 검증용 변형 ──────────────────────────────────────────────
# 삭제: LDAP 에서 사라지면 → 다음 sync 에서 비활성화(deactivate) 되어야 함
REMOVE = {"nryu", "tkoh", "mjkim"}

# 추가: LDAP 신규 등장 → 신규 사용자로 생성(add) 되어야 함
# (username, first_name, last_name, department, birth_date)
ADD = [
    ("jslim",  "지수", "임", "물류데이터팀",   "19920411"),
    ("ywsong", "예원", "송", "풀필먼트팀",     "19951226"),
    ("bckwon", "보찬", "권", "품질관리팀",     "19900508"),
    ("dwyoon", "도원", "윤", "반도체공정팀",   "19931119"),
]

# 부서 변경: 기존 active 사용자의 부서가 바뀌면 → 업데이트(update) 되어야 함
# username -> new_department
UPDATE_DEPT = {
    "iuhong": "물류전략팀",
    "hyseo":  "글로벌SCM팀",
}


def email_of(username: str) -> str:
    return f"{username}@data-dynamics.io"


def _is_safe(value: str) -> bool:
    """RFC 2849 SAFE-STRING: ASCII 영역이고 선행/특수문자 없는 값만 raw 로 출력 가능."""
    try:
        value.encode("ascii")
    except UnicodeEncodeError:
        return False
    if not value:
        return True
    if value[0] in (" ", ":", "<"):
        return False
    return all(0x20 <= ord(c) <= 0x7E for c in value)


def attr(name: str, value: str) -> str:
    """LDIF attribute 한 줄. non-ASCII/비안전 값은 base64(`::`)로 인코딩."""
    if _is_safe(value):
        return f"{name}: {value}"
    encoded = base64.b64encode(value.encode("utf-8")).decode("ascii")
    return f"{name}:: {encoded}"


def person_entry(username: str, first: str, last: str, dept: str, dob: str) -> str:
    """inetOrgPerson 엔트리 한 개를 LDIF 텍스트로.

    생년월일은 SCHAC 보조 objectClass(schacPersonalCharacteristics)의
    schacDateOfBirth(YYYYMMDD) 속성에 담는다. 이 속성을 쓰려면 OpenLDAP 에
    SCHAC 스키마가 로드돼 있어야 한다(deploy/openldap-schema/schac.ldif).
    """
    cn = f"{last}{first}"  # 한글 표기 순서: 성 + 이름 (예: 홍 + 이안 → 홍이안)
    lines = [
        f"dn: uid={username},{PEOPLE_OU}",
        "objectClass: top",
        "objectClass: person",
        "objectClass: organizationalPerson",
        "objectClass: inetOrgPerson",
        "objectClass: schacPersonalCharacteristics",
        attr("uid", username),
        attr("cn", cn),
        attr("sn", last),
        attr("givenName", first),
        attr("mail", email_of(username)),
        attr("departmentNumber", dept),
        attr("o", ORG_NAME),
        attr("schacDateOfBirth", dob),
    ]
    return "\n".join(lines) + "\n"


def scaffold() -> str:
    """suffix 와 people OU — 빈 디렉터리에 바로 import 할 수 있도록 포함.
    (이미 suffix/OU 가 존재하면 해당 두 엔트리는 건너뛰면 된다.)"""
    return (
        f"dn: {SUFFIX}\n"
        "objectClass: top\n"
        "objectClass: dcObject\n"
        "objectClass: organization\n"
        f"{attr('o', ORG_NAME)}\n"
        "dc: example\n"
        "\n"
        f"dn: {PEOPLE_OU}\n"
        "objectClass: top\n"
        "objectClass: organizationalUnit\n"
        "ou: people\n"
        "\n"
    )


def build_seed() -> str:
    parts = [scaffold()]
    for username, first, last, dept, dob in SEED_USERS:
        parts.append(person_entry(username, first, last, dept, dob))
        parts.append("\n")
    return "".join(parts)


def build_changed() -> str:
    parts = [scaffold()]
    # 기존 사용자: 삭제 대상은 빼고, 부서 변경분은 반영
    for username, first, last, dept, dob in SEED_USERS:
        if username in REMOVE:
            continue
        dept = UPDATE_DEPT.get(username, dept)
        parts.append(person_entry(username, first, last, dept, dob))
        parts.append("\n")
    # 신규 사용자
    for username, first, last, dept, dob in ADD:
        parts.append(person_entry(username, first, last, dept, dob))
        parts.append("\n")
    return "".join(parts)


def main() -> None:
    # repo 루트의 deploy/ 로 출력 (OpenLDAP compose 가 시드로 마운트하는 위치)
    repo_root = Path(__file__).resolve().parents[4]
    out_dir = repo_root / "deploy"
    (out_dir / "seed.ldif").write_text(build_seed(), encoding="utf-8")
    (out_dir / "changed.ldif").write_text(build_changed(), encoding="utf-8")

    seed_n = len(SEED_USERS)
    changed_n = seed_n - len(REMOVE) + len(ADD)
    print(f"{out_dir}/seed.ldif    — {seed_n} users")
    print(f"{out_dir}/changed.ldif — {changed_n} users "
          f"(removed {len(REMOVE)}, added {len(ADD)}, dept-changed {len(UPDATE_DEPT)})")


if __name__ == "__main__":
    main()
