# SPDX-License-Identifier: Apache-2.0
"""PostgreSQL 메타데이터 동기화.

SQLAlchemy/psycopg2 로 연결해 pg_catalog 에서 데이터베이스·스키마·테이블·컬럼 메타데이터
(PK, 컬럼 제약, FK, 파티션 키, 인덱스, 테이블 통계)와 DDL 을 수집한다. DB 마다 별도 엔진을 쓴다.

Greenplum sync 와 쿼리 패턴을 공유하지만 GP 전용 기능(분산 키, AO 스토리지)은 없다.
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

_PG_TYPE_MAP = {
    "int2": "SMALLINT", "int4": "INT", "int8": "BIGINT",
    "float4": "FLOAT", "float8": "DOUBLE",
    "numeric": "DECIMAL", "bool": "BOOLEAN",
    "varchar": "VARCHAR", "bpchar": "CHAR", "text": "TEXT",
    "timestamp": "TIMESTAMP", "timestamptz": "TIMESTAMP",
    "date": "DATE", "time": "TIME", "timetz": "TIME",
    "bytea": "BINARY", "json": "JSON", "jsonb": "JSON",
    "uuid": "UUID", "xml": "XML",
    "inet": "STRING", "cidr": "STRING", "macaddr": "STRING",
    "money": "DECIMAL", "interval": "STRING",
    "bit": "STRING", "varbit": "STRING",
    "tsvector": "STRING", "tsquery": "STRING",
    "oid": "INT",
    # Array types
    "_int2": "ARRAY<SMALLINT>", "_int4": "ARRAY<INT>", "_int8": "ARRAY<BIGINT>",
    "_float4": "ARRAY<FLOAT>", "_float8": "ARRAY<DOUBLE>",
    "_numeric": "ARRAY<DECIMAL>", "_bool": "ARRAY<BOOLEAN>",
    "_varchar": "ARRAY<VARCHAR>", "_bpchar": "ARRAY<CHAR>", "_text": "ARRAY<TEXT>",
    "_timestamp": "ARRAY<TIMESTAMP>", "_timestamptz": "ARRAY<TIMESTAMP>",
    "_date": "ARRAY<DATE>", "_json": "ARRAY<JSON>", "_jsonb": "ARRAY<JSON>",
    "_uuid": "ARRAY<UUID>", "_bytea": "ARRAY<BINARY>",
    # Range types
    "int4range": "RANGE<INT>", "int8range": "RANGE<BIGINT>",
    "numrange": "RANGE<DECIMAL>",
    "tsrange": "RANGE<TIMESTAMP>", "tstzrange": "RANGE<TIMESTAMP>",
    "daterange": "RANGE<DATE>",
}

_RELKIND_MAP = {
    "r": "TABLE", "p": "PARTITIONED_TABLE", "v": "VIEW",
    "m": "MATERIALIZED_VIEW", "f": "FOREIGN_TABLE",
}

_PARTITION_STRATEGY_MAP = {"r": "RANGE", "l": "LIST", "h": "HASH"}


def _pg_storage_format(relkind: str, relpersistence: str | None) -> str:
    """relkind/relpersistence 로 실제 스토리지 형태를 도출 (상수 HEAP 하드코딩 대체)."""
    if relkind == "f":
        return "FOREIGN"
    if relkind == "v":
        return "VIEW"
    if relkind == "m":
        return "MATERIALIZED_VIEW"
    if relpersistence == "u":
        return "UNLOGGED"
    if relpersistence == "t":
        return "TEMPORARY"
    return "HEAP"

# ── SQL Queries ──────────────────────────────────────────────────────────
# 모든 쿼리는 바인드 파라미터(:schema, :oid, :table)를 쓴다.

_SQL_DATABASES = text("""
    SELECT datname FROM pg_database
    WHERE datistemplate = false ORDER BY datname
""")

_SQL_SCHEMAS = text("""
    SELECT nspname FROM pg_namespace
    WHERE nspname NOT LIKE 'pg_%' AND nspname != 'information_schema'
    ORDER BY nspname
""")

_SQL_TABLES = text("""
    SELECT c.oid, c.relname, c.relkind, c.relpersistence,
           pg_catalog.obj_description(c.oid, 'pg_class') AS comment,
           t.spcname AS tablespace,
           pg_catalog.pg_table_size(c.oid) AS table_size,
           c.reltuples::bigint AS estimated_rows,
           r.rolname AS owner
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    LEFT JOIN pg_tablespace t ON t.oid = c.reltablespace
    LEFT JOIN pg_roles r ON r.oid = c.relowner
    WHERE n.nspname = :schema AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
    ORDER BY c.relname
""")

# view / materialized view 정의 — 이름은 PG 규칙대로 필요한 경우에만 인용(quote_ident).
_SQL_VIEW_DEF = text("""
    SELECT pg_catalog.quote_ident(n.nspname) || '.' || pg_catalog.quote_ident(c.relname) AS qname,
           pg_catalog.pg_get_viewdef(c.oid, true) AS viewdef
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.oid = :oid
""")

# 선언적 파티션(PG10+) / 상속 관계 — DDL 의 PARTITION OF / PARTITION BY / INHERITS 절 재구성용.
# 부모 이름은 스키마 한정 + quote_ident 로 돌려준다(상속 순서는 inhseqno).
_SQL_TABLE_HIERARCHY = text("""
    SELECT pg_catalog.quote_ident(n.nspname) || '.' || pg_catalog.quote_ident(c.relname) AS qname,
           c.relispartition,
           CASE WHEN c.relispartition THEN pg_catalog.pg_get_expr(c.relpartbound, c.oid) END
               AS partbound,
           CASE WHEN c.relkind = 'p' THEN pg_catalog.pg_get_partkeydef(c.oid) END AS partkey,
           ARRAY(
               SELECT pg_catalog.quote_ident(pn.nspname) || '.' || pg_catalog.quote_ident(pc.relname)
               FROM pg_inherits i
               JOIN pg_class pc ON pc.oid = i.inhparent
               JOIN pg_namespace pn ON pn.oid = pc.relnamespace
               WHERE i.inhrelid = c.oid
               ORDER BY i.inhseqno
           ) AS parents
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.oid = :oid
""")

# PG<10 (relispartition / pg_get_partkeydef 없음) 폴백 — 상속 부모만.
_SQL_TABLE_INHERITS_LEGACY = text("""
    SELECT NULL AS qname, false AS relispartition, NULL AS partbound, NULL AS partkey,
           ARRAY(
               SELECT pg_catalog.quote_ident(pn.nspname) || '.' || pg_catalog.quote_ident(pc.relname)
               FROM pg_inherits i
               JOIN pg_class pc ON pc.oid = i.inhparent
               JOIN pg_namespace pn ON pn.oid = pc.relnamespace
               WHERE i.inhrelid = :oid
               ORDER BY i.inhseqno
           ) AS parents
""")


def _compose_table_ddl(base_ddl: str, info) -> str:
    """reflect 로 만든 ``CREATE TABLE`` 에 파티션/상속 절을 사실대로 붙인다.

    - 파티션 자식(relispartition): ``CREATE TABLE <child> PARTITION OF <schema.parent> <bound>``
      (컬럼 목록은 부모에서 오므로 생략 — PG 문법상 PARTITION OF 에 컬럼 정의를 둘 수 없다)
    - 파티션 부모(relkind 'p'): ``... PARTITION BY <pg_get_partkeydef>`` 추가
    - 일반 상속 자식: ``INHERITS (<schema.parent>, ...)`` — 부모를 스키마 한정
    ``info`` 가 없으면(조회 실패) reflect 결과를 그대로 둔다.
    """
    if not base_ddl or info is None:
        return base_ddl
    parents = list(info.parents or [])
    if info.relispartition and info.qname and parents and info.partbound:
        ddl = f"CREATE TABLE {info.qname} PARTITION OF {parents[0]}\n{info.partbound}"
    else:
        ddl = base_ddl
        if parents:
            ddl = f"{ddl}\nINHERITS ({', '.join(parents)})"
    if info.partkey:
        ddl = f"{ddl}\nPARTITION BY {info.partkey}"
    return ddl

_SQL_COLUMNS = text("""
    SELECT a.attnum, a.attname,
           pg_catalog.format_type(a.atttypid, a.atttypmod) AS data_type,
           t.typname AS native_type, a.attnotnull,
           pg_catalog.col_description(a.attrelid, a.attnum) AS comment,
           pg_get_expr(ad.adbin, ad.adrelid) AS column_default
    FROM pg_attribute a
    JOIN pg_type t ON t.oid = a.atttypid
    LEFT JOIN pg_attrdef ad
      ON ad.adrelid = a.attrelid AND ad.adnum = a.attnum
    WHERE a.attrelid = :oid AND a.attnum > 0 AND NOT a.attisdropped
    ORDER BY a.attnum
""")

# ColumnsGrid 의 ``Constraints`` 컬럼용 — PRIMARY KEY / UNIQUE / FOREIGN KEY 만 모음.
# 모든 컬럼 단위 constraint 를 한 번에 가져와 column_name 으로 group 한다.
_SQL_COLUMN_CONSTRAINTS = text("""
    SELECT a.attname AS column_name,
           con.contype,
           CASE WHEN con.contype = 'f'
                THEN ref_ns.nspname || '.' || ref_cls.relname || '(' || ref_att.attname || ')'
                ELSE NULL
           END AS references
    FROM pg_constraint con
    JOIN pg_class cls ON cls.oid = con.conrelid
    JOIN pg_namespace ns ON ns.oid = cls.relnamespace
    CROSS JOIN LATERAL unnest(con.conkey) WITH ORDINALITY AS k(attnum, n)
    JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.attnum
    LEFT JOIN pg_class ref_cls ON ref_cls.oid = con.confrelid
    LEFT JOIN pg_namespace ref_ns ON ref_ns.oid = ref_cls.relnamespace
    LEFT JOIN pg_attribute ref_att
      ON ref_att.attrelid = con.confrelid
     AND ref_att.attnum = con.confkey[k.n]
    WHERE con.conrelid = :oid AND con.contype IN ('p', 'u', 'f')
    ORDER BY a.attnum, con.contype
""")

_SQL_INDEXES = text("""
    SELECT indexname AS name, indexdef AS definition
    FROM pg_indexes
    WHERE schemaname = :schema AND tablename = :table
    ORDER BY indexname
""")

# Outgoing FK — conrelid 가 이 테이블이고 contype='f' 인 모든 constraint.
# conkey/confkey 배열 element 가 같은 ordinal 의 column pair 를 이룬다.
# PG FK 는 DB 를 넘지 못하므로 참조 DB 는 current_database() 로 채운다.
_SQL_FOREIGN_KEYS = text("""
    SELECT con.conname AS constraint_name,
           local_att.attname AS local_column,
           ref_ns.nspname AS ref_schema,
           ref_cls.relname AS ref_table,
           ref_db.datname AS ref_db,
           ref_att.attname AS ref_column,
           k.n AS ordinal
    FROM pg_constraint con
    JOIN pg_class cls ON cls.oid = con.conrelid
    CROSS JOIN LATERAL unnest(con.conkey) WITH ORDINALITY AS k(attnum, n)
    JOIN pg_attribute local_att
      ON local_att.attrelid = con.conrelid AND local_att.attnum = k.attnum
    JOIN pg_class ref_cls ON ref_cls.oid = con.confrelid
    JOIN pg_namespace ref_ns ON ref_ns.oid = ref_cls.relnamespace
    JOIN pg_attribute ref_att
      ON ref_att.attrelid = con.confrelid
     AND ref_att.attnum = con.confkey[k.n]
    CROSS JOIN pg_database ref_db
    WHERE con.conrelid = :oid
      AND con.contype = 'f'
      AND ref_db.datname = current_database()
    ORDER BY con.conname, k.n
""")

_SQL_PRIMARY_KEYS = text("""
    SELECT a.attname
    FROM pg_constraint con
    CROSS JOIN LATERAL unnest(con.conkey) WITH ORDINALITY AS k(attnum, n)
    JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.attnum
    WHERE con.conrelid = :oid AND con.contype = 'p'
    ORDER BY k.n
""")

_SQL_PARTITIONS = text("""
    SELECT pt.partstrat,
           array_agg(a.attname ORDER BY k.n) AS partition_columns
    FROM pg_partitioned_table pt
    CROSS JOIN LATERAL unnest(pt.partattrs::int[]) WITH ORDINALITY AS k(attnum, n)
    JOIN pg_attribute a ON a.attrelid = pt.partrelid AND a.attnum = k.attnum
    WHERE pt.partrelid = :oid
    GROUP BY pt.partstrat
""")


class PostgresqlMetadataSync(BaseDatasourceSync):
    """PostgreSQL 메타데이터를 Argus Catalog 로 동기화한다."""

    datasource_name = "postgresql"
    settings_prefix = "postgresql"
    property_prefix = "postgresql."

    def __init__(self, client: CatalogClient, settings):
        super().__init__(client)
        # 실행 중 전역 settings 변경(연결 설정 API)에 흔들리지 않도록 스냅샷 보관.
        self.settings = snapshot_settings(settings)
        # 같은 type 의 datasource 행이 여러 개일 수 있어 settings 의 datasource_id 를
        # 우선 사용. 기본 "postgresql" 이면 type fallback 으로 매칭된다.
        self.datasource_name = getattr(settings, "postgresql_datasource_id", None) or "postgresql"
        self._engines: dict[str, Engine] = {}

    def connect(self) -> bool:
        """초기 DB(``postgresql_database`` 또는 postgres)에 연결을 확인하고 엔진을 보관한다."""
        try:
            initial_db = self.settings.postgresql_database or "postgres"
            engine = self._create_engine(initial_db)
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            self._engines[initial_db] = engine
            logger.info(
                "Connected to PostgreSQL at %s:%d",
                self.settings.postgresql_host, self.settings.postgresql_port,
            )
            return True
        except Exception as e:
            logger.error("Failed to connect to PostgreSQL: %s",
                         redact(e, self.settings.postgresql_password))
            return False

    def disconnect(self) -> None:
        """보관한 모든 엔진을 dispose 한다(오류는 무시)."""
        for engine in self._engines.values():
            try:
                engine.dispose()
            except Exception as e:
                logger.debug("PostgreSQL 엔진 dispose 오류 무시: %s", e)
        self._engines.clear()

    def discover(self) -> list[dict]:
        """대상 DB·스키마의 테이블 목록(columns_count 는 조회하지 않아 0)."""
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
                                "table": row.relname,
                                "qualified_name": f"{db_name}.{schema}.{row.relname}",
                                "table_type": _RELKIND_MAP.get(row.relkind, "TABLE"),
                                "columns_count": 0,
                                "owner": row.owner or "",
                            })
            except Exception as e:
                logger.warning("Failed to discover in %s: %s", db_name, e)
            finally:
                if db_name not in self._engines:
                    engine.dispose()
        logger.debug("PostgreSQL discover 완료: tables=%d", len(result))
        return result

    def sync(self) -> SyncResult:
        """대상 DB 들을 순회해 동기화하고 FK lineage 등록·삭제 반영까지 수행한다."""
        result = SyncResult(datasource=self.datasource_name)
        datasource = self._resolve_datasource(result)
        if not datasource:
            return result

        datasource_id = datasource["id"]
        databases = self._get_databases()
        logger.info("Syncing %d databases from PostgreSQL", len(databases))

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
            "PostgreSQL sync completed: created=%d, updated=%d, skipped=%d, failed=%d, removed=%d",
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
            "postgresql+psycopg2", s.postgresql_username, s.postgresql_password,
            s.postgresql_host, s.postgresql_port, database,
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
                           redact(e, self.settings.postgresql_password))
            return None
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return engine
        except Exception as e:
            engine.dispose()  # 연결 실패한 엔진도 풀을 정리(누수 방지)
            logger.warning("Cannot connect to database %s: %s", database,
                           redact(e, self.settings.postgresql_password))
            return None

    def _get_databases(self) -> list[str]:
        """대상 DB 목록.

        ``postgresql_database`` 가 지정되면 그 DB 하나만(databases/exclude 목록 무시), 아니면
        초기 엔진으로 pg_database 를 조회해 포함/제외 목록을 적용한다.
        """
        if self.settings.postgresql_database:
            return [self.settings.postgresql_database]
        initial_db = list(self._engines.keys())[0] if self._engines else "postgres"
        engine = self._engines.get(initial_db)
        if not engine:
            return []
        with engine.connect() as conn:
            rows = conn.execute(_SQL_DATABASES).fetchall()
            all_dbs = [row.datname for row in rows]
        if self.settings.postgresql_databases:
            return [db for db in all_dbs if db in self.settings.postgresql_databases]
        return [
            db for db in all_dbs
            if db not in self.settings.postgresql_exclude_databases
        ]

    def _get_schemas(self, conn) -> list[str]:
        """대상 스키마 목록(pg_* 와 information_schema 는 SQL 에서 이미 제외)."""
        rows = conn.execute(_SQL_SCHEMAS).fetchall()
        all_schemas = [row.nspname for row in rows]
        if self.settings.postgresql_schemas:
            return [s for s in all_schemas if s in self.settings.postgresql_schemas]
        return [
            s for s in all_schemas
            if s not in self.settings.postgresql_exclude_schemas
        ]

    def _map_pg_type(self, native_type: str, data_type: str) -> str:
        """typname(native_type) 매핑을 우선하고, 없으면 format_type 문자열(data_type)로 매핑한다.

        ``[]`` 로 끝나면 ARRAY<...>, 모르는 타입은 괄호 앞부분을 대문자로 돌려준다.
        """
        mapped = _PG_TYPE_MAP.get(native_type)
        if mapped:
            return mapped
        if data_type.endswith("[]"):
            base = data_type[:-2].split("(")[0].strip().lower()
            base_map = {
                "integer": "INT", "smallint": "SMALLINT", "bigint": "BIGINT",
                "real": "FLOAT", "double precision": "DOUBLE", "numeric": "DECIMAL",
                "boolean": "BOOLEAN", "character varying": "VARCHAR", "text": "TEXT",
                "timestamp without time zone": "TIMESTAMP",
                "timestamp with time zone": "TIMESTAMP", "date": "DATE",
                "json": "JSON", "jsonb": "JSON", "uuid": "UUID", "bytea": "BINARY",
            }
            inner = base_map.get(base, base.upper())
            return f"ARRAY<{inner}>"
        base = data_type.split("(")[0].strip().lower()
        fmt_map = {
            "integer": "INT", "smallint": "SMALLINT", "bigint": "BIGINT",
            "real": "FLOAT", "double precision": "DOUBLE", "numeric": "DECIMAL",
            "boolean": "BOOLEAN", "character varying": "VARCHAR", "character": "CHAR",
            "text": "TEXT", "bytea": "BINARY",
            "timestamp without time zone": "TIMESTAMP",
            "timestamp with time zone": "TIMESTAMP",
            "date": "DATE", "time without time zone": "TIME",
            "time with time zone": "TIME", "json": "JSON", "jsonb": "JSON",
            "uuid": "UUID", "xml": "XML", "money": "DECIMAL", "interval": "STRING",
        }
        return fmt_map.get(base, base.upper())

    def _sync_database(self, datasource_id: int, db_name: str, result: SyncResult):
        """DB 하나의 모든 대상 스키마·테이블을 동기화한다(이 함수가 만든 엔진은 끝에서 dispose)."""
        engine = self._get_engine(db_name)
        if not engine:
            result.errors.append(f"Cannot connect to database: {db_name}")
            return
        try:
            with engine.connect() as conn:
                for schema in self._get_schemas(conn):
                    rows = conn.execute(_SQL_TABLES, {"schema": schema}).fetchall()
                    # 원본 삭제 반영용 — 목록 조회에 성공한 schema 와 그 테이블을 먼저 기록.
                    for row in rows:
                        self._mark_seen(f"{db_name}.{schema}.{row.relname}")
                    self._mark_scope_scanned(f"{db_name}.{schema}")
                    logger.debug("PostgreSQL 스키마 테이블 목록: db=%s schema=%s tables=%d",
                                 db_name, schema, len(rows))
                    for row in rows:
                        try:
                            self._sync_table(
                                datasource_id, db_name, schema, row, conn, result,
                            )
                        except Exception as e:
                            qname = f"{db_name}.{schema}.{row.relname}"
                            if self._skip_manual_mapped(result, qname, e):
                                continue
                            logger.error("Failed to sync %s: %s", qname, e)
                            result.failed += 1
                            result.errors.append(f"{qname}: {e}")
                            # 원본 쿼리 오류면 커넥션 트랜잭션이 aborted 상태 — 다음 테이블 전에 되돌린다
                            conn.rollback()
        finally:
            if db_name not in self._engines:
                engine.dispose()

    def _sync_table(
        self, datasource_id, db_name, schema, table_info, conn, result,
    ):
        """테이블 하나를 카탈로그에 생성 또는 갱신하고 FK lineage 를 대기열에 넣는다."""
        table_name = table_info.relname
        table_oid = table_info.oid
        qualified_name = f"{db_name}.{schema}.{table_name}"
        urn = self._generate_urn(qualified_name, self.settings.postgresql_origin)

        table_type = _RELKIND_MAP.get(table_info.relkind, "TABLE")
        storage_format = _pg_storage_format(
            table_info.relkind, getattr(table_info, "relpersistence", None),
        )
        description = self._source_description(table_info.comment)

        col_rows = conn.execute(_SQL_COLUMNS, {"oid": table_oid}).fetchall()
        pk_rows = conn.execute(_SQL_PRIMARY_KEYS, {"oid": table_oid}).fetchall()
        pk_columns = {row.attname for row in pk_rows}
        part_info = self._get_partition_info(conn, table_oid)
        part_columns = set(part_info.get("columns", []))

        # 컬럼 단위 constraints (PK / UNIQUE / FK) 를 미리 모아 ColumnsGrid 에 넘긴다.
        constraint_rows = conn.execute(_SQL_COLUMN_CONSTRAINTS, {"oid": table_oid}).fetchall()
        constraints_by_col: dict[str, list[dict]] = {}
        _CONTYPE_LABEL = {"p": "PRIMARY KEY", "u": "UNIQUE", "f": "FOREIGN KEY"}
        for cr in constraint_rows:
            entry: dict = {"type": _CONTYPE_LABEL.get(cr.contype, cr.contype)}
            if cr.references:
                entry["references"] = cr.references
            constraints_by_col.setdefault(cr.column_name, []).append(entry)

        schema_fields = []
        column_meta: dict[str, dict] = {}
        for ordinal, col in enumerate(col_rows):
            schema_fields.append({
                "field_path": col.attname,
                "field_type": self._map_pg_type(col.native_type, col.data_type),
                "native_type": col.data_type,
                "description": col.comment or "",
                "nullable": str(not col.attnotnull).lower(),
                "ordinal": ordinal,
                "is_primary_key": str(col.attname in pk_columns).lower(),
                "is_partition_key": str(col.attname in part_columns).lower(),
            })
            column_meta[col.attname] = {
                "default": col.column_default or "",
                "constraints": constraints_by_col.get(col.attname, []),
            }

        properties = {"postgresql.database": db_name}
        if table_info.tablespace:
            properties["postgresql.tablespace"] = table_info.tablespace
        if table_info.table_size is not None and table_info.table_size >= 0:
            properties["postgresql.table_size"] = str(table_info.table_size)
        if table_info.estimated_rows is not None and table_info.estimated_rows >= 0:
            properties["postgresql.estimated_rows"] = str(table_info.estimated_rows)
        if part_info and part_info.get("columns"):
            properties["postgresql.partition_strategy"] = part_info.get("strategy", "")
            properties["postgresql.partition_columns"] = ",".join(part_info["columns"])

        # PostgreSQL 은 표준 ``SHOW CREATE TABLE`` 이 없어 SQLAlchemy 가 reflect 한
        # Table 메타데이터로부터 ``CREATE TABLE`` 문을 합성한다. partition / index /
        # trigger 등 일부 디테일은 누락될 수 있지만 컬럼 구조 정도는 충실히 나온다.
        # _sync_database 가 연 엔진(conn.engine)을 그대로 쓴다 — 별도 엔진을 만들어 self._engines 에
        # 넣으면 _sync_database finally 의 dispose 판정(``db_name not in self._engines``)을 우회해
        # 다중 DB 모드에서 실행마다 DB 당 엔진·풀이 누수된다.
        # view / materialized view 는 CREATE TABLE 로 합성하면 사실과 다르므로 relkind 별로 분기한다.
        ddl = self._get_ddl(conn, db_name, schema, table_name, table_oid, table_info.relkind)

        # DatasourceSpecificCard 의 COLUMNS / INDEXES grid 가 읽는 자리.
        index_rows = conn.execute(_SQL_INDEXES, {"schema": schema, "table": table_name}).fetchall()
        indexes = [{"name": r.name, "definition": r.definition} for r in index_rows]
        datasource_props: dict = {}
        if column_meta:
            datasource_props["columns"] = column_meta
        if indexes:
            datasource_props["indexes"] = indexes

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
            owners = []
            if table_info.owner:
                owners.append({"owner_name": table_info.owner, "owner_type": "TECHNICAL_OWNER"})
            payload = {
                "name": table_name,
                "datasource_id": datasource_id,
                "description": description,
                "origin": self.effective_origin,
                "qualified_name": qualified_name,
                "table_type": table_type,
                "storage_format": storage_format,
                "schema_fields": schema_fields,
                "owners": owners,
                # catalog 서버 schema 는 properties 를 ``[{key, value}, ...]`` list 로 받는다.
                # 어댑터 내부에서는 dict 로 모았으니 보내기 직전에 변환.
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

        # FK lineage 등록 — 부모가 catalog 에 없으면 catalog 가 skip 카운트로 응답.
        fk_entries = self._fetch_fk_entries(conn, db_name, table_oid)
        # FK 가 모두 제거된 경우에도 빈 목록으로 교체해 이전 sync 의 FK lineage 를 지운다.
        # 등록은 실행 끝(_flush_fk_lineage)에 — 부모 테이블이 이번 실행에서 뒤에 생성돼도 연결되도록.
        self._queue_fk_lineage(dataset_id, qualified_name, fk_entries)

    def _fetch_fk_entries(self, conn, db_name: str, table_oid: int) -> list[dict]:
        """이 테이블의 outgoing FK 를 ``[{source_urn, columns, description}]`` 형식으로 변환."""
        rows = conn.execute(_SQL_FOREIGN_KEYS, {"oid": table_oid}).fetchall()
        fk_rows = [
            (r.constraint_name, f"{r.ref_db}.{r.ref_schema}.{r.ref_table}", r.local_column, r.ref_column)
            for r in rows
        ]
        return group_fk_entries(
            fk_rows, lambda qn: self._generate_urn(qn, self.settings.postgresql_origin),
        )

    def _get_ddl(
        self, conn, db_name: str, schema: str, table_name: str, table_oid: int, relkind: str,
    ) -> str:
        """relkind 별 DDL.

        - ``v`` / ``m``: ``CREATE [MATERIALIZED] VIEW <schema>.<name> AS`` + ``pg_get_viewdef``
        - ``f`` (foreign table): 원격 정의를 재구성할 수 없으므로 DDL 을 비운다(빈 문자열)
        - 그 외(``r``/``p``): SQLAlchemy reflect 로 ``CREATE TABLE`` 합성
        """
        if relkind == "f":
            return ""
        if relkind in ("v", "m"):
            try:
                # 실패를 삼키는 선택적 조회 — savepoint 로 감싸 트랜잭션이 aborted 로 남지 않게 한다
                with conn.begin_nested():
                    row = conn.execute(_SQL_VIEW_DEF, {"oid": table_oid}).fetchone()
            except Exception as e:
                logger.warning("Failed to read view definition for %s.%s.%s: %s",
                               db_name, schema, table_name, e)
                return ""
            if row is None or not row.qname or row.viewdef is None:
                return ""
            kind = "MATERIALIZED VIEW" if relkind == "m" else "VIEW"
            return f"CREATE {kind} {row.qname} AS\n{row.viewdef.strip()}"
        ddl = self._get_create_table_ddl(conn.engine, db_name, schema, table_name)
        return _compose_table_ddl(ddl, self._get_table_hierarchy(conn, table_oid))

    def _get_table_hierarchy(self, conn, table_oid: int):
        """파티션/상속 정보 1행(없거나 실패 시 None). PG<10 은 상속만 폴백 조회."""
        for stmt in (_SQL_TABLE_HIERARCHY, _SQL_TABLE_INHERITS_LEGACY):
            try:
                # 실패를 삼키는 선택적 조회 — savepoint 로 감싸 트랜잭션이 aborted 로 남지 않게 한다
                with conn.begin_nested():
                    return conn.execute(stmt, {"oid": table_oid}).fetchone()
            except Exception as e:
                logger.debug("Partition/inheritance lookup failed for oid %s: %s", table_oid, e)
        return None

    def _get_create_table_ddl(
        self, engine: Engine, db_name: str, schema: str, table_name: str,
    ) -> str:
        """SQLAlchemy reflect 로 PostgreSQL CREATE TABLE 문을 합성.

        ``engine`` 은 호출자(_sync_database)가 소유·정리하는 엔진이며 여기서 새로 만들거나
        ``self._engines`` 에 등록하지 않는다(엔진 수명은 호출자 finally/disconnect 가 관리).
        """
        try:
            from sqlalchemy import MetaData, Table
            from sqlalchemy.schema import CreateTable

            metadata = MetaData()
            tbl = Table(table_name, metadata, autoload_with=engine, schema=schema)
            # reflect 된 INHERITS 는 부모가 스키마 미한정이고 파티션 자식까지 INHERITS 로 그려
            # 의미가 틀린다 — 여기선 떼고 _get_ddl 이 카탈로그 기준으로 다시 붙인다.
            tbl.dialect_options["postgresql"]["inherits"] = None
            return str(CreateTable(tbl).compile(engine)).strip()
        except Exception as e:
            logger.warning("Failed to reflect CREATE TABLE for %s.%s.%s: %s",
                           db_name, schema, table_name, e)
            return ""

    def _get_partition_info(self, conn, table_oid: int) -> dict:
        """선언적 파티션 부모의 전략·파티션 컬럼. 파티션 테이블이 아니거나 실패하면 빈 dict."""
        try:
            # 실패를 삼키는 선택적 조회(PG<10 은 pg_partitioned_table 없음) — savepoint 로 감싸야
            # 트랜잭션이 aborted 로 남아 이후 테이블이 연쇄 실패하지 않는다
            with conn.begin_nested():
                rows = conn.execute(_SQL_PARTITIONS, {"oid": table_oid}).fetchall()
            if rows:
                return {
                    "strategy": _PARTITION_STRATEGY_MAP.get(
                        rows[0].partstrat, rows[0].partstrat
                    ),
                    "columns": rows[0].partition_columns or [],
                }
        except Exception as e:
            logger.debug("PostgreSQL 파티션 정보 조회 실패(무시): oid=%s error=%s", table_oid, e)
        return {}
