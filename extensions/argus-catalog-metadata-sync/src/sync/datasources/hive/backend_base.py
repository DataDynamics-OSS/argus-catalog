# SPDX-License-Identifier: Apache-2.0
"""Hive Metastore 메타데이터 접근용 추상 백엔드 인터페이스.

Thrift(HMS API) 백엔드와 SQL(백엔드 RDBMS 직접 조회) 백엔드가 이 인터페이스를 구현하며,
같은 테이블에 대해 동일한 ``HiveTableMetadata`` 를 만들어야 한다.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class HiveTableMetadata:
    """Thrift/SQL 백엔드가 공통으로 돌려주는 정규화 테이블 메타데이터.

    백엔드와 sync 오케스트레이터 사이의 계약이며, 두 백엔드는 같은 테이블에 대해
    동일한 인스턴스를 만들어야 한다.
    """

    database: str
    table_name: str
    table_type: str                          # MANAGED_TABLE, EXTERNAL_TABLE, VIRTUAL_VIEW
    owner: str
    location: str | None                     # SDS.LOCATION or table.sd.location
    input_format: str | None                 # Java class name (e.g. OrcInputFormat)
    columns: list[dict] = field(default_factory=list)      # [{"name", "type", "comment"}]
    partition_keys: list[dict] = field(default_factory=list) # [{"name", "type", "comment"}]
    parameters: dict[str, str] = field(default_factory=dict) # TABLE_PARAMS key-value
    comment: str | None = None


class HiveBackend(ABC):
    """Hive Metastore 메타데이터 접근 추상 백엔드."""

    @abstractmethod
    def connect(self) -> bool:
        """연결한다. 성공하면 True(실패는 예외 대신 False)."""
        ...

    @abstractmethod
    def disconnect(self) -> None:
        """연결을 닫고 자원을 해제한다."""
        ...

    @abstractmethod
    def get_databases(self) -> list[str]:
        """전체 데이터베이스 이름 목록."""
        ...

    @abstractmethod
    def get_tables(self, database: str) -> list[str]:
        """데이터베이스의 테이블 이름 목록."""
        ...

    @abstractmethod
    def get_table_metadata(self, database: str, table: str) -> HiveTableMetadata:
        """테이블 하나의 전체 메타데이터."""
        ...
