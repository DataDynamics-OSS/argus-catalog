# SPDX-License-Identifier: Apache-2.0
"""Trino 메타데이터 동기화.

trino Python 드라이버(SQLAlchemy dialect)로 연결해 catalog → schema → table 순으로 순회하며
information_schema 에서 컬럼 메타데이터를 수집한다. 커넥터마다 다른 파티션/버킷 정보를 보존하려고
``SHOW CREATE TABLE/VIEW/MATERIALIZED VIEW`` 결과를 dataset 의 ``ddl`` 필드로 저장한다.

Trino 는 다중 카탈로그 쿼리 엔진이며 각 catalog 는 커넥터(hive, iceberg, mysql, postgresql 등)에 대응한다.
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

_TRINO_TYPE_MAP = {
    "boolean": "BOOLEAN",
    "tinyint": "TINYINT",
    "smallint": "SMALLINT",
    "integer": "INT",
    "bigint": "BIGINT",
    "real": "FLOAT",
    "double": "DOUBLE",
    "decimal": "DECIMAL",
    "varchar": "VARCHAR",
    "char": "CHAR",
    "varbinary": "BINARY",
    "date": "DATE",
    "time": "TIME",
    "time with time zone": "TIME",
    "timestamp": "TIMESTAMP",
    "timestamp with time zone": "TIMESTAMP",
    "json": "JSON",
    "uuid": "UUID",
    "ipaddress": "STRING",
    "interval year to month": "STRING",
    "interval day to second": "STRING",
    "hyperloglog": "STRING",
    "p4hyperloglog": "STRING",
    "qdigest": "STRING",
    "tdigest": "STRING",
    "geometry": "STRING",
    "sphericalgeography": "STRING",
}


# information_schema.tables 에 없는 내부 표기 — system.metadata.materialized_views 로 보정한 값
_MATERIALIZED_VIEW = "MATERIALIZED VIEW"
_SHOW_CREATE_KIND = {"VIEW": "VIEW", _MATERIALIZED_VIEW: "MATERIALIZED VIEW"}


def _quote_ident(name: str) -> str:
    """Trino(ANSI) 식별자 인용 — 내부 큰따옴표는 두 번 겹쳐 이스케이프.

    ``text()`` 는 ``:word`` 를 바인드 파라미터로 해석하므로 콜론도 백슬래시로 이스케이프한다.
    """
    return '"' + name.replace('"', '""').replace(":", "\\:") + '"'

class TrinoMetadataSync(BaseDatasourceSync):
    """Trino 메타데이터를 Argus Catalog 로 동기화한다."""

    datasource_name = "trino"
    settings_prefix = "trino"
    property_prefix = "trino."

    def __init__(self, client: CatalogClient, settings):
        super().__init__(client)
        # 실행 중 전역 settings 변경(연결 설정 API)에 흔들리지 않도록 스냅샷 보관.
        self.settings = snapshot_settings(settings)
        # 같은 type 의 datasource 행이 여러 개일 수 있어 settings 의 datasource_id 우선.
        self.datasource_name = getattr(settings, "trino_datasource_id", None) or "trino"
        self._engine: Engine | None = None

    def _scope_split(self, qualified_name: str) -> tuple[str | None, str]:
        """Trino 는 카탈로그가 범위 컨테이너 — ``catalog.schema.table`` → (catalog, ``schema.table``)."""
        catalog, _, rest = qualified_name.partition(".")
        return (catalog or None), rest

    def connect(self) -> bool:
        """엔진을 만들고 ``SELECT 1`` 로 연결을 확인한다(오류 로그에서 비밀번호는 가림)."""
        try:
            s = self.settings
            # Build Trino SQLAlchemy URL — 자격증명은 URL.create 로 인코딩.
            url = build_db_url(
                "trino", s.trino_username, s.trino_password or None,
                s.trino_host, s.trino_port,
            )
            connect_args = {"http_scheme": s.trino_http_scheme}
            self._engine = create_engine(
                url, connect_args=connect_args,
                pool_size=2, max_overflow=3, pool_recycle=3600,
            )
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info(
                "Connected to Trino at %s://%s:%d",
                s.trino_http_scheme, s.trino_host, s.trino_port,
            )
            return True
        except Exception as e:
            logger.error("Failed to connect to Trino: %s",
                         redact(e, self.settings.trino_password))
            return False

    def disconnect(self) -> None:
        """엔진을 dispose 해 연결 풀을 닫는다."""
        if self._engine:
            self._engine.dispose()
            self._engine = None

    def discover(self) -> list[dict]:
        """대상 catalog·schema 의 테이블 목록(``database`` 대신 ``catalog``/``schema`` 키, columns_count 는 0)."""
        result = []
        with self._engine.connect() as conn:
            for catalog in self._get_catalogs(conn):
                try:
                    schemas = self._get_schemas(conn, catalog)
                except Exception as e:
                    logger.warning("Failed to list schemas in %s: %s", catalog, e)
                    continue
                for schema in schemas:
                    try:
                        tables = self._get_tables(conn, catalog, schema)
                        for t in tables:
                            result.append({
                                "catalog": catalog,
                                "schema": schema,
                                "table": t["table_name"],
                                "qualified_name": f"{catalog}.{schema}.{t['table_name']}",
                                "table_type": self._map_table_type(t["table_type"]),
                                "columns_count": 0,
                                "owner": "",
                            })
                    except Exception as e:
                        logger.warning(
                            "Failed to discover in %s.%s: %s", catalog, schema, e,
                        )
        logger.debug("Trino discover 완료: tables=%d", len(result))
        return result

    def sync(self) -> SyncResult:
        """대상 catalog·schema 의 테이블을 동기화하고 원본에서 사라진 데이터셋을 removed 로 표시한다."""
        result = SyncResult(datasource=self.datasource_name)
        datasource = self._resolve_datasource(result)
        if not datasource:
            return result

        datasource_id = datasource["id"]
        with self._engine.connect() as conn:
            catalogs = self._get_catalogs(conn)
            logger.info("Syncing %d catalogs from Trino", len(catalogs))

            for catalog in catalogs:
                try:
                    schemas = self._get_schemas(conn, catalog)
                except Exception as e:
                    logger.error("Failed to list schemas in %s: %s", catalog, e)
                    result.errors.append(f"Catalog {catalog}: {e}")
                    continue

                for schema in schemas:
                    try:
                        tables = self._get_tables(conn, catalog, schema)
                    except Exception as e:
                        logger.error(
                            "Failed to list tables in %s.%s: %s",
                            catalog, schema, e,
                        )
                        result.errors.append(f"{catalog}.{schema}: {e}")
                        continue

                    # 원본 삭제 반영용 — 목록 조회에 성공한 catalog.schema 와 그 테이블을 기록.
                    for t in tables:
                        self._mark_seen(f"{catalog}.{schema}.{t['table_name']}")
                    self._mark_scope_scanned(f"{catalog}.{schema}")
                    logger.debug("Trino 스키마 테이블 목록: catalog=%s schema=%s tables=%d",
                                 catalog, schema, len(tables))

                    for t in tables:
                        if not self._in_scope(f"{catalog}.{schema}.{t['table_name']}"):
                            continue
                        try:
                            self._sync_table(
                                datasource_id, catalog, schema, t, conn, result,
                            )
                        except Exception as e:
                            qname = f"{catalog}.{schema}.{t['table_name']}"
                            if self._skip_manual_mapped(result, qname, e):
                                continue
                            logger.error("Failed to sync %s: %s", qname, e)
                            result.failed += 1
                            result.errors.append(f"{qname}: {e}")

        self._mark_removed_datasets(result)
        result.finished_at = datetime.now()
        logger.info(
            "Trino sync completed: created=%d, updated=%d, skipped=%d, failed=%d, removed=%d",
            result.created, result.updated, result.skipped, result.failed, result.removed,
        )
        return result

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    def _get_catalogs(self, conn) -> list[str]:
        """대상 catalog — ``trino_catalogs`` 가 있으면 그 목록만, 없으면 제외 목록을 뺀 전체."""
        rows = conn.execute(text("SHOW CATALOGS")).fetchall()
        all_catalogs = [row[0] for row in rows]
        if self.settings.trino_catalogs:
            return [c for c in all_catalogs if c in self.settings.trino_catalogs]
        return [
            c for c in all_catalogs
            if c not in self.settings.trino_exclude_catalogs
        ]

    def _get_schemas(self, conn, catalog: str) -> list[str]:
        """catalog 의 스키마 목록(제외 목록 적용, catalog 이름은 인용해 SQL 에 넣는다)."""
        rows = conn.execute(
            text(f'SELECT schema_name FROM {_quote_ident(catalog)}.information_schema.schemata')
        ).fetchall()
        all_schemas = [row[0] for row in rows]
        return [
            s for s in all_schemas
            if s not in self.settings.trino_exclude_schemas
        ]

    def _get_tables(self, conn, catalog: str, schema: str) -> list[dict]:
        """스키마의 테이블 ``[{table_name, table_type}]`` (MV 는 table_type 을 보정)."""
        rows = conn.execute(
            text(
                f'SELECT table_name, table_type '
                f'FROM {_quote_ident(catalog)}.information_schema.tables '
                f"WHERE table_schema = :schema"
            ),
            {"schema": schema},
        ).fetchall()
        # information_schema.tables 는 materialized view 를 BASE TABLE 로 보고하므로
        # system.metadata.materialized_views 로 보정한다(미지원 커넥터/권한 부족 시 무시).
        mviews = self._get_materialized_view_names(conn, catalog, schema)
        return [
            {"table_name": row[0],
             "table_type": _MATERIALIZED_VIEW if row[0] in mviews else row[1]}
            for row in rows
        ]

    def _get_materialized_view_names(self, conn, catalog: str, schema: str) -> set[str]:
        """스키마의 materialized view 이름 집합(조회 실패 시 빈 집합)."""
        try:
            rows = conn.execute(
                text(
                    "SELECT name FROM system.metadata.materialized_views "
                    "WHERE catalog_name = :catalog AND schema_name = :schema"
                ),
                {"catalog": catalog, "schema": schema},
            ).fetchall()
        except Exception as e:
            logger.debug("Materialized view listing failed for %s.%s: %s", catalog, schema, e)
            return set()
        return {r[0] for r in rows}

    def _get_columns(self, conn, catalog: str, schema: str, table: str) -> list[dict]:
        """테이블 컬럼 ``[{name, data_type, nullable, comment}]`` (ordinal_position 순)."""
        rows = conn.execute(
            text(
                f'SELECT column_name, data_type, is_nullable, comment '
                f'FROM {_quote_ident(catalog)}.information_schema.columns '
                f"WHERE table_schema = :schema AND table_name = :table "
                f"ORDER BY ordinal_position"
            ),
            {"schema": schema, "table": table},
        ).fetchall()
        return [
            {
                "name": row[0],
                "data_type": row[1],
                "nullable": row[2],
                "comment": row[3],
            }
            for row in rows
        ]

    def _get_table_comment(self, conn, catalog: str, schema: str, table: str) -> str:
        """system.metadata.table_comments 의 테이블 코멘트(없거나 조회 실패면 빈 문자열)."""
        try:
            rows = conn.execute(
                text(
                    "SELECT comment FROM system.metadata.table_comments "
                    "WHERE catalog_name = :catalog AND schema_name = :schema "
                    "AND table_name = :table"
                ),
                {"catalog": catalog, "schema": schema, "table": table},
            ).fetchall()
            if rows and rows[0][0]:
                return rows[0][0]
        except Exception as e:
            logger.debug("Trino 테이블 코멘트 조회 실패(무시): table=%s.%s.%s error=%s",
                         catalog, schema, table, e)
        return ""

    def _get_create_table_ddl(
        self, conn, catalog: str, schema: str, table: str, table_type: str = "BASE TABLE",
    ) -> str:
        """table_type 별 SHOW CREATE — view 에 SHOW CREATE TABLE 을 쓰면 Trino 가 오류를 낸다."""
        kind = _SHOW_CREATE_KIND.get(table_type, "TABLE")
        name = f"{_quote_ident(catalog)}.{_quote_ident(schema)}.{_quote_ident(table)}"
        try:
            rows = conn.execute(text(f"SHOW CREATE {kind} {name}")).fetchall()
            if rows:
                return rows[0][0]
        except Exception as e:
            logger.debug("SHOW CREATE %s failed for %s: %s", kind, name, e)
        return ""

    # ------------------------------------------------------------------
    # Type mapping
    # ------------------------------------------------------------------

    def _map_trino_type(self, data_type: str) -> str:
        """Trino data_type 을 정규화된 카탈로그 타입으로 매핑한다.

        복합 타입은 재귀적으로 정규화하고, 단순 타입은 파라미터 괄호를 뗀다:
        - array(varchar)      → ARRAY<VARCHAR>
        - map(varchar,bigint) → MAP<VARCHAR,BIGINT>
        - row(a varchar, b integer) → STRUCT<a:VARCHAR,b:INT>
        """
        t = data_type.strip()
        lower = t.lower()

        # Complex types
        if lower.startswith("array(") and t.endswith(")"):
            inner = t[6:-1]
            return f"ARRAY<{self._map_trino_type(inner)}>"
        if lower.startswith("map(") and t.endswith(")"):
            inner = t[4:-1]
            key, value = split_top_level(inner, ",")
            return f"MAP<{self._map_trino_type(key)},{self._map_trino_type(value)}>"
        if lower.startswith("row(") and t.endswith(")"):
            inner = t[4:-1]
            fields = split_top_level_all(inner, ",")
            mapped = []
            for field in fields:
                field = field.strip()
                parts = field.split(None, 1)
                if len(parts) == 2:
                    fname, ftype = parts
                    mapped.append(f"{fname}:{self._map_trino_type(ftype)}")
                else:
                    mapped.append(self._map_trino_type(field))
            return f"STRUCT<{','.join(mapped)}>"

        # Simple types: strip precision
        base = lower.split("(")[0].strip()
        mapped = _TRINO_TYPE_MAP.get(base)
        if mapped:
            return mapped
        return base.upper()

    @staticmethod
    def _map_table_type(table_type: str) -> str:
        """information_schema table_type → 카탈로그 table_type(VIEW / MATERIALIZED_VIEW / TABLE)."""
        if table_type == "VIEW":
            return "VIEW"
        if table_type == _MATERIALIZED_VIEW:
            return "MATERIALIZED_VIEW"
        return "TABLE"

    # ------------------------------------------------------------------
    # Sync logic
    # ------------------------------------------------------------------

    def _sync_table(
        self, datasource_id, catalog, schema, table_info, conn, result,
    ):
        """테이블 하나를 카탈로그에 생성 또는 갱신한다(DDL 은 ``ddl`` 필드로)."""
        table_name = table_info["table_name"]
        qualified_name = f"{catalog}.{schema}.{table_name}"
        urn = self._generate_urn(qualified_name, self.settings.trino_origin)

        table_type = self._map_table_type(table_info["table_type"])
        description = self._source_description(
            self._get_table_comment(conn, catalog, schema, table_name)
        )

        # Columns
        columns = self._get_columns(conn, catalog, schema, table_name)
        schema_fields = []
        for ordinal, col in enumerate(columns):
            schema_fields.append({
                "field_path": col["name"],
                "field_type": self._map_trino_type(col["data_type"]),
                "native_type": col["data_type"],
                "description": col["comment"] or "",
                "nullable": str(col["nullable"] == "YES").lower(),
                "ordinal": ordinal,
            })

        # Properties
        properties = {"trino.catalog": catalog}
        # DDL 은 catalog_datasets.ddl 컬럼으로 직접 저장한다 (예전에는 properties 에 넣었음).
        ddl = self._get_create_table_ddl(
            conn, catalog, schema, table_name, table_info["table_type"],
        )

        existing = self.client.get_dataset_by_urn(urn)
        if existing:
            dataset_id = existing["id"]
            update_payload = self._apply_common_update({
                "qualified_name": qualified_name,
                "table_type": table_type,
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
