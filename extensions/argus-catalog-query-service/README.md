# argus-catalog-query-service

SQL 엔진의 쿼리를 **수집(저장 전용)** 하고, **배치로 lineage·관계를 추출**해 카탈로그에 채우는 상시 서비스.

## 책임 분리 (3-컴포넌트)

| 컴포넌트 | 형태 | 역할 |
|---|---|---|
| `argus-catalog-metadata-sync` | CLI/cron | 메타데이터(스키마/테이블/컬럼) 동기화 **전용**. (`--mode server` 는 deprecated) |
| **`argus-catalog-query-service`** (이 패키지) | 상시 서비스 | 쿼리 수집(저장) + 내장 배치(lineage + relationship) |
| N개 collectors | hook/agent/plugin | 엔진에서 쿼리 이벤트를 이 서비스로 push |

핵심 원칙: **수집 API 는 파싱하지 않는다.** 받은 페이로드를 query_history 에 저장만 하고 즉시
응답한다. lineage/relationship 은 내장 스케줄러 배치가 query_history 를 읽어 처리한다.

## 실행

```bash
query-service          # FastAPI + 내장 배치 스케줄러 (상시)
```

### 서비스로 실행 (bin/, config/, logs/)

설치 디렉토리에서 `config/env.sh` 에 환경변수(아래 "설정" 표)를 적고 스크립트로 띄운다. 의존 라이브러리는
`config/env.sh` 의 `PYTHON`(venv) 또는 `lib/`(`pip install --target lib -r requirements.txt`)에서 읽는다.

```bash
bin/start.sh           # 백그라운드 시작 — /health 200 확인, pid 는 logs/query-service.pid
bin/status.sh          # RUNNING/STOPPED, health, 로그 파일 (종료 코드 0 정상·1 health 실패·3 멈춤)
bin/stop.sh            # SIGTERM, STOP_TIMEOUT 초 뒤 SIGKILL
bin/restart.sh         # stop + start
bin/check-config.sh    # 설정 검사(listen·로그 파일 출력)
bin/run.sh query-service   # 전경 실행(systemd ExecStart)
```

로그는 `ARGUS_QS_LOG_FILE`(기본 `logs/argus-catalog-query-service.log`, 자정마다 회전)에, 시작 실패·트레이스백은
`logs/query-service.out` 에 남는다. systemd 는 `sudo bin/systemd/install.sh --user <실행 계정> --enable` 로
`argus-catalog-query-service.service`/`.target` 을 설치한다(`--uninstall` 로 제거).

## 수집 엔드포인트 (저장 전용)

collectors 는 아래로 쿼리 이벤트를 POST 한다. 엔진 collector 의 전송 URL 을 이 서비스로 지정한다.

| 엔진 | 엔드포인트 | collector |
|---|---|---|
| Hive | `POST /collector/hive/query` | QueryAuditHook (inputs/outputs 권위 데이터 포함) |
| Impala | `POST /collector/impala/query` | Java Agent |
| Trino | `POST /collector/trino/query` | EventListener 플러그인 (native io 포함) |
| StarRocks | `POST /collector/starrocks/query` | AuditPlugin |

배치 수동 트리거: `POST /batch/run` (스케줄러와 병행). 헬스: `GET /health`.

> **Impala 수집 경로는 플랫폼당 하나**: Java Agent(push)와 Cloudera Manager 폴러
> (`ARGUS_QS_IMPALA_CM_ENABLED`, pull)를 같은 Impala 에 함께 켜면 같은 쿼리가 두 번 저장될 수 있고
> 관계 analyzer 의 join_count 가 부풀려진다. 하나만 쓴다. 불가피하게 병행하면 Agent 의 `platformId`
> 를 `ARGUS_QS_IMPALA_CM_DATASOURCE_ID` 와 같게 맞춘다 — Agent 가 Impala 실제 query id(`queryId`)를
> 보내면 같은 id 로 자동 병합되고, 보내지 않는 구 Agent 는 "같은 datasource·SQL·사용자 + 시작시각
> ±5초" 휴리스틱으로만 병합된다(CM 폴러 기동 시 경고 로그).

> **Trino 컬럼 lineage**: EventListener 가 보내는 `output.columnLineage`(출력 컬럼별 소스 컬럼)를
> 사용한다. 이 필드가 없는 구 리스너 이벤트는 테이블 엣지만 native io 로 만들고 컬럼 매핑은 SQL
> 파서 결과를 쓴다(읽은 컬럼 목록으로 매핑을 지어내지 않음).

> **마이그레이션**: 기존에는 collectors 가 `argus-catalog-metadata-sync` 의 `/collector/*` 로
> 보냈다. 이 서비스로 전환하려면 각 collector(hook/agent/plugin)의 전송 URL 을 이 서비스
> 호스트:포트(기본 `:4620`)로 변경한다. 전환기에는 metadata-sync server 모드(deprecated)를
> 병행 운영할 수 있다.

## 배치 처리

내장 스케줄러가 `batch_interval_minutes` 마다 수행한다 (`/batch/run` 으로 즉시 실행도 가능):

1. **write-lineage** (`lineage/batch.py`): query_history 를 워터마크로 증분 읽어, write 쿼리의
   테이블/컬럼 데이터흐름을 `argus_query_lineage`/`argus_column_lineage` 에 적재.
   - source/target 은 저장된 hook 권위 io 우선(Hive `inputs/outputs_json`, Trino `inputs/output_json`),
     없으면 SQL 파싱(Impala/StarRocks).
   - 컬럼 lineage 는 순수 데이터흐름만 — **조인키(JOIN_KEY/IMPLICIT_JOIN)는 제외**(관계는 아래 담당).
2. **relationship** (`argus_relationship_analyzer` 재사용): analyze(관측치)→rollup(집계)로
   `catalog_column_relationship` 에 JOIN 키 사용관계를 적재.

## 설정 (환경변수)

DB 는 카탈로그와 동일 DB 를 본다(analyzer 와 공유). `ARGUS_DB_*` 네이밍은 analyzer 와 일치.

| 변수 | 기본 | 설명 |
|---|---|---|
| `ARGUS_DB_TYPE` / `_HOST` / `_PORT` / `_NAME` / `_USER` / `_PASSWORD` | postgresql / localhost / 5432(mariadb·mysql 은 3306) / argus_catalog / argus / argus | 카탈로그 DB (`ARGUS_DB_TYPE`: postgresql·mariadb·mysql) |
| `ARGUS_QS_HOST` / `ARGUS_QS_PORT` | 0.0.0.0 / 4620 | HTTP 바인딩 |
| `ARGUS_QS_LOG_FILE` / `ARGUS_QS_LOG_LEVEL` / `ARGUS_QS_LOG_BACKUP_COUNT` | (빈 값=콘솔) / INFO / 30 | 로그 파일(자정 회전, 보관 개수)·레벨. `config/env.sh` 기본은 `logs/argus-catalog-query-service.log` |
| `ARGUS_QS_COLLECTOR_TOKEN` | (빈 값) | 수집 엔드포인트(`POST /collector/{platform}/query`) 인증 토큰 — hook 이 `X-Argus-Collector-Token` 헤더로 보냄. 비우면 무인증(기동 시 경고) |
| `ARGUS_QS_API_TOKEN` | (빈 값) | 관리 엔드포인트(`/batch/run`, Impala 프로파일 조회·분석) 인증 토큰 — `X-API-Token` 헤더. 비우면 무인증(기동 시 경고) |
| `ARGUS_QS_STORE_QUERY_HISTORY` | true | 수집 쿼리 저장 여부(끄면 ack 만, 배치 입력 없음) |
| `ARGUS_QS_BATCH_ENABLED` / `ARGUS_QS_BATCH_INTERVAL_MINUTES` | true / 10 | 내장 배치 스케줄러 |
| `ARGUS_QS_LINEAGE_INGEST_GRACE_SEC` | 120 | lineage 배치가 수집 후 이 시간(초)이 지난 행만 처리 — 동시 적재 시 id 커밋 순서 역전으로 인한 누락 방지 |
| `ARGUS_QS_LINEAGE_RUNNING_GRACE_SEC` | 86400 | lineage 배치가 Hive RUNNING 행에서 대기하는 최대 시간(초). 초과 시 종료 이벤트 유실로 보고 건너뜀 |

## 스키마

테이블은 외부 SQL DDL(`backend/packaging/config/argus-catalog-{postgresql,mariadb}.sql`)이 전담한다.
이번 분리로 추가된 것: Hive query_history 의 `inputs_json`/`outputs_json`(hook 권위 io 보존),
`lineage_ingest_offset`(write-lineage 워터마크).

## 개발/테스트

```bash
# extensions/.venv 에 editable 설치 — argus-sql-parse 등은 PyPI 에 없는 로컬 패키지라 같은 호출에서 경로로 함께 설치
.venv/bin/python -m pip install -e ./argus-catalog-sqlglot-impala -e ./argus-sql-parse \
    -e ./argus-relationship-analyzer -e './argus-catalog-query-service[dev]'
cd argus-catalog-query-service && ../.venv/bin/python -m pytest
```

테스트는 sqlite 로 수집 저장·lineage 배치를 검증한다. relationship(analyzer)은 postgres 전용
SQL 이라 postgres 통합 환경에서 검증한다.
