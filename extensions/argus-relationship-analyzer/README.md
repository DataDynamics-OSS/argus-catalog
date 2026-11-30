# argus-relationship-analyzer

실제 쿼리 워크로드의 **JOIN 키**를 분석해 "어떤 컬럼이 어떤 컬럼과 자주 함께 조인되는가"
(사용 기반 컬럼 관계)를 집계하는 **독립 배치 잡**. 데이터 흐름(lineage)과는 별개이며,
카탈로그 데이터셋 상세 "관계" 탭에 표시된다.

`argus-sql-parse`(파서) + DB 에만 의존한다 — 카탈로그 HTTP·소스 어댑터를 쓰지 않는다.

## 아키텍처 (2단계 파이프라인)
```
collector(thin) → query_history(이벤트 로그)
   │
   ├─[analyze]  워터마크 이후 이벤트 파싱(무상태·멱등) → relationship_observations
   │
   └─[rollup]   관측치 해석·집계(authoritative) → catalog_column_relationship
```
- **analyze (Stage 1)** — 순수 파싱이라 무한 스케일아웃. 파티션(플랫폼)별 워터마크로 증분 처리,
  `query_id`+컬럼쌍 UNIQUE 로 멱등(재처리 무해).
- **rollup (Stage 2)** — datasource/dataset/field 스냅샷을 캐시해 로컬에서 이름→id 해석.
  `join_count` / `explicit·implicit_count` / `distinct_users` 집계 후 관계 테이블 전체 재구축.
  관측치는 DB 에서 GROUP BY 로 사전 집계해 읽고, `first/last_seen_at` 은 관측치 `observed_at` MIN/MAX 를 쓴다(기존 `first_seen_at` 이 더 이르면 유지). 한계: 매 rollup 은 보존 기간 내 관측치 전체를 재집계한다(증분 아님) — 보존 기간으로 상한을 둔다.
  **재계산 = rollup 재실행**(reset 불필요).

설계 상세: [`design/relationship-analyzer-design.md`](../../design/relationship-analyzer-design.md)

## 설치
```bash
pip install -r requirements.txt   # argus-sql-parse(editable) + sqlalchemy + psycopg2
pip install -e .                  # 이 패키지(+ CLI 스크립트)
```

## 실행
```bash
# Stage 1 — 쿼리 이력 → 관측치 (증분)
python -m argus_relationship_analyzer analyze

# Stage 2 — 관측치 → 관계 (전체 재집계)
python -m argus_relationship_analyzer rollup

# 설치 스크립트로도 동일
argus-relationship-analyzer analyze
argus-relationship-analyzer rollup
```
보통 둘 다 주기 실행한다: analyze 를 1~5분, rollup 을 5분 간격 CronJob 으로.

## 환경변수 (DB 연결)
| 변수 | 기본값 | 설명 |
|---|---|---|
| `ARGUS_DB_TYPE` | `postgresql` | `postgresql` / `mariadb` / `mysql` (MariaDB·MySQL 은 pymysql 사용) |
| `ARGUS_DB_HOST` | `localhost` | DB 호스트 |
| `ARGUS_DB_PORT` | `5432` (mariadb·mysql `3306`) | 포트 |
| `ARGUS_DB_NAME` | `argus_catalog` | DB 이름 |
| `ARGUS_DB_USER` | `argus` | 사용자 |
| `ARGUS_DB_PASSWORD` | `argus` | 비밀번호 |
| `ARGUS_RELATIONSHIP_INGEST_GRACE_SECONDS` | `120` | analyze 안전 지연. `received_at` 이 이 시간(초) 이상 지난 이벤트만 읽고, id 순으로 처음 만난 "너무 새로운" 행에서 배치를 멈춘다(동시 적재 시 커밋 순서 ≠ id 순서로 인한 누락 방지). 최장 수집 트랜잭션보다 길게 둔다 |
| `ARGUS_RELATIONSHIP_RUNNING_GRACE_SECONDS` | `86400` | 진행 중(Hive `RUNNING`) 쿼리를 기다리는 최대 시간(초). analyze 는 성공 종료한 쿼리의 조인만 관측치로 쓰고(실패는 건너뜀), 진행 중 행 앞에서 워터마크를 멈춘다. 이 시간을 넘긴 진행 중 행은 종료 이벤트 유실로 보고 건너뛴다 |
| `ARGUS_RELATIONSHIP_OBSERVATION_RETENTION_DAYS` | `90` | 관측치 보존 기간(일). rollup 시작 시 `observed_at` 이 이보다 오래된 `relationship_observations` 를 삭제한다(`0` = 비활성). 관계 집계(`join_count` 등)는 보존 기간 내 관측 기준이며 `first_seen_at` 은 기존 값이 유지된다 |

> 파싱 실패·컬럼 길이 초과 등 **이벤트 단위** 문제는 로그 후 그 이벤트만 건너뛴다(파티션 계속 진행).
> DB 오류는 파티션 실패로 `failed_partitions` 에 남고 CLI 는 종료코드 1 로 끝난다(워터마크 유지 → 다음 실행에서 재시도).

```bash
ARGUS_DB_HOST=db.internal ARGUS_DB_PASSWORD=secret \
  python -m argus_relationship_analyzer rollup
```

## 데이터 모델
| 테이블 | 역할 |
|---|---|
| `argus_collector_*_query_history` | 이벤트 로그(읽기) — collector 가 적재 |
| `relationship_observations` | 파싱 관측치(append-only, 멱등). analyze 가 적재 |
| `relationship_ingest_offset` | analyze 워터마크(파티션=플랫폼 → last_event_id) |
| `catalog_column_relationship` | 서빙 관계(쓰기) — rollup 이 재구축, UI 가 읽음 |

> DDL: `backend/packaging/config/argus-catalog-{postgresql,mariadb}.sql`

## 배포 (k8s CronJob 예)
```yaml
# analyze — 2분 간격
schedule: "*/2 * * * *"
command: ["python", "-m", "argus_relationship_analyzer", "analyze"]
# rollup — 5분 간격
schedule: "*/5 * * * *"
command: ["python", "-m", "argus_relationship_analyzer", "rollup"]
```
연속 워커가 필요하면 analyze 를 Deployment 로 돌리며 파티션/`SKIP LOCKED` 로 다워커 확장.

## 임베드 사용 (즉시 재계산)
`argus-catalog-metadata-sync` 서버는 UI "전체 재계산" 트리거에서 이 패키지를 직접 호출한다:
```python
from argus_relationship_analyzer import AnalyzerSettings, run_analyze, run_rollup
s = AnalyzerSettings(database_url=db_url)   # DB url 직접 주입
run_analyze(s); run_rollup(s)
```

## 의존성
- `argus-sql-parse` (로컬 모노레포 패키지)
- `sqlalchemy>=2.0`, `psycopg2-binary>=2.9`
