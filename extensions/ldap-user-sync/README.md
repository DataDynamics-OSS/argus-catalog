# ldap-user-sync

OpenLDAP / Active Directory 의 사용자를 **Argus Catalog** 와 동기화하는 배치 CLI 도구.

LDAP 을 사용자 원천(source of truth)으로 삼아, LDAP 의 변화에 맞춰 catalog 사용자를
**추가 / 비활성화 / 재활성화 / 부서 갱신**한다. 모든 변경은 catalog REST API 를 **관리자
권한**으로 호출해 수행하며(직접 DB 접근 없음), JWT **토큰 만료는 자동 갱신**한다.

- ✅ OpenLDAP · Active Directory 공용 (속성 매핑 프리셋)
- ✅ cron 배치(1회 실행 후 종료) · `--dry-run` 미리보기
- ✅ 부서명 해소를 **조직별로 설정**(사용자 속성 / DN의 OU / 그룹 멤버십)
- ✅ 순수 local 계정(admin 등) **오비활성화 방지** 안전장치

---

## 목차
- [동작 규칙](#동작-규칙)
- [빠른 시작](#빠른-시작)
- [설치](#설치)
- [설정 레퍼런스](#설정-레퍼런스)
- [부서명 해소](#부서명-해소-조직마다-다른-저장-위치-흡수)
- [사용법](#사용법-배치)
- [인증 · 토큰 만료 대응](#인증--토큰-만료-대응)
- [비활성화 안전장치](#비활성화-안전장치-중요)
- [트러블슈팅](#트러블슈팅)
- [테스트](#테스트)
- [구조](#구조)

---

## 동작 규칙

매 실행마다 LDAP 사용자 집합과 catalog 사용자 집합을 비교해 다음을 수행한다.

| 조건 | 동작 |
|------|------|
| LDAP 에 있고 catalog 에 없음 | **추가** (초기 비밀번호=생년월일 YYYYMMDD·최초 로그인 시 강제 변경). 생년월일 없으면 **건너뜀** |
| 과거 LDAP-관리였고 지금 LDAP 에서 사라짐 (아직 active) | **비활성화** (삭제 아님, 데이터 보존). 대량이면 **보류**(아래 가드) |
| LDAP 에 다시 나타난, **이 도구가 비활성화했던** 계정 | **재활성화** (`sync.reactivate_returning`). 관리자가 직접 비활성화한 계정은 되살리지 않음 |
| 기존 사용자의 LDAP 부서/조직이 변경됨 | **갱신** (`sync.update_existing`) |

---

## 빠른 시작

```bash
# 1) 설치
cd extensions/ldap-user-sync
python3.11 -m venv .venv
.venv/bin/pip install -e .

# 2) 설정 복사 + 시크릿 주입
cp config.example.yml config.yml
#   config.yml 의 server_url / bind_dn / base_dn / catalog.base_url 등을 환경에 맞게 수정
export LDAP_BIND_PASSWORD='ldap-bind-secret'
export ARGUS_CATALOG_API_KEY='argus_sk_...'   # 카탈로그 설정 > API 키 (역할 관리자, 범위 catalog:write)

# 3) 먼저 dry-run 으로 계획 확인 (아무것도 변경하지 않음)
.venv/bin/ldap-user-sync sync --config ./config.yml --dry-run

# 4) 실제 동기화
.venv/bin/ldap-user-sync sync --config ./config.yml
```

> 처음에는 반드시 `--dry-run` 으로 추가/비활성화 대상을 확인한 뒤 실행을 권장한다.

---

## 설치

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e .          # 또는: .venv/bin/pip install -r requirements.txt
```

의존성: `ldap3`, `requests`, `PyYAML` (Python 3.10+).

설치하면 콘솔 스크립트 `ldap-user-sync` 가 생긴다. 패키지 미설치로 직접 실행하려면
`PYTHONPATH=src python -m ldap_user_sync sync ...` 도 가능하다.

---

## 설정 레퍼런스

`config.example.yml` 을 복사해 사용한다. 시크릿은 YAML 에 평문 대신 `${ENV}` /
`${ENV:-기본값}` 으로 **환경변수 주입**을 권장한다.

### `ldap` — 디렉터리 연결/매핑

| 키 | 기본값 | 설명 |
|----|--------|------|
| `directory_type` | `openldap` | `openldap` \| `active_directory` — 속성 기본 매핑 프리셋 |
| `server_url` | `ldap://localhost:389` | LDAP URI (`ldaps://` 면 SSL) |
| `use_ssl` / `start_tls` | `false` | LDAPS / StartTLS (StartTLS 는 bind 전에 수행되어 자격증명이 암호화 채널로 전송됨) |
| `ca_certs_file` | `""` | 서버 인증서 검증용 CA 번들(PEM). 비우면 시스템 CA |
| `bind_dn` / `bind_password` | — | 검색용 bind 계정(읽기 권한이면 충분) |
| `base_dn` | — | **사용자 OU/DN** (이 하위를 SUBTREE 검색) |
| `user_filter` | `(objectClass=inetOrgPerson)` | 사용자로 볼 엔트리 필터 |
| `page_size` | `500` | paged search 페이지 크기 |
| `attributes` | 프리셋 | catalog 필드 → LDAP 속성 매핑(개별 오버라이드) |
| `department.sources` | `attributes.department` | **부서명 해소 체인**(아래 절) |

**속성 프리셋** (생략 시 `directory_type` 기준):

| catalog 필드 | OpenLDAP | Active Directory |
|---|---|---|
| username | `uid` | `sAMAccountName` |
| email | `mail` | `mail` |
| first_name / last_name | `givenName` / `sn` | `givenName` / `sn` |
| department | `departmentNumber` | `department` |
| organization | `o` | `company` |
| phone | `telephoneNumber` | `telephoneNumber` |

### `catalog` — Argus Catalog API

| 키 | 기본값 | 설명 |
|----|--------|------|
| `base_url` | `http://localhost:4600/api/v1` | `/auth` 와 `/usermgr` 의 공통 prefix |
| `api_key` | (env `ARGUS_CATALOG_API_KEY`) | **API 키(권장)** — 카탈로그 설정 > API 키에서 역할 관리자(argus-admin)·범위 `catalog:write` 로 발급. 있으면 아래 계정은 쓰지 않음 |
| `username` / `password` | `admin` | (이전 방식, 다음 릴리스에서 제거) **관리자(argus-admin) 계정** — `api_key` 가 없을 때만 |
| `timeout` | `30` | HTTP 타임아웃(초) |

### `sync` — 동기화 정책

| 키 | 기본값 | 설명 |
|----|--------|------|
| `default_role` | `argus-user` | 신규 사용자 역할 (`argus-admin`/`argus-superuser`/`argus-user`) |
| `protected_usernames` | `[admin]` | **절대 추가/비활성화 제외** 계정 |
| `state_file` | `./ldap-user-sync-state.json` | LDAP-관리 username 집합(비활성화 안전장치) |
| `reactivate_returning` | `true` | LDAP 재등장 시 비활성 계정 재활성화 |
| `update_existing` | `true` | 부서/조직 변경분 반영 |
| `dry_run` | `false` | `true` 면 계획만 출력(CLI `--dry-run` 과 동일) |
| `max_deactivate_ratio` | `0.1` | 대량 비활성화 가드: 1회 비활성화 허용치 = max(`deactivate_always_allow`, 관리 사용자 수 × 이 비율) |
| `deactivate_always_allow` | `5` | 가드와 무관하게 항상 허용하는 비활성화 수 |
| `allow_mass_deactivation` | `false` | 가드 끄기(상시 비권장 — 의도된 대규모 변경은 CLI `--allow-mass-deactivation` 1회 실행) |

> **대량 비활성화 가드**: LDAP 조회 결과가 0명이거나 비활성화 대상이 허용치를 넘으면, 그 실행의 **비활성화만 전부 보류**하고
> (추가·갱신·재활성화는 진행) 종료코드 1로 끝난다. LDAP 검색이 중간에 끊겨 부분 결과가 와도 사용자가 대량 비활성화되지 않게 하는 장치다.
> 의도된 변경(대규모 퇴사·OU 이전 등)이면 `--dry-run` 으로 대상을 확인한 뒤 `--allow-mass-deactivation` 으로 1회 실행한다.
> 또한 LDAP 검색이 오류(size/time limit 등)로 끝나면 부분 결과로 진행하지 않고 실패한다.
>
> **상태파일**: `managed_usernames`(LDAP-관리 계정)와 `deactivated_usernames`(이 도구가 비활성화한 계정)를 저장하며,
> 임시파일 작성 후 rename 으로 원자적으로 기록한다. 파일이 깨져 읽을 수 없으면 조용히 초기화하지 않고 실패한다.
> 구 형식(`deactivated_usernames` 없음)은 첫 실행에서 '관리 대상이면서 현재 비활성'인 계정으로 채워진다.

### 환경별 전체 예시

<details><summary>OpenLDAP</summary>

```yaml
ldap:
  directory_type: openldap
  server_url: ldap://ldap.example.com:389
  bind_dn: cn=readonly,dc=example,dc=com
  bind_password: ${LDAP_BIND_PASSWORD}
  base_dn: ou=people,dc=example,dc=com
  user_filter: "(objectClass=inetOrgPerson)"
catalog:
  base_url: http://catalog.example.com:4600/api/v1
  api_key: ${ARGUS_CATALOG_API_KEY}
sync:
  default_role: argus-user
  protected_usernames: [admin]
  state_file: /var/lib/ldap-user-sync/state.json
```
</details>

<details><summary>Active Directory</summary>

```yaml
ldap:
  directory_type: active_directory
  server_url: ldaps://dc1.corp.com:636
  use_ssl: true
  bind_dn: "CN=svc-catalog,OU=Service,DC=corp,DC=com"
  bind_password: ${LDAP_BIND_PASSWORD}
  base_dn: "OU=Users,DC=corp,DC=com"
  user_filter: "(&(objectClass=user)(objectCategory=person)(!(userAccountControl:1.2.840.113556.1.4.803:=2)))"
  # ↑ 마지막 절은 '비활성(disabled)' 계정 제외(선택)
catalog:
  base_url: http://catalog.corp.com:4600/api/v1
  api_key: ${ARGUS_CATALOG_API_KEY}
```
</details>

---

## 부서명 해소 (조직마다 다른 저장 위치 흡수)

부서는 조직마다 저장 위치가 달라 하나로 고정할 수 없다. `ldap.department.sources` 에 **우선순위
체인**을 정의하면, 위에서부터 시도해 **처음으로 값이 나오는 소스**를 부서로 사용한다.

| 소스 | 의미 | 예 |
|------|------|----|
| `attribute: <attr>` | 사용자 속성에서 직접 | AD `department`, OpenLDAP `departmentNumber`/`ou` |
| `dn_ou: <index>` | 사용자 DN 의 ou 컴포넌트 | `uid=a,ou=Eng,ou=people,...` → index 0 = `Eng` |
| `group: {...}` | 그룹 멤버십 → 그룹명 | `member`(=DN) 또는 `memberUid`(=username) 매칭 |

```yaml
ldap:
  department:
    sources:
      - attribute: departmentNumber          # 1순위: 사용자 속성
      - dn_ou: 0                              # 2순위: DN 의 가장 안쪽 ou
      - group:                               # 3순위: 그룹명 = 부서명
          base_dn: "ou=groups,dc=example,dc=com"
          filter: "(objectClass=groupOfNames)"   # posixGroup: (objectClass=posixGroup)
          member_attr: member                     # posixGroup: memberUid
          name_attr: cn
          match: dn                               # member=DN → dn / memberUid=username → uid
```

- 그룹 소스는 그룹을 1회 검색해 `멤버→그룹명` 인덱스를 만든 뒤 사용자별로 조회한다(추가 LDAP 쿼리 1회).
- `department` 섹션을 **생략하면** 기존처럼 `attributes.department` 단일 속성만 본다(하위호환).
- **진단 팁**: `ldapsearch` 로 사용자 한 명을 조회해 부서가 어디에 있는지 먼저 확인한다.
  ```bash
  ldapsearch -x -H ldap://host -D "cn=admin,dc=ex,dc=com" -w PASS \
    -b "ou=people,dc=ex,dc=com" "(uid=alice)" department departmentNumber ou
  ```
  값이 비어 있으면 `dn_ou` 또는 `group` 소스를 체인에 추가한다.

---

## 사용법 (배치)

```bash
# 계획만 미리보기 — 변경/상태저장 없음
ldap-user-sync sync --config ./config.yml --dry-run

# 실제 동기화
ldap-user-sync sync --config ./config.yml
```

`--dry-run` 출력 예시:

```
=== [DRY-RUN] 적용하지 않을 계획 ===
  추가    : 2명  ['bob', 'carol']
  비활성화: 1명  ['old_user']
  재활성화: 0명  []
  갱신    : 1명  ['alice']

[DRY-RUN] 변경/상태저장을 수행하지 않았습니다.
```

실행 결과 예시:

```
=== 결과 === 추가 2 · 비활성화 1 · 재활성화 0 · 갱신 1 · 오류 0
```

**종료코드**: `0` 정상(오류 0건), `1` 오류 발생 또는 실패. cron/CI 에서 성공 판정에 사용.

### cron 배치 예시 (매시 정각)

```cron
0 * * * * ARGUS_CATALOG_API_KEY=*** LDAP_BIND_PASSWORD=*** \
  /opt/ldap-user-sync/.venv/bin/ldap-user-sync sync \
  --config /etc/ldap-user-sync/config.yml >> /var/log/ldap-user-sync.log 2>&1
```

### 결과 확인

동기화 후 catalog 의 **사용자 관리** 화면 또는 API 로 확인한다.

```bash
# 관리자 토큰 발급
TOKEN=$(curl -s -X POST http://host:4600/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"***"}' | jq -r .access_token)

# 사용자 목록(부서 포함) 확인
curl -s "http://host:4600/api/v1/usermgr/users?page_size=0" \
  -H "Authorization: Bearer $TOKEN" | jq '.items[] | {username, status, department}'
```

---

## 인증 · 토큰 만료 대응

관리자 자격증명으로 `POST /auth/login` → access(8h)/refresh(7d) 토큰을 받는다. 매 API 요청 시
만료 30초 전이면 자동 refresh, refresh 도 만료면 재로그인하며, 401 응답 시 토큰을 무효화하고
1회 재시도한다. → **긴 배치 중 토큰이 만료돼도 끊김 없이** 진행된다. (관리자 권한이 없으면 403 →
"관리자 계정 필요" 오류로 즉시 중단.)

신규 사용자 비밀번호: 로컬 인증 모드에서 동기화 사용자는 카탈로그 로컬 비밀번호로 로그인해야
한다(LDAP 바인드 인증 경로 없음). 그래서 **초기 비밀번호 = 생년월일(YYYYMMDD)** 로 채우고,
계정에 `must_change_password` 를 세워 **최초 로그인 시 강제로 변경**시킨다. 사용자는 자기 생일
8자리로 한 번 로그인 → 새 비밀번호를 직접 설정한다. 생년월일은 `attributes.birth_date`
(OpenLDAP 기본 `schacDateOfBirth`)에서 읽으며, 값이 없으면 해당 사용자는 추가에서 건너뛴다
(로그·리포트의 "건너뜀" 카운트). 보안은 초기값의 비밀성이 아니라 '접근 전 강제 변경'에 의존한다.

---

## 비활성화 안전장치 (중요)

LDAP 과 무관하게 만든 순수 local 계정(예: `admin`)이 잘못 비활성화되지 않도록, 이 도구는
**상태파일**(`sync.state_file`, JSON)에 "LDAP 에서 본 적 있는 username 집합"을 누적한다.
비활성화 대상은 **그 집합에 포함된(=LDAP-관리) 사용자 중 지금 LDAP 에서 사라진 active 사용자**로만
한정된다. 또한 `protected_usernames` 계정은 어떤 경우에도 추가/비활성화되지 않는다.

> 상태파일이 없으면 빈 집합으로 시작 → **첫 실행은 추가만, 비활성화 0건**(안전 측).
> 상태파일은 보존/백업을 권장한다(삭제 시 비활성화가 초기화되어 한동안 동작하지 않음).

---

## 트러블슈팅

| 증상 | 원인/해결 |
|------|-----------|
| `LDAP bind 실패` | `bind_dn`/`bind_password`, `server_url` 확인. LDAPS 면 `use_ssl: true` |
| 사용자 0명 로드 | `base_dn`/`user_filter` 가 너무 좁거나 OU 가 틀림. `ldapsearch` 로 동일 필터 검증 |
| `권한 부족(403)` | API 키의 역할이 **관리자(argus-admin)**·범위 `catalog:write` 인지(이전 방식이면 `catalog.username` 이 argus-admin 인지) 확인 |
| `catalog 인증에 실패` | `base_url`(`/api/v1` 까지), 자격증명, 로컬 인증 모드 여부 확인 |
| 부서가 비어서 들어감 | 부서 저장 위치가 속성이 아님 → `department.sources` 에 `dn_ou`/`group` 추가 |
| TLS 인증서 오류 | 사내 CA 면 신뢰 설정 필요. (현재 기본은 인증서 검증) |
| 의도치 않은 비활성화 | `protected_usernames` 보강, 상태파일 보존 확인, 먼저 `--dry-run` |

---

## 테스트

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

순수 로직(LDAP/서버 불요) 단위테스트: diff 엔진(추가·비활성화 안전성·재활성화·부서 갱신) +
부서 해소 체인(속성/DN-OU/그룹) + 설정 파싱. 실 연동 검증은 테스트 OpenLDAP(예: docker
`osixia/openldap`)과 구동 중인 catalog 백엔드로 `--dry-run` → 실 실행 순으로 수행한다.

---

## 구조

```
src/ldap_user_sync/
  __main__.py       # CLI(배치): sync --config [--dry-run]
  config.py         # YAML 로드 + ${ENV} 치환 + 속성 프리셋 + 부서 소스 체인
  ldap_client.py    # ldap3 paged search → LdapUser, 부서 해소(속성/DN-OU/그룹)
  catalog_client.py # API 키(또는 관리자 login + 토큰 자동 refresh) + usermgr API
  state.py          # JSON 상태파일(LDAP-관리 username 집합)
  sync.py           # plan(diff, 순수함수) + execute
  models.py         # LdapUser / LocalUser / SyncPlan
tests/              # diff 엔진 + 부서 해소 단위테스트
```
