# SPDX-License-Identifier: Apache-2.0
"""StarRocks 메타데이터 동기화.

MySQL 프로토콜(pymysql)로 StarRocks 에 연결해 information_schema 에서 데이터베이스·테이블·컬럼
메타데이터를 수집하고, tables_config 와 조인해 StarRocks 전용 속성(테이블 모델, 분산 키,
파티션 키, 정렬 키, 버킷 수)을 얻는다. DDL 은 ``SHOW CREATE TABLE`` 로 가져온다.

StarRocks 테이블 모델은 DUP_KEYS, AGG_KEYS, UNQ_KEYS, PRI_KEYS 네 가지다.
"""

import logging
from datetime import datetime

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from sync.core.config import snapshot_settings
from sync.core.db_url import build_db_url, redact
from sync.core.base import BaseDatasourceSync, SyncResult
from sync.core.catalog_client import CatalogClient
from sync.core.type_utils import split_top_level, split_top_level_all

logger = logging.getLogger(__name__)

# StarRocks type map (extends MySQL types)
_SR_TYPE_MAP = {
    "tinyint": "TINYINT",
    "smallint": "SMALLINT",
    "int": "INT",
    "integer": "INT",
    "bigint": "BIGINT",
    "largeint": "BIGINT",
    "float": "FLOAT",
    "double": "DOUBLE",
    "decimal": "DECIMAL",
    "decimalv2": "DECIMAL",
    "decimal32": "DECIMAL",
    "decimal64": "DECIMAL",
    "decimal128": "DECIMAL",
    "char": "CHAR",
    "varchar": "VARCHAR",
    "string": "STRING",
    "text": "TEXT",
    "binary": "BINARY",
    "varbinary": "BINARY",
    "date": "DATE",
    "datetime": "TIMESTAMP",
    "timestamp": "TIMESTAMP",
    "boolean": "BOOLEAN",
    "json": "JSON",
    "bitmap": "STRING",
    "hll": "STRING",
    "percentile": "STRING",
    "object": "STRING",
}

# ── SQL Queries ──────────────────────────────────────────────────────────

_SQL_DATABASES = text("""
    SELECT SCHEMA_NAME FROM information_schema.SCHEMATA
    ORDER BY SCHEMA_NAME
""")

_SQL_TABLES = text("""
    SELECT t.TABLE_NAME, t.TABLE_TYPE, t.ENGINE, t.TABLE_COMMENT,
           t.TABLE_ROWS, t.DATA_LENGTH, t.CREATE_TIME, t.UPDATE_TIME,
           tc.TABLE_MODEL, tc.PRIMARY_KEY, tc.PARTITION_KEY,
           tc.DISTRIBUTE_KEY, tc.DISTRIBUTE_TYPE, tc.DISTRIBUTE_BUCKET,
           tc.SORT_KEY
    FROM information_schema.TABLES t
    LEFT JOIN information_schema.tables_config tc
        ON tc.TABLE_SCHEMA = t.TABLE_SCHEMA AND tc.TABLE_NAME = t.TABLE_NAME
    WHERE t.TABLE_SCHEMA = :db
      AND t.TABLE_TYPE IN ('BASE TABLE', 'VIEW', 'SYSTEM VIEW')
    ORDER BY t.TABLE_NAME
""")

_SQL_COLUMNS = text("""
    SELECT ORDINAL_POSITION, COLUMN_NAME, DATA_TYPE, COLUMN_TYPE,
           IS_NULLABLE, COLUMN_DEFAULT, COLUMN_COMMENT, COLUMN_KEY
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = :db AND TABLE_NAME = :table
    ORDER BY ORDINAL_POSITION
""")



def _quote_ident(name: str) -> str:
    """MySQL 계열 식별자 인용 — 내부 백틱은 두 번 겹쳐 이스케이프(미이스케이프 시 1064).

    ``text()`` 는 ``:word`` 를 바인드 파라미터로 해석하므로 콜론도 백슬래시로 이스케이프한다.
    """
    return "`" + name.replace("`", "``").replace(":", "\\:") + "`"

class StarrocksMetadataSync(BaseDatasourceSync):
    """StarRocks 메타데이터를 Argus Catalog 로 동기화한다."""

    datasource_name = "starrocks"
    settings_prefix = "starrocks"
    property_prefix = "starrocks."

    def __init__(self, client: CatalogClient, settings):
        super().__init__(client)
        # 실행 중 전역 settings 변경(연결 설정 API)에 흔들리지 않도록 스냅샷 보관.
        self.settings = snapshot_settings(settings)
        # 같은 type 의 datasource 행이 여러 개일 수 있어 settings 의 datasource_id 우선.
        self.datasource_name = getattr(settings, "starrocks_datasource_id", None) or "starrocks"
        self._engine: Engine | None = None

    def connect(self) -> bool:
        """엔진을 만들고 ``SELECT 1`` 로 연결을 확인한다(오류 로그에서 비밀번호는 가림)."""
        try:
            s = self.settings
            url = build_db_url(
                "mysql+pymysql", s.starrocks_username, s.starrocks_password,
                s.starrocks_host, s.starrocks_port,
            )
            self._engine = create_engine(
                url, pool_size=2, max_overflow=3, pool_recycle=3600,
            )
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info(
                "Connected to StarRocks at %s:%d",
                s.starrocks_host, s.starrocks_port,
            )
            return True
        except Exception as e:
            logger.error("Failed to connect to StarRocks: %s",
                         redact(e, self.settings.starrocks_password))
            return False

    def disconnect(self) -> None:
        """엔진을 dispose 해 연결 풀을 닫는다."""
        if self._engine:
            self._engine.dispose()
            self._engine = None

    def discover(self) -> list[dict]:
        """대상 DB 의 테이블·뷰 목록(테이블 모델 포함, columns_count 는 0)."""
        result = []
        with self._engine.connect() as conn:
            for db_name in self._get_databases(conn):
                try:
                    rows = conn.execute(_SQL_TABLES, {"db": db_name}).fetchall()
                    for row in rows:
                        result.append({
                            "database": db_name,
                            "table": row.TABLE_NAME,
                            "qualified_name": f"{db_name}.{row.TABLE_NAME}",
                            "table_type": "VIEW" if row.TABLE_TYPE == "VIEW" else "TABLE",
                            "table_model": row.TABLE_MODEL or "",
                            "columns_count": 0,
                            "owner": "",
                        })
                except Exception as e:
                    logger.warning("Failed to discover in %s: %s", db_name, e)
        logger.debug("StarRocks discover 완료: tables=%d", len(result))
        return result

    def sync(self) -> SyncResult:
        """대상 DB 의 테이블·뷰를 동기화하고 원본에서 사라진 데이터셋을 removed 로 표시한다."""
        result = SyncResult(datasource=self.datasource_name)
        datasource = self._resolve_datasource(result)
        if not datasource:
            return result

        datasource_id = datasource["id"]
        with self._engine.connect() as conn:
            databases = self._get_databases(conn)
            logger.info("Syncing %d databases from StarRocks", len(databases))

            for db_name in databases:
                try:
                    rows = conn.execute(_SQL_TABLES, {"db": db_name}).fetchall()
                except Exception as e:
                    logger.error("Failed to list tables in %s: %s", db_name, e)
                    result.errors.append(f"Database {db_name}: {e}")
                    continue

                # 원본 삭제 반영용 — 목록 조회에 성공한 DB 와 그 테이블을 먼저 기록.
                for row in rows:
                    self._mark_seen(f"{db_name}.{row.TABLE_NAME}")
                self._mark_scope_scanned(db_name)
                logger.debug("StarRocks DB 테이블 목록: db=%s tables=%d", db_name, len(rows))

                for row in rows:
                    if not self._in_scope(f"{db_name}.{row.TABLE_NAME}"):
                        continue
                    try:
                        self._sync_table(
                            datasource_id, db_name, row, conn, result,
                        )
                    except Exception as e:
                        qname = f"{db_name}.{row.TABLE_NAME}"
                        if self._skip_manual_mapped(result, qname, e):
                            continue
                        logger.error("Failed to sync %s: %s", qname, e)
                        result.failed += 1
                        result.errors.append(f"{qname}: {e}")

        self._mark_removed_datasets(result)
        result.finished_at = datetime.now()
        logger.info(
            "StarRocks sync completed: created=%d, updated=%d, skipped=%d, failed=%d, removed=%d",
            result.created, result.updated, result.skipped, result.failed, result.removed,
        )
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_databases(self, conn) -> list[str]:
        """대상 DB 목록 — ``starrocks_databases`` 가 있으면 그 목록만, 없으면 제외 목록을 뺀 전체."""
        rows = conn.execute(_SQL_DATABASES).fetchall()
        all_dbs = [row.SCHEMA_NAME for row in rows]
        if self.settings.starrocks_databases:
            return [db for db in all_dbs if db in self.settings.starrocks_databases]
        return [
            db for db in all_dbs
            if db not in self.settings.starrocks_exclude_databases
        ]

    def _map_sr_type(self, data_type: str, column_type: str) -> str:
        """StarRocks 타입을 정규화된 카탈로그 타입으로 매핑한다.

        COLUMN_TYPE(전체 선언)을 우선 보고, 복합 타입은 재귀적으로 정규화한다:
        - array<varchar(65533)> → ARRAY<VARCHAR>
        - map<varchar,int>      → MAP<VARCHAR,INT>
        - struct<a int, b varchar> → STRUCT<a:INT,b:VARCHAR>
        """
        t = column_type.strip() if column_type else data_type.strip()
        lower = t.lower()

        # Complex types (StarRocks uses angle bracket syntax like Hive)
        if lower.startswith("array<") and t.endswith(">"):
            inner = t[6:-1]
            return f"ARRAY<{self._map_sr_type(inner, inner)}>"
        if lower.startswith("map<") and t.endswith(">"):
            inner = t[4:-1]
            key, value = split_top_level(inner, ",")
            return f"MAP<{self._map_sr_type(key, key)},{self._map_sr_type(value, value)}>"
        if lower.startswith("struct<") and t.endswith(">"):
            inner = t[7:-1]
            fields = split_top_level_all(inner, ",")
            mapped = []
            for field in fields:
                field = field.strip()
                parts = field.split(None, 1)
                if len(parts) == 2:
                    fname, ftype = parts
                    mapped.append(
                        f"{fname}:{self._map_sr_type(ftype, ftype)}"
                    )
                else:
                    mapped.append(self._map_sr_type(field, field))
            return f"STRUCT<{','.join(mapped)}>"

        # Simple type: strip precision
        base = data_type.lower().split("(")[0].strip() if data_type else lower.split("(")[0].strip()
        return _SR_TYPE_MAP.get(base, base.upper())

    @staticmethod
    def _parse_key_columns(key_str: str | None) -> set[str]:
        """tables_config 필드의 콤마 구분 컬럼 이름을 집합으로 파싱한다.

        StarRocks 메타데이터는 식별자를 백틱으로 감싸므로(예: ```order_id```) 벗겨낸다.
        """
        if not key_str:
            return set()
        return {c.strip().strip("`") for c in key_str.split(",") if c.strip()}

    @staticmethod
    def _clean_key_str(key_str: str | None) -> str | None:
        """key 문자열의 백틱/공백을 제거해 깨끗한 ``col1, col2`` 형태로 정규화."""
        if not key_str:
            return key_str
        cols = [c.strip().strip("`") for c in key_str.split(",") if c.strip()]
        return ", ".join(cols)

    def _sync_table(
        self, datasource_id, db_name, table_info, conn, result,
    ):
        """테이블 하나를 카탈로그에 생성 또는 갱신한다(키·버킷 정보는 properties 로)."""
        table_name = table_info.TABLE_NAME
        qualified_name = f"{db_name}.{table_name}"
        urn = self._generate_urn(qualified_name, self.settings.starrocks_origin)

        table_type = "VIEW" if table_info.TABLE_TYPE == "VIEW" else "TABLE"
        description = self._source_description(table_info.TABLE_COMMENT)

        # Parse key columns from tables_config
        pk_columns = self._parse_key_columns(table_info.PRIMARY_KEY)
        dist_columns = self._parse_key_columns(table_info.DISTRIBUTE_KEY)
        part_columns = self._parse_key_columns(table_info.PARTITION_KEY)

        # Columns
        col_rows = conn.execute(
            _SQL_COLUMNS, {"db": db_name, "table": table_name},
        ).fetchall()

        schema_fields = []
        for col in col_rows:
            schema_fields.append({
                "field_path": col.COLUMN_NAME,
                "field_type": self._map_sr_type(col.DATA_TYPE, col.COLUMN_TYPE),
                "native_type": col.COLUMN_TYPE or col.DATA_TYPE,
                "description": col.COLUMN_COMMENT or "",
                "nullable": str(col.IS_NULLABLE == "YES").lower(),
                "ordinal": col.ORDINAL_POSITION - 1,
                "is_primary_key": str(col.COLUMN_NAME in pk_columns).lower(),
                "is_distribution_key": str(col.COLUMN_NAME in dist_columns).lower(),
                "is_partition_key": str(col.COLUMN_NAME in part_columns).lower(),
            })

        # Properties
        properties = {"starrocks.database": db_name}
        if table_info.TABLE_MODEL:
            properties["starrocks.table_model"] = table_info.TABLE_MODEL
        if table_info.PRIMARY_KEY:
            properties["starrocks.primary_key"] = self._clean_key_str(table_info.PRIMARY_KEY)
        if table_info.PARTITION_KEY:
            properties["starrocks.partition_key"] = self._clean_key_str(table_info.PARTITION_KEY)
        if table_info.DISTRIBUTE_KEY:
            properties["starrocks.distribute_key"] = self._clean_key_str(table_info.DISTRIBUTE_KEY)
        if table_info.DISTRIBUTE_TYPE:
            properties["starrocks.distribute_type"] = table_info.DISTRIBUTE_TYPE
        if table_info.DISTRIBUTE_BUCKET is not None:
            properties["starrocks.distribute_bucket"] = str(
                table_info.DISTRIBUTE_BUCKET
            )
        if table_info.SORT_KEY:
            properties["starrocks.sort_key"] = self._clean_key_str(table_info.SORT_KEY)
        if table_info.TABLE_ROWS is not None:
            properties["starrocks.table_rows"] = str(table_info.TABLE_ROWS)
        if table_info.DATA_LENGTH is not None:
            properties["starrocks.data_length"] = str(table_info.DATA_LENGTH)

        storage_format = table_info.ENGINE or None
        # StarRocks 도 MySQL 호환 SHOW CREATE TABLE 사용 (view 면 SHOW CREATE VIEW 인데
        # SHOW CREATE TABLE 도 view 에 대해 동일 결과 반환).
        ddl = self._get_create_table_ddl(conn, db_name, table_name)

        existing = self.client.get_dataset_by_urn(urn)
        if existing:
            dataset_id = existing["id"]
            update_payload = self._apply_common_update({
                "qualified_name": qualified_name,
                "table_type": table_type,
                "storage_format": storage_format,
            }, existing, description)
            if ddl:
                update_payload["ddl"] = ddl
            self.client.update_dataset(dataset_id, update_payload)
            self.client.update_schema_fields(dataset_id, schema_fields)
            # 생성 시와 같은 속성 집합으로 갱신(어댑터 소유 접두사 키만 교체, 사용자 속성 보존).
            self._sync_dataset_properties(dataset_id, existing, properties)
            result.updated += 1
            logger.debug("Updated: %s", qualified_name)
        else:
            payload = {
                "name": table_name,
                "datasource_id": datasource_id,
                "description": description,
                "origin": self.effective_origin,
                "qualified_name": qualified_name,
                "table_type": table_type,
                "storage_format": storage_format,
                "schema_fields": schema_fields,
                "owners": [],
                # catalog 서버 schema 는 ``[{key, value}, ...]`` list 를 받는다.
                "properties": [{"key": k, "value": v} for k, v in properties.items()],
            }
            if ddl:
                payload["ddl"] = ddl
            self.client.create_dataset(payload)
            result.created += 1
            logger.debug("Created: %s", qualified_name)

    def _get_create_table_ddl(self, conn, db: str, table: str) -> str:
        """``SHOW CREATE TABLE`` 결과의 ``Create Table`` 컬럼을 그대로 반환."""
        try:
            rows = conn.execute(text(f"SHOW CREATE TABLE {_quote_ident(db)}.{_quote_ident(table)}")).fetchall()
            if rows:
                return rows[0][1] or ""
        except Exception as e:
            logger.warning("SHOW CREATE TABLE failed for %s.%s: %s", db, table, e)
        return ""
