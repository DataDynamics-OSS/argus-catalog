# SPDX-License-Identifier: Apache-2.0
"""데이터 카탈로그용 SQLAlchemy ORM 모델.

DataHub 를 본떠 모델링한 핵심 엔티티 유형:
- Organization → System → Datasource: 데이터셋이 속하는 조직·시스템·데이터 소스 계층
- Catalog / CatalogConnection: 데이터셋을 묶는 카탈로그(거버넌스 단위)와 데이터 소스(접속) 연결
- Dataset: 테이블, 뷰, 토픽, 파일
- Tag: 분류용 라벨
- GlossaryTerm: 비즈니스 용어집 용어
- Owner: 데이터셋 소유권 추적
- DatasetLineage / ColumnRelationship: 데이터셋 간 리니지와 사용 기반 컬럼 관계
- Taxonomy / Category: 데이터셋 분류 체계

"true"/"false" 플래그 다수는 Boolean 이 아니라 ``String(5)`` 문자열로 저장한다.
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)

from app.core.database import Base


class Organization(Base):
    """운영 조직/부서 — parent_id 로 트리를 이룬다 (NULL = 루트).

    조직 → 시스템 → 데이터 소스 → 데이터셋 계층의 최상위. 사이드바 데이터 소스 메뉴를
    조직 관점으로 구조화하기 위한 엔티티.
    """

    __tablename__ = "catalog_organizations"
    __table_args__ = (
        UniqueConstraint("parent_id", "name", name="uq_org_sibling_name"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(100), unique=True)            # URL/외부참조용 slug (자동 생성)
    name = Column(String(200), nullable=False)
    parent_id = Column(
        Integer, ForeignKey("catalog_organizations.id", ondelete="RESTRICT"), index=True
    )                                                   # NULL = 루트
    description = Column(Text)
    sort_order = Column(Integer, nullable=False, default=0)   # 형제 정렬
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class System(Base):
    """시스템 — 조직이 특정 이름으로 운영하는 데이터 소스 묶음(앱/서비스 배포).

    예: '고객데이터 플랫폼' 시스템 안에 trino-prod / mysql-oltp / impala-mart 데이터 소스.
    """

    __tablename__ = "catalog_systems"
    __table_args__ = (
        UniqueConstraint("org_id", "name", name="uq_system_per_org"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(100), unique=True)
    name = Column(String(200), nullable=False)
    org_id = Column(
        Integer, ForeignKey("catalog_organizations.id", ondelete="RESTRICT"), index=True
    )                                                   # NULL = 미분류(조직 미배정)
    summary = Column(String(200))                        # 한 줄 요약
    description = Column(Text)                            # 상세 설명
    owner = Column(String(200))                          # 담당자
    status = Column(String(20), nullable=False, default="ACTIVE")  # ACTIVE / INACTIVE / DEPRECATED
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Datasource(Base):
    """데이터 소스 레지스트리 (예: Hive, MySQL, Kafka, S3).

    ``id`` 는 내부 PK, ``datasource_id`` 는 외부에 노출되는 문자열 식별자, ``type`` 은
    유형 키(datasource_metadata.DATASOURCE_METADATA 의 키와 대응)다.
    """

    __tablename__ = "catalog_datasources"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # DDL(VARCHAR(36)) 과 길이를 맞춘다 — "{type}-{ts_hex}{rand_hex}" 형식(schemas.DatasourceCreate 참고).
    datasource_id = Column(String(36), nullable=False, unique=True)
    name = Column(String(200), nullable=False)
    type = Column(String(100), nullable=False)
    logo_url = Column(String(500))
    # 환경 구분 (DEV/STAGING/PROD). 수정 API 로 변경(승격) 가능하며, 변경 시 소속 데이터셋의
    # origin 도 함께 갱신된다(URN 에는 포함되지 않아 식별자는 불변). metadata-sync 어댑터가
    # 이 값을 dataset.origin 으로 그대로 적용한다.
    origin = Column(String(20), nullable=False, default="DEV")
    # 소속 시스템 (NULL = 미분류). 시스템 삭제 시 SET NULL 로 미분류로 떨어진다.
    system_id = Column(
        Integer, ForeignKey("catalog_systems.id", ondelete="SET NULL"), index=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Catalog(Base):
    """카탈로그 — 데이터셋을 묶는 거버넌스 단위(HMS, Iceberg REST, Unity Catalog 의 catalog 등).

    데이터 소스는 "어떻게 접속하는가"(접속 정보), 카탈로그는 "무엇을 관리하는가"다. 둘은
    ``CatalogConnection`` 으로 연결한다. 외부 카탈로그는 미러링만 하며(Argus → 원본 역동기화 없음),
    ``source_metadata`` 는 sync 가 매번 덮어쓰고 ``summary``/``description``/``owner`` 는
    사용자가 큐레이션하는 값이라 sync 가 건드리지 않는다.

    1단계(design/catalog-entity-design.md)에서는 데이터 소스마다 카탈로그를 하나씩 자동으로
    만든다(``auto_created=True``, ``catalog_key`` = 데이터 소스의 ``datasource_id``). 데이터셋 URN 의 범위는
    카탈로그 키다(``urn:argus:dataset:{catalog_key}:{경로}``, design/urn-design.md).
    """

    __tablename__ = "catalog_catalogs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 외부에 노출되는 고정 식별자. 자동 생성 카탈로그는 데이터 소스의 datasource_id 를 그대로 쓴다.
    catalog_key = Column(String(100), nullable=False, unique=True)
    name = Column(String(200), nullable=False)
    # 기술 종류 (hive / iceberg-rest / unity_catalog / postgresql …). 자동 생성은 데이터 소스 type.
    kind = Column(String(100))
    # EXTERNAL = 외부 시스템의 카탈로그를 미러링, ARGUS = 원본 없이 Argus 에서만 관리하는 논리 카탈로그
    source_type = Column(String(20), nullable=False, default="EXTERNAL")
    # 데이터 소스 생성 시 1:1 로 자동 생성된 카탈로그인지 (데이터 소스 삭제·이름 변경을 따라간다)
    auto_created = Column(Boolean, nullable=False, default=False)
    # --- 원본 메타 (sync 소유, 매번 덮어씀) ---
    source_metadata = Column(Text)  # JSON: 원본 소유자·권한·태그·comment 등
    # --- 큐레이션 메타 (사용자 소유, sync 가 덮어쓰지 않음) ---
    summary = Column(String(200))
    description = Column(Text)
    owner = Column(String(200))
    status = Column(String(20), nullable=False, default="active")  # active / removed
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CatalogConnection(Base):
    """카탈로그 ↔ 데이터 소스 연결.

    ``role`` 은 SYNC(이 데이터 소스로 카탈로그의 메타데이터를 수집) 또는 QUERY(이 카탈로그를
    조회하는 엔진 — 쿼리 이력·리니지만 수집). ``remote_name`` 은 데이터 소스 쪽에서 이 카탈로그를
    부르는 이름(Trino 커넥터 카탈로그명 'hive', UC 의 'main' 등)이다.
    """

    __tablename__ = "catalog_catalog_connections"
    __table_args__ = (
        UniqueConstraint("catalog_id", "datasource_id", name="uq_catalog_connection"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    catalog_id = Column(
        Integer, ForeignKey("catalog_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    datasource_id = Column(
        Integer, ForeignKey("catalog_datasources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role = Column(String(20), nullable=False, default="SYNC")  # SYNC / QUERY
    remote_name = Column(String(255))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class DatasourceSyncSetting(Base):
    """데이터 소스의 수집 설정 — 범위·예약 (design/datasource-sync-scope-design.md §6).

    행이 없거나 ``scope_json`` 이 비어 있으면 범위 미지정 → 수집을 막는다(결정 사항 1).
    """

    __tablename__ = "catalog_datasource_sync_settings"

    datasource_id = Column(
        Integer, ForeignKey("catalog_datasources.id", ondelete="CASCADE"), primary_key=True
    )
    scope_json = Column(Text)  # {"include_all": bool, "include": [{"path": [...]}]}
    schedule_enabled = Column(Boolean, nullable=False, default=False)
    schedule_interval_minutes = Column(Integer)
    updated_by = Column(String(200))   # 범위 · 예약 가운데 마지막으로 바꾼 사용자
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    # 범위 · 예약을 따로 바꾼 사용자 · 시각(TODO-031) — 예약을 바꿔도 범위 옆 "(변경자, 시각)" 이 바뀌지 않게.
    # 도입 전 행은 NULL — 화면은 updated_by/at 으로 대신한다
    scope_updated_by = Column(String(200))
    scope_updated_at = Column(DateTime(timezone=True))
    schedule_updated_by = Column(String(200))
    schedule_updated_at = Column(DateTime(timezone=True))


class DatasourceSyncRun(Base):
    """수집 실행 1회 — 백그라운드 작업의 상태·진행·결과(§6, §7)."""

    __tablename__ = "catalog_datasource_sync_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    datasource_id = Column(
        Integer, ForeignKey("catalog_datasources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trigger_type = Column(String(20), nullable=False, default="MANUAL")  # MANUAL / SCHEDULE
    # "이번 한 번만" — 저장 범위가 아닌 실행 요청에 적은 범위로 돈 수동 실행(TODO-031)
    scope_override = Column(Boolean, nullable=False, default=False)
    executor = Column(String(20), nullable=False)  # BUILTIN(백엔드 내장 sync) / METADATA_SYNC
    scope_json = Column(Text, nullable=False)  # 실행 당시 범위
    # QUEUED / RUNNING / SUCCEEDED / PARTIAL / FAILED / CANCELLED
    status = Column(String(20), nullable=False, default="QUEUED", index=True)
    phase = Column(String(20))  # LISTING / COLLECTING / REMOVING / DONE
    current_target = Column(String(500))
    progress_done = Column(Integer, nullable=False, default=0)
    progress_total = Column(Integer)
    # 대상 조회(LISTING) 단계 진행 — 컨테이너(DB · 스키마 · 네임스페이스) 단위(TODO-031). 모르면 NULL
    listing_done = Column(Integer)
    listing_total = Column(Integer)
    created_count = Column(Integer, nullable=False, default=0)
    updated_count = Column(Integer, nullable=False, default=0)
    removed_count = Column(Integer, nullable=False, default=0)
    failed_count = Column(Integer, nullable=False, default=0)
    # 수동 데이터셋에 원천 매핑돼 건너뛴 테이블 수(TODO-CAT-001)
    skipped_count = Column(Integer, nullable=False, default=0)
    items_total = Column(Integer, nullable=False, default=0)
    error_message = Column(Text)
    requested_by = Column(String(200))
    cancel_requested_by = Column(String(200))
    queued_at = Column(DateTime(timezone=True), server_default=func.now())
    started_at = Column(DateTime(timezone=True))
    finished_at = Column(DateTime(timezone=True))
    heartbeat_at = Column(DateTime(timezone=True))


class DatasourceSyncRunItem(Base):
    """실행의 실패·경고 항목 — 성공은 건수만 세고 여기에는 남기지 않는다(실행당 최대 1,000건)."""

    __tablename__ = "catalog_datasource_sync_run_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(
        Integer, ForeignKey("catalog_datasource_sync_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    level = Column(String(10), nullable=False, default="ERROR")  # ERROR / WARNING
    target = Column(String(500))
    message = Column(Text, nullable=False)
    occurred_at = Column(DateTime(timezone=True), server_default=func.now())


class DatasourceConfiguration(Base):
    """데이터 소스 인스턴스의 접속 및 설정 정보(데이터 소스당 1행).

    ``config_json`` 의 비밀값은 ``enc:`` 암호문으로 저장된다(datasource_secrets 참조).
    """

    __tablename__ = "catalog_datasource_configurations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    datasource_id = Column(Integer, ForeignKey("catalog_datasources.id", ondelete="CASCADE"),
                         nullable=False, unique=True)
    config_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Dataset(Base):
    """데이터셋 엔티티 — 데이터 소스의 테이블, 뷰, 토픽 또는 파일."""

    __tablename__ = "catalog_datasets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    urn = Column(String(500), nullable=False, unique=True)
    name = Column(String(255), nullable=False)
    # 논리명 — 사람이 읽기 위한 표시용 이름 (예: physical "REGION" → display "지역").
    # NULL 이면 UI 는 name 으로 fallback. sync 어댑터는 절대 덮어쓰지 않는다.
    display_name = Column(String(255))
    datasource_id = Column(Integer, ForeignKey("catalog_datasources.id"), nullable=False)
    # 소속 카탈로그. 생성 시 데이터 소스의 SYNC 카탈로그로 채운다(NULL = 아직 배정 전 데이터).
    catalog_id = Column(
        Integer, ForeignKey("catalog_catalogs.id", ondelete="SET NULL"), index=True
    )
    # 한 줄 요약 — 목록/검색/대시보드의 카드·테이블에서 노출되는 짧은 설명.
    # 본문(description) 보다 짧고 명확해야 하며 NULL 허용 (점진적으로 채움).
    summary = Column(String(200))
    description = Column(Text)
    origin = Column(String(50), nullable=False, default="PROD")
    qualified_name = Column(String(500))
    table_type = Column(String(100))
    storage_format = Column(String(100))
    datasource_properties = Column(Text)  # JSON: 데이터 소스별 고유 메타데이터
    # CREATE TABLE DDL — sync 어댑터가 채움 (예: trino 의 SHOW CREATE TABLE 결과).
    # 값이 있으면 UI 의 dataset 상세에 "DDL" tab 이 노출된다.
    ddl = Column(Text)
    created_by = Column(String(200))  # 행 단위 소유권 — 생성자
    is_synced = Column(String(5), default="false")  # 동기화로 수집된 데이터셋이면 "true"
    status = Column(String(20), nullable=False, default="active")  # active / removed(원본에서 사라짐) 등

    # --- 확장 메타데이터 (design/dataset-extended-metadata-design.md) ---
    # A. 생명주기·운영
    ingestion_frequency = Column(String(50))   # REALTIME/HOURLY/DAILY/WEEKLY/MONTHLY/MANUAL 또는 cron
    ingestion_time = Column(String(5))         # 수집 시각 "HH:mm"(일/주/월) 또는 분 "mm"(시간별)
    ingestion_day = Column(String(10))         # WEEKLY: 요일(MON..SUN) · MONTHLY: 일자(1..31)
    ingestion_timezone = Column(String(40))    # 기본 Asia/Seoul
    ingestion_cron = Column(String(120))       # 고급: cron 표현식 (있으면 우선)
    ingestion_mode = Column(String(20))        # BATCH/STREAMING/CDC/MANUAL
    update_type = Column(String(20))           # FULL/INCREMENTAL/APPEND/UPSERT
    freshness_sla = Column(String(200))        # 최신성 SLA 설명
    last_ingested_at = Column(DateTime(timezone=True))
    retention_days = Column(Integer)           # 보존 기한(일), NULL=영구
    purge_days = Column(Integer)               # 삭제 주기(일), NULL=없음
    # B. 물리·형식
    data_category = Column(String(20))         # STRUCTURED/SEMI_STRUCTURED/UNSTRUCTURED (정형/반정형/비정형)
    data_format = Column(String(30))           # CSV/JSON/XML/PARQUET/IMAGE/VIDEO/DOCUMENT 등
    compression = Column(String(20))           # NONE/GZIP/SNAPPY/ZSTD ...
    encoding = Column(String(30))              # UTF-8 ...
    row_count = Column(BigInteger)
    byte_size = Column(BigInteger)
    file_count = Column(Integer)
    # C. 거버넌스·보안
    sensitivity = Column(String(20))           # PUBLIC/INTERNAL/CONFIDENTIAL/RESTRICTED
    contains_pii = Column(String(5))           # "true"/"false"
    pii_fields = Column(Text)                  # 개인정보 항목 — JSON 배열 문자열(예전 쉼표 구분도 읽음, app/core/text_list.py)
    compliance_tags = Column(String(255))      # 규제 태그 — JSON 배열 문자열(예전 쉼표 구분도 읽음)
    # D. 비즈니스
    tier = Column(String(20))                  # GOLD/SILVER/BRONZE
    certification = Column(String(20))         # CERTIFIED/IN_REVIEW/DEPRECATED/NONE
    steward = Column(String(255))              # 데이터 책임자
    # E. 사용·인기 (자동 집계 대상 — 표시 전용)
    view_count = Column(Integer, default=0)
    query_count = Column(Integer, default=0)
    last_accessed_at = Column(DateTime(timezone=True))
    # F. 품질 (점수는 품질 모듈에서 자동 연동, 표시 여부만 사용자 제어)
    # 0~100, 소수 한 자리(품질 탭 · 점수 기록과 같은 값, 자동 연동). float 로 돌려준다(TODO-156)
    quality_score = Column(Numeric(5, 1, asdecimal=False))
    quality_status = Column(String(20))        # GOOD/WARN/BAD/UNKNOWN
    show_quality_score = Column(String(5), default="false")  # 품질 점수 표시 여부
    # 자유 메모(비고)
    note = Column(Text)
    # AI-Ready (행정안전부 「공공데이터의 인공지능 친화적 관리 가이드라인」 — design/ai-ready-public-data-guideline-review.md §5.2).
    # 수집이 덮어쓰지 않는 큐레이션 항목. 비어 있으면 설정(ai_ready_*)의 기관 기본값을 쓴다(제공기관·언어·라이선스·연락처).
    legal_basis = Column(Text)                       # 관련법령 dct:references
    publisher = Column(String(200))                  # 제공기관 dct:publisher
    landing_page = Column(String(1000))              # 제공시스템 dcat:landingPage
    contact_email = Column(String(255))              # 공용 문의 연락처 dcat:contactPoint
    data_language = Column(String(50))               # 언어 ISO 639-1(쉼표) dct:language
    persistent_id = Column(String(255))              # 영구 식별자 dct:identifier — 비면 URN
    temporal_start = Column(Date)                    # 시간범위 시작 dct:temporal
    temporal_end = Column(Date)                      # 시간범위 끝
    spatial_coverage = Column(String(255))           # 공간범위 dct:spatial
    data_version = Column(String(50))                # 버전 owl:versionInfo
    version_notes = Column(Text)                     # 버전 노트 adms:versionNotes
    license = Column(String(30))                     # 라이선스 코드(KOGL-1~4, CC-*, CUSTOM) dct:license
    license_url = Column(String(1000))               # 라이선스·이용약관 URL
    rights = Column(Text)                            # 저작권·이용 조건 dct:rights
    allowed_uses = Column(String(100))               # 허용 이용 유형(쉼표) VIEW/ANALYSIS/COMBINE/AI_TRAINING
    contains_synthetic = Column(String(5))           # 합성 데이터 포함 "true"/"false"
    contains_machine_annotation = Column(String(5))  # 기계 자동 주석(라벨) 포함 "true"/"false"
    data_biases = Column(Text)                       # 알려진 편향 rai:dataBiases
    known_limitations = Column(Text)                 # 한계·유의사항 rai:knownLimitations
    missing_data_info = Column(Text)                 # 결측 비율·사유·처리 rai:dataCollectionMissingData
    missing_value_notation = Column(String(100))     # 결측·특수값 표기 규칙 (예: NULL, -9999=측정불가)
    privacy_measures = Column(Text)                  # 개인정보 보호조치(비식별·가명처리 방식, 적정성 검토)
    social_impact = Column(Text)                     # 사회적 영향(데이터 카드) rai:dataSocialImpact
    risk_mitigation = Column(Text)                   # 리스크 완화 권고(데이터 카드)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DatasetProperty(Base):
    """데이터셋의 데이터 소스별 고유 키-값 속성."""

    __tablename__ = "catalog_dataset_properties"
    __table_args__ = (UniqueConstraint("dataset_id", "property_key"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"),
                        nullable=False)
    property_key = Column(String(100), nullable=False)
    property_value = Column(Text, nullable=False)


class DatasetSchema(Base):
    """데이터셋의 스키마 필드."""

    __tablename__ = "catalog_dataset_schemas"

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"),
                        nullable=False)
    field_path = Column(String(500), nullable=False)
    # 컬럼 논리명 — 한글 등 표시용. NULL 이면 UI 는 field_path 로 fallback.
    # 향후 표준 사전(catalog_standard_*) 매칭으로 자동 채워질 수 있다.
    display_name = Column(String(255))
    field_type = Column(String(100), nullable=False)
    native_type = Column(String(100))
    description = Column(Text)
    nullable = Column(String(5), default="true")
    is_primary_key = Column(String(5), default="false")
    is_unique = Column(String(5), default="false")
    is_indexed = Column(String(5), default="false")
    is_partition_key = Column(String(5), default="false")
    is_distribution_key = Column(String(5), default="false")
    ordinal = Column(Integer, nullable=False, default=0)
    pii_type = Column(String(50))  # 개인정보 분류: EMAIL, PHONE, SSN, NAME, ADDRESS 등
    # 데이터 사전 항목(체크리스트 C08, TODO-096) — 담당자가 쓰는 값. 수집(metadata-sync)은 이 둘을 보내지 않아 보존된다.
    unit = Column(String(50))       # 단위 — 원, %, km, 명 등
    calculation = Column(Text)      # 산정기준 — 값을 계산·집계하는 방식


class DatasetSourceMap(Base):
    """수동 데이터셋 → 실제 데이터 소스 · 원천 경로 매핑 (TODO-CAT-001, design/catalog-registration-design.md 4.2).

    수동 데이터셋(ARGUS 카탈로그의 수동 등록 데이터 소스 소속)이 실제로는 어느 데이터 소스의 어느 테이블인지를
    가리키는 참조다. 매핑해도 데이터셋의 소속 · URN 은 바뀌지 않고, 수집은 매핑된 경로의 테이블을 건너뛴다.
    ``check_*`` 는 마지막 원천 확인(존재 · 스키마 비교) 결과 — 매핑을 막지 않는 확인용 값이다.
    """

    __tablename__ = "catalog_dataset_source_maps"
    __table_args__ = (
        UniqueConstraint("datasource_id", "remote_path", name="uq_dataset_source_map_path"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False, unique=True,
    )
    datasource_id = Column(
        Integer, ForeignKey("catalog_datasources.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    # 원천 경로 — 수집 URN 의 {path} 와 같은 모양(db.table, schema.table). 대소문자는 보존하고 비교는 대소문자 무시.
    remote_path = Column(String(500), nullable=False)
    # MATCH / DIFF / NOT_FOUND / UNREACHABLE / UNSUPPORTED, NULL = 확인 안 함
    check_status = Column(String(20))
    check_detail = Column(Text)  # JSON: 스키마 차이 요약
    checked_at = Column(DateTime(timezone=True))
    created_by = Column(String(200))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SchemaSnapshot(Base):
    """스키마 변경 이력 스냅샷.

    동기화가 변경을 감지할 때마다 전체 스키마 스냅샷을 기록한다.
    실제 변경(ADD/MODIFY/DROP)이 감지됐거나 데이터셋의 첫 스냅샷(기준점)일 때만 저장하며,
    데이터셋당 최신 20개만 유지한다.
    """

    __tablename__ = "catalog_schema_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"),
                        nullable=False)
    synced_at = Column(DateTime(timezone=True), server_default=func.now())
    schema_json = Column(Text, nullable=False)       # 전체 스키마를 JSON 배열로 저장
    field_count = Column(Integer, default=0)
    change_summary = Column(String(500))              # 예: "추가 2개, 변경 1개, 삭제 1개" / "최초 동기화"
    changes_json = Column(Text)                       # 개별 변경 내역을 JSON 배열로 저장


class Tag(Base):
    """데이터셋 분류용 태그."""

    __tablename__ = "catalog_tags"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False, unique=True)
    description = Column(Text)
    color = Column(String(7), default="#3b82f6")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class DatasetTag(Base):
    """데이터셋과 태그 간 다대다(N:M) 관계."""

    __tablename__ = "catalog_dataset_tags"

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"),
                        nullable=False)
    tag_id = Column(Integer, ForeignKey("catalog_tags.id", ondelete="CASCADE"), nullable=False)


class GlossaryTerm(Base):
    """비즈니스 용어집 용어."""

    __tablename__ = "catalog_glossary_terms"
    __table_args__ = (
        # 이름은 유형별로 유일 — 분류 '고객' 과 용어 '고객' 은 공존할 수 있다
        UniqueConstraint("term_type", "name", name="uq_glossary_terms_type_name"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(200), nullable=False)
    description = Column(Text)
    parent_id = Column(Integer, ForeignKey("catalog_glossary_terms.id"))
    term_type = Column(String(20), nullable=False, default="TERM")  # CATEGORY 또는 TERM
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DatasetGlossaryTerm(Base):
    """데이터셋과 용어집 용어 간 다대다(N:M) 관계."""

    __tablename__ = "catalog_dataset_glossary_terms"

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"),
                        nullable=False)
    term_id = Column(Integer, ForeignKey("catalog_glossary_terms.id", ondelete="CASCADE"),
                     nullable=False)


class Owner(Base):
    """데이터셋 소유권."""

    __tablename__ = "catalog_owners"

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"),
                        nullable=False)
    owner_name = Column(String(200), nullable=False)
    owner_type = Column(String(50), nullable=False, default="TECHNICAL_OWNER")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------------------
# 파이프라인·리니지·컬럼 관계 모델
# ---------------------------------------------------------------------------

class DataPipeline(Base):
    """데이터 파이프라인 레지스트리.

    이기종 시스템 간 데이터 흐름(ETL, CDC, 파일 내보내기 등)을 등록하고 관리한다.
    DatasetLineage에서 pipeline_id로 참조하여 어떤 파이프라인이
    cross-datasource 리니지를 만드는지 추적한다.

    예시: PostgreSQL → Parquet 변환 → Impala 적재 파이프라인
    """

    __tablename__ = "argus_data_pipeline"

    id = Column(Integer, primary_key=True, autoincrement=True)
    pipeline_name = Column(String(255), nullable=False, unique=True)   # 파이프라인 고유 이름
    description = Column(Text)                                         # 파이프라인 설명
    pipeline_type = Column(String(64), nullable=False, default="ETL")  # 유형: ETL, FILE_EXPORT, CDC, REPLICATION, API, MANUAL
    schedule = Column(String(100))                                     # 실행 주기 (cron 표현식, 예: "0 2 * * *")
    owner = Column(String(200))                                        # 파이프라인 담당자
    status = Column(String(20), nullable=False, default="ACTIVE")      # 상태: ACTIVE, INACTIVE, DEPRECATED
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DatasetLineage(Base):
    """데이터셋 간 리니지 관계 (Cross-Datasource 지원).

    이기종 시스템 간의 데이터 흐름 관계를 저장한다.
    동일 데이터 소스 내 쿼리 기반 자동 수집과 수동/파이프라인 등록을 모두 지원.

    리니지 출처(lineage_source)에 따른 구분:
    - QUERY_AGGREGATED: 쿼리 로그 분석으로 자동 수집 (같은 데이터 소스 내)
    - PIPELINE: 파이프라인 등록을 통해 명시적 연결 (이기종 간)
    - MANUAL: 사용자가 UI에서 직접 등록 (이기종 간)
    - FK: metadata-sync 가 발견한 FK 제약(부모 테이블 → 자식 테이블)

    예시:
      PostgreSQL.hr_db.employees → Impala.analytics.emp_fact
      (lineage_source=PIPELINE, relation_type=ETL)
    """

    __tablename__ = "argus_dataset_lineage"
    __table_args__ = (
        # lineage_source 까지 unique key 에 포함 — 같은 (source, target, relation_type) 이라도
        # 출처가 다르면 (FK / MANUAL / PIPELINE / QUERY_AGGREGATED) 별개 row 로 양립한다.
        UniqueConstraint(
            "source_dataset_id", "target_dataset_id",
            "relation_type", "lineage_source",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_dataset_id = Column(                                           # 원본 데이터셋 (데이터를 제공하는 쪽)
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False
    )
    target_dataset_id = Column(                                           # 대상 데이터셋 (데이터를 받는 쪽)
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False
    )
    relation_type = Column(String(32), nullable=False, default="READ_WRITE")  # 관계 유형: ETL, FILE_EXPORT, CDC, REPLICATION, DERIVED, READ_WRITE, REFERENCE
    lineage_source = Column(String(32), nullable=False, default="QUERY_AGGREGATED")  # 리니지 출처: QUERY_AGGREGATED, PIPELINE, MANUAL, FK
    pipeline_id = Column(                                                 # 파이프라인 참조 (PIPELINE 출처일 때)
        Integer, ForeignKey("argus_data_pipeline.id", ondelete="SET NULL")
    )
    description = Column(Text)                                            # 리니지 관계 설명
    created_by = Column(String(200))                                      # 등록한 사용자
    query_count = Column(Integer, nullable=False, default=0)              # 이 관계를 확인한 쿼리 수 (자동 수집 시)
    last_query_id = Column(String(256))                                   # 마지막으로 확인된 쿼리 ID
    last_seen_at = Column(DateTime(timezone=True), server_default=func.now())  # 마지막 확인 시각
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ColumnRelationship(Base):
    """사용 기반 컬럼 관계 — 쿼리 워크로드의 JOIN 키에서 발견한 무방향 컬럼쌍.

    데이터 흐름(lineage)이 아니라 "어떤 컬럼이 어떤 컬럼과 자주 함께 조인되는가"를
    빈도(join_count)로 집계한다 — 암묵 FK/조인키 발견용. 명시적 ``JOIN ... ON`` 의
    조인키만 신호로 사용(v1).

    무방향 정규화: 항상 ``(dataset_a_id, field_a) <= (dataset_b_id, field_b)`` 가 되도록
    정렬해 저장하므로 (a,b)/(b,a) 중복이 생기지 않는다. dataset id 가 전역이라
    cross-datasource 조인도 같은 테이블로 표현 가능.
    """

    __tablename__ = "catalog_column_relationship"
    __table_args__ = (
        UniqueConstraint(
            "dataset_a_id", "field_a", "dataset_b_id", "field_b", "relation_type",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_a_id = Column(                                                # 무방향 한쪽 (정규화 시 작은 쪽)
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_a = Column(String(500), nullable=False)                        # dataset_a 의 컬럼(field_path)
    dataset_b_id = Column(                                               # 무방향 다른 쪽
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_b = Column(String(500), nullable=False)                        # dataset_b 의 컬럼(field_path)
    relation_type = Column(String(32), nullable=False, default="JOIN_KEY")  # JOIN_KEY (확장: FILTER_EQ, CO_GROUP)
    join_count = Column(Integer, nullable=False, default=0)              # confidence — 이 관계가 등장한 쿼리 수(명시+암묵)
    explicit_count = Column(Integer, nullable=False, default=0)          # 명시적 JOIN ... ON 으로 관측된 횟수
    implicit_count = Column(Integer, nullable=False, default=0)          # 암묵 조인(WHERE 등치)으로 관측된 횟수
    distinct_users = Column(Integer, nullable=False, default=0)          # (선택) 관측된 사용자 다양성
    first_seen_at = Column(DateTime(timezone=True), server_default=func.now())  # 최초 관측
    last_seen_at = Column(DateTime(timezone=True), server_default=func.now())   # 최근 관측
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class DatasetColumnMapping(Base):
    """Cross-Datasource 컬럼 수준 리니지 매핑.

    이기종 시스템 간 데이터셋 리니지에서 개별 컬럼 간의 매핑 관계를 저장한다.
    스키마 변경 시 영향 분석(Impact Analysis)의 핵심 데이터.

    변환 유형(transform_type):
    - DIRECT: 동일한 값을 그대로 전달
    - CAST: 타입 변환 (예: INT → BIGINT)
    - EXPRESSION: 수식/변환 적용 (transform_expr에 수식 기록)
    - DERIVED: 여러 컬럼에서 파생된 값 (집계, 계산 등)

    예시:
      source=emp_id → target=employee_key (transform_type=CAST, expr="CAST(emp_id AS BIGINT)")
    """

    __tablename__ = "argus_dataset_column_mapping"
    __table_args__ = (
        UniqueConstraint("dataset_lineage_id", "source_column", "target_column"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_lineage_id = Column(                                         # 소속 리니지 관계
        Integer, ForeignKey("argus_dataset_lineage.id", ondelete="CASCADE"), nullable=False
    )
    source_column = Column(String(256), nullable=False)                  # 원본 컬럼명
    target_column = Column(String(256), nullable=False)                  # 대상 컬럼명
    transform_type = Column(String(64), nullable=False, default="DIRECT")  # 변환 유형: DIRECT, CAST, EXPRESSION, DERIVED
    transform_expr = Column(String(500))                                 # 변환 수식 (CAST/EXPRESSION일 때, 예: "CAST(emp_id AS BIGINT)")


# ---------------------------------------------------------------------------
# 데이터 소스 메타데이터 모델 (datasource_metadata.DATASOURCE_METADATA 로 시드)
# ---------------------------------------------------------------------------

class DatasourceDataType(Base):
    """데이터 소스별 지원 데이터 타입."""

    __tablename__ = "catalog_datasource_data_types"
    __table_args__ = (UniqueConstraint("datasource_id", "type_name"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    datasource_id = Column(Integer, ForeignKey("catalog_datasources.id", ondelete="CASCADE"),
                         nullable=False)
    type_name = Column(String(100), nullable=False)
    type_category = Column(String(50), nullable=False)
    description = Column(String(500))
    ordinal = Column(Integer, nullable=False, default=0)


class DatasourceTableType(Base):
    """데이터 소스별 지원 테이블/엔티티 타입."""

    __tablename__ = "catalog_datasource_table_types"
    __table_args__ = (UniqueConstraint("datasource_id", "type_name"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    datasource_id = Column(Integer, ForeignKey("catalog_datasources.id", ondelete="CASCADE"),
                         nullable=False)
    type_name = Column(String(100), nullable=False)
    display_name = Column(String(200), nullable=False)
    description = Column(String(500))
    is_default = Column(String(5), default="false")
    ordinal = Column(Integer, nullable=False, default=0)


class DatasourceStorageFormat(Base):
    """데이터 소스별 지원 저장/직렬화 포맷."""

    __tablename__ = "catalog_datasource_storage_formats"
    __table_args__ = (UniqueConstraint("datasource_id", "format_name"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    datasource_id = Column(Integer, ForeignKey("catalog_datasources.id", ondelete="CASCADE"),
                         nullable=False)
    format_name = Column(String(100), nullable=False)
    display_name = Column(String(200), nullable=False)
    description = Column(String(500))
    is_default = Column(String(5), default="false")
    ordinal = Column(Integer, nullable=False, default=0)


class DatasourceFeature(Base):
    """데이터 소스별 고유 기능(파티션 키, 분산 등)."""

    __tablename__ = "catalog_datasource_features"
    __table_args__ = (UniqueConstraint("datasource_id", "feature_key"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    datasource_id = Column(Integer, ForeignKey("catalog_datasources.id", ondelete="CASCADE"),
                         nullable=False)
    feature_key = Column(String(100), nullable=False)
    display_name = Column(String(200), nullable=False)
    description = Column(String(500))
    value_type = Column(String(50), nullable=False)
    is_required = Column(String(5), default="false")
    ordinal = Column(Integer, nullable=False, default=0)


# ---------------------------------------------------------------------------
# Dataset Taxonomy (분류체계) — 다중 분류체계, 데이터셋 N:M 매핑
# ---------------------------------------------------------------------------

class Taxonomy(Base):
    """분류체계(scheme) — 이름 붙은 분류 트리의 루트 개념.

    예: '업무 도메인', '데이터 등급'. 각 taxonomy 는 독립된 Category 트리를 가진다.
    """

    __tablename__ = "catalog_taxonomies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(100), unique=True)            # slug(자동 생성)
    name = Column(String(200), nullable=False, unique=True)
    description = Column(Text)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Category(Base):
    """분류 노드 — taxonomy 내부의 자기참조 트리(parent_id, NULL=루트)."""

    __tablename__ = "catalog_categories"
    __table_args__ = (
        UniqueConstraint("taxonomy_id", "parent_id", "name", name="uq_category_sibling_name"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    taxonomy_id = Column(
        Integer, ForeignKey("catalog_taxonomies.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    parent_id = Column(
        Integer, ForeignKey("catalog_categories.id", ondelete="RESTRICT"), index=True
    )                                                   # NULL = 루트
    code = Column(String(100))
    name = Column(String(200), nullable=False)
    description = Column(Text)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DatasetCategory(Base):
    """데이터셋 ↔ 분류 노드 N:M 매핑."""

    __tablename__ = "catalog_dataset_categories"
    __table_args__ = (
        UniqueConstraint("dataset_id", "category_id", name="uq_dataset_category"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category_id = Column(
        Integer, ForeignKey("catalog_categories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AiReadyJudgment(Base):
    """AI-Ready 체크리스트 항목의 수동 판정 — 자동 판정보다 우선한다(TODO-096 2단계, app/catalog/ai_ready_check.py).

    자동 판정은 저장하지 않고 조회할 때 계산한다. 이 표에는 담당자가 고른 판정(적정·미흡·해당없음)과 근거만 남고,
    행을 지우면 그 항목은 다시 자동 판정을 따른다.
    """

    __tablename__ = "catalog_ai_ready_judgment"
    __table_args__ = (
        UniqueConstraint("dataset_id", "item_key", name="uq_ai_ready_judgment"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_key = Column(String(10), nullable=False)       # 체크리스트 항목 키 — C01~C33(공통), T1~T5(유형별)
    status = Column(String(10), nullable=False)          # PASS(적정) / FAIL(미흡) / NA(해당없음)
    note = Column(Text)                                  # 근거 — 문서 링크·메모
    judged_by = Column(String(200))                      # 판정한 사용자
    judged_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DatasetVersion(Base):
    """데이터 버전 이력 — 데이터셋의 '버전'(owl:versionInfo)을 바꿀 때마다 한 줄(TODO-096 4단계, 체크리스트 C32).

    가이드라인 §3 "버전 부여(기존 버전 보존), 버전별 변경 내용·사유·담당자 기록". Argus 는 데이터 값을 보관하지 않으므로
    버전은 담당자가 붙이는 라벨이고, 이력은 라벨·노트·바꾼 사람·시각이다. 같은 버전의 노트를 고치면 그 줄을 고친다.
    """

    __tablename__ = "catalog_dataset_version"

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version = Column(String(50), nullable=False)   # 버전 라벨 owl:versionInfo
    notes = Column(Text)                           # 버전 노트 adms:versionNotes — 이전 버전 대비 변경 사항
    created_by = Column(String(200))               # 버전을 붙인 사용자
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DatasetDistribution(Base):
    """데이터셋 배포본 — 데이터를 내려받거나 접속하는 경로 하나(dcat:Distribution, TODO-096 3단계).

    Argus 는 데이터 값을 배포하지 않으므로 포털·API·파일 서버에 있는 배포본의 위치와 형식·용량·체크섬만 기록한다.
    DCAT 의 ``dcat:distribution``, Croissant 의 ``cr:FileObject`` 로 내보낸다.
    """

    __tablename__ = "catalog_dataset_distribution"

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title = Column(String(200))                    # 배포본 이름 dct:title (예: 2025년 전체 CSV)
    description = Column(Text)                     # 설명 dct:description
    format = Column(String(30))                    # 형식 dct:format (CSV/JSON/PARQUET/API …)
    media_type = Column(String(100))               # MIME dcat:mediaType — 비면 형식에서 정함
    access_url = Column(String(1000), nullable=False)  # 접속 URL dcat:accessURL (포털 페이지·API 엔드포인트)
    download_url = Column(String(1000))            # 내려받기 URL dcat:downloadURL (파일 직접 경로)
    byte_size = Column(BigInteger)                 # 용량 dcat:byteSize
    checksum_algorithm = Column(String(20))        # 체크섬 알고리즘 spdx:algorithm (SHA-256/SHA-512/SHA-1/MD5)
    checksum = Column(String(200))                 # 체크섬 값(16진수) spdx:checksumValue
    ordinal = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
