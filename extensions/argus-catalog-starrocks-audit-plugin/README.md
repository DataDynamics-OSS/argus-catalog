# StarRocks Query Audit Plugin

StarRocks의 AuditPlugin SPI를 구현하여 쿼리 실행 이벤트를 수집하고 Argus Catalog Query Service로 전송하는 플러그인입니다.

## Requirement

* StarRocks 3.x / 4.x (빌드 방법이 다름 — 아래 Build)
* JDK 11+

## Build

StarRocks FE 라이브러리는 Maven Central 에 배포되지 않으므로, 대상 클러스터 FE 의 `fe/lib` jar 로 컴파일한다
(플러그인 API 는 FE 버전에 묶여 있으니 실제 운영 FE 와 같은 버전의 jar 를 쓴다).

**StarRocks 3.x** — `starrocks-fe.jar` 에 플러그인 API 가 들어 있다(기본 프로필 `starrocks-3`).

```bash
# 방법 1) lib/ 에 복사(lib/ 는 버전 관리에서 제외됨)
mkdir -p lib && cp /opt/starrocks/fe/lib/starrocks-fe.jar lib/
mvn clean install

# 방법 2) 경로 지정
mvn clean install -Dstarrocks.fe.jar=/opt/starrocks/fe/lib/starrocks-fe.jar
```

**StarRocks 4.x** — `starrocks-fe.jar` 는 클래스가 없는 매니페스트 전용 jar 다(위 방식은 `package com.starrocks.plugin does not exist`
로 컴파일 실패). 플러그인 API 가 `fe-core-<ver>.jar`(AuditPlugin·AuditEvent·PluginException)와 `fe-spi-<ver>.jar` 로 나뉘어 있으므로
두 jar 를 지정한다(지정하면 프로필 `starrocks-4` 가 자동으로 켜진다).

```bash
mvn clean install \
  -Dstarrocks.fe.core.jar=/opt/starrocks/fe/lib/fe-core-4.1.jar \
  -Dstarrocks.fe.spi.jar=/opt/starrocks/fe/lib/fe-spi-4.1.jar
```

빌드 결과물:
* `target/starrocks-audit-plugin-0.5.0-jar-with-dependencies.jar` — Plugin JAR (Jackson 포함)
* `target/starrocks-audit-plugin-0.5.0-plugin.zip` — `INSTALL PLUGIN` 용 ZIP
  (위 JAR + `plugin.properties` + `plugin.conf` 가 **ZIP 루트**에 위치, `src/assembly/plugin-zip.xml`)

## 수집 정보

| 필드 | AuditEvent 필드 | 설명 |
|------|-----------------|------|
| `queryId` | `queryId` | 쿼리 고유 ID |
| `query` | `stmt` | SQL 쿼리 텍스트 |
| `user` | `user` | 실행 사용자 |
| `authorizedUser` | `authorizedUser` | 인증된 사용자 |
| `clientIp` | `clientIp` | 클라이언트 IP |
| `database` | `db` | 데이터베이스 |
| `catalog` | `catalog` | 카탈로그 |
| `state` | `state` | EOF(성공), ERR(실패), OK |
| `queryTimeMs` | `queryTime` | 실행 시간 (ms) |
| `scanRows` | `scanRows` | 스캔한 행 수 |
| `scanBytes` | `scanBytes` | 스캔한 바이트 |
| `returnRows` | `returnRows` | 반환된 행 수 |
| `cpuCostNs` | `cpuCostNs` | CPU 사용량 (ns) |
| `memCostBytes` | `memCostBytes` | 메모리 사용량 (bytes) |
| `digest` | `digest` | 쿼리 핑거프린트 |
| `timestamp` | `timestamp` | 이벤트 시각 (epoch ms) |
| `platformId` | plugin.conf | Argus Catalog 플랫폼 ID |

## 동작 원리

```
┌─────────────────────────────────────────────────────────┐
│ StarRocks FE                                             │
│                                                          │
│  Query 실행 → AuditEventProcessor                        │
│                  │                                       │
│                  ├─→ AuditLogBuilder (내장, fe.audit.log)  │
│                  │                                       │
│                  └─→ QueryAuditPlugin (Argus)             │
│                       │                                  │
│                       ├─ eventFilter(AFTER_QUERY) → true  │
│                       └─ exec(AuditEvent)                 │
│                            │                             │
│                            ▼                             │
│                       QuerySender (async queue)           │
│                       POST /collector/starrocks/query ────┼──▶ Query Service
│                                                          │    (port 4620)
└─────────────────────────────────────────────────────────┘
```

## 전송 JSON 포맷

```json
{
  "queryId": "abc-123-def-456",
  "query": "SELECT a.id, b.name FROM db.orders a JOIN db.users b ON a.uid = b.id",
  "user": "alice",
  "authorizedUser": "alice@REALM",
  "clientIp": "10.10.10.100",
  "database": "analytics",
  "catalog": "default_catalog",
  "state": "EOF",
  "queryTimeMs": 1500,
  "scanRows": 10000,
  "scanBytes": 1048576,
  "returnRows": 100,
  "cpuCostNs": 500000000,
  "memCostBytes": 268435456,
  "timestamp": 1742536200000,
  "digest": "a1b2c3d4e5f6",
  "isQuery": true,
  "platformId": "starrocks-019538a3e7c84f2b1"
}
```

## Configuration

### 패키징

`mvn package` 가 설치용 ZIP(`target/starrocks-audit-plugin-0.5.0-plugin.zip`)을 함께 만든다.
ZIP 은 **상위 디렉터리 없이** 파일 3개가 루트에 있어야 한다:

```
starrocks-audit-plugin-0.5.0-jar-with-dependencies.jar
plugin.properties
plugin.conf
```

> **주의**: 디렉터리째 압축(`zip -r x.zip argus-query-audit/`)하면 안 된다. FE 의 `PluginZip` 은 압축을 푼
> 루트를 플러그인 디렉터리로 쓰고 `DynamicPluginLoader` 가 그 루트에서 `plugin.properties`·`*.jar` 를
> 찾으므로, 한 단계 아래에 있으면 `plugin.properties does not exist` 로 `INSTALL PLUGIN` 이 실패한다.

`plugin.conf` 는 빌드 전에 `src/main/resources/plugin.conf` 를 고치거나, 빌드된 ZIP 안의 파일만 교체한다:

```bash
cp target/starrocks-audit-plugin-0.5.0-plugin.zip argus-query-audit.zip
unzip -o argus-query-audit.zip plugin.conf     # 현재 디렉터리에 plugin.conf 추출
vi plugin.conf                                 # target_url / platform_id / auth_token 수정
zip -j argus-query-audit.zip plugin.conf       # -j: 경로 없이 ZIP 루트의 plugin.conf 를 교체
unzip -l argus-query-audit.zip                 # 3개 파일이 모두 루트에 있는지 확인
```

### plugin.conf

```properties
# Argus Catalog Query Service collector endpoint (기본 포트 4620)
target_url=http://query-service:4620/collector/starrocks/query

# Argus Catalog datasource ID (catalog_datasources.datasource_id)
platform_id=starrocks-019538a3e7c84f2b1

# 수집 서버 인증 토큰(Query Service 의 ARGUS_QS_COLLECTOR_TOKEN 과 같은 값, 헤더 X-Argus-Collector-Token). 서버에 토큰 설정 시 필수
auth_token=change-me
```

### 설치

```sql
-- 모든 FE 노드에 동일한 경로로 ZIP 배포 후
INSTALL PLUGIN FROM "/opt/argus/argus-query-audit.zip";

-- 설치 확인
SHOW PLUGINS;
```

> **설치·제거 후 최대 60초 지연**: FE 의 AuditEventProcessor 는 감사 플러그인 목록을 60초마다 다시 읽는다.
> `INSTALL PLUGIN` 직후 최대 60초 동안 실행된 문장은 수집되지 않고, `UNINSTALL PLUGIN` 뒤에도 최대 60초 동안은 계속 수집된다.
> 설치 확인용 쿼리는 1분 뒤에 실행한다.

### 제거

```sql
UNINSTALL PLUGIN argus-query-audit;
```

## 주의사항

* `exec(AuditEvent)`는 StarRocks AuditEventProcessor에서 호출 — 반드시 non-blocking
* 내부 LinkedBlockingQueue (10,000 capacity, 고정)로 비동기 전송, 큐가 가득 차면 이벤트 드롭
  (드롭 로그는 1·1000·2000…번째, 전송 실패 로그는 1·100·200…번째만 남김 — 장애 시 FE 로그 폭주 방지)
* Jackson은 assembly JAR에 포함 (StarRocks FE 내 Jackson과 버전 충돌 가능 시 shade 적용 필요)
* 플러그인은 **모든 FE 노드**에 동일 경로로 배포해야 함
