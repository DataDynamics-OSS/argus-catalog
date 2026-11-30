# SPDX-License-Identifier: Apache-2.0
"""Apache Kudu 메타데이터 동기화.

kudu-python 클라이언트로 Kudu master 에 연결해 모든 테이블을 찾고, 전체 메타데이터
(스키마·통계·컬럼별 인코딩/압축 속성)를 Argus Catalog Server 로 동기화한다.

Kudu 에는 DB 개념이 없다. Impala 명명 규칙 "impala::database.table_name" 이나 "db.table" 을
(database, table_name) 으로 파싱하고, 점이 없는 이름은 설정의 default_database 아래에 둔다.
"""

import logging
import subprocess
from datetime import datetime
from pathlib import Path

from sync.core.config import snapshot_settings
from sync.core.base import BaseDatasourceSync, SyncResult
from sync.core.catalog_client import CatalogClient

logger = logging.getLogger(__name__)

# Kudu native type → normalized catalog type
_KUDU_TYPE_MAP = {
    "int8": "TINYINT",
    "int16": "SMALLINT",
    "int32": "INT",
    "int64": "BIGINT",
    "float": "FLOAT",
    "double": "DOUBLE",
    "decimal": "DECIMAL",
    "string": "STRING",
    "binary": "BINARY",
    "bool": "BOOLEAN",
    "unixtime_micros": "TIMESTAMP",
    "varchar": "VARCHAR",
    "date": "DATE",
}


class KuduMetadataSync(BaseDatasourceSync):
    """Apache Kudu 메타데이터를 Argus Catalog 로 동기화한다.

    kudu-python 클라이언트로 master 에 연결해 스키마·통계·컬럼별 속성을 수집한다.
    """

    datasource_name = "kudu"
    settings_prefix = "kudu"
    property_prefix = "kudu."

    def __init__(self, client: CatalogClient, settings):
        super().__init__(client)
        # 실행 중 전역 settings 변경(연결 설정 API)에 흔들리지 않도록 스냅샷 보관.
        self.settings = snapshot_settings(settings)
        # 같은 type 의 datasource 행이 여러 개일 수 있어 settings 의 datasource_id 우선.
        self.datasource_name = getattr(settings, "kudu_datasource_id", None) or "kudu"
        self._kudu_client = None

    # ------------------------------------------------------------------
    # BaseDatasourceSync interface
    # ------------------------------------------------------------------

    def connect(self) -> bool:
        """Kudu master 에 연결하고 ``list_tables`` 로 실제 응답을 확인한다.

        Kerberos 인증과 TLS 암호화를 지원한다. Kerberos 가 켜져 있으면 연결 전에 설정된
        principal/keytab 으로 kinit 을 실행한다. kudu-python 미설치·연결 실패 시 False.
        """
        try:
            import kudu
        except ImportError:
            logger.error(
                "kudu-python is not installed. "
                "Install it with: pip install kudu-python"
            )
            return False

        try:
            # Kerberos authentication: obtain TGT via kinit
            if self.settings.kudu_kerberos_enabled:
                self._kinit()

            host, port = self._parse_master_addresses()

            # Build connection kwargs for security options
            connect_kwargs: dict = {}
            if self.settings.kudu_kerberos_enabled:
                connect_kwargs["require_authentication"] = True
                if self.settings.kudu_sasl_protocol_name:
                    connect_kwargs["sasl_protocol_name"] = (
                        self.settings.kudu_sasl_protocol_name
                    )
            elif self.settings.kudu_require_authentication:
                connect_kwargs["require_authentication"] = True

            # TLS / Encryption policy
            encryption_policy = self.settings.kudu_encryption_policy
            if encryption_policy and encryption_policy != "optional":
                connect_kwargs["encryption_policy"] = encryption_policy

            logger.debug("Kudu 연결 옵션: masters=%s kerberos=%s encryption_policy=%s",
                         host, self.settings.kudu_kerberos_enabled, encryption_policy)

            # Trusted CA certificates
            if self.settings.kudu_trusted_certificates:
                certs = []
                for cert_path in self.settings.kudu_trusted_certificates:
                    certs.append(Path(cert_path).read_text())
                connect_kwargs["trusted_certificates"] = certs

            self._kudu_client = kudu.connect(host, port, **connect_kwargs)
            # Validate connection
            self._kudu_client.list_tables()
            logger.info("Connected to Kudu master(s): %s:%d", host, port)
            return True
        except Exception as e:
            logger.error("Failed to connect to Kudu: %s", e)
            return False

    def disconnect(self) -> None:
        """Kudu 클라이언트 참조를 해제한다(명시적 close API 없음)."""
        self._kudu_client = None

    def discover(self) -> list[dict]:
        """Kudu 테이블 목록(``kudu_table_filter`` 부분 문자열로 필터)."""
        result = []
        filter_str = self.settings.kudu_table_filter or None
        table_names = self._kudu_client.list_tables(match_substring=filter_str)

        for raw_name in table_names:
            try:
                t = self._kudu_client.table(raw_name)
                db, table = self._parse_table_name(raw_name)
                result.append({
                    "database": db,
                    "table": table,
                    "qualified_name": f"{db}.{table}",
                    "table_type": "TABLE",
                    "table_format": "KUDU",
                    "columns_count": t.num_columns,
                    "owner": t.owner or "",
                    "kudu_table_name": raw_name,
                })
            except Exception as e:
                logger.warning("Failed to discover %s: %s", raw_name, e)
        logger.debug("Kudu discover 완료: tables=%d", len(result))
        return result

    def sync(self) -> SyncResult:
        """Kudu 테이블을 동기화하고, 필터가 없을 때만 원본에서 사라진 데이터셋을 removed 로 표시한다."""
        result = SyncResult(datasource=self.datasource_name)
        datasource = self._resolve_datasource(result)
        if not datasource:
            return result

        datasource_id = datasource["id"]
        filter_str = self.settings.kudu_table_filter or None
        table_names = self._kudu_client.list_tables(match_substring=filter_str)
        logger.info("Syncing %d tables from Kudu", len(table_names))
        if filter_str:
            logger.debug("Kudu table_filter 설정됨 — 삭제 반영 생략: filter=%s", filter_str)

        # 원본 삭제 반영용. Kudu 는 DB 개념이 없어 목록에 나타난 테이블의 DB 를 범위로 삼는다.
        # table_filter(부분 문자열) 가 설정되면 목록이 일부뿐이므로 삭제 반영을 하지 않는다.
        for raw_name in table_names:
            db, table = self._parse_table_name(raw_name)
            qualified_name = f"{db}.{table}"
            self._mark_seen(qualified_name)
            if not filter_str:
                # 삭제 반영은 qualified_name 의 마지막 점 앞(부모 경로)으로 범위를 비교하므로
                # 같은 규칙으로 기록한다 — 테이블명에 점이 있으면(예: default.a.b) db 와 다르다.
                self._mark_scope_scanned(qualified_name.rsplit(".", 1)[0])

        for raw_name in table_names:
            db, table = self._parse_table_name(raw_name)
            if not self._in_scope(f"{db}.{table}"):
                continue
            try:
                self._sync_table(datasource_id, raw_name, result)
            except Exception as e:
                if self._skip_manual_mapped(result, raw_name, e):
                    continue
                logger.error("Failed to sync %s: %s", raw_name, e)
                result.failed += 1
                result.errors.append(f"{raw_name}: {e}")

        self._mark_removed_datasets(result)
        result.finished_at = datetime.now()
        logger.info(
            "Kudu sync completed: created=%d, updated=%d, skipped=%d, failed=%d, removed=%d",
            result.created, result.updated, result.skipped, result.failed, result.removed,
        )
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _parse_master_addresses(self) -> tuple[str, int]:
        """master_addresses 설정을 (host, port) 로 파싱한다.

        입력: "host1:7051,host2:7051,host3:7051" → 출력: ("host1,host2,host3", 7051)

        모든 master 가 같은 포트를 써야 한다(서로 다르면 마지막 포트가 쓰인다). 포트가 없으면 7051.
        """
        masters = self.settings.kudu_master_addresses
        host_parts = []
        port = 7051  # default Kudu master port
        for addr in masters.split(","):
            addr = addr.strip()
            if ":" in addr:
                h, p = addr.rsplit(":", 1)
                host_parts.append(h)
                port = int(p)
            else:
                host_parts.append(addr)
        return ",".join(host_parts), port

    def _kinit(self) -> None:
        """설정된 keytab 으로 kinit 을 실행해 Kerberos TGT 를 받는다(30초 타임아웃).

        Raises:
            RuntimeError: principal/keytab 미설정이거나 kinit 이 실패했을 때.
        """
        principal = self.settings.kudu_kerberos_principal
        keytab = self.settings.kudu_kerberos_keytab
        if not principal or not keytab:
            raise RuntimeError(
                "Kerberos is enabled but principal or keytab is not configured"
            )
        logger.info("Executing kinit for principal: %s", principal)
        result = subprocess.run(
            ["kinit", "-kt", keytab, principal],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"kinit failed (exit {result.returncode}): {result.stderr.strip()}"
            )
        logger.info("Kerberos TGT obtained successfully")

    def _parse_table_name(self, raw_name: str) -> tuple[str, str]:
        """Kudu 테이블 이름을 (database, table_name) 으로 파싱한다.

        Impala 명명 규칙 처리(첫 점에서만 분리):
        - "impala::mydb.my_table" → ("mydb", "my_table")
        - "impala::my_table"      → (default_database, "my_table")
        - "mydb.my_table"         → ("mydb", "my_table")  (Kudu–HMS 통합: 접두사 없이 db.table)
        - "my_table"              → (default_database, "my_table")
        parse_impala_naming 이 꺼져 있으면 원래 이름 그대로 default_database 아래에 둔다.
        """
        default_db = self.settings.kudu_default_database

        if not self.settings.kudu_parse_impala_naming:
            return (default_db, raw_name)
        name_part = raw_name
        if raw_name.startswith("impala::"):
            name_part = raw_name[len("impala::"):]
        if "." in name_part:
            db, table = name_part.split(".", 1)
            if db and table:
                return (db, table)
        return (default_db, name_part)

    def _map_kudu_type(self, kudu_type: str) -> str:
        """Kudu 컬럼 타입을 정규화된 카탈로그 타입으로 매핑(모르는 타입은 대문자 원문)."""
        return _KUDU_TYPE_MAP.get(kudu_type.lower(), kudu_type.upper())

    def _build_native_type(self, col) -> str:
        """decimal 정밀도/스케일, varchar 길이를 붙인 native 타입 문자열(속성 조회 실패 시 원 타입명)."""
        native_type = str(col.type)
        try:
            attrs = col.type_attributes
            if attrs:
                type_lower = native_type.lower()
                if type_lower == "decimal":
                    return f"DECIMAL({attrs.precision},{attrs.scale})"
                elif type_lower == "varchar":
                    return f"VARCHAR({attrs.length})"
        except Exception as e:
            logger.debug("Kudu 컬럼 타입 속성 조회 실패(무시): column=%s error=%s", col.name, e)
        return native_type

    def _sync_table(
        self, datasource_id: int, raw_name: str, result: SyncResult,
    ) -> None:
        """Kudu 테이블 하나를 카탈로그에 생성 또는 갱신한다(통계 조회 실패는 무시)."""
        db, table_name = self._parse_table_name(raw_name)
        qualified_name = f"{db}.{table_name}"
        urn = self._generate_urn(qualified_name, self.settings.kudu_origin)

        t = self._kudu_client.table(raw_name)
        schema = t.schema

        # Collect table statistics
        on_disk_size = None
        live_row_count = None
        try:
            stats = self._kudu_client.get_table_statistics(raw_name)
            if stats.on_disk_size != -1:
                on_disk_size = stats.on_disk_size
            if stats.live_row_count != -1:
                live_row_count = stats.live_row_count
        except Exception as e:
            logger.debug("Could not get statistics for %s: %s", raw_name, e)

        pk_columns = set(schema.primary_keys())

        # Build schema fields
        schema_fields = []
        for ordinal in range(t.num_columns):
            col = schema[ordinal]
            native_type = self._build_native_type(col)

            schema_fields.append({
                "field_path": col.name,
                "field_type": self._map_kudu_type(str(col.type)),
                "native_type": native_type,
                "description": col.comment or "",
                "nullable": str(col.nullable).lower(),
                "ordinal": ordinal,
                "is_primary_key": str(col.name in pk_columns).lower(),
            })

        # Build properties with kudu. prefix
        properties = {
            "kudu.table_id": t.id,
            "kudu.num_replicas": str(t.num_replicas),
            "kudu.raw_table_name": raw_name,
        }
        if on_disk_size is not None:
            properties["kudu.on_disk_size"] = str(on_disk_size)
        if live_row_count is not None:
            properties["kudu.live_row_count"] = str(live_row_count)
        if pk_columns:
            properties["kudu.primary_keys"] = ",".join(schema.primary_keys())

        # Per-column encoding and compression
        for i in range(t.num_columns):
            col = schema[i]
            try:
                if col.encoding:
                    properties[f"kudu.encoding.{col.name}"] = str(col.encoding)
            except Exception:
                pass
            try:
                if col.compression:
                    properties[f"kudu.compression.{col.name}"] = str(col.compression)
            except Exception:
                pass

        description = self._source_description(t.comment)
        existing = self.client.get_dataset_by_urn(urn)

        if existing:
            dataset_id = existing["id"]
            self.client.update_dataset(dataset_id, self._apply_common_update({
                "qualified_name": qualified_name,
                "table_type": "TABLE",
                "storage_format": "KUDU",
            }, existing, description))
            self.client.update_schema_fields(dataset_id, schema_fields)
            # 생성 시와 같은 속성 집합으로 갱신(어댑터 소유 접두사 키만 교체, 사용자 속성 보존).
            self._sync_dataset_properties(dataset_id, existing, properties)
            result.updated += 1
            logger.debug("Updated: %s", qualified_name)
        else:
            owners = []
            if t.owner:
                owners.append({
                    "owner_name": t.owner,
                    "owner_type": "TECHNICAL_OWNER",
                })
            self.client.create_dataset({
                "name": table_name,
                "datasource_id": datasource_id,
                "description": description,
                "origin": self.effective_origin,
                "qualified_name": qualified_name,
                "table_type": "TABLE",
                "storage_format": "KUDU",
                "schema_fields": schema_fields,
                "owners": owners,
                # catalog 서버 schema 는 ``[{key, value}, ...]`` list 를 받는다.
                "properties": [{"key": k, "value": v} for k, v in properties.items()],
            })
            result.created += 1
            logger.debug("Created: %s", qualified_name)
