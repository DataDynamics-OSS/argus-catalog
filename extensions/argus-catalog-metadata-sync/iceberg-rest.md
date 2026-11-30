# Iceberg REST Catalog Metadata Sync

Apache Iceberg REST Catalog 스펙을 따르는 모든 카탈로그(**Apache Polaris**,
**Project Nessie**, **Lakekeeper**, **Tabular**, **Snowflake Open Catalog** 등)의
테이블 메타데이터를 수집하여 Argus Catalog Server 에 동기화하는 데이터소스 모듈.

## 개요

`pyiceberg` 의 `RestCatalog` 클라이언트로 REST Catalog 의 `/v1/namespaces`,
`/v1/tables` 엔드포인트에 접속하여 네임스페이스 트리를 BFS 로 순회하고, 각
테이블의 `metadata.json` 을 로드해 스키마/파티션/식별자 필드를 추출한다.
**스펙만 사용하기 때문에 카탈로그 구현체를 갈아끼워도 동일한 코드로 동작**한다.

partition spec, sort order, 현재 snapshot id, location 같은 Iceberg 고유 정보는
데이터셋 properties(key/value)로 저장한다. 키가 100자를 넘으면(카탈로그 컬럼 길이)
`앞부분~해시8` 형태로 결정적으로 축약된다.

## 파일 구조

```
src/sync/datasources/iceberg_rest/
├── __init__.py
└── sync.py          # IcebergRestMetadataSync(BaseDatasourceSync)
```

## 의존성

`pyproject.toml` 의 optional extra:

```bash
pip install '.[iceberg]'
# 내부적으로 pyiceberg[pyarrow]>=0.7 설치
```

## 설정 (config.yml)

```yaml
datasources:
  iceberg-rest:
    enabled: false
    # 카탈로그 catalog_datasources.datasource_id 와 일치해야 함
    datasource_id: "iceberg-rest"
    uri: "http://localhost:8181/api/catalog"
    # Polaris 같이 다중 카탈로그를 지원하는 구현체에서 사용할 카탈로그 이름.
    # 단일 카탈로그면 비워둠.
    warehouse: ""
    auth:
      # none / oauth2 / bearer
      type: "none"
      # OAuth2 client_credentials — "<client_id>:<secret>" 형식
      credential: ""
      scope: "PRINCIPAL_ROLE:ALL"
      # bearer 토큰을 직접 쓰는 경우
      token: ""
    # 동기화 대상 네임스페이스 — 비우면 루트부터 전체 BFS 순회
    namespaces: []
    exclude_namespaces: []
    # py-io-impl, s3.endpoint, s3.access-key-id 같은 IO/카탈로그 추가 옵션
    properties: {}
    schedule:
      interval_minutes: 60
      enabled: true
    origin: "PROD"
```

### 인증 방식별 예시

**Apache Polaris (OAuth2 client_credentials)**

```yaml
iceberg-rest:
  uri: "https://polaris.example.com/api/catalog"
  warehouse: "lakehouse"
  auth:
    type: "oauth2"
    credential: "client_id:client_secret"
    scope: "PRINCIPAL_ROLE:ALL"
```

**Lakekeeper / Nessie (Bearer 토큰)**

```yaml
iceberg-rest:
  uri: "https://catalog.example.com/catalog"
  auth:
    type: "bearer"
    token: "eyJhbGciOi..."
```

**인증 없는 로컬 REST Catalog**

```yaml
iceberg-rest:
  uri: "http://localhost:8181/api/catalog"
  auth:
    type: "none"
```

## 네임스페이스 순회

- `namespaces` 가 지정되면 정확히 그 목록만 (점 표기 — `analytics.events` 처럼 nested 가능).
- 비어 있으면 루트(`list_namespaces()`)부터 시작해 자식 네임스페이스를 BFS 로 펼침.
- `exclude_namespaces` 항목은 **prefix 매치**로 차단 (`analytics` → `analytics.x.y` 도 함께 제외).

## 수집 항목

### 테이블 메타데이터

| Iceberg 속성 | Catalog 필드 | 비고 |
|---|---|---|
| 테이블 이름 (마지막 식별자) | `name` | |
| `namespace.table` | `qualified_name` | 점 표기 |
| `metadata.properties['comment']` 또는 `['description']` | `description` | 둘 다 빈 값이면 공백 |
| `metadata.properties['owner']` | `owners[].owner_name` | TECHNICAL_OWNER 타입 |
| 고정값 `ICEBERG_TABLE` | `table_type` | |
| 고정값 `ICEBERG` | `storage_format` | |

### 컬럼 메타데이터 (`schema_fields`)

| Iceberg 속성 | Catalog 필드 | 비고 |
|---|---|---|
| `field.name` | `field_path` | |
| `field.field_type` → 매핑 | `field_type` | 아래 매핑표 참조 |
| `str(field.field_type)` | `native_type` | 원시 표현 |
| `field.doc` | `description` | 컬럼 코멘트 |
| `not field.required` | `nullable` | `"true"`/`"false"` 문자열 |
| `field.field_id in identifier_field_ids` | `is_primary_key` | Iceberg v2 의 식별자 필드 |
| `field.field_id in current_spec.source_ids` | `is_partition_key` | 현재 partition spec 기준 |

### 타입 매핑

| Iceberg primitive | Argus `field_type` |
|---|---|
| `boolean` | `BOOLEAN` |
| `int` | `INT` |
| `long` | `BIGINT` |
| `float` | `FLOAT` |
| `double` | `DOUBLE` |
| `date` | `DATE` |
| `time` | `TIME` |
| `timestamp` | `TIMESTAMP` |
| `timestamptz` | `TIMESTAMP_TZ` |
| `string` | `STRING` |
| `uuid` | `UUID` |
| `binary` | `BINARY` |
| `fixed(L)` | `FIXED(L)` |
| `decimal(p,s)` | `DECIMAL(p,s)` |
| `list<T>` | `ARRAY<T>` |
| `map<K,V>` | `MAP<K,V>` |
| `struct<...>` | `STRUCT<name:T,...>` |

### 데이터셋 properties

| 키 | 의미 |
|---|---|
| `iceberg.namespace` | `a.b.c` 형식의 네임스페이스 경로 |
| `iceberg.format_version` | `1` / `2` |
| `iceberg.location` | 테이블 메타데이터 기준 디렉터리 (`s3://...`) |
| `iceberg.current_snapshot_id` | 현재 활성 snapshot id |
| `iceberg.last_updated_ms` | 마지막 갱신 epoch ms |
| `iceberg.partition_columns` | 현재 partition spec 의 컬럼명 CSV |
| `iceberg.partition_transforms` | 위와 동일 순서의 transform 표현 CSV (`bucket[16]` 등) |
| `iceberg.props.write.format.default` | 기본 파일 포맷 (`parquet` 등) |
| `iceberg.props.write.parquet.compression-codec` | Parquet 압축 |
| `iceberg.props.format-version` | properties 에 명시된 포맷 버전 |
| `iceberg.props.owner` | properties 의 owner 필드 |

> 데이터 snapshot 이력(time travel) 은 Iceberg 카탈로그 자체가 권위 소스이므로
> Argus 측에서 중복 저장하지 않는다. 필요하면 별도 UI 에서 카탈로그 API 로 위임 조회.

## URN 규칙

```
{datasource_id}.{namespace}.{table}.dataset
```

`{datasource_id}` 는 카탈로그에서 확인한 `catalog_datasources.datasource_id` 다. 환경(origin)은
URN 에 들어가지 않고 데이터셋의 `origin` 필드로만 표현된다.

## 사전 준비

1. 카탈로그 UI 에서 Iceberg REST 데이터소스를 등록하고, 그 `datasource_id` 를
   `datasources.iceberg-rest.datasource_id` 에 설정
2. 익스텐션 설치 시 iceberg extra 포함: `pip install '.[iceberg]'`
3. `config.yml` 에서 `datasources.iceberg-rest.enabled: true`(또는 프로퍼티 `iceberg.rest.enabled=true`)로 변경 후 서비스 재기동

## API

| 메서드 | 경로 | 설명 |
|---|---|---|
| `POST` | `/sync/iceberg-rest/test` | 카탈로그 연결 검증 — 네임스페이스/테이블 카운트 반환 |
| `PUT` | `/sync/iceberg-rest/connection` | 접속 설정(uri/auth/namespaces/properties) 런타임 갱신 |
| `POST` | `/sync/iceberg-rest/run` | 즉시 동기화 트리거 |
| `GET` | `/sync/iceberg-rest/status` | 마지막 동기화 결과 / 스케줄 상태 |
| `PUT` | `/sync/iceberg-rest/schedule` | `interval_minutes`, `enabled` 동적 변경 |

## 운영 노트

- **권위 소스 분리**: Iceberg 테이블의 스키마/파티션/스냅샷의 SoT 는 Polaris 같은 REST
  Catalog 자체이고, Argus 는 sync source 로서 비즈니스 메타데이터(태그·요약·소유자·
  코멘트·리니지)를 덧붙이는 역할만 한다. 양방향 쓰기는 의도적으로 지원하지 않는다.
- **표준 외 영역은 lock-in**: principal/role 관리, credential vending 같은 Polaris 고유
  API 는 동기화 범위 밖. 권한 동기화가 필요하면 별도 모듈로 분리할 것.
- **REST 호출 비용**: `load_table()` 은 매번 metadata.json 을 가져오므로 테이블 수가 많으면
  부담이 크다. 큰 카탈로그에서는 `namespaces` 화이트리스트로 좁히거나
  `schedule.interval_minutes` 를 늘릴 것.
- **Polaris 다중 카탈로그**: 한 Polaris 인스턴스에 카탈로그 N 개가 있을 때, 각 카탈로그를
  별도 데이터소스(`datasource_id` 예: `polaris-prod-lake`, `polaris-prod-staging`)로 등록하면
  Argus 쪽에서도 N 개 데이터소스로 분리되어 표시된다. 단, 현재 어댑터는 인스턴스당 1 개
  카탈로그를 가정하므로 다중 카탈로그 운영 시 인스턴스를 여러 개 띄우거나 어댑터를
  multi-warehouse 로 확장해야 한다.
