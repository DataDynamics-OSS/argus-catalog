# tools

저장소를 관리하면서 반복적으로 손이 가는 작업들을 스크립트로 모아 둔 곳입니다.

## `sync-version.py` — 버전 단일 소스 동기화

모노레포에는 버전을 적어 둔 파일이 곳곳에 흩어져 있어, 손으로 맞추다 보면 어느 하나가 어긋나기 마련입니다.
이 스크립트는 루트 [`VERSION`](../VERSION) 파일 하나를 단일 소스(single source of truth)로 삼아,
모노레포 전반의 매니페스트(`pyproject.toml` · `__init__.py` · `package.json`)에 같은 버전을
한 번에 전파해 그 고민을 없애 줍니다. 버전 관리 규칙은 [VERSIONING.md](../VERSIONING.md) 를 참고하세요.

```bash
# VERSION → 모든 매니페스트로 동기화
python tools/sync-version.py

# 매니페스트가 VERSION 과 일치하는지 검증 (불일치 시 exit 1) — CI 게이트
python tools/sync-version.py --check

# 버전을 올리고 동기화
python tools/sync-version.py --set 0.2.0
```

- 의존성 없음(Python 표준 라이브러리만 사용).
- 존재하지 않는 파일은 건너뜁니다(컴포넌트가 일부만 있는 트리에서도 동작).
- CI 의 `version-sync` 잡이 `--check` 를 실행해 버전 드리프트를 차단합니다.

## `loadtest/agents/` — AI 에이전트 연동 API 부하 테스트

대량 에이전트 접속을 가정해 정책 받기(`GET /policy`, ETag 포함) · 호출 기록 수집(누적 0 / 1만 / 10만 / 100만 건) · 훅 이벤트 ·
수집 중 정책 받기(연쇄 장애) · 미터링 조회 · 묶음 수집을 차례로 측정합니다. 결과 요약은
[README — 성능 시험](../README.md#성능-시험).

```bash
# 1) 빈 DB 에 DDL 적용 후 서버 기동, 관리자 로그인 → API 키 발급 · 테스트 에이전트(lt.*) 등록
python tools/loadtest/agents/seed.py http://127.0.0.1:4600 /tmp/lt-key
# 2) 옛 호출 기록 쌓기(1만 · 10만 · 100만 건) — 누적 표 버전이면 백그라운드 작업이 옮길 때까지 기다린다
psql -d <db> -f tools/loadtest/agents/bulk-logs.sql
# 3) 측정 (CPUS 로 서버·DB 와 같은 코어에 묶으면 "2코어 한 대" 조건을 재현)
D=20 CPUS=62,63 BATCH=1 tools/loadtest/agents/bench.sh http://127.0.0.1:4600 "$(cat /tmp/lt-key)" results.jsonl
```

- `load.py` 는 aiohttp 폐루프 부하기입니다(`name:METHOD:path:동시수[:etag,tok,audit=N|:body=JSON]` 시나리오 여러 개를 동시에).
  `tok` 은 `--token` 값을 MCP 수집 토큰 헤더로 보내고, `audit=N` 은 요청마다 새 MCP 감사 이벤트 N건을 만든다.
- 운영 DB 에 돌리지 마세요 — 테스트 에이전트와 호출 기록 100만 건 이상을 만듭니다.

## `loadtest/catalog/` — AI · API 카탈로그 부하 테스트

MCP 정책 번들 받기(게이트웨이) · 감사 이벤트 수집 · 통제 현황, MLflow 모델 목록 · 통계, 큰 OpenAPI 명세의 API 상세 · 린트, AI Agent 목록 · 통계와
그 사이 에이전트 정책 받기를 측정합니다. 결과 요약은 [README — 성능 시험](../README.md#성능-시험).

```bash
python tools/loadtest/agents/seed.py http://127.0.0.1:4600 /tmp/lt-key          # API 키
python tools/loadtest/catalog/seed.py http://127.0.0.1:4600 /tmp/lt-key /tmp/lt  # MCP 배포 · 에이전트 300 · 큰 명세 → /tmp/lt/mcp-token
psql -d <db> -f tools/loadtest/catalog/bulk.sql                                  # 감사 이벤트 · 다운로드 로그 100만 건(PostgreSQL)
D=20 CPUS=62,63 tools/loadtest/catalog/bench.sh http://127.0.0.1:4600 "$(cat /tmp/lt-key)" "$(cat /tmp/lt/mcp-token)" results.jsonl
```
