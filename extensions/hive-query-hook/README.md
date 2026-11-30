# Hive Query Hook

Hive의 `ExecuteWithHookContext` 인터페이스를 구현하여 쿼리 실행 이벤트(시작, 성공, 실패)를 수집하고 외부 REST API로 전송하는 Hook입니다.

## Requirement

* Hive 3.1.3 (Cloudera CDP 7.1.9 SP1)
* JDK 11+

> 이 프로젝트는 `java.net.http.HttpClient`, `Map.of()` 등 JDK 11 이상의 API를 사용합니다.

## Build

```
# mvn -Dmaven.test.skip=true clean package
```

빌드 결과물:
* `target/hive-query-hook-0.5.0.jar` — Hook 클래스만 포함
* `target/hive-query-hook-0.5.0-jar-with-dependencies.jar` — Jackson 등 외부 의존성 포함 (배포용)

## Hive Query 수집 메커니즘

### Hook 동작 원리

Hive는 쿼리 실행 과정에서 특정 시점에 등록된 Hook을 호출합니다. `QueryAuditHook`은 `ExecuteWithHookContext` 인터페이스를 구현하며, Hive가 `run(HookContext context)` 메소드를 호출할 때 실행됩니다.

```
┌─────────────────────────────────────────────────────────────────┐
│                    Hive Query 실행 흐름                          │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Client ──▶ HiveServer2 ──▶ Query Parse ──▶ Query Plan 생성     │
│                                                                 │
│  ┌──────────────────┐                                           │
│  │ PRE_EXEC_HOOK    │ ◀── 쿼리 실행 직전 호출                    │
│  │ status: RUNNING  │     시작 시각, 쿼리, 사용자 정보 전송       │
│  └────────┬─────────┘                                           │
│           ▼                                                     │
│  ┌──────────────────┐                                           │
│  │   Query 실행      │                                           │
│  └────────┬─────────┘                                           │
│           ▼                                                     │
│  ┌──────────────────┐    ┌───────────────────┐                  │
│  │ POST_EXEC_HOOK   │    │ ON_FAILURE_HOOK    │                  │
│  │ status: SUCCESS   │    │ status: FAILED     │                  │
│  │ 종료시각, 소요시간 │    │ 종료시각, 에러메시지 │                  │
│  └──────────────────┘    └───────────────────┘                  │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### HookContext 주요 필드

`HookContext`는 Hive가 Hook에 전달하는 컨텍스트 객체로, 쿼리 실행에 관한 모든 정보를 포함합니다.

| 메소드 | 반환 타입 | 설명 |
|--------|-----------|------|
| `getHookType()` | `HookContext.HookType` | Hook 유형 (`PRE_EXEC_HOOK`, `POST_EXEC_HOOK`, `ON_FAILURE_HOOK`) |
| `getConf()` | `HiveConf` | Hive 설정 (`hive-site.xml`의 모든 속성 접근 가능) |
| `getQueryPlan()` | `QueryPlan` | 쿼리 실행 계획 (쿼리 ID, 쿼리 문자열, 시작 시각 등) |
| `getUgi()` | `UserGroupInformation` | Kerberos/OS 사용자 정보 (`getShortUserName()` → `alice`) |
| `getUserName()` | `String` | 세션 사용자명 (Kerberos의 경우 `alice@REALM.COM`) |
| `getOperationName()` | `String` | 실행 작업 유형 (`QUERY`, `CREATETABLE`, `ALTERTABLE_ADDCOLS` 등) |
| `getException()` | `Exception` | 실패 시 예외 객체 (`ON_FAILURE_HOOK`에서만 유효) |
| `getInputs()` | `Set<ReadEntity>` | 쿼리가 읽는 테이블/파티션 목록 |
| `getOutputs()` | `Set<WriteEntity>` | 쿼리가 쓰는 테이블/파티션 목록 |
| `getQueryState()` | `QueryState` | 쿼리 상태 및 진행 정보 |

### QueryPlan 주요 필드

| 메소드 | 반환 타입 | 설명 |
|--------|-----------|------|
| `getQueryId()` | `String` | 쿼리 고유 ID (예: `hive_20260321143012_abcd1234`) |
| `getQueryString()` | `String` | 실행된 쿼리 원문 |
| `getQueryStartTime()` | `long` | 쿼리 시작 시각 (epoch millis) |
| `getOperationName()` | `String` | 실행 작업 유형 |

### HookType 종류

| Hook Type | 설정 키 | 호출 시점 | 용도 |
|-----------|---------|-----------|------|
| `PRE_EXEC_HOOK` | `hive.exec.pre.hooks` | 쿼리 실행 직전 | 쿼리 시작 기록, 실행 중 상태 전송 |
| `POST_EXEC_HOOK` | `hive.exec.post.hooks` | 쿼리 성공 완료 후 | 소요 시간, 성공 상태 전송 |
| `ON_FAILURE_HOOK` | `hive.exec.failure.hooks` | 쿼리 실패 시 | 에러 메시지, 실패 상태 전송 |

### 전송 JSON 포맷

**PRE_EXEC_HOOK (RUNNING)**

```json
{
  "queryId": "hive_20260321143012_abcd1234",
  "shortUsername": "alice",
  "username": "alice@REALM.COM",
  "operationName": "QUERY",
  "startTime": "1742536212000",
  "query": "SELECT * FROM db.table WHERE dt = '2026-03-21'",
  "status": "RUNNING",
  "platformId": "hive-019538a3e7c84f2b1",
  "inputs": ["db.table"],
  "outputs": []
}
```

**POST_EXEC_HOOK (SUCCESS)**

```json
{
  "queryId": "hive_20260321143012_abcd1234",
  "shortUsername": "alice",
  "username": "alice@REALM.COM",
  "operationName": "QUERY",
  "startTime": "1742536212000",
  "endTime": "1742536215000",
  "durationMs": "3000",
  "query": "INSERT INTO analytics.summary SELECT a.id, b.name FROM sales.orders a JOIN catalog.products b ON a.pid = b.id",
  "status": "SUCCESS",
  "platformId": "hive-019538a3e7c84f2b1",
  "inputs": ["sales.orders", "catalog.products"],
  "outputs": ["analytics.summary"],
  "outputColumns": {"analytics.summary": ["order_id", "product_name"]}
}
```

**ON_FAILURE_HOOK (FAILED)**

```json
{
  "queryId": "hive_20260321143012_abcd1234",
  "shortUsername": "alice",
  "username": "alice@REALM.COM",
  "operationName": "QUERY",
  "startTime": "1742536212000",
  "endTime": "1742536214000",
  "durationMs": "2000",
  "errorMsg": "SemanticException [Error 10001]: Table not found 'db.unknown_table'",
  "query": "SELECT * FROM db.unknown_table",
  "status": "FAILED",
  "platformId": "hive-019538a3e7c84f2b1",
  "inputs": [],
  "outputs": []
}
```

**추가 필드 설명**

| 필드 | 타입 | 설명 |
|------|------|------|
| `platformId` | `String` | Argus Catalog의 플랫폼 식별자. `hive-site.xml`의 `QueryAuditHook.platform.id` 값. 카탈로그의 `catalog_datasources.datasource_id`와 일치해야 lineage 연결 가능 |
| `inputs` | `List<String>` | 쿼리가 읽는 테이블 목록 (`db.table` 형식). `HookContext.getInputs()`에서 TABLE 타입만 추출 |
| `outputs` | `List<String>` | 쿼리가 쓰는 테이블 목록 (`db.table` 형식). `HookContext.getOutputs()`에서 TABLE 타입만 추출 |
| `outputColumns` | `Map<String, List<String>>` | 출력 테이블별 컬럼 이름(테이블 정의 순서, 파티션 컬럼 제외). 컬럼 목록 없는 `INSERT … SELECT` 의 컬럼 리니지를 위치로 매핑하는 데 쓴다. 컬럼 정보가 없는 출력(CTAS 대상 등)은 빠진다 |

`inputs`/`outputs` 에서 Hive 내부 가짜 테이블 `_dummy_database._dummy_table`(`INSERT … VALUES`·FROM 없는 SELECT 의 입력)은 제외한다.

### operationName 주요 값

| 값 | 설명 |
|----|------|
| `QUERY` | SELECT, INSERT, CTAS 등 일반 쿼리 |
| `CREATETABLE` | 테이블 생성 |
| `DROPTABLE` | 테이블 삭제 |
| `ALTERTABLE_ADDCOLS` | 컬럼 추가 |
| `ALTERTABLE_RENAME` | 테이블명 변경 |
| `CREATEDATABASE` | 데이터베이스 생성 |
| `DROPDATABASE` | 데이터베이스 삭제 |
| `LOAD` | LOAD DATA 실행 |
| `EXPORT` | EXPORT TABLE 실행 |
| `IMPORT` | IMPORT TABLE 실행 |

## Configuration

### `hive-site.xml`

```xml
<property>
  <name>hive.exec.pre.hooks</name>
  <value>io.datadynamics.argus.catalog.collector.hql.hook.QueryAuditHook</value>
</property>

<property>
  <name>hive.exec.post.hooks</name>
  <value>io.datadynamics.argus.catalog.collector.hql.hook.QueryAuditHook</value>
</property>

<property>
  <name>hive.exec.failure.hooks</name>
  <value>io.datadynamics.argus.catalog.collector.hql.hook.QueryAuditHook</value>
</property>

<property>
  <name>QueryAuditHook.enabled</name>
  <value>true</value>
</property>

<property>
  <name>QueryAuditHook.target.url</name>
  <value>http://10.10.10.10:4620/collector/hive/query</value>
</property>

<property>
  <name>QueryAuditHook.platform.id</name>
  <value>hive-019538a3e7c84f2b1</value>
  <description>Argus Catalog에 등록된 데이터소스 ID. catalog_datasources.datasource_id와 일치해야 합니다.</description>
</property>

<!-- 선택: 엔진 보호 설정 (기본값으로 충분) -->
<property>
  <name>QueryAuditHook.queue.capacity</name>
  <value>10000</value>
  <description>전송 큐 상한(건, 1~100000). 수집 서버 장애·지연으로 가득 차면 새 이벤트를 버립니다(HiveServer2 힙 보호). 100000 을 넘는 값은 100000 으로 보정되고, 0 이하·숫자가 아닌 값은 기본값 10000.</description>
</property>

<property>
  <name>QueryAuditHook.request.timeout.ms</name>
  <value>5000</value>
  <description>수집 서버 요청 응답 timeout(ms).</description>
</property>

<!-- Query Service 에 ARGUS_QS_COLLECTOR_TOKEN 이 설정된 경우 필수 -->
<property>
  <name>QueryAuditHook.auth.token</name>
  <value>change-me</value>
  <description>수집 서버 인증 토큰. Query Service 의 `ARGUS_QS_COLLECTOR_TOKEN` 과 같은 값(구 metadata-sync `--mode server` 로 받는 경우 `server.collector_token`). 헤더 `X-Argus-Collector-Token` 으로 전송되며, 비우면 보내지 않음</description>
</property>
```

> **전송 방식**: Hook은 쿼리 스레드에서 HTTP를 호출하지 않습니다. 이벤트를 상한 있는 큐에 넣고 즉시 반환하며,
> 데몬 스레드 1개가 순서대로 전송합니다. 수집 서버가 느리거나 멈춰도 Hive 쿼리는 영향을 받지 않고,
> Hook 내부 오류도 Hive 로 전파되지 않습니다. 두 설정은 HiveServer2 프로세스에서 처음 Hook이 실행될 때 한 번 읽힙니다.
> 큐는 생성 시 상한만큼 슬롯을 미리 할당하므로 상한은 100000 으로 제한됩니다. 전송기 초기화가 실패하면 원인을
> ERROR 로 한 번 남기고 **HiveServer2 재시작 전까지 수집을 끕니다**(쿼리마다 재시도하지 않음).
> 큐 드롭 로그는 1·1000·2000…번째, 전송 실패 로그는 1·100·200…번째만 남습니다.

> **기존 Hook이 있는 경우**: 기존 값에 콤마로 추가합니다.
> 예: `org.apache.atlas.hive.hook.HiveHook,io.datadynamics.argus.catalog.collector.hql.hook.QueryAuditHook`

> **platform.id 확인 방법**: 카탈로그 UI 의 데이터소스 상세 또는 `GET /api/v1/catalog/datasources` 응답의 `datasource_id` 값을 사용합니다. (설정 키 이름은 하위 호환을 위해 `platform.id` 를 유지)

### Cloudera Manager

"Cloudera > Hive On Tez > Configuration > Hive Service Advanced Configuration Snippet (Safety Valve) for hive-site.xml"에 다음을 추가합니다.

* Pre Hooks
  * Name : `hive.exec.pre.hooks`
  * Value : `io.datadynamics.argus.catalog.collector.hql.hook.QueryAuditHook`
* Post Hooks
  * Name : `hive.exec.post.hooks`
  * Value : `io.datadynamics.argus.catalog.collector.hql.hook.QueryAuditHook`
* Failure Hooks
  * Name : `hive.exec.failure.hooks`
  * Value : `io.datadynamics.argus.catalog.collector.hql.hook.QueryAuditHook`
* Enable
  * Name : `QueryAuditHook.enabled`
  * Value : `true`
* Target URL
  * Name : `QueryAuditHook.target.url`
  * Value : `http://10.10.10.10:4620/collector/hive/query`
* Platform ID
  * Name : `QueryAuditHook.platform.id`
  * Value : `hive-019538a3e7c84f2b1`

## Deployment

* 빌드한 `hive-query-hook-0.5.0-jar-with-dependencies.jar` 파일을 배포합니다.
* `hive-site.xml`의 `hive.aux.jars.path` 설정을 통해 JAR 경로를 지정합니다.
* Comma Separated로 N개 JAR 파일을 지정할 수 있습니다.
* JAR 파일 경로는 로컬 파일 시스템 또는 HDFS를 지정할 수 있습니다.
* 로컬 파일 시스템을 지정하는 경우 **모든 HiveServer2 노드**에 동일하게 배포해야 합니다.

### Vanilla Hadoop

`hive-site.xml` 파일에 다음을 추가합니다.

```xml
<property>
  <name>hive.aux.jars.path</name>
  <value>/opt/lib-ext/</value>
  <description>HDFS 및 로컬 파일 시스템의 보조 JAR 경로</description>
</property>
```

### Cloudera CDP

"Cloudera Manager > Hive On Tez > Configuration > Hive Auxiliary JARs Directory"를 찾아서 경로를 지정합니다.
