# SPDX-License-Identifier: Apache-2.0
"""Iceberg REST Catalog 메타데이터 동기화.

Apache Iceberg REST Catalog 스펙(Apache Polaris, Project Nessie, Lakekeeper, Tabular,
Snowflake Open Catalog 등이 구현)으로 연결해 namespace/table 메타데이터를 Argus Catalog 로 미러링한다.

테이블 한 행을 dataset 한 행으로, Iceberg 컬럼을 ``catalog_dataset_schemas`` 한 행으로 매핑한다.
partition/sort spec, snapshot, location 같은 Iceberg 고유 정보는 ``iceberg.`` 접두사의 dataset
properties(key/value)로 저장한다.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sync.core.config import snapshot_settings
from sync.core.base import BaseDatasourceSync, SyncResult
from sync.core.catalog_client import CatalogClient

logger = logging.getLogger(__name__)


def _has_auth_manager() -> bool:
    """pyiceberg 에 플러그형 인증 관리자(``auth`` 속성, 0.10+)가 있는지."""
    try:
        from pyiceberg.catalog.rest.auth import AuthManagerFactory  # noqa: F401
    except ImportError:
        return False
    return True


def classify_connect_error(e: Exception) -> str:
    """연결 실패 예외 → 화면에 보일 사유(입력값·비밀값은 넣지 않는다)."""
    name = type(e).__name__
    text = str(e)
    if name in ("ConnectionError", "ConnectTimeout", "ReadTimeout", "Timeout") or "NameResolution" in text:
        return "카탈로그 서버에 연결할 수 없습니다 — Catalog URI 의 호스트·포트를 확인하세요."
    if name in ("OAuthError", "UnauthorizedError") or "NotAuthorized" in text:
        return "인증에 실패했습니다 — 인증 방식과 Credential·Token·Scope 를 확인하세요."
    if name == "ForbiddenError":
        return "권한이 없습니다 — 이 계정에 카탈로그 조회 권한이 있는지 확인하세요."
    if "warehouse" in text.lower():
        return "Warehouse 를 찾을 수 없습니다 — Warehouse 이름을 확인하세요."
    if "No route" in text or name in ("NoSuchNamespaceError", "BadRequestError") or "404" in text:
        return "REST Catalog API 를 찾을 수 없습니다 — Catalog URI 의 경로(예: /api/catalog, /iceberg)를 확인하세요."
    return f"연결하지 못했습니다 ({name})."


def _map_iceberg_type(iceberg_type: Any) -> str:
    """Iceberg type 객체를 Argus 표준 타입 문자열로 변환.

    pyiceberg 의 타입 인스턴스는 ``__repr__`` 로 ``DecimalType(10, 2)`` 처럼
    출력되지만, 표시용으로는 ``DECIMAL(10,2)`` 형태가 더 익숙하다. nested(list/map/struct)는
    ``ARRAY<..>`` / ``MAP<k,v>`` / ``STRUCT<name:type,..>`` 로 재귀 변환하고, 알 수 없는 타입이나
    pyiceberg 미설치 시에는 ``str()`` 결과를 대문자로 쓴다.
    """
    try:
        from pyiceberg.types import (
            BinaryType,
            BooleanType,
            DateType,
            DecimalType,
            DoubleType,
            FixedType,
            FloatType,
            IntegerType,
            ListType,
            LongType,
            MapType,
            StringType,
            StructType,
            TimestampType,
            TimestamptzType,
            TimeType,
            UUIDType,
        )
    except ImportError:
        return str(iceberg_type).upper()

    if isinstance(iceberg_type, BooleanType):
        return "BOOLEAN"
    if isinstance(iceberg_type, IntegerType):
        return "INT"
    if isinstance(iceberg_type, LongType):
        return "BIGINT"
    if isinstance(iceberg_type, FloatType):
        return "FLOAT"
    if isinstance(iceberg_type, DoubleType):
        return "DOUBLE"
    if isinstance(iceberg_type, DateType):
        return "DATE"
    if isinstance(iceberg_type, TimeType):
        return "TIME"
    if isinstance(iceberg_type, TimestampType):
        return "TIMESTAMP"
    if isinstance(iceberg_type, TimestamptzType):
        return "TIMESTAMP_TZ"
    if isinstance(iceberg_type, StringType):
        return "STRING"
    if isinstance(iceberg_type, UUIDType):
        return "UUID"
    if isinstance(iceberg_type, BinaryType):
        return "BINARY"
    if isinstance(iceberg_type, FixedType):
        return f"FIXED({iceberg_type.length})"
    if isinstance(iceberg_type, DecimalType):
        return f"DECIMAL({iceberg_type.precision},{iceberg_type.scale})"
    if isinstance(iceberg_type, ListType):
        return f"ARRAY<{_map_iceberg_type(iceberg_type.element_type)}>"
    if isinstance(iceberg_type, MapType):
        k = _map_iceberg_type(iceberg_type.key_type)
        v = _map_iceberg_type(iceberg_type.value_type)
        return f"MAP<{k},{v}>"
    if isinstance(iceberg_type, StructType):
        parts = [
            f"{f.name}:{_map_iceberg_type(f.field_type)}"
            for f in iceberg_type.fields
        ]
        return f"STRUCT<{','.join(parts)}>"
    # Fallback — 알 수 없는 타입은 문자열화
    return str(iceberg_type).upper()


# 데이터를 바꾸지 않는 스냅샷 — 파일 정리(compaction · rewrite). 최종 적재 시각에서 뺀다(TODO-155)
_NON_DATA_OPERATIONS = frozenset({"replace"})


def last_data_snapshot_at(meta) -> datetime | None:
    """데이터를 바꾼 마지막 스냅샷(append · overwrite · delete)의 시각(UTC). 스냅샷이 없거나 읽지 못하면 None.

    카탈로그의 최종 적재 시각(``last_ingested_at``)으로 보낸다(TODO-155). 남아 있는 스냅샷만 본다(만료된 것은 모름)."""
    latest = None
    try:
        for snap in list(getattr(meta, "snapshots", None) or []):
            summary = getattr(snap, "summary", None)
            op = getattr(summary, "operation", None) if summary is not None else None
            if op is not None and getattr(op, "name", str(op)).lower() in _NON_DATA_OPERATIONS:
                continue
            ts = getattr(snap, "timestamp_ms", None)
            if isinstance(ts, int) and (latest is None or ts > latest):
                latest = ts
    except Exception:  # noqa: BLE001 — 부가 정보, 실패해도 수집은 계속
        return None
    return datetime.fromtimestamp(latest / 1000, tz=timezone.utc) if latest is not None else None


def _parse_time(value) -> datetime | None:
    """카탈로그가 돌려준 시각(ISO, 시간대 없으면 UTC) → datetime. 못 읽으면 None."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def ingested_update(existing: dict | None, at: datetime | None) -> dict:
    """최종 적재 시각을 보낼지 — 카탈로그에 적힌 값보다 늦을 때만(화면에서 적은 더 늦은 값을 덮지 않게, TODO-155)."""
    if at is None:
        return {}
    current = _parse_time((existing or {}).get("last_ingested_at"))
    if current is not None and current >= at:
        return {}
    return {"last_ingested_at": at.isoformat()}


class IcebergRestMetadataSync(BaseDatasourceSync):
    """REST Catalog 구현체의 Iceberg 테이블을 Argus Catalog 로 동기화한다."""

    # datasource_name 은 ``catalog_datasources.datasource_id`` 와 매칭되며,
    # 같은 키로 SyncScheduler 에 등록된다. settings 에서 변경 가능.
    datasource_name = "iceberg-rest"
    settings_prefix = "iceberg_rest"
    property_prefix = "iceberg."

    def __init__(self, client: CatalogClient, settings):
        super().__init__(client)
        # 실행 중 전역 settings 변경(연결 설정 API)에 흔들리지 않도록 스냅샷 보관.
        self.settings = snapshot_settings(settings)
        self.datasource_name = settings.iceberg_rest_datasource_id or "iceberg-rest"
        self._catalog = None  # pyiceberg RestCatalog 인스턴스

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> bool:
        """RestCatalog 를 만들고 루트 ``list_namespaces`` 로 연결을 확인한다(실패 시 False)."""
        try:
            self._catalog = self._build_catalog()
            # 가장 가벼운 호출로 살아있는지 확인 — 루트 네임스페이스 나열.
            self._catalog.list_namespaces()
            logger.info(
                "Connected to Iceberg REST Catalog at %s (warehouse=%r)",
                self.settings.iceberg_rest_uri,
                self.settings.iceberg_rest_warehouse,
            )
            return True
        except Exception as e:
            logger.error("Failed to connect to Iceberg REST Catalog: %s", e)
            self._catalog = None
            self.connect_error = classify_connect_error(e)
            return False

    def disconnect(self) -> None:
        """카탈로그 참조를 해제한다."""
        # pyiceberg RestCatalog 은 명시적 close 가 없다. 세션 해제는 GC 에 위임.
        self._catalog = None

    # ------------------------------------------------------------------
    # Discover / Sync
    # ------------------------------------------------------------------

    def discover(self) -> list[dict]:
        """대상 네임스페이스의 테이블 목록(미연결이면 먼저 연결, 실패 시 빈 목록)."""
        if self._catalog is None and not self.connect():
            logger.warning("Iceberg REST 연결 실패 — discover 빈 결과 반환")
            return []

        tables = []
        for ns in self._iter_namespaces():
            ns_str = ".".join(ns)
            try:
                for ident in self._catalog.list_tables(ns):
                    table_name = ident[-1]
                    tables.append({
                        "database": ns_str,
                        "schema": ns_str,
                        "table": table_name,
                        "qualified_name": f"{ns_str}.{table_name}",
                        "table_type": "ICEBERG_TABLE",
                        "columns_count": 0,
                    })
            except Exception as e:
                logger.warning("list_tables(%s) failed: %s", ns_str, e)
        logger.debug("Iceberg REST discover 완료: tables=%d", len(tables))
        return tables

    def sync(self) -> SyncResult:
        """대상 네임스페이스의 테이블을 동기화하고 원본에서 사라진 데이터셋을 removed 로 표시한다."""
        result = SyncResult(datasource=self.datasource_name)
        datasource = self._resolve_datasource(result)
        if not datasource:
            return result

        if self._catalog is None and not self.connect():
            logger.warning("Iceberg REST 연결 실패로 sync 중단: datasource=%s", self.datasource_name)
            result.errors.append("Failed to connect to Iceberg REST Catalog")
            result.finished_at = datetime.now()
            return result

        datasource_id = datasource["id"]
        # 환경(DEV/STAGING/PROD) 은 catalog 의 데이터 소스 행 origin 이 기준 —
        # ``_resolve_datasource`` 가 ``self._effective_origin`` 으로 확정한다(설정은 fallback).
        namespaces = list(self._iter_namespaces())
        logger.info("Syncing %d Iceberg namespaces", len(namespaces))

        for ns in namespaces:
            try:
                self._sync_namespace(datasource_id, ns, result)
            except Exception as e:
                ns_str = ".".join(ns)
                logger.error("Failed to sync namespace %s: %s", ns_str, e)
                result.errors.append(f"Namespace {ns_str}: {e}")

        self._mark_removed_datasets(result)
        result.finished_at = datetime.now()
        logger.info(
            "Iceberg REST sync completed: created=%d, updated=%d, skipped=%d, failed=%d, "
            "removed=%d",
            result.created, result.updated, result.skipped, result.failed, result.removed,
        )
        return result

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _build_catalog(self):
        """pyiceberg ``RestCatalog`` 생성.

        Polaris/Lakekeeper 의 OAuth2 client-credential, 단순 Bearer 토큰,
        그리고 인증 없는 카탈로그를 모두 한 코드 경로로 지원.
        """
        try:
            from pyiceberg.catalog.rest import RestCatalog
        except ImportError as e:
            raise RuntimeError(
                "pyiceberg is not installed. Install with: pip install 'pyiceberg[pyarrow]'"
            ) from e

        s = self.settings
        props: dict[str, str] = {
            "uri": s.iceberg_rest_uri,
        }
        if s.iceberg_rest_warehouse:
            props["warehouse"] = s.iceberg_rest_warehouse

        auth_type = (s.iceberg_rest_auth_type or "none").lower()
        # 인증 값(credential/token)은 로그에 남기지 않는다 — 유형만 기록.
        logger.debug("Iceberg RestCatalog 생성: uri=%s auth_type=%s extra_props=%d",
                     s.iceberg_rest_uri, auth_type, len(s.iceberg_rest_extra_properties or {}))
        if auth_type == "oauth2":
            # OAuth2 client_credentials — Polaris 의 표준 인증 흐름.
            if s.iceberg_rest_auth_credential:
                props["credential"] = s.iceberg_rest_auth_credential
            if s.iceberg_rest_auth_scope:
                props["scope"] = s.iceberg_rest_auth_scope
        elif auth_type == "bearer":
            if s.iceberg_rest_auth_token:
                props["token"] = s.iceberg_rest_auth_token
        elif _has_auth_manager():
            # 인증 없음: pyiceberg 0.10+ 의 기본(legacy OAuth2) 관리자는 토큰이 없어도
            # "Authorization: Bearer None" 을 보내 Gravitino 등이 401 로 거부한다 → noop 관리자를 명시.
            props["auth"] = {"type": "noop"}  # type: ignore[assignment]

        # 추가 옵션 (s3.endpoint, s3.access-key-id, py-io-impl 등) 머지.
        # 사용자 입력을 우선시하지 않고, 위에서 채운 인증 키를 덮어쓰지 않도록 setdefault.
        for k, v in (s.iceberg_rest_extra_properties or {}).items():
            props.setdefault(str(k), str(v))

        # name 은 식별용 라벨 — 실제 호출에는 영향 없음.
        return RestCatalog(name=self.datasource_name, **props)

    def _iter_namespaces(self):
        """대상 네임스페이스를 순회하는 제너레이터(네임스페이스는 이름 튜플).

        설정에서 ``namespaces`` 가 지정된 경우 정확히 그 목록만(제외 목록 미적용), 아니면
        루트부터 모든 하위 네임스페이스를 BFS 로 펼친다.
        ``exclude_namespaces`` 에 점 표기로 들어온 항목은 prefix 매치로 차단(하위 전체 제외).
        """
        if self.settings.iceberg_rest_namespaces:
            for raw in self.settings.iceberg_rest_namespaces:
                yield tuple(raw.split("."))
            return

        excludes = {tuple(e.split(".")) for e in (self.settings.iceberg_rest_exclude_namespaces or [])}

        def _is_excluded(ns: tuple[str, ...]) -> bool:
            return any(ns[: len(ex)] == ex for ex in excludes)

        # 루트 네임스페이스부터 시작.
        try:
            roots = self._catalog.list_namespaces()
        except Exception as e:
            logger.warning("list_namespaces() failed at root: %s", e)
            return

        queue: list[tuple[str, ...]] = [tuple(r) for r in roots]
        visited: set[tuple[str, ...]] = set()
        while queue:
            ns = queue.pop(0)
            if ns in visited:  # 부모-prefix 자식을 반환하는 구현에서 무한 루프/중복 방지
                continue
            visited.add(ns)
            if _is_excluded(ns):
                continue
            yield ns
            # 하위 네임스페이스 확장.
            try:
                children = self._catalog.list_namespaces(ns)
            except Exception as e:
                logger.debug("하위 네임스페이스 조회 실패(무시): ns=%s error=%s", ".".join(ns), e)
                children = []
            for c in children:
                child = tuple(c)
                if child != ns and child not in visited:  # 일부 구현은 자기 자신을 반환
                    queue.append(child)

    def _sync_namespace(
        self, datasource_id: int, namespace: tuple[str, ...], result: SyncResult,
    ) -> None:
        """네임스페이스 하나의 모든 테이블을 동기화한다(목록 조회 실패 시 오류만 기록)."""
        ns_str = ".".join(namespace)
        try:
            idents = self._catalog.list_tables(namespace)
        except Exception as e:
            logger.warning("list_tables(%s) failed: %s", ns_str, e)
            result.errors.append(f"{ns_str}: list_tables failed: {e}")
            return

        # 원본 삭제 반영용 — 목록 조회에 성공한 네임스페이스와 그 테이블을 먼저 기록.
        for ident in idents:
            self._mark_seen(f"{ns_str}.{ident[-1]}")
        self._mark_scope_scanned(ns_str)
        logger.debug("Iceberg 네임스페이스 테이블 목록: ns=%s tables=%d", ns_str, len(idents))

        for ident in idents:
            table_name = ident[-1]
            qualified_name = f"{ns_str}.{table_name}"
            if not self._in_scope(qualified_name):
                continue
            try:
                self._sync_table(datasource_id, namespace, table_name, result)
            except Exception as e:
                if self._skip_manual_mapped(result, qualified_name, e):
                    continue
                logger.error("Failed to sync %s: %s", qualified_name, e)
                result.failed += 1
                result.errors.append(f"{qualified_name}: {e}")

    def _sync_table(
        self,
        datasource_id: int,
        namespace: tuple[str, ...],
        table_name: str,
        result: SyncResult,
    ) -> None:
        """테이블 하나를 ``load_table`` 로 읽어 카탈로그에 생성 또는 갱신한다.

        partition/sort/snapshot/테이블 properties 수집은 best-effort — 개별 실패는 무시한다.
        """
        ns_str = ".".join(namespace)
        qualified_name = f"{ns_str}.{table_name}"
        # catalog 서버와 동일한 dot-join URN (카탈로그 datasource_id 기준, 환경 미포함).
        urn = self._generate_urn(qualified_name)

        # load_table 은 metadata.json 을 가져오므로 Iceberg 호출 중 가장 무거움.
        table = self._catalog.load_table((*namespace, table_name))
        meta = table.metadata
        schema = table.schema()

        # 파티션 컬럼: 현재 partition_spec 의 source field id 들을 컬럼명으로 변환.
        partition_field_ids: set[int] = set()
        try:
            spec = meta.spec()  # 현재(default) spec
            for f in spec.fields:
                partition_field_ids.add(f.source_id)
        except Exception:
            pass

        # 식별자(primary key 유사) 필드 — Iceberg v2 의 identifier_field_ids.
        identifier_field_ids: set[int] = set(getattr(schema, "identifier_field_ids", []) or [])

        schema_fields = []
        for ordinal, field in enumerate(schema.fields):
            schema_fields.append({
                "field_path": field.name,
                "field_type": _map_iceberg_type(field.field_type),
                "native_type": str(field.field_type),
                "description": field.doc or "",
                "nullable": str(not field.required).lower(),
                "ordinal": ordinal,
                "is_primary_key": str(field.field_id in identifier_field_ids).lower(),
                "is_partition_key": str(field.field_id in partition_field_ids).lower(),
            })

        # dataset properties — Iceberg 고유 정보를 ``iceberg.`` 접두사 key/value 로 저장.
        properties: dict[str, str] = {
            "iceberg.namespace": ns_str,
            "iceberg.format_version": str(getattr(meta, "format_version", "")),
        }
        if meta.location:
            properties["iceberg.location"] = meta.location
        if meta.current_snapshot_id is not None:
            properties["iceberg.current_snapshot_id"] = str(meta.current_snapshot_id)
        try:
            properties["iceberg.last_updated_ms"] = str(meta.last_updated_ms)
        except AttributeError:
            pass
        try:
            spec_cols = [
                schema.find_column_name(f.source_id) or f"<id={f.source_id}>"
                for f in meta.spec().fields
            ]
            if spec_cols:
                properties["iceberg.partition_columns"] = ",".join(spec_cols)
                properties["iceberg.partition_transforms"] = ",".join(
                    str(f.transform) for f in meta.spec().fields
                )
        except Exception:
            pass
        # 식별자/버전 정보 — schema/spec/sort-order 의 진화 추적용.
        for attr, key in (
            ("table_uuid", "iceberg.table_uuid"),
            ("last_column_id", "iceberg.last_column_id"),
            ("last_sequence_number", "iceberg.last_sequence_number"),
            ("current_schema_id", "iceberg.current_schema_id"),
            ("default_spec_id", "iceberg.current_partition_spec_id"),
            ("default_sort_order_id", "iceberg.sort_order_id"),
        ):
            try:
                v = getattr(meta, attr, None)
                if v is not None:
                    properties[key] = str(v)
            except Exception:
                pass

        # 현재 sort order — 정렬 컬럼/transform/방향 직렬화.
        try:
            sort_order = None
            for so in (getattr(meta, "sort_orders", None) or []):
                if so.order_id == getattr(meta, "default_sort_order_id", None):
                    sort_order = so
                    break
            if sort_order and getattr(sort_order, "fields", None):
                sort_cols, sort_transforms, sort_dirs = [], [], []
                for sf in sort_order.fields:
                    sort_cols.append(
                        schema.find_column_name(sf.source_id) or f"<id={sf.source_id}>"
                    )
                    sort_transforms.append(str(sf.transform))
                    direction = getattr(sf, "direction", None)
                    sort_dirs.append(getattr(direction, "name", str(direction)).lower())
                properties["iceberg.sort_columns"] = ",".join(sort_cols)
                properties["iceberg.sort_transforms"] = ",".join(sort_transforms)
                properties["iceberg.sort_directions"] = ",".join(sort_dirs)
        except Exception:
            pass

        # 스냅샷 통계 — 현재 snapshot.summary 에 들어 있는 모든 키.
        try:
            snaps = list(getattr(meta, "snapshots", None) or [])
            properties["iceberg.snapshots_count"] = str(len(snaps))
            cur = meta.current_snapshot()
            if cur is not None:
                if getattr(cur, "parent_snapshot_id", None) is not None:
                    properties["iceberg.snapshot.parent_id"] = str(cur.parent_snapshot_id)
                if getattr(cur, "sequence_number", None) is not None:
                    properties["iceberg.snapshot.sequence_number"] = str(cur.sequence_number)
                if getattr(cur, "schema_id", None) is not None:
                    properties["iceberg.snapshot.schema_id"] = str(cur.schema_id)
                # summary — pyiceberg 0.7+ 에서는 ``Summary`` 객체(operation + additional_properties)
                summary = getattr(cur, "summary", None)
                if summary is not None:
                    op = getattr(summary, "operation", None)
                    if op is not None:
                        # ``Operation.APPEND`` 같은 enum 형태 → "append"
                        op_str = getattr(op, "name", str(op)).lower()
                        properties["iceberg.snapshot.operation"] = op_str
                    extra = getattr(summary, "additional_properties", None) or {}
                    for k, v in extra.items():
                        if v is None:
                            continue
                        properties[f"iceberg.snapshot.{k}"] = str(v)
        except Exception:
            pass

        # 테이블 properties 는 전체를 노출 — 사용자가 자유롭게 설정한 것까지 모두.
        for k, v in (meta.properties or {}).items():
            if v is None:
                continue
            properties[f"iceberg.props.{k}"] = str(v)

        # 일부 카탈로그는 description 을 ``description`` 키에 넣음. 둘 다 비면 None —
        # 빈 문자열로 사용자가 작성한 설명을 덮어쓰지 않도록 갱신 시 전송하지 않는다.
        description = self._source_description(
            (meta.properties or {}).get("comment")
            or (meta.properties or {}).get("description")
        )

        existing = self.client.get_dataset_by_urn(urn)
        if existing:
            dataset_id = existing["id"]
            self.client.update_dataset(dataset_id, self._apply_common_update({
                "qualified_name": qualified_name,
                "table_type": "ICEBERG_TABLE",
                "storage_format": "ICEBERG",
                **ingested_update(existing, last_data_snapshot_at(meta)),
            }, existing, description))
            self.client.update_schema_fields(dataset_id, schema_fields)
            # snapshot id / last_updated_ms 같은 datasource-specific 메타는 매 sync 마다
            # 새 값으로 갱신 — ``iceberg.`` 키만 교체하고 사용자 속성은 보존한다.
            self._sync_dataset_properties(dataset_id, existing, properties)
            result.updated += 1
            logger.debug("Updated: %s", qualified_name)
        else:
            owners = []
            owner = (meta.properties or {}).get("owner")
            if owner:
                owners.append({"owner_name": owner, "owner_type": "TECHNICAL_OWNER"})
            self.client.create_dataset({
                "name": table_name,
                "datasource_id": datasource_id,
                "description": description,
                "origin": self.effective_origin,
                "qualified_name": qualified_name,
                "table_type": "ICEBERG_TABLE",
                "storage_format": "ICEBERG",
                "schema_fields": schema_fields,
                "owners": owners,
                "properties": [
                    {"key": k, "value": v} for k, v in properties.items()
                ],
            })
            result.created += 1
            logger.debug("Created: %s", qualified_name)
