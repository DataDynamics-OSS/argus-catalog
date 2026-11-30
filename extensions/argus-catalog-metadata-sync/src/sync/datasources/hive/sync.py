# SPDX-License-Identifier: Apache-2.0
"""Hive Metastore 메타데이터 동기화.

두 백엔드를 지원한다(``hive.sync_mode`` 로 선택, 기본 thrift):
- "thrift": Thrift RPC 로 HMS 에 연결(기본 포트 9083, hmsclient 필요)
- "sql": HMS 백엔드 RDBMS(MySQL/MariaDB/PostgreSQL)를 직접 조회(Kerberos 불필요)

두 백엔드가 만든 동일한 ``HiveTableMetadata`` 를 카탈로그 dataset payload 로 변환한다.
"""

import logging
from datetime import datetime

from sync.core.config import snapshot_settings
from sync.core.base import BaseDatasourceSync, SyncResult
from sync.core.catalog_client import CatalogClient
from sync.core.type_utils import split_top_level, split_top_level_all
from sync.datasources.hive.backend_base import HiveBackend, HiveTableMetadata
from sync.datasources.hive.format_detector import (
    detect_file_format,
    detect_storage_location,
    detect_table_format,
    detect_table_type,
)

logger = logging.getLogger(__name__)

# dataset properties 로 수집할 TABLE_PARAMS 키(``hive.`` 접두사를 붙여 저장)
_PROPERTY_KEYS = [
    "numRows", "totalSize", "rawDataSize", "transient_lastDdlTime",
    "COLUMN_STATS_ACCURATE", "bucketing_version",
    "spark.sql.sources.provider", "spark.sql.sources.schema",
    "write.format.default", "current-snapshot-id", "uuid",
    "metadata_location", "previous_metadata_location",
]


class HiveMetastoreSync(BaseDatasourceSync):
    """Hive Metastore 메타데이터를 Argus Catalog 로 동기화한다.

    설정으로 고른 백엔드(Thrift 또는 SQL)를 사용한다.
    """

    datasource_name = "hive"
    settings_prefix = "hive"
    property_prefix = "hive."

    def __init__(self, client: CatalogClient, settings):
        super().__init__(client)
        # 실행 중 전역 settings 변경(연결 설정 API)에 흔들리지 않도록 스냅샷 보관.
        self.settings = snapshot_settings(settings)
        # 같은 type 의 datasource 행이 여러 개일 수 있어 settings 의 datasource_id 우선.
        self.datasource_name = getattr(settings, "hive_datasource_id", None) or "hive"
        self._backend: HiveBackend = self._create_backend()

    def _create_backend(self) -> HiveBackend:
        """``hive_sync_mode`` 가 "sql" 이면 SQL 백엔드, 그 외 값은 모두 Thrift 백엔드."""
        mode = self.settings.hive_sync_mode
        if mode == "sql":
            from sync.datasources.hive.backend_sql import HiveSqlBackend
            logger.info("Using SQL backend for Hive Metastore")
            return HiveSqlBackend(self.settings)
        else:
            from sync.datasources.hive.backend_thrift import HiveThriftBackend
            logger.info("Using Thrift backend for Hive Metastore")
            return HiveThriftBackend(self.settings)

    def connect(self) -> bool:
        """선택된 백엔드로 연결한다."""
        return self._backend.connect()

    def disconnect(self) -> None:
        """백엔드 연결을 닫는다."""
        self._backend.disconnect()

    def discover(self) -> list[dict]:
        """Hive Metastore 의 데이터베이스·테이블을 탐색한다(실패한 DB/테이블은 경고 후 건너뜀)."""
        result = []
        for db_name in self._get_databases():
            try:
                tables = self._backend.get_tables(db_name)
            except Exception as e:
                logger.warning("Failed to list tables in %s: %s", db_name, e)
                continue
            for table_name in tables:
                try:
                    meta = self._backend.get_table_metadata(db_name, table_name)
                    result.append({
                        "database": db_name,
                        "table": table_name,
                        "qualified_name": f"{db_name}.{table_name}",
                        "table_type": meta.table_type,
                        "table_format": detect_table_format(meta.parameters),
                        "columns_count": len(meta.columns) + len(meta.partition_keys),
                        "owner": meta.owner,
                        "location": meta.location or "",
                    })
                except Exception as e:
                    logger.warning("Failed to discover %s.%s: %s", db_name, table_name, e)
        logger.debug("Hive discover 완료: tables=%d", len(result))
        return result

    def sync(self) -> SyncResult:
        """대상 DB 의 모든 테이블을 카탈로그로 동기화하고, 원본에서 사라진 데이터셋을 removed 로 표시한다."""
        result = SyncResult(datasource=self.datasource_name)
        datasource = self._resolve_datasource(result)
        if not datasource:
            return result

        datasource_id = datasource["id"]
        databases = self._get_databases()
        logger.info("Syncing %d databases from Hive Metastore (mode=%s)",
                     len(databases), self.settings.hive_sync_mode)

        for db_name in databases:
            try:
                tables = self._backend.get_tables(db_name)
            except Exception as e:
                logger.error("Failed to list tables in %s: %s", db_name, e)
                result.errors.append(f"Failed to list tables in {db_name}: {e}")
                continue
            # 원본 삭제 반영용 — 목록 조회에 성공한 DB 와 그 테이블을 먼저 기록.
            for table_name in tables:
                self._mark_seen(f"{db_name}.{table_name}")
            self._mark_scope_scanned(db_name)
            logger.debug("Hive DB 테이블 목록: db=%s tables=%d", db_name, len(tables))
            for table_name in tables:
                if not self._in_scope(f"{db_name}.{table_name}"):
                    continue
                try:
                    self._sync_table(datasource_id, db_name, table_name, result)
                except Exception as e:
                    if self._skip_manual_mapped(result, f"{db_name}.{table_name}", e):
                        continue
                    logger.error("Failed to sync %s.%s: %s", db_name, table_name, e)
                    result.failed += 1
                    result.errors.append(f"{db_name}.{table_name}: {e}")

        self._mark_removed_datasets(result)
        result.finished_at = datetime.now()
        logger.info("Hive sync completed: created=%d, updated=%d, skipped=%d, failed=%d, "
                    "removed=%d", result.created, result.updated, result.skipped,
                    result.failed, result.removed)
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_databases(self) -> list[str]:
        """동기화 대상 DB 목록 — ``hive_databases`` 가 있으면 그 목록만, 없으면 제외 목록을 뺀 전체."""
        all_dbs = self._backend.get_databases()
        logger.debug("Hive DB 필터: all=%d include=%s exclude=%s", len(all_dbs),
                     self.settings.hive_databases, self.settings.hive_exclude_databases)
        if self.settings.hive_databases:
            return [db for db in all_dbs if db in self.settings.hive_databases]
        return [db for db in all_dbs if db not in self.settings.hive_exclude_databases]

    def _map_hive_type(self, hive_type: str) -> str:
        """Hive 컬럼 타입을 정규화된 타입 이름으로 매핑한다.

        복합 타입은 구조를 유지하며 내부 타입을 재귀적으로 정규화하고, 단순 타입은 파라미터를 뗀다:
        - array<string>          → ARRAY<STRING>
        - map<string,int>        → MAP<STRING,INT>
        - struct<name:string>    → STRUCT<name:STRING>
        - decimal(10,2)          → DECIMAL
        - varchar(100)           → VARCHAR
        """
        t = hive_type.strip()
        lower = t.lower()

        # Complex types: recursively normalize inner types
        if lower.startswith("array<") and t.endswith(">"):
            inner = t[6:-1]
            return f"ARRAY<{self._map_hive_type(inner)}>"
        if lower.startswith("map<") and t.endswith(">"):
            inner = t[4:-1]
            key, value = split_top_level(inner, ",")
            return f"MAP<{self._map_hive_type(key)},{self._map_hive_type(value)}>"
        if lower.startswith("struct<") and t.endswith(">"):
            inner = t[7:-1]
            fields = split_top_level_all(inner, ",")
            mapped = []
            for field in fields:
                if ":" in field:
                    fname, ftype = field.split(":", 1)
                    mapped.append(f"{fname.strip()}:{self._map_hive_type(ftype)}")
                else:
                    mapped.append(self._map_hive_type(field))
            return f"STRUCT<{','.join(mapped)}>"
        if lower.startswith("uniontype<") and t.endswith(">"):
            inner = t[10:-1]
            parts = split_top_level_all(inner, ",")
            mapped = [self._map_hive_type(p) for p in parts]
            return f"UNIONTYPE<{','.join(mapped)}>"

        # Simple types: strip precision/parameters
        return t.upper().split("(")[0].strip()

    def _sync_table(self, datasource_id: int, db_name: str, table_name: str, result: SyncResult) -> None:
        """테이블 하나를 카탈로그에 생성 또는 갱신한다(예외는 호출부가 failed 로 집계)."""
        meta: HiveTableMetadata = self._backend.get_table_metadata(db_name, table_name)
        qualified_name = f"{db_name}.{table_name}"
        urn = self._generate_urn(qualified_name, self.settings.hive_origin)

        # Detect formats
        table_format = detect_table_format(meta.parameters)
        file_format = detect_file_format(meta.input_format, meta.parameters, table_format)
        location = detect_storage_location(meta.location, meta.parameters, table_format)
        table_type = detect_table_type(meta.table_type)

        # Build schema fields
        schema_fields = []
        ordinal = 0
        for col in meta.columns:
            schema_fields.append({
                "field_path": col["name"],
                "field_type": self._map_hive_type(col["type"]),
                "native_type": col["type"],
                "description": col.get("comment", ""),
                "nullable": "true",
                "ordinal": ordinal,
            })
            ordinal += 1
        for pk in meta.partition_keys:
            schema_fields.append({
                "field_path": pk["name"],
                "field_type": self._map_hive_type(pk["type"]),
                "native_type": pk["type"],
                "description": pk.get("comment", ""),
                "is_partition_key": "true",
                "nullable": "false",
                "ordinal": ordinal,
            })
            ordinal += 1

        # Build properties with hive. prefix
        properties = {}
        if table_format != "HIVE":
            properties["hive.table_format"] = table_format
        if location:
            properties["hive.location"] = location
        if meta.input_format:
            properties["hive.input_format"] = meta.input_format
        if meta.partition_keys:
            properties["hive.partition_keys"] = ",".join(pk["name"] for pk in meta.partition_keys)
        for key in _PROPERTY_KEYS:
            if key in meta.parameters:
                properties[f"hive.{key}"] = meta.parameters[key]

        description = self._source_description(meta.comment)
        existing = self.client.get_dataset_by_urn(urn)

        if existing:
            dataset_id = existing["id"]
            self.client.update_dataset(dataset_id, self._apply_common_update({
                "qualified_name": qualified_name,
                "table_type": table_type,
                "storage_format": file_format,
            }, existing, description))
            self.client.update_schema_fields(dataset_id, schema_fields)
            # 생성 시와 같은 속성 집합으로 갱신(어댑터 소유 접두사 키만 교체, 사용자 속성 보존).
            self._sync_dataset_properties(dataset_id, existing, properties)
            result.updated += 1
            logger.debug("Updated: %s (format=%s)", qualified_name, table_format)
        else:
            owners = []
            if meta.owner:
                owners.append({"owner_name": meta.owner, "owner_type": "TECHNICAL_OWNER"})
            self.client.create_dataset({
                "name": table_name,
                "datasource_id": datasource_id,
                "description": description,
                "origin": self.effective_origin,
                "qualified_name": qualified_name,
                "table_type": table_type,
                "storage_format": file_format,
                "schema_fields": schema_fields,
                "owners": owners,
                # catalog 서버 schema 는 ``[{key, value}, ...]`` list 를 받는다.
                "properties": [{"key": k, "value": v} for k, v in properties.items()],
            })
            result.created += 1
            logger.debug("Created: %s (format=%s)", qualified_name, table_format)
