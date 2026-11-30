# SPDX-License-Identifier: Apache-2.0
"""데이터 소스별 sync 어댑터의 공통 기반 클래스와 결과 모델.

카탈로그 datasource 해석·URN 생성·갱신 payload 규칙·FK lineage 일괄 등록·원본 삭제 반영
(removed 표시) 같은 어댑터 공통 로직을 제공한다.
"""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

from sync.core.catalog_client import CatalogClient

from sync.core import urn as urn_mod

logger = logging.getLogger(__name__)

# 카탈로그가 직접 관리하는 데이터셋 속성 키 접두어(Avro 편집본 argus.avro_schema 등) — 수집은 건드리지 않는다
CATALOG_INTERNAL_PREFIX = "argus."


@dataclass
class SyncResult:
    """sync 1회 실행 결과(건수 집계·오류 목록)."""

    datasource: str
    started_at: datetime = field(default_factory=datetime.now)
    finished_at: datetime | None = None
    created: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    # 원본에서 사라져 카탈로그에서 status="removed" 로 표시한 데이터셋 수.
    removed: int = 0
    # 카탈로그 datasource 해석 실패 등으로 sync 자체를 수행하지 못했는지.
    aborted: bool = False
    errors: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.created + self.updated + self.skipped + self.failed

    @property
    def success(self) -> bool:
        # datasource 미존재(aborted) 외에 DB 단위 실패처럼 ``failed`` 카운트 없이 ``errors`` 에만
        # 쌓이는 실패도 있으므로 셋 다 깨끗해야 성공으로 본다.
        return self.failed == 0 and not self.aborted and not self.errors

    def to_dict(self) -> dict:
        """API 응답용 dict. ``errors`` 는 앞 50건만 담는다."""
        return {
            "datasource": self.datasource,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "failed": self.failed,
            "removed": self.removed,
            "aborted": self.aborted,
            "total": self.total,
            "success": self.success,
            "errors": self.errors[:50],
        }


def group_fk_entries(fk_rows, urn_fn) -> list[dict]:
    """outgoing FK row 들을 constraint 단위로 묶어 catalog FK lineage 엔트리로 변환한다.

    RDBMS 어댑터(mysql/postgresql/oracle/mssql)가 공통으로 쓰는 그룹화 로직.
    각 어댑터는 자신의 row 형태를 정규화 튜플로 매핑해 넘긴다.

    Args:
        fk_rows: ``(constraint_name, ref_qualified_name, local_column, ref_column)`` iterable.
        urn_fn: ``ref_qualified_name`` → source dataset URN 변환 함수.

    Returns:
        ``[{source_urn, columns: [{local, referenced}], description}]``.
        composite FK 한 건은 ``columns`` 가 N>1 이 된다. 같은 부모를 가리키는 FK 가 여럿이면
        (예: ``film.language_id``·``film.original_language_id`` → ``language``) 부모 단위로 한
        엔트리에 합친다 — 카탈로그 lineage 는 (source, target, relation_type, lineage_source) 가
        UNIQUE 라 엔트리를 따로 보내면 409 로 이 테이블의 FK lineage 전체가 실패한다.
    """
    by_source: dict[str, dict] = {}
    names: dict[str, list[str]] = {}
    for cname, ref_qname, local_col, ref_col in fk_rows:
        urn = urn_fn(ref_qname)
        entry = by_source.setdefault(urn, {"source_urn": urn, "columns": [], "description": ""})
        constraint_names = names.setdefault(urn, [])
        if cname not in constraint_names:
            constraint_names.append(cname)
        pair = {"local": local_col, "referenced": ref_col}
        if pair not in entry["columns"]:  # 같은 컬럼 쌍의 중복 제약 — column mapping UNIQUE
            entry["columns"].append(pair)
    for urn, entry in by_source.items():
        entry["description"] = "FK " + ", ".join(names[urn])
    return list(by_source.values())


#: 카탈로그 백엔드가 받는 dataset origin 값(``DatasetOrigin`` enum).
ALLOWED_ORIGINS = ("PROD", "DEV", "STAGING")


def normalize_origin(value) -> str | None:
    """origin 값을 대문자로 정규화. 허용 집합(PROD/DEV/STAGING)이 아니면 None."""
    text = str(value or "").strip().upper()
    return text if text in ALLOWED_ORIGINS else None


class BaseDatasourceSync(ABC):
    """데이터 소스별 메타데이터 동기화 어댑터의 추상 기반 클래스."""

    datasource_name: str = ""
    # 설정 필드 접두사(예: ``hive`` → ``settings.hive_origin`` / ``hive_schedule_*``).
    settings_prefix: str = ""
    # 이 어댑터가 소유(매 sync 마다 원본 기준으로 재작성)하는 dataset property 키 접두사.
    # 이 접두사가 아닌 키(사용자·다른 기능이 추가한 속성)는 갱신 시 보존한다.
    property_prefix: str = ""
    # 작업 API 의 범위 규칙 — __init__ 을 거치지 않는 하위 클래스 대비 클래스 기본값
    scope_rules = None

    def __init__(self, client: CatalogClient):
        self.client = client
        # 작업 API 의 범위 규칙(sync.jobs.scope.ScopeRules) — 설정 파일 기반 실행은 None(전체)
        self.scope_rules = None
        # 이번 실행에서 dataset 생성 시 보낼 origin — ``_resolve_datasource`` 가 카탈로그
        # datasource 행의 origin 을 우선으로 확정한다(설정 ``*_origin`` 은 fallback).
        self._effective_origin: str | None = None
        # 카탈로그 ``catalog_datasources.datasource_id`` 문자열(예: ``mysql-19d0…``).
        # sync 시작 시 ``_resolve_datasource`` 가 채우며 URN 생성의 유일한 기준이다.
        # 설정 키(``datasource_name``)는 type 문자열일 수 있어 URN 에 쓰면 안 된다.
        self.catalog_datasource_key: str | None = None
        # 데이터셋 URN 범위 — 데이터 소스의 SYNC 카탈로그 키(design/urn-design.md). 없으면 datasource_id(``catalog_urn_key``).
        self._catalog_key: str | None = None
        # 원본 삭제 반영용 — 이번 실행에서 원본에 존재함을 확인한 URN 과, 테이블 목록
        # 조회에 성공한 범위(테이블의 부모 경로: db / db.schema / catalog.schema 등).
        self._seen_urns: set[str] = set()
        self._scanned_scopes: set[str] = set()
        # FK lineage 는 테이블마다 바로 등록하지 않고 모았다가 실행 끝에 등록한다 — 부모 테이블이
        # 같은 실행에서 뒤에(이름순) 생성되면 즉시 등록 시 부모가 아직 없어 첫 sync 에서 빠진다.
        self._pending_fk: list[tuple[int, str, list[dict]]] = []

    @abstractmethod
    def connect(self) -> bool:
        """원본 데이터 소스에 연결한다. 성공하면 True."""

    @abstractmethod
    def disconnect(self) -> None:
        """원본 데이터 소스 연결을 닫는다."""

    @abstractmethod
    def discover(self) -> list[dict]:
        """동기화 없이 원본의 데이터베이스/스키마/테이블을 탐색한다.

        최소 ``{database, table, columns_count}`` 키를 가진 dict 목록을 반환한다
        (어댑터에 따라 ``schema``·``type`` 등이 추가될 수 있다).
        """

    @abstractmethod
    def sync(self) -> SyncResult:
        """전체 메타데이터 동기화를 수행하고 결과를 반환한다."""

    # ------------------------------------------------------------------
    # 카탈로그 datasource 해석 / URN
    # ------------------------------------------------------------------

    def _resolve_datasource(self, result: SyncResult) -> dict | None:
        """카탈로그의 datasource 행을 찾아 URN 기준 키를 확정한다.

        못 찾거나(미등록·동일 type 다중 등록으로 모호) ``datasource_id`` 가 비어 있으면
        ``result.errors`` 에 사유를 남기고 None 을 반환한다 — 이 경우 호출부는 sync 를
        중단해야 한다(플랫폼 이름으로 URN 을 만들어 중복 생성 오류를 내지 않도록).
        """
        self._seen_urns = set()
        self._scanned_scopes = set()
        self._pending_fk = []
        self.catalog_datasource_key = None
        self._catalog_key = None
        self._effective_origin = None
        datasource = self.client.get_datasource_by_name(self.datasource_name)
        if not datasource:
            logger.warning("카탈로그 datasource 해석 실패로 sync 중단: datasource=%s",
                           self.datasource_name)
            result.errors.append(
                f"Datasource '{self.datasource_name}' not found in Argus Catalog — "
                "카탈로그에 등록되어 있는지 확인하고, 같은 type 의 데이터 소스가 여러 개면 "
                "설정에 datasource_id 를 명시하세요."
            )
            result.aborted = True
            result.finished_at = datetime.now()
            return None
        key = datasource.get("datasource_id")
        if not key:
            logger.warning("카탈로그 datasource 응답에 datasource_id 없음 — sync 중단: datasource=%s",
                           self.datasource_name)
            result.errors.append(
                f"Datasource '{self.datasource_name}' 응답에 datasource_id 가 없습니다."
            )
            result.aborted = True
            result.finished_at = datetime.now()
            return None
        self.catalog_datasource_key = str(key)
        self._catalog_key = str(datasource.get("catalog_key") or "") or None
        if self.catalog_datasource_key != self.datasource_name:
            logger.info(
                "Datasource '%s' → catalog datasource_id '%s' 로 URN 을 생성합니다",
                self.datasource_name, self.catalog_datasource_key,
            )
        self._effective_origin = self._resolve_origin(datasource)
        return datasource

    def _configured_origin(self) -> str | None:
        """설정 파일의 ``<prefix>_origin`` (fallback 용). 미설정·잘못된 값이면 None."""
        settings = getattr(self, "settings", None)
        if not self.settings_prefix or settings is None:
            return None
        return normalize_origin(getattr(settings, f"{self.settings_prefix}_origin", None))

    def _resolve_origin(self, datasource: dict) -> str:
        """dataset origin 확정 — 카탈로그 datasource 행의 origin 이 우선.

        백엔드는 dataset.origin 을 datasource.origin 의 미러로 취급한다(datasource origin 변경 시
        소속 dataset 일괄 갱신). 설정 값을 우선하면 DEV 데이터 소스에 PROD dataset 이 생긴다.
        """
        ds_origin = normalize_origin(datasource.get("origin"))
        if ds_origin:
            return ds_origin
        if datasource.get("origin"):
            logger.warning("Datasource '%s' 의 origin 값이 올바르지 않아 설정값으로 대체합니다: %r",
                           self.datasource_name, datasource.get("origin"))
        return self._configured_origin() or "PROD"

    @property
    def effective_origin(self) -> str:
        """create payload 에 넣을 origin(해석 전이면 설정값 → PROD)."""
        return self._effective_origin or self._configured_origin() or "PROD"

    @property
    def catalog_urn_key(self) -> str | None:
        """데이터셋 URN 범위 — SYNC 카탈로그 키, 응답에 없으면 데이터 소스 식별자."""
        return getattr(self, "_catalog_key", None) or self.catalog_datasource_key

    def _generate_urn(self, dataset_name: str, origin: str = "") -> str:
        """데이터셋 URN — ``urn:argus:dataset:{카탈로그 키}:{경로}`` (backend 와 같은 규칙, design/urn-design.md).

        ``dataset_name`` 은 ``.`` 로 이은 경로(qualified_name), 카탈로그 키는 ``_resolve_datasource()`` 로 확인한 값이며
        조회 전이면 오류다. 환경은 URN 에 넣지 않는다 — ``origin`` 인자는 호출부 호환을 위해 남겨 둔다.
        """
        if not self.catalog_urn_key:
            raise RuntimeError(
                f"catalog datasource_id 가 확인되지 않아 URN 을 만들 수 없습니다 "
                f"(datasource={self.datasource_name}). sync() 에서 _resolve_datasource 를 "
                "먼저 호출해야 합니다."
            )
        return urn_mod.dataset_urn(self.catalog_urn_key, urn_mod.split_path(dataset_name))

    # ------------------------------------------------------------------
    # 갱신 payload 공통 처리
    # ------------------------------------------------------------------

    @staticmethod
    def _source_description(value) -> str | None:
        """원본 코멘트를 카탈로그 description 으로 변환. 비어 있으면 None(=전송 안 함)."""
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _apply_common_update(payload: dict, existing: dict, description) -> dict:
        """기존 데이터셋 갱신 payload 에 공통 규칙을 적용한다.

        - 원본 코멘트가 비어 있으면 ``description`` 을 보내지 않는다. 카탈로그는 None 이면
          미변경, ``""`` 이면 덮어쓰므로, 빈 값을 보내면 사용자가 작성한 설명이 매 스케줄마다
          지워진다.
        - 이전 실행에서 ``removed`` 로 표시된 데이터셋이 원본에 다시 나타나면 ``active`` 로 복원.
        """
        payload.pop("description", None)
        desc = BaseDatasourceSync._source_description(description)
        if desc is not None:
            payload["description"] = desc
        if (existing or {}).get("status") == "removed":
            payload["status"] = "active"
        return payload

    def _sync_dataset_properties(self, dataset_id: int, existing: dict | None,
                                 properties: dict[str, str]) -> None:
        """기존 데이터셋의 properties 를 원본 기준으로 갱신한다(생성 시와 같은 속성 집합).

        카탈로그 ``PUT /datasets/{id}/properties`` 는 **전체 교체**라 그대로 보내면 사용자가 UI 에서
        추가한 속성이나 다른 기능의 속성(품질 검증 주기·기본 표준 사전 등)이 매 sync 마다 지워진다.
        그래서 이 어댑터 소유 접두사(``property_prefix``) 키만 원본 값으로 다시 쓰고 나머지는
        기존 값을 그대로 실어 보낸다. 원본에서 사라진 소유 키는 제거된다. 변경이 없으면 호출 생략.

        카탈로그 내부 키(``argus.`` — Avro 편집본 · 기본 표준 사전 등)는 보내지 않는다. 카탈로그가 payload 에 없는 내부 키를
        그대로 두므로, 실어 보내면 조회 뒤 사용자가 고친 Avro 편집본을 조회 때의 값으로 되돌릴 수 있다(DEF-SYNC-002).
        """
        from sync.core.catalog_client import fit_properties

        prefix = self.property_prefix
        desired = fit_properties([{"key": k, "value": v} for k, v in properties.items()])
        current: dict[str, str] = {}
        for p in (existing or {}).get("properties") or []:
            key = p.get("property_key") or p.get("key")
            if key and not key.startswith(CATALOG_INTERNAL_PREFIX):
                current[key] = p.get("property_value", p.get("value"))
        merged: dict[str, str] = {}
        for key, value in current.items():
            # 접두사가 비어 있으면(미지정 어댑터) 소유 범위를 알 수 없으므로 기존 키를 모두 보존.
            if not prefix or not key.startswith(prefix):
                merged[key] = value
        for p in desired:
            merged[p["key"]] = p["value"]
        if merged == current:
            logger.debug("데이터셋 properties 변경 없음 — 갱신 생략: dataset_id=%s", dataset_id)
            return
        logger.debug("데이터셋 properties 갱신: dataset_id=%s keys=%d", dataset_id, len(merged))
        self.client.update_dataset_properties(
            dataset_id, [{"key": k, "value": v} for k, v in merged.items()],
        )

    # ------------------------------------------------------------------
    # FK lineage (실행 끝에 일괄 등록)
    # ------------------------------------------------------------------

    def _queue_fk_lineage(self, dataset_id: int, qualified_name: str, entries: list[dict]) -> None:
        """테이블의 outgoing FK 를 등록 대기열에 넣는다. FK 가 없어도(빈 목록) 넣어 이전 lineage 를 지운다."""
        self._pending_fk.append((dataset_id, qualified_name, entries))

    def _flush_fk_lineage(self) -> None:
        """대기 중인 FK lineage 를 등록한다 — 이번 실행의 데이터셋이 모두 생성된 뒤 호출."""
        pending, self._pending_fk = self._pending_fk, []
        logger.debug("FK lineage 일괄 등록: datasource=%s tables=%d", self.datasource_name, len(pending))
        for dataset_id, qualified_name, entries in pending:
            try:
                self.client.replace_fk_lineage(dataset_id, entries)
            except Exception as e:
                logger.warning("Failed to register FK lineage for %s: %s", qualified_name, e)

    # ------------------------------------------------------------------
    # 원본 삭제 반영
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # 수집 범위(테이블 단위) — sync.jobs.scope
    # ------------------------------------------------------------------

    def _scope_split(self, qualified_name: str) -> tuple[str | None, str]:
        """qualified_name → (범위 컨테이너, 컨테이너 안 상대 이름). 기본: 마지막 점 앞이 컨테이너."""
        container, _, table = qualified_name.rpartition(".")
        return (container or None), table

    def _skip_manual_mapped(self, result: SyncResult, qualified_name: str, exc: Exception) -> bool:
        """테이블 처리 예외가 "수동 데이터셋에 원천 매핑된 테이블"(카탈로그 409 ``MANUAL_MAPPED``)이면 건너뜀으로 센다.

        어댑터의 테이블 루프 ``except`` 맨 앞에서 부른다 — True 면 실패로 세지 말고 다음 테이블로 넘어간다.
        """
        from sync.core.catalog_client import ManualMappedSkipError
        if not isinstance(exc, ManualMappedSkipError):
            return False
        result.skipped += 1
        logger.info("수동 데이터셋에 매핑된 테이블이라 건너뜀: %s (%s)", qualified_name, exc)
        return True

    def _in_scope(self, qualified_name: str) -> bool:
        """이 테이블을 이번 범위에서 수집하는지(범위 규칙이 없으면 항상 True)."""
        rules = self.scope_rules
        if rules is None:
            return True
        container, rel = self._scope_split(qualified_name)
        return rules.allows(container, rel)

    def _mark_seen(self, qualified_name: str) -> None:
        """원본에 존재하는 테이블로 기록(동기화 성공 여부와 무관)."""
        self._seen_urns.add(self._generate_urn(qualified_name))

    def _mark_scope_scanned(self, scope: str) -> None:
        """테이블 목록을 끝까지 조회한 범위(테이블의 부모 경로)로 기록."""
        self._scanned_scopes.add(scope)

    def _mark_removed_datasets(self, result: SyncResult) -> None:
        """이번 실행에서 스캔한 범위 안에서 원본에 더 이상 없는 데이터셋을 removed 로 표시.

        backend 내장 sync(``app.catalog.sync``) 와 같은 규칙이되, 접두사 비교 대신 URN 의
        테이블 부모 경로가 스캔 범위와 **정확히** 일치할 때만 대상으로 삼는다 — 예컨대
        ``a`` DB 를 스캔했을 때 ``a.b`` DB(점 포함 이름)의 ``a.b.t`` 를 오인하지 않는다.
        동일 datasource 의 데이터셋만 조회하며, 목록 조회가 실패한 범위는 건드리지 않는다.
        """
        if not self.catalog_datasource_key or not self._scanned_scopes:
            logger.debug("삭제 반영 생략 — 스캔 범위 없음: datasource=%s", self.datasource_name)
            return
        try:
            candidates = self._list_catalog_datasets()
        except Exception as e:
            logger.warning("삭제 반영을 위한 데이터셋 목록 조회 실패 (%s): %s",
                           self.datasource_name, e)
            result.errors.append(f"삭제 반영 생략 — 데이터셋 목록 조회 실패: {e}")
            return

        for ds in candidates:
            urn = ds.get("urn") or ""
            if ds.get("status") == "removed" or urn in self._seen_urns:
                continue
            parsed = urn_mod.try_parse(urn)
            if parsed is None or parsed.kind != urn_mod.DATASET or parsed.catalog_key != self.catalog_urn_key:
                continue
            if len(parsed.segments) < 2:
                continue
            path = parsed.name
            parent = ".".join(parsed.segments[:-1])
            if parent not in self._scanned_scopes:
                continue
            # 고르지 않은 테이블·제외 패턴에 걸린 테이블은 원본에 있어도 조회하지 않았으므로 건드리지 않는다
            if not self._in_scope(path):
                continue
            try:
                self.client.update_dataset(ds["id"], {"status": "removed"})
                result.removed += 1
                logger.info("원본에서 삭제됨 → removed 표시: %s", urn)
            except Exception as e:
                logger.warning("removed 표시 실패 %s: %s", urn, e)
                result.errors.append(f"{urn}: removed 표시 실패: {e}")
        logger.debug("삭제 반영 완료: datasource=%s candidates=%d removed=%d",
                     self.datasource_name, len(candidates), result.removed)

    # 데이터셋 목록 페이지 크기(backend ``le=100``)와 페이지 순회 안전 상한.
    _LIST_PAGE_SIZE = 100
    _LIST_EXTRA_PAGES = 5
    _LIST_MAX_PAGES = 10_000

    def _list_catalog_datasets(self) -> list[dict]:
        """이 datasource 의 카탈로그 데이터셋 전체(페이지 순회, id/urn 기준 중복 제거).

        backend 목록은 ``updated_at DESC`` 로만 정렬(tie-breaker 없음, MariaDB 는 초 단위)되어
        OFFSET 페이지 경계에서 같은 행이 두 번 나오거나 어떤 행이 누락될 수 있다. 그래서
        ① id(없으면 urn) 로 중복을 제거하고, ② ``total`` 개수에 도달했다고 멈추지 않고
        빈/짧은 페이지가 나올 때까지(안전 상한까지) 순회한다 — 중복 때문에 실제 고유 개수가
        ``total`` 보다 적은 채로 멈추는 일을 막는다.

        한계: 정렬 자체가 불안정하므로 클라이언트만으로 누락을 완전히 없앨 수는 없다.
        누락된 데이터셋은 이번 실행에서 removed 판정 대상에서 빠질 뿐(거짓 음성)이고,
        잘못 removed 로 표시되지는 않는다 — 다음 실행에서 다시 판정된다.
        """
        items: list[dict] = []
        seen: set = set()
        page = 1
        max_pages = self._LIST_MAX_PAGES
        while page <= max_pages:
            res = self.client.list_datasets(
                datasource=self.catalog_datasource_key, page=page,
                page_size=self._LIST_PAGE_SIZE,
            )
            batch = res.get("items") or []
            for ds in batch:
                key = ds.get("id") if ds.get("id") is not None else ds.get("urn")
                if key is None or key in seen:
                    continue
                seen.add(key)
                items.append(ds)
            if len(batch) < self._LIST_PAGE_SIZE:
                break
            total = res.get("total")
            if isinstance(total, int) and total >= 0:
                # total 기준 예상 페이지 수 + 여유분으로 상한을 좁힌다(무한 순회 방지).
                expected = -(-total // self._LIST_PAGE_SIZE)
                max_pages = min(self._LIST_MAX_PAGES, expected + self._LIST_EXTRA_PAGES)
            page += 1
        else:
            # while-else: break 없이 상한까지 돈 경우에만 실행된다.
            logger.warning("데이터셋 목록 페이지 순회 상한(%d) 도달 (%s)",
                           max_pages, self.datasource_name)
        return items
