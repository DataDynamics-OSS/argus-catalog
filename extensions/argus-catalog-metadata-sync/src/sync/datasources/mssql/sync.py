# SPDX-License-Identifier: Apache-2.0
"""Microsoft SQL Server 메타데이터 동기화.

SQLAlchemy/pymssql 로 연결해 sys.* 카탈로그 뷰에서 데이터베이스·스키마·테이블·뷰·컬럼
메타데이터(PK, FK, 파티션 정보, 파일그룹, 행 수·크기)를 수집한다. DB 마다 별도 엔진을 쓴다.
"""

import logging
from datetime import datetime

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from sync.core.config import snapshot_settings
from sync.core.db_url import build_db_url, redact
from sync.core.base import BaseDatasourceSync, SyncResult, group_fk_entries
from sync.core.catalog_client import CatalogClient

logger = logging.getLogger(__name__)

_MSSQL_TYPE_MAP = {
    "tinyint": "TINYINT",
    "smallint": "SMALLINT",
    "int": "INT",
    "bigint": "BIGINT",
    "float": "DOUBLE",
    "real": "FLOAT",
    "decimal": "DECIMAL",
    "numeric": "DECIMAL",
    "money": "DECIMAL",
    "smallmoney": "DECIMAL",
    "bit": "BOOLEAN",
    "char": "CHAR",
    "varchar": "VARCHAR",
    "nchar": "CHAR",
    "nvarchar": "VARCHAR",
    "text": "TEXT",
    "ntext": "TEXT",
    "binary": "BINARY",
    "varbinary": "BINARY",
    "image": "BINARY",
    "date": "DATE",
    "time": "TIME",
    "datetime": "TIMESTAMP",
    "datetime2": "TIMESTAMP",
    "smalldatetime": "TIMESTAMP",
    "datetimeoffset": "TIMESTAMP",
    "uniqueidentifier": "UUID",
    "xml": "XML",
    "sql_variant": "STRING",
    "hierarchyid": "STRING",
    "geometry": "STRING",
    "geography": "STRING",
    "timestamp": "BINARY",
    "rowversion": "BINARY",
}

# ── SQL Queries ──────────────────────────────────────────────────────────
# 모든 쿼리는 바인드 파라미터(:schema, :oid)를 쓴다. 시스템 DB(master/tempdb/model/msdb)와
# 오프라인 DB 는 SQL 단계에서 제외한다.

_SQL_DATABASES = text("""
    SELECT name FROM sys.databases
    WHERE state_desc = 'ONLINE' AND name NOT IN ('master', 'tempdb', 'model', 'msdb')
    ORDER BY name
""")

_SQL_SCHEMAS = text("""
    SELECT s.name
    FROM sys.schemas s
    JOIN sys.database_principals p ON p.principal_id = s.principal_id
    WHERE s.name NOT IN ('sys', 'INFORMATION_SCHEMA', 'guest', 'db_owner',
          'db_accessadmin', 'db_securityadmin', 'db_ddladmin', 'db_backupoperator',
          'db_datareader', 'db_datawriter', 'db_denydatareader', 'db_denydatawriter')
    ORDER BY s.name
""")

# 행 수·크기는 heap/clustered(index_id IN (0,1)) 파티션 전체를 상관 서브쿼리로 합산한다.
# 이전처럼 ``GROUP BY ... p2.rows`` 로 묶으면 파티션별 행 수가 다른 파티션 테이블이 여러 행으로
# 쪼개져 테이블이 파티션마다 반복 처리되고, allocation_units 조인과 함께 SUM 하면 파티션 행 수가
# 할당 단위(IN_ROW/LOB/ROW_OVERFLOW) 수만큼 중복 합산된다 — 그래서 두 합계를 분리했다.
_SQL_TABLES = text("""
    SELECT t.object_id, t.name AS table_name, t.type_desc,
           (SELECT SUM(p.rows) FROM sys.partitions p
             WHERE p.object_id = t.object_id AND p.index_id IN (0, 1)) AS row_count,
           (SELECT SUM(a.total_pages) FROM sys.partitions p
              JOIN sys.allocation_units a ON a.container_id = p.partition_id
             WHERE p.object_id = t.object_id AND p.index_id IN (0, 1)) * 8 * 1024
               AS total_size_bytes,
           ep.value AS table_comment,
           fg.name AS filegroup_name,
           s2.name AS schema_name
    FROM sys.tables t
    JOIN sys.schemas s2 ON s2.schema_id = t.schema_id
    JOIN sys.indexes i ON i.object_id = t.object_id AND i.index_id IN (0, 1)
    LEFT JOIN sys.filegroups fg ON fg.data_space_id = i.data_space_id
    LEFT JOIN sys.extended_properties ep
        ON ep.major_id = t.object_id AND ep.minor_id = 0 AND ep.name = 'MS_Description'
    WHERE s2.name = :schema
    ORDER BY t.name
""")

_SQL_VIEWS = text("""
    SELECT v.object_id, v.name AS view_name,
           ep.value AS view_comment,
           s2.name AS schema_name
    FROM sys.views v
    JOIN sys.schemas s2 ON s2.schema_id = v.schema_id
    LEFT JOIN sys.extended_properties ep
        ON ep.major_id = v.object_id AND ep.minor_id = 0 AND ep.name = 'MS_Description'
    WHERE s2.name = :schema
    ORDER BY v.name
""")

_SQL_COLUMNS = text("""
    SELECT c.column_id, c.name AS column_name,
           TYPE_NAME(c.user_type_id) AS data_type,
           c.max_length, c.precision, c.scale, c.is_nullable, c.is_identity,
           ep.value AS column_comment
    FROM sys.columns c
    LEFT JOIN sys.extended_properties ep
        ON ep.major_id = c.object_id AND ep.minor_id = c.column_id
        AND ep.name = 'MS_Description'
    WHERE c.object_id = :oid
    ORDER BY c.column_id
""")

_SQL_PRIMARY_KEYS = text("""
    SELECT col.name AS column_name
    FROM sys.indexes i
    JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id
    JOIN sys.columns col ON col.object_id = ic.object_id AND col.column_id = ic.column_id
    WHERE i.object_id = :oid AND i.is_primary_key = 1
    ORDER BY ic.key_ordinal
""")

# Outgoing FK — sys.foreign_keys + sys.foreign_key_columns. 동일 database 내부만.
_SQL_FOREIGN_KEYS = text("""
    SELECT fk.name AS constraint_name,
           local_col.name AS local_column,
           fkc.constraint_column_id AS ordinal,
           ref_ns.name AS ref_schema,
           ref_tab.name AS ref_table,
           ref_col.name AS ref_column
    FROM sys.foreign_keys fk
    JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id
    JOIN sys.columns local_col
        ON local_col.object_id = fkc.parent_object_id
       AND local_col.column_id = fkc.parent_column_id
    JOIN sys.tables ref_tab ON ref_tab.object_id = fkc.referenced_object_id
    JOIN sys.schemas ref_ns ON ref_ns.schema_id = ref_tab.schema_id
    JOIN sys.columns ref_col
        ON ref_col.object_id = fkc.referenced_object_id
       AND ref_col.column_id = fkc.referenced_column_id
    WHERE fk.parent_object_id = :oid
    ORDER BY fk.name, fkc.constraint_column_id
""")

_SQL_PARTITION_INFO = text("""
    SELECT c.name AS column_name, pf.name AS function_name,
           pf.type_desc AS function_type, pf.fanout AS partition_count
    FROM sys.tables t
    JOIN sys.indexes i ON i.object_id = t.object_id AND i.index_id <= 1
    JOIN sys.partition_schemes ps ON ps.data_space_id = i.data_space_id
    JOIN sys.partition_functions pf ON pf.function_id = ps.function_id
    JOIN sys.index_columns ic ON ic.object_id = i.object_id
        AND ic.index_id = i.index_id AND ic.partition_ordinal > 0
    JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
    WHERE t.object_id = :oid
    ORDER BY ic.partition_ordinal
""")


class MssqlMetadataSync(BaseDatasourceSync):
    """SQL Server 메타데이터를 Argus Catalog 로 동기화한다."""

    datasource_name = "mssql"
    settings_prefix = "mssql"
    property_prefix = "mssql."

    def __init__(self, client: CatalogClient, settings):
        super().__init__(client)
        # 실행 중 전역 settings 변경(연결 설정 API)에 흔들리지 않도록 스냅샷 보관.
        self.settings = snapshot_settings(settings)
        # 같은 type 의 datasource 행이 여러 개일 수 있어 settings 의 datasource_id 우선.
        # (이전엔 이 설정이 없어 URN 이 항상 "mssql.…" 으로 만들어져 재실행 시 중복 오류.)
        self.datasource_name = getattr(settings, "mssql_datasource_id", None) or "mssql"
        self._engines: dict[str, Engine] = {}

    def _scope_split(self, qualified_name: str) -> tuple[str | None, str]:
        """데이터베이스가 범위 컨테이너 — ``db.schema.table`` → (db, ``schema.table``)."""
        db, _, rest = qualified_name.partition(".")
        return (db or None), rest

    def _initial_database(self) -> str:
        """처음 접속할 DB — 작업 API 의 ``mssql_connect_database``, 수집 대상 ``mssql_database``, master 순."""
        return (getattr(self.settings, "mssql_connect_database", "")
                or self.settings.mssql_database or "master")

    def connect(self) -> bool:
        """초기 DB(``_initial_database``)에 연결을 확인하고 엔진을 보관한다."""
        try:
            initial_db = self._initial_database()
            engine = self._create_engine(initial_db)
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            self._engines[initial_db] = engine
            logger.info(
                "Connected to MSSQL at %s:%d",
                self.settings.mssql_host, self.settings.mssql_port,
            )
            return True
        except ModuleNotFoundError as e:
            # 드라이버는 선택 설치(packages/requirements-extras.txt) — 주소·인증 문제로 보이지 않게 사유를 남긴다
            self.connect_error = ("MS-SQL 드라이버(pymssql)가 수집 서비스에 설치돼 있지 않습니다 — "
                                  "pip install 'argus-catalog-metadata-sync[mssql]' 로 설치하세요.")
            logger.error("MSSQL 드라이버 없음: %s", e)
            return False
        except Exception as e:
            logger.error("Failed to connect to MSSQL: %s",
                         redact(e, self.settings.mssql_password))
            return False

    def disconnect(self) -> None:
        """보관한 모든 엔진을 dispose 한다(오류는 무시)."""
        for engine in self._engines.values():
            try:
                engine.dispose()
            except Exception as e:
                logger.debug("MSSQL 엔진 dispose 오류 무시: %s", e)
        self._engines.clear()

    def discover(self) -> list[dict]:
        """대상 DB·스키마의 테이블 목록(뷰는 제외, columns_count 는 0)."""
        result = []
        for db_name in self._get_databases():
            engine = self._get_engine(db_name)
            if not engine:
                continue
            try:
                with engine.connect() as conn:
                    for schema in self._get_schemas(conn):
                        rows = conn.execute(_SQL_TABLES, {"schema": schema}).fetchall()
                        for row in rows:
                            result.append({
                                "database": db_name,
                                "schema": schema,
                                "table": row.table_name,
                                "qualified_name": f"{db_name}.{schema}.{row.table_name}",
                                "table_type": "TABLE",
                                "columns_count": 0,
                                "owner": "",
                            })
            except Exception as e:
                logger.warning("Failed to discover in %s: %s", db_name, e)
            finally:
                if db_name not in self._engines:
                    engine.dispose()
        logger.debug("MSSQL discover 완료: tables=%d", len(result))
        return result

    def sync(self) -> SyncResult:
        """대상 DB 들을 순회해 테이블·뷰를 동기화하고 FK lineage 등록·삭제 반영까지 수행한다."""
        result = SyncResult(datasource=self.datasource_name)
        datasource = self._resolve_datasource(result)
        if not datasource:
            return result

        datasource_id = datasource["id"]
        databases = self._get_databases()
        logger.info("Syncing %d databases from MSSQL", len(databases))

        for db_name in databases:
            try:
                self._sync_database(datasource_id, db_name, result)
            except Exception as e:
                logger.error("Failed to sync database %s: %s", db_name, e)
                result.errors.append(f"Database {db_name}: {e}")

        self._flush_fk_lineage()
        self._mark_removed_datasets(result)
        result.finished_at = datetime.now()
        logger.info(
            "MSSQL sync completed: created=%d, updated=%d, skipped=%d, failed=%d, removed=%d",
            result.created, result.updated, result.skipped, result.failed, result.removed,
        )
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _create_engine(self, database: str) -> Engine:
        """지정 DB 용 엔진 생성(연결 확인은 하지 않음)."""
        s = self.settings
        url = build_db_url(
            "mssql+pymssql", s.mssql_username, s.mssql_password,
            s.mssql_host, s.mssql_port, database,
        )
        return create_engine(url, pool_size=2, max_overflow=3, pool_recycle=3600)

    def _get_engine(self, database: str) -> Engine | None:
        """보관 엔진이 있으면 재사용, 없으면 새로 만들어 ``SELECT 1`` 로 확인. 실패하면 None.

        새로 만든 엔진은 ``self._engines`` 에 넣지 않으므로 호출부가 dispose 해야 한다.
        """
        if database in self._engines:
            return self._engines[database]
        try:
            engine = self._create_engine(database)
        except Exception as e:
            logger.warning("Cannot connect to database %s: %s", database,
                           redact(e, self.settings.mssql_password))
            return None
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return engine
        except Exception as e:
            engine.dispose()  # 연결 실패한 엔진도 풀을 정리(누수 방지)
            logger.warning("Cannot connect to database %s: %s", database,
                           redact(e, self.settings.mssql_password))
            return None

    def _get_databases(self) -> list[str]:
        """대상 DB 목록 — ``mssql_database`` 지정 시 그 DB 하나만(포함/제외 목록 무시)."""
        if self.settings.mssql_database:
            return [self.settings.mssql_database]
        initial_db = list(self._engines.keys())[0] if self._engines else "master"
        engine = self._engines.get(initial_db)
        if not engine:
            return []
        with engine.connect() as conn:
            rows = conn.execute(_SQL_DATABASES).fetchall()
            all_dbs = [row.name for row in rows]
        if self.settings.mssql_databases:
            return [db for db in all_dbs if db in self.settings.mssql_databases]
        return [
            db for db in all_dbs
            if db not in self.settings.mssql_exclude_databases
        ]

    def _get_schemas(self, conn) -> list[str]:
        """대상 스키마 목록(sys·INFORMATION_SCHEMA·고정 DB 역할 스키마는 SQL 에서 이미 제외)."""
        rows = conn.execute(_SQL_SCHEMAS).fetchall()
        all_schemas = [row.name for row in rows]
        if self.settings.mssql_schemas:
            return [s for s in all_schemas if s in self.settings.mssql_schemas]
        # include 미지정 시 exclude_schemas 를 적용 (타 어댑터와 일관).
        return [s for s in all_schemas if s not in self.settings.mssql_exclude_schemas]

    def _map_mssql_type(self, data_type: str) -> str:
        """MSSQL 타입명을 카탈로그 타입으로 매핑(모르는 타입은 대문자 원문)."""
        return _MSSQL_TYPE_MAP.get(data_type.lower(), data_type.upper())

    def _build_native_type(self, col) -> str:
        """정밀도·길이(MAX 포함)를 붙인 native 타입 문자열."""
        dt = col.data_type
        if dt in ("decimal", "numeric") and col.precision:
            return f"{dt.upper()}({col.precision},{col.scale})"
        if dt in ("varchar", "nvarchar", "char", "nchar", "varbinary", "binary"):
            if col.max_length == -1:
                length = "MAX"
            elif dt in ("nvarchar", "nchar"):
                # sys.columns.max_length 는 바이트 수 — UTF-16 인 n* 타입은 문자 수 = 바이트/2
                length = str(col.max_length // 2)
            else:
                length = str(col.max_length)
            return f"{dt.upper()}({length})"
        return dt.upper()

    def _sync_database(self, datasource_id, db_name, result):
        """DB 하나의 모든 대상 스키마의 테이블·뷰를 동기화한다(이 함수가 만든 엔진은 끝에서 dispose)."""
        engine = self._get_engine(db_name)
        if not engine:
            result.errors.append(f"Cannot connect to database: {db_name}")
            return
        try:
            with engine.connect() as conn:
                for schema in self._get_schemas(conn):
                    # Tables
                    rows = conn.execute(_SQL_TABLES, {"schema": schema}).fetchall()
                    views = conn.execute(_SQL_VIEWS, {"schema": schema}).fetchall()
                    # 원본 삭제 반영용 — 테이블·뷰 목록 조회에 모두 성공한 schema 만 범위로 기록.
                    for row in rows:
                        self._mark_seen(f"{db_name}.{schema}.{row.table_name}")
                    for v in views:
                        self._mark_seen(f"{db_name}.{schema}.{v.view_name}")
                    self._mark_scope_scanned(f"{db_name}.{schema}")
                    logger.debug("MSSQL 스키마 목록: db=%s schema=%s tables=%d views=%d",
                                 db_name, schema, len(rows), len(views))
                    for row in rows:
                        if not self._in_scope(f"{db_name}.{schema}.{row.table_name}"):
                            continue
                        try:
                            self._sync_table(
                                datasource_id, db_name, schema, row, conn, result,
                            )
                        except Exception as e:
                            qname = f"{db_name}.{schema}.{row.table_name}"
                            if self._skip_manual_mapped(result, qname, e):
                                continue
                            logger.error("Failed to sync %s: %s", qname, e)
                            result.failed += 1
                            result.errors.append(f"{qname}: {e}")

                    # Views
                    for v in views:
                        if not self._in_scope(f"{db_name}.{schema}.{v.view_name}"):
                            continue
                        try:
                            self._sync_view(
                                datasource_id, db_name, schema, v, conn, result,
                            )
                        except Exception as e:
                            qname = f"{db_name}.{schema}.{v.view_name}"
                            if self._skip_manual_mapped(result, qname, e):
                                continue
                            logger.error("Failed to sync %s: %s", qname, e)
                            result.failed += 1
                            result.errors.append(f"{qname}: {e}")
        finally:
            if db_name not in self._engines:
                engine.dispose()

    def _get_columns_fields(self, conn, object_id):
        """테이블/뷰 컬럼으로 schema_fields 를 만든다. 반환: (schema_fields, 파티션 정보 dict)."""
        col_rows = conn.execute(_SQL_COLUMNS, {"oid": object_id}).fetchall()
        pk_rows = conn.execute(_SQL_PRIMARY_KEYS, {"oid": object_id}).fetchall()
        pk_columns = {row.column_name for row in pk_rows}

        part_rows = conn.execute(_SQL_PARTITION_INFO, {"oid": object_id}).fetchall()
        part_columns = {row.column_name for row in part_rows}
        part_info = {}
        if part_rows:
            part_info = {
                "function_type": part_rows[0].function_type,
                "partition_count": part_rows[0].partition_count,
                "columns": [row.column_name for row in part_rows],
            }

        schema_fields = []
        for ordinal, col in enumerate(col_rows):
            schema_fields.append({
                "field_path": col.column_name,
                "field_type": self._map_mssql_type(col.data_type),
                "native_type": self._build_native_type(col),
                "description": str(col.column_comment) if col.column_comment else "",
                "nullable": str(bool(col.is_nullable)).lower(),
                "ordinal": ordinal,
                "is_primary_key": str(col.column_name in pk_columns).lower(),
                "is_partition_key": str(col.column_name in part_columns).lower(),
            })
        return schema_fields, part_info

    def _sync_table(self, datasource_id, db_name, schema, table_info, conn, result):
        """테이블 하나를 카탈로그에 생성 또는 갱신하고 FK lineage 를 대기열에 넣는다."""
        table_name = table_info.table_name
        qualified_name = f"{db_name}.{schema}.{table_name}"
        urn = self._generate_urn(qualified_name, self.settings.mssql_origin)

        description = self._source_description(table_info.table_comment)
        schema_fields, part_info = self._get_columns_fields(
            conn, table_info.object_id,
        )

        table_type = "PARTITIONED_TABLE" if part_info else "TABLE"

        properties = {"mssql.database": db_name}
        if table_info.filegroup_name:
            properties["mssql.filegroup"] = table_info.filegroup_name
        if table_info.row_count is not None:
            properties["mssql.row_count"] = str(table_info.row_count)
        if table_info.total_size_bytes is not None:
            properties["mssql.total_size"] = str(table_info.total_size_bytes)
        if part_info:
            properties["mssql.partition_function_type"] = part_info["function_type"]
            properties["mssql.partition_count"] = str(part_info["partition_count"])
            properties["mssql.partition_columns"] = ",".join(part_info["columns"])

        existing = self.client.get_dataset_by_urn(urn)
        if existing:
            dataset_id = existing["id"]
            self.client.update_dataset(dataset_id, self._apply_common_update({
                "qualified_name": qualified_name,
                "table_type": table_type,
            }, existing, description))
            self.client.update_schema_fields(dataset_id, schema_fields)
            # 생성 시와 같은 속성 집합으로 갱신(어댑터 소유 접두사 키만 교체, 사용자 속성 보존).
            self._sync_dataset_properties(dataset_id, existing, properties)
            result.updated += 1
            logger.debug("Updated: %s", qualified_name)
        else:
            created = self.client.create_dataset({
                "name": table_name,
                "datasource_id": datasource_id,
                "description": description,
                "origin": self.effective_origin,
                "qualified_name": qualified_name,
                "table_type": table_type,
                "schema_fields": schema_fields,
                "owners": [],
                # catalog 서버 schema 는 ``[{key, value}, ...]`` list 를 받는다.
                "properties": [{"key": k, "value": v} for k, v in properties.items()],
            })
            dataset_id = created["id"]
            result.created += 1
            logger.debug("Created: %s", qualified_name)

        # FK lineage 등록 — MSSQL 은 같은 database 내부 FK 만 지원.
        fk_entries = self._fetch_fk_entries(conn, db_name, table_info.object_id)
        # FK 가 모두 제거된 경우에도 빈 목록으로 교체해 이전 sync 의 FK lineage 를 지운다.
        # 등록은 실행 끝(_flush_fk_lineage)에 — 부모 테이블이 이번 실행에서 뒤에 생성돼도 연결되도록.
        self._queue_fk_lineage(dataset_id, qualified_name, fk_entries)

    def _fetch_fk_entries(self, conn, db_name: str, object_id: int) -> list[dict]:
        """이 테이블의 outgoing FK 를 ``[{source_urn, columns, description}]`` 으로 변환."""
        rows = conn.execute(_SQL_FOREIGN_KEYS, {"oid": object_id}).fetchall()
        fk_rows = [
            (r.constraint_name, f"{db_name}.{r.ref_schema}.{r.ref_table}", r.local_column, r.ref_column)
            for r in rows
        ]
        return group_fk_entries(
            fk_rows, lambda qn: self._generate_urn(qn, self.settings.mssql_origin),
        )

    def _sync_view(self, datasource_id, db_name, schema, view_info, conn, result):
        """뷰 하나를 카탈로그에 생성 또는 갱신한다(FK lineage 없음)."""
        view_name = view_info.view_name
        qualified_name = f"{db_name}.{schema}.{view_name}"
        urn = self._generate_urn(qualified_name, self.settings.mssql_origin)

        description = self._source_description(view_info.view_comment)
        schema_fields, _ = self._get_columns_fields(conn, view_info.object_id)
        properties = {"mssql.database": db_name}

        existing = self.client.get_dataset_by_urn(urn)
        if existing:
            dataset_id = existing["id"]
            self.client.update_dataset(dataset_id, self._apply_common_update({
                "qualified_name": qualified_name,
                "table_type": "VIEW",
            }, existing, description))
            self.client.update_schema_fields(dataset_id, schema_fields)
            # 생성 시와 같은 속성 집합으로 갱신(어댑터 소유 접두사 키만 교체, 사용자 속성 보존).
            self._sync_dataset_properties(dataset_id, existing, properties)
            result.updated += 1
        else:
            self.client.create_dataset({
                "name": view_name,
                "datasource_id": datasource_id,
                "description": description,
                "origin": self.effective_origin,
                "qualified_name": qualified_name,
                "table_type": "VIEW",
                "schema_fields": schema_fields,
                "owners": [],
                "properties": [{"key": k, "value": v} for k, v in properties.items()],
            })
            result.created += 1
