"""사용자 포털(데이터 허브) 검색 응답 스키마 — 목업 01 "데이터 목록"의 카드 · 검색 조건 · 탭 건수(TODO-UI-003)."""

from datetime import datetime

from pydantic import BaseModel, Field


class HubCategoryRef(BaseModel):
    """카드에 보일 분류 — 분류 체계 이름과 최상위부터 이 분류까지의 경로(이름 · id)."""
    id: int
    taxonomy_id: int
    taxonomy: str
    path: list[str]
    path_ids: list[int]


class HubDatasetItem(BaseModel):
    """데이터셋 카드 한 장."""
    id: int
    name: str
    display_name: str | None = None
    summary: str | None = None
    description: str | None = None
    datasource_name: str
    datasource_type: str
    catalog_name: str | None = None
    # 테이블 · 뷰 · 파일 형식(CSV · Parquet …) 중 대표 하나 — 형식 배지
    format: str | None = None
    # 분류 체계의 분류 이름(분류 체계 정렬 순, 앞 몇 개)
    categories: list[str] = Field(default_factory=list)
    # 같은 분류를 경로와 함께(카드에서 "체계 › 상위 › 하위" 로 보이고 누르면 그 분류로 거른다)
    category_refs: list[HubCategoryRef] = Field(default_factory=list)
    # 소유 부서 — 데이터 소스의 시스템이 속한 조직
    org_name: str | None = None
    tags: list[str] = Field(default_factory=list)
    view_count: int = 0
    # 이용 신청 건수(취소 제외)
    request_count: int = 0
    rating_avg: float | None = None
    rating_count: int = 0
    # AI-Ready 최소 요건 충족
    ai_ready: bool = False
    schema_field_count: int = 0
    updated_at: datetime
    # 정확도순일 때의 점수(검색어가 있을 때만)
    score: float | None = None


class HubAssetItem(BaseModel):
    """데이터셋이 아닌 자산(API · AI 모델 · AI Agent · MCP 서버) 카드 한 장."""
    kind: str                       # api · mlflow · oci · agent · mcp
    id: int
    name: str
    display_name: str | None = None
    description: str | None = None
    # REST · GraphQL(API), 프레임워크 · 작업(모델 · 에이전트)
    format: str | None = None
    category: str | None = None
    org_name: str | None = None     # 제공 · 소유 부서(자산에 적힌 부서 이름 그대로)
    owner: str | None = None
    status: str
    tags: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class HubSection(BaseModel):
    total: int = 0
    items: list = Field(default_factory=list)


class HubSearchResponse(BaseModel):
    query: str
    tab: str
    sort: str
    page: int
    page_size: int
    # 탭별 건수 — 메뉴 권한으로 막힌 종류는 0
    counts: dict[str, int]
    datasets: HubSection
    apis: HubSection
    models: HubSection
    agents: HubSection
    # 의미 검색에 쓴 임베딩 제공자(없으면 키워드 검색만)
    provider: str | None = None


class FacetValue(BaseModel):
    value: str
    label: str
    count: int = 0


class FacetCategory(BaseModel):
    id: int
    name: str
    parent_id: int | None = None
    # 이 분류와 하위 분류에 든 데이터셋 수(겹치면 한 번)
    count: int = 0
    description: str | None = None


class FacetTaxonomy(BaseModel):
    id: int
    name: str
    categories: list[FacetCategory]


class FacetOrg(BaseModel):
    id: int
    name: str
    parent_id: int | None = None


class HubFacets(BaseModel):
    """검색 조건 선택지 — 값마다 데이터셋(형식은 API 포함) 건수."""
    taxonomies: list[FacetTaxonomy]
    platforms: list[FacetValue]
    formats: list[FacetValue]
    orgs: list[FacetOrg]
    # 분류가 하나도 없는 데이터셋 수 · 데이터셋 전체 수(분류별 둘러보기의 "미분류")
    uncategorized: int = 0
    dataset_total: int = 0


# ---------------------------------------------------------------------------
# AI 모델·에이전트 목록(TODO-UI-006)
# ---------------------------------------------------------------------------

class HubAiCard(BaseModel):
    """MLflow · OCI 모델 · AI Agent · MCP 서버 카드 한 장 — 종류에 없는 칸은 None/0."""
    kind: str                               # mlflow · oci · agent · mcp
    id: int
    name: str
    display_name: str | None = None
    description: str | None = None
    owner: str | None = None
    department: str | None = None           # Agent · MCP 는 적힌 부서, 모델은 소유자의 사용자 부서
    category: str | None = None             # Agent · MCP category, OCI task
    status: str
    stage: str | None = None                # MLflow 최신 버전 단계(NONE · STAGING · PRODUCTION · ARCHIVED)
    framework: str | None = None
    license: str | None = None
    latest_version: str | None = None
    versions: int = 0
    downloads: int = 0
    tools: int = 0
    resources: int = 0
    data_access: int = 0                    # Agent 데이터 접근 범위 수
    risk_tier: str | None = None
    autonomy_level: str | None = None
    transports: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class HubAiFacetValue(BaseModel):
    value: str
    count: int


class HubAiSearchResponse(BaseModel):
    tab: str
    sort: str
    page: int
    page_size: int
    kinds: list[str] = Field(default_factory=list, description="메뉴 권한으로 열린 종류")
    counts: dict[str, int] = Field(default_factory=dict, description="종류별 건수(검색어 · 필터 적용)")
    total: int = 0
    items: list[HubAiCard] = Field(default_factory=list)
    facets: dict[str, list[HubAiFacetValue]] = Field(default_factory=dict,
                                                     description="필터별 값과 건수 — 이 탭에 뜻 있는 필터만")


# ---------------------------------------------------------------------------- 마이페이지(TODO-UI-008)

class FavoriteItem(BaseModel):
    """관심 데이터 한 건 — 대상 이름 · 설명 · 최근 변경은 읽을 때 대상에서 가져온다."""
    target_type: str
    target_key: str
    name: str
    description: str | None = None
    updated_at: datetime | None = None
    created_at: datetime | None = None


class FavoriteState(BaseModel):
    favorite: bool


class OwnedDatasetItem(BaseModel):
    """내가 소유한 데이터셋 한 줄(목업 14)."""
    id: int
    name: str
    display_name: str | None = None
    datasource_type: str
    updated_at: datetime | None = None
    # 최근 품질 진단 점수(진단 전이면 None) · 실패 규칙 수(품질 경고)
    quality_score: float | None = None
    quality_failed: int = 0
    ai_ready: bool = False
    # 이용 권한(ACTIVE) 보유자 수
    holders: int = 0
    rating_avg: float | None = None
    rating_count: int = 0
    # 처리할 오류 신고 · 개선 요청(접수 · 처리 중)
    open_reports: int = 0
    # 최근 7일 이용 신청
    week_requests: int = 0


class OwnedDatasetPage(BaseModel):
    items: list[OwnedDatasetItem]
    total: int
