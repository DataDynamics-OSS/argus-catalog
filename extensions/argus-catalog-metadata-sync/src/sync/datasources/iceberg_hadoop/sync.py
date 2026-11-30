# SPDX-License-Identifier: Apache-2.0
"""Iceberg Hadoop Catalog 메타데이터 동기화.

Hadoop Catalog(``HadoopCatalog``, Spark ``type=hadoop``)는 메타스토어 없이 웨어하우스 경로의 디렉터리 구조가 곧 카탈로그다::

    <warehouse>/<ns>[/<하위 ns>…]/<table>/metadata/version-hint.text   ← 현재 버전 N
                                         /metadata/v{N}.metadata.json   ← 스키마·파티션·스냅샷

pyiceberg 는 Hadoop Catalog 를 지원하지 않으므로 디렉터리를 직접 읽는다(``fs.open_warehouse``). 읽어 낸 메타데이터를
카탈로그에 넣는 변환은 Iceberg REST 어댑터와 같으므로, 그 어댑터의 ``_catalog`` 자리에 이 모듈의
``HadoopCatalogReader``(``list_namespaces``·``list_tables``·``load_table``)를 넣어 재사용한다.

규칙은 Java ``HadoopCatalog`` 와 같다.

- 테이블 디렉터리: ``metadata/`` 하위에 ``*.metadata.json`` 이 있는 디렉터리. 그 밖의 디렉터리는 네임스페이스.
- 현재 버전: ``version-hint.text`` 의 정수. 없거나 읽을 수 없으면 ``metadata/`` 의 가장 큰 ``v{N}``.
- 메타데이터 파일: ``v{N}.metadata.json``, gzip 압축이면 ``v{N}.gz.metadata.json``(또는 예전 ``v{N}.metadata.json.gz``).
- ``.``·``_`` 로 시작하는 디렉터리(``_temporary`` 등)는 건너뛴다. 웨어하우스 바로 아래 테이블(네임스페이스 없음)은 수집하지 않는다.
"""

from __future__ import annotations

import gzip
import logging
import re

from sync.core.catalog_client import CatalogClient
from sync.datasources.iceberg_hadoop.fs import WarehouseError, WarehouseFS, _join, open_warehouse
from sync.datasources.iceberg_rest.sync import IcebergRestMetadataSync

logger = logging.getLogger(__name__)

_VERSION_RE = re.compile(r"^v(\d+)(\.gz)?\.metadata\.json(\.gz)?$")


def _hidden(name: str) -> bool:
    return name.startswith(".") or name.startswith("_")


class _HadoopTable:
    """REST 어댑터가 쓰는 pyiceberg ``Table`` 의 일부(``metadata``·``schema()``)만 흉내 낸다."""

    def __init__(self, metadata, metadata_location: str):
        self.metadata = metadata
        self.metadata_location = metadata_location

    def schema(self):
        return self.metadata.schema()


class HadoopCatalogReader:
    """웨어하우스 디렉터리를 Iceberg 카탈로그처럼 읽는다(읽기 전용)."""

    def __init__(self, fs: WarehouseFS):
        self.fs = fs
        self._table_dir_cache: dict[str, bool] = {}

    # -- 판정 ---------------------------------------------------------------

    def _metadata_files(self, rel: str) -> list[str]:
        try:
            return [e.name for e in self.fs.list(_join(rel, "metadata")) if not e.is_dir]
        except FileNotFoundError:
            return []

    def is_table_dir(self, rel: str) -> bool:
        cached = self._table_dir_cache.get(rel)
        if cached is None:
            cached = any(_VERSION_RE.match(n) or n.endswith(".metadata.json") for n in self._metadata_files(rel))
            self._table_dir_cache[rel] = cached
        return cached

    def _child_dirs(self, parent: tuple[str, ...]) -> list[str]:
        return sorted(e.name for e in self.fs.list(_join(*parent)) if e.is_dir and not _hidden(e.name))

    # -- pyiceberg Catalog 와 같은 모양 ----------------------------------------

    def list_namespaces(self, parent: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
        """``parent`` 바로 아래 네임스페이스(테이블이 아닌 디렉터리). 루트는 웨어하우스 자체."""
        parent = tuple(parent)
        return [(*parent, d) for d in self._child_dirs(parent) if not self.is_table_dir(_join(*parent, d))]

    def list_tables(self, namespace: tuple[str, ...]) -> list[tuple[str, ...]]:
        namespace = tuple(namespace)
        if not namespace:
            return []
        return [(*namespace, d) for d in self._child_dirs(namespace) if self.is_table_dir(_join(*namespace, d))]

    def current_version(self, table_rel: str, files: list[str] | None = None) -> int:
        try:
            hint = self.fs.read(_join(table_rel, "metadata", "version-hint.text")).decode("utf-8").strip()
            if hint.isdigit():
                return int(hint)
            logger.warning("version-hint.text 가 정수가 아님(무시): %s=%r", table_rel, hint[:20])
        except FileNotFoundError:
            pass
        versions = [int(m.group(1)) for n in (files if files is not None else self._metadata_files(table_rel))
                    if (m := _VERSION_RE.match(n))]
        if not versions:
            raise FileNotFoundError(f"{table_rel}: 메타데이터 버전 파일(v<N>.metadata.json)이 없습니다")
        return max(versions)

    def load_table(self, identifier: tuple[str, ...]) -> _HadoopTable:
        from pyiceberg.table.metadata import TableMetadataUtil

        rel = _join(*identifier)
        files = self._metadata_files(rel)
        version = self.current_version(rel, files)
        candidates = [f"v{version}.metadata.json", f"v{version}.gz.metadata.json", f"v{version}.metadata.json.gz"]
        name = next((c for c in candidates if c in files), None)
        if name is None:
            raise FileNotFoundError(f"{rel}: v{version} 메타데이터 파일이 없습니다(version-hint 와 파일이 맞지 않음)")
        path = _join(rel, "metadata", name)
        raw = self.fs.read(path)
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return _HadoopTable(TableMetadataUtil.parse_raw(raw), self.fs.location(path))


def classify_connect_error(e: Exception) -> str:
    if isinstance(e, WarehouseError):
        return str(e)
    if isinstance(e, FileNotFoundError):
        return "웨어하우스 경로를 찾을 수 없습니다 — Warehouse 경로를 확인하세요."
    return f"웨어하우스를 읽지 못했습니다 ({type(e).__name__})."


class IcebergHadoopMetadataSync(IcebergRestMetadataSync):
    """Hadoop Catalog 웨어하우스의 Iceberg 테이블을 Argus Catalog 로 동기화한다.

    설정은 REST 어댑터와 같은 ``iceberg_rest_*`` (데이터 소스 키·대상/제외 네임스페이스·origin)에
    웨어하우스 접속 ``iceberg_hadoop_*`` 를 더한다(``sync.jobs.adapters._apply_iceberg_hadoop``).
    """

    datasource_name = "iceberg-hadoop"

    def __init__(self, client: CatalogClient, settings):
        super().__init__(client, settings)
        self.datasource_name = getattr(settings, "iceberg_rest_datasource_id", "") or "iceberg-hadoop"

    def connect(self) -> bool:
        """웨어하우스를 열고 루트 디렉터리를 나열해 확인한다(실패 시 False, ``connect_error`` 에 사유)."""
        try:
            self._catalog = self._build_catalog()
            self._catalog.list_namespaces()
            logger.info("Connected to Iceberg Hadoop Catalog warehouse %s",
                        getattr(self.settings, "iceberg_hadoop_warehouse", ""))
            return True
        except Exception as e:
            logger.error("Failed to open Iceberg Hadoop Catalog warehouse: %s", e)
            self._catalog = None
            self.connect_error = classify_connect_error(e)
            return False

    def _build_catalog(self) -> HadoopCatalogReader:
        s = self.settings
        g = lambda k, d="": getattr(s, f"iceberg_hadoop_{k}", d)  # noqa: E731
        fs = open_warehouse(
            g("warehouse"),
            s3_endpoint=g("s3_endpoint"), s3_region=g("s3_region"),
            s3_access_key=g("s3_access_key_id"), s3_secret_key=g("s3_secret_access_key"),
            webhdfs_url=g("webhdfs_url"), hdfs_user=g("hdfs_user"),
            kerberos=bool(g("kerberos_enabled", False)), principal=g("kerberos_principal"),
            keytab=g("kerberos_keytab"),
        )
        return HadoopCatalogReader(fs)
