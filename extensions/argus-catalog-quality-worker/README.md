# argus-catalog-quality-worker

카탈로그의 **품질 진단 대기열을 처리하는** 상시 서비스. 데이터셋 품질 탭의 "정밀 진단" 과
관리 > 데이터 품질 화면에 보이는 실행을 실제로 수행한다.

```
카탈로그(API) ──▶ 진단 대기열 ◀── 품질 워커 ──(SQL)──▶ Trino ──▶ 원본 DB · Lakehouse      (Trino 경로)
                                          └──(읽기)──▶ 원본 DB(PostgreSQL · MySQL · MariaDB · Oracle · SQL Server) (원천 직접 경로)
```

경로는 카탈로그가 실행마다 정한다. 데이터셋의 카탈로그에 Trino 연결(QUERY)이 있으면 **Trino**, 없으면 **원천 직접**이다.

## 하는 일과 하지 않는 일

- 카탈로그의 워커용 API(`/api/v1/quality/worker/*`)로 대기 실행을 가져오고, 진행을 보고하고, 결과를 제출한다.
- Trino 경로: 카탈로그가 준 SQL 을 Trino 에서 실행해 결과 행을 돌려준다. 원본 DB 에는 Trino 가 접속한다.
  Trino 주소·계정은 카탈로그의 Trino 데이터 소스 설정에서 받아 온다.
- Trino 경로의 커스텀 SQL 은 세션의 기본 카탈로그 · 스키마를 그 데이터셋의 것으로 두고 낸다 — 규칙에 테이블 이름만 적어도 된다.
- 원천 직접 경로: DB 마다 뜻이 같은 규칙(행 수 · NULL · 고유값 · 최소/최대 · 허용 값 · 컬럼 비교)은 카탈로그가 원본 방언으로 만든 집계 쿼리
  하나(`SELECT count(*), … FROM <스키마>.<테이블>` — 결과 한 행)를 내고, 실패하면 단계의 `fallback`(규칙별 쿼리)을 다시 낸다. 값의 모양을 보는
  규칙(정규식 · 날짜 형식 · 글자 깨짐 · 공백 · 논리 · 계산식)은 카탈로그가 준 읽기 쿼리(`SELECT <필요한 컬럼> FROM <스키마>.<테이블>`)를 원본 DB 에
  읽기 전용 트랜잭션으로 내고, 행을 조금씩 받으며 규칙마다의 명세를 Python 으로 계산한다(`direct.py`). 참조관계(같은 원본)는 카탈로그가 만든 조인 쿼리를 따로 낸다.
  커스텀 Python 규칙이 있으면 읽은 행(스키마의 모든 컬럼)으로 pandas DataFrame 을 만들어 `custom_checks/<module>.py` 의 `fn(df, params)` 를
  부른다 — `(passed, actual, detail)` 을 돌려주는 함수이며 판정은 플러그인이 한다. 예: `custom_checks/rental_checks.py`. 원본 접속 정보(비밀번호 포함)는 실행마다 카탈로그가
  원본 데이터 소스 설정에서 실어 보내며 로그에 남기지 않는다. 계산 값은 Trino 경로의 집계 식과 같은 모양이다.
- 프로파일 실행(`kind: PROFILE` — 품질 탭의 *프로파일 실행*)도 같은 대기열 · 같은 경로로 처리한다. 카탈로그가 준 통계 쿼리 하나
  (`SELECT count(*), count(c), count(DISTINCT c), min(c), max(c), avg(c) … FROM t`)를 내고, 실패하면 컬럼별로 다시 낸 뒤, 고유값이
  20개 이하인 컬럼만 최빈값 쿼리를 낸다. 원천 직접 경로에서도 테이블을 읽어 오지 않고 원본 DB 가 집계한다(행 수 상한과 무관).
- 위반 샘플: 결과를 제출하면 카탈로그가 실패한 규칙의 샘플 쿼리(`WHERE <위반 조건> LIMIT 5`)를 응답으로 준다. 워커는 이어서
  그 쿼리를 내 `POST /quality/worker/runs/{id}/samples` 로 보낸다(실행은 이미 끝났으므로 실패해도 로그만 남긴다). 원천 직접
  경로의 행 읽기 규칙은 읽는 동안 위반 행을 모아 결과와 함께 보낸다(원본 집계 · 참조관계 규칙은 Trino 경로처럼 이어서).
- 두 경로 모두 결과의 판정·저장은 카탈로그가 한다 — 규칙의 기준은 카탈로그 한곳에 있다. 데이터셋의 행 수도 카탈로그가
  프로파일 · 진단 결과로 갱신한다.
- **카탈로그 DB 에 붙지 않는다.** 필요한 것은 카탈로그 주소와 API 키뿐이다.
- 진단 요청을 직접 받지 않는다. 요청은 카탈로그의 대기열로만 들어온다(화면, 또는 `POST /quality/datasets/{id}/runs`).

워커 하나는 한 번에 실행 하나를 처리한다. 처리량은 워커를 여러 개 띄워 늘린다(같은 원본 데이터 소스의 진단은
카탈로그가 동시에 하나만 내준다).

## 디렉터리

| 경로 | 내용 |
|---|---|
| `bin/` | 시작·중지·상태·설정 검사 스크립트, `bin/systemd/` 유닛과 설치 스크립트 |
| `custom_checks/` | 커스텀 Python 플러그인(`<module>.py`) — 워커 관리자가 리뷰를 거친 코드만 둔다(워커가 그대로 실행) |
| `config/` | `config.yml`(구조) + `config.properties`(값) + `env.sh`(실행 환경·비밀값) |
| `src/quality_worker/` | 워커 소스 — `main`(진입점), `runner`(실행 루프), `catalog_client`, `trino_client`, `direct`(원천 직접 진단), `health`, `config` |
| `logs/` | 로그·pid 파일 (기본 `logs/argus-catalog-quality-worker.log`, 자정마다 회전) |
| `tests/` | 단위 테스트 |

## 준비

1. **API 키** — 카탈로그 설정 > API 키에서 발급한다. 범위 `catalog:write`, 역할 관리자.
   (워커용 API 가 Trino · 원본 접속 정보를 돌려주므로 관리자 역할이 필요하다. 이 API 는 API 키로만 부를 수 있고, 로그인 세션으로는 관리자도
   거절된다.) 워커 ID 는 처음 쓴 API 키에 묶인다 — 다른 API 키가 같은 `worker.id` 를 쓰면 403 이다. `worker.id` 를 고정해 두고 API
   키를 새로 발급했다면, 예전 워커를 멈추고 5분 뒤에 시작하거나 `worker.id` 를 바꾼다.
2. **Trino 연결** — 카탈로그에 Trino 데이터 소스를 등록하고, 진단할 데이터셋이 속한 카탈로그를 그 Trino 의
   "카탈로그 연결" 에 역할 QUERY 로 연결한다(원격 이름 = Trino 카탈로그 이름).
3. **원천 직접 진단**(Trino 연결이 없는 데이터셋) — 워커가 원본 DB 에 닿을 수 있어야 하고, 드라이버가 필요하다:
   `pip install 'argus-catalog-quality-worker[direct]'`(asyncpg · aiomysql, 커스텀 Python 의 pandas). 원본 계정은 읽기 권한이면 된다.
   Oracle · SQL Server 원본이 있으면 `[direct,oracle]`(python-oracledb, Oracle Client 없이 thin 모드) · `[direct,mssql]`(pymssql)도
   설치한다. 이 둘은 다음이 다르다:
   - **Oracle** — 12c 이상(`FETCH FIRST`), Service Name 또는 SID 로 접속, 읽기 전용 트랜잭션(`SET TRANSACTION READ ONLY`).
   - **SQL Server** — 데이터셋의 데이터베이스(`<db>.<schema>.<table>`)에 접속한다. 읽기 전용 트랜잭션이 없으므로 **읽기 권한만 있는
     계정**(예: `db_datareader`)을 쓴다.
   - 데이터 소스에 SSL(`ssl_enabled`)이 켜져 있으면 암호화 접속을 한다 — Oracle 은 TCPS(지갑 없이, 포트는 TCPS 리스너 포트),
     SQL Server 는 `encryption=require`. PostgreSQL · MySQL 처럼 암호화만 강제하고 서버 인증서는 검증하지 않는다.
   - 실제 DB 교차 검증: `backend/scripts/quality-direct-dialects.sh`(PostgreSQL · MySQL · Oracle · SQL Server 임시 컨테이너에 같은
     데이터를 넣고 이 워커 코드로 모든 규칙 · 프로파일 · 위반 샘플을 돌려 비교한다).
   - 원본 집계(SQL 로 원본에서 세는 검사)는 행 수 · NULL · 최신성 · 데이터 연속성만 원본에서 하고, 나머지는 행을 읽어 워커가 계산한다.
4. **Python 3.11 이상** 과 의존 라이브러리(`httpx`, `pyyaml`).

## 설정

`config/config.properties` 의 값이 `config/config.yml` 의 `${...}` 자리에 들어간다. 환경변수가 있으면 그것이 우선이다.

| 키 (`config.properties`) | 기본값 | 뜻 |
|---|---|---|
| `catalog.base_url` | `http://localhost:4600/api/v1` | 카탈로그 API 주소. env `ARGUS_CATALOG_BASE_URL` 우선 |
| `catalog.api_key` | (없음) | API 키. env `ARGUS_CATALOG_API_KEY` 우선 — `config/env.sh` 에 두는 것을 권장 |
| `catalog.timeout` | 30 | 카탈로그 요청 제한 시간(초) |
| `catalog.verify_ssl` | true | 카탈로그가 사설 인증서의 HTTPS 면 false |
| `worker.id` | `<호스트 이름>-<pid>` | 데이터 품질 화면에 보이는 워커 이름 |
| `worker.poll_seconds` | 5 | 대기열이 비었을 때 다시 확인하는 간격(초) |
| `worker.heartbeat_seconds` | 5 | 실행 중 진행 보고·취소 확인 간격(초) |
| `trino.verify_ssl` | false | Trino 인증서 검증 |
| `trino.request_timeout` | 30 | Trino HTTP 요청 하나의 제한 시간(초). 쿼리 실행 시간 제한이 아니다 |
| `direct.max_rows` | 5000000 | 원천 직접 진단에서 한 실행이 읽을 최대 행 수. 넘으면 앞부분만 평가하고 결과 설명·실행 사유에 남긴다 |
| `direct.fetch_size` | 5000 | 한 번에 받는 행 수(서버 쪽 커서) |
| `direct.connect_timeout` | 10 | 원본 접속 제한 시간(초) |
| `direct.query_timeout` | 3600 | 원본 읽기 하나의 제한 시간(초) |
| `direct.checks_dir` | `custom_checks` | 커스텀 Python 플러그인 디렉터리. 상대 경로는 워커를 실행한 디렉터리(`bin/` 스크립트는 설치 디렉터리) 기준 |
| `server.host` / `server.port` | `127.0.0.1` / 4630 | 상태 확인용 HTTP(`/health`) |
| `log.level` / `log.dir` / `log.filename` | `INFO` / `logs` / `argus-catalog-quality-worker.log` | `log.filename` 을 비우면 콘솔 |

쿼리 실행 시간 제한(`quality.trino_query_timeout_minutes`, 기본 30분)과 Trino 리소스 그룹용 소스·태그
(`quality.trino_source`, 기본 `argus-dq`)는 **카탈로그 서버의 설정**이다. 카탈로그가 실행 계획에 실어 보낸다.

## 실행

### 서비스로 실행 (bin/)

```bash
# 의존 라이브러리 — venv 를 쓰거나 lib/ 에 채운다
python3 -m venv .venv && .venv/bin/pip install .        # 또는: pip install --target lib .

# config/env.sh 에 API 키를 적는다
#   export ARGUS_CATALOG_API_KEY=argus_sk_...

bin/check-config.sh     # 설정 검사 (서비스는 건드리지 않는다)
bin/start.sh            # 시작 — /health 가 응답할 때까지 기다린다
bin/status.sh           # RUNNING pid=… health=ok
bin/stop.sh             # 중지 — 실행 중인 Trino 쿼리를 취소하고 그 실행을 대기열로 되돌린다
bin/restart.sh
```

root 로는 실행하지 않는다(`config/env.sh` 의 `ALLOW_ROOT=yes` 로 풀 수 있다).

### systemd

```bash
sudo bin/systemd/install.sh --user argus --enable     # /etc/systemd/system 에 유닛 설치
sudo systemctl start argus-catalog-quality-worker
journalctl -u argus-catalog-quality-worker -n 50
sudo bin/systemd/install.sh --uninstall
```

### 컨테이너

```bash
docker build -f deploy/quality-worker.Dockerfile -t argus-catalog-quality-worker .
docker run -d -e ARGUS_CATALOG_BASE_URL=http://catalog:4600/api/v1 -e ARGUS_CATALOG_API_KEY=argus_sk_... \
  argus-catalog-quality-worker
```

`deploy/docker-compose.yml` 에는 `quality-worker` 서비스로 들어 있다(`ARGUS_QUALITY_WORKER_API_KEY` 로 키 전달).

### 한 번만 실행

```bash
PYTHONPATH=src python -m quality_worker.main --config config --once
```

대기 중인 실행 하나를 처리하고 끝난다(없으면 바로 끝). 로그는 콘솔에 쓴다. 설정·연결을 확인할 때 쓴다.

## 동작하는지 확인

| 방법 | 내용 |
|---|---|
| `bin/status.sh` | 프로세스와 `/health` 응답 |
| `curl http://127.0.0.1:4630/health` | 워커 이름, 처리 중인 실행, 마지막으로 카탈로그 요청이 성공한 뒤 지난 시간, 마지막 오류 |
| 카탈로그 화면 관리 > 데이터 품질 | 맨 위에 살아 있는 워커 수(60초 안에 보고한 워커) |
| `GET /api/v1/quality/workers` | 워커 목록과 마지막 보고 시각 |

`/health` 는 프로세스가 살아 있으면 200 이다. 카탈로그에 닿지 못해도 200 이며 본문 `catalog.error` 에 사유가 나온다
(인증 거부면 API 키 안내). 워커는 카탈로그·Trino 가 내려가도 죽지 않고 계속 다시 시도한다.

## 장애 때의 동작

| 상황 | 동작 |
|---|---|
| 카탈로그에 닿지 않음 | 폴링을 계속한다. 실행 중이던 쿼리는 끝까지 실행하고 결과 제출을 약 1분간 다시 시도한다 |
| 워커가 죽음 | 카탈로그가 보고 없는 실행을 2분 뒤 "응답 없음" 으로 표시, 5분 뒤 실패로 정리한다 |
| 워커를 정상 종료(SIGTERM) | 실행 중인 Trino 쿼리를 취소하고 그 실행을 대기열로 되돌린다 — 다른 워커가 이어받는다 |
| 사용자가 취소 | 다음 보고(최대 `worker.heartbeat_seconds`) 때 알고 Trino 쿼리를 취소한다 |
| Trino 접속 실패 | 그 실행을 실패로 끝낸다. 워커는 계속 돈다 |
| Trino 가 잠깐 응답하지 않음(502 · 503 · 504, 연결 끊김) | 결과 폴링을 1 · 2 · 4 · 8 · 16초 간격으로 5번 다시 시도한다. 포기하면 그 쿼리를 취소한다 |
| 진단 도중 Trino 가 내려감 | 그때까지 얻은 결과를 제출하고, 나머지 규칙은 "진단하지 못함" 으로 보고한다 |
| 묶은 쿼리(테이블 스캔) 실패 | 규칙마다 따로 실행해 문제 규칙만 실패로 보고한다 |
| 원본 접속 · 읽기 실패(원천 직접) | 그 실행의 모든 규칙을 "진단하지 못함" 으로 보고해 실패로 끝난다. 결과는 남기지 않는다 |
| 플러그인이 없음 · 예외 · 반환 모양이 틀림(커스텀 Python) | 그 규칙만 실패 결과로 저장된다 |
| 규칙이 데이터에 맞지 않음(원천 직접 — 잘못된 정규식, 비교할 수 없는 타입, 없는 테이블 · 컬럼) | 그 규칙만 `USER_ERROR` 로 보고해 실패 결과로 저장되고, 나머지 규칙은 계속 평가한다 |
| 원천 직접 진단 중 취소 · 종료 | 행 읽기는 다음 행 묶음을 받기 전에 멈추고 원본과의 연결을 끊는다. 결과 한 행을 기다리는 쿼리(원본 집계 · 참조관계 · 프로파일)는 1초마다 취소를 확인하고(카탈로그 확인은 `worker.heartbeat_seconds` 간격), 원본에서 쿼리를 멈춘다 — PostgreSQL 은 드라이버의 취소 요청, MySQL · MariaDB 는 다른 연결로 `KILL QUERY`, Oracle · SQL Server 는 드라이버의 취소(break) |
| 쿼리 실패의 원인 | Trino 의 `errorType` 을 함께 보고한다 — `USER_ERROR`(규칙이 잘못됨)만 카탈로그가 실패 결과로 저장하고, 나머지는 직전 결과를 유지한다 |
| 결과 제출이 끝내 실패 | 그 사유로 실행을 실패로 끝낸다(카탈로그가 5분 뒤 정리하기를 기다리지 않는다) |

## 개발·테스트

```bash
pip install -e ".[dev]"
pytest tests/ -v
ruff check src/ tests/
```

카탈로그의 워커용 API 와 맞물린 동작은 `backend/tests/test_quality_trino_runs.py` 가 이 패키지의 실제 코드를
불러 함께 검증한다. 워커용 API 의 요청·응답 모양을 바꾸면 양쪽을 같이 고친다.
