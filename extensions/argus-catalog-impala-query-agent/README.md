# Impala Query Agent

Java ASM 기반 bytecode instrumentation agent로, Impala Frontend의 `createExecRequest` 메서드를 계측하여 쿼리 실행 이벤트를 수집하고 REST API로 전송합니다.

## Requirement

* Impala 4.0+ (Apache Impala, Java Frontend)
* Impala 3.x (CDP 7.x) 도 호환
* JDK 8+ (impalad 를 띄우는 JVM. Agent 는 Java 8 바이트코드로 빌드되어 JDK 8 로 기동하는 Impala 4.x 공식 이미지에도 붙는다. 빌드에는 JDK 9+ 필요 — `--release 8`)

## Build

```bash
mvn clean install
```

빌드 결과물:
* `target/impala-query-agent-0.5.0.jar` — Agent JAR (ASM + Jackson 포함, shade plugin)

## 수집 정보

| 필드 | 설명 |
|------|------|
| `timestamp` | 쿼리 시작 시각 (epoch millis) |
| `query` | SQL 쿼리 텍스트 (`TQueryCtx.client_request.stmt`) |
| `plan` | 쿼리 실행 계획 (`TExecRequest.query_exec_request.query_plan`) |
| `connectedUser` | 인증된 연결 사용자 (`session.connected_user`) |
| `delegateUser` | 위임된 사용자 (`session.delegated_user`, proxy 사용 시) |
| `effectiveUser` | 실제 실행 사용자 (`TSessionStateUtil.getEffectiveUser()` — delegate가 있으면 delegate, 없으면 connected) |
| `platformId` | Argus Catalog 플랫폼 ID (agent 파라미터로 설정) |

## 동작 원리

```
┌─────────────────────────────────────────────────────────┐
│ Impala Daemon (impalad) JVM                              │
│                                                          │
│  ┌──────────────────────────────────────────────────┐   │
│  │  Frontend.createExecRequest(TQueryCtx, ...)       │   │
│  │                                                    │   │
│  │  ┌──── ASM Instrumented ────┐                     │   │
│  │  │ onMethodEnter:            │                     │   │
│  │  │   → QueryInterceptor     │                     │   │
│  │  │     .onQueryStart()       │                     │   │
│  │  │                           │                     │   │
│  │  │ ... original method ...   │                     │   │
│  │  │                           │                     │   │
│  │  │ onMethodExit:             │                     │   │
│  │  │   → QueryInterceptor     │                     │   │
│  │  │     .onQueryComplete()    │                     │   │
│  │  └───────────────────────────┘                     │   │
│  └──────────────────────────────────────────────────┘   │
│           │                                              │
│           ▼                                              │
│  ┌──────────────────────────────┐                       │
│  │ QuerySender (async thread)    │                       │
│  │ POST /collector/impala/query  │──────────────────────┼──▶ Query Service
│  └──────────────────────────────┘                       │    (port 4620)
└─────────────────────────────────────────────────────────┘
```

### ASM Instrumentation 대상

* **클래스**: `org.apache.impala.service.Frontend`
* **메서드**: `createExecRequest` (public overload만 계측)
  * Impala 3.x: `createExecRequest(TQueryCtx, StringBuilder)`
  * Impala 4.0+: `createExecRequest(PlanCtx)` — `PlanCtx.getQueryContext()`로 TQueryCtx 추출
* **진입점**: `onMethodEnter` — TQueryCtx에서 query, user, delegateUser 추출
* **종료점**: `onMethodExit` — TExecRequest에서 query plan 추출
* **데이터 접근**: Reflection 사용 (Thrift 객체 컴파일 의존성 없음)
* **버전 자동 감지**: `PlanCtx` 클래스 여부로 3.x/4.x 자동 판별

### 버전 호환성

| Impala 버전 | createExecRequest 시그니처 | 첫 번째 인자 | TQueryCtx 접근 방법 |
|-------------|--------------------------|-------------|-------------------|
| 3.x (CDP 7.x) | `(TQueryCtx, StringBuilder)` | TQueryCtx 직접 | 직접 사용 |
| 4.0 | `(PlanCtx)` | PlanCtx | `getQueryContext()` |
| 4.1 | `(PlanCtx)` | PlanCtx | `getQueryContext()` |
| 4.2 | `(PlanCtx)` | PlanCtx | `getQueryContext()` |
| 4.3 | `(PlanCtx)` | PlanCtx | `getQueryContext()` |
| 4.4+ | `(PlanCtx)` | PlanCtx | `getQueryContext()` |

TQueryCtx 내부 구조(`client_request.stmt`, `session.connected_user`, `session.delegated_user`)와 TExecRequest 구조(`query_exec_request.query_plan`)는 3.x ~ 4.x 전체에서 동일합니다.

## 전송 JSON 포맷

```json
{
  "timestamp": 1742536200000,
  "query": "SELECT a.id, b.name FROM db.table_a a JOIN db.table_b b ON a.id = b.id",
  "plan": "01:EXCHANGE [UNPARTITIONED]\n|  ...\n00:SCAN HDFS [db.table_a a]\n   ...",
  "connectedUser": "alice",
  "delegateUser": "bob",
  "effectiveUser": "bob",
  "platformId": "impala-19d0bfe954e3fd2cd"
}
```

## Configuration

### Impala Daemon JVM 옵션

```bash
# 환경변수 또는 Cloudera Manager에서 설정 — query-service 는 Argus Catalog Query Service 호스트(기본 포트 4620)
# jar 경로는 argus-catalog-collectors 패키지 설치 위치
JAVA_TOOL_OPTIONS="-javaagent:/opt/argus-catalog-collectors/impala/impala-query-agent-0.5.0.jar=targetUrl=http://query-service:4620/collector/impala/query,platformId=impala-19d0bfe954e3fd2cd"
```

### Agent 파라미터

| 파라미터 | 필수 | 기본값 | 설명 |
|----------|------|--------|------|
| `targetUrl` | Yes | - | 수집 엔드포인트 URL — Query Service 의 `http://<호스트>:4620/collector/impala/query` |
| `platformId` | Yes | - | Argus Catalog 플랫폼 ID |
| `enabled` | No | `true` | Agent 활성화 여부 |
| `token` | 서버에 토큰 설정 시 Yes | - | 수집 서버 인증 토큰. Query Service 의 `ARGUS_QS_COLLECTOR_TOKEN` 과 같은 값(구 metadata-sync `--mode server` 로 받는 경우 `server.collector_token`). 헤더 `X-Argus-Collector-Token` 으로 전송되며, 비우면 보내지 않음 |
| `queueCapacity` | No | `10000` | 전송 큐 상한(건, 1~100000). 수집 서버 장애·지연으로 가득 차면 새 이벤트를 버림(impalad 힙 보호). 큐 슬롯을 미리 할당하므로 100000 초과값은 100000 으로 보정, 0 이하·숫자가 아닌 값은 기본값 |

> Agent 초기화(`premain`)가 어떤 이유로든 실패하면 stderr 에 원인을 남기고 **Agent 만 비활성화**되며 impalad 는
> 정상 기동합니다. 큐 드롭 로그는 1·1000·2000…번째, 전송 실패 로그는 1·100·200…번째만 남습니다.

### Cloudera Manager

"Cloudera Manager > Impala > Configuration"에서 다음을 설정합니다.

* **Impala Daemon Java Configuration Options for Impala Daemon** (또는 Safety Valve):
  * `-javaagent:/opt/argus-catalog-collectors/impala/impala-query-agent-0.5.0.jar=targetUrl=http://query-service:4620/collector/impala/query,platformId=impala-19d0bfe954e3fd2cd`

## Deployment

1. 빌드한 `impala-query-agent-0.5.0.jar`를 모든 Impala Daemon 노드에 배포
2. Cloudera Manager에서 JVM 옵션 추가 후 Impala 서비스 재시작
3. Query Service(기본 포트 4620)의 `/collector/impala/query` 엔드포인트가 수신 가능한지 확인 (`curl http://<호스트>:4620/health`)

## 주의사항

* Agent는 비동기 전송 (daemon thread)으로 Impala 쿼리 처리에 영향 없음
* ASM은 maven-shade-plugin으로 relocate하여 Impala 내부 라이브러리와 충돌 방지
* Reflection 기반으로 Impala 버전 간 호환성 유지 (메서드가 없으면 null 반환)
