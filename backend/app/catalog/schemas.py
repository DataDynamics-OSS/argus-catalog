# SPDX-License-Identifier: Apache-2.0
"""요청/응답 검증을 위한 데이터 카탈로그 스키마.

데이터 소스·조직/시스템·토폴로지·데이터셋·스키마 필드·태그·용어집·소유자·파이프라인·
리니지·분류체계의 Pydantic 모델을 모은다. "true"/"false" 문자열 플래그는 DB 컬럼 형식을 따른다.
"""

from datetime import date, datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.html_sanitize import RichHtml
from app.core.text_list import ListField, encode_list

# ---------------------------------------------------------------------------
# 열거형(Enum)
# ---------------------------------------------------------------------------

class DatasetOrigin(str, Enum):
    """데이터셋·데이터 소스의 환경 구분."""
    PROD = "PROD"
    DEV = "DEV"
    STAGING = "STAGING"


class DatasetStatus(str, Enum):
    """데이터셋 상태 — removed 는 원본에서 사라진 데이터셋(목록·집계에서 기본 제외)."""
    ACTIVE = "active"
    INACTIVE = "inactive"
    DEPRECATED = "deprecated"
    REMOVED = "removed"


class OwnerType(str, Enum):
    """데이터셋 소유자 역할."""
    TECHNICAL_OWNER = "TECHNICAL_OWNER"
    BUSINESS_OWNER = "BUSINESS_OWNER"
    DATA_STEWARD = "DATA_STEWARD"


# ---------------------------------------------------------------------------
# 데이터 소스 스키마
# ---------------------------------------------------------------------------

class DatasourceCreate(BaseModel):
    """데이터 소스 생성 요청 — type 은 소문자·숫자·_- 로 된 유형 키."""
    # 길이는 DDL 과 맞춘다: name VARCHAR(100), datasource_id VARCHAR(36).
    name: str = Field(..., min_length=1, max_length=100)
    type: str = Field(..., min_length=1, max_length=18, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    # 식별자 — 데이터셋 URN 범위(자동 카탈로그 키)가 된다. 만든 뒤 바꿀 수 없다. 비우면 이름에서 만든다(design/urn-design.md 4장).
    datasource_id: str | None = Field(default=None, max_length=36)
    logo_url: str | None = Field(default=None, max_length=500, pattern=r"^(https?://|/)\S*$")
    # 환경 (DEV/STAGING/PROD). 이후 변경 가능(DatasourceUpdate) — 변경 시 소속 데이터셋도 갱신.
    origin: DatasetOrigin = DatasetOrigin.DEV

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("이름을 입력하세요.")
        return v

    @field_validator("datasource_id")
    @classmethod
    def _key_format(cls, v: str | None) -> str | None:
        from app.core.urn import validate_key
        v = (v or "").strip() or None
        return validate_key(v) if v else None

    @field_validator("type")
    @classmethod
    def _not_manual(cls, v: str) -> str:
        # 수동 등록 데이터 소스는 카탈로그가 만든다(TODO-CAT-001) — 사용자가 직접 만들 수 없다.
        if v == "manual":
            raise ValueError("manual 유형은 카탈로그에 데이터셋을 등록할 때 자동으로 만들어집니다.")
        return v


class DatasourceResponse(BaseModel):
    """데이터 소스 응답."""
    id: int
    datasource_id: str
    name: str
    type: str
    logo_url: str | None = None
    origin: str = "DEV"
    system_id: int | None = None
    system_name: str | None = None   # 조회 편의 (조인으로 채움)
    # 이 데이터 소스가 수집하는 데이터셋의 URN 범위 — SYNC 카탈로그의 키(엔진 등 SYNC 카탈로그가 없으면 None).
    # metadata-sync 가 URN 을 만들 때 쓴다(design/urn-design.md).
    catalog_key: str | None = None
    # 역할(CATALOG / DATABASE / ENGINE) — 유형에서 정해진다(datasource_metadata.datasource_role)
    role: str = "DATABASE"
    created_at: datetime

    model_config = {"from_attributes": True}

    @model_validator(mode="after")
    def _fill_role(self) -> "DatasourceResponse":
        from app.catalog.datasource_metadata import datasource_role
        self.role = datasource_role(self.type)
        return self


class DatasourceConfigurationSave(BaseModel):
    """접속 설정 저장 요청 — 빈 비밀값은 "변경 안 함"(datasource_secrets.seal_config)."""
    config: dict


class DatasourceConnectionTest(BaseModel):
    """연결 설정 테스트 요청 — 저장 전 임의 config 도 검증 가능.

    ``datasource_id`` 를 주면 config 의 빈 비밀값(마스킹되어 내려간 비밀번호 등)을
    저장된 값으로 채워 테스트한다.
    """
    type: str
    config: dict
    datasource_id: int | None = None


class DatasourceConnectionTestResult(BaseModel):
    """연결 테스트 결과."""
    ok: bool
    message: str
    latency_ms: int | None = None
    # 서버에서 연결 테스트를 지원하지 않는 유형(실패와 구분해 안내)
    unsupported: bool = False


class DatasourceUpdate(BaseModel):
    """데이터 소스 부분 수정 요청(이름·환경)."""
    name: str | None = Field(None, min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("이름을 입력하세요.")
        return v

    # 환경 변경 가능(승격 등). URN 에는 origin 이 포함되지 않으므로 식별자는 불변이며,
    # 변경 시 소속 데이터셋의 origin 도 함께 갱신된다.
    origin: DatasetOrigin | None = None


class DatasourceSystemAssign(BaseModel):
    """데이터 소스의 소속 시스템 배정/이동/해제. system_id=null 이면 미분류로 해제."""
    system_id: int | None = None


# ---------------------------------------------------------------------------
# Organization / System schemas (조직 → 시스템 → 데이터 소스 계층)
# ---------------------------------------------------------------------------

def _reject_explicit_null(model: BaseModel, fields: tuple[str, ...]) -> None:
    """부분 수정에서 NOT NULL 컬럼에 null 을 명시하면 422 — 예전에는 DB 제약 오류로 떨어졌다."""
    for f in fields:
        if f in model.model_fields_set and getattr(model, f) is None:
            raise ValueError(f"{f} 는 null 일 수 없습니다.")


def _strip_name(v: str | None) -> str | None:
    """이름 앞뒤 공백 제거 — 공백만이면 거부(422)."""
    if v is None:
        return v
    v = v.strip()
    if not v:
        raise ValueError("이름을 입력하세요.")
    return v


class OrganizationCreate(BaseModel):
    """조직 생성 요청 — parent_id 가 없으면 루트 조직."""
    name: str = Field(..., min_length=1, max_length=200)
    parent_id: int | None = None
    description: str | None = None
    sort_order: int = 0

    # 앞뒤 공백 제거, 공백만이면 422 — 예전에는 생성만 검증이 없어 "   " 이름이 201 로 저장됐다
    _name = field_validator("name")(_strip_name)


class OrganizationUpdate(BaseModel):
    """조직 부분 수정 요청 — 보낸 필드만 반영(name·sort_order 는 null 불가)."""
    name: str | None = Field(None, min_length=1, max_length=200)
    parent_id: int | None = None        # 이동 (순환 검증)
    description: str | None = None
    sort_order: int | None = None

    _name = field_validator("name")(_strip_name)

    @model_validator(mode="after")
    def _not_null(self):
        _reject_explicit_null(self, ("name", "sort_order"))
        return self


class OrganizationResponse(BaseModel):
    id: int
    code: str | None = None
    name: str
    parent_id: int | None = None
    description: str | None = None
    sort_order: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# 시스템 상태 — 화면(features/topology/system-status.ts)과 같은 세 값만 받는다(TODO-103)
SystemStatus = Literal["ACTIVE", "INACTIVE", "DEPRECATED"]


class SystemCreate(BaseModel):
    """시스템 생성 요청."""
    name: str = Field(..., min_length=1, max_length=200)
    org_id: int | None = None          # None = 미분류(조직 미배정)
    summary: str | None = Field(None, max_length=200)
    description: str | None = None
    owner: str | None = None
    status: SystemStatus = "ACTIVE"
    sort_order: int = 0

    _name = field_validator("name")(_strip_name)


class SystemUpdate(BaseModel):
    """시스템 부분 수정 요청 — 보낸 필드만 반영(name·status·sort_order 는 null 불가)."""
    name: str | None = Field(None, min_length=1, max_length=200)
    org_id: int | None = None           # 조직 이동
    summary: str | None = Field(None, max_length=200)
    description: str | None = None
    owner: str | None = None
    status: SystemStatus | None = None
    sort_order: int | None = None

    _name = field_validator("name")(_strip_name)

    @model_validator(mode="after")
    def _not_null(self):
        _reject_explicit_null(self, ("name", "status", "sort_order"))
        return self


class SystemResponse(BaseModel):
    id: int
    code: str | None = None
    name: str
    org_id: int | None = None
    summary: str | None = None
    description: str | None = None
    owner: str | None = None
    status: str = "ACTIVE"
    sort_order: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Topology (사이드바 트리)
# ---------------------------------------------------------------------------

class TopologyDatasource(BaseModel):
    id: int
    name: str
    type: str
    origin: str = "DEV"
    dataset_count: int = 0


class TopologySystem(BaseModel):
    id: int
    name: str
    status: str = "ACTIVE"
    owner: str | None = None
    org_id: int | None = None
    summary: str | None = None
    description: str | None = None
    datasources: list[TopologyDatasource] = Field(default_factory=list)


class TopologyOrganization(BaseModel):
    id: int
    name: str
    parent_id: int | None = None
    description: str | None = None
    children: list["TopologyOrganization"] = Field(default_factory=list)
    systems: list[TopologySystem] = Field(default_factory=list)


class TopologyUnassigned(BaseModel):
    datasources: list[TopologyDatasource] = Field(default_factory=list)   # 시스템 미배정 데이터 소스
    systems: list[TopologySystem] = Field(default_factory=list)       # 조직 미배정 시스템


class TopologyResponse(BaseModel):
    """사이드바 토폴로지 — 조직 트리와 미분류 버킷."""
    organizations: list[TopologyOrganization] = Field(default_factory=list)
    unassigned: TopologyUnassigned = Field(default_factory=TopologyUnassigned)


# ---------------------------------------------------------------------------
# Catalog (카탈로그 엔티티 — design/catalog-entity-design.md)
# ---------------------------------------------------------------------------

CatalogConnectionRole = Literal["SYNC", "QUERY"]


class CatalogConnectionResponse(BaseModel):
    """카탈로그에 연결된 데이터 소스 하나."""
    datasource_id: int
    datasource_key: str            # 데이터 소스의 문자열 식별자(datasource_id 컬럼)
    datasource_name: str
    datasource_type: str
    role: CatalogConnectionRole
    remote_name: str | None = None


class CatalogCreate(BaseModel):
    """카탈로그 수동 생성 — 엔진을 통해서만 닿는 카탈로그 등(데이터 소스 자동 생성분이 아닌 것)."""
    name: str = Field(..., min_length=1, max_length=200)
    kind: str | None = Field(default=None, max_length=100)
    source_type: Literal["EXTERNAL", "ARGUS"] = "EXTERNAL"
    # 카탈로그 키 — 데이터셋 URN 범위. 만든 뒤 바꿀 수 없다. 비우면 이름에서 만든다(design/urn-design.md 4장).
    catalog_key: str | None = Field(default=None, max_length=36)

    @field_validator("catalog_key")
    @classmethod
    def _key_format(cls, v: str | None) -> str | None:
        from app.core.urn import validate_key
        v = (v or "").strip() or None
        return validate_key(v) if v else None
    summary: str | None = Field(default=None, max_length=200)
    description: str | None = None
    owner: str | None = Field(default=None, max_length=200)
    # 직접 등록(ARGUS) 카탈로그의 소속 시스템 — 수동 데이터셋의 소관기관(시스템의 조직, DEF-CAT-001)
    system_id: int | None = None


class CatalogUpdate(BaseModel):
    """카탈로그 큐레이션 필드 수정 (sync 가 덮어쓰지 않는 값만)."""
    name: str | None = Field(default=None, min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=200)
    description: str | None = None
    owner: str | None = Field(default=None, max_length=200)
    # 직접 등록(ARGUS) 카탈로그의 소속 시스템. 보낸 경우에만 바꾼다 — null 이면 해제 (DEF-CAT-001)
    system_id: int | None = None


class CatalogConnectionCreate(BaseModel):
    """카탈로그에 데이터 소스 연결."""
    datasource_id: int
    role: CatalogConnectionRole = "QUERY"
    remote_name: str | None = Field(default=None, max_length=255)


class EngineCatalogEntry(BaseModel):
    """엔진(예: Trino)이 노출하는 카탈로그 하나와 연결 후보."""
    remote_name: str                       # 엔진 쪽 카탈로그 이름
    connector: str | None = None           # 커넥터 종류 (hive / iceberg / postgresql …)
    connected_catalog_id: int | None = None  # 이미 연결된 Argus 카탈로그
    suggested_catalog_ids: list[int] = Field(default_factory=list)  # 종류가 맞는 Argus 카탈로그


class EngineCatalogsResponse(BaseModel):
    """엔진 카탈로그 탐색 결과. supported=False 면 이 유형은 자동 탐색을 지원하지 않는다."""
    supported: bool = True
    message: str | None = None
    catalogs: list[EngineCatalogEntry] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 데이터 소스 수집 — 범위·실행 (design/datasource-sync-scope-design.md)
# ---------------------------------------------------------------------------

def _clean_path(v: list[str]) -> list[str]:
    out = [p.strip() for p in v]
    if any(not p or len(p) > 255 for p in out):
        raise ValueError("경로의 각 부분은 1~255자여야 합니다.")
    return out


class SyncScopeItem(BaseModel):
    """수집 대상 컨테이너 하나 — 경로(예: ``["sales", "emea"]``).

    ``tables`` 가 없으면 컨테이너 전체(앞으로 생기는 테이블 포함), 있으면 그 테이블만(컨테이너 안 상대 이름 —
    Trino 는 ``schema.table``).
    """
    path: list[str] = Field(min_length=1, max_length=10)
    tables: list[str] | None = Field(default=None, max_length=1000)

    @field_validator("path")
    @classmethod
    def _clean(cls, v: list[str]) -> list[str]:
        return _clean_path(v)

    @field_validator("tables")
    @classmethod
    def _clean_tables(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        out: list[str] = []
        for t in v:
            t = t.strip()
            if not t or len(t) > 511:
                raise ValueError("테이블 이름은 1~511자여야 합니다.")
            if t not in out:
                out.append(t)
        return out or None


class SyncScopeExclude(BaseModel):
    """제외 패턴(glob, 대소문자 무시) — 테이블 이름(또는 컨테이너 안 상대 이름)과 맞으면 수집하지 않는다.
    ``path`` 를 주면 그 컨테이너에서만, 없으면 모든 컨테이너에서."""
    path: list[str] | None = Field(default=None, min_length=1, max_length=10)
    table_pattern: str = Field(min_length=1, max_length=255)

    @field_validator("path")
    @classmethod
    def _clean(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _clean_path(v)

    @field_validator("table_pattern")
    @classmethod
    def _clean_pattern(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("제외 패턴이 비어 있습니다.")
        return v


class SyncScope(BaseModel):
    """수집 범위. ``include_all`` 이면 전체, 아니면 ``include`` 의 컨테이너(또는 일부 테이블)만.
    ``exclude`` 패턴은 어느 쪽이든 다시 뺀다."""
    include_all: bool = False
    include: list[SyncScopeItem] = Field(default_factory=list, max_length=500)
    exclude: list[SyncScopeExclude] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _non_empty(self):
        if not self.include_all and not self.include:
            raise ValueError("전체를 선택하거나 수집할 대상을 하나 이상 지정하세요.")
        if self.include_all:
            self.include = []
        return self


class SyncSettingsUpdate(BaseModel):
    """수집 범위 저장. ``scope`` 가 None 이면 범위를 지운다(이후 수집 차단).

    ``remove_outside`` 가 true 면 새 범위 밖에 남은 수집 데이터셋을 제거(removed)로 표시한다(기본은 그대로 둠).
    """
    scope: SyncScope | None = None
    remove_outside: bool = False


# 예약 주기(분) — 15분 ~ 7일
SYNC_SCHEDULE_MIN_MINUTES = 15
SYNC_SCHEDULE_MAX_MINUTES = 7 * 24 * 60


class SyncScheduleUpdate(BaseModel):
    """예약 수집 설정. 켜려면 주기가 필요하고, 저장된 수집 범위로 돈다."""
    enabled: bool
    interval_minutes: int | None = Field(None, ge=SYNC_SCHEDULE_MIN_MINUTES, le=SYNC_SCHEDULE_MAX_MINUTES)

    @model_validator(mode="after")
    def _interval_when_enabled(self):
        if self.enabled and self.interval_minutes is None:
            raise ValueError("예약을 켜려면 주기(interval_minutes)를 지정하세요.")
        return self


class SyncScopePreviewRequest(BaseModel):
    scope: SyncScope | None = None


class SyncScopePreview(BaseModel):
    """범위를 저장하기 전 영향 — 새 범위 밖에 남는 수집 데이터셋 수와 예시."""
    outside_count: int
    outside_containers: list[str] = []
    in_scope_count: int = 0


class SyncBrowseItem(BaseModel):
    name: str
    path: list[str]
    system: bool = False
    expandable: bool = False
    # container: 범위로 고를 수 있는 컨테이너, group: 펼치기만 하는 중간 계층(Trino 스키마), table: 테이블
    kind: Literal["container", "group", "table"] = "container"
    # table 일 때 — 범위에 넣을 컨테이너 경로와 컨테이너 안 상대 이름
    container: list[str] | None = None
    table: str | None = None
    # 이 컨테이너에서 이미 수집된(활성) 데이터셋 수 / 원본에서 사라져 제거로 표시된 수
    collected: int = 0
    removed: int = 0


class SyncBrowseResponse(BaseModel):
    path: list[str]
    items: list[SyncBrowseItem]
    total: int
    next_cursor: int | None = None


class SyncSettingsResponse(BaseModel):
    datasource_id: int
    scope: SyncScope | None = None
    # BUILTIN(백엔드 내장 sync) / METADATA_SYNC / None(이 유형은 아직 수집 미지원)
    executor: str | None = None
    container_label: str = "대상"
    supports_containers: bool = True
    # 범위 · 예약 가운데 마지막 변경(예전 응답과 같음)
    updated_by: str | None = None
    updated_at: datetime | None = None
    # 범위 · 예약을 따로 바꾼 사용자 · 시각(TODO-031). 도입 전 행은 범위 쪽을 updated_by/at 으로 채운다(예약 쪽은 None)
    scope_updated_by: str | None = None
    scope_updated_at: datetime | None = None
    schedule_updated_by: str | None = None
    schedule_updated_at: datetime | None = None
    # 저장하면서 제거로 표시한 범위 밖 데이터셋 수(저장 응답에서만)
    removed_outside: int | None = None
    # 탐색 시 하위 단계를 펼칠 수 있는 유형(Iceberg 중첩 네임스페이스)
    nested_containers: bool = False
    # 쿼리 엔진(ENGINE)인데 카탈로그에 '수집'(SYNC)으로 연결되지 않음 — 수집하면 409 이므로 화면이 미리 막는다(DEF-068)
    sync_catalog_missing: bool = False
    # 예약 수집 — 다음 예정 시각은 마지막 실행(수동 포함) 접수 시각 + 주기
    schedule_enabled: bool = False
    schedule_interval_minutes: int | None = None
    next_scheduled_at: datetime | None = None


class SyncRunStart(BaseModel):
    """수집 시작. ``scope`` 를 주면 이번 한 번만 그 범위로(저장된 범위는 그대로)."""
    scope: SyncScope | None = None


class SyncRunItemResponse(BaseModel):
    id: int
    level: str
    target: str | None = None
    message: str
    occurred_at: datetime | None = None

    model_config = {"from_attributes": True}


class SyncRunResponse(BaseModel):
    id: int
    datasource_id: int
    # 데이터 소스의 외부 식별자(문자열 ``datasource_id``) — 데이터셋 목록 필터(``?datasource=``) 링크용(TODO-074)
    datasource_key: str | None = None
    datasource_name: str | None = None
    datasource_type: str | None = None
    trigger_type: str
    # "이번 한 번만" — 저장 범위가 아닌 요청 범위로 돈 수동 실행(TODO-031)
    scope_override: bool = False
    executor: str
    scope: SyncScope | None = None
    status: str
    phase: str | None = None
    current_target: str | None = None
    progress_done: int = 0
    progress_total: int | None = None
    # 대상 조회(LISTING) 단계 진행 — 컨테이너 단위(TODO-031). 모르면 None
    listing_done: int | None = None
    listing_total: int | None = None
    created_count: int = 0
    updated_count: int = 0
    removed_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0  # 수동 매핑으로 건너뛴 테이블 수
    items_total: int = 0
    error_message: str | None = None
    requested_by: str | None = None
    cancel_requested_by: str | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    heartbeat_at: datetime | None = None
    # 실행 중인데 마지막 보고 후 지난 초(응답 없음 표시용). 끝났으면 None
    silent_seconds: int | None = None


class SyncRunReportItem(BaseModel):
    level: Literal["ERROR", "WARNING"] = "ERROR"
    target: str | None = Field(default=None, max_length=500)
    message: str = Field(max_length=4000)


class SyncRunReport(BaseModel):
    """metadata-sync → 백엔드 진행·결과 보고(``PATCH /internal/sync-runs/{id}``)."""
    status: Literal["QUEUED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"]
    phase: str | None = Field(default=None, max_length=20)
    current_target: str | None = None
    progress_done: int = Field(default=0, ge=0)
    progress_total: int | None = Field(default=None, ge=0)
    # 대상 조회(LISTING) 진행(TODO-031) — 예전 metadata-sync 는 보내지 않는다(None 이면 그대로 둔다)
    listing_done: int | None = Field(default=None, ge=0)
    listing_total: int | None = Field(default=None, ge=0)
    created: int = Field(default=0, ge=0)
    updated: int = Field(default=0, ge=0)
    skipped: int = Field(default=0, ge=0)  # 수동 데이터셋에 원천 매핑돼 건너뛴 테이블 수(TODO-CAT-001)
    failed: int = Field(default=0, ge=0)
    removed: int = Field(default=0, ge=0)
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    items: list[SyncRunReportItem] | None = Field(default=None, max_length=1000)
    items_total: int | None = Field(default=None, ge=0)


class SyncRunSummary(BaseModel):
    """대시보드 카드 — 지금 실행 중·대기와 최근 24시간 실패."""
    active: int
    failed_24h: int
    succeeded_24h: int


class SyncServiceStatus(BaseModel):
    """metadata-sync 작업 서비스 상태(관리 화면 상단)."""
    reachable: bool
    workers: int | None = None
    running: int | None = None
    queued: int | None = None
    version: str | None = None
    message: str | None = None


class CatalogResponse(BaseModel):
    """카탈로그 응답 — 연결된 데이터 소스와 활성 데이터셋 수 포함."""
    id: int
    catalog_key: str
    name: str
    kind: str | None = None
    source_type: Literal["EXTERNAL", "ARGUS"] = "EXTERNAL"
    auto_created: bool = False
    summary: str | None = None
    description: str | None = None
    owner: str | None = None
    status: str = "active"
    dataset_count: int = 0
    connections: list[CatalogConnectionResponse] = Field(default_factory=list)
    # 소속 시스템 · 조직 — 수집(SYNC) 데이터 소스가 배정된 시스템. 직접 등록 카탈로그는 수동 등록 데이터 소스의 것 (DEF-CAT-001)
    system_id: int | None = None
    system_name: str | None = None
    org_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# 수동 데이터셋 원천 매핑 (TODO-CAT-001, design/catalog-registration-design.md 5장)
# ---------------------------------------------------------------------------

SourceCheckStatus = Literal["MATCH", "DIFF", "NOT_FOUND", "UNREACHABLE", "UNSUPPORTED"]


class DatasetSourceMapRequest(BaseModel):
    """매핑 확인 · 저장 요청 — 실제 데이터 소스와 원천 경로(db.table)."""
    datasource_id: int
    remote_path: str = Field(..., min_length=1, max_length=500)
    # 원천 확인(존재 · 스키마 비교)을 건너뛴다 — 접속할 수 없는 걸 알 때
    skip_check: bool = False

    @field_validator("remote_path")
    @classmethod
    def _strip_path(cls, v: str) -> str:
        v = v.strip().strip(".")
        if not v:
            raise ValueError("원천 경로를 입력하세요.")
        return v


class SchemaColumnDiff(BaseModel):
    """스키마 비교 한 줄."""
    name: str
    change: Literal["ONLY_SOURCE", "ONLY_MANUAL", "TYPE_DIFF"]
    manual_type: str | None = None
    source_type: str | None = None


class SourceCheckResult(BaseModel):
    """원천 확인 결과(② 존재 · ③ 스키마 비교) — 매핑을 막지 않는다."""
    status: SourceCheckStatus
    message: str | None = None
    source_column_count: int | None = None
    diffs: list[SchemaColumnDiff] = Field(default_factory=list)


class SourceMapConflict(BaseModel):
    """① 중복 — 이 경로를 이미 쓰는 데이터셋."""
    kind: Literal["SYNCED_DATASET", "MANUAL_MAPPING"]
    dataset_id: int
    dataset_name: str
    urn: str


class SourceMapPreview(BaseModel):
    """매핑 미리보기(저장 없음). conflict 가 있으면 저장할 수 없다."""
    datasource_id: int
    datasource_name: str
    remote_path: str
    conflict: SourceMapConflict | None = None
    check: SourceCheckResult | None = None


class DatasetSourceMapResponse(BaseModel):
    """저장된 매핑."""
    dataset_id: int
    datasource_id: int
    datasource_key: str
    datasource_name: str
    datasource_type: str
    remote_path: str
    check_status: str | None = None
    check_detail: SourceCheckResult | None = None
    checked_at: datetime | None = None
    created_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class DatasourceSourceMapEntry(BaseModel):
    """데이터 소스에 매핑된 경로(metadata-sync 건너뛰기용)."""
    remote_path: str
    dataset_id: int


# 자기참조(children) forward ref 해소
TopologyOrganization.model_rebuild()


class DatasourceConfigurationResponse(BaseModel):
    """접속 설정 응답 — 비밀값은 마스킹된다."""
    id: int
    datasource_id: int
    config: dict
    # 저장된 비밀값 키 — config 에는 빈 문자열로 마스킹되어 내려간다.
    secret_fields: list[str] = []
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# 스키마 필드 스키마
# ---------------------------------------------------------------------------

class SchemaFieldCreate(BaseModel):
    """스키마 필드 생성 요청 — 플래그는 "true"/"false" 문자열."""
    field_path: str = Field(..., min_length=1, max_length=500)
    display_name: str | None = Field(default=None, max_length=255)
    field_type: str = Field(..., min_length=1, max_length=100)
    native_type: str | None = None
    description: str | None = None
    nullable: str = "true"
    is_primary_key: str = "false"
    is_unique: str = "false"
    is_indexed: str = "false"
    is_partition_key: str = "false"
    is_distribution_key: str = "false"
    ordinal: int = 0
    # 데이터 사전 — 단위·산정기준(체크리스트 C08). 담당자 큐레이션 값이라 요청에 키가 있을 때만 바꾼다
    # (수집 어댑터는 보내지 않음 → 재수집해도 보존, ``service.apply_schema_fields``). null·빈 값을 보내면 지운다.
    unit: str | None = Field(default=None, max_length=50)
    calculation: str | None = Field(default=None, max_length=2000)


class SchemaFieldResponse(BaseModel):
    id: int
    field_path: str
    display_name: str | None = None
    field_type: str
    native_type: str | None = None
    description: str | None = None
    nullable: str
    is_primary_key: str = "false"
    is_unique: str = "false"
    is_indexed: str = "false"
    is_partition_key: str = "false"
    is_distribution_key: str = "false"
    ordinal: int
    unit: str | None = None
    calculation: str | None = None
    # 개인정보 유형(AI PII 감지 제안을 승인하면 채워짐) — AI 어시스턴트 도구가 컬럼의 개인정보 표시에 쓴다(DEF-AST-001)
    pii_type: str | None = None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# 태그 스키마
# ---------------------------------------------------------------------------

_TAG_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"


def _strip_tag_name(v: str | None) -> str | None:
    """앞뒤 공백 제거 — 공백만 있는 이름은 거부한다."""
    if v is None:
        return v
    v = v.strip()
    if not v:
        raise ValueError("이름을 입력하세요.")
    return v


class TagCreate(BaseModel):
    """태그 생성 요청 — 색상은 #rrggbb(소문자로 정규화)."""
    name: str = Field(..., min_length=1, max_length=100)
    description: str | None = None
    # DB 컬럼이 VARCHAR(7) 이고 배지 배경색으로 그대로 쓰이므로 #rrggbb 만 허용한다
    color: str = Field("#3b82f6", pattern=_TAG_COLOR_PATTERN)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        return _strip_tag_name(v)

    @field_validator("color")
    @classmethod
    def _lower_color(cls, v: str) -> str:
        return v.lower()


class TagUpdate(BaseModel):
    """태그 부분 수정 요청."""
    name: str | None = Field(None, min_length=1, max_length=100)
    description: str | None = None
    color: str | None = Field(None, pattern=_TAG_COLOR_PATTERN)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        return _strip_tag_name(v)

    @field_validator("color")
    @classmethod
    def _lower_color(cls, v: str | None) -> str | None:
        return v.lower() if v else v


class TagResponse(BaseModel):
    id: int
    name: str
    description: str | None = None
    color: str
    created_at: datetime
    # 태그 목록(GET /tags)에서만 채운다 — 붙은 데이터셋 수(removed 제외). 다른 응답에서는 None.
    dataset_count: int | None = None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# 용어집 용어 스키마
# ---------------------------------------------------------------------------

GlossaryTermType = Literal["CATEGORY", "TERM"]


def _strip_glossary_name(v: str | None) -> str | None:
    """앞뒤 공백 제거 — 공백만 있는 이름은 빈 값으로 보고 거부한다."""
    if v is None:
        return v
    v = v.strip()
    if not v:
        raise ValueError("이름을 입력하세요.")
    return v


class GlossaryTermCreate(BaseModel):
    """용어집 항목 생성 요청 — term_type 은 CATEGORY(분류) 또는 TERM(용어)."""
    name: str = Field(..., min_length=1, max_length=200)
    description: str | None = None
    parent_id: int | None = None
    term_type: GlossaryTermType = "TERM"

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        return _strip_glossary_name(v)


class GlossaryTermUpdate(BaseModel):
    """용어집 항목 부분 수정 요청."""
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    parent_id: int | None = None
    term_type: GlossaryTermType | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        return _strip_glossary_name(v)


class GlossaryTermResponse(BaseModel):
    id: int
    name: str
    description: str | None = None
    parent_id: int | None = None
    term_type: str = "TERM"
    created_at: datetime
    updated_at: datetime
    # 용어 목록(GET /glossary)에서만 채운다 — 연결된 데이터셋 수(removed 제외). 다른 응답에서는 None.
    dataset_count: int | None = None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# 소유자 스키마
# ---------------------------------------------------------------------------

class OwnerCreate(BaseModel):
    """데이터셋 소유자 추가 요청."""
    owner_name: str = Field(..., min_length=1, max_length=200)
    owner_type: OwnerType = OwnerType.TECHNICAL_OWNER


class OwnerResponse(BaseModel):
    id: int
    dataset_id: int
    owner_name: str
    owner_type: str
    created_at: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# 데이터셋 스키마
# ---------------------------------------------------------------------------

class DatasetPropertyCreate(BaseModel):
    key: str = Field(..., min_length=1, max_length=100)
    value: str


class DatasetPropertyResponse(BaseModel):
    id: int
    property_key: str
    property_value: str

    model_config = {"from_attributes": True}


class DatasetCreate(BaseModel):
    """데이터셋 생성 요청 — 스키마 필드·태그·소유자·속성을 함께 받을 수 있다."""
    name: str = Field(..., min_length=1, max_length=255)
    display_name: str | None = Field(default=None, max_length=255)
    # 소속 — datasource_id · catalog_id 중 정확히 하나(TODO-CAT-001). catalog_id 는 그 카탈로그의 SYNC 데이터 소스에
    # 만들고, 직접 등록한(ARGUS) 카탈로그면 수동 등록 데이터 소스(없으면 생성)에 만든다.
    datasource_id: int | None = None
    catalog_id: int | None = None
    summary: str | None = Field(default=None, max_length=200)
    description: RichHtml | None = None  # 상세 설명 — 리치 텍스트, 저장 전 정화(TODO-027)
    # 생략하면 데이터 소스의 환경(origin)을 따른다(UI 와 동일) — 이전에는 항상 PROD 였다.
    origin: DatasetOrigin | None = None
    qualified_name: str | None = None
    table_type: str | None = None
    storage_format: str | None = None
    # 원본 DDL (예: trino 의 SHOW CREATE TABLE 결과). UI 의 DDL tab 에서 read-only
    # SQL highlight 로 노출.
    ddl: str | None = None
    # datasource-specific 메타 (column-level extra, indexes 등). DatasourceSpecificCard
    # 의 COLUMNS / INDEXES grid 가 이 dict 의 ``columns`` / ``indexes`` 키를 읽는다.
    # 자유 형식이라 dict 그대로 받아 JSON 직렬화해 저장.
    datasource_properties: dict | None = None
    schema_fields: list[SchemaFieldCreate] = Field(default_factory=list)
    tags: list[int] = Field(default_factory=list, description="Tag IDs to attach")
    owners: list[OwnerCreate] = Field(default_factory=list)
    properties: list[DatasetPropertyCreate] = Field(default_factory=list)
    # 수집으로 들어온 데이터셋 표시(metadata-sync 가 true 로 보냄) — 수집 범위 밖 판정·탐색 건수가 이 표시를 본다.
    is_synced: bool | None = None

    @model_validator(mode="after")
    def _one_owner(self) -> "DatasetCreate":
        if (self.datasource_id is None) == (self.catalog_id is None):
            raise ValueError("datasource_id 와 catalog_id 중 하나만 지정하세요.")
        return self


class DatasetUpdate(BaseModel):
    """데이터셋 부분 수정 요청(None 인 필드는 변경하지 않음)."""
    name: str | None = Field(None, min_length=1, max_length=255)
    display_name: str | None = Field(default=None, max_length=255)
    summary: str | None = Field(default=None, max_length=200)
    description: RichHtml | None = None  # 상세 설명 — 리치 텍스트, 저장 전 정화(TODO-027)
    origin: DatasetOrigin | None = None
    qualified_name: str | None = None
    table_type: str | None = None
    storage_format: str | None = None
    ddl: str | None = None
    datasource_properties: dict | None = None
    status: DatasetStatus | None = None
    is_synced: bool | None = None  # 수집으로 들어온 데이터셋 표시(metadata-sync)
    # --- 확장 메타데이터 (편집 가능) ---
    ingestion_frequency: str | None = None
    ingestion_time: str | None = None
    ingestion_day: str | None = None
    ingestion_timezone: str | None = None
    ingestion_cron: str | None = None
    ingestion_mode: str | None = None
    update_type: str | None = None
    freshness_sla: str | None = None
    last_ingested_at: datetime | None = None
    retention_days: int | None = None
    purge_days: int | None = None
    data_category: str | None = None
    data_format: str | None = None
    compression: str | None = None
    encoding: str | None = None
    row_count: int | None = None
    byte_size: int | None = None
    file_count: int | None = None
    sensitivity: str | None = None
    contains_pii: bool | None = None
    pii_fields: ListField = None   # 개인정보 항목 목록(저장은 JSON 배열 문자열, TODO-143)
    compliance_tags: ListField = None   # 규제 태그 목록
    tier: str | None = None
    certification: str | None = None
    steward: str | None = None
    quality_status: str | None = None
    show_quality_score: bool | None = None  # 품질 점수는 자동 연동, 표시 여부만 편집
    note: str | None = None
    # --- AI-Ready (app/catalog/ai_ready.py) — 명시한 null 은 값을 지운다(다른 확장 항목과 같음) ---
    legal_basis: str | None = Field(default=None, max_length=4000)
    publisher: str | None = Field(default=None, max_length=200)
    landing_page: str | None = Field(default=None, max_length=1000)
    contact_email: str | None = Field(default=None, max_length=255)
    data_language: str | None = Field(default=None, max_length=50)
    persistent_id: str | None = Field(default=None, max_length=255)
    temporal_start: date | None = None
    temporal_end: date | None = None
    spatial_coverage: str | None = Field(default=None, max_length=255)
    data_version: str | None = Field(default=None, max_length=50)
    version_notes: str | None = Field(default=None, max_length=4000)
    license: str | None = Field(default=None, max_length=30)
    license_url: str | None = Field(default=None, max_length=1000)
    rights: str | None = Field(default=None, max_length=4000)
    allowed_uses: list[str] | None = None
    contains_synthetic: bool | None = None
    contains_machine_annotation: bool | None = None
    data_biases: str | None = Field(default=None, max_length=4000)
    known_limitations: str | None = Field(default=None, max_length=4000)
    missing_data_info: str | None = Field(default=None, max_length=4000)
    missing_value_notation: str | None = Field(default=None, max_length=100)
    privacy_measures: str | None = Field(default=None, max_length=4000)
    social_impact: str | None = Field(default=None, max_length=4000)
    risk_mitigation: str | None = Field(default=None, max_length=4000)

    @field_validator(
        "legal_basis", "publisher", "persistent_id", "spatial_coverage", "data_version", "version_notes",
        "rights", "data_biases", "known_limitations", "missing_data_info", "missing_value_notation",
        "privacy_measures", "social_impact", "risk_mitigation",
    )
    @classmethod
    def _ai_ready_text(cls, v: str | None) -> str | None:
        from app.catalog.ai_ready import norm_text
        return norm_text(v)

    @field_validator("landing_page")
    @classmethod
    def _ai_ready_landing_page(cls, v: str | None) -> str | None:
        from app.catalog.ai_ready import check_url
        return check_url(v, "제공시스템 URL")

    @field_validator("license_url")
    @classmethod
    def _ai_ready_license_url(cls, v: str | None) -> str | None:
        from app.catalog.ai_ready import check_url
        return check_url(v, "라이선스 URL")

    @field_validator("contact_email")
    @classmethod
    def _ai_ready_contact_email(cls, v: str | None) -> str | None:
        from app.catalog.ai_ready import check_email
        return check_email(v)

    @field_validator("data_language")
    @classmethod
    def _ai_ready_language(cls, v: str | None) -> str | None:
        from app.catalog.ai_ready import check_language
        return check_language(v)

    @field_validator("license")
    @classmethod
    def _ai_ready_license(cls, v: str | None) -> str | None:
        from app.catalog.ai_ready import check_license
        return check_license(v)

    @field_validator("allowed_uses")
    @classmethod
    def _ai_ready_allowed_uses(cls, v: list[str] | None) -> list[str] | None:
        from app.catalog.ai_ready import check_allowed_uses
        return check_allowed_uses(v)

    @model_validator(mode="after")
    def _ai_ready_temporal(self):
        if self.temporal_start and self.temporal_end and self.temporal_start > self.temporal_end:
            raise ValueError("시간범위의 시작일이 종료일보다 늦습니다.")
        return self

    @field_validator("compliance_tags")
    @classmethod
    def _compliance_len(cls, v: list[str] | None) -> list[str] | None:
        # 저장 컬럼은 String(255) — JSON 배열로 이어 붙인 길이를 미리 본다
        if len(encode_list(v) or "") > 255:
            raise ValueError("규제 태그가 너무 깁니다 — 이어 붙인 길이가 255자를 넘습니다.")
        return v


class DatasetIngestReport(BaseModel):
    """적재 보고(TODO-155) — 적재 작업이 끝나면 부른다. ``ingested_at`` 을 비우면 지금, 시간대가 없으면 UTC."""
    ingested_at: datetime | None = None
    row_count: int | None = Field(default=None, ge=0)


class DatasetIngestResult(BaseModel):
    dataset_id: int
    last_ingested_at: datetime | None = None
    row_count: int | None = None
    # 최종 적재 시각을 바꿨는가 — 이미 더 늦은 시각이 적혀 있으면 False(값은 앞으로만 간다)
    advanced: bool


class DatasetResponse(BaseModel):
    """데이터셋 상세 응답 — 스키마·태그·소유자·용어·속성 포함."""
    id: int
    urn: str
    created_by: str | None = None
    name: str
    display_name: str | None = None
    datasource: DatasourceResponse
    # 소속 카탈로그(TODO-CAT-001). is_manual = 직접 등록한 카탈로그의 수동 데이터셋(수집 대상 아님)
    catalog_id: int | None = None
    catalog_name: str | None = None
    is_manual: bool = False
    source_map: DatasetSourceMapResponse | None = None
    summary: str | None = None
    description: str | None = None
    origin: str
    qualified_name: str | None = None
    table_type: str | None = None
    storage_format: str | None = None
    ddl: str | None = None
    status: str
    is_synced: str = "false"
    # --- 확장 메타데이터 ---
    ingestion_frequency: str | None = None
    ingestion_time: str | None = None
    ingestion_day: str | None = None
    ingestion_timezone: str | None = None
    ingestion_cron: str | None = None
    ingestion_mode: str | None = None
    update_type: str | None = None
    freshness_sla: str | None = None
    last_ingested_at: datetime | None = None
    retention_days: int | None = None
    purge_days: int | None = None
    data_category: str | None = None
    data_format: str | None = None
    compression: str | None = None
    encoding: str | None = None
    row_count: int | None = None
    byte_size: int | None = None
    file_count: int | None = None
    sensitivity: str | None = None
    contains_pii: bool | None = None
    pii_fields: ListField = None   # 개인정보 항목 목록(저장은 JSON 배열 문자열, TODO-143)
    compliance_tags: ListField = None   # 규제 태그 목록
    tier: str | None = None
    certification: str | None = None
    steward: str | None = None
    view_count: int = 0
    query_count: int = 0
    last_accessed_at: datetime | None = None
    quality_score: float | None = None   # 소수 한 자리(TODO-156)
    quality_status: str | None = None
    show_quality_score: bool = False
    note: str | None = None
    # --- AI-Ready — 비어 있으면 화면·내보내기가 설정의 기관 기본값(GET /catalog/ai-ready/defaults)을 쓴다 ---
    legal_basis: str | None = None
    publisher: str | None = None
    landing_page: str | None = None
    contact_email: str | None = None
    data_language: str | None = None
    persistent_id: str | None = None
    temporal_start: date | None = None
    temporal_end: date | None = None
    spatial_coverage: str | None = None
    data_version: str | None = None
    version_notes: str | None = None
    license: str | None = None
    license_url: str | None = None
    rights: str | None = None
    allowed_uses: list[str] | None = None  # null = 정하지 않음, [] = 모두 허용하지 않음
    contains_synthetic: bool | None = None
    contains_machine_annotation: bool | None = None
    data_biases: str | None = None
    known_limitations: str | None = None
    missing_data_info: str | None = None
    missing_value_notation: str | None = None
    privacy_measures: str | None = None
    social_impact: str | None = None
    risk_mitigation: str | None = None
    datasource_properties: dict | None = None
    schema_fields: list[SchemaFieldResponse] = Field(default_factory=list)
    tags: list[TagResponse] = Field(default_factory=list)
    owners: list[OwnerResponse] = Field(default_factory=list)
    glossary_terms: list[GlossaryTermResponse] = Field(default_factory=list)
    properties: list[DatasetPropertyResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class DatasetSummary(BaseModel):
    """목록 화면용 경량 데이터셋 표현."""
    id: int
    urn: str
    name: str
    display_name: str | None = None
    datasource_name: str
    datasource_type: str
    catalog_id: int | None = None
    catalog_name: str | None = None
    # 수동 데이터셋의 원천 매핑 상태 — None(수동 아님), "UNMAPPED", 또는 매핑의 check_status(MATCH/DIFF/…/"UNCHECKED")
    source_map_status: str | None = None
    summary: str | None = None
    description: str | None = None
    origin: str
    status: str
    is_synced: str = "false"
    tag_count: int = 0
    owner_count: int = 0
    schema_field_count: int = 0
    # 생성자(소유자) — 목록 행 ⋮ "삭제" 노출 판단용(삭제는 생성자 또는 관리자만)
    created_by: str | None = None
    created_at: datetime
    updated_at: datetime
    # 카드 보기용(목록 조회에 card=true 일 때만 채운다) — 앞쪽 컬럼 이름
    column_preview: list[str] | None = None


class PaginatedDatasets(BaseModel):
    """데이터셋 목록 페이지 응답."""
    items: list[DatasetSummary]
    total: int
    page: int
    page_size: int


# ---------------------------------------------------------------------------
# 스키마 이력 스키마
# ---------------------------------------------------------------------------

class SchemaChangeEntry(BaseModel):
    """스키마 스냅샷의 필드 변경 1건(before/after 는 필드 속성 dict)."""
    type: str  # ADD, MODIFY, DROP
    field: str
    before: dict | None = None
    after: dict | None = None
    # 이름 변경 후보(TODO-DSET-001) — DROP: {to}, ADD: {from, status(pending/applied/dismissed), curated, terms, by, at …}
    rename_candidate: dict | None = None


class SchemaSnapshotResponse(BaseModel):
    """스키마 변경 이력 스냅샷 응답."""
    id: int
    dataset_id: int
    synced_at: datetime
    field_count: int
    change_summary: str | None = None
    changes: list[SchemaChangeEntry] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class PaginatedSchemaSnapshots(BaseModel):
    items: list[SchemaSnapshotResponse]
    total: int
    page: int
    page_size: int


# ---------------------------------------------------------------------------
# 검색 스키마
# ---------------------------------------------------------------------------

class SearchRequest(BaseModel):
    query: str = ""
    datasource: str | None = None
    origin: str | None = None
    tag: str | None = None
    page: int = 1
    page_size: int = 20


class SearchResult(BaseModel):
    datasets: PaginatedDatasets


# ---------------------------------------------------------------------------
# 대시보드 스키마
# ---------------------------------------------------------------------------

class TagUsageRef(BaseModel):
    """태그를 쓰는 데이터셋 외 항목(OCI 모델·알림 규칙) 요약."""
    id: int
    name: str
    is_active: bool | None = None


class TagUsage(BaseModel):
    """카탈로그 전반의 태그 사용 정보 — 데이터셋·OCI 모델·알림 규칙(TAG 범위)."""
    tag: TagResponse
    datasets: list[DatasetSummary] = Field(default_factory=list)
    total_datasets: int = 0
    oci_models: list[TagUsageRef] = Field(default_factory=list)
    alert_rules: list[TagUsageRef] = Field(default_factory=list)


class CatalogStats(BaseModel):
    """카탈로그 대시보드 통계."""
    total_datasets: int
    total_datasources: int
    total_tags: int
    total_glossary_terms: int
    total_owners: int
    synced_datasets: int
    datasets_by_datasource: list[dict]
    datasets_by_origin: list[dict]
    datasets_by_datasource_type: list[dict]
    schema_fields_by_datasource: list[dict]
    top_tagged_datasets: list[dict]
    daily_datasets_1d: list[dict]
    daily_datasets_7d: list[dict]
    daily_datasets_30d: list[dict]
    recent_datasets: list[DatasetSummary]


# ---------------------------------------------------------------------------
# 데이터 소스 메타데이터 스키마
# ---------------------------------------------------------------------------

class DatasourceDataTypeResponse(BaseModel):
    id: int
    type_name: str
    type_category: str
    description: str | None = None
    ordinal: int

    model_config = {"from_attributes": True}


class DatasourceTableTypeResponse(BaseModel):
    id: int
    type_name: str
    display_name: str
    description: str | None = None
    is_default: str
    ordinal: int

    model_config = {"from_attributes": True}


class DatasourceStorageFormatResponse(BaseModel):
    id: int
    format_name: str
    display_name: str
    description: str | None = None
    is_default: str
    ordinal: int

    model_config = {"from_attributes": True}


class DatasourceFeatureResponse(BaseModel):
    id: int
    feature_key: str
    display_name: str
    description: str | None = None
    value_type: str
    is_required: str
    ordinal: int

    model_config = {"from_attributes": True}


class DatasourceMetadataResponse(BaseModel):
    """데이터 소스 유형별 메타데이터(데이터 타입·테이블 타입·저장 포맷·기능)."""
    datasource: DatasourceResponse
    data_types: list[DatasourceDataTypeResponse] = Field(default_factory=list)
    table_types: list[DatasourceTableTypeResponse] = Field(default_factory=list)
    storage_formats: list[DatasourceStorageFormatResponse] = Field(default_factory=list)
    features: list[DatasourceFeatureResponse] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 데이터 파이프라인 스키마
# 이기종 시스템 간 데이터 흐름(ETL, CDC, 파일 내보내기 등)을 등록/관리하기 위한 스키마
# ---------------------------------------------------------------------------

class PipelineType(str, Enum):
    """파이프라인 유형."""
    ETL = "ETL"                  # 추출-변환-적재 (Extract-Transform-Load)
    FILE_EXPORT = "FILE_EXPORT"  # 파일 내보내기 (Parquet, CSV 등)
    CDC = "CDC"                  # Change Data Capture (실시간 변경 동기화)
    REPLICATION = "REPLICATION"  # 데이터 복제
    API = "API"                  # API 기반 데이터 전송
    MANUAL = "MANUAL"            # 수동 전달


class PipelineStatus(str, Enum):
    """파이프라인 상태."""
    ACTIVE = "ACTIVE"            # 운영 중
    INACTIVE = "INACTIVE"        # 비활성 (일시 중지)
    DEPRECATED = "DEPRECATED"    # 폐기 예정


class PipelineCreate(BaseModel):
    """파이프라인 생성 요청."""
    pipeline_name: str = Field(..., min_length=1, max_length=255)  # 파이프라인 고유 이름
    description: str | None = None                                  # 설명
    pipeline_type: PipelineType = PipelineType.ETL                  # 유형
    schedule: str | None = None                                     # 실행 주기 (cron 표현식)
    owner: str | None = None                                        # 담당자


class PipelineUpdate(BaseModel):
    """파이프라인 수정 요청. 변경할 필드만 포함."""
    pipeline_name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    pipeline_type: PipelineType | None = None
    schedule: str | None = None
    owner: str | None = None
    status: PipelineStatus | None = None


class PipelineResponse(BaseModel):
    """파이프라인 응답."""
    id: int
    pipeline_name: str
    description: str | None = None
    pipeline_type: str
    schedule: str | None = None
    owner: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Cross-Datasource 리니지 스키마
# 이기종 시스템 간 데이터셋 관계 및 컬럼 매핑을 관리하기 위한 스키마.
# 예: PostgreSQL.employees → Impala.emp_fact
# ---------------------------------------------------------------------------

class LineageSource(str, Enum):
    """리니지 출처. 관계가 어떻게 등록되었는지를 나타냄."""
    QUERY_AGGREGATED = "QUERY_AGGREGATED"  # 쿼리 로그 분석으로 자동 수집 (같은 데이터 소스 내)
    PIPELINE = "PIPELINE"                  # 파이프라인 등록을 통해 명시적 연결
    MANUAL = "MANUAL"                      # 사용자가 UI에서 직접 등록
    FK = "FK"                              # RDBMS FOREIGN KEY 제약을 metadata-sync 가 자동 등록


class LineageRelationType(str, Enum):
    """리니지 관계 유형. 데이터가 어떤 방식으로 전달되는지를 나타냄."""
    READ_WRITE = "READ_WRITE"    # 읽기/쓰기 (같은 데이터 소스 내 쿼리 기반)
    ETL = "ETL"                  # ETL 처리
    FILE_EXPORT = "FILE_EXPORT"  # 파일 내보내기를 통한 전달
    CDC = "CDC"                  # 실시간 변경 동기화
    REPLICATION = "REPLICATION"  # 데이터 복제
    DERIVED = "DERIVED"          # 파생 (집계, 변환 등)


class ColumnMappingCreate(BaseModel):
    """컬럼 매핑 생성 요청. 원본↔대상 컬럼 간 매핑 관계를 정의."""
    source_column: str = Field(..., min_length=1, max_length=256)  # 원본 컬럼명
    target_column: str = Field(..., min_length=1, max_length=256)  # 대상 컬럼명
    transform_type: str = "DIRECT"   # 변환 유형: DIRECT, CAST, EXPRESSION, DERIVED
    transform_expr: str | None = None  # 변환 수식 (예: "CAST(emp_id AS BIGINT)")


class ColumnMappingResponse(BaseModel):
    """컬럼 매핑 응답."""
    id: int
    source_column: str
    target_column: str
    transform_type: str
    transform_expr: str | None = None

    model_config = {"from_attributes": True}


class FKColumnPair(BaseModel):
    """FK 의 컬럼 쌍 — local(자식의 컬럼) 이 referenced(부모의 컬럼) 를 가리킨다."""
    local: str = Field(..., min_length=1, max_length=256)
    referenced: str = Field(..., min_length=1, max_length=256)


class FKLineageEntry(BaseModel):
    """metadata-sync 가 보내는 FK lineage 한 건."""
    source_urn: str = Field(..., min_length=1, description="참조 대상(부모) dataset URN")
    columns: list[FKColumnPair] = Field(default_factory=list)
    description: str | None = None


class FKLineageReplaceRequest(BaseModel):
    """target dataset 의 FK lineage 를 통째 교체 — lineage_source=FK 만 영향."""
    entries: list[FKLineageEntry] = Field(default_factory=list)


class DatasetLineageCreate(BaseModel):
    """데이터셋 리니지 생성 요청.

    이기종 시스템 간 데이터셋 관계를 등록한다.
    column_mappings를 함께 제공하면 컬럼 수준 매핑도 동시에 생성.
    컬럼 매핑은 선택사항이며, 나중에 별도로 추가할 수도 있음.
    """
    source_dataset_id: int                                          # 원본 데이터셋 ID
    target_dataset_id: int                                          # 대상 데이터셋 ID
    relation_type: LineageRelationType = LineageRelationType.ETL     # 관계 유형
    lineage_source: LineageSource = LineageSource.MANUAL             # 출처 (수동/파이프라인)
    pipeline_id: int | None = None                                  # 파이프라인 참조 (PIPELINE 출처일 때)
    description: str | None = None                                  # 관계 설명
    created_by: str | None = None                                   # 등록자
    column_mappings: list[ColumnMappingCreate] = Field(default_factory=list)  # 컬럼 매핑 (선택)


class DatasetLineageResponse(BaseModel):
    """데이터셋 리니지 응답.

    원본/대상 데이터셋의 이름과 데이터 소스 정보를 포함하여
    UI에서 이기종 시스템 간 관계를 시각적으로 표현할 수 있도록 한다.
    """
    id: int
    source_dataset_id: int                          # 원본 데이터셋 ID
    target_dataset_id: int                          # 대상 데이터셋 ID
    source_dataset_name: str | None = None          # 원본 데이터셋 이름 (JOIN 조회)
    target_dataset_name: str | None = None          # 대상 데이터셋 이름 (JOIN 조회)
    source_datasource_type: str | None = None         # 원본 데이터 소스 타입 (예: PostgreSQL)
    target_datasource_type: str | None = None         # 대상 데이터 소스 타입 (예: Impala)
    source_datasource_name: str | None = None         # 원본 데이터 소스 인스턴스 이름
    target_datasource_name: str | None = None         # 대상 데이터 소스 인스턴스 이름
    relation_type: str                              # 관계 유형 (ETL, FILE_EXPORT 등)
    lineage_source: str                             # 출처 (MANUAL, PIPELINE, QUERY_AGGREGATED, FK)
    pipeline_id: int | None = None                  # 파이프라인 ID
    pipeline_name: str | None = None                # 파이프라인 이름 (JOIN 조회)
    description: str | None = None                  # 관계 설명
    created_by: str | None = None                   # 등록자
    query_count: int = 0                            # 이 관계를 확인한 쿼리 수
    last_seen_at: datetime | None = None            # 마지막 확인 시각
    created_at: datetime                            # 생성 시각
    column_mappings: list[ColumnMappingResponse] = Field(default_factory=list)  # 컬럼 매핑 목록


# ---------------------------------------------------------------------------
# Taxonomy (분류체계) schemas
# ---------------------------------------------------------------------------

class TaxonomyCreate(BaseModel):
    """분류체계 생성 요청."""
    name: str = Field(..., min_length=1, max_length=200)
    description: str | None = None
    sort_order: int = 0


def _reject_explicit_nulls(model: BaseModel, fields: tuple[str, ...]) -> None:
    """수정 요청에서 생략은 허용하되 명시적 null 은 거부 (DB NOT NULL 컬럼 → 409 대신 422)."""
    for f in fields:
        if f in model.model_fields_set and getattr(model, f) is None:
            raise ValueError(f"{f} 는 비울 수 없습니다.")


class TaxonomyUpdate(BaseModel):
    """분류체계 부분 수정 요청(name·sort_order 는 null 불가)."""
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    sort_order: int | None = None

    @model_validator(mode="after")
    def _no_null_required(self):
        _reject_explicit_nulls(self, ("name", "sort_order"))
        return self


class TaxonomyResponse(BaseModel):
    id: int
    code: str | None = None
    name: str
    description: str | None = None
    sort_order: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class CategoryCreate(BaseModel):
    """분류 생성 요청 — parent_id 가 없으면 분류체계의 루트 분류."""
    taxonomy_id: int
    name: str = Field(..., min_length=1, max_length=200)
    parent_id: int | None = None
    description: str | None = None
    sort_order: int = 0


class CategoryUpdate(BaseModel):
    """분류 부분 수정·이동 요청(name·sort_order 는 null 불가)."""
    name: str | None = Field(None, min_length=1, max_length=200)
    parent_id: int | None = None        # 이동(순환 검증)
    description: str | None = None
    sort_order: int | None = None

    @model_validator(mode="after")
    def _no_null_required(self):
        _reject_explicit_nulls(self, ("name", "sort_order"))
        return self


class CategoryResponse(BaseModel):
    id: int
    taxonomy_id: int
    parent_id: int | None = None
    code: str | None = None
    name: str
    description: str | None = None
    sort_order: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# 분류 트리(트리 뷰)
class TaxonomyTreeCategory(BaseModel):
    id: int
    name: str
    parent_id: int | None = None
    dataset_count: int = 0                              # 서브트리 롤업
    children: list["TaxonomyTreeCategory"] = Field(default_factory=list)


class TaxonomyTreeResponse(BaseModel):
    taxonomy: TaxonomyResponse
    categories: list[TaxonomyTreeCategory] = Field(default_factory=list)
    uncategorized_count: int = 0                        # 이 분류체계 미매핑 데이터셋 수


TaxonomyTreeCategory.model_rebuild()


# 데이터셋의 분류 매핑 표시
class DatasetCategoryRef(BaseModel):
    category_id: int
    category_name: str
    taxonomy_id: int
    taxonomy_name: str
    path: str = ""  # "분류체계 > 상위 > ... > 카테고리" 경로

