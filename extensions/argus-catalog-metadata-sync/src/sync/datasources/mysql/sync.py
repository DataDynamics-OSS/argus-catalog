# SPDX-License-Identifier: Apache-2.0
"""MySQL/MariaDB 메타데이터 동기화.

SQLAlchemy/PyMySQL 로 연결해 information_schema 에서 데이터베이스·테이블·컬럼 메타데이터
(PK, FK, 파티션, 엔진, 행 수·크기 등 통계)와 ``SHOW CREATE TABLE`` DDL 을 수집한다.

MySQL 에는 별도 스키마 개념이 없다 — database = schema.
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

_MYSQL_TYPE_MAP = {
    "tinyint": "TINYINT",
    "smallint": "SMALLINT",
    "mediumint": "INT",
    "int": "INT",
    "integer": "INT",
    "bigint": "BIGINT",
    "float": "FLOAT",
    "double": "DOUBLE",
    "decimal": "DECIMAL",
    "numeric": "DECIMAL",
    "bit": "BOOLEAN",
    "char": "CHAR",
    "varchar": "VARCHAR",
    "tinytext": "TEXT",
    "text": "TEXT",
    "mediumtext": "TEXT",
    "longtext": "TEXT",
    "binary": "BINARY",
    "varbinary": "BINARY",
    "tinyblob": "BINARY",
    "blob": "BINARY",
    "mediumblob": "BINARY",
    "longblob": "BINARY",
    "date": "DATE",
    "datetime": "TIMESTAMP",
    "timestamp": "TIMESTAMP",
    "time": "TIME",
    "year": "INT",
    "enum": "STRING",
    "set": "STRING",
    "json": "JSON",
    "geometry": "STRING",
    "point": "STRING",
    "linestring": "STRING",
    "polygon": "STRING",
    "multipoint": "STRING",
    "multilinestring": "STRING",
    "multipolygon": "STRING",
    "geometrycollection": "STRING",
}

# ── SQL Queries ──────────────────────────────────────────────────────────
# 모든 쿼리는 바인드 파라미터(:db, :table)를 쓴다 — 식별자 문자열 결합 없음.

_SQL_DATABASES = text("""
    SELECT SCHEMA_NAME FROM information_schema.SCHEMATA
    ORDER BY SCHEMA_NAME
""")

_SQL_TABLES = text("""
    SELECT TABLE_NAME, TABLE_TYPE, ENGINE, TABLE_COMMENT,
           TABLE_ROWS, DATA_LENGTH, INDEX_LENGTH, AUTO_INCREMENT,
           TABLE_COLLATION, CREATE_OPTIONS, ROW_FORMAT
    FROM information_schema.TABLES
    WHERE TABLE_SCHEMA = :db
      AND TABLE_TYPE IN ('BASE TABLE', 'VIEW')
    ORDER BY TABLE_NAME
""")

_SQL_COLUMNS = text("""
    SELECT ORDINAL_POSITION, COLUMN_NAME, DATA_TYPE, COLUMN_TYPE,
           IS_NULLABLE, COLUMN_DEFAULT, COLUMN_COMMENT, COLUMN_KEY, EXTRA,
           CHARACTER_SET_NAME, COLLATION_NAME
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = :db AND TABLE_NAME = :table
    ORDER BY ORDINAL_POSITION
""")

_SQL_PRIMARY_KEYS = text("""
    SELECT COLUMN_NAME
    FROM information_schema.KEY_COLUMN_USAGE
    WHERE TABLE_SCHEMA = :db AND TABLE_NAME = :table
      AND CONSTRAINT_NAME = 'PRIMARY'
    ORDER BY ORDINAL_POSITION
""")

# Outgoing FK — 이 테이블의 컬럼이 다른 테이블(PK/UNIQUE)을 참조하는 모든 컬럼 쌍.
# REFERENCED_TABLE_NAME 이 NULL 인 row 는 일반 PRIMARY/UNIQUE 제약이라 제외.
_SQL_FOREIGN_KEYS = text("""
    SELECT CONSTRAINT_NAME,
           COLUMN_NAME AS local_column,
           REFERENCED_TABLE_SCHEMA AS ref_db,
           REFERENCED_TABLE_NAME AS ref_table,
           REFERENCED_COLUMN_NAME AS ref_column,
           ORDINAL_POSITION
    FROM information_schema.KEY_COLUMN_USAGE
    WHERE TABLE_SCHEMA = :db
      AND TABLE_NAME = :table
      AND REFERENCED_TABLE_NAME IS NOT NULL
    ORDER BY CONSTRAINT_NAME, ORDINAL_POSITION
""")

_SQL_PARTITIONS = text("""
    SELECT PARTITION_METHOD, PARTITION_EXPRESSION
    FROM information_schema.PARTITIONS
    WHERE TABLE_SCHEMA = :db AND TABLE_NAME = :table
      AND PARTITION_NAME IS NOT NULL
    LIMIT 1
""")



def _quote_ident(name: str) -> str:
    """MySQL 계열 식별자 인용 — 내부 백틱은 두 번 겹쳐 이스케이프(미이스케이프 시 1064).

    ``text()`` 는 ``:word`` 를 바인드 파라미터로 해석하므로 콜론도 백슬래시로 이스케이프한다.
    """
    return "`" + name.replace("`", "``").replace(":", "\\:") + "`"

class MysqlMetadataSync(BaseDatasourceSync):
    """MySQL/MariaDB 메타데이터를 Argus Catalog 로 동기화한다."""

    datasource_name = "mysql"
    settings_prefix = "mysql"
    property_prefix = "mysql."

    def __init__(self, client: CatalogClient, settings):
        super().__init__(client)
        # 실행 중 전역 settings 변경(연결 설정 API)에 흔들리지 않도록 스냅샷 보관.
        self.settings = snapshot_settings(settings)
        # 같은 type 의 datasource 행이 여러 개일 수 있어 settings 의 datasource_id 우선.
        self.datasource_name = getattr(settings, "mysql_datasource_id", None) or "mysql"
        self._engine: Engine | None = None

    def connect(self) -> bool:
        """엔진을 만들고 ``SELECT 1`` 로 연결을 확인한다(오류 로그에서 비밀번호는 가림)."""
        try:
            s = self.settings
            url = build_db_url(
                "mysql+pymysql", s.mysql_username, s.mysql_password,
                s.mysql_host, s.mysql_port,
            )
            self._engine = create_engine(
                url, pool_size=2, max_overflow=3, pool_recycle=3600,
            )
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info("Connected to MySQL at %s:%d", s.mysql_host, s.mysql_port)
            return True
        except Exception as e:
            logger.error("Failed to connect to MySQL: %s",
                         redact(e, self.settings.mysql_password))
            return False

    def disconnect(self) -> None:
        """엔진을 dispose 해 연결 풀을 닫는다."""
        if self._engine:
            self._engine.dispose()
            self._engine = None

    def discover(self) -> list[dict]:
        """대상 DB 의 테이블·뷰 목록(columns_count 는 조회하지 않아 0)."""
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
                            "columns_count": 0,
                            "owner": "",
                        })
                except Exception as e:
                    logger.warning("Failed to discover tables in %s: %s", db_name, e)
        logger.debug("MySQL discover 완료: tables=%d", len(result))
        return result

    def sync(self) -> SyncResult:
        """대상 DB 의 테이블·뷰를 동기화하고 FK lineage 등록·삭제 반영까지 수행한다."""
        result = SyncResult(datasource=self.datasource_name)
        datasource = self._resolve_datasource(result)
        if not datasource:
            return result

        datasource_id = datasource["id"]
        with self._engine.connect() as conn:
            databases = self._get_databases(conn)
            logger.info("Syncing %d databases from MySQL", len(databases))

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
                logger.debug("MySQL DB 테이블 목록: db=%s tables=%d", db_name, len(rows))
                for row in rows:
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

        self._flush_fk_lineage()
        self._mark_removed_datasets(result)
        result.finished_at = datetime.now()
        logger.info(
            "MySQL sync completed: created=%d, updated=%d, skipped=%d, failed=%d, removed=%d",
            result.created, result.updated, result.skipped, result.failed, result.removed,
        )
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_databases(self, conn) -> list[str]:
        """대상 DB 목록 — ``mysql_databases`` 가 있으면 그 목록만, 없으면 제외 목록을 뺀 전체."""
        rows = conn.execute(_SQL_DATABASES).fetchall()
        all_dbs = [row.SCHEMA_NAME for row in rows]
        if self.settings.mysql_databases:
            return [db for db in all_dbs if db in self.settings.mysql_databases]
        return [
            db for db in all_dbs
            if db not in self.settings.mysql_exclude_databases
        ]

    def _map_mysql_type(self, data_type: str) -> str:
        """MySQL DATA_TYPE 을 카탈로그 타입으로 매핑(모르는 타입은 대문자 원문)."""
        return _MYSQL_TYPE_MAP.get(data_type.lower(), data_type.upper())

    def _sync_table(
        self, datasource_id: int, db_name: str, table_info, conn, result: SyncResult,
    ) -> None:
        """테이블 하나를 카탈로그에 생성 또는 갱신하고 FK lineage 를 대기열에 넣는다."""
        table_name = table_info.TABLE_NAME
        qualified_name = f"{db_name}.{table_name}"
        urn = self._generate_urn(qualified_name, self.settings.mysql_origin)

        table_type = "VIEW" if table_info.TABLE_TYPE == "VIEW" else "TABLE"
        description = self._source_description(table_info.TABLE_COMMENT)
        engine = table_info.ENGINE or ""

        # Columns
        col_rows = conn.execute(
            _SQL_COLUMNS, {"db": db_name, "table": table_name}
        ).fetchall()
        pk_rows = conn.execute(
            _SQL_PRIMARY_KEYS, {"db": db_name, "table": table_name}
        ).fetchall()
        pk_columns = {row.COLUMN_NAME for row in pk_rows}

        # Partition info
        part_info = self._get_partition_info(conn, db_name, table_name)

        schema_fields = []
        # DatasourceSpecificCard 의 COLUMNS grid 는 datasource_properties.columns 의 dict
        # 구조를 그대로 읽는다. mysql 키: key / default / extra / charset / collation.
        column_meta: dict[str, dict[str, str]] = {}
        for col in col_rows:
            schema_fields.append({
                "field_path": col.COLUMN_NAME,
                "field_type": self._map_mysql_type(col.DATA_TYPE),
                "native_type": col.COLUMN_TYPE,
                "description": col.COLUMN_COMMENT or "",
                "nullable": str(col.IS_NULLABLE == "YES").lower(),
                "ordinal": col.ORDINAL_POSITION - 1,
                "is_primary_key": str(col.COLUMN_NAME in pk_columns).lower(),
            })
            column_meta[col.COLUMN_NAME] = {
                "key": col.COLUMN_KEY or "",
                "default": "" if col.COLUMN_DEFAULT is None else str(col.COLUMN_DEFAULT),
                "extra": col.EXTRA or "",
                "charset": col.CHARACTER_SET_NAME or "",
                "collation": col.COLLATION_NAME or "",
            }

        # Properties
        properties = {
            "mysql.database": db_name,
        }
        if engine:
            properties["mysql.engine"] = engine
        if table_info.ROW_FORMAT:
            properties["mysql.row_format"] = table_info.ROW_FORMAT
        if table_info.TABLE_COLLATION:
            properties["mysql.collation"] = table_info.TABLE_COLLATION
        if table_info.TABLE_ROWS is not None:
            properties["mysql.table_rows"] = str(table_info.TABLE_ROWS)
        if table_info.DATA_LENGTH is not None:
            properties["mysql.data_length"] = str(table_info.DATA_LENGTH)
        if table_info.INDEX_LENGTH is not None:
            properties["mysql.index_length"] = str(table_info.INDEX_LENGTH)
        if table_info.AUTO_INCREMENT is not None:
            properties["mysql.auto_increment"] = str(table_info.AUTO_INCREMENT)
        if table_info.CREATE_OPTIONS:
            properties["mysql.create_options"] = table_info.CREATE_OPTIONS
        if part_info:
            properties["mysql.partition_method"] = part_info["method"]
            properties["mysql.partition_expression"] = part_info["expression"]

        storage_format = engine.upper() if engine else None

        # ``SHOW CREATE TABLE`` 결과의 두 번째 컬럼이 CREATE 문 원본. view 도 동일 구문.
        ddl = self._get_create_table_ddl(conn, db_name, table_name)

        # UI 의 DatasourceSpecificCard 는 datasource_properties.columns 에서 column 메타를 읽는다.
        datasource_props = {"columns": column_meta} if column_meta else None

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
            if datasource_props:
                update_payload["datasource_properties"] = datasource_props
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
            if datasource_props:
                payload["datasource_properties"] = datasource_props
            created = self.client.create_dataset(payload)
            dataset_id = created["id"]
            result.created += 1
            logger.debug("Created: %s", qualified_name)

        # FK lineage 등록 — 부모가 아직 catalog 에 없으면 catalog 가 skip 카운트로 응답.
        fk_entries = self._fetch_fk_entries(conn, db_name, table_name)
        # FK 가 모두 제거된 경우에도 빈 목록으로 교체해 이전 sync 의 FK lineage 를 지운다.
        # 등록은 실행 끝(_flush_fk_lineage)에 — 부모 테이블이 이번 실행에서 뒤에 생성돼도 연결되도록.
        self._queue_fk_lineage(dataset_id, qualified_name, fk_entries)

    def _fetch_fk_entries(self, conn, db_name: str, table_name: str) -> list[dict]:
        """이 테이블의 outgoing FK 를 ``[{source_urn, columns, description}]`` 형식으로 변환."""
        rows = conn.execute(_SQL_FOREIGN_KEYS, {"db": db_name, "table": table_name}).fetchall()
        fk_rows = [
            (r.CONSTRAINT_NAME, f"{r.ref_db}.{r.ref_table}", r.local_column, r.ref_column)
            for r in rows
        ]
        return group_fk_entries(
            fk_rows, lambda qn: self._generate_urn(qn, self.settings.mysql_origin),
        )

    def _get_create_table_ddl(self, conn, db: str, table: str) -> str:
        """SHOW CREATE TABLE 결과의 ``Create Table`` 컬럼을 그대로 반환."""
        try:
            rows = conn.execute(text(f"SHOW CREATE TABLE {_quote_ident(db)}.{_quote_ident(table)}")).fetchall()
            if rows:
                # 일반 테이블이면 (name, ddl) — VIEW 면 (name, ddl, charset, collation)
                return rows[0][1] or ""
        except Exception as e:
            logger.warning("SHOW CREATE TABLE failed for %s.%s: %s", db, table, e)
        return ""

    def _get_partition_info(self, conn, db_name: str, table_name: str) -> dict | None:
        """첫 파티션의 method/expression. 파티션이 없거나 조회 실패면 None."""
        try:
            rows = conn.execute(
                _SQL_PARTITIONS, {"db": db_name, "table": table_name}
            ).fetchall()
            if rows:
                return {
                    "method": rows[0].PARTITION_METHOD or "",
                    "expression": rows[0].PARTITION_EXPRESSION or "",
                }
        except Exception as e:
            logger.debug("MySQL 파티션 정보 조회 실패(무시): table=%s.%s error=%s",
                         db_name, table_name, e)
        return None
