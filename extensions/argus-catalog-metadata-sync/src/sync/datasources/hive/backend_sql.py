# SPDX-License-Identifier: Apache-2.0
"""SQL 백엔드 — Hive Metastore 의 백엔드 RDBMS 를 직접 조회한다.

HMS 를 받치는 MySQL/MariaDB/PostgreSQL DB 에 연결해 DBS, TBLS, SDS, COLUMNS_V2,
PARTITION_KEYS, TABLE_PARAMS 테이블에서 메타데이터를 읽는다.

Thrift 대비 장점:
- Kerberos 불필요
- hmsclient 의존성 없음
- 빠름(SQL vs Thrift RPC)
- HMS 서비스가 내려가 있어도 동작
"""

import logging

from sqlalchemy import create_engine, text

from sync.core.db_url import build_db_url, redact
from sync.datasources.hive.backend_base import HiveBackend, HiveTableMetadata

logger = logging.getLogger(__name__)


class HiveSqlBackend(HiveBackend):
    """Hive Metastore 백엔드 DB 직접 SQL 접근."""

    def __init__(self, settings):
        self.settings = settings
        self._engine = None
        # HMS 3.x 의 ``DBS.CTLG_NAME`` 존재 여부(None = 아직 모름). HMS 2.x 에는 없다.
        self._has_catalog_column: bool | None = None

    @property
    def catalog_name(self) -> str:
        """대상 HMS 카탈로그(HMS 3.x) — hive/spark 등 여러 카탈로그가 같은 DB 이름을 가질 수 있다."""
        return getattr(self.settings, "hive_metastore_catalog", None) or "hive"

    def _detect_catalog_column(self) -> bool:
        """``DBS.CTLG_NAME`` 컬럼이 있는지 한 번만 조회해 캐시한다.

        실패하는 probe 가 PostgreSQL 트랜잭션을 aborted 로 만들지 않도록 별도 연결에서 실행한다.
        """
        if self._has_catalog_column is None:
            try:
                with self._engine.connect() as conn:
                    conn.execute(self._sql("SELECT `CTLG_NAME` FROM `DBS` WHERE 1 = 0")).fetchall()
                self._has_catalog_column = True
            except Exception as e:
                logger.debug("DBS.CTLG_NAME not available (HMS 2.x schema?): %s", e)
                self._has_catalog_column = False
        return self._has_catalog_column

    def _catalog_filter(self, params: dict) -> str:
        """HMS 3.x 면 ``AND d.CTLG_NAME = :ctlg_name`` 조건을 돌려주고 params 에 값을 넣는다."""
        if not self._detect_catalog_column():
            return ""
        params["ctlg_name"] = self.catalog_name
        return " AND d.`CTLG_NAME` = :ctlg_name"

    def _sql(self, sql: str):
        """MySQL 식 backtick 식별자를 dialect 에 맞게 바꿔 ``text()`` 로 감싼다.

        HMS 스키마는 대문자 식별자(DBS, TBLS, NAME ...)를 쓰는데, PostgreSQL 백엔드는
        ``"DBS"`` 처럼 따옴표로 만든 대문자 식별자라 따옴표 없이 쓰면 소문자로 접혀
        relation 을 못 찾는다. 쿼리는 backtick 으로 작성하고 PostgreSQL 이면 큰따옴표로 바꾼다.
        """
        if self.settings.hive_metastore_db_type == "postgresql":
            sql = sql.replace("`", '"')
        return text(sql)

    def connect(self) -> bool:
        """Metastore 백엔드 DB 엔진을 만들고 ``SELECT 1`` 로 연결을 확인한다(실패 시 False)."""
        try:
            db_type = self.settings.hive_metastore_db_type
            user = self.settings.hive_metastore_db_username
            pwd = self.settings.hive_metastore_db_password
            host = self.settings.hive_metastore_db_host
            port = self.settings.hive_metastore_db_port
            name = self.settings.hive_metastore_db_name

            if db_type in ("mysql", "mariadb"):
                url = build_db_url("mysql+pymysql", user, pwd, host, port, name,
                                   query={"charset": "utf8mb4"})
            elif db_type == "postgresql":
                url = build_db_url("postgresql+psycopg2", user, pwd, host, port, name)
            else:
                raise ValueError(f"Unsupported Metastore DB type: {db_type}")

            self._engine = create_engine(url, pool_size=3, pool_recycle=3600)

            # Test connection
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))

            self._has_catalog_column = None
            if self._detect_catalog_column():
                logger.info("Hive Metastore DB has CTLG_NAME — restricting to catalog '%s'",
                            self.catalog_name)

            logger.info("Connected to Hive Metastore DB (%s) at %s:%d/%s",
                         db_type, host, port, name)
            return True
        except Exception as e:
            logger.error("Failed to connect to Hive Metastore DB: %s",
                         redact(e, self.settings.hive_metastore_db_password))
            return False

    def disconnect(self) -> None:
        """엔진을 dispose 해 모든 연결을 닫는다."""
        if self._engine:
            self._engine.dispose()
            self._engine = None

    def get_databases(self) -> list[str]:
        """DBS 테이블의 데이터베이스 이름(HMS 3.x 면 대상 카탈로그로 한정)."""
        params: dict = {}
        cond = self._catalog_filter(params)
        with self._engine.connect() as conn:
            result = conn.execute(self._sql(
                f"SELECT d.`NAME` FROM `DBS` d WHERE 1 = 1{cond} ORDER BY d.`NAME`"
            ), params)
            return [row[0] for row in result.fetchall()]

    def get_tables(self, database: str) -> list[str]:
        """데이터베이스의 테이블 이름(TBLS ⨝ DBS)."""
        params: dict = {"db_name": database}
        cond = self._catalog_filter(params)
        with self._engine.connect() as conn:
            result = conn.execute(self._sql(f"""
                SELECT t.`TBL_NAME`
                FROM `TBLS` t
                JOIN `DBS` d ON t.`DB_ID` = d.`DB_ID`
                WHERE d.`NAME` = :db_name{cond}
                ORDER BY t.`TBL_NAME`
            """), params)
            return [row[0] for row in result.fetchall()]

    def get_table_metadata(self, database: str, table: str) -> HiveTableMetadata:
        """SQL 4회(테이블 기본 정보·컬럼·파티션 키·TABLE_PARAMS)로 전체 메타데이터를 만든다.

        Raises:
            ValueError: 테이블이 없을 때.
        """
        params: dict = {"db_name": database, "tbl_name": table}
        cond = self._catalog_filter(params)
        with self._engine.connect() as conn:
            # 1. Table basic info
            row = conn.execute(self._sql(f"""
                SELECT t.`TBL_ID`, t.`TBL_NAME`, t.`TBL_TYPE`, t.`OWNER`,
                       s.`LOCATION`, s.`INPUT_FORMAT`, s.`SD_ID`
                FROM `TBLS` t
                JOIN `DBS` d ON t.`DB_ID` = d.`DB_ID`
                LEFT JOIN `SDS` s ON t.`SD_ID` = s.`SD_ID`
                WHERE d.`NAME` = :db_name AND t.`TBL_NAME` = :tbl_name{cond}
            """), params).fetchone()

            if not row:
                logger.warning("HMS DB 에서 테이블을 찾지 못함: table=%s.%s", database, table)
                raise ValueError(f"Table not found: {database}.{table}")

            tbl_id = row[0]
            tbl_type = row[2] or "MANAGED_TABLE"
            owner = row[3] or ""
            location = row[4]
            input_format = row[5]
            sd_id = row[6]

            # 2. Columns
            columns = []
            if sd_id:
                # Get CD_ID from SDS
                cd_row = conn.execute(self._sql(
                    "SELECT `CD_ID` FROM `SDS` WHERE `SD_ID` = :sd_id"
                ), {"sd_id": sd_id}).fetchone()

                if cd_row and cd_row[0]:
                    col_rows = conn.execute(self._sql("""
                        SELECT `COLUMN_NAME`, `TYPE_NAME`, `COMMENT`, `INTEGER_IDX`
                        FROM `COLUMNS_V2`
                        WHERE `CD_ID` = :cd_id
                        ORDER BY `INTEGER_IDX`
                    """), {"cd_id": cd_row[0]}).fetchall()

                    for cr in col_rows:
                        columns.append({
                            "name": cr[0],
                            "type": cr[1],
                            "comment": cr[2] or "",
                        })

            # 3. Partition keys
            pk_rows = conn.execute(self._sql("""
                SELECT `PKEY_NAME`, `PKEY_TYPE`, `PKEY_COMMENT`, `INTEGER_IDX`
                FROM `PARTITION_KEYS`
                WHERE `TBL_ID` = :tbl_id
                ORDER BY `INTEGER_IDX`
            """), {"tbl_id": tbl_id}).fetchall()

            partition_keys = [
                {"name": r[0], "type": r[1], "comment": r[2] or ""}
                for r in pk_rows
            ]

            # 4. Table parameters
            param_rows = conn.execute(self._sql("""
                SELECT `PARAM_KEY`, `PARAM_VALUE`
                FROM `TABLE_PARAMS`
                WHERE `TBL_ID` = :tbl_id
            """), {"tbl_id": tbl_id}).fetchall()

            parameters = {r[0]: (r[1] or "") for r in param_rows}
            logger.debug("HMS 테이블 메타 조회: table=%s.%s columns=%d partition_keys=%d params=%d",
                         database, table, len(columns), len(partition_keys), len(parameters))

            return HiveTableMetadata(
                database=database,
                table_name=table,
                table_type=tbl_type,
                owner=owner,
                location=location,
                input_format=input_format,
                columns=columns,
                partition_keys=partition_keys,
                parameters=parameters,
                comment=parameters.get("comment"),
            )
