# argus-catalog-metadata-sync

여러 데이터 플랫폼의 메타데이터(데이터베이스 · 스키마 · 테이블 · 컬럼)를 끌어와 Argus Catalog Server 로 동기화하는 서비스 · 배치입니다.
카탈로그 화면의 *연결 테스트* · *수집 범위 선택* · *지금 수집*(예약 수집 포함)은 MySQL · PostgreSQL 을 빼면
이 서비스가 `server` 모드(기본 4610 포트)로 떠 있어야 동작합니다.

자세한 사용법은 매뉴얼 *확장 → Metadata Sync* (`docs/modules/ROOT/pages/extensions/metadata-sync.adoc`)와
*데이터 소스별 설정* (`metadata-sync-sources.adoc`)에 있습니다.

## 지원 플랫폼

| 플랫폼 | 모듈(`src/sync/datasources/`) | 추가 설치 |
|---|---|---|
| Hive Metastore | `hive` | Kerberos 면 `[kerberos]` |
| Impala | `impala` | — |
| Kudu | `kudu` ([kudu.md](kudu.md)) | `[kudu]` |
| Greenplum | `greenplum` ([greenplum.md](greenplum.md)) | — |
| MySQL · PostgreSQL | `mysql` · `postgresql` | — |
| Oracle | `oracle` | `[oracle]` |
| SQL Server | `mssql` | `[mssql]` |
| StarRocks | `starrocks` | — |
| Trino | `trino` | `[trino]` |
| Iceberg REST · Iceberg Hadoop | `iceberg_rest` ([iceberg-rest.md](iceberg-rest.md)) · `iceberg_hadoop` | `[iceberg]` |

MySQL · PostgreSQL · SQL Server · Oracle 은 외래 키를 카탈로그 리니지로도 남깁니다.
만드는 데이터셋 URN 은 카탈로그 서버와 같은 규칙(`urn:argus:dataset:{카탈로그 키}:{경로}`)이며 `src/sync/core/urn.py` 에 있습니다.

## 설치

`argus-sql-parse` · `argus-relationship-analyzer` · `argus-catalog-sqlglot-impala` 는 PyPI 에 없는 이 저장소의 패키지라
같은 pip 호출에서 경로로 함께 설치합니다.

```bash
cd extensions/argus-catalog-metadata-sync
make dev        # = pip install -e ../argus-catalog-sqlglot-impala -e ../argus-sql-parse -e ../argus-relationship-analyzer -e ".[dev,kerberos]"
pip install -e ".[oracle,mssql,trino,iceberg,kudu]"   # 쓰는 플랫폼만
```

폐쇄망 서버에는 인터넷이 되는 PC 에서 `packages/build.sh` 로 의존 wheel 을 `packages/` 에 받아 함께 옮깁니다
(자세한 절차는 [packages/README.md](packages/README.md)).

## 실행

```bash
metadata-sync --mode server            # 관리 API(/v2/test · /v2/browse · /v2/jobs) — 화면 수집 · 연결 테스트
metadata-sync                          # 설정 파일의 데이터 소스를 한 번 동기화하고 끝(batch, cron 용)
metadata-sync --datasource hive        # 특정 데이터 소스만
```

서비스로 띄울 때는 `bin/` 스크립트를 씁니다(설정은 `config/env.sh`).

```bash
bin/start.sh · bin/status.sh · bin/stop.sh · bin/restart.sh · bin/check-config.sh
sudo bin/systemd/install.sh --user <실행 계정> --enable    # systemd 서비스 등록
```

## 설정

`config/config.yml`(값은 `config/config.properties` 또는 환경변수로 덮어씀)의 주요 항목입니다.

| 항목 | 설명 |
|---|---|
| `server.port` | 관리 API 포트(기본 4610) |
| `server.api_token` | 관리 API 토큰(`X-API-Token`). 비우면 무인증 — 운영에서는 꼭 설정. env `ARGUS_METADATA_SYNC_API_TOKEN` 우선 |
| `database.*` | 카탈로그 DB 접속(PostgreSQL) |
| `catalog.base_url` · `catalog.api_key` | 카탈로그 서버 주소와 API 키(범위 `catalog:write`). env `ARGUS_CATALOG_API_KEY` 우선 |
| `datasources.<플랫폼>.*` | 플랫폼별 접속 · 수집 범위 · 일정(batch 모드) |

## 개발

```bash
make test       # pytest
make lint       # ruff
make server     # uvicorn --reload (4610)
```

## 라이선스

Apache License 2.0 — [LICENSE](LICENSE), [NOTICE](NOTICE). Copyright 2026 Data Dynamics Inc.
