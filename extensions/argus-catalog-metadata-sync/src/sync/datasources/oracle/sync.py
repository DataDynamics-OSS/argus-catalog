# SPDX-License-Identifier: Apache-2.0
"""Oracle Database 메타데이터 동기화.

SQLAlchemy/oracledb(thin 모드)로 연결해 ALL_* 딕셔너리 뷰에서 스키마·테이블·뷰·컬럼 메타데이터
(PK, FK, 파티션 키, 테이블스페이스, 테이블 통계)를 수집한다.

Oracle 에는 다중 DB 개념이 없어 스키마(owner)를 쓴다 — qualified_name 은 ``schema.table_name``.
"""

import logging
import re
from datetime import datetime

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from sync.core.config import snapshot_settings
from sync.core.db_url import build_db_url, redact
from sync.core.base import BaseDatasourceSync, SyncResult, group_fk_entries
from sync.core.catalog_client import CatalogClient

logger = logging.getLogger(__name__)

_ORACLE_TYPE_MAP = {
    "NUMBER": "DECIMAL",
    "FLOAT": "DOUBLE",
    "BINARY_FLOAT": "FLOAT",
    "BINARY_DOUBLE": "DOUBLE",
    "VARCHAR2": "VARCHAR",
    "NVARCHAR2": "VARCHAR",
    "CHAR": "CHAR",
    "NCHAR": "CHAR",
    "CLOB": "TEXT",
    "NCLOB": "TEXT",
    "BLOB": "BINARY",
    "RAW": "BINARY",
    "LONG": "TEXT",
    "LONG RAW": "BINARY",
    "DATE": "TIMESTAMP",
    "TIMESTAMP": "TIMESTAMP",
    "TIMESTAMP WITH TIME ZONE": "TIMESTAMP",
    "TIMESTAMP WITH LOCAL TIME ZONE": "TIMESTAMP",
    "INTERVAL YEAR TO MONTH": "STRING",
    "INTERVAL DAY TO SECOND": "STRING",
    "XMLTYPE": "XML",
    "SDO_GEOMETRY": "STRING",
    "ROWID": "STRING",
    "UROWID": "STRING",
    "BFILE": "STRING",
    "JSON": "JSON",
}

# data_type 의 정밀도 표기 ``(6)`` — 맵 조회 전에 제거
_PRECISION_RE = re.compile(r"\(\s*\d+\s*\)")

_PARTITION_TYPE_MAP = {
    "RANGE": "RANGE",
    "LIST": "LIST",
    "HASH": "HASH",
    "REFERENCE": "REFERENCE",
    "SYSTEM": "SYSTEM",
}

# ── SQL Queries ──────────────────────────────────────────────────────────
# 모든 쿼리는 바인드 파라미터(:schema, :table)를 쓴다. 스키마 목록은 Oracle 관리 계정을 제외한다.

_SQL_SCHEMAS = text("""
    SELECT username FROM all_users
    WHERE oracle_maintained = 'N'
    ORDER BY username
""")

# ALL_TABLES 에는 materialized view 의 컨테이너 테이블과 MV log(MLOG$_*)·RUPD$_* 내부 테이블도
# 나온다 — MV 는 is_mview 로 표시해 MATERIALIZED_VIEW 로 싣고, MV log/RUPD$ 는 목록에서 뺀다.
_SQL_TABLES = text(r"""
    SELECT t.table_name, t.tablespace_name, t.num_rows, t.blocks,
           t.avg_row_len, t.partitioned, t.temporary,
           c.comments AS table_comment,
           CASE WHEN EXISTS (
               SELECT 1 FROM all_mviews m
               WHERE m.owner = t.owner AND m.mview_name = t.table_name
           ) THEN 'Y' ELSE 'N' END AS is_mview
    FROM all_tables t
    LEFT JOIN all_tab_comments c
        ON c.owner = t.owner AND c.table_name = t.table_name
    WHERE t.owner = :schema
      AND NOT EXISTS (
          SELECT 1 FROM all_mview_logs l
          WHERE l.log_owner = t.owner AND l.log_table = t.table_name
      )
      AND t.table_name NOT LIKE 'RUPD$\_%' ESCAPE '\'
    ORDER BY t.table_name
""")


def _oracle_table_type(row) -> str:
    """ALL_TABLES 행 → table_type (MV > 임시 > 파티션 > 일반 순)."""
    if getattr(row, "is_mview", "N") == "Y":
        return "MATERIALIZED_VIEW"
    if row.temporary == "Y":
        return "TEMPORARY_TABLE"
    if row.partitioned == "YES":
        return "PARTITIONED_TABLE"
    return "TABLE"

_SQL_VIEWS = text("""
    SELECT v.view_name, c.comments AS view_comment
    FROM all_views v
    LEFT JOIN all_tab_comments c
        ON c.owner = v.owner AND c.table_name = v.view_name
    WHERE v.owner = :schema
    ORDER BY v.view_name
""")

_SQL_COLUMNS = text("""
    SELECT c.column_id, c.column_name, c.data_type, c.data_length,
           c.char_length, c.char_used,
           c.data_precision, c.data_scale, c.nullable, c.data_default,
           cc.comments AS column_comment
    FROM all_tab_columns c
    LEFT JOIN all_col_comments cc
        ON cc.owner = c.owner AND cc.table_name = c.table_name
        AND cc.column_name = c.column_name
    WHERE c.owner = :schema AND c.table_name = :table
    ORDER BY c.column_id
""")

_SQL_PRIMARY_KEYS = text("""
    SELECT cc.column_name
    FROM all_constraints con
    JOIN all_cons_columns cc
        ON cc.owner = con.owner AND cc.constraint_name = con.constraint_name
    WHERE con.owner = :schema AND con.table_name = :table
        AND con.constraint_type = 'P'
    ORDER BY cc.position
""")

# Outgoing FK — constraint_type='R' 인 제약과 그 (r_owner, r_constraint_name) 으로 부모 제약을 찾는다.
# 로컬·부모 컬럼은 position 이 같은 것끼리 짝짓는다(복합 FK).
_SQL_FOREIGN_KEYS = text("""
    SELECT con.constraint_name,
           cc.column_name AS local_column,
           cc.position AS ordinal,
           con.r_owner AS ref_schema,
           ref_con.table_name AS ref_table,
           ref_cc.column_name AS ref_column
    FROM all_constraints con
    JOIN all_cons_columns cc
        ON cc.owner = con.owner AND cc.constraint_name = con.constraint_name
    JOIN all_constraints ref_con
        ON ref_con.owner = con.r_owner AND ref_con.constraint_name = con.r_constraint_name
    JOIN all_cons_columns ref_cc
        ON ref_cc.owner = ref_con.owner
       AND ref_cc.constraint_name = ref_con.constraint_name
       AND ref_cc.position = cc.position
    WHERE con.owner = :schema
      AND con.table_name = :table
      AND con.constraint_type = 'R'
    ORDER BY con.constraint_name, cc.position
""")

_SQL_PARTITION_KEYS = text("""
    SELECT pk.column_name
    FROM all_part_key_columns pk
    WHERE pk.owner = :schema AND pk.name = :table
        AND pk.object_type = 'TABLE'
    ORDER BY pk.column_position
""")

_SQL_PARTITION_INFO = text("""
    SELECT partitioning_type, subpartitioning_type, partition_count
    FROM all_part_tables
    WHERE owner = :schema AND table_name = :table
""")


class OracleMetadataSync(BaseDatasourceSync):
    """Oracle Database 메타데이터를 Argus Catalog 로 동기화한다."""

    datasource_name = "oracle"
    settings_prefix = "oracle"
    property_prefix = "oracle."

    def __init__(self, client: CatalogClient, settings):
        super().__init__(client)
        # 실행 중 전역 settings 변경(연결 설정 API)에 흔들리지 않도록 스냅샷 보관.
        self.settings = snapshot_settings(settings)
        # 같은 type 의 datasource 행이 여러 개일 수 있어 settings 의 datasource_id 우선.
        self.datasource_name = getattr(settings, "oracle_datasource_id", None) or "oracle"
        self._engine: Engine | None = None

    def connect(self) -> bool:
        """service_name(우선) 또는 SID 로 엔진을 만들고 ``SELECT 1 FROM DUAL`` 로 확인한다."""
        try:
            s = self.settings
            if s.oracle_service_name:
                # service_name 은 URL path 에 넣으면 oracledb 가 SID 로 해석해
                # DPY-6003(SID not registered) 가 난다. 반드시 쿼리 파라미터로 전달.
                url = build_db_url(
                    "oracle+oracledb", s.oracle_username, s.oracle_password,
                    s.oracle_host, s.oracle_port,
                    query={"service_name": s.oracle_service_name},
                )
            else:
                url = build_db_url(
                    "oracle+oracledb", s.oracle_username, s.oracle_password,
                    s.oracle_host, s.oracle_port, s.oracle_sid,
                )
            self._engine = create_engine(
                url, pool_size=2, max_overflow=3, pool_recycle=3600,
                thick_mode=None,
            )
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1 FROM DUAL"))
            logger.info("Connected to Oracle at %s:%d", s.oracle_host, s.oracle_port)
            return True
        except ModuleNotFoundError as e:
            # 드라이버는 선택 설치(packages/requirements-extras.txt) — 주소·인증 문제로 보이지 않게 사유를 남긴다
            self.connect_error = ("Oracle 드라이버(oracledb)가 수집 서비스에 설치돼 있지 않습니다 — "
                                  "pip install 'argus-catalog-metadata-sync[oracle]' 로 설치하세요.")
            logger.error("Oracle 드라이버 없음: %s", e)
            return False
        except Exception as e:
            logger.error("Failed to connect to Oracle: %s",
                         redact(e, self.settings.oracle_password))
            return False

    def disconnect(self) -> None:
        """엔진을 dispose 해 연결 풀을 닫는다."""
        if self._engine:
            self._engine.dispose()
            self._engine = None

    def discover(self) -> list[dict]:
        """대상 스키마의 테이블·뷰 목록(``database`` 키에 스키마명을 넣는다)."""
        result = []
        with self._engine.connect() as conn:
            for schema in self._get_schemas(conn):
                try:
                    rows = conn.execute(_SQL_TABLES, {"schema": schema}).fetchall()
                    for row in rows:
                        result.append({
                            "database": schema,
                            "table": row.table_name,
                            "qualified_name": f"{schema}.{row.table_name}",
                            "table_type": _oracle_table_type(row),
                            "columns_count": 0,
                            "owner": schema,
                        })
                    views = conn.execute(_SQL_VIEWS, {"schema": schema}).fetchall()
                    for v in views:
                        result.append({
                            "database": schema,
                            "table": v.view_name,
                            "qualified_name": f"{schema}.{v.view_name}",
                            "table_type": "VIEW",
                            "columns_count": 0,
                            "owner": schema,
                        })
                except Exception as e:
                    logger.warning("Failed to discover in %s: %s", schema, e)
        logger.debug("Oracle discover 완료: tables=%d", len(result))
        return result

    def sync(self) -> SyncResult:
        """대상 스키마의 테이블·뷰를 동기화하고 FK lineage 등록·삭제 반영까지 수행한다.

        뷰 목록 조회가 실패한 스키마는 삭제 반영 범위에서 빠진다(뷰를 removed 로 오판하지 않도록).
        """
        result = SyncResult(datasource=self.datasource_name)
        datasource = self._resolve_datasource(result)
        if not datasource:
            return result

        datasource_id = datasource["id"]
        with self._engine.connect() as conn:
            schemas = self._get_schemas(conn)
            logger.info("Syncing %d schemas from Oracle", len(schemas))

            for schema in schemas:
                # Tables
                try:
                    rows = conn.execute(_SQL_TABLES, {"schema": schema}).fetchall()
                except Exception as e:
                    logger.error("Failed to list tables in %s: %s", schema, e)
                    result.errors.append(f"Schema {schema}: {e}")
                    continue
                try:
                    views = conn.execute(_SQL_VIEWS, {"schema": schema}).fetchall()
                except Exception as e:
                    logger.error("Failed to list views in %s: %s", schema, e)
                    views = None
                # 원본 삭제 반영용 — 테이블·뷰 목록 조회에 모두 성공한 schema 만 범위로 기록.
                for row in rows:
                    self._mark_seen(f"{schema}.{row.table_name}")
                for v in views or []:
                    self._mark_seen(f"{schema}.{v.view_name}")
                if views is not None:
                    self._mark_scope_scanned(schema)
                logger.debug("Oracle 스키마 목록: schema=%s tables=%d views=%s", schema, len(rows),
                             len(views) if views is not None else None)
                for row in rows:
                    if not self._in_scope(f"{schema}.{row.table_name}"):
                        continue
                    try:
                        self._sync_table(
                            datasource_id, schema, row, conn, result,
                        )
                    except Exception as e:
                        qname = f"{schema}.{row.table_name}"
                        if self._skip_manual_mapped(result, qname, e):
                            continue
                        logger.error("Failed to sync %s: %s", qname, e)
                        result.failed += 1
                        result.errors.append(f"{qname}: {e}")

                # Views
                for v in views or []:
                    if not self._in_scope(f"{schema}.{v.view_name}"):
                        continue
                    try:
                        self._sync_view(
                            datasource_id, schema, v, conn, result,
                        )
                    except Exception as e:
                        qname = f"{schema}.{v.view_name}"
                        if self._skip_manual_mapped(result, qname, e):
                            continue
                        logger.error("Failed to sync %s: %s", qname, e)
                        result.failed += 1
                        result.errors.append(f"{qname}: {e}")

        self._flush_fk_lineage()
        self._mark_removed_datasets(result)
        result.finished_at = datetime.now()
        logger.info(
            "Oracle sync completed: created=%d, updated=%d, skipped=%d, failed=%d, removed=%d",
            result.created, result.updated, result.skipped, result.failed, result.removed,
        )
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_schemas(self, conn) -> list[str]:
        """대상 스키마 — ``oracle_schemas`` 가 있으면 그 목록만, 없으면 제외 목록을 뺀 전체."""
        rows = conn.execute(_SQL_SCHEMAS).fetchall()
        all_schemas = [row.username for row in rows]
        if self.settings.oracle_schemas:
            return [s for s in all_schemas if s in self.settings.oracle_schemas]
        return [
            s for s in all_schemas
            if s not in self.settings.oracle_exclude_schemas
        ]

    def _map_oracle_type(self, data_type: str) -> str:
        # ALL_TAB_COLUMNS.data_type 은 정밀도를 포함한다 — ``TIMESTAMP(6)``,
        # ``TIMESTAMP(3) WITH TIME ZONE``, ``INTERVAL DAY(2) TO SECOND(6)`` 등.
        # 맵은 정밀도 없는 이름으로 키잉되어 있으므로 ``(n)`` 을 떼고 조회한다.
        raw = (data_type or "").upper()
        base = " ".join(_PRECISION_RE.sub("", raw).split())
        return _ORACLE_TYPE_MAP.get(base, raw)

    def _build_native_type(self, col) -> str:
        """원본 선언에 가까운 native 타입 문자열(NUMBER 정밀도·문자 길이 의미론 반영)."""
        dt = col.data_type
        if dt in ("NUMBER",) and col.data_precision is not None:
            if col.data_scale and col.data_scale > 0:
                return f"NUMBER({col.data_precision},{col.data_scale})"
            return f"NUMBER({col.data_precision})"
        # data_length 는 바이트 길이 — 선언 길이는 문자 의미론이면 char_length 다.
        # NVARCHAR2/NCHAR 는 항상 문자 단위(AL16UTF16 에서 data_length = 2×),
        # VARCHAR2/CHAR 는 char_used='C' 면 ``(n CHAR)``(AL32UTF8 에서 data_length = 4×), 아니면 바이트.
        char_length = getattr(col, "char_length", None)
        if dt in ("NVARCHAR2", "NCHAR") and char_length:
            return f"{dt}({char_length})"
        if dt in ("VARCHAR2", "CHAR") and char_length and getattr(col, "char_used", None) == "C":
            return f"{dt}({char_length} CHAR)"
        if dt in ("VARCHAR2", "NVARCHAR2", "CHAR", "NCHAR", "RAW"):
            return f"{dt}({col.data_length})"
        return dt

    def _get_columns_and_fields(self, conn, schema, table_name):
        """테이블/뷰 컬럼으로 schema_fields 를 만든다. 반환: (schema_fields, 파티션 키 집합)."""
        col_rows = conn.execute(
            _SQL_COLUMNS, {"schema": schema, "table": table_name}
        ).fetchall()
        pk_rows = conn.execute(
            _SQL_PRIMARY_KEYS, {"schema": schema, "table": table_name}
        ).fetchall()
        pk_columns = {row.column_name for row in pk_rows}
        part_keys = self._get_partition_keys(conn, schema, table_name)

        schema_fields = []
        for ordinal, col in enumerate(col_rows):
            schema_fields.append({
                "field_path": col.column_name,
                "field_type": self._map_oracle_type(col.data_type),
                "native_type": self._build_native_type(col),
                "description": col.column_comment or "",
                "nullable": str(col.nullable == "Y").lower(),
                "ordinal": ordinal,
                "is_primary_key": str(col.column_name in pk_columns).lower(),
                "is_partition_key": str(col.column_name in part_keys).lower(),
            })
        return schema_fields, part_keys

    def _get_partition_keys(self, conn, schema, table_name) -> set[str]:
        """파티션 키 컬럼 집합(조회 실패 시 빈 집합)."""
        try:
            rows = conn.execute(
                _SQL_PARTITION_KEYS, {"schema": schema, "table": table_name}
            ).fetchall()
            return {row.column_name for row in rows}
        except Exception as e:
            logger.debug("Oracle 파티션 키 조회 실패(무시): table=%s.%s error=%s",
                         schema, table_name, e)
            return set()

    def _get_partition_info(self, conn, schema, table_name) -> dict:
        """파티션 유형·서브파티션 유형·파티션 수(조회 실패·없음이면 빈 dict)."""
        try:
            rows = conn.execute(
                _SQL_PARTITION_INFO, {"schema": schema, "table": table_name}
            ).fetchall()
            if rows:
                row = rows[0]
                return {
                    "type": _PARTITION_TYPE_MAP.get(
                        row.partitioning_type, row.partitioning_type
                    ),
                    "subtype": row.subpartitioning_type or "",
                    "count": row.partition_count,
                }
        except Exception as e:
            logger.debug("Oracle 파티션 정보 조회 실패(무시): table=%s.%s error=%s",
                         schema, table_name, e)
        return {}

    def _sync_table(
        self, datasource_id, schema, table_info, conn, result,
    ):
        """테이블 하나를 카탈로그에 생성 또는 갱신하고 FK lineage 를 대기열에 넣는다."""
        table_name = table_info.table_name
        qualified_name = f"{schema}.{table_name}"
        urn = self._generate_urn(qualified_name, self.settings.oracle_origin)

        description = self._source_description(table_info.table_comment)
        is_partitioned = table_info.partitioned == "YES"

        schema_fields, part_keys = self._get_columns_and_fields(
            conn, schema, table_name,
        )

        table_type = _oracle_table_type(table_info)

        properties = {"oracle.schema": schema}
        if table_info.tablespace_name:
            properties["oracle.tablespace"] = table_info.tablespace_name
        if table_info.num_rows is not None:
            properties["oracle.num_rows"] = str(table_info.num_rows)
        if table_info.avg_row_len is not None:
            properties["oracle.avg_row_len"] = str(table_info.avg_row_len)
        if table_info.blocks is not None:
            properties["oracle.blocks"] = str(table_info.blocks)

        if is_partitioned:
            part_info = self._get_partition_info(conn, schema, table_name)
            if part_info:
                properties["oracle.partition_type"] = part_info["type"]
                if part_info["subtype"] and part_info["subtype"] != "NONE":
                    properties["oracle.subpartition_type"] = part_info["subtype"]
                properties["oracle.partition_count"] = str(part_info["count"])
            if part_keys:
                properties["oracle.partition_columns"] = ",".join(sorted(part_keys))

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
            owners = [{"owner_name": schema, "owner_type": "TECHNICAL_OWNER"}]
            created = self.client.create_dataset({
                "name": table_name,
                "datasource_id": datasource_id,
                "description": description,
                "origin": self.effective_origin,
                "qualified_name": qualified_name,
                "table_type": table_type,
                "schema_fields": schema_fields,
                "owners": owners,
                # catalog 서버 schema 는 ``[{key, value}, ...]`` list 를 받는다.
                "properties": [{"key": k, "value": v} for k, v in properties.items()],
            })
            dataset_id = created["id"]
            result.created += 1
            logger.debug("Created: %s", qualified_name)

        # FK lineage 등록 — Oracle 은 cross-schema 까지만, cross-database 는 지원 X.
        fk_entries = self._fetch_fk_entries(conn, schema, table_name)
        # FK 가 모두 제거된 경우에도 빈 목록으로 교체해 이전 sync 의 FK lineage 를 지운다.
        # 등록은 실행 끝(_flush_fk_lineage)에 — 부모 테이블이 이번 실행에서 뒤에 생성돼도 연결되도록.
        self._queue_fk_lineage(dataset_id, qualified_name, fk_entries)

    def _fetch_fk_entries(self, conn, schema: str, table_name: str) -> list[dict]:
        """이 테이블의 outgoing FK 를 ``[{source_urn, columns, description}]`` 으로 변환."""
        rows = conn.execute(
            _SQL_FOREIGN_KEYS, {"schema": schema, "table": table_name},
        ).fetchall()
        fk_rows = [
            (r.constraint_name, f"{r.ref_schema}.{r.ref_table}", r.local_column, r.ref_column)
            for r in rows
        ]
        return group_fk_entries(
            fk_rows, lambda qn: self._generate_urn(qn, self.settings.oracle_origin),
        )

    def _sync_view(
        self, datasource_id, schema, view_info, conn, result,
    ):
        """뷰 하나를 카탈로그에 생성 또는 갱신한다(FK lineage 없음)."""
        view_name = view_info.view_name
        qualified_name = f"{schema}.{view_name}"
        urn = self._generate_urn(qualified_name, self.settings.oracle_origin)

        description = self._source_description(view_info.view_comment)
        schema_fields, _ = self._get_columns_and_fields(conn, schema, view_name)
        properties = {"oracle.schema": schema}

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
            owners = [{"owner_name": schema, "owner_type": "TECHNICAL_OWNER"}]
            self.client.create_dataset({
                "name": view_name,
                "datasource_id": datasource_id,
                "description": description,
                "origin": self.effective_origin,
                "qualified_name": qualified_name,
                "table_type": "VIEW",
                "schema_fields": schema_fields,
                "owners": owners,
                "properties": [{"key": k, "value": v} for k, v in properties.items()],
            })
            result.created += 1
