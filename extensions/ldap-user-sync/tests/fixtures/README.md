# LDIF 테스트 fixtures

`ldap-user-sync` 는 라이브 LDAP 서버에 접속해 사용자를 읽는다. 따라서 sync 동작을
검증하려면 먼저 OpenLDAP 에 사용자를 적재한 뒤, 디렉터리 상태를 바꿔가며 sync 를
두 번 실행해 비교한다.

이 디렉터리에는 **생성기만** 둔다. 생성된 LDIF 와 이를 구동하는 OpenLDAP compose 는
repo 의 `deploy/` 에 있다 (compose 가 시드로 마운트하는 위치).

| 경로 | 의미 |
|------|------|
| `gen_ldif.py` (이 디렉터리) | LDIF 생성기. 한글 값은 RFC 2849 base64(`::`) 인코딩 |
| `deploy/seed.ldif` | 1차 sync 기준 상태. 실제 `argus_users` 19명(admin 제외) |
| `deploy/changed.ldif` | 2차 sync 상태. 3명 삭제 · 4명 추가 · 2명 부서 변경 |
| `deploy/docker-compose.infra.openldap.seed.yml` | seed.ldif 로 OpenLDAP 시드(389 개방) |
| `deploy/docker-compose.infra.openldap.changed.yml` | changed.ldif 로 OpenLDAP 시드(389 개방) |

> 한글(이름·부서) 값은 LDIF 규격상 base64(`::`)로 인코딩되어 있다. 사람이 읽으려면
> `python3 -c "import base64;print(base64.b64decode('...').decode())"` 로 디코드.

## 디렉터리 좌표 (config.example.yml 과 일치)

- suffix: `dc=example,dc=com`  (OpenLDAP 서버가 자동 생성)
- base_dn: `ou=people,dc=example,dc=com`
- admin: `cn=admin,dc=example,dc=com` / `admin`
- OpenLDAP 속성 매핑: `uid / mail / givenName / sn / departmentNumber / o`

## 검증 시나리오 (seed → changed 차이)

| 동작 | 대상 | 기대 결과 |
|------|------|-----------|
| DEACTIVATE | `nryu`, `tkoh`, `mjkim` | LDAP 에서 사라짐 → 비활성화 |
| ADD | `jslim`, `ywsong`, `bckwon`, `dwyoon` | LDAP 신규 → 신규 생성 |
| UPDATE | `iuhong`(물류데이터팀→물류전략팀), `hyseo`(SCM팀→글로벌SCM팀) | 부서 변경 반영 |

> REACTIVATE 까지 확인하려면 3차로 다시 seed 스택을 올려(삭제됐던 사용자 복귀) sync 하면
> 비활성→활성으로 복구된다.

## 사용 흐름 (compose)

두 compose 는 포트 389 를 공유하므로 **한 번에 하나만** 띄운다.

```bash
cd <repo>

# 1) seed 상태 — OpenLDAP 기동 + seed.ldif 적재
docker compose -f deploy/docker-compose.infra.openldap.seed.yml up -d

# 2) 1차 sync — 신규 19명 생성, state 파일 기록
cd extensions/ldap-user-sync
LDAP_BIND_PASSWORD=admin CATALOG_ADMIN_PASSWORD=admin \
  .venv/bin/ldap-user-sync sync --config config.yml --dry-run   # 계획 먼저 확인
LDAP_BIND_PASSWORD=admin CATALOG_ADMIN_PASSWORD=admin \
  .venv/bin/ldap-user-sync sync --config config.yml
cd -

# 3) changed 상태로 전환 (seed 내리고 changed 올림 — 포트 389 공유)
docker compose -f deploy/docker-compose.infra.openldap.seed.yml down
docker compose -f deploy/docker-compose.infra.openldap.changed.yml up -d

# 4) 2차 sync — 3명 비활성화 · 4명 추가 · 2명 부서 업데이트
cd extensions/ldap-user-sync
LDAP_BIND_PASSWORD=admin CATALOG_ADMIN_PASSWORD=admin \
  .venv/bin/ldap-user-sync sync --config config.yml
cd -

# 5) 정리
docker compose -f deploy/docker-compose.infra.openldap.changed.yml down
```

catalog DB 와 `state_file`(ldap-user-sync-state.json)은 두 스택에 걸쳐 유지되므로
비활성화 로직이 정상 성립한다.

## 재생성

시드 사용자나 변형 규칙을 바꾸려면 `gen_ldif.py` 상단의 `SEED_USERS` / `REMOVE` /
`ADD` / `UPDATE_DEPT` 를 수정한 뒤 실행한다 (출력은 `deploy/` 로 간다):

```bash
python3 gen_ldif.py
```
