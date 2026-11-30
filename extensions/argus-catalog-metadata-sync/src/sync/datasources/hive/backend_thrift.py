# SPDX-License-Identifier: Apache-2.0
"""Thrift 백엔드 — hmsclient(Thrift RPC)로 Hive Metastore 에 접근한다.

설정한 HMS 호스트·포트(기본 9083)에 연결해 표준 Thrift API 로 메타데이터를 읽는다.
Kerberos 가 켜져 있으면 연결 전에 ``kinit -kt`` 로 티켓을 받는다.
"""

import logging
import os
import subprocess

from sync.datasources.hive.backend_base import HiveBackend, HiveTableMetadata

logger = logging.getLogger(__name__)


class HiveThriftBackend(HiveBackend):
    """hmsclient 기반 Hive Metastore Thrift 백엔드."""

    def __init__(self, settings):
        self.settings = settings
        self._hms_client = None

    def _init_kerberos(self) -> None:
        """설정돼 있으면 keytab 으로 ``kinit`` 을 실행한다.

        Raises:
            FileNotFoundError: keytab 파일이 없을 때.
            RuntimeError: kinit 이 0 이 아닌 코드로 끝났을 때.
        """
        if not self.settings.hive_kerberos_enabled:
            return

        keytab = self.settings.hive_kerberos_keytab
        principal = self.settings.hive_kerberos_principal

        if not os.path.isfile(keytab):
            raise FileNotFoundError(f"Keytab file not found: {keytab}")

        logger.info("Initializing Kerberos: principal=%s, keytab=%s", principal, keytab)
        result = subprocess.run(
            ["kinit", "-kt", keytab, principal],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"kinit failed: {result.stderr.strip()}")
        logger.info("Kerberos authentication successful")

    def connect(self) -> bool:
        """Thrift 로 HMS 에 연결하고 ``get_all_databases`` 로 실제 응답을 확인한다."""
        try:
            self._init_kerberos()

            from hmsclient import HMSClient

            self._hms_client = HMSClient(
                host=self.settings.hive_metastore_host,
                port=self.settings.hive_metastore_port,
            )
            self._hms_client.open()
            self._hms_client.get_all_databases()
            logger.info(
                "Connected to Hive Metastore (Thrift) at %s:%d",
                self.settings.hive_metastore_host,
                self.settings.hive_metastore_port,
            )
            return True
        except Exception as e:
            logger.error("Failed to connect to Hive Metastore (Thrift): %s", e)
            return False

    def disconnect(self) -> None:
        """Thrift 연결을 닫는다(종료 오류는 무시)."""
        if self._hms_client:
            try:
                self._hms_client.close()
            except Exception as e:
                logger.debug("HMS Thrift 연결 종료 중 오류 무시: %s", e)
            self._hms_client = None

    def get_databases(self) -> list[str]:
        """HMS 의 전체 데이터베이스 이름."""
        return self._hms_client.get_all_databases()

    def get_tables(self, database: str) -> list[str]:
        """데이터베이스의 전체 테이블 이름."""
        return self._hms_client.get_all_tables(database)

    def get_table_metadata(self, database: str, table: str) -> HiveTableMetadata:
        """Thrift ``get_table`` 결과를 ``HiveTableMetadata`` 로 변환한다(None 파라미터 값은 제외)."""
        t = self._hms_client.get_table(database, table)

        columns = []
        if t.sd and t.sd.cols:
            for col in t.sd.cols:
                columns.append({
                    "name": col.name,
                    "type": col.type,
                    "comment": col.comment or "",
                })

        partition_keys = []
        for pk in (t.partitionKeys or []):
            partition_keys.append({
                "name": pk.name,
                "type": pk.type,
                "comment": pk.comment or "",
            })

        parameters = {}
        if t.parameters:
            parameters = {k: str(v) for k, v in t.parameters.items() if v is not None}

        return HiveTableMetadata(
            database=database,
            table_name=table,
            table_type=t.tableType or "MANAGED_TABLE",
            owner=t.owner or "",
            location=t.sd.location if t.sd else None,
            input_format=t.sd.inputFormat if t.sd else None,
            columns=columns,
            partition_keys=partition_keys,
            parameters=parameters,
            comment=parameters.get("comment"),
        )
