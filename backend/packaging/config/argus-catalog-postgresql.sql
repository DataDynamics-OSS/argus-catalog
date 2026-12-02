-- Argus Catalog Server - PostgreSQL DDL
-- Auto-generated from database schema

CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------------------
-- Datasource Registry
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasources (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    logo_url VARCHAR(500),
    created_at TIMESTAMPTZ DEFAULT now(),
    datasource_id VARCHAR(36) NOT NULL UNIQUE,
    type VARCHAR(100) NOT NULL,
    -- 환경 구분 (DEV/STAGING/PROD). 수정 가능 — 변경 시 소속 데이터셋 origin 에 전파.
    origin VARCHAR(20) NOT NULL DEFAULT 'DEV'
);

-- ---------------------------------------------------------------------------
-- Datasource Configuration
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasource_configurations (
    id SERIAL PRIMARY KEY,
    datasource_id INT NOT NULL UNIQUE REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    config_json TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Dataset
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasets (
    id SERIAL PRIMARY KEY,
    urn VARCHAR(500) NOT NULL UNIQUE,
    name VARCHAR(255) NOT NULL,
    datasource_id INT NOT NULL REFERENCES catalog_datasources(id),
    summary VARCHAR(200),
    description TEXT,
    origin VARCHAR(50) NOT NULL,
    qualified_name VARCHAR(500),
    status VARCHAR(20) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    table_type VARCHAR(100),
    storage_format VARCHAR(100),
    datasource_properties TEXT,
    ddl TEXT,
    is_synced VARCHAR(5) DEFAULT 'false'
);

-- ---------------------------------------------------------------------------
-- Dataset Properties
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_dataset_properties (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    property_key VARCHAR(100) NOT NULL,
    property_value TEXT NOT NULL,
    UNIQUE (dataset_id, property_key)
);

-- ---------------------------------------------------------------------------
-- Dataset Schema
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_dataset_schemas (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    field_path VARCHAR(500) NOT NULL,
    field_type VARCHAR(100) NOT NULL,
    native_type VARCHAR(100),
    description TEXT,
    nullable VARCHAR(5),
    ordinal INT NOT NULL,
    is_primary_key VARCHAR(5) DEFAULT 'false',
    is_indexed VARCHAR(5) DEFAULT 'false',
    is_unique VARCHAR(5) DEFAULT 'false',
    is_partition_key VARCHAR(5) DEFAULT 'false',
    is_distribution_key VARCHAR(5) DEFAULT 'false'
);

-- ---------------------------------------------------------------------------
-- Schema Snapshots (change history)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_schema_snapshots (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    synced_at TIMESTAMPTZ DEFAULT now(),
    schema_json TEXT NOT NULL,
    field_count INT,
    change_summary VARCHAR(500),
    changes_json TEXT
);

-- Confluent 호환 스키마 레지스트리 — 데이터셋 Avro 본문 지문마다 한 행(id = 스키마 id). 행은 고치거나 지우지 않는다.
CREATE TABLE IF NOT EXISTS argus_schema_registry_version (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    version INT NOT NULL,
    fingerprint VARCHAR(64) NOT NULL,
    schema_text TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_schema_registry_version UNIQUE (dataset_id, version),
    CONSTRAINT uq_schema_registry_fingerprint UNIQUE (dataset_id, fingerprint)
);

-- ---------------------------------------------------------------------------
-- Tags
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_tags (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    description TEXT,
    color VARCHAR(7),
    created_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Dataset-Tag Mapping
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_dataset_tags (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    tag_id INT NOT NULL REFERENCES catalog_tags(id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- Glossary Terms
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_glossary_terms (
    id SERIAL PRIMARY KEY,
    name VARCHAR(200) NOT NULL,
    description TEXT,
    parent_id INT REFERENCES catalog_glossary_terms(id),
    term_type VARCHAR(20) NOT NULL DEFAULT 'TERM',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    -- 이름은 유형별로 유일: 분류 '고객' 과 용어 '고객' 은 공존 가능
    CONSTRAINT uq_glossary_terms_type_name UNIQUE (term_type, name)
);

-- ---------------------------------------------------------------------------
-- Dataset-Glossary Mapping
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_dataset_glossary_terms (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    term_id INT NOT NULL REFERENCES catalog_glossary_terms(id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- Ownership
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_owners (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    owner_name VARCHAR(200) NOT NULL,
    owner_type VARCHAR(50) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Datasource Metadata - Data Types
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasource_data_types (
    id SERIAL PRIMARY KEY,
    datasource_id INT NOT NULL REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    type_name VARCHAR(100) NOT NULL,
    type_category VARCHAR(50) NOT NULL,
    description VARCHAR(500),
    ordinal INT NOT NULL,
    UNIQUE (datasource_id, type_name)
);

-- ---------------------------------------------------------------------------
-- Datasource Metadata - Table Types
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasource_table_types (
    id SERIAL PRIMARY KEY,
    datasource_id INT NOT NULL REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    type_name VARCHAR(100) NOT NULL,
    display_name VARCHAR(200) NOT NULL,
    description VARCHAR(500),
    is_default VARCHAR(5),
    ordinal INT NOT NULL,
    UNIQUE (datasource_id, type_name)
);

-- ---------------------------------------------------------------------------
-- Datasource Metadata - Storage Formats
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasource_storage_formats (
    id SERIAL PRIMARY KEY,
    datasource_id INT NOT NULL REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    format_name VARCHAR(100) NOT NULL,
    display_name VARCHAR(200) NOT NULL,
    description VARCHAR(500),
    is_default VARCHAR(5),
    ordinal INT NOT NULL,
    UNIQUE (datasource_id, format_name)
);

-- ---------------------------------------------------------------------------
-- Datasource Metadata - Features
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasource_features (
    id SERIAL PRIMARY KEY,
    datasource_id INT NOT NULL REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    feature_key VARCHAR(100) NOT NULL,
    display_name VARCHAR(200) NOT NULL,
    description VARCHAR(500),
    value_type VARCHAR(50) NOT NULL,
    is_required VARCHAR(5),
    ordinal INT NOT NULL,
    UNIQUE (datasource_id, feature_key)
);

-- ---------------------------------------------------------------------------
-- Role Management
--   argus_users 가 role_id FK 로 참조하므로 반드시 먼저 생성해야 한다.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_roles (
    id SERIAL PRIMARY KEY,
    name VARCHAR(50) NOT NULL,
    description VARCHAR(255),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    role_id VARCHAR(50) NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_argus_roles_role_id ON argus_roles USING btree (role_id);

-- ---------------------------------------------------------------------------
-- User Management
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(100) NOT NULL UNIQUE,
    email VARCHAR(255) NOT NULL UNIQUE,
    first_name VARCHAR(100) NOT NULL,
    last_name VARCHAR(100) NOT NULL,
    phone_number VARCHAR(30),
    password_hash VARCHAR(255) NOT NULL,
    status VARCHAR(20) NOT NULL,
    -- 최초 로그인 시 비밀번호 강제 변경 플래그(LDAP 동기화 등 임시 비번 계정용)
    must_change_password BOOLEAN NOT NULL DEFAULT false,
    role_id INT NOT NULL REFERENCES argus_roles(id),
    -- 마지막 로그인 성공 시각, 로컬 로그인 연속 실패 횟수와 잠금 해제 시각(5회 실패 → 15분 잠금)
    last_login_at TIMESTAMPTZ,
    failed_login_count INT NOT NULL DEFAULT 0,
    locked_until TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 기존 배포(컬럼이 없던 DB)도 멱등하게 수렴시키기 위한 컬럼 추가(이미 있으면 무시)
ALTER TABLE argus_users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE argus_users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ;
ALTER TABLE argus_users ADD COLUMN IF NOT EXISTS failed_login_count INT NOT NULL DEFAULT 0;
ALTER TABLE argus_users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ;

-- ---------------------------------------------------------------------------
-- User Preferences (per-user UI preferences keyed by token sub)
--   로컬 인증: sub = str(argus_users.id)
--   Keycloak 인증: sub = Keycloak user UUID
-- 두 인증 모드에서 동일한 키로 동작하도록 별도 테이블로 분리
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_user_preferences (
    sub VARCHAR(100) PRIMARY KEY,
    avatar_preset_id VARCHAR(50),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Admin Audit Log (사용자 관리·설정·권한 관리 변경 기록)
--   category: users / settings / permissions, action: user.create, settings.llm, permissions.menus ...
--   detail: 변경 내용 JSON — 비밀값은 값 없이 "(변경됨)"만 기록
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_admin_audit_log (
    id BIGSERIAL PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor VARCHAR(100),
    category VARCHAR(30) NOT NULL,
    action VARCHAR(60) NOT NULL,
    target VARCHAR(200),
    summary VARCHAR(500),
    detail TEXT,
    client_ip VARCHAR(64)
);

CREATE INDEX IF NOT EXISTS idx_admin_audit_created ON argus_admin_audit_log USING btree (created_at);
CREATE INDEX IF NOT EXISTS idx_admin_audit_category ON argus_admin_audit_log USING btree (category, created_at);

-- API 키 — 백엔드를 부르는 프로그램(수집·AI·품질·SDK·NiFi 등)의 장기 자격 (TODO-056). 평문은 저장하지 않고 SHA-256 해시만.
-- 폐기한 키는 지우지 않고 status='revoked' 로 남긴다.
CREATE TABLE IF NOT EXISTS argus_api_key (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    description VARCHAR(500),
    key_prefix VARCHAR(20) NOT NULL,
    key_hash VARCHAR(64) NOT NULL UNIQUE,
    role_id VARCHAR(50) NOT NULL,
    scopes VARCHAR(200) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    expires_at TIMESTAMPTZ,
    last_used_at TIMESTAMPTZ,
    last_used_ip VARCHAR(64),
    created_by VARCHAR(100),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    rotated_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    revoked_by VARCHAR(100)
);

CREATE INDEX IF NOT EXISTS idx_api_key_status ON argus_api_key USING btree (status);

-- ---------------------------------------------------------------------------
-- ML Model Registry - Registered Models
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_registered_models (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    urn VARCHAR(500) NOT NULL UNIQUE,
    datasource_id INT REFERENCES catalog_datasources(id) ON DELETE SET NULL,
    description TEXT,
    owner VARCHAR(200),
    storage_location VARCHAR(1000),
    max_version_number INT NOT NULL,
    status VARCHAR(20) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    created_by VARCHAR(200),
    updated_by VARCHAR(200),
    storage_type VARCHAR(20) NOT NULL DEFAULT 'local',
    bucket_name VARCHAR(255)
);
-- 누적 다운로드 수(비정규화, DEF-MDL-001) — 목록·상세·통계가 다운로드 로그를 GROUP BY 하지 않게 한다.
-- 처음 추가할 때 지금까지의 로그 수로 채운다 — 아래 catalog_model_download_log 생성 뒤의 UPDATE.
ALTER TABLE catalog_registered_models ADD COLUMN IF NOT EXISTS download_count BIGINT NOT NULL DEFAULT 0;

-- ---------------------------------------------------------------------------
-- ML Model Registry - Model Versions
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_model_versions (
    id SERIAL PRIMARY KEY,
    model_id INT NOT NULL,
    version INT NOT NULL,
    source VARCHAR(1000),
    run_id VARCHAR(255),
    run_link VARCHAR(1000),
    description TEXT,
    status VARCHAR(30) NOT NULL,
    status_message TEXT,
    storage_location VARCHAR(1000),
    artifact_count INT,
    artifact_size INT,
    finished_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    created_by VARCHAR(200),
    updated_by VARCHAR(200),
    stage VARCHAR(20) DEFAULT 'NONE',
    stage_changed_at TIMESTAMPTZ,
    stage_changed_by VARCHAR(200),
    UNIQUE (model_id, version)
);

-- ---------------------------------------------------------------------------
-- ML Model Registry - Model-Dataset Lineage
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_model_dataset_lineage (
    id SERIAL PRIMARY KEY,
    model_id INT NOT NULL REFERENCES catalog_registered_models(id) ON DELETE CASCADE,
    model_version INT,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    relation_type VARCHAR(30) NOT NULL DEFAULT 'TRAINING_DATA',
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_model_ds_lineage_model ON catalog_model_dataset_lineage (model_id);
CREATE INDEX IF NOT EXISTS idx_model_ds_lineage_dataset ON catalog_model_dataset_lineage (dataset_id);

-- ---------------------------------------------------------------------------
-- ML Model Registry - Model Metrics
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_model_metrics (
    id SERIAL PRIMARY KEY,
    model_id INT NOT NULL REFERENCES catalog_registered_models(id) ON DELETE CASCADE,
    version INT NOT NULL,
    metric_key VARCHAR(100) NOT NULL,
    metric_value DECIMAL(15,6) NOT NULL,
    recorded_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (model_id, version, metric_key)
);

CREATE INDEX IF NOT EXISTS idx_model_metrics_model ON catalog_model_metrics (model_id, version);

-- ---------------------------------------------------------------------------
-- ML Model Registry - Model Card
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_model_card (
    id SERIAL PRIMARY KEY,
    model_id INT NOT NULL UNIQUE REFERENCES catalog_registered_models(id) ON DELETE CASCADE,
    purpose TEXT,
    performance TEXT,
    limitations TEXT,
    training_data TEXT,
    framework VARCHAR(200),
    license VARCHAR(200),
    contact VARCHAR(200),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- ML Model Registry - Model Metadata
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_models (
    id SERIAL PRIMARY KEY,
    model_version_id INT NOT NULL,
    model_name VARCHAR(255) NOT NULL,
    version INT NOT NULL,
    predict_fn VARCHAR(100),
    python_version VARCHAR(20),
    serialization_format VARCHAR(50),
    sklearn_version VARCHAR(20),
    mlflow_version VARCHAR(20),
    mlflow_model_id VARCHAR(100),
    flavor VARCHAR(50),
    flavor_version VARCHAR(50),
    model_size_bytes BIGINT,
    utc_time_created VARCHAR(50),
    time_created TIMESTAMPTZ,
    requirements TEXT,
    conda TEXT,
    python_env TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    manifest TEXT,
    config TEXT,
    content_digest VARCHAR(100),
    source_type VARCHAR(50),
    UNIQUE (model_name, version)
);

-- ---------------------------------------------------------------------------
-- Model Download Log
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_model_download_log (
    id SERIAL PRIMARY KEY,
    model_name VARCHAR(255) NOT NULL,
    version INT NOT NULL,
    download_type VARCHAR(20) NOT NULL,
    client_ip VARCHAR(45),
    user_agent VARCHAR(500),
    downloaded_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_catalog_model_download_log_downloaded_at ON catalog_model_download_log USING btree (downloaded_at);
CREATE INDEX IF NOT EXISTS ix_catalog_model_download_log_model_name ON catalog_model_download_log USING btree (model_name);
-- catalog_registered_models.download_count 처음 채우기(DEF-MDL-001) — 지금까지의 로그 수.
-- 이미 센 모델(download_count > 0)은 건드리지 않아 다시 실행해도 안전하다.
UPDATE catalog_registered_models r SET download_count = d.cnt
  FROM (SELECT model_name, count(*) AS cnt FROM catalog_model_download_log GROUP BY model_name) d
 WHERE d.model_name = r.name AND r.download_count = 0;

-- ---------------------------------------------------------------------------
-- OCI Model Hub - Models
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_oci_models (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    display_name VARCHAR(255),
    description TEXT,
    readme TEXT,
    task VARCHAR(50),
    framework VARCHAR(50),
    language VARCHAR(50),
    license VARCHAR(100),
    source_type VARCHAR(50),
    source_id VARCHAR(500),
    source_revision VARCHAR(100),
    bucket VARCHAR(255),
    storage_prefix VARCHAR(500),
    owner VARCHAR(200),
    version_count INT NOT NULL,
    total_size BIGINT,
    download_count INT NOT NULL,
    status VARCHAR(20) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- OCI Model Hub - Versions
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_oci_model_versions (
    id SERIAL PRIMARY KEY,
    model_id INT NOT NULL REFERENCES catalog_oci_models(id) ON DELETE CASCADE,
    version INT NOT NULL,
    manifest TEXT,
    content_digest VARCHAR(100),
    file_count INT,
    total_size BIGINT,
    metadata jsonb,
    status VARCHAR(20) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (model_id, version)
);
-- 마지막 변경 시각 — 가져오는 동안 진행 표시(heartbeat)로 갱신, 멈춘 importing 만 정리(DEF-MDL-004)
ALTER TABLE catalog_oci_model_versions ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT now();

-- ---------------------------------------------------------------------------
-- OCI Model Hub - Tags
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_oci_model_tags (
    id SERIAL PRIMARY KEY,
    model_id INT NOT NULL REFERENCES catalog_oci_models(id) ON DELETE CASCADE,
    tag_id INT NOT NULL REFERENCES catalog_tags(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (model_id, tag_id)
);

-- ---------------------------------------------------------------------------
-- OCI Model Hub - Lineage
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_oci_model_lineage (
    id SERIAL PRIMARY KEY,
    model_id INT NOT NULL REFERENCES catalog_oci_models(id) ON DELETE CASCADE,
    source_type VARCHAR(20) NOT NULL,
    source_id VARCHAR(255) NOT NULL,
    source_name VARCHAR(255),
    relation_type VARCHAR(30) NOT NULL,
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- OCI Model Hub - Download Log
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_oci_model_download_log (
    id SERIAL PRIMARY KEY,
    model_name VARCHAR(255) NOT NULL,
    version INT NOT NULL,
    download_type VARCHAR(20) NOT NULL,
    client_ip VARCHAR(45),
    user_agent VARCHAR(500),
    downloaded_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_catalog_oci_model_download_log_downloaded_at ON catalog_oci_model_download_log USING btree (downloaded_at);
CREATE INDEX IF NOT EXISTS ix_catalog_oci_model_download_log_model_name ON catalog_oci_model_download_log USING btree (model_name);

-- ---------------------------------------------------------------------------
-- Comments
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_comments (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(50) NOT NULL,
    entity_id VARCHAR(255) NOT NULL,
    parent_id INT REFERENCES catalog_comments(id) ON DELETE CASCADE,
    root_id INT REFERENCES catalog_comments(id) ON DELETE CASCADE,
    depth INT NOT NULL,
    content TEXT NOT NULL,
    content_plain TEXT,
    author_name VARCHAR(100) NOT NULL,
    author_email VARCHAR(255),
    author_avatar VARCHAR(500),
    reply_count INT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    is_deleted BOOLEAN NOT NULL,
    category VARCHAR(20) NOT NULL DEFAULT 'general'
);

CREATE INDEX IF NOT EXISTS ix_catalog_comments_entity_id ON catalog_comments USING btree (entity_id);
CREATE INDEX IF NOT EXISTS ix_catalog_comments_entity_type ON catalog_comments USING btree (entity_type);

-- ---------------------------------------------------------------------------
-- Configuration
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_configuration (
    id SERIAL PRIMARY KEY,
    category VARCHAR(50) NOT NULL,
    config_key VARCHAR(100) NOT NULL UNIQUE,
    config_value TEXT NOT NULL,
    description VARCHAR(255),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 비밀값(API 키·비밀번호·client secret·webhook URL)은 "enc:" 접두사 암호문으로 저장한다 — 길이 제한을 없앤다
ALTER TABLE catalog_configuration ALTER COLUMN config_value TYPE TEXT;

-- ---------------------------------------------------------------------------
-- Collector - Hive Query History
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_collector_hive_query_history (
    id SERIAL PRIMARY KEY,
    query_id VARCHAR(256) NOT NULL UNIQUE,
    short_username VARCHAR(128),
    username VARCHAR(256),
    operation_name VARCHAR(64),
    start_time BIGINT,
    end_time BIGINT,
    duration_ms BIGINT,
    query TEXT,
    status VARCHAR(16) NOT NULL,
    error_msg TEXT,
    datasource_id VARCHAR(100),                                -- 수집 출처 데이터소스 식별자(hook 의 platformId)
    inputs_json TEXT,                                          -- hook 권위 입력 테이블(JSON 배열). 배치 write-lineage 우선 사용
    outputs_json TEXT,                                         -- hook 권위 출력 테이블(JSON 배열)
    output_columns_json TEXT,                                  -- hook 출력 테이블별 컬럼 순서(JSON 객체). 컬럼 목록 없는 INSERT 의 위치 매핑
    received_at TIMESTAMPTZ DEFAULT now()
);

-- query_id 는 UNIQUE 제약이 인덱스를 겸하므로 별도 인덱스 불필요.
CREATE INDEX IF NOT EXISTS idx_hive_query_history_status ON argus_collector_hive_query_history USING btree (status);

-- 기존 설치 업그레이드용(재실행 안전): 수집기 ORM 이 쓰는 datasource_id 컬럼.
ALTER TABLE argus_collector_hive_query_history ADD COLUMN IF NOT EXISTS datasource_id VARCHAR(100);
-- 기존 설치 업그레이드용(재실행 안전): hook 권위 입출력 테이블(배치 write-lineage 가 SELECT 함).
ALTER TABLE argus_collector_hive_query_history ADD COLUMN IF NOT EXISTS inputs_json TEXT;
ALTER TABLE argus_collector_hive_query_history ADD COLUMN IF NOT EXISTS outputs_json TEXT;
ALTER TABLE argus_collector_hive_query_history ADD COLUMN IF NOT EXISTS output_columns_json TEXT;

-- ---------------------------------------------------------------------------
-- Collector - Impala Query History
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_collector_impala_query_history (
    id SERIAL PRIMARY KEY,
    query_id VARCHAR(256) NOT NULL UNIQUE,
    query_type VARCHAR(32),
    query_state VARCHAR(32),
    statement TEXT,
    plan TEXT,                                                 -- 실행 계획(Java Agent 가 줄 때)
    database VARCHAR(256),
    username VARCHAR(256),
    connected_user VARCHAR(256),                               -- 인증된 접속 사용자
    delegate_user VARCHAR(256),                                -- 위임/프록시 사용자
    coordinator_host VARCHAR(512),
    start_time TIMESTAMPTZ,
    end_time TIMESTAMPTZ,
    duration_ms BIGINT,
    rows_produced BIGINT,
    datasource_id VARCHAR(100),
    received_at TIMESTAMPTZ DEFAULT now()
);

-- 기존 설치 업그레이드용(재실행 안전): 수집기 ORM 이 쓰는 Impala Agent 필드.
ALTER TABLE argus_collector_impala_query_history ADD COLUMN IF NOT EXISTS plan TEXT;
ALTER TABLE argus_collector_impala_query_history ADD COLUMN IF NOT EXISTS connected_user VARCHAR(256);
ALTER TABLE argus_collector_impala_query_history ADD COLUMN IF NOT EXISTS delegate_user VARCHAR(256);

-- CM 폴러 ↔ Java Agent 동일 쿼리 병합 조회(datasource + 시작시각 근접)용.
CREATE INDEX IF NOT EXISTS idx_impala_query_history_ds_start ON argus_collector_impala_query_history USING btree (datasource_id, start_time);

-- ---------------------------------------------------------------------------
-- Collector - Trino Query History
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_collector_trino_query_history (
    id SERIAL PRIMARY KEY,
    query_id VARCHAR(256) NOT NULL UNIQUE,
    query_state VARCHAR(32),
    query_type VARCHAR(32),
    statement TEXT,
    plan TEXT,
    username VARCHAR(256),
    principal VARCHAR(256),
    source VARCHAR(256),
    catalog VARCHAR(256),
    schema VARCHAR(256),
    remote_client_address VARCHAR(256),
    create_time TIMESTAMPTZ,
    execution_start_time TIMESTAMPTZ,
    end_time TIMESTAMPTZ,
    wall_time_ms BIGINT,
    cpu_time_ms BIGINT,
    physical_input_bytes BIGINT,
    physical_input_rows BIGINT,
    output_bytes BIGINT,
    output_rows BIGINT,
    peak_memory_bytes BIGINT,
    error_code VARCHAR(128),
    error_message TEXT,
    inputs_json TEXT,
    output_json TEXT,
    datasource_id VARCHAR(100),
    received_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_trino_query_history_datasource_id ON argus_collector_trino_query_history USING btree (datasource_id);
CREATE INDEX IF NOT EXISTS idx_trino_query_history_query_id ON argus_collector_trino_query_history USING btree (query_id);
CREATE INDEX IF NOT EXISTS idx_trino_query_history_username ON argus_collector_trino_query_history USING btree (username);

-- ---------------------------------------------------------------------------
-- Collector - StarRocks Query History
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_collector_starrocks_query_history (
    id SERIAL PRIMARY KEY,
    query_id VARCHAR(256) NOT NULL UNIQUE,
    statement TEXT,
    digest VARCHAR(64),
    username VARCHAR(256),
    authorized_user VARCHAR(256),
    client_ip VARCHAR(64),
    database VARCHAR(256),
    catalog VARCHAR(256),
    state VARCHAR(16),
    error_code VARCHAR(512),
    query_time_ms BIGINT,
    scan_rows BIGINT,
    scan_bytes BIGINT,
    return_rows BIGINT,
    cpu_cost_ns BIGINT,
    mem_cost_bytes BIGINT,
    pending_time_ms BIGINT,
    is_query INT,
    fe_ip VARCHAR(128),
    event_timestamp BIGINT,
    datasource_id VARCHAR(100),
    received_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_starrocks_query_history_datasource_id ON argus_collector_starrocks_query_history USING btree (datasource_id);
CREATE INDEX IF NOT EXISTS idx_starrocks_query_history_query_id ON argus_collector_starrocks_query_history USING btree (query_id);
CREATE INDEX IF NOT EXISTS idx_starrocks_query_history_username ON argus_collector_starrocks_query_history USING btree (username);

-- ---------------------------------------------------------------------------
-- Lineage - Query Lineage (per-query source→target table mapping)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_query_lineage (
    id SERIAL PRIMARY KEY,
    query_hist_id INT,
    datasource_id VARCHAR(100) NOT NULL DEFAULT '',
    source_catalog VARCHAR(128) NOT NULL DEFAULT '',
    source_table VARCHAR(512) NOT NULL,
    target_catalog VARCHAR(128) NOT NULL DEFAULT '',
    target_table VARCHAR(512) NOT NULL,
    source_dataset_id INT,
    target_dataset_id INT,
    created_at TIMESTAMPTZ DEFAULT now(),
    -- 멱등성: 엔진·카탈로그별 (source→target) 엣지는 1행으로 유지
    CONSTRAINT uq_query_lineage_edge_v2 UNIQUE (datasource_id, source_catalog, target_catalog, source_table, target_table)
);

-- 기존 설치 업그레이드용(재실행 안전): 엔진·카탈로그 컬럼을 더하고 유일 키를 엔진·카탈로그 포함으로 바꾼다.
ALTER TABLE argus_query_lineage ADD COLUMN IF NOT EXISTS datasource_id VARCHAR(100) NOT NULL DEFAULT '';
ALTER TABLE argus_query_lineage ADD COLUMN IF NOT EXISTS source_catalog VARCHAR(128) NOT NULL DEFAULT '';
ALTER TABLE argus_query_lineage ADD COLUMN IF NOT EXISTS target_catalog VARCHAR(128) NOT NULL DEFAULT '';
ALTER TABLE argus_query_lineage DROP CONSTRAINT IF EXISTS uq_query_lineage_edge;
CREATE UNIQUE INDEX IF NOT EXISTS uq_query_lineage_edge_v2 ON argus_query_lineage (datasource_id, source_catalog, target_catalog, source_table, target_table);

-- ---------------------------------------------------------------------------
-- Lineage - Column Lineage (per-query source→target column mapping)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_column_lineage (
    id SERIAL PRIMARY KEY,
    query_lineage_id INT NOT NULL,
    source_column VARCHAR(256) NOT NULL,
    target_column VARCHAR(256) NOT NULL,
    transform_type VARCHAR(64) NOT NULL DEFAULT 'DIRECT',
    -- 멱등성: 동일 query_lineage 내 (source_col→target_col) 매핑은 1행으로 유지
    CONSTRAINT uq_column_lineage_edge UNIQUE (query_lineage_id, source_column, target_column)
);

-- ---------------------------------------------------------------------------
-- Lineage - Data Pipeline (ETL/CDC/file-export pipeline registry)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_data_pipeline (
    id SERIAL PRIMARY KEY,
    pipeline_name VARCHAR(255) NOT NULL UNIQUE,
    description TEXT,
    pipeline_type VARCHAR(64) NOT NULL,
    schedule VARCHAR(100),
    owner VARCHAR(200),
    status VARCHAR(20) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Lineage - Dataset Lineage (aggregated dataset-to-dataset relationships)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_dataset_lineage (
    id SERIAL PRIMARY KEY,
    source_dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    target_dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    relation_type VARCHAR(32) NOT NULL,
    lineage_source VARCHAR(32) NOT NULL,
    pipeline_id INT REFERENCES argus_data_pipeline(id) ON DELETE SET NULL,
    description TEXT,
    created_by VARCHAR(200),
    query_count INT NOT NULL,
    last_query_id VARCHAR(256),
    last_seen_at TIMESTAMPTZ DEFAULT now(),
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (source_dataset_id, target_dataset_id, relation_type, lineage_source)
);

CREATE INDEX IF NOT EXISTS idx_dataset_lineage_pipeline ON argus_dataset_lineage USING btree (pipeline_id);
CREATE INDEX IF NOT EXISTS idx_dataset_lineage_source ON argus_dataset_lineage USING btree (source_dataset_id);
CREATE INDEX IF NOT EXISTS idx_dataset_lineage_target ON argus_dataset_lineage USING btree (target_dataset_id);

-- ---------------------------------------------------------------------------
-- Lineage - Dataset Column Mapping (cross-datasource column-level lineage)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_dataset_column_mapping (
    id SERIAL PRIMARY KEY,
    dataset_lineage_id INT NOT NULL REFERENCES argus_dataset_lineage(id) ON DELETE CASCADE,
    source_column VARCHAR(256) NOT NULL,
    target_column VARCHAR(256) NOT NULL,
    transform_type VARCHAR(64) NOT NULL,
    transform_expr VARCHAR(500),
    UNIQUE (dataset_lineage_id, source_column, target_column)
);

CREATE INDEX IF NOT EXISTS idx_dataset_column_mapping_lineage ON argus_dataset_column_mapping USING btree (dataset_lineage_id);

-- ---------------------------------------------------------------------------
-- Relationship - Column Relationship (사용 기반 컬럼 관계, 쿼리 JOIN 키 빈도)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_column_relationship (
    id SERIAL PRIMARY KEY,
    dataset_a_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    field_a VARCHAR(500) NOT NULL,
    dataset_b_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    field_b VARCHAR(500) NOT NULL,
    relation_type VARCHAR(32) NOT NULL DEFAULT 'JOIN_KEY',
    join_count INT NOT NULL DEFAULT 0,
    explicit_count INT NOT NULL DEFAULT 0,
    implicit_count INT NOT NULL DEFAULT 0,
    distinct_users INT NOT NULL DEFAULT 0,
    first_seen_at TIMESTAMPTZ DEFAULT now(),
    last_seen_at TIMESTAMPTZ DEFAULT now(),
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (dataset_a_id, field_a, dataset_b_id, field_b, relation_type)
);

CREATE INDEX IF NOT EXISTS idx_column_relationship_a ON catalog_column_relationship USING btree (dataset_a_id);
CREATE INDEX IF NOT EXISTS idx_column_relationship_b ON catalog_column_relationship USING btree (dataset_b_id);

COMMENT ON TABLE catalog_column_relationship IS '사용 기반 컬럼 관계 — 쿼리 워크로드의 JOIN 키에서 발견한 무방향 컬럼쌍(암묵 FK/조인키)';
COMMENT ON COLUMN catalog_column_relationship.dataset_a_id IS '무방향 한쪽 데이터셋(정규화 시 작은 쪽)';
COMMENT ON COLUMN catalog_column_relationship.field_a IS 'dataset_a 의 컬럼(field_path)';
COMMENT ON COLUMN catalog_column_relationship.dataset_b_id IS '무방향 다른 쪽 데이터셋';
COMMENT ON COLUMN catalog_column_relationship.field_b IS 'dataset_b 의 컬럼(field_path)';
COMMENT ON COLUMN catalog_column_relationship.relation_type IS '관계 유형: JOIN_KEY (확장: FILTER_EQ, CO_GROUP)';
COMMENT ON COLUMN catalog_column_relationship.join_count IS 'confidence — 이 관계가 등장한 쿼리 수(명시+암묵)';
COMMENT ON COLUMN catalog_column_relationship.explicit_count IS '명시적 JOIN ... ON 으로 관측된 횟수';
COMMENT ON COLUMN catalog_column_relationship.implicit_count IS '암묵 조인(WHERE 등치)으로 관측된 횟수';
COMMENT ON COLUMN catalog_column_relationship.distinct_users IS '관측된 사용자 다양성(선택)';
COMMENT ON COLUMN catalog_column_relationship.first_seen_at IS '최초 관측 시각';
COMMENT ON COLUMN catalog_column_relationship.last_seen_at IS '최근 관측 시각';

-- ---------------------------------------------------------------------------
-- Relationship Analyzer — 2단계 파이프라인(관측치 → 롤업) staging/watermark
-- relationship-analyzer(배치 잡)가 query_history 를 파싱해 관측치를 적재하고,
-- rollup 잡이 이를 집계해 catalog_column_relationship 을 재구축한다.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS relationship_observations (
    id            BIGSERIAL PRIMARY KEY,
    query_id      VARCHAR(256) NOT NULL,
    datasource_id VARCHAR(100) NOT NULL,
    a_table       VARCHAR(512) NOT NULL,
    a_col         VARCHAR(512) NOT NULL,
    b_table       VARCHAR(512) NOT NULL,
    b_col         VARCHAR(512) NOT NULL,
    kind          VARCHAR(16)  NOT NULL DEFAULT 'explicit',   -- explicit | implicit
    query_user    VARCHAR(256),
    observed_at   TIMESTAMPTZ DEFAULT now(),
    UNIQUE (query_id, a_table, a_col, b_table, b_col)         -- 멱등(재처리 무해)
);
CREATE INDEX IF NOT EXISTS idx_relobs_datasource ON relationship_observations(datasource_id);
CREATE INDEX IF NOT EXISTS idx_relobs_observed_at ON relationship_observations(observed_at);  -- 보존 기간 삭제용
COMMENT ON TABLE relationship_observations IS '쿼리에서 추출한 JOIN 키 관측치(append-only staging). rollup 이 집계.';

CREATE TABLE IF NOT EXISTS relationship_ingest_offset (
    partition_key   VARCHAR(100) PRIMARY KEY,                 -- 플랫폼: trino/hive/impala/starrocks
    last_event_id   BIGINT NOT NULL DEFAULT 0,                -- 마지막 처리한 query_history.id
    updated_at      TIMESTAMPTZ DEFAULT now()
);
COMMENT ON TABLE relationship_ingest_offset IS 'analyzer 의 query_history 처리 워터마크(파티션=플랫폼).';

CREATE TABLE IF NOT EXISTS lineage_ingest_offset (
    partition_key   VARCHAR(100) PRIMARY KEY,                 -- 플랫폼: trino/hive/impala/starrocks
    last_event_id   BIGINT NOT NULL DEFAULT 0,                -- 마지막 처리한 query_history.id
    updated_at      TIMESTAMPTZ DEFAULT now()
);
COMMENT ON TABLE lineage_ingest_offset IS 'query-service write-lineage 배치의 query_history 처리 워터마크(파티션=플랫폼).';

-- ---------------------------------------------------------------------------
-- Alert - Lineage Alert (schema change impact events)
-- ---------------------------------------------------------------------------

-- ---------------------------------------------------------------------------
-- Alert - Alert Rule (what to watch, when to trigger, who to notify)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_alert_rule (
    id SERIAL PRIMARY KEY,
    rule_name VARCHAR(255) NOT NULL,
    description TEXT,
    scope_type VARCHAR(32) NOT NULL,
    scope_id INT,
    trigger_type VARCHAR(64) NOT NULL,
    trigger_config TEXT DEFAULT '{}',
    severity_override VARCHAR(16),
    channels VARCHAR(200) NOT NULL DEFAULT 'IN_APP',
    notify_owners VARCHAR(5) NOT NULL DEFAULT 'true',
    webhook_url VARCHAR(500),
    subscribers VARCHAR(2000),
    is_active VARCHAR(5) NOT NULL DEFAULT 'true',
    created_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_alert_rule_scope ON argus_alert_rule (scope_type, scope_id);
CREATE INDEX IF NOT EXISTS idx_alert_rule_active ON argus_alert_rule (is_active);

-- ---------------------------------------------------------------------------
-- Alert - Lineage Alert (schema change impact events)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_lineage_alert (
    id SERIAL PRIMARY KEY,
    alert_type VARCHAR(32) NOT NULL,
    severity VARCHAR(16) NOT NULL,
    source_dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    affected_dataset_id INT REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    lineage_id INT REFERENCES argus_dataset_lineage(id) ON DELETE SET NULL,
    rule_id INT REFERENCES argus_alert_rule(id) ON DELETE SET NULL,
    change_summary VARCHAR(500) NOT NULL,
    change_detail TEXT,
    status VARCHAR(20) NOT NULL,
    resolved_by VARCHAR(200),
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_lineage_alert_affected ON argus_lineage_alert USING btree (affected_dataset_id);
CREATE INDEX IF NOT EXISTS idx_lineage_alert_source ON argus_lineage_alert USING btree (source_dataset_id);
CREATE INDEX IF NOT EXISTS idx_lineage_alert_status ON argus_lineage_alert USING btree (status);
CREATE INDEX IF NOT EXISTS idx_lineage_alert_rule ON argus_lineage_alert USING btree (rule_id);

-- ---------------------------------------------------------------------------
-- Alert - Notification Log (delivery records)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_alert_notification (
    id SERIAL PRIMARY KEY,
    alert_id INT NOT NULL REFERENCES argus_lineage_alert(id) ON DELETE CASCADE,
    channel VARCHAR(32) NOT NULL,
    recipient VARCHAR(200) NOT NULL,
    sent_at TIMESTAMPTZ DEFAULT now(),
    status VARCHAR(20) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_alert_notification_alert ON argus_alert_notification USING btree (alert_id);

-- 사용자별 받은 알림(내 알림) — 댓글 멘션(TODO-081), 알림 규칙이 그 사용자에게 보낸 알림(TODO-159)
CREATE TABLE IF NOT EXISTS argus_user_notification (
    id SERIAL PRIMARY KEY,
    recipient VARCHAR(100) NOT NULL,
    kind VARCHAR(32) NOT NULL,
    title VARCHAR(500) NOT NULL,
    link VARCHAR(1000),
    actor VARCHAR(200),
    source_type VARCHAR(50),
    source_id VARCHAR(255),
    created_at TIMESTAMPTZ DEFAULT now(),
    read_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_user_notification_recipient ON argus_user_notification USING btree (recipient, read_at);

-- ---------------------------------------------------------------------------
-- Data Standard - Dictionary (표준 사전)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_dictionary (
    id SERIAL PRIMARY KEY,
    dict_name VARCHAR(200) NOT NULL UNIQUE,
    description TEXT,
    version VARCHAR(50),
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    effective_date DATE,
    expiry_date DATE,
    created_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Data Standard - Word (표준 단어)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_word (
    id SERIAL PRIMARY KEY,
    dictionary_id INT NOT NULL REFERENCES catalog_standard_dictionary(id) ON DELETE CASCADE,
    word_name VARCHAR(100) NOT NULL,
    word_english VARCHAR(100) NOT NULL,
    word_abbr VARCHAR(50) NOT NULL,
    description TEXT,
    word_type VARCHAR(20) NOT NULL DEFAULT 'GENERAL',
    is_forbidden VARCHAR(5) DEFAULT 'false',
    synonym_group_id INT,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (dictionary_id, word_name)
);

CREATE INDEX IF NOT EXISTS idx_std_word_dict ON catalog_standard_word (dictionary_id);
CREATE INDEX IF NOT EXISTS idx_std_word_type ON catalog_standard_word (word_type);

-- ---------------------------------------------------------------------------
-- Data Standard - Code Group (코드 그룹)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_code_group (
    id SERIAL PRIMARY KEY,
    dictionary_id INT NOT NULL REFERENCES catalog_standard_dictionary(id) ON DELETE CASCADE,
    group_name VARCHAR(200) NOT NULL,
    group_english VARCHAR(200),
    description TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (dictionary_id, group_name)
);

-- ---------------------------------------------------------------------------
-- Data Standard - Code Value (코드 값)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_code_value (
    id SERIAL PRIMARY KEY,
    code_group_id INT NOT NULL REFERENCES catalog_code_group(id) ON DELETE CASCADE,
    code_value VARCHAR(100) NOT NULL,
    code_name VARCHAR(200) NOT NULL,
    code_english VARCHAR(200),
    description TEXT,
    sort_order INT NOT NULL DEFAULT 0,
    is_active VARCHAR(5) DEFAULT 'true',
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (code_group_id, code_value)
);

CREATE INDEX IF NOT EXISTS idx_code_value_group ON catalog_code_value (code_group_id);

-- ---------------------------------------------------------------------------
-- Data Standard - Domain (표준 도메인)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_domain (
    id SERIAL PRIMARY KEY,
    dictionary_id INT NOT NULL REFERENCES catalog_standard_dictionary(id) ON DELETE CASCADE,
    domain_name VARCHAR(100) NOT NULL,
    domain_group VARCHAR(100),
    data_type VARCHAR(50) NOT NULL,
    data_length INT,
    data_precision INT,
    data_scale INT,
    description TEXT,
    code_group_id INT REFERENCES catalog_code_group(id) ON DELETE SET NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (dictionary_id, domain_name)
);

CREATE INDEX IF NOT EXISTS idx_std_domain_dict ON catalog_standard_domain (dictionary_id);

-- ---------------------------------------------------------------------------
-- Data Standard - Term (표준 용어)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_term (
    id SERIAL PRIMARY KEY,
    dictionary_id INT NOT NULL REFERENCES catalog_standard_dictionary(id) ON DELETE CASCADE,
    term_name VARCHAR(200) NOT NULL,
    term_english VARCHAR(200) NOT NULL,
    term_abbr VARCHAR(100) NOT NULL,
    physical_name VARCHAR(100) NOT NULL,
    domain_id INT REFERENCES catalog_standard_domain(id) ON DELETE SET NULL,
    description TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    created_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (dictionary_id, term_name)
);

CREATE INDEX IF NOT EXISTS idx_std_term_dict ON catalog_standard_term (dictionary_id);
CREATE INDEX IF NOT EXISTS idx_std_term_physical ON catalog_standard_term (physical_name);

-- ---------------------------------------------------------------------------
-- Data Standard - Term Words (용어 구성 단어)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_term_words (
    id SERIAL PRIMARY KEY,
    term_id INT NOT NULL REFERENCES catalog_standard_term(id) ON DELETE CASCADE,
    word_id INT NOT NULL REFERENCES catalog_standard_word(id) ON DELETE CASCADE,
    ordinal INT NOT NULL,
    UNIQUE (term_id, word_id, ordinal)
);

CREATE INDEX IF NOT EXISTS idx_std_term_words_term ON catalog_standard_term_words (term_id);

-- ---------------------------------------------------------------------------
-- Data Standard - Term-Column Mapping (표준 용어 ↔ 실제 컬럼 매핑)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_term_column_mapping (
    id SERIAL PRIMARY KEY,
    term_id INT NOT NULL REFERENCES catalog_standard_term(id) ON DELETE CASCADE,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    schema_id INT NOT NULL REFERENCES catalog_dataset_schemas(id) ON DELETE CASCADE,
    mapping_type VARCHAR(20) NOT NULL DEFAULT 'MATCHED',
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (term_id, schema_id)
);

CREATE INDEX IF NOT EXISTS idx_term_col_mapping_term ON catalog_term_column_mapping (term_id);
CREATE INDEX IF NOT EXISTS idx_term_col_mapping_dataset ON catalog_term_column_mapping (dataset_id);

-- ---------------------------------------------------------------------------
-- Data Standard - Change Log (변경 이력)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_change_log (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(20) NOT NULL,
    entity_id INT NOT NULL,
    change_type VARCHAR(20) NOT NULL,
    field_name VARCHAR(100),
    old_value TEXT,
    new_value TEXT,
    changed_by VARCHAR(200),
    changed_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_std_change_log_entity ON catalog_standard_change_log (entity_type, entity_id);

-- ---------------------------------------------------------------------------
-- Data Quality - Profile (column-level statistics)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_data_profile (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    row_count BIGINT NOT NULL DEFAULT 0,
    profile_json TEXT NOT NULL DEFAULT '[]',
    profiled_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_data_profile_dataset ON catalog_data_profile (dataset_id);

-- ---------------------------------------------------------------------------
-- Data Quality - Rule (quality check definitions)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_quality_rule (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    rule_name VARCHAR(255) NOT NULL,
    check_type VARCHAR(50) NOT NULL,
    column_name VARCHAR(256),
    expected_value TEXT,
    threshold DECIMAL(5,2) DEFAULT 100.00,
    severity VARCHAR(16) NOT NULL DEFAULT 'WARNING',
    is_active VARCHAR(5) NOT NULL DEFAULT 'true',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_quality_rule_dataset ON catalog_quality_rule (dataset_id);

-- ---------------------------------------------------------------------------
-- Data Quality - Result (check execution results)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_quality_result (
    id SERIAL PRIMARY KEY,
    rule_id INT NOT NULL REFERENCES catalog_quality_rule(id) ON DELETE CASCADE,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    passed VARCHAR(5) NOT NULL,
    actual_value TEXT,
    detail TEXT,
    checked_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_quality_result_rule ON catalog_quality_result (rule_id);
CREATE INDEX IF NOT EXISTS idx_quality_result_dataset ON catalog_quality_result (dataset_id);

-- ---------------------------------------------------------------------------
-- Data Quality - Score (aggregated quality score history)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_quality_score (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    score DECIMAL(5,2) NOT NULL DEFAULT 0,
    total_rules INT NOT NULL DEFAULT 0,
    passed_rules INT NOT NULL DEFAULT 0,
    warning_rules INT NOT NULL DEFAULT 0,
    failed_rules INT NOT NULL DEFAULT 0,
    scored_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_quality_score_dataset ON catalog_quality_score (dataset_id);

-- ---------------------------------------------------------------------------
-- Dataset Embeddings (semantic search)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_dataset_embeddings (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL UNIQUE REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    embedding vector(384) NOT NULL,
    source_text TEXT NOT NULL,
    model_name VARCHAR(200) NOT NULL,
    provider VARCHAR(50) NOT NULL,
    dimension INT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_dataset_embeddings_ivfflat
    ON catalog_dataset_embeddings
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

-- ---------------------------------------------------------------------------
-- Entity Embeddings (semantic search — 용어집/AI Agent/API, 다형)
--   FK 대상이 엔티티별로 달라 CASCADE 불가 → 삭제는 서비스 delete 경로에서 수행.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_entity_embeddings (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(30) NOT NULL,
    entity_id INT NOT NULL,
    embedding vector(384) NOT NULL,
    source_text TEXT NOT NULL,
    model_name VARCHAR(200) NOT NULL,
    provider VARCHAR(50) NOT NULL,
    dimension INT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (entity_type, entity_id)
);

CREATE INDEX IF NOT EXISTS idx_entity_embeddings_ivfflat
    ON catalog_entity_embeddings
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

-- ---------------------------------------------------------------------------
-- AI Metadata Generation
-- ---------------------------------------------------------------------------

-- Add PII type column to dataset schemas
ALTER TABLE catalog_dataset_schemas ADD COLUMN IF NOT EXISTS pii_type VARCHAR(50);

-- Logical(display) name 컬럼 — physical name 과 분리된 표시용 라벨.
-- Dataset: 예) physical "REGION" → display "지역"
-- DatasetSchema: 예) physical "customer_no" → display "고객번호"
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS display_name VARCHAR(255);
ALTER TABLE catalog_dataset_schemas ADD COLUMN IF NOT EXISTS display_name VARCHAR(255);

-- AI generation log for audit, preview/apply workflow, and cost tracking
CREATE TABLE IF NOT EXISTS catalog_ai_generation_log (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(20) NOT NULL,
    entity_id INT NOT NULL,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    field_name VARCHAR(500),
    generation_type VARCHAR(30) NOT NULL,
    generated_text TEXT NOT NULL,
    applied BOOLEAN DEFAULT FALSE,
    provider VARCHAR(50) NOT NULL,
    model VARCHAR(100) NOT NULL,
    prompt_tokens INT,
    completion_tokens INT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_ai_gen_log_dataset ON catalog_ai_generation_log (dataset_id);
CREATE INDEX IF NOT EXISTS idx_ai_gen_log_applied ON catalog_ai_generation_log (applied);

-- AI 어시스턴트 답변 평가(👍/👎) — 답변 하나에 사용자당 한 건 (TODO-068)
CREATE TABLE IF NOT EXISTS catalog_ai_assistant_feedback (
    id SERIAL PRIMARY KEY,
    user_sub VARCHAR(200) NOT NULL,
    username VARCHAR(200),
    conversation_id VARCHAR(100),
    answer_id VARCHAR(64) NOT NULL,
    rating SMALLINT NOT NULL,
    comment TEXT,
    question TEXT,
    answer TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_ai_assistant_feedback_answer UNIQUE (user_sub, answer_id)
);

CREATE INDEX IF NOT EXISTS idx_ai_assistant_feedback_created ON catalog_ai_assistant_feedback (created_at);

COMMENT ON TABLE catalog_ai_assistant_feedback IS 'AI 어시스턴트 답변 평가 (👍/👎)';
COMMENT ON COLUMN catalog_ai_assistant_feedback.user_sub IS '평가한 사용자 (토큰 sub)';
COMMENT ON COLUMN catalog_ai_assistant_feedback.username IS '평가한 사용자 이름';
COMMENT ON COLUMN catalog_ai_assistant_feedback.conversation_id IS '대화 ID';
COMMENT ON COLUMN catalog_ai_assistant_feedback.answer_id IS '화면이 답변마다 만든 식별자';
COMMENT ON COLUMN catalog_ai_assistant_feedback.rating IS '평가 (1 = 좋음, -1 = 나쁨)';
COMMENT ON COLUMN catalog_ai_assistant_feedback.comment IS '의견';
COMMENT ON COLUMN catalog_ai_assistant_feedback.question IS '질문 (앞 2,000자)';
COMMENT ON COLUMN catalog_ai_assistant_feedback.answer IS '답변 (앞 8,000자)';

-- ---------------------------------------------------------------------------
-- 테이블 한글 설명 (psql ``\d+ <table>`` 또는 메타데이터 조회 시 노출)
-- ORM 의 docstring/주석과 동일한 의미를 DB 메타에도 남겨 두기 위함.
-- ---------------------------------------------------------------------------

COMMENT ON TABLE catalog_datasources IS '카탈로그가 연결되는 외부 데이터 플랫폼 레지스트리';
COMMENT ON TABLE catalog_datasource_configurations IS '플랫폼별 접속·인증·옵션 설정 (JDBC URL, 자격 증명 등)';
COMMENT ON TABLE catalog_datasets IS '데이터셋 본체 — 플랫폼·이름·소유자·라이프사이클 상태';
COMMENT ON COLUMN catalog_datasets.summary IS '한 줄 요약 (목록·검색·대시보드 카드 노출용, 최대 200자)';
COMMENT ON COLUMN catalog_datasets.description IS '데이터셋 상세 설명 (리치 텍스트 / 마크다운 본문)';
COMMENT ON TABLE catalog_dataset_properties IS '데이터셋 부가 속성(key/value)';
COMMENT ON TABLE catalog_dataset_schemas IS '데이터셋의 컬럼 스키마 (현재 시점)';
COMMENT ON TABLE catalog_schema_snapshots IS '스키마 변경 이력 — 시점별 전체 스냅샷';
COMMENT ON TABLE argus_schema_registry_version IS '스키마 레지스트리 버전 — 데이터셋 Avro 본문 지문마다 한 행(id = Confluent 스키마 id)';
COMMENT ON TABLE catalog_tags IS '태그 마스터(이름·색상·설명)';
COMMENT ON TABLE catalog_dataset_tags IS '데이터셋 ↔ 태그 매핑';
COMMENT ON TABLE catalog_glossary_terms IS '용어집 항목';
COMMENT ON TABLE catalog_dataset_glossary_terms IS '데이터셋 ↔ 용어집 매핑';
COMMENT ON TABLE catalog_owners IS '데이터셋 소유자(사람·팀)';
COMMENT ON TABLE catalog_datasource_data_types IS '플랫폼별 지원 데이터 타입 메타';
COMMENT ON TABLE catalog_datasource_table_types IS '플랫폼별 지원 테이블 타입(테이블/뷰/머터리얼라이즈드 등)';
COMMENT ON TABLE catalog_datasource_storage_formats IS '플랫폼별 지원 저장 포맷(Parquet/ORC 등)';
COMMENT ON TABLE catalog_datasource_features IS '플랫폼별 지원 기능 플래그';
COMMENT ON TABLE argus_users IS '로컬 인증 사용자 계정';
COMMENT ON TABLE argus_roles IS '권한 역할 정의';
COMMENT ON TABLE argus_api_key IS 'API 키 — 프로그램용 장기 자격(평문 없이 SHA-256 해시, 폐기도 행 유지)';
COMMENT ON TABLE argus_user_preferences IS '사용자별 UI 환경 설정(아바타 등) — 토큰 sub 키로 로컬·Keycloak 인증 공용';
COMMENT ON TABLE catalog_registered_models IS 'MLflow 모델 레지스트리 — 등록 모델';
COMMENT ON TABLE catalog_model_versions IS 'MLflow 모델 버전 (PENDING_REGISTRATION → READY / FAILED_REGISTRATION)';
COMMENT ON TABLE catalog_model_dataset_lineage IS '모델 ↔ 학습/평가 데이터셋 리니지';
COMMENT ON TABLE catalog_model_metrics IS '모델 버전별 성능 지표(accuracy, f1 등)';
COMMENT ON TABLE catalog_model_card IS '모델 카드 — 목적·성능·한계·라이선스 등 거버넌스 문서';
COMMENT ON TABLE catalog_models IS 'MLflow 산출 메타데이터(predict_fn, sklearn_version 등)';
COMMENT ON TABLE catalog_model_download_log IS 'MLflow 모델 다운로드 이벤트 로그';
COMMENT ON TABLE catalog_oci_models IS 'OCI 모델 허브 — 모델 본체 (HuggingFace 스타일)';
COMMENT ON TABLE catalog_oci_model_versions IS 'OCI 모델 허브 — 버전별 아티팩트 + OCI manifest';
COMMENT ON TABLE catalog_oci_model_tags IS 'OCI 모델 ↔ 태그 매핑 (catalog_tags 재사용)';
COMMENT ON TABLE catalog_oci_model_lineage IS 'OCI 모델 — 학습 데이터·부모 모델 등 외부 자원 관계';
COMMENT ON TABLE catalog_oci_model_download_log IS 'OCI 모델 다운로드 이벤트 로그';
COMMENT ON TABLE catalog_comments IS '댓글 — 데이터셋·모델 등 엔티티에 공통으로 달리는 본문';
COMMENT ON TABLE catalog_configuration IS '시스템 전역 설정(key/value)';
COMMENT ON TABLE argus_collector_hive_query_history IS '외부 Hive 엔진 쿼리 히스토리 (collector 가 적재)';
COMMENT ON TABLE argus_collector_impala_query_history IS '외부 Impala 엔진 쿼리 히스토리 (collector 가 적재)';
COMMENT ON TABLE argus_collector_trino_query_history IS '외부 Trino 엔진 쿼리 히스토리 (collector 가 적재)';
COMMENT ON TABLE argus_collector_starrocks_query_history IS '외부 StarRocks 엔진 쿼리 히스토리 (collector 가 적재)';
COMMENT ON TABLE argus_query_lineage IS '쿼리 단위 source → target 테이블 매핑';
COMMENT ON TABLE argus_column_lineage IS '쿼리 단위 source → target 컬럼 매핑';
COMMENT ON TABLE argus_data_pipeline IS 'ETL/CDC/파일-export 등 외부 파이프라인 레지스트리';
COMMENT ON TABLE argus_dataset_lineage IS '집계된 데이터셋 ↔ 데이터셋 관계 (lineage)';
COMMENT ON TABLE argus_dataset_column_mapping IS '크로스 플랫폼 컬럼-레벨 lineage';
COMMENT ON TABLE argus_alert_rule IS '알림 규칙 — 감시 대상 + 트리거 조건 + 알림 채널 설정';
COMMENT ON TABLE argus_lineage_alert IS '스키마 변경 영향 알림';
COMMENT ON TABLE argus_alert_notification IS '알림 전달 기록 (IN_APP / WEBHOOK / EMAIL)';
COMMENT ON TABLE argus_user_notification IS '사용자별 받은 알림(내 알림) — 댓글 멘션 · 알림 규칙 알림, read_at NULL 이면 읽지 않음';
COMMENT ON TABLE catalog_standard_dictionary IS '표준 사전 — 단어·도메인·코드·용어를 묶는 상위 그룹';
COMMENT ON TABLE catalog_standard_word IS '표준 단어 (영문/한글 명칭·약어)';
COMMENT ON TABLE catalog_code_group IS '코드 그룹 (예: 거래 상태)';
COMMENT ON TABLE catalog_code_value IS '코드 값 (예: PENDING, COMPLETED)';
COMMENT ON TABLE catalog_standard_domain IS '표준 도메인 — 논리 데이터 타입';
COMMENT ON TABLE catalog_standard_term IS '표준 용어 — 단어 조합으로 만든 컬럼명 후보';
COMMENT ON TABLE catalog_standard_term_words IS '표준 용어 ↔ 구성 단어 매핑';
COMMENT ON TABLE catalog_term_column_mapping IS '표준 용어 ↔ 실제 데이터셋 컬럼 매핑';
COMMENT ON TABLE catalog_standard_change_log IS '표준 단어/도메인/용어/코드의 변경 이력';
COMMENT ON TABLE catalog_data_profile IS '데이터 프로파일링 결과 (Method A/B 산출 통계)';
COMMENT ON TABLE catalog_quality_rule IS '데이터 품질 규칙';
COMMENT ON TABLE catalog_quality_result IS '품질 검사 실행 결과';
COMMENT ON TABLE catalog_quality_score IS '데이터셋별 품질 점수';
COMMENT ON TABLE catalog_dataset_embeddings IS '데이터셋 메타데이터 임베딩 (시맨틱 검색용)';
COMMENT ON TABLE catalog_entity_embeddings IS '용어집/AI Agent/API 임베딩 (시맨틱 검색용, 다형)';
COMMENT ON TABLE catalog_ai_generation_log IS 'AI 생성 호출 이력 (설명/태그/PII 자동 생성)';

-- ============================================================================
-- AI Agent 카탈로그 (catalog_ai_agents 및 서브리소스)
-- 설계: design/ai-agent-catalog.md (통합 메타데이터 모델 G1~G12)
-- ============================================================================

CREATE TABLE IF NOT EXISTS catalog_ai_agents (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    urn VARCHAR(500) NOT NULL UNIQUE,
    display_name VARCHAR(255),
    description TEXT,
    version VARCHAR(50) NOT NULL DEFAULT '0.1.0',
    status VARCHAR(20) NOT NULL DEFAULT 'draft',
    owner_email VARCHAR(200),
    department VARCHAR(200),
    category VARCHAR(100),
    base_model VARCHAR(255),
    base_model_ref INT REFERENCES catalog_registered_models(id) ON DELETE SET NULL,
    model_provider VARCHAR(100),
    framework VARCHAR(100),
    execution_policy VARCHAR(50),
    max_steps INT,
    memory_type VARCHAR(30),
    is_multi_agent BOOLEAN NOT NULL DEFAULT FALSE,
    endpoint VARCHAR(1000),
    protocol VARCHAR(30),
    invocation_method VARCHAR(30),
    auth_method VARCHAR(50),
    pii_handling VARCHAR(30),
    data_residency VARCHAR(100),
    budget_limit NUMERIC(12, 4),
    hitl_required BOOLEAN NOT NULL DEFAULT FALSE,
    audit_log_ref VARCHAR(500),
    latency_p50 INT,
    latency_p95 INT,
    error_rate NUMERIC(5, 4),
    avg_token_usage INT,
    cost_per_call NUMERIC(12, 6),
    reputation_score NUMERIC(5, 2),
    capabilities JSONB,
    input_schema JSONB,
    output_schema JSONB,
    supported_languages JSONB,
    use_cases JSONB,
    limitations JSONB,
    inference_params JSONB,
    guardrails JSONB,
    rag_config JSONB,
    network_allowlist JSONB,
    dlp_policies JSONB,
    hitl_config JSONB,
    sub_agents JSONB,
    tags JSONB,
    usage_count INT NOT NULL DEFAULT 0,
    last_invoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    created_by VARCHAR(200),
    updated_by VARCHAR(200)
);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_versions (
    id SERIAL PRIMARY KEY,
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    version VARCHAR(50) NOT NULL,
    source VARCHAR(1000),
    system_prompt TEXT,
    changelog TEXT,
    status VARCHAR(30) NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ DEFAULT now(),
    created_by VARCHAR(200),
    UNIQUE (agent_id, version)
);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_tools (
    id SERIAL PRIMARY KEY,
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    name VARCHAR(200) NOT NULL,
    description TEXT,
    tool_schema JSONB,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_mcp_servers (
    id SERIAL PRIMARY KEY,
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    name VARCHAR(200) NOT NULL,
    url VARCHAR(1000),
    auth_method VARCHAR(50),
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_lineage (
    id SERIAL PRIMARY KEY,
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    target_type VARCHAR(20) NOT NULL DEFAULT 'agent',
    target_ref VARCHAR(500) NOT NULL,
    relation VARCHAR(20) NOT NULL DEFAULT 'depends_on',
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

COMMENT ON TABLE catalog_ai_agents IS 'AI 에이전트 카탈로그 메인 엔티티 (식별/모델/실행/거버넌스/관측)';
COMMENT ON TABLE catalog_ai_agent_versions IS '에이전트 사양 버전 이력 (system_prompt 스냅샷)';
COMMENT ON TABLE catalog_ai_agent_tools IS '에이전트 호출 가능 도구 + 스키마';
COMMENT ON TABLE catalog_ai_agent_mcp_servers IS '에이전트 연결 MCP 서버';
COMMENT ON TABLE catalog_ai_agent_lineage IS '에이전트 ↔ 에이전트/모델/데이터셋 의존 관계';

-- ---- AI Agent 평가/미터링 (Phase 2) ----

CREATE TABLE IF NOT EXISTS catalog_ai_agent_evals (
    id SERIAL PRIMARY KEY,
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    version VARCHAR(50),
    eval_type VARCHAR(50) NOT NULL,
    metric_key VARCHAR(100) NOT NULL,
    metric_value NUMERIC(10, 4) NOT NULL,
    dataset_ref VARCHAR(500),
    passed BOOLEAN,
    notes TEXT,
    evaluated_at TIMESTAMPTZ DEFAULT now(),
    created_by VARCHAR(200)
);
CREATE INDEX IF NOT EXISTS idx_ai_agent_evals_agent ON catalog_ai_agent_evals(agent_id);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_invocation_log (
    id BIGSERIAL PRIMARY KEY,
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    invoked_at TIMESTAMPTZ DEFAULT now(),
    consumer VARCHAR(200),
    status VARCHAR(20) NOT NULL DEFAULT 'success',
    error_type VARCHAR(100),
    latency_ms INT,
    input_tokens INT,
    output_tokens INT,
    cost NUMERIC(12, 6),
    session_id VARCHAR(200)
);
-- id 는 BIGINT — 계속 쌓이는 기록이라 32비트 번호는 초당 수백 건이면 몇 달 만에 바닥난다(DEF-AGT-005).
-- 예전 설치(SERIAL)는 아래 두 문장이 바꾼다. 이미 BIGINT 면 아무 일도 하지 않는다. 처음 바꿀 때는 표를 다시 쓰므로
-- 행이 많으면 그동안 수집이 기다린다(백만 행에 수 초~수십 초) — 업그레이드는 수집을 멈춘 시간에 한다.
ALTER TABLE catalog_ai_agent_invocation_log ALTER COLUMN id TYPE BIGINT;
ALTER SEQUENCE IF EXISTS catalog_ai_agent_invocation_log_id_seq AS BIGINT;
CREATE INDEX IF NOT EXISTS idx_ai_agent_invlog_agent ON catalog_ai_agent_invocation_log(agent_id);
CREATE INDEX IF NOT EXISTS idx_ai_agent_invlog_time ON catalog_ai_agent_invocation_log(invoked_at);
-- 보존 기간 정리(에이전트별 오래된 행)
CREATE INDEX IF NOT EXISTS idx_ai_agent_invlog_agent_time ON catalog_ai_agent_invocation_log(agent_id, invoked_at);

-- 호출 미터링 일 단위 누적 — 수집은 원장에 넣고 여기에 더하기만 한다(app.agents.metering)
CREATE TABLE IF NOT EXISTS catalog_ai_agent_invocation_daily (
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    day DATE NOT NULL,
    consumer VARCHAR(200) NOT NULL DEFAULT '',
    shard SMALLINT NOT NULL DEFAULT 0,
    total_count BIGINT NOT NULL DEFAULT 0,
    success_count BIGINT NOT NULL DEFAULT 0,
    input_tokens BIGINT NOT NULL DEFAULT 0,
    output_tokens BIGINT NOT NULL DEFAULT 0,
    cost NUMERIC(18, 6) NOT NULL DEFAULT 0,
    latency_count BIGINT NOT NULL DEFAULT 0,
    latency_sum BIGINT NOT NULL DEFAULT 0,
    last_invoked_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    PRIMARY KEY (agent_id, day, consumer, shard)
);
CREATE INDEX IF NOT EXISTS idx_ai_agent_invdaily_updated ON catalog_ai_agent_invocation_daily(updated_at);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_invocation_latency (
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    day DATE NOT NULL,
    bucket SMALLINT NOT NULL,
    shard SMALLINT NOT NULL DEFAULT 0,
    count BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (agent_id, day, bucket, shard)
);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_metering_state (
    name VARCHAR(50) PRIMARY KEY,
    value BIGINT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ
);
-- 업그레이드 전에 쌓인 원장을 누적 표로 옮길 범위 — 처음 적용할 때 한 번만 기록된다(이후 재실행은 그대로 둔다)
INSERT INTO catalog_ai_agent_metering_state (name, value, updated_at)
SELECT 'backfill_upto', COALESCE(MAX(id), 0), now() FROM catalog_ai_agent_invocation_log
ON CONFLICT (name) DO NOTHING;
INSERT INTO catalog_ai_agent_metering_state (name, value, updated_at) VALUES ('backfill_done', 0, now())
ON CONFLICT (name) DO NOTHING;

-- 정책 번들 변경 세대 (한 행) — 정책 받기 캐시(app.agents.policy_cache)
CREATE TABLE IF NOT EXISTS catalog_policy_epoch (
    id INT PRIMARY KEY,
    epoch BIGINT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ
);
INSERT INTO catalog_policy_epoch (id, epoch, updated_at) VALUES (1, 0, now()) ON CONFLICT (id) DO NOTHING;
-- DDL 을 다시 적용하면(업그레이드) 캐시된 번들을 모두 다시 만들게 한다
UPDATE catalog_policy_epoch SET epoch = epoch + 1, updated_at = now() WHERE id = 1;

COMMENT ON TABLE catalog_ai_agent_invocation_daily IS '에이전트 호출 미터링 일 단위 누적 ((에이전트, 일(UTC), 소비자)별 합계)';
COMMENT ON TABLE catalog_ai_agent_invocation_latency IS '에이전트 호출 지연 히스토그램 일 단위 누적 ((에이전트, 일, 구간)별 호출 수)';
COMMENT ON TABLE catalog_ai_agent_metering_state IS '에이전트 미터링 작업 상태 (일괄 집계 진행 위치·관측 캐시 갱신 기준)';
COMMENT ON TABLE catalog_policy_epoch IS '정책 번들 변경 세대 (정책에 영향을 주는 변경이 커밋될 때마다 1 증가)';

COMMENT ON TABLE catalog_ai_agent_evals IS '에이전트 평가 결과 (정확도/성공률/환각/안전 등)';
COMMENT ON TABLE catalog_ai_agent_invocation_log IS '에이전트 호출 미터링 원장 (토큰/비용/지연/성공여부)';

-- ---- AI Agent 집행 훅 이벤트 (Phase 3 연동 인터페이스) ----

CREATE TABLE IF NOT EXISTS catalog_ai_agent_hook_events (
    id BIGSERIAL PRIMARY KEY,
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    occurred_at TIMESTAMPTZ DEFAULT now(),
    stage VARCHAR(20) NOT NULL,
    decision VARCHAR(30) NOT NULL,
    action_type VARCHAR(50),
    target VARCHAR(500),
    policy_ref VARCHAR(100),
    reason TEXT,
    session_id VARCHAR(200),
    consumer VARCHAR(200),
    event_metadata JSONB
);
-- id 는 BIGINT — 계속 쌓이는 기록이라 32비트 번호는 초당 수백 건이면 몇 달 만에 바닥난다(DEF-AGT-005).
-- 예전 설치(SERIAL)는 아래 두 문장이 바꾼다. 이미 BIGINT 면 아무 일도 하지 않는다. 처음 바꿀 때는 표를 다시 쓰므로
-- 행이 많으면 그동안 수집이 기다린다(백만 행에 수 초~수십 초) — 업그레이드는 수집을 멈춘 시간에 한다.
ALTER TABLE catalog_ai_agent_hook_events ALTER COLUMN id TYPE BIGINT;
ALTER SEQUENCE IF EXISTS catalog_ai_agent_hook_events_id_seq AS BIGINT;
CREATE INDEX IF NOT EXISTS idx_ai_agent_hook_agent ON catalog_ai_agent_hook_events(agent_id);
CREATE INDEX IF NOT EXISTS idx_ai_agent_hook_time ON catalog_ai_agent_hook_events(occurred_at);
-- 에이전트별 최신순 조회 · 보존 기간 정리
CREATE INDEX IF NOT EXISTS idx_ai_agent_hook_agent_time ON catalog_ai_agent_hook_events(agent_id, occurred_at);

COMMENT ON TABLE catalog_ai_agent_hook_events IS '외부 Execution Plane이 보고한 집행 훅 이벤트 감사 로그 (egress 차단/PII 마스킹/HITL 등)';

-- ===========================================================================
-- 보충 스키마 — ORM 모델 대비 누락분 (API 카탈로그 / 변경관리 / 조직·시스템·분류 등)
-- 라이브 스키마(Base.metadata.create_all) 기준으로 생성. reconcile_schema() 보정분 포함.
-- ===========================================================================

CREATE TABLE IF NOT EXISTS argus_change_request (
    id SERIAL PRIMARY KEY,
    cr_code VARCHAR(32) NOT NULL UNIQUE,
    title VARCHAR(500) NOT NULL,
    description TEXT,
    dataset_id INTEGER NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    change_type VARCHAR(32) NOT NULL,
    priority VARCHAR(16) NOT NULL,
    status VARCHAR(24) NOT NULL,
    schema_before TEXT,
    schema_after TEXT,
    impact_report TEXT,
    rollback_plan TEXT NOT NULL,
    business_justification TEXT NOT NULL,
    scheduled_at TIMESTAMPTZ,
    applied_at TIMESTAMPTZ,
    workflow_id VARCHAR(200),
    requested_by VARCHAR(200) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 변경 요청 코드의 연도별 일련번호(TODO-164) — 번호는 올리기만 해 지운 요청의 코드를 다시 내지 않는다.
-- 행이 없는 해는 첫 발급 때 기존 코드의 최대 번호로 만든다(백엔드가 처리 — 따로 채울 필요 없음).
CREATE TABLE IF NOT EXISTS argus_change_request_seq (
    cr_year INTEGER PRIMARY KEY,
    last_seq INTEGER NOT NULL
);
COMMENT ON TABLE argus_change_request_seq IS '변경 요청 코드(CR-YYYY-NNNN)의 연도별 일련번호 카운터 — 재발급 방지';
COMMENT ON COLUMN argus_change_request_seq.cr_year IS '코드의 연도 (UTC)';
COMMENT ON COLUMN argus_change_request_seq.last_seq IS '마지막으로 발급한 일련번호';

CREATE TABLE IF NOT EXISTS argus_change_approval_step (
    id SERIAL PRIMARY KEY,
    cr_id INTEGER NOT NULL REFERENCES argus_change_request(id) ON DELETE CASCADE,
    step_order INTEGER NOT NULL,
    approver VARCHAR(200) NOT NULL,
    role VARCHAR(64),
    decision VARCHAR(16),
    comment TEXT,
    decided_at TIMESTAMPTZ,
    delegated_to VARCHAR(200),
    due_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (cr_id, step_order)
);

CREATE TABLE IF NOT EXISTS argus_change_consumer (
    id SERIAL PRIMARY KEY,
    dataset_id INTEGER NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    consumer_name VARCHAR(200) NOT NULL,
    consumer_type VARCHAR(32) NOT NULL,
    usage VARCHAR(64),
    criticality VARCHAR(16) NOT NULL,
    contact_emails VARCHAR(2000),
    webhook_url VARCHAR(500),
    slack_channel VARCHAR(200),
    auto_detected BOOLEAN NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (dataset_id, consumer_name)
);

CREATE TABLE IF NOT EXISTS argus_change_referrer (
    id SERIAL PRIMARY KEY,
    cr_id INTEGER NOT NULL REFERENCES argus_change_request(id) ON DELETE CASCADE,
    name VARCHAR(200),
    email VARCHAR(300),
    channel VARCHAR(16) NOT NULL,
    slack_target VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_argus_change_referrer_cr_id ON argus_change_referrer USING btree (cr_id);

CREATE TABLE IF NOT EXISTS argus_change_notification_log (
    id SERIAL PRIMARY KEY,
    cr_id INTEGER NOT NULL REFERENCES argus_change_request(id) ON DELETE CASCADE,
    consumer_id INTEGER REFERENCES argus_change_consumer(id) ON DELETE CASCADE,
    referrer_id INTEGER REFERENCES argus_change_referrer(id) ON DELETE CASCADE,
    recipient VARCHAR(300),
    channel VARCHAR(32) NOT NULL,
    stage VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL,
    sent_at TIMESTAMPTZ,
    acked_at TIMESTAMPTZ,
    ack_comment TEXT,
    error TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 데이터셋 이용 신청(TODO-083, design/dataset-access-request-design.md)
CREATE TABLE IF NOT EXISTS argus_access_request (
    id SERIAL PRIMARY KEY,
    req_code VARCHAR(32) NOT NULL UNIQUE,
    dataset_id INTEGER NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    requester VARCHAR(200) NOT NULL,
    access_level VARCHAR(16) NOT NULL,
    columns TEXT,
    purpose TEXT NOT NULL,
    usage VARCHAR(32) NOT NULL,
    consumer_system VARCHAR(200),
    valid_from DATE NOT NULL,
    valid_until DATE NOT NULL,
    status VARCHAR(16) NOT NULL,
    renew_of_grant_id INTEGER,
    sensitivity_snapshot VARCHAR(20),
    excluded_approvers TEXT,
    workflow_id VARCHAR(200),
    decided_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_access_request_dataset ON argus_access_request (dataset_id, status);
CREATE INDEX IF NOT EXISTS ix_access_request_requester ON argus_access_request (requester, status);
COMMENT ON TABLE argus_access_request IS '데이터셋 이용 신청 — 목적·수준·기간과 결재 상태(SUBMITTED/APPROVING/APPROVED/REJECTED/CANCELLED)';

CREATE TABLE IF NOT EXISTS argus_access_approval_step (
    id SERIAL PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES argus_access_request(id) ON DELETE CASCADE,
    step_order INTEGER NOT NULL,
    role VARCHAR(32) NOT NULL,
    candidates TEXT NOT NULL,
    quorum VARCHAR(8) NOT NULL DEFAULT 'ANY',
    decision VARCHAR(16) NOT NULL DEFAULT 'PENDING',
    decided_by VARCHAR(200),
    comment TEXT,
    conditions TEXT,
    due_at TIMESTAMPTZ,
    decided_at TIMESTAMPTZ,
    UNIQUE (request_id, step_order)
);
COMMENT ON TABLE argus_access_approval_step IS '이용 신청 결재 단계 — 단계마다 후보(JSON) 중 한 명이 결정';

CREATE TABLE IF NOT EXISTS argus_dataset_grant (
    id SERIAL PRIMARY KEY,
    dataset_id INTEGER NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    grantee VARCHAR(200) NOT NULL,
    access_level VARCHAR(16) NOT NULL,
    columns TEXT,
    valid_from DATE NOT NULL,
    valid_until DATE NOT NULL,
    status VARCHAR(24) NOT NULL,
    request_id INTEGER REFERENCES argus_access_request(id) ON DELETE SET NULL,
    consumer_id INTEGER REFERENCES argus_change_consumer(id) ON DELETE SET NULL,
    fulfilled_by VARCHAR(200),
    fulfilled_at TIMESTAMPTZ,
    fulfillment_note TEXT,
    revoked_by VARCHAR(200),
    revoked_at TIMESTAMPTZ,
    revoke_reason TEXT,
    revoke_confirmed_by VARCHAR(200),
    revoke_confirmed_at TIMESTAMPTZ,
    expiry_notice VARCHAR(8),
    created_at TIMESTAMPTZ DEFAULT now()
);
ALTER TABLE argus_dataset_grant ADD COLUMN IF NOT EXISTS revoke_confirmed_by VARCHAR(200);
ALTER TABLE argus_dataset_grant ADD COLUMN IF NOT EXISTS revoke_confirmed_at TIMESTAMPTZ;
ALTER TABLE argus_dataset_grant ADD COLUMN IF NOT EXISTS expiry_notice VARCHAR(8);
CREATE INDEX IF NOT EXISTS ix_grant_lookup ON argus_dataset_grant (grantee, dataset_id, status);
COMMENT ON TABLE argus_dataset_grant IS '데이터셋 이용 권한 대장 — 누가·무엇을·어떤 수준으로·언제까지(PENDING_FULFILLMENT/ACTIVE/EXPIRED/REVOKED)';


CREATE TABLE IF NOT EXISTS argus_permissions (
    id SERIAL PRIMARY KEY,
    kind VARCHAR(10) NOT NULL,
    perm_key VARCHAR(100) NOT NULL,
    role_id VARCHAR(50) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (kind, perm_key, role_id)
);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_status_history (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    from_status VARCHAR(20),
    to_status VARCHAR(20) NOT NULL,
    note TEXT,
    changed_by VARCHAR(200),
    changed_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_status_history_agent_id ON catalog_ai_agent_status_history USING btree (agent_id);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_status_history_changed_at ON catalog_ai_agent_status_history USING btree (changed_at);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_discoveries (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    seen_count INTEGER NOT NULL DEFAULT 1,
    invocation_count INTEGER NOT NULL DEFAULT 0,
    hook_event_count INTEGER NOT NULL DEFAULT 0,
    reported_by VARCHAR(200),
    last_consumer VARCHAR(200),
    status VARCHAR(20) NOT NULL DEFAULT 'new',
    agent_id INTEGER REFERENCES catalog_ai_agents(id) ON DELETE SET NULL,
    status_changed_by VARCHAR(200),
    status_changed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_discoveries_status ON catalog_ai_agent_discoveries USING btree (status);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_discoveries_last_seen_at ON catalog_ai_agent_discoveries USING btree (last_seen_at);
-- 24시간 새 이름 상한 검사
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_discoveries_first_seen_at ON catalog_ai_agent_discoveries USING btree (first_seen_at);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_views (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    owner_sub VARCHAR(100) NOT NULL,
    owner_name VARCHAR(200),
    shared BOOLEAN NOT NULL DEFAULT false,
    query JSON NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_views_owner_sub ON catalog_ai_agent_views USING btree (owner_sub);

CREATE TABLE IF NOT EXISTS catalog_apis (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    urn VARCHAR(500) NOT NULL UNIQUE,
    display_name VARCHAR(255),
    description TEXT,
    version VARCHAR(50) NOT NULL,
    status VARCHAR(20) NOT NULL,
    owner_email VARCHAR(200),
    department VARCHAR(200),
    category VARCHAR(100),
    protocol VARCHAR(30),
    source VARCHAR(10) NOT NULL,
    spec_format VARCHAR(20),
    base_url VARCHAR(1000),
    base_url_overridden VARCHAR(5),
    contract_text TEXT,
    contract_url VARCHAR(1000),
    certification VARCHAR(20),
    tier VARCHAR(20),
    tags JSON,
    note TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    created_by VARCHAR(200),
    updated_by VARCHAR(200)
);

CREATE TABLE IF NOT EXISTS catalog_api_alerts (
    id SERIAL PRIMARY KEY,
    api_id INTEGER NOT NULL REFERENCES catalog_apis(id) ON DELETE CASCADE,
    from_spec_id INTEGER,
    to_spec_id INTEGER,
    from_version VARCHAR(50),
    to_version VARCHAR(50),
    severity VARCHAR(16) NOT NULL,
    breaking_count INTEGER NOT NULL,
    summary VARCHAR(500) NOT NULL,
    detail TEXT,
    status VARCHAR(20) NOT NULL,
    created_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now(),
    acknowledged_by VARCHAR(200),
    acknowledged_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_catalog_api_alerts_api_id ON catalog_api_alerts USING btree (api_id);
CREATE INDEX IF NOT EXISTS ix_catalog_api_alerts_created_at ON catalog_api_alerts USING btree (created_at);

CREATE TABLE IF NOT EXISTS catalog_api_credentials (
    id SERIAL PRIMARY KEY,
    api_id INTEGER NOT NULL REFERENCES catalog_apis(id) ON DELETE CASCADE,
    scheme_name VARCHAR(100),
    label VARCHAR(200) NOT NULL,
    type VARCHAR(30) NOT NULL,
    secret TEXT NOT NULL,
    created_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_catalog_api_credentials_api_id ON catalog_api_credentials USING btree (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_endpoints (
    id SERIAL PRIMARY KEY,
    api_id INTEGER NOT NULL REFERENCES catalog_apis(id) ON DELETE CASCADE,
    method VARCHAR(40) NOT NULL,
    path VARCHAR(1000) NOT NULL,
    operation_id VARCHAR(255),
    summary TEXT,
    description TEXT,
    tags JSON,
    parameters JSON,
    request_body JSON,
    responses JSON,
    security JSON,
    extra JSON,
    sort_order INTEGER
);
CREATE INDEX IF NOT EXISTS ix_catalog_api_endpoints_api_id ON catalog_api_endpoints USING btree (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_favorites (
    id SERIAL PRIMARY KEY,
    user_key VARCHAR(200) NOT NULL,
    api_id INTEGER NOT NULL REFERENCES catalog_apis(id) ON DELETE CASCADE,
    method VARCHAR(10) NOT NULL,
    path VARCHAR(2000) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (user_key, api_id, method, path)
);
CREATE INDEX IF NOT EXISTS ix_catalog_api_favorites_api_id ON catalog_api_favorites USING btree (api_id);
CREATE INDEX IF NOT EXISTS ix_catalog_api_favorites_user_key ON catalog_api_favorites USING btree (user_key);

CREATE TABLE IF NOT EXISTS catalog_api_invocations (
    id SERIAL PRIMARY KEY,
    api_id INTEGER NOT NULL REFERENCES catalog_apis(id) ON DELETE CASCADE,
    method VARCHAR(10) NOT NULL,
    url VARCHAR(2000) NOT NULL,
    status_code INTEGER NOT NULL,
    ok VARCHAR(5) NOT NULL,
    latency_ms INTEGER NOT NULL,
    error TEXT,
    called_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now(),
    endpoint_method VARCHAR(10),
    endpoint_path VARCHAR(2000),
    request_input JSON
);
CREATE INDEX IF NOT EXISTS ix_catalog_api_invocations_api_id ON catalog_api_invocations USING btree (api_id);
CREATE INDEX IF NOT EXISTS ix_catalog_api_invocations_created_at ON catalog_api_invocations USING btree (created_at);
-- 관측 탭 집계(API·기간 조건) 용 복합 인덱스
CREATE INDEX IF NOT EXISTS ix_catalog_api_invocations_api_created ON catalog_api_invocations USING btree (api_id, created_at);
-- 엔드포인트별 호출 이력(API·메서드 조건, 최근 순) 용 복합 인덱스 — endpoint_path(VARCHAR 2000)는 길이 한도로 제외
CREATE INDEX IF NOT EXISTS ix_catalog_api_invocations_api_endpoint ON catalog_api_invocations USING btree (api_id, endpoint_method, id);

CREATE TABLE IF NOT EXISTS catalog_api_lineage (
    id SERIAL PRIMARY KEY,
    api_id INTEGER NOT NULL REFERENCES catalog_apis(id) ON DELETE CASCADE,
    relation VARCHAR(20) NOT NULL,
    target_type VARCHAR(20) NOT NULL,
    target_ref VARCHAR(300) NOT NULL,
    target_label VARCHAR(300),
    note TEXT,
    created_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (api_id, relation, target_type, target_ref)
);
CREATE INDEX IF NOT EXISTS ix_catalog_api_lineage_api_id ON catalog_api_lineage USING btree (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_security_schemes (
    id SERIAL PRIMARY KEY,
    api_id INTEGER NOT NULL REFERENCES catalog_apis(id) ON DELETE CASCADE,
    scheme_name VARCHAR(100) NOT NULL,
    type VARCHAR(30),
    config JSON
);
CREATE INDEX IF NOT EXISTS ix_catalog_api_security_schemes_api_id ON catalog_api_security_schemes USING btree (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_servers (
    id SERIAL PRIMARY KEY,
    api_id INTEGER NOT NULL REFERENCES catalog_apis(id) ON DELETE CASCADE,
    url VARCHAR(1000) NOT NULL,
    description VARCHAR(500),
    env VARCHAR(20)
);
CREATE INDEX IF NOT EXISTS ix_catalog_api_servers_api_id ON catalog_api_servers USING btree (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_specs (
    id SERIAL PRIMARY KEY,
    api_id INTEGER NOT NULL REFERENCES catalog_apis(id) ON DELETE CASCADE,
    version VARCHAR(50) NOT NULL,
    format VARCHAR(20),
    raw TEXT,
    parsed JSON,
    source_url VARCHAR(1000),
    is_current VARCHAR(5) NOT NULL DEFAULT 'true',
    created_at TIMESTAMPTZ DEFAULT now(),
    created_by VARCHAR(200),
    UNIQUE (api_id, version)
);
CREATE INDEX IF NOT EXISTS ix_catalog_api_specs_api_id ON catalog_api_specs USING btree (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_status_history (
    id SERIAL PRIMARY KEY,
    api_id INTEGER NOT NULL REFERENCES catalog_apis(id) ON DELETE CASCADE,
    from_status VARCHAR(20),
    to_status VARCHAR(20) NOT NULL,
    note TEXT,
    changed_by VARCHAR(200),
    changed_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_catalog_api_status_history_changed_at ON catalog_api_status_history USING btree (changed_at);
CREATE INDEX IF NOT EXISTS ix_catalog_api_status_history_api_id ON catalog_api_status_history USING btree (api_id);

CREATE TABLE IF NOT EXISTS catalog_taxonomies (
    id SERIAL PRIMARY KEY,
    code VARCHAR(100) UNIQUE,
    name VARCHAR(200) NOT NULL UNIQUE,
    description TEXT,
    sort_order INTEGER NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS catalog_categories (
    id SERIAL PRIMARY KEY,
    taxonomy_id INTEGER NOT NULL REFERENCES catalog_taxonomies(id) ON DELETE CASCADE,
    parent_id INTEGER REFERENCES catalog_categories(id) ON DELETE RESTRICT,
    code VARCHAR(100),
    name VARCHAR(200) NOT NULL,
    description TEXT,
    sort_order INTEGER NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (taxonomy_id, parent_id, name)
);
CREATE INDEX IF NOT EXISTS ix_catalog_categories_taxonomy_id ON catalog_categories USING btree (taxonomy_id);
CREATE INDEX IF NOT EXISTS ix_catalog_categories_parent_id ON catalog_categories USING btree (parent_id);

CREATE TABLE IF NOT EXISTS catalog_dataset_categories (
    id SERIAL PRIMARY KEY,
    dataset_id INTEGER NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    category_id INTEGER NOT NULL REFERENCES catalog_categories(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (dataset_id, category_id)
);
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_categories_category_id ON catalog_dataset_categories USING btree (category_id);
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_categories_dataset_id ON catalog_dataset_categories USING btree (dataset_id);

CREATE TABLE IF NOT EXISTS catalog_organizations (
    id SERIAL PRIMARY KEY,
    code VARCHAR(100) UNIQUE,
    name VARCHAR(200) NOT NULL,
    parent_id INTEGER REFERENCES catalog_organizations(id) ON DELETE RESTRICT,
    description TEXT,
    sort_order INTEGER NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (parent_id, name)
);
CREATE INDEX IF NOT EXISTS ix_catalog_organizations_parent_id ON catalog_organizations USING btree (parent_id);

CREATE TABLE IF NOT EXISTS catalog_systems (
    id SERIAL PRIMARY KEY,
    code VARCHAR(100) UNIQUE,
    name VARCHAR(200) NOT NULL,
    org_id INTEGER REFERENCES catalog_organizations(id) ON DELETE RESTRICT,
    summary VARCHAR(200),
    description TEXT,
    owner VARCHAR(200),
    status VARCHAR(20) NOT NULL,
    sort_order INTEGER NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (org_id, name)
);
CREATE INDEX IF NOT EXISTS ix_catalog_systems_org_id ON catalog_systems USING btree (org_id);

-- ---------------------------------------------------------------------------
-- 기존 테이블 누락 컬럼 보충 (reconcile_schema() 가 런타임 보정하던 항목)
-- ---------------------------------------------------------------------------
ALTER TABLE argus_users ADD COLUMN IF NOT EXISTS organization VARCHAR(100);
ALTER TABLE argus_users ADD COLUMN IF NOT EXISTS department VARCHAR(100);
ALTER TABLE catalog_ai_agent_tools ADD COLUMN IF NOT EXISTS risk VARCHAR(20);
ALTER TABLE catalog_ai_agent_tools ADD COLUMN IF NOT EXISTS requires_approval BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS streaming BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS managed_by VARCHAR(20) NOT NULL DEFAULT 'ui';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS source_ref VARCHAR(1000);
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS last_applied_at TIMESTAMPTZ;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS last_applied_by VARCHAR(200);
ALTER TABLE catalog_dataset_schemas ADD COLUMN IF NOT EXISTS display_name VARCHAR(255);
ALTER TABLE catalog_dataset_schemas ADD COLUMN IF NOT EXISTS pii_type VARCHAR(50);
ALTER TABLE catalog_datasources ADD COLUMN IF NOT EXISTS system_id INTEGER REFERENCES catalog_systems(id) ON DELETE SET NULL;
ALTER TABLE catalog_oci_models ADD COLUMN IF NOT EXISTS created_by VARCHAR(200);
ALTER TABLE catalog_quality_result ADD COLUMN IF NOT EXISTS failed_samples TEXT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS display_name VARCHAR(255);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS created_by VARCHAR(200);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS ingestion_frequency VARCHAR(50);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS ingestion_time VARCHAR(5);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS ingestion_day VARCHAR(10);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS ingestion_timezone VARCHAR(40);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS ingestion_cron VARCHAR(120);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS ingestion_mode VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS update_type VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS freshness_sla VARCHAR(200);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS last_ingested_at TIMESTAMPTZ;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS retention_days INTEGER;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS purge_days INTEGER;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS data_category VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS data_format VARCHAR(30);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS compression VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS encoding VARCHAR(30);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS row_count BIGINT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS byte_size BIGINT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS file_count INTEGER;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS sensitivity VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS contains_pii VARCHAR(5);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS pii_fields TEXT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS compliance_tags VARCHAR(255);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS tier VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS certification VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS steward VARCHAR(255);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS view_count INTEGER;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS query_count INTEGER;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS last_accessed_at TIMESTAMPTZ;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS quality_score NUMERIC(5,1);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS quality_status VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS show_quality_score VARCHAR(5);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS note TEXT;

-- 품질 점수를 소수 한 자리로(TODO-156) — 정수(INTEGER)로 만든 기존 설치를 바꾸고, 정수로 반올림해 둔 값을
-- 최신 점수 기록(catalog_quality_score)의 값으로 다시 채운다. 이미 NUMERIC(5,1)이면 형 변경은 아무 일도 하지 않고,
-- 다시 채우기도 같은 값을 쓰므로 여러 번 실행해도 안전하다.
ALTER TABLE catalog_datasets ALTER COLUMN quality_score TYPE NUMERIC(5,1);
UPDATE catalog_datasets SET quality_score = (
    SELECT s.score FROM catalog_quality_score s WHERE s.dataset_id = catalog_datasets.id
    ORDER BY s.scored_at DESC, s.id DESC LIMIT 1)
WHERE quality_score IS NOT NULL
  AND EXISTS (SELECT 1 FROM catalog_quality_score s WHERE s.dataset_id = catalog_datasets.id);

-- ===========================================================================
-- 테이블·컬럼 주석 (한글) — ORM 모델 기준 자동 생성
-- ===========================================================================

-- argus_alert_notification
COMMENT ON COLUMN argus_alert_notification.id IS 'PK';
COMMENT ON COLUMN argus_alert_notification.alert_id IS '대상 알림 (argus_lineage_alert(id) 참조)';
COMMENT ON COLUMN argus_alert_notification.channel IS '전달 채널 (IN_APP/WEBHOOK/EMAIL)';
COMMENT ON COLUMN argus_alert_notification.recipient IS '수신자 (이메일/URL/사용자 식별자)';
COMMENT ON COLUMN argus_alert_notification.sent_at IS '전송 시각';
COMMENT ON COLUMN argus_alert_notification.status IS '전송 상태 (SENT/FAILED 등)';

-- argus_alert_rule
COMMENT ON COLUMN argus_alert_rule.id IS 'PK';
COMMENT ON COLUMN argus_alert_rule.rule_name IS '규칙 이름';
COMMENT ON COLUMN argus_alert_rule.description IS '규칙 설명';
COMMENT ON COLUMN argus_alert_rule.scope_type IS '감시 범위 (DATASET/TAG/LINEAGE/DATASOURCE/ALL)';
COMMENT ON COLUMN argus_alert_rule.scope_id IS '감시 대상 ID (ALL이면 NULL)';
COMMENT ON COLUMN argus_alert_rule.trigger_type IS '트리거 유형 (ANY/SCHEMA_CHANGE/COLUMN_WATCH/MAPPING_BROKEN/SYNC_STALE/QUALITY_FAILED)';
COMMENT ON COLUMN argus_alert_rule.trigger_config IS '트리거 조건 상세 (JSON)';
COMMENT ON COLUMN argus_alert_rule.severity_override IS '심각도 강제 지정 (NULL이면 자동 판정)';
COMMENT ON COLUMN argus_alert_rule.channels IS '알림 채널 (콤마 구분, 예: IN_APP/WEBHOOK/EMAIL)';
COMMENT ON COLUMN argus_alert_rule.notify_owners IS '데이터셋 Owner 알림 여부 (true/false)';
COMMENT ON COLUMN argus_alert_rule.webhook_url IS 'WEBHOOK 전송 URL';
COMMENT ON COLUMN argus_alert_rule.subscribers IS '구독자 목록 (콤마 구분)';
COMMENT ON COLUMN argus_alert_rule.is_active IS '활성화 여부 (true/false)';
COMMENT ON COLUMN argus_alert_rule.created_by IS '생성자';
COMMENT ON COLUMN argus_alert_rule.created_at IS '생성 시각';
COMMENT ON COLUMN argus_alert_rule.updated_at IS '수정 시각';

-- argus_change_approval_step
COMMENT ON TABLE argus_change_approval_step IS '변경 요청(CR)의 결재 단계별 처리 이력을 저장';
COMMENT ON COLUMN argus_change_approval_step.id IS 'PK';
COMMENT ON COLUMN argus_change_approval_step.cr_id IS '변경 요청 ID (argus_change_request(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN argus_change_approval_step.step_order IS '결재 단계 순서 (1부터 시작)';
COMMENT ON COLUMN argus_change_approval_step.approver IS '결재자 식별자(사용자/이메일)';
COMMENT ON COLUMN argus_change_approval_step.role IS '결재자 역할 (OWNER/DOMAIN_LEAD/DG_COMMITTEE 등)';
COMMENT ON COLUMN argus_change_approval_step.decision IS '결재 결과 (APPROVED/REJECTED/DELEGATED/PENDING)';
COMMENT ON COLUMN argus_change_approval_step.comment IS '결재 의견/사유';
COMMENT ON COLUMN argus_change_approval_step.decided_at IS '결재 처리 시각';
COMMENT ON COLUMN argus_change_approval_step.delegated_to IS '위임 결재 시 대결자 식별자';
COMMENT ON COLUMN argus_change_approval_step.due_at IS '결재 처리 기한';
COMMENT ON COLUMN argus_change_approval_step.created_at IS '생성 시각';

-- argus_change_consumer
COMMENT ON TABLE argus_change_consumer IS '데이터셋별 소비자(시스템/조직) 등록부 — 스키마 변경 시 통지 대상 기준';
COMMENT ON COLUMN argus_change_consumer.id IS 'PK';
COMMENT ON COLUMN argus_change_consumer.dataset_id IS '소비 대상 데이터셋 (catalog_datasets(id) 참조)';
COMMENT ON COLUMN argus_change_consumer.consumer_name IS '소비자 시스템 또는 조직 이름';
COMMENT ON COLUMN argus_change_consumer.consumer_type IS '소비자 유형 (SYSTEM/ORGANIZATION/TEAM)';
COMMENT ON COLUMN argus_change_consumer.usage IS '사용 용도 (ETL/DASHBOARD/ML_TRAINING/REGULATORY 등)';
COMMENT ON COLUMN argus_change_consumer.criticality IS '중요도 (MISSION_CRITICAL/IMPORTANT/NORMAL)';
COMMENT ON COLUMN argus_change_consumer.contact_emails IS '연락 이메일 목록 (콤마 구분)';
COMMENT ON COLUMN argus_change_consumer.webhook_url IS '통지용 Webhook URL';
COMMENT ON COLUMN argus_change_consumer.slack_channel IS '통지용 Slack 채널';
COMMENT ON COLUMN argus_change_consumer.auto_detected IS '쿼리 로그 기반 자동 탐지 등록 여부';
COMMENT ON COLUMN argus_change_consumer.created_at IS '생성 시각';
COMMENT ON COLUMN argus_change_consumer.updated_at IS '수정 시각';

-- argus_change_notification_log
COMMENT ON TABLE argus_change_notification_log IS '변경 요청에 대한 다운스트림 소비자·참조자별 통지 발송 및 ACK 기록';
COMMENT ON COLUMN argus_change_notification_log.id IS 'PK';
COMMENT ON COLUMN argus_change_notification_log.cr_id IS '변경 요청 ID (argus_change_request(id) 참조, CASCADE)';
COMMENT ON COLUMN argus_change_notification_log.consumer_id IS '통지 대상 소비자 ID (argus_change_consumer(id) 참조, nullable)';
COMMENT ON COLUMN argus_change_notification_log.referrer_id IS '통지 대상 참조자(CC) ID (argus_change_referrer(id) 참조, nullable)';
COMMENT ON COLUMN argus_change_notification_log.recipient IS '수신자 (이메일/채널 대상)';
COMMENT ON COLUMN argus_change_notification_log.channel IS '통지 채널 (EMAIL/SLACK/MATTERMOST/WEBHOOK/IN_APP)';
COMMENT ON COLUMN argus_change_notification_log.stage IS '통지 단계 (SUBMITTED/T_MINUS_30/T_MINUS_7/APPLIED 등)';
COMMENT ON COLUMN argus_change_notification_log.status IS '통지 상태 (PENDING/SENT/DELIVERED/ACKED/FAILED/REJECTED/DEFERRED)';
COMMENT ON COLUMN argus_change_notification_log.sent_at IS '발송 시각';
COMMENT ON COLUMN argus_change_notification_log.acked_at IS '수신 확인(ACK) 시각';
COMMENT ON COLUMN argus_change_notification_log.ack_comment IS '수신 확인 코멘트';
COMMENT ON COLUMN argus_change_notification_log.error IS '발송 실패 오류 메시지';
COMMENT ON COLUMN argus_change_notification_log.created_at IS '생성 시각';

-- argus_change_referrer
COMMENT ON TABLE argus_change_referrer IS '변경 요청(CR)의 참조자(CC) — 결재권 없이 통지만 받는 대상';
COMMENT ON COLUMN argus_change_referrer.id IS 'PK';
COMMENT ON COLUMN argus_change_referrer.cr_id IS '변경 요청 ID (argus_change_request(id) 참조, CASCADE)';
COMMENT ON COLUMN argus_change_referrer.name IS '참조자 표시명 (선택)';
COMMENT ON COLUMN argus_change_referrer.email IS '참조자 이메일 (EMAIL 채널 대상)';
COMMENT ON COLUMN argus_change_referrer.channel IS '통지 채널 (EMAIL/SLACK/MATTERMOST)';
COMMENT ON COLUMN argus_change_referrer.slack_target IS 'Slack/Mattermost 채널 또는 멘션 대상 (선택)';
COMMENT ON COLUMN argus_change_referrer.created_at IS '생성 시각';

-- argus_change_request
COMMENT ON TABLE argus_change_request IS '스키마 변경 요청(CR) 마스터 — 결재 흐름의 중심 엔티티';
COMMENT ON COLUMN argus_change_request.id IS 'PK';
COMMENT ON COLUMN argus_change_request.cr_code IS '변경 요청 코드 (예: CR-2026-0001, 고유)';
COMMENT ON COLUMN argus_change_request.title IS '변경 요청 제목';
COMMENT ON COLUMN argus_change_request.description IS '변경 요청 상세 설명';
COMMENT ON COLUMN argus_change_request.dataset_id IS '대상 데이터셋 (catalog_datasets(id) 참조)';
COMMENT ON COLUMN argus_change_request.change_type IS '변경 유형 (BREAKING/NON_BREAKING/ADDITIVE/COSMETIC)';
COMMENT ON COLUMN argus_change_request.priority IS '우선순위 (EMERGENCY/HIGH/NORMAL/LOW)';
COMMENT ON COLUMN argus_change_request.status IS '결재 상태 (기본 DRAFT)';
COMMENT ON COLUMN argus_change_request.schema_before IS '변경 전 스키마 (JSON)';
COMMENT ON COLUMN argus_change_request.schema_after IS '변경 후 스키마 (JSON, COSMETIC은 생략 가능)';
COMMENT ON COLUMN argus_change_request.impact_report IS '자동 생성된 영향 분석 결과 (JSON)';
COMMENT ON COLUMN argus_change_request.rollback_plan IS '롤백 계획 (필수)';
COMMENT ON COLUMN argus_change_request.business_justification IS '비즈니스 정당성 근거 (필수)';
COMMENT ON COLUMN argus_change_request.scheduled_at IS '적용 예정 시각';
COMMENT ON COLUMN argus_change_request.applied_at IS '실제 적용 시각';
COMMENT ON COLUMN argus_change_request.workflow_id IS 'Temporal 워크플로우 ID';
COMMENT ON COLUMN argus_change_request.requested_by IS '변경 요청자';
COMMENT ON COLUMN argus_change_request.created_at IS '생성 시각';
COMMENT ON COLUMN argus_change_request.updated_at IS '수정 시각';

-- argus_collector_hive_query_history
COMMENT ON COLUMN argus_collector_hive_query_history.id IS 'PK';
COMMENT ON COLUMN argus_collector_hive_query_history.query_id IS 'Hive 쿼리 식별자';
COMMENT ON COLUMN argus_collector_hive_query_history.short_username IS '실행 사용자 짧은 이름';
COMMENT ON COLUMN argus_collector_hive_query_history.username IS '실행 사용자 전체 이름';
COMMENT ON COLUMN argus_collector_hive_query_history.operation_name IS '작업 유형 (QUERY/DDL 등)';
COMMENT ON COLUMN argus_collector_hive_query_history.start_time IS '쿼리 시작 시각(epoch ms)';
COMMENT ON COLUMN argus_collector_hive_query_history.end_time IS '쿼리 종료 시각(epoch ms)';
COMMENT ON COLUMN argus_collector_hive_query_history.duration_ms IS '쿼리 수행 시간(ms)';
COMMENT ON COLUMN argus_collector_hive_query_history.query IS '실행된 SQL 원문';
COMMENT ON COLUMN argus_collector_hive_query_history.status IS '실행 상태 (SUCCESS/FAILED 등)';
COMMENT ON COLUMN argus_collector_hive_query_history.error_msg IS '실패 시 오류 메시지';
COMMENT ON COLUMN argus_collector_hive_query_history.received_at IS '수집 서버 수신 시각';

-- argus_collector_impala_query_history
COMMENT ON COLUMN argus_collector_impala_query_history.id IS 'PK';
COMMENT ON COLUMN argus_collector_impala_query_history.query_id IS 'Impala 쿼리 고유 식별자 (unique)';
COMMENT ON COLUMN argus_collector_impala_query_history.query_type IS '쿼리 유형 (DML/DDL/QUERY/UNKNOWN)';
COMMENT ON COLUMN argus_collector_impala_query_history.query_state IS '쿼리 실행 상태 (FINISHED/EXCEPTION 등)';
COMMENT ON COLUMN argus_collector_impala_query_history.statement IS '실행된 SQL 문';
COMMENT ON COLUMN argus_collector_impala_query_history.database IS '쿼리 대상 데이터베이스명';
COMMENT ON COLUMN argus_collector_impala_query_history.username IS '실효 사용자 (delegate 지정 시 그 값, 아니면 접속 사용자)';
COMMENT ON COLUMN argus_collector_impala_query_history.coordinator_host IS '쿼리를 조정한 coordinator 호스트';
COMMENT ON COLUMN argus_collector_impala_query_history.start_time IS '쿼리 시작 시각';
COMMENT ON COLUMN argus_collector_impala_query_history.end_time IS '쿼리 종료 시각';
COMMENT ON COLUMN argus_collector_impala_query_history.duration_ms IS '쿼리 실행 소요 시간(ms)';
COMMENT ON COLUMN argus_collector_impala_query_history.rows_produced IS '쿼리가 생성한 행 수';
COMMENT ON COLUMN argus_collector_impala_query_history.datasource_id IS '수집 출처 데이터소스 식별자';
COMMENT ON COLUMN argus_collector_impala_query_history.received_at IS '수집 적재 시각';

-- argus_collector_starrocks_query_history
COMMENT ON COLUMN argus_collector_starrocks_query_history.id IS 'PK';
COMMENT ON COLUMN argus_collector_starrocks_query_history.query_id IS 'StarRocks 쿼리 고유 ID (unique)';
COMMENT ON COLUMN argus_collector_starrocks_query_history.statement IS '실행된 SQL 원문';
COMMENT ON COLUMN argus_collector_starrocks_query_history.digest IS '쿼리 지문(fingerprint) 해시';
COMMENT ON COLUMN argus_collector_starrocks_query_history.username IS '실제 적용된 유효 사용자명';
COMMENT ON COLUMN argus_collector_starrocks_query_history.authorized_user IS '인증된 사용자명';
COMMENT ON COLUMN argus_collector_starrocks_query_history.client_ip IS '클라이언트 IP';
COMMENT ON COLUMN argus_collector_starrocks_query_history.database IS '실행 대상 데이터베이스';
COMMENT ON COLUMN argus_collector_starrocks_query_history.catalog IS '실행 대상 카탈로그';
COMMENT ON COLUMN argus_collector_starrocks_query_history.state IS '쿼리 종료 상태 (EOF/ERR/OK)';
COMMENT ON COLUMN argus_collector_starrocks_query_history.error_code IS '오류 코드/메시지';
COMMENT ON COLUMN argus_collector_starrocks_query_history.query_time_ms IS '쿼리 실행 시간(ms)';
COMMENT ON COLUMN argus_collector_starrocks_query_history.scan_rows IS '스캔한 행 수';
COMMENT ON COLUMN argus_collector_starrocks_query_history.scan_bytes IS '스캔한 바이트 수';
COMMENT ON COLUMN argus_collector_starrocks_query_history.return_rows IS '반환한 행 수';
COMMENT ON COLUMN argus_collector_starrocks_query_history.cpu_cost_ns IS 'CPU 비용(ns)';
COMMENT ON COLUMN argus_collector_starrocks_query_history.mem_cost_bytes IS '메모리 비용(bytes)';
COMMENT ON COLUMN argus_collector_starrocks_query_history.pending_time_ms IS '대기 시간(ms)';
COMMENT ON COLUMN argus_collector_starrocks_query_history.is_query IS '쿼리 여부 (1=query, 0=non-query)';
COMMENT ON COLUMN argus_collector_starrocks_query_history.fe_ip IS '처리한 FE 노드 IP';
COMMENT ON COLUMN argus_collector_starrocks_query_history.event_timestamp IS 'AuditEvent 발생 시각(epoch millis)';
COMMENT ON COLUMN argus_collector_starrocks_query_history.datasource_id IS '데이터소스 식별자';
COMMENT ON COLUMN argus_collector_starrocks_query_history.received_at IS '수집 시각';

-- argus_collector_trino_query_history
COMMENT ON COLUMN argus_collector_trino_query_history.id IS 'PK';
COMMENT ON COLUMN argus_collector_trino_query_history.query_id IS 'Trino 쿼리 고유 ID (unique)';
COMMENT ON COLUMN argus_collector_trino_query_history.query_state IS '쿼리 종료 상태 (FINISHED/FAILED)';
COMMENT ON COLUMN argus_collector_trino_query_history.query_type IS '쿼리 유형 (SELECT/INSERT 등)';
COMMENT ON COLUMN argus_collector_trino_query_history.statement IS '실행된 SQL 원문';
COMMENT ON COLUMN argus_collector_trino_query_history.plan IS '쿼리 실행 계획(plan)';
COMMENT ON COLUMN argus_collector_trino_query_history.username IS '실효 사용자명';
COMMENT ON COLUMN argus_collector_trino_query_history.principal IS '인증 주체 (Kerberos/OAuth principal)';
COMMENT ON COLUMN argus_collector_trino_query_history.source IS '클라이언트 도구 (trino-cli 등)';
COMMENT ON COLUMN argus_collector_trino_query_history.catalog IS '대상 카탈로그명';
COMMENT ON COLUMN argus_collector_trino_query_history.schema IS '대상 스키마명';
COMMENT ON COLUMN argus_collector_trino_query_history.remote_client_address IS '클라이언트 원격 주소(IP)';
COMMENT ON COLUMN argus_collector_trino_query_history.create_time IS '쿼리 생성 시각';
COMMENT ON COLUMN argus_collector_trino_query_history.execution_start_time IS '실행 시작 시각';
COMMENT ON COLUMN argus_collector_trino_query_history.end_time IS '실행 종료 시각';
COMMENT ON COLUMN argus_collector_trino_query_history.wall_time_ms IS '총 실행 경과 시간(ms)';
COMMENT ON COLUMN argus_collector_trino_query_history.cpu_time_ms IS 'CPU 사용 시간(ms)';
COMMENT ON COLUMN argus_collector_trino_query_history.physical_input_bytes IS '물리 입력 데이터 크기(bytes)';
COMMENT ON COLUMN argus_collector_trino_query_history.physical_input_rows IS '물리 입력 행 수';
COMMENT ON COLUMN argus_collector_trino_query_history.output_bytes IS '출력 데이터 크기(bytes)';
COMMENT ON COLUMN argus_collector_trino_query_history.output_rows IS '출력 행 수';
COMMENT ON COLUMN argus_collector_trino_query_history.peak_memory_bytes IS '최대 메모리 사용량(bytes)';
COMMENT ON COLUMN argus_collector_trino_query_history.error_code IS '오류 코드';
COMMENT ON COLUMN argus_collector_trino_query_history.error_message IS '오류 메시지';
COMMENT ON COLUMN argus_collector_trino_query_history.inputs_json IS '입력 테이블 목록 JSON ([{catalog,schema,table,columns}])';
COMMENT ON COLUMN argus_collector_trino_query_history.output_json IS '출력 테이블 정보 JSON ({catalog,schema,table,columns})';
COMMENT ON COLUMN argus_collector_trino_query_history.datasource_id IS '수집 대상 데이터소스 식별자';
COMMENT ON COLUMN argus_collector_trino_query_history.received_at IS '수집(수신) 시각';

-- argus_column_lineage
COMMENT ON COLUMN argus_column_lineage.id IS 'PK';
COMMENT ON COLUMN argus_column_lineage.query_lineage_id IS '소속 쿼리 리니지 ID (argus_query_lineage(id) 참조)';
COMMENT ON COLUMN argus_column_lineage.source_column IS '원본(source) 컬럼명';
COMMENT ON COLUMN argus_column_lineage.target_column IS '대상(target) 컬럼명';
COMMENT ON COLUMN argus_column_lineage.transform_type IS '변환 유형 (기본 DIRECT)';

-- argus_data_pipeline
COMMENT ON COLUMN argus_data_pipeline.id IS 'PK';
COMMENT ON COLUMN argus_data_pipeline.pipeline_name IS '파이프라인 고유 이름 (unique)';
COMMENT ON COLUMN argus_data_pipeline.description IS '파이프라인 설명';
COMMENT ON COLUMN argus_data_pipeline.pipeline_type IS '파이프라인 유형 (ETL/FILE_EXPORT/CDC/REPLICATION/API/MANUAL)';
COMMENT ON COLUMN argus_data_pipeline.schedule IS '실행 주기 (cron 표현식, 예: "0 2 * * *")';
COMMENT ON COLUMN argus_data_pipeline.owner IS '파이프라인 담당자';
COMMENT ON COLUMN argus_data_pipeline.status IS '파이프라인 상태 (ACTIVE/INACTIVE/DEPRECATED)';
COMMENT ON COLUMN argus_data_pipeline.created_at IS '생성 시각';
COMMENT ON COLUMN argus_data_pipeline.updated_at IS '수정 시각';

-- argus_dataset_column_mapping
COMMENT ON COLUMN argus_dataset_column_mapping.id IS 'PK';
COMMENT ON COLUMN argus_dataset_column_mapping.dataset_lineage_id IS '소속 리니지 (argus_dataset_lineage(id) 참조, CASCADE)';
COMMENT ON COLUMN argus_dataset_column_mapping.source_column IS '원본 컬럼명';
COMMENT ON COLUMN argus_dataset_column_mapping.target_column IS '대상 컬럼명';
COMMENT ON COLUMN argus_dataset_column_mapping.transform_type IS '변환 유형 (DIRECT/CAST/EXPRESSION/DERIVED)';
COMMENT ON COLUMN argus_dataset_column_mapping.transform_expr IS '변환 수식 (CAST/EXPRESSION 시, 예: CAST(emp_id AS BIGINT))';

-- argus_dataset_lineage
COMMENT ON COLUMN argus_dataset_lineage.id IS 'PK';
COMMENT ON COLUMN argus_dataset_lineage.source_dataset_id IS '원본(데이터 제공) 데이터셋, catalog_datasets(id) 참조';
COMMENT ON COLUMN argus_dataset_lineage.target_dataset_id IS '대상(데이터 수신) 데이터셋, catalog_datasets(id) 참조';
COMMENT ON COLUMN argus_dataset_lineage.relation_type IS '관계 유형 (ETL/FILE_EXPORT/CDC/REPLICATION/DERIVED/READ_WRITE)';
COMMENT ON COLUMN argus_dataset_lineage.lineage_source IS '리니지 출처 (QUERY_AGGREGATED/PIPELINE/MANUAL)';
COMMENT ON COLUMN argus_dataset_lineage.pipeline_id IS '파이프라인 참조 (PIPELINE 출처일 때), argus_data_pipeline(id) 참조';
COMMENT ON COLUMN argus_dataset_lineage.description IS '리니지 관계 설명';
COMMENT ON COLUMN argus_dataset_lineage.created_by IS '등록한 사용자';
COMMENT ON COLUMN argus_dataset_lineage.query_count IS '이 관계를 확인한 쿼리 수 (자동 수집 시)';
COMMENT ON COLUMN argus_dataset_lineage.last_query_id IS '마지막으로 확인된 쿼리 ID';
COMMENT ON COLUMN argus_dataset_lineage.last_seen_at IS '마지막 확인 시각';
COMMENT ON COLUMN argus_dataset_lineage.created_at IS '생성 시각';

-- argus_lineage_alert
COMMENT ON COLUMN argus_lineage_alert.id IS 'PK';
COMMENT ON COLUMN argus_lineage_alert.alert_type IS '알림 유형 (SCHEMA_CHANGE/QUALITY_FAILED/MCP_POLICY_DRIFT/MCP_SECURITY_WARNING)';
COMMENT ON COLUMN argus_lineage_alert.severity IS '심각도 (INFO/WARNING/BREAKING)';
COMMENT ON COLUMN argus_lineage_alert.source_dataset_id IS '변경 발생 원본 데이터셋, catalog_datasets(id) 참조';
COMMENT ON COLUMN argus_lineage_alert.affected_dataset_id IS '영향받은 하위 데이터셋, catalog_datasets(id) 참조';
COMMENT ON COLUMN argus_lineage_alert.lineage_id IS '관련 리니지 관계, argus_dataset_lineage(id) 참조';
COMMENT ON COLUMN argus_lineage_alert.rule_id IS '이 알림을 생성한 규칙, argus_alert_rule(id) 참조';
COMMENT ON COLUMN argus_lineage_alert.change_summary IS '변경 요약 메시지';
COMMENT ON COLUMN argus_lineage_alert.change_detail IS '변경 상세 내용';
COMMENT ON COLUMN argus_lineage_alert.status IS '처리 상태 (OPEN/ACKNOWLEDGED/RESOLVED/DISMISSED)';
COMMENT ON COLUMN argus_lineage_alert.resolved_by IS '해결 처리자';
COMMENT ON COLUMN argus_lineage_alert.resolved_at IS '해결 시각';
COMMENT ON COLUMN argus_lineage_alert.created_at IS '생성 시각';

-- argus_permissions
COMMENT ON TABLE argus_permissions IS '역할별 메뉴/기능 허용 권한 매트릭스 (open-by-default 정책)';
COMMENT ON COLUMN argus_permissions.id IS 'PK';
COMMENT ON COLUMN argus_permissions.kind IS '권한 유형 (MENU/FEATURE/MENU_VIEW 메뉴 보기 전용/ROLE 사용자 정의 역할의 기반 역할)';
COMMENT ON COLUMN argus_permissions.perm_key IS '메뉴/기능 key (프런트 레지스트리와 일치), ROLE 이면 사용자 정의 역할 ID';
COMMENT ON COLUMN argus_permissions.role_id IS '허용 대상 역할 ID (argus-superuser/argus-user/사용자 정의 역할, __none__ 은 관리자 전용), ROLE 이면 기반 역할';
COMMENT ON COLUMN argus_permissions.created_at IS '생성 시각';

-- argus_query_lineage
COMMENT ON COLUMN argus_query_lineage.id IS 'PK';
COMMENT ON COLUMN argus_query_lineage.query_hist_id IS '원본 쿼리 이력 ID (argus_query_history(id) 참조)';
COMMENT ON COLUMN argus_query_lineage.datasource_id IS '쿼리를 실행한 엔진 데이터 소스 식별자(catalog_datasources.datasource_id, 모르면 빈 값)';
COMMENT ON COLUMN argus_query_lineage.source_catalog IS '소스 테이블의 엔진 쪽 카탈로그 이름(Trino hive 등, 모르면 빈 값)';
COMMENT ON COLUMN argus_query_lineage.target_catalog IS '타깃 테이블의 엔진 쪽 카탈로그 이름(모르면 빈 값)';
COMMENT ON COLUMN argus_query_lineage.source_table IS '소스 테이블 정규화 이름 (schema.table)';
COMMENT ON COLUMN argus_query_lineage.target_table IS '타깃 테이블 정규화 이름 (schema.table)';
COMMENT ON COLUMN argus_query_lineage.source_dataset_id IS '소스 데이터셋 ID (catalog_datasets(id) 참조, 매칭 시)';
COMMENT ON COLUMN argus_query_lineage.target_dataset_id IS '타깃 데이터셋 ID (catalog_datasets(id) 참조, 매칭 시)';
COMMENT ON COLUMN argus_query_lineage.created_at IS '생성 시각';

-- argus_roles
COMMENT ON COLUMN argus_roles.id IS 'PK (auto-increment)';
COMMENT ON COLUMN argus_roles.name IS '화면 표시용 역할 이름 (예: Admin, Superuser, User)';
COMMENT ON COLUMN argus_roles.description IS '역할 설명 (선택)';
COMMENT ON COLUMN argus_roles.created_at IS '생성 시각';
COMMENT ON COLUMN argus_roles.updated_at IS '수정 시각';
COMMENT ON COLUMN argus_roles.role_id IS '역할 식별자, Keycloak realm role 이름과 1:1 매칭 (예: argus-admin), UNIQUE';

-- argus_admin_audit_log
COMMENT ON TABLE argus_admin_audit_log IS '관리 감사 로그 — 사용자 관리·설정·권한 관리 변경 기록';
COMMENT ON COLUMN argus_admin_audit_log.actor IS '작업자 아이디';
COMMENT ON COLUMN argus_admin_audit_log.category IS 'users / settings / permissions';
COMMENT ON COLUMN argus_admin_audit_log.action IS '작업 (예: user.create, settings.llm, permissions.menus)';
COMMENT ON COLUMN argus_admin_audit_log.target IS '대상 (사용자 아이디, 설정 범주 등)';
COMMENT ON COLUMN argus_admin_audit_log.detail IS '변경 내용 JSON (비밀값은 "(변경됨)" 만)';
COMMENT ON COLUMN argus_admin_audit_log.client_ip IS '요청자 IP (프록시 뒤면 X-Forwarded-For 첫 값)';

-- argus_user_preferences
COMMENT ON COLUMN argus_user_preferences.sub IS 'PK, 사용자 식별자 (로컬=argus_users.id 문자열, Keycloak=user UUID)';
COMMENT ON COLUMN argus_user_preferences.avatar_preset_id IS '선택한 아바타 preset 식별자';
COMMENT ON COLUMN argus_user_preferences.updated_at IS '수정 시각';

-- argus_users
COMMENT ON COLUMN argus_users.id IS 'PK';
COMMENT ON COLUMN argus_users.last_login_at IS '마지막 로그인 성공 시각 (로컬·Keycloak 공통)';
COMMENT ON COLUMN argus_users.failed_login_count IS '로컬 로그인 연속 실패 횟수 (성공·잠금 시 0)';
COMMENT ON COLUMN argus_users.locked_until IS '로그인 잠금 해제 시각 (연속 실패 시 설정, 관리자 잠금 해제·비밀번호 재설정으로 해제)';
COMMENT ON COLUMN argus_users.username IS '로그인 식별자 (UNIQUE)';
COMMENT ON COLUMN argus_users.email IS '이메일 주소 (UNIQUE)';
COMMENT ON COLUMN argus_users.first_name IS '이름';
COMMENT ON COLUMN argus_users.last_name IS '성';
COMMENT ON COLUMN argus_users.phone_number IS '연락처 전화번호 (선택)';
COMMENT ON COLUMN argus_users.password_hash IS '비밀번호 SHA-256 해시 (평문 저장 금지)';
COMMENT ON COLUMN argus_users.status IS '계정 상태 (active/inactive)';
COMMENT ON COLUMN argus_users.role_id IS '역할 참조, argus_roles(id) 참조';
COMMENT ON COLUMN argus_users.created_at IS '생성 시각';
COMMENT ON COLUMN argus_users.updated_at IS '수정 시각';

-- catalog_ai_agent_evals
COMMENT ON COLUMN catalog_ai_agent_evals.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agent_evals.agent_id IS '평가 대상 에이전트 (catalog_ai_agents(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_evals.version IS '평가 대상 사양 버전 (SemVer)';
COMMENT ON COLUMN catalog_ai_agent_evals.eval_type IS '평가 유형 (accuracy/task_success/hallucination/safety/user_rating)';
COMMENT ON COLUMN catalog_ai_agent_evals.metric_key IS '지표 키 (측정 항목 식별자)';
COMMENT ON COLUMN catalog_ai_agent_evals.metric_value IS '지표 값 (0~1 정규화 권장)';
COMMENT ON COLUMN catalog_ai_agent_evals.dataset_ref IS '평가 데이터셋/케이스 참조';
COMMENT ON COLUMN catalog_ai_agent_evals.passed IS '합격 여부';
COMMENT ON COLUMN catalog_ai_agent_evals.notes IS '평가 비고';
COMMENT ON COLUMN catalog_ai_agent_evals.evaluated_at IS '평가 시각';
COMMENT ON COLUMN catalog_ai_agent_evals.created_by IS '평가 등록자';

-- catalog_ai_agent_hook_events
COMMENT ON COLUMN catalog_ai_agent_hook_events.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agent_hook_events.agent_id IS '대상 AI 에이전트 (catalog_ai_agents(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_hook_events.occurred_at IS '훅 이벤트 발생 시각';
COMMENT ON COLUMN catalog_ai_agent_hook_events.stage IS '집행 단계 (access/pre_exec/post_exec)';
COMMENT ON COLUMN catalog_ai_agent_hook_events.decision IS '집행 결정 (allow/deny/mask/require_approval/approved/modified)';
COMMENT ON COLUMN catalog_ai_agent_hook_events.action_type IS '행위 유형 (tool_call/network_egress/data_write/budget_spend/browse 등)';
COMMENT ON COLUMN catalog_ai_agent_hook_events.target IS '집행 대상 (도메인/도구명/데이터셋 등)';
COMMENT ON COLUMN catalog_ai_agent_hook_events.policy_ref IS '발동된 정책 키 (network_allowlist/dlp_policies/hitl_config/guardrails 등)';
COMMENT ON COLUMN catalog_ai_agent_hook_events.reason IS '결정 사유 설명';
COMMENT ON COLUMN catalog_ai_agent_hook_events.session_id IS '세션 식별자';
COMMENT ON COLUMN catalog_ai_agent_hook_events.consumer IS '요청 소비자(호출 주체) 식별자';
COMMENT ON COLUMN catalog_ai_agent_hook_events.event_metadata IS '이벤트 부가 메타데이터 (JSONB)';

-- catalog_ai_agent_invocation_log
COMMENT ON COLUMN catalog_ai_agent_invocation_log.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agent_invocation_log.agent_id IS '호출된 에이전트 (catalog_ai_agents(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_invocation_log.invoked_at IS '호출 시각';
COMMENT ON COLUMN catalog_ai_agent_invocation_log.consumer IS '호출 주체 (사용자/팀/에이전트 식별자)';
COMMENT ON COLUMN catalog_ai_agent_invocation_log.status IS '호출 결과 상태 (success/error)';
COMMENT ON COLUMN catalog_ai_agent_invocation_log.error_type IS '실패 시 오류 유형';
COMMENT ON COLUMN catalog_ai_agent_invocation_log.latency_ms IS '응답 지연(ms)';
COMMENT ON COLUMN catalog_ai_agent_invocation_log.input_tokens IS '입력 토큰 수';
COMMENT ON COLUMN catalog_ai_agent_invocation_log.output_tokens IS '출력 토큰 수';
COMMENT ON COLUMN catalog_ai_agent_invocation_log.cost IS '호출 비용';
COMMENT ON COLUMN catalog_ai_agent_invocation_log.session_id IS '호출 세션 식별자';

-- catalog_ai_agent_invocation_daily
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.agent_id IS '에이전트 (catalog_ai_agents(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.day IS '호출 일자 (UTC)';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.consumer IS '호출 주체 (없으면 빈 문자열)';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.shard IS '동시 수집의 행 잠금 경합을 나누는 칸 (0~15, 조회 때 합산)';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.total_count IS '호출 수';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.success_count IS '성공(status=success) 호출 수';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.input_tokens IS '입력 토큰 합';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.output_tokens IS '출력 토큰 합';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.cost IS '비용 합';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.latency_count IS '지연 값이 있는 호출 수';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.latency_sum IS '지연 합(ms)';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.last_invoked_at IS '마지막 호출 시각';
COMMENT ON COLUMN catalog_ai_agent_invocation_daily.updated_at IS '마지막으로 더한 시각 (관측 캐시 갱신 대상 선별)';

-- catalog_ai_agent_invocation_latency
COMMENT ON COLUMN catalog_ai_agent_invocation_latency.agent_id IS '에이전트 (catalog_ai_agents(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_invocation_latency.day IS '호출 일자 (UTC)';
COMMENT ON COLUMN catalog_ai_agent_invocation_latency.bucket IS '지연 구간 번호 (app.agents.metering.LATENCY_BOUNDS, 약 10% 간격)';
COMMENT ON COLUMN catalog_ai_agent_invocation_latency.shard IS '동시 수집의 행 잠금 경합을 나누는 칸 (0~15, 조회 때 합산)';
COMMENT ON COLUMN catalog_ai_agent_invocation_latency.count IS '구간에 든 호출 수';

-- catalog_ai_agent_metering_state
COMMENT ON COLUMN catalog_ai_agent_metering_state.name IS '상태 이름 (backfill_upto·backfill_done·refresh_watermark)';
COMMENT ON COLUMN catalog_ai_agent_metering_state.value IS '상태 값 (원장 id 또는 epoch 초)';
COMMENT ON COLUMN catalog_ai_agent_metering_state.updated_at IS '마지막 변경 시각';

-- catalog_policy_epoch
COMMENT ON COLUMN catalog_policy_epoch.id IS 'PK (늘 1)';
COMMENT ON COLUMN catalog_policy_epoch.epoch IS '정책 번들 변경 세대';
COMMENT ON COLUMN catalog_policy_epoch.updated_at IS '마지막 변경 시각';

-- catalog_ai_agent_lineage
COMMENT ON COLUMN catalog_ai_agent_lineage.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agent_lineage.agent_id IS '대상 에이전트 (catalog_ai_agents(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_lineage.target_type IS '의존 대상 종류 (agent/model/dataset)';
COMMENT ON COLUMN catalog_ai_agent_lineage.target_ref IS '의존 대상 식별자 (name 또는 URN, 외부 대상 허용)';
COMMENT ON COLUMN catalog_ai_agent_lineage.relation IS '관계 종류 (depends_on/consumed_by/related)';
COMMENT ON COLUMN catalog_ai_agent_lineage.description IS '관계 설명';
COMMENT ON COLUMN catalog_ai_agent_lineage.created_at IS '생성 시각';

-- catalog_ai_agent_mcp_servers
COMMENT ON COLUMN catalog_ai_agent_mcp_servers.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agent_mcp_servers.agent_id IS '소속 에이전트 (catalog_ai_agents(id) 참조, 삭제 시 CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_mcp_servers.name IS 'MCP 서버 이름';
COMMENT ON COLUMN catalog_ai_agent_mcp_servers.url IS 'MCP 서버 접속 URL';
COMMENT ON COLUMN catalog_ai_agent_mcp_servers.auth_method IS '인증 방식 (API key/OAuth2.1/none)';
COMMENT ON COLUMN catalog_ai_agent_mcp_servers.description IS 'MCP 서버 설명';
COMMENT ON COLUMN catalog_ai_agent_mcp_servers.created_at IS '생성 시각';

-- catalog_ai_agent_status_history
COMMENT ON TABLE catalog_ai_agent_status_history IS 'AI 에이전트의 상태 변경 이력 (자동 기록)';
COMMENT ON COLUMN catalog_ai_agent_status_history.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agent_status_history.agent_id IS '대상 에이전트 (catalog_ai_agents(id) 참조, 삭제 시 CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_status_history.from_status IS '변경 전 상태 (draft/staging/active/blocked/deprecated/retired)';
COMMENT ON COLUMN catalog_ai_agent_status_history.to_status IS '변경 후 상태 (draft/staging/active/blocked/deprecated/retired)';
COMMENT ON COLUMN catalog_ai_agent_status_history.note IS '상태 변경 사유·메모';
COMMENT ON COLUMN catalog_ai_agent_status_history.changed_by IS '상태를 변경한 사용자';
COMMENT ON COLUMN catalog_ai_agent_status_history.changed_at IS '상태 변경 시각';

-- catalog_ai_agent_tools
COMMENT ON COLUMN catalog_ai_agent_tools.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agent_tools.agent_id IS '소속 에이전트 (catalog_ai_agents(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_ai_agent_tools.name IS '도구 이름 (에이전트 내 함수/툴 식별자)';
COMMENT ON COLUMN catalog_ai_agent_tools.description IS '도구 설명 (LLM이 호출 판단에 사용하는 용도 설명)';
COMMENT ON COLUMN catalog_ai_agent_tools.tool_schema IS '함수 호출 파라미터 스키마 (JSON Schema)';
COMMENT ON COLUMN catalog_ai_agent_tools.created_at IS '생성 시각';

-- catalog_ai_agent_versions
COMMENT ON COLUMN catalog_ai_agent_versions.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agent_versions.agent_id IS '소속 에이전트 (catalog_ai_agents(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_versions.version IS '사양 버전 (SemVer 문자열, agent_id와 함께 UNIQUE)';
COMMENT ON COLUMN catalog_ai_agent_versions.source IS '사양 원본 위치 (Git repo·아티팩트 경로 등)';
COMMENT ON COLUMN catalog_ai_agent_versions.system_prompt IS '해당 버전의 system_prompt 스냅샷';
COMMENT ON COLUMN catalog_ai_agent_versions.changelog IS '버전 변경 사유·내역';
COMMENT ON COLUMN catalog_ai_agent_versions.status IS '버전 상태 (기본 active)';
COMMENT ON COLUMN catalog_ai_agent_versions.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_ai_agent_versions.created_by IS '생성자 (사용자 식별자/이메일)';

-- catalog_ai_agents
COMMENT ON COLUMN catalog_ai_agents.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agents.name IS '전사 고유 머신 식별자 (예: cs.payment-refund-assistant)';
COMMENT ON COLUMN catalog_ai_agents.urn IS 'URN urn:argus:agent:{name}';
COMMENT ON COLUMN catalog_ai_agents.display_name IS 'UI 노출명';
COMMENT ON COLUMN catalog_ai_agents.description IS '에이전트 설명 (LLM 자동생성 + 휴먼 승인)';
COMMENT ON COLUMN catalog_ai_agents.version IS '사양 버전 (SemVer 문자열)';
COMMENT ON COLUMN catalog_ai_agents.status IS '라이프사이클 상태 (draft/staging/active/blocked/deprecated/retired)';
COMMENT ON COLUMN catalog_ai_agents.owner_email IS '소유자 이메일';
COMMENT ON COLUMN catalog_ai_agents.department IS '소속 부서';
COMMENT ON COLUMN catalog_ai_agents.category IS '분류 (데이터분석/고객지원/코드생성 등)';
COMMENT ON COLUMN catalog_ai_agents.base_model IS '베이스 모델명 (자유 문자열)';
COMMENT ON COLUMN catalog_ai_agents.base_model_ref IS '사내 등록 모델 참조 catalog_registered_models(id)';
COMMENT ON COLUMN catalog_ai_agents.model_provider IS '모델 제공자';
COMMENT ON COLUMN catalog_ai_agents.framework IS '구현 프레임워크';
COMMENT ON COLUMN catalog_ai_agents.execution_policy IS '실행 정책 (ReAct/Plan-Execute/Sequential/Reflection)';
COMMENT ON COLUMN catalog_ai_agents.max_steps IS '최대 실행 스텝 수';
COMMENT ON COLUMN catalog_ai_agents.memory_type IS '메모리 유형 (stateless/short-term/long-term)';
COMMENT ON COLUMN catalog_ai_agents.is_multi_agent IS '멀티 에이전트 여부';
COMMENT ON COLUMN catalog_ai_agents.endpoint IS '호출 엔드포인트 URL';
COMMENT ON COLUMN catalog_ai_agents.protocol IS '호출 프로토콜 (REST/MCP/A2A)';
COMMENT ON COLUMN catalog_ai_agents.invocation_method IS '호출 방식 (sync/async/streaming)';
COMMENT ON COLUMN catalog_ai_agents.auth_method IS '인증 방식 (API key/OAuth2.1(PKCE)/SSO)';
COMMENT ON COLUMN catalog_ai_agents.pii_handling IS 'PII 처리 정책';
COMMENT ON COLUMN catalog_ai_agents.data_residency IS '데이터 거주지(리전)';
COMMENT ON COLUMN catalog_ai_agents.budget_limit IS '예산 한도';
COMMENT ON COLUMN catalog_ai_agents.hitl_required IS '휴먼 개입(HITL) 필수 여부';
COMMENT ON COLUMN catalog_ai_agents.audit_log_ref IS '감사 로그 참조 위치';
COMMENT ON COLUMN catalog_ai_agents.latency_p50 IS '응답 지연 p50 (ms, 집계 캐시)';
COMMENT ON COLUMN catalog_ai_agents.latency_p95 IS '응답 지연 p95 (ms, 집계 캐시)';
COMMENT ON COLUMN catalog_ai_agents.error_rate IS '에러율 (0~1, 집계 캐시)';
COMMENT ON COLUMN catalog_ai_agents.avg_token_usage IS '평균 토큰 사용량 (집계 캐시)';
COMMENT ON COLUMN catalog_ai_agents.cost_per_call IS '호출당 평균 비용 (집계 캐시)';
COMMENT ON COLUMN catalog_ai_agents.reputation_score IS '종합 신뢰등급 점수 (파생값)';
COMMENT ON COLUMN catalog_ai_agents.capabilities IS '능력 목록 (JSON list[str])';
COMMENT ON COLUMN catalog_ai_agents.input_schema IS '입력 계약 (JSON Schema)';
COMMENT ON COLUMN catalog_ai_agents.output_schema IS '출력 계약 (JSON Schema)';
COMMENT ON COLUMN catalog_ai_agents.supported_languages IS '지원 언어 목록 (JSON list, 예: [ko,en])';
COMMENT ON COLUMN catalog_ai_agents.use_cases IS '활용 사례 목록 (JSON list[str])';
COMMENT ON COLUMN catalog_ai_agents.limitations IS '제약/한계 목록 (JSON list[str])';
COMMENT ON COLUMN catalog_ai_agents.inference_params IS '추론 파라미터 (JSON dict, temperature/top_p 등)';
COMMENT ON COLUMN catalog_ai_agents.guardrails IS '가드레일 정책 (JSON dict, 입출력 필터/금지 행위)';
COMMENT ON COLUMN catalog_ai_agents.rag_config IS 'RAG 설정 (JSON dict, vectorstore/retriever/top_k)';
COMMENT ON COLUMN catalog_ai_agents.network_allowlist IS 'egress 허용 도메인 목록 (JSON list[str])';
COMMENT ON COLUMN catalog_ai_agents.dlp_policies IS 'DLP 정책 목록 (JSON list[str])';
COMMENT ON COLUMN catalog_ai_agents.hitl_config IS 'HITL 정책 설정 (JSON dict, 중요 액션 사람 서명)';
COMMENT ON COLUMN catalog_ai_agents.sub_agents IS '하위 에이전트 구성 (JSON list[dict])';
COMMENT ON COLUMN catalog_ai_agents.tags IS '태그 목록 (JSON list[str])';
COMMENT ON COLUMN catalog_ai_agents.usage_count IS '누적 호출 횟수';
COMMENT ON COLUMN catalog_ai_agents.last_invoked_at IS '최근 호출 시각';
COMMENT ON COLUMN catalog_ai_agents.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_ai_agents.updated_at IS '수정 시각';
COMMENT ON COLUMN catalog_ai_agents.created_by IS '생성자';
COMMENT ON COLUMN catalog_ai_agents.updated_by IS '수정자';

-- catalog_ai_generation_log
COMMENT ON COLUMN catalog_ai_generation_log.id IS 'PK';
COMMENT ON COLUMN catalog_ai_generation_log.entity_type IS '대상 엔티티 유형 (dataset/column/tag/pii)';
COMMENT ON COLUMN catalog_ai_generation_log.entity_id IS '대상 엔티티 ID (dataset_id 또는 schema_field_id)';
COMMENT ON COLUMN catalog_ai_generation_log.dataset_id IS '소속 데이터셋 ID (catalog_datasets(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_ai_generation_log.field_name IS '컬럼 단위 생성 시 대상 컬럼명';
COMMENT ON COLUMN catalog_ai_generation_log.generation_type IS '생성 유형 (description/tag_suggestion/pii_detection)';
COMMENT ON COLUMN catalog_ai_generation_log.generated_text IS 'AI가 생성한 결과 텍스트';
COMMENT ON COLUMN catalog_ai_generation_log.applied IS '생성 결과 실제 적용 여부';
COMMENT ON COLUMN catalog_ai_generation_log.provider IS 'AI 제공자 (예: openai/anthropic)';
COMMENT ON COLUMN catalog_ai_generation_log.model IS '사용한 모델명';
COMMENT ON COLUMN catalog_ai_generation_log.prompt_tokens IS '프롬프트 입력 토큰 수';
COMMENT ON COLUMN catalog_ai_generation_log.completion_tokens IS '응답 생성 토큰 수';
COMMENT ON COLUMN catalog_ai_generation_log.created_at IS '생성 시각';

-- catalog_api_alerts
COMMENT ON TABLE catalog_api_alerts IS 'API 스펙 업로드 시 Breaking 변경 감지로 자동 생성되는 알림';
COMMENT ON COLUMN catalog_api_alerts.id IS 'PK';
COMMENT ON COLUMN catalog_api_alerts.api_id IS '대상 API (catalog_apis(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_api_alerts.from_spec_id IS '변경 전 current 스펙 ID';
COMMENT ON COLUMN catalog_api_alerts.to_spec_id IS '새로 업로드된 스펙 ID';
COMMENT ON COLUMN catalog_api_alerts.from_version IS '변경 전 스펙 버전';
COMMENT ON COLUMN catalog_api_alerts.to_version IS '변경 후 스펙 버전';
COMMENT ON COLUMN catalog_api_alerts.severity IS '심각도 (BREAKING)';
COMMENT ON COLUMN catalog_api_alerts.breaking_count IS '감지된 Breaking 변경 건수';
COMMENT ON COLUMN catalog_api_alerts.summary IS '변경 요약 (한 줄)';
COMMENT ON COLUMN catalog_api_alerts.detail IS '변경 상세 (JSON: removed/changed)';
COMMENT ON COLUMN catalog_api_alerts.status IS '처리 상태 (OPEN/ACKNOWLEDGED)';
COMMENT ON COLUMN catalog_api_alerts.created_by IS '알림 생성자';
COMMENT ON COLUMN catalog_api_alerts.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_api_alerts.acknowledged_by IS '확인 처리자';
COMMENT ON COLUMN catalog_api_alerts.acknowledged_at IS '확인 처리 시각';

-- catalog_api_credentials
COMMENT ON TABLE catalog_api_credentials IS 'API 호출용 자격증명 저장 (시크릿은 Fernet 암호화, Try-it 콘솔에서 서버가 복호화해 주입)';
COMMENT ON COLUMN catalog_api_credentials.id IS 'PK';
COMMENT ON COLUMN catalog_api_credentials.api_id IS '대상 API (catalog_apis(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_api_credentials.scheme_name IS '연결된 보안 스킴 키 (있으면)';
COMMENT ON COLUMN catalog_api_credentials.label IS '자격증명 표시 이름';
COMMENT ON COLUMN catalog_api_credentials.type IS '인증 방식 (apiKey/bearer/basic/oauth2)';
COMMENT ON COLUMN catalog_api_credentials.secret IS '암호화된 시크릿 JSON (Fernet)';
COMMENT ON COLUMN catalog_api_credentials.created_by IS '생성자';
COMMENT ON COLUMN catalog_api_credentials.created_at IS '생성 시각';

-- catalog_api_endpoints
COMMENT ON TABLE catalog_api_endpoints IS 'API 엔드포인트(오퍼레이션) — 메서드/경로/요청·응답 스키마/보안 정의';
COMMENT ON COLUMN catalog_api_endpoints.id IS 'PK';
COMMENT ON COLUMN catalog_api_endpoints.api_id IS '소속 API (catalog_apis(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_api_endpoints.method IS '오퍼레이션 유형 (REST: GET/POST 등, GraphQL: query/mutation, gRPC: unary 등)';
COMMENT ON COLUMN catalog_api_endpoints.path IS '오퍼레이션 식별자 (REST: 경로, GraphQL: 이름, gRPC: Service.Method)';
COMMENT ON COLUMN catalog_api_endpoints.operation_id IS '오퍼레이션 고유 ID (operationId)';
COMMENT ON COLUMN catalog_api_endpoints.summary IS '오퍼레이션 요약';
COMMENT ON COLUMN catalog_api_endpoints.description IS '오퍼레이션 상세 설명';
COMMENT ON COLUMN catalog_api_endpoints.tags IS '분류 태그 목록 (list[str], JSON)';
COMMENT ON COLUMN catalog_api_endpoints.parameters IS '인자/파라미터 정의 목록 (list[dict], JSON)';
COMMENT ON COLUMN catalog_api_endpoints.request_body IS '요청/입력 스키마 (dict, JSON)';
COMMENT ON COLUMN catalog_api_endpoints.responses IS '응답/출력 정의 (dict, JSON)';
COMMENT ON COLUMN catalog_api_endpoints.security IS '보안 요구 사항 목록 (list, JSON)';
COMMENT ON COLUMN catalog_api_endpoints.extra IS '프로토콜별 추가 속성 (soap_action/grpc 메시지/graphql 반환타입 등, JSON)';
COMMENT ON COLUMN catalog_api_endpoints.sort_order IS '표시 정렬 순서';

-- catalog_api_favorites
COMMENT ON TABLE catalog_api_favorites IS '사용자별 API 엔드포인트 즐겨찾기 (method+path 로 식별해 스펙 재업로드에도 유지)';
COMMENT ON COLUMN catalog_api_favorites.id IS 'PK';
COMMENT ON COLUMN catalog_api_favorites.user_key IS '즐겨찾기 소유 사용자 식별자 (username 또는 email)';
COMMENT ON COLUMN catalog_api_favorites.api_id IS '대상 API (catalog_apis(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_api_favorites.method IS '엔드포인트 HTTP 메서드 (GET/POST/PUT/DELETE 등)';
COMMENT ON COLUMN catalog_api_favorites.path IS '엔드포인트 경로';
COMMENT ON COLUMN catalog_api_favorites.created_at IS '생성 시각';

-- catalog_api_invocations
COMMENT ON TABLE catalog_api_invocations IS 'Try-it 콘솔(프록시) API 호출 로그 — 사용량 관측·미터링·입력 이력';
COMMENT ON COLUMN catalog_api_invocations.id IS 'PK';
COMMENT ON COLUMN catalog_api_invocations.api_id IS '호출된 API (catalog_apis(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_api_invocations.method IS 'HTTP 메서드 (GET/POST/PUT/DELETE 등)';
COMMENT ON COLUMN catalog_api_invocations.url IS '실제 호출된 요청 URL';
COMMENT ON COLUMN catalog_api_invocations.status_code IS 'HTTP 응답 상태 코드 (0=네트워크/예외)';
COMMENT ON COLUMN catalog_api_invocations.ok IS '성공 여부 문자열 (2xx/3xx면 true)';
COMMENT ON COLUMN catalog_api_invocations.latency_ms IS '응답 지연(ms)';
COMMENT ON COLUMN catalog_api_invocations.error IS '오류 메시지 (실패 시)';
COMMENT ON COLUMN catalog_api_invocations.called_by IS '호출 사용자 (username 또는 email)';
COMMENT ON COLUMN catalog_api_invocations.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_api_invocations.endpoint_method IS '엔드포인트 템플릿 메서드';
COMMENT ON COLUMN catalog_api_invocations.endpoint_path IS '엔드포인트 템플릿 경로 (파라미터 치환 전)';
COMMENT ON COLUMN catalog_api_invocations.request_input IS '입력 파라미터 이력 (path/query/headers(마스킹)/body JSON)';

-- catalog_api_lineage
COMMENT ON TABLE catalog_api_lineage IS 'API의 제공/소비/의존 리니지 엣지(관계) 저장';
COMMENT ON COLUMN catalog_api_lineage.id IS 'PK';
COMMENT ON COLUMN catalog_api_lineage.api_id IS '대상 API (catalog_apis(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_api_lineage.relation IS '관계 유형 (provides/consumes/depends_on)';
COMMENT ON COLUMN catalog_api_lineage.target_type IS '대상 종류 (api/dataset/model/agent/system)';
COMMENT ON COLUMN catalog_api_lineage.target_ref IS '대상 식별자 (이름/URN/외부 참조)';
COMMENT ON COLUMN catalog_api_lineage.target_label IS '대상 표시명 (선택)';
COMMENT ON COLUMN catalog_api_lineage.note IS '부가 설명 메모';
COMMENT ON COLUMN catalog_api_lineage.created_by IS '생성자';
COMMENT ON COLUMN catalog_api_lineage.created_at IS '생성 시각';

-- catalog_api_security_schemes
COMMENT ON TABLE catalog_api_security_schemes IS 'API의 인증 스킴 정의(OpenAPI securitySchemes) 저장';
COMMENT ON COLUMN catalog_api_security_schemes.id IS 'PK';
COMMENT ON COLUMN catalog_api_security_schemes.api_id IS '소속 API (catalog_apis(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_api_security_schemes.scheme_name IS '스펙상 보안 스킴 키 이름';
COMMENT ON COLUMN catalog_api_security_schemes.type IS '인증 방식 (apiKey/oauth2/http/openIdConnect/mutualTLS)';
COMMENT ON COLUMN catalog_api_security_schemes.config IS '스킴 상세 설정 JSON (in/name/scheme/flows 등)';

-- catalog_api_servers
COMMENT ON TABLE catalog_api_servers IS 'API별 서버/환경(base URL) 목록 — OpenAPI servers 항목';
COMMENT ON COLUMN catalog_api_servers.id IS 'PK';
COMMENT ON COLUMN catalog_api_servers.api_id IS '소속 API (catalog_apis(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_api_servers.url IS '서버 base URL';
COMMENT ON COLUMN catalog_api_servers.description IS '서버 설명';
COMMENT ON COLUMN catalog_api_servers.env IS '배포 환경 (PROD/STAGING/DEV, 선택)';

-- catalog_api_specs
COMMENT ON TABLE catalog_api_specs IS 'API 스펙 버전 이력 (원본 raw 텍스트 + 파싱 요약 결과 저장)';
COMMENT ON COLUMN catalog_api_specs.id IS 'PK';
COMMENT ON COLUMN catalog_api_specs.api_id IS '소속 API (catalog_apis(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_api_specs.version IS '스펙 버전 (api_id별 UNIQUE)';
COMMENT ON COLUMN catalog_api_specs.format IS '스펙 포맷 (openapi2/openapi3 등)';
COMMENT ON COLUMN catalog_api_specs.raw IS '원본 스펙 텍스트 (JSON/YAML 정규화 JSON)';
COMMENT ON COLUMN catalog_api_specs.parsed IS '파싱 요약 (info/servers/securitySchemes 등)';
COMMENT ON COLUMN catalog_api_specs.source_url IS '스펙 원본 URL';
COMMENT ON COLUMN catalog_api_specs.is_current IS '현재 버전 여부 (문자열 ''true''/''false'')';
COMMENT ON COLUMN catalog_api_specs.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_api_specs.created_by IS '생성자';

-- catalog_api_status_history
COMMENT ON TABLE catalog_api_status_history IS 'API 상태 전이 이력 — 상태 변경 시 자동 기록';
COMMENT ON COLUMN catalog_api_status_history.id IS 'PK';
COMMENT ON COLUMN catalog_api_status_history.api_id IS '대상 API (catalog_apis(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_api_status_history.from_status IS '변경 전 상태 (draft/published/deprecated/retired)';
COMMENT ON COLUMN catalog_api_status_history.to_status IS '변경 후 상태 (draft/published/deprecated/retired)';
COMMENT ON COLUMN catalog_api_status_history.note IS '변경 사유·비고 메모';
COMMENT ON COLUMN catalog_api_status_history.changed_by IS '상태를 변경한 사용자';
COMMENT ON COLUMN catalog_api_status_history.changed_at IS '상태 변경 시각';

-- catalog_apis
COMMENT ON TABLE catalog_apis IS '등록된 API 메인 엔티티 (식별/소유/분류/상태/버전/스펙 출처)';
COMMENT ON COLUMN catalog_apis.id IS 'PK';
COMMENT ON COLUMN catalog_apis.name IS 'API 고유 이름 (unique)';
COMMENT ON COLUMN catalog_apis.urn IS 'API URN urn:argus:api:{name} (unique)';
COMMENT ON COLUMN catalog_apis.display_name IS '화면 표시명';
COMMENT ON COLUMN catalog_apis.description IS 'API 설명';
COMMENT ON COLUMN catalog_apis.version IS 'API 버전 (기본 1.0.0)';
COMMENT ON COLUMN catalog_apis.status IS '상태 (draft/published/deprecated/retired)';
COMMENT ON COLUMN catalog_apis.owner_email IS '소유자 이메일';
COMMENT ON COLUMN catalog_apis.department IS '담당 부서';
COMMENT ON COLUMN catalog_apis.category IS '분류 카테고리';
COMMENT ON COLUMN catalog_apis.protocol IS '프로토콜 (REST/GraphQL/gRPC/AsyncAPI)';
COMMENT ON COLUMN catalog_apis.source IS '엔드포인트 출처 (spec=스펙 파싱/manual=수동 등록)';
COMMENT ON COLUMN catalog_apis.spec_format IS '스펙 형식 (openapi2/openapi3/asyncapi 등)';
COMMENT ON COLUMN catalog_apis.base_url IS '대표 서버 기본 base URL';
COMMENT ON COLUMN catalog_apis.base_url_overridden IS 'Base URL 수동 지정 여부 (true 면 스펙이 덮어쓰지 않음)';
COMMENT ON COLUMN catalog_apis.contract_text IS '계약/스키마 문서 원문 (SDL/WSDL/.proto/AsyncAPI 등)';
COMMENT ON COLUMN catalog_apis.contract_url IS '계약/스키마 문서 URL';
COMMENT ON COLUMN catalog_apis.certification IS '인증 상태';
COMMENT ON COLUMN catalog_apis.tier IS '등급 tier';
COMMENT ON COLUMN catalog_apis.tags IS '태그 목록 (list[str])';
COMMENT ON COLUMN catalog_apis.note IS '비고/메모';
COMMENT ON COLUMN catalog_apis.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_apis.updated_at IS '수정 시각';
COMMENT ON COLUMN catalog_apis.created_by IS '생성자';
COMMENT ON COLUMN catalog_apis.updated_by IS '수정자';

-- catalog_categories
COMMENT ON TABLE catalog_categories IS '분류체계(taxonomy) 내부의 분류 노드 — 자기참조 트리 구조';
COMMENT ON COLUMN catalog_categories.id IS 'PK';
COMMENT ON COLUMN catalog_categories.taxonomy_id IS '소속 분류체계 (catalog_taxonomies(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_categories.parent_id IS '상위 분류 노드 (catalog_categories(id) 참조, NULL=루트)';
COMMENT ON COLUMN catalog_categories.code IS '분류 코드/slug (선택)';
COMMENT ON COLUMN catalog_categories.name IS '분류 노드 이름';
COMMENT ON COLUMN catalog_categories.description IS '분류 노드 설명';
COMMENT ON COLUMN catalog_categories.sort_order IS '형제 노드 간 정렬 순서';
COMMENT ON COLUMN catalog_categories.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_categories.updated_at IS '수정 시각';

-- catalog_code_group
COMMENT ON COLUMN catalog_code_group.id IS 'PK';
COMMENT ON COLUMN catalog_code_group.dictionary_id IS '소속 표준 사전 (catalog_standard_dictionary(id) 참조)';
COMMENT ON COLUMN catalog_code_group.group_name IS '코드 그룹 한글명';
COMMENT ON COLUMN catalog_code_group.group_english IS '코드 그룹 영문명';
COMMENT ON COLUMN catalog_code_group.description IS '코드 그룹 설명';
COMMENT ON COLUMN catalog_code_group.status IS '상태 (ACTIVE/INACTIVE)';
COMMENT ON COLUMN catalog_code_group.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_code_group.updated_at IS '수정 시각';

-- catalog_code_value
COMMENT ON COLUMN catalog_code_value.id IS 'PK';
COMMENT ON COLUMN catalog_code_value.code_group_id IS '소속 코드 그룹 (catalog_code_group(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_code_value.code_value IS '코드 값 (예: M)';
COMMENT ON COLUMN catalog_code_value.code_name IS '코드명 한글 (예: 남성)';
COMMENT ON COLUMN catalog_code_value.code_english IS '코드명 영문 (예: Male)';
COMMENT ON COLUMN catalog_code_value.description IS '코드 설명';
COMMENT ON COLUMN catalog_code_value.sort_order IS '정렬 순서 (오름차순)';
COMMENT ON COLUMN catalog_code_value.is_active IS '활성 여부 (true/false)';
COMMENT ON COLUMN catalog_code_value.created_at IS '생성 시각';

-- catalog_comments
COMMENT ON COLUMN catalog_comments.id IS 'PK';
COMMENT ON COLUMN catalog_comments.entity_type IS '댓글 대상 엔티티 유형 (dataset/model/glossary 등)';
COMMENT ON COLUMN catalog_comments.entity_id IS '댓글 대상 엔티티 식별자 (FK 아님, 다형성 참조)';
COMMENT ON COLUMN catalog_comments.parent_id IS '부모 댓글 (catalog_comments(id) 참조, NULL이면 최상위)';
COMMENT ON COLUMN catalog_comments.root_id IS '스레드 최상위 댓글 (catalog_comments(id) 참조)';
COMMENT ON COLUMN catalog_comments.depth IS '댓글 중첩 깊이 (0=최상위)';
COMMENT ON COLUMN catalog_comments.content IS '댓글 본문 (서식 포함)';
COMMENT ON COLUMN catalog_comments.content_plain IS '댓글 본문 평문 (검색·미리보기용)';
COMMENT ON COLUMN catalog_comments.author_name IS '작성자 표시 이름';
COMMENT ON COLUMN catalog_comments.author_email IS '작성자 이메일';
COMMENT ON COLUMN catalog_comments.author_avatar IS '작성자 아바타 이미지 URL';
COMMENT ON COLUMN catalog_comments.reply_count IS '보이는 직접 답글 수 (삭제됐어도 보이는 답글이 있으면 포함, 비정규화 캐시값)';
COMMENT ON COLUMN catalog_comments.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_comments.updated_at IS '수정 시각';
COMMENT ON COLUMN catalog_comments.is_deleted IS '소프트 삭제 여부';
COMMENT ON COLUMN catalog_comments.category IS '댓글 분류 (general/suggestion/feature/bug)';

-- catalog_configuration
COMMENT ON COLUMN catalog_configuration.id IS 'PK';
COMMENT ON COLUMN catalog_configuration.category IS '설정 분류 카테고리 (예: storage)';
COMMENT ON COLUMN catalog_configuration.config_key IS '설정 키 (고유)';
COMMENT ON COLUMN catalog_configuration.config_value IS '설정 값 (문자열)';
COMMENT ON COLUMN catalog_configuration.description IS '설정 항목 설명';
COMMENT ON COLUMN catalog_configuration.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_configuration.updated_at IS '수정 시각';

-- catalog_data_profile
COMMENT ON COLUMN catalog_data_profile.id IS 'PK';
COMMENT ON COLUMN catalog_data_profile.dataset_id IS '대상 데이터셋 (catalog_datasets(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_data_profile.row_count IS '프로파일링 시점의 전체 행 수';
COMMENT ON COLUMN catalog_data_profile.profile_json IS '컬럼별 통계 결과 JSON 배열 (null 비율·distinct·min/max 등)';
COMMENT ON COLUMN catalog_data_profile.profiled_at IS '프로파일링 수행 시각';

-- catalog_dataset_categories
COMMENT ON TABLE catalog_dataset_categories IS '데이터셋과 분류 노드의 N:M 매핑 테이블';
COMMENT ON COLUMN catalog_dataset_categories.id IS 'PK';
COMMENT ON COLUMN catalog_dataset_categories.dataset_id IS '데이터셋 ID (catalog_datasets(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_dataset_categories.category_id IS '분류 노드 ID (catalog_categories(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_dataset_categories.created_at IS '생성 시각';

-- catalog_dataset_embeddings
COMMENT ON COLUMN catalog_dataset_embeddings.id IS 'PK';
COMMENT ON COLUMN catalog_dataset_embeddings.dataset_id IS '대상 데이터셋 (catalog_datasets(id) 참조, UNIQUE, CASCADE 삭제)';
COMMENT ON COLUMN catalog_dataset_embeddings.embedding IS '임베딩 벡터 (pgvector, 384차원)';
COMMENT ON COLUMN catalog_dataset_embeddings.source_text IS '임베딩 생성에 사용된 원본 텍스트 (변경 감지용)';
COMMENT ON COLUMN catalog_dataset_embeddings.model_name IS '임베딩 생성 모델명';
COMMENT ON COLUMN catalog_dataset_embeddings.provider IS '임베딩 제공자 (예: openai/huggingface)';
COMMENT ON COLUMN catalog_dataset_embeddings.dimension IS '임베딩 벡터 차원 수 (기본 384)';
COMMENT ON COLUMN catalog_dataset_embeddings.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_dataset_embeddings.updated_at IS '수정 시각';

-- catalog_dataset_glossary_terms
COMMENT ON COLUMN catalog_dataset_glossary_terms.id IS 'PK';
COMMENT ON COLUMN catalog_dataset_glossary_terms.dataset_id IS '데이터셋 ID (catalog_datasets(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_dataset_glossary_terms.term_id IS '용어집 용어 ID (catalog_glossary_terms(id) 참조, ON DELETE CASCADE)';

-- catalog_dataset_properties
COMMENT ON COLUMN catalog_dataset_properties.id IS 'PK';
COMMENT ON COLUMN catalog_dataset_properties.dataset_id IS '소속 데이터셋 (catalog_datasets(id) 참조, 삭제 시 CASCADE)';
COMMENT ON COLUMN catalog_dataset_properties.property_key IS '속성 키 (dataset_id와 함께 유일)';
COMMENT ON COLUMN catalog_dataset_properties.property_value IS '속성 값 (문자열)';

-- catalog_dataset_schemas
COMMENT ON COLUMN catalog_dataset_schemas.id IS 'PK';
COMMENT ON COLUMN catalog_dataset_schemas.dataset_id IS '소속 데이터셋 (catalog_datasets(id) 참조, 삭제 시 CASCADE)';
COMMENT ON COLUMN catalog_dataset_schemas.field_path IS '필드(컬럼) 경로/이름';
COMMENT ON COLUMN catalog_dataset_schemas.field_type IS '논리 데이터 타입';
COMMENT ON COLUMN catalog_dataset_schemas.native_type IS '데이터 소스 원본 타입';
COMMENT ON COLUMN catalog_dataset_schemas.description IS '필드 설명';
COMMENT ON COLUMN catalog_dataset_schemas.nullable IS 'NULL 허용 여부 ("true"/"false")';
COMMENT ON COLUMN catalog_dataset_schemas.ordinal IS '필드 정렬 순서(0-base)';
COMMENT ON COLUMN catalog_dataset_schemas.is_primary_key IS '기본키 여부 ("true"/"false")';
COMMENT ON COLUMN catalog_dataset_schemas.is_indexed IS '인덱스 여부 ("true"/"false")';
COMMENT ON COLUMN catalog_dataset_schemas.is_unique IS '유니크 제약 여부 ("true"/"false")';
COMMENT ON COLUMN catalog_dataset_schemas.is_partition_key IS '파티션 키 여부 ("true"/"false")';
COMMENT ON COLUMN catalog_dataset_schemas.is_distribution_key IS '분산 키 여부 ("true"/"false")';

-- catalog_dataset_tags
COMMENT ON COLUMN catalog_dataset_tags.id IS 'PK';
COMMENT ON COLUMN catalog_dataset_tags.dataset_id IS '데이터셋 ID (catalog_datasets(id) 참조, 삭제 시 CASCADE)';
COMMENT ON COLUMN catalog_dataset_tags.tag_id IS '태그 ID (catalog_tags(id) 참조, 삭제 시 CASCADE)';


-- catalog_datasets
COMMENT ON COLUMN catalog_datasets.id IS 'PK';
COMMENT ON COLUMN catalog_datasets.urn IS '데이터셋 URN urn:argus:dataset:{카탈로그 키}:{경로} (unique, design/urn-design.md)';
COMMENT ON COLUMN catalog_datasets.name IS '데이터셋 물리명';
COMMENT ON COLUMN catalog_datasets.datasource_id IS '소속 데이터 소스 (catalog_datasources(id) 참조)';
COMMENT ON COLUMN catalog_datasets.summary IS '한 줄 요약 (목록/검색 카드 노출용)';
COMMENT ON COLUMN catalog_datasets.description IS '상세 설명';
COMMENT ON COLUMN catalog_datasets.origin IS '환경 구분 (DEV/STAGING/PROD)';
COMMENT ON COLUMN catalog_datasets.qualified_name IS '경로 — 플랫폼별 고정 깊이, 인코딩하지 않음 (예: db.schema.table)';
COMMENT ON COLUMN catalog_datasets.status IS '데이터셋 상태 (active/inactive 등)';
COMMENT ON COLUMN catalog_datasets.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_datasets.updated_at IS '수정 시각';
COMMENT ON COLUMN catalog_datasets.table_type IS '테이블 유형 (TABLE/VIEW/TOPIC/FILE 등)';
COMMENT ON COLUMN catalog_datasets.storage_format IS '저장 포맷 (PARQUET/ORC/CSV 등)';
COMMENT ON COLUMN catalog_datasets.datasource_properties IS '데이터 소스별 부가 메타데이터 (JSON)';
COMMENT ON COLUMN catalog_datasets.ddl IS 'CREATE TABLE DDL 원문 (sync 어댑터가 채움)';
COMMENT ON COLUMN catalog_datasets.is_synced IS '메타데이터 동기화 여부 ("true"/"false")';

-- catalog_datasource_configurations
COMMENT ON COLUMN catalog_datasource_configurations.id IS 'PK';
COMMENT ON COLUMN catalog_datasource_configurations.datasource_id IS '데이터소스 (catalog_datasources(id) 참조, UNIQUE·ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_datasource_configurations.config_json IS '접속·인증·옵션 설정 JSON (JDBC URL, 자격 증명 등)';
COMMENT ON COLUMN catalog_datasource_configurations.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_datasource_configurations.updated_at IS '수정 시각';

-- catalog_datasource_data_types
COMMENT ON COLUMN catalog_datasource_data_types.id IS 'PK';
COMMENT ON COLUMN catalog_datasource_data_types.datasource_id IS '소속 데이터 소스 (catalog_datasources(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_datasource_data_types.type_name IS '데이터 타입 이름 (예: VARCHAR, BIGINT, TIMESTAMP)';
COMMENT ON COLUMN catalog_datasource_data_types.type_category IS '타입 분류 (예: STRING/NUMERIC/DATETIME/BINARY)';
COMMENT ON COLUMN catalog_datasource_data_types.description IS '타입 설명';
COMMENT ON COLUMN catalog_datasource_data_types.ordinal IS '표시 정렬 순서';

-- catalog_datasource_features
COMMENT ON COLUMN catalog_datasource_features.id IS 'PK';
COMMENT ON COLUMN catalog_datasource_features.datasource_id IS '소속 데이터소스 (catalog_datasources(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_datasource_features.feature_key IS '파라미터 식별 키 (datasource_id와 함께 유니크)';
COMMENT ON COLUMN catalog_datasource_features.display_name IS '화면 표시용 이름';
COMMENT ON COLUMN catalog_datasource_features.description IS '파라미터 설명';
COMMENT ON COLUMN catalog_datasource_features.value_type IS '값 자료형 (string/int/bool 등)';
COMMENT ON COLUMN catalog_datasource_features.is_required IS '필수 입력 여부 (문자열 true/false)';
COMMENT ON COLUMN catalog_datasource_features.ordinal IS '표시 정렬 순서';

-- catalog_datasource_storage_formats
COMMENT ON COLUMN catalog_datasource_storage_formats.id IS 'PK';
COMMENT ON COLUMN catalog_datasource_storage_formats.datasource_id IS '소속 데이터소스 (catalog_datasources(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_datasource_storage_formats.format_name IS '포맷 식별 코드 (예: PARQUET/ORC/CSV)';
COMMENT ON COLUMN catalog_datasource_storage_formats.display_name IS '화면 표시용 포맷 이름';
COMMENT ON COLUMN catalog_datasource_storage_formats.description IS '포맷 설명';
COMMENT ON COLUMN catalog_datasource_storage_formats.is_default IS '기본 포맷 여부 (true/false 문자열)';
COMMENT ON COLUMN catalog_datasource_storage_formats.ordinal IS '표시 정렬 순서';

-- catalog_datasource_table_types
COMMENT ON COLUMN catalog_datasource_table_types.id IS 'PK';
COMMENT ON COLUMN catalog_datasource_table_types.datasource_id IS '소속 데이터소스 (catalog_datasources(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_datasource_table_types.type_name IS '테이블 타입 코드 (TABLE/VIEW/MATERIALIZED_VIEW 등)';
COMMENT ON COLUMN catalog_datasource_table_types.display_name IS 'UI 표시용 타입 이름';
COMMENT ON COLUMN catalog_datasource_table_types.description IS '타입 설명';
COMMENT ON COLUMN catalog_datasource_table_types.is_default IS '기본 선택 타입 여부 (문자열 ''true''/''false'')';
COMMENT ON COLUMN catalog_datasource_table_types.ordinal IS 'UI 정렬 순서 (오름차순)';

-- catalog_datasources
COMMENT ON COLUMN catalog_datasources.id IS 'PK';
COMMENT ON COLUMN catalog_datasources.name IS '데이터 소스 표시 이름';
COMMENT ON COLUMN catalog_datasources.logo_url IS '데이터 소스 로고 이미지 URL';
COMMENT ON COLUMN catalog_datasources.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_datasources.datasource_id IS '데이터 소스 외부 식별자 ({type}-{ms타임스탬프hex}{랜덤hex} 형식, 고유)';
COMMENT ON COLUMN catalog_datasources.type IS '데이터 소스 플랫폼 유형 (예: hive/trino/postgres)';
COMMENT ON COLUMN catalog_datasources.origin IS '환경 구분 (DEV/STAGING/PROD), 수정 가능 — 변경 시 소속 데이터셋 origin 에 전파';

-- catalog_entity_embeddings
COMMENT ON COLUMN catalog_entity_embeddings.id IS 'PK';
COMMENT ON COLUMN catalog_entity_embeddings.entity_type IS '대상 엔티티 종류 (glossary_term/ai_agent/api)';
COMMENT ON COLUMN catalog_entity_embeddings.entity_id IS '엔티티 식별자 (entity_type별 원본 테이블 PK 참조)';
COMMENT ON COLUMN catalog_entity_embeddings.embedding IS 'pgvector 임베딩 벡터 (384차원)';
COMMENT ON COLUMN catalog_entity_embeddings.source_text IS '임베딩 생성에 사용된 원본 텍스트 (변경 감지용)';
COMMENT ON COLUMN catalog_entity_embeddings.model_name IS '임베딩 생성 모델명';
COMMENT ON COLUMN catalog_entity_embeddings.provider IS '임베딩 제공자 (provider 식별자)';
COMMENT ON COLUMN catalog_entity_embeddings.dimension IS '임베딩 벡터 차원 수 (기본 384)';
COMMENT ON COLUMN catalog_entity_embeddings.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_entity_embeddings.updated_at IS '수정 시각';

-- catalog_glossary_terms
COMMENT ON COLUMN catalog_glossary_terms.id IS 'PK';
COMMENT ON COLUMN catalog_glossary_terms.name IS '용어명 (유형(term_type)별 고유)';
COMMENT ON COLUMN catalog_glossary_terms.description IS '용어 설명';
COMMENT ON COLUMN catalog_glossary_terms.parent_id IS '상위 용어 ID (catalog_glossary_terms(id) 자기참조, 계층 구조)';
COMMENT ON COLUMN catalog_glossary_terms.term_type IS '항목 유형 (CATEGORY/TERM)';
COMMENT ON COLUMN catalog_glossary_terms.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_glossary_terms.updated_at IS '수정 시각';

-- catalog_model_card
COMMENT ON COLUMN catalog_model_card.id IS 'PK';
COMMENT ON COLUMN catalog_model_card.model_id IS '대상 모델 (catalog_registered_models(id) 참조, 1:1)';
COMMENT ON COLUMN catalog_model_card.purpose IS '모델의 용도·목적 설명';
COMMENT ON COLUMN catalog_model_card.performance IS '성능 지표·평가 결과 설명';
COMMENT ON COLUMN catalog_model_card.limitations IS '모델의 한계·주의사항';
COMMENT ON COLUMN catalog_model_card.training_data IS '학습 데이터 출처·구성 설명';
COMMENT ON COLUMN catalog_model_card.framework IS '학습/추론 프레임워크명';
COMMENT ON COLUMN catalog_model_card.license IS '모델 라이선스';
COMMENT ON COLUMN catalog_model_card.contact IS '담당자·문의처';
COMMENT ON COLUMN catalog_model_card.updated_at IS '수정 시각';

-- catalog_model_dataset_lineage
COMMENT ON COLUMN catalog_model_dataset_lineage.id IS 'PK';
COMMENT ON COLUMN catalog_model_dataset_lineage.model_id IS '등록 모델 ID (catalog_registered_models(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_model_dataset_lineage.model_version IS '연관된 모델 버전 번호';
COMMENT ON COLUMN catalog_model_dataset_lineage.dataset_id IS '데이터셋 ID (catalog_datasets(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_model_dataset_lineage.relation_type IS '연관 유형 (TRAINING_DATA/EVALUATION_DATA/FEATURE_SOURCE)';
COMMENT ON COLUMN catalog_model_dataset_lineage.description IS '리니지 설명';
COMMENT ON COLUMN catalog_model_dataset_lineage.created_at IS '생성 시각';

-- catalog_model_download_log
COMMENT ON COLUMN catalog_model_download_log.id IS 'PK';
COMMENT ON COLUMN catalog_model_download_log.model_name IS '대상 모델 이름';
COMMENT ON COLUMN catalog_model_download_log.version IS '모델 버전 번호';
COMMENT ON COLUMN catalog_model_download_log.download_type IS '다운로드 유형 (load=MLflow, pull=SDK, download=단일 파일)';
COMMENT ON COLUMN catalog_model_download_log.client_ip IS '요청 클라이언트 IP (IPv4/IPv6)';
COMMENT ON COLUMN catalog_model_download_log.user_agent IS '요청 User-Agent 문자열';
COMMENT ON COLUMN catalog_model_download_log.downloaded_at IS '다운로드 발생 시각';

-- catalog_model_metrics
COMMENT ON COLUMN catalog_model_metrics.id IS 'PK';
COMMENT ON COLUMN catalog_model_metrics.model_id IS '등록 모델 ID (catalog_registered_models(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_model_metrics.version IS '모델 버전 번호';
COMMENT ON COLUMN catalog_model_metrics.metric_key IS '지표 이름 (예: accuracy, f1, precision)';
COMMENT ON COLUMN catalog_model_metrics.metric_value IS '지표 값 (DECIMAL(15,6))';
COMMENT ON COLUMN catalog_model_metrics.recorded_at IS '기록 시각';

-- catalog_model_versions
COMMENT ON COLUMN catalog_model_versions.id IS 'PK';
COMMENT ON COLUMN catalog_model_versions.model_id IS '등록 모델 (catalog_registered_models(id) 참조)';
COMMENT ON COLUMN catalog_model_versions.version IS '모델별 자동 증가 버전 번호 (1,2,3...)';
COMMENT ON COLUMN catalog_model_versions.source IS 'MLflow 아티팩트 소스 URI (예: models:/m-abc123)';
COMMENT ON COLUMN catalog_model_versions.run_id IS '이 버전을 생성한 MLflow run ID';
COMMENT ON COLUMN catalog_model_versions.run_link IS 'MLflow run UI 링크 (선택)';
COMMENT ON COLUMN catalog_model_versions.description IS '버전 설명';
COMMENT ON COLUMN catalog_model_versions.status IS '등록 상태 (PENDING_REGISTRATION/READY/FAILED_REGISTRATION)';
COMMENT ON COLUMN catalog_model_versions.status_message IS '상태 사유 메시지 (예: 등록 중 모델 삭제)';
COMMENT ON COLUMN catalog_model_versions.storage_location IS '버전별 아티팩트 저장 경로 (file:///.../{name}/versions/{ver}/)';
COMMENT ON COLUMN catalog_model_versions.artifact_count IS 'finalize 시점 집계한 아티팩트 파일 수';
COMMENT ON COLUMN catalog_model_versions.artifact_size IS 'finalize 시점 집계한 아티팩트 총 크기(byte)';
COMMENT ON COLUMN catalog_model_versions.finished_at IS 'finalize 호출 시각 (NULL=미완료)';
COMMENT ON COLUMN catalog_model_versions.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_model_versions.updated_at IS '수정 시각';
COMMENT ON COLUMN catalog_model_versions.created_by IS '생성자';
COMMENT ON COLUMN catalog_model_versions.updated_by IS '수정자';
COMMENT ON COLUMN catalog_model_versions.stage IS '배포 스테이지 (NONE/STAGING/PRODUCTION/ARCHIVED)';
COMMENT ON COLUMN catalog_model_versions.stage_changed_at IS '스테이지 변경 시각';
COMMENT ON COLUMN catalog_model_versions.stage_changed_by IS '스테이지 변경자';

-- catalog_models
COMMENT ON COLUMN catalog_models.id IS 'PK';
COMMENT ON COLUMN catalog_models.model_version_id IS 'catalog_model_versions(id) 참조 (ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_models.model_name IS '모델 이름 (version과 UNIQUE)';
COMMENT ON COLUMN catalog_models.version IS '모델 버전 번호 (model_name과 UNIQUE)';
COMMENT ON COLUMN catalog_models.predict_fn IS 'MLmodel의 예측 함수명 (예: predict)';
COMMENT ON COLUMN catalog_models.python_version IS '모델 학습 환경 Python 버전';
COMMENT ON COLUMN catalog_models.serialization_format IS '모델 직렬화 포맷 (예: cloudpickle)';
COMMENT ON COLUMN catalog_models.sklearn_version IS 'scikit-learn 버전';
COMMENT ON COLUMN catalog_models.mlflow_version IS 'MLflow 버전';
COMMENT ON COLUMN catalog_models.mlflow_model_id IS 'MLflow 모델 식별자';
COMMENT ON COLUMN catalog_models.flavor IS '대표 MLflow flavor (python_function 제외 첫 flavor — sklearn/pytorch/xgboost 등)';
COMMENT ON COLUMN catalog_models.flavor_version IS '대표 flavor 라이브러리 버전';
COMMENT ON COLUMN catalog_models.model_size_bytes IS '모델 아티팩트 크기(byte)';
COMMENT ON COLUMN catalog_models.utc_time_created IS 'MLmodel 생성 시각 (UTC 원본 문자열)';
COMMENT ON COLUMN catalog_models.time_created IS '생성 시각 (서버 로컬 타임존 변환값)';
COMMENT ON COLUMN catalog_models.requirements IS 'requirements.txt 원본 내용';
COMMENT ON COLUMN catalog_models.conda IS 'conda.yaml 원본 내용';
COMMENT ON COLUMN catalog_models.python_env IS 'python_env.yaml 원본 내용';
COMMENT ON COLUMN catalog_models.created_at IS '레코드 생성 시각';
COMMENT ON COLUMN catalog_models.manifest IS 'OCI 매니페스트 원본 내용';
COMMENT ON COLUMN catalog_models.config IS 'OCI config 원본 내용';
COMMENT ON COLUMN catalog_models.content_digest IS 'OCI 콘텐츠 다이제스트 해시';
COMMENT ON COLUMN catalog_models.source_type IS '모델 출처 (mlflow/huggingface/local/oras)';

-- catalog_oci_model_download_log
COMMENT ON COLUMN catalog_oci_model_download_log.id IS 'PK';
COMMENT ON COLUMN catalog_oci_model_download_log.model_name IS '다운로드 대상 모델 이름';
COMMENT ON COLUMN catalog_oci_model_download_log.version IS '다운로드 대상 모델 버전';
COMMENT ON COLUMN catalog_oci_model_download_log.download_type IS '다운로드 유형 (download/pull)';
COMMENT ON COLUMN catalog_oci_model_download_log.client_ip IS '요청 클라이언트 IP (IPv4/IPv6)';
COMMENT ON COLUMN catalog_oci_model_download_log.user_agent IS '요청 클라이언트 User-Agent';
COMMENT ON COLUMN catalog_oci_model_download_log.downloaded_at IS '다운로드 발생 시각';

-- catalog_oci_model_lineage
COMMENT ON COLUMN catalog_oci_model_lineage.id IS 'PK';
COMMENT ON COLUMN catalog_oci_model_lineage.model_id IS '대상 OCI 모델 (catalog_oci_models(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_oci_model_lineage.source_type IS '연관 자원 유형 (dataset/model/huggingface 등)';
COMMENT ON COLUMN catalog_oci_model_lineage.source_id IS '연관 자원 식별자';
COMMENT ON COLUMN catalog_oci_model_lineage.source_name IS '연관 자원 표시명';
COMMENT ON COLUMN catalog_oci_model_lineage.relation_type IS '관계 유형 (trained_on/derived_from 등)';
COMMENT ON COLUMN catalog_oci_model_lineage.description IS '관계 설명';
COMMENT ON COLUMN catalog_oci_model_lineage.created_at IS '생성 시각';

-- catalog_oci_model_tags
COMMENT ON COLUMN catalog_oci_model_tags.id IS 'PK';
COMMENT ON COLUMN catalog_oci_model_tags.model_id IS 'OCI 모델 ID (catalog_oci_models(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_oci_model_tags.tag_id IS '태그 ID (catalog_tags(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_oci_model_tags.created_at IS '생성 시각';

-- catalog_oci_model_versions
COMMENT ON COLUMN catalog_oci_model_versions.id IS 'PK';
COMMENT ON COLUMN catalog_oci_model_versions.model_id IS '소속 모델 (catalog_oci_models(id) 참조, CASCADE 삭제)';
COMMENT ON COLUMN catalog_oci_model_versions.version IS '모델 버전 번호 (model_id별 UNIQUE)';
COMMENT ON COLUMN catalog_oci_model_versions.manifest IS 'OCI manifest.json 원문';
COMMENT ON COLUMN catalog_oci_model_versions.content_digest IS '아티팩트 콘텐츠 다이제스트 (sha256 해시)';
COMMENT ON COLUMN catalog_oci_model_versions.file_count IS '버전에 포함된 파일 개수';
COMMENT ON COLUMN catalog_oci_model_versions.total_size IS '아티팩트 전체 크기(byte)';
COMMENT ON COLUMN catalog_oci_model_versions.metadata IS '추가 메타데이터 (JSONB)';
COMMENT ON COLUMN catalog_oci_model_versions.status IS '버전 상태 (ready 등)';
COMMENT ON COLUMN catalog_oci_model_versions.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_oci_model_versions.updated_at IS '마지막 변경 시각 (가져오는 동안 진행 표시로 주기 갱신)';

-- catalog_oci_models
COMMENT ON COLUMN catalog_oci_models.id IS 'PK';
COMMENT ON COLUMN catalog_oci_models.name IS '모델 고유 이름 (UNIQUE, 식별자)';
COMMENT ON COLUMN catalog_oci_models.display_name IS '화면 표시용 모델 이름';
COMMENT ON COLUMN catalog_oci_models.description IS '모델 요약 설명';
COMMENT ON COLUMN catalog_oci_models.readme IS '모델 상세 문서 (Markdown README)';
COMMENT ON COLUMN catalog_oci_models.task IS '수행 작업 유형 (예: classification/nlp 등 task 코드)';
COMMENT ON COLUMN catalog_oci_models.framework IS '사용 프레임워크 (예: pytorch/tensorflow)';
COMMENT ON COLUMN catalog_oci_models.language IS '지원 언어 코드 (예: ko/en)';
COMMENT ON COLUMN catalog_oci_models.license IS '라이선스 식별자 (예: Apache-2.0)';
COMMENT ON COLUMN catalog_oci_models.source_type IS '모델 출처 유형 (예: huggingface/upload 등)';
COMMENT ON COLUMN catalog_oci_models.source_id IS '출처 식별자 (원본 모델 ID/경로)';
COMMENT ON COLUMN catalog_oci_models.source_revision IS '출처 리비전 (커밋/브랜치/태그)';
COMMENT ON COLUMN catalog_oci_models.bucket IS '아티팩트 저장 OCI 버킷명';
COMMENT ON COLUMN catalog_oci_models.storage_prefix IS '버킷 내 저장 경로 prefix';
COMMENT ON COLUMN catalog_oci_models.owner IS '모델 소유자(담당자)';
COMMENT ON COLUMN catalog_oci_models.version_count IS '등록된 버전 수 (비정규화 집계)';
COMMENT ON COLUMN catalog_oci_models.total_size IS '전체 아티팩트 크기(byte, 비정규화 집계)';
COMMENT ON COLUMN catalog_oci_models.download_count IS '누적 다운로드 횟수 (비정규화 집계)';
COMMENT ON COLUMN catalog_oci_models.status IS '라이프사이클 상태 (draft/review/approved/production/deprecated/archived)';
COMMENT ON COLUMN catalog_oci_models.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_oci_models.updated_at IS '수정 시각';

-- catalog_organizations
COMMENT ON TABLE catalog_organizations IS '조직 계층(부서/팀) 트리를 저장하는 마스터 테이블';
COMMENT ON COLUMN catalog_organizations.id IS 'PK';
COMMENT ON COLUMN catalog_organizations.code IS 'URL/외부참조용 slug (고유, 자동 생성)';
COMMENT ON COLUMN catalog_organizations.name IS '조직 이름 (동일 부모 내 중복 불가)';
COMMENT ON COLUMN catalog_organizations.parent_id IS '상위 조직 ID (catalog_organizations(id) 참조, NULL=루트)';
COMMENT ON COLUMN catalog_organizations.description IS '조직 상세 설명';
COMMENT ON COLUMN catalog_organizations.sort_order IS '같은 부모 내 형제 정렬 순서';
COMMENT ON COLUMN catalog_organizations.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_organizations.updated_at IS '수정 시각';

-- catalog_owners
COMMENT ON COLUMN catalog_owners.id IS 'PK';
COMMENT ON COLUMN catalog_owners.dataset_id IS '대상 데이터셋 (catalog_datasets(id) 참조)';
COMMENT ON COLUMN catalog_owners.owner_name IS '소유자 이름(사람 또는 팀)';
COMMENT ON COLUMN catalog_owners.owner_type IS '소유자 유형 (TECHNICAL_OWNER/BUSINESS_OWNER 등)';
COMMENT ON COLUMN catalog_owners.created_at IS '생성 시각';

-- catalog_quality_result
COMMENT ON COLUMN catalog_quality_result.id IS 'PK';
COMMENT ON COLUMN catalog_quality_result.rule_id IS '품질 규칙 ID (catalog_quality_rule(id) 참조)';
COMMENT ON COLUMN catalog_quality_result.dataset_id IS '대상 데이터셋 ID (catalog_datasets(id) 참조)';
COMMENT ON COLUMN catalog_quality_result.passed IS '규칙 통과 여부 (true/false)';
COMMENT ON COLUMN catalog_quality_result.actual_value IS '실제 측정값 또는 위반 건수';
COMMENT ON COLUMN catalog_quality_result.detail IS '실행 상세 메시지/사유';
COMMENT ON COLUMN catalog_quality_result.checked_at IS '검사 실행 시각';

-- catalog_quality_rule
COMMENT ON COLUMN catalog_quality_rule.id IS 'PK';
COMMENT ON COLUMN catalog_quality_rule.dataset_id IS '검사 대상 데이터셋 (catalog_datasets(id) 참조)';
COMMENT ON COLUMN catalog_quality_rule.rule_name IS '룰 이름';
COMMENT ON COLUMN catalog_quality_rule.check_type IS '검사 유형 (NOT_NULL/UNIQUE/MIN_VALUE/MAX_VALUE/ACCEPTED_VALUES/REGEX/ROW_COUNT/FRESHNESS/CUSTOM_SQL)';
COMMENT ON COLUMN catalog_quality_rule.column_name IS '검사 대상 컬럼명 (테이블 단위 검사면 NULL)';
COMMENT ON COLUMN catalog_quality_rule.expected_value IS '기대값·검사 설정 (JSON)';
COMMENT ON COLUMN catalog_quality_rule.threshold IS '통과 임계값 (%)';
COMMENT ON COLUMN catalog_quality_rule.severity IS '심각도 (WARNING/ERROR 등, 기본 WARNING)';
COMMENT ON COLUMN catalog_quality_rule.is_active IS '활성화 여부 (true/false)';
COMMENT ON COLUMN catalog_quality_rule.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_quality_rule.updated_at IS '수정 시각';

-- catalog_quality_score
COMMENT ON COLUMN catalog_quality_score.id IS 'PK';
COMMENT ON COLUMN catalog_quality_score.dataset_id IS '대상 데이터셋 (catalog_datasets(id) 참조, 삭제 시 CASCADE)';
COMMENT ON COLUMN catalog_quality_score.score IS '품질 점수 (통과/전체*100, %)';
COMMENT ON COLUMN catalog_quality_score.total_rules IS '평가한 전체 규칙 수';
COMMENT ON COLUMN catalog_quality_score.passed_rules IS '통과한 규칙 수';
COMMENT ON COLUMN catalog_quality_score.warning_rules IS '경고(WARNING) 발생 규칙 수';
COMMENT ON COLUMN catalog_quality_score.failed_rules IS '실패한 규칙 수';
COMMENT ON COLUMN catalog_quality_score.scored_at IS '점수 산정 시각';

-- catalog_registered_models
COMMENT ON COLUMN catalog_registered_models.id IS 'PK';
COMMENT ON COLUMN catalog_registered_models.name IS '3단 모델 이름 (catalog.schema.model, 전역 고유)';
COMMENT ON COLUMN catalog_registered_models.urn IS '모델 URN urn:argus:model:{name} (전역 고유)';
COMMENT ON COLUMN catalog_registered_models.datasource_id IS '연결된 데이터소스 (catalog_datasources(id) 참조, 삭제 시 NULL)';
COMMENT ON COLUMN catalog_registered_models.description IS '모델 설명';
COMMENT ON COLUMN catalog_registered_models.owner IS '모델 소유자';
COMMENT ON COLUMN catalog_registered_models.storage_location IS '아티팩트 기본 저장 경로 (file:// 또는 s3://)';
COMMENT ON COLUMN catalog_registered_models.max_version_number IS '생성된 최대 버전 번호 (버전마다 자동 증가)';
COMMENT ON COLUMN catalog_registered_models.status IS '모델 상태 (active/deleted, soft delete)';
COMMENT ON COLUMN catalog_registered_models.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_registered_models.updated_at IS '수정 시각';
COMMENT ON COLUMN catalog_registered_models.created_by IS '생성자';
COMMENT ON COLUMN catalog_registered_models.updated_by IS '수정자';
COMMENT ON COLUMN catalog_registered_models.storage_type IS '저장소 유형 (local/s3)';
COMMENT ON COLUMN catalog_registered_models.bucket_name IS 'S3 버킷 이름 (storage_type=s3 일 때)';
COMMENT ON COLUMN catalog_registered_models.download_count IS '누적 다운로드 수 (비정규화 집계, 다운로드 기록 때 +1)';

-- catalog_schema_snapshots
COMMENT ON COLUMN catalog_schema_snapshots.id IS 'PK';
COMMENT ON COLUMN catalog_schema_snapshots.dataset_id IS '대상 데이터셋 (catalog_datasets(id) 참조, ON DELETE CASCADE)';
COMMENT ON COLUMN catalog_schema_snapshots.synced_at IS '스냅샷 생성(동기화) 시각';
COMMENT ON COLUMN catalog_schema_snapshots.schema_json IS '전체 스키마 본문 (JSON 배열)';
COMMENT ON COLUMN catalog_schema_snapshots.field_count IS '스냅샷의 컬럼/필드 개수';
COMMENT ON COLUMN catalog_schema_snapshots.change_summary IS '변경 요약 (예: "Added 2, Modified 1, Dropped 1")';
COMMENT ON COLUMN catalog_schema_snapshots.changes_json IS '개별 변경 내역 (JSON 배열, ADD/MODIFY/DROP)';

-- catalog_standard_change_log
COMMENT ON COLUMN catalog_standard_change_log.id IS 'PK';
COMMENT ON COLUMN catalog_standard_change_log.entity_type IS '변경 대상 엔티티 유형 (WORD/DOMAIN/TERM/CODE_GROUP/CODE_VALUE)';
COMMENT ON COLUMN catalog_standard_change_log.entity_id IS '변경 대상 엔티티 ID';
COMMENT ON COLUMN catalog_standard_change_log.change_type IS '변경 유형 (CREATE/UPDATE/DELETE)';
COMMENT ON COLUMN catalog_standard_change_log.field_name IS '변경된 필드명';
COMMENT ON COLUMN catalog_standard_change_log.old_value IS '변경 전 값';
COMMENT ON COLUMN catalog_standard_change_log.new_value IS '변경 후 값';
COMMENT ON COLUMN catalog_standard_change_log.changed_by IS '변경 수행자';
COMMENT ON COLUMN catalog_standard_change_log.changed_at IS '변경 시각';

-- catalog_standard_dictionary
COMMENT ON COLUMN catalog_standard_dictionary.id IS 'PK';
COMMENT ON COLUMN catalog_standard_dictionary.dict_name IS '표준 사전 이름 (고유)';
COMMENT ON COLUMN catalog_standard_dictionary.description IS '표준 사전 설명';
COMMENT ON COLUMN catalog_standard_dictionary.version IS '표준 사전 버전';
COMMENT ON COLUMN catalog_standard_dictionary.status IS '상태 (ACTIVE/INACTIVE)';
COMMENT ON COLUMN catalog_standard_dictionary.effective_date IS '적용 시작일';
COMMENT ON COLUMN catalog_standard_dictionary.expiry_date IS '적용 만료일';
COMMENT ON COLUMN catalog_standard_dictionary.created_by IS '생성자';
COMMENT ON COLUMN catalog_standard_dictionary.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_standard_dictionary.updated_at IS '수정 시각';

-- catalog_standard_domain
COMMENT ON COLUMN catalog_standard_domain.id IS 'PK';
COMMENT ON COLUMN catalog_standard_domain.dictionary_id IS '소속 표준 사전 (catalog_standard_dictionary(id) 참조)';
COMMENT ON COLUMN catalog_standard_domain.domain_name IS '도메인명 (예: 번호, 금액)';
COMMENT ON COLUMN catalog_standard_domain.domain_group IS '도메인 그룹 (예: 문자형, 숫자형)';
COMMENT ON COLUMN catalog_standard_domain.data_type IS '데이터 타입 (예: VARCHAR)';
COMMENT ON COLUMN catalog_standard_domain.data_length IS '데이터 길이';
COMMENT ON COLUMN catalog_standard_domain.data_precision IS '숫자 정밀도 (전체 자릿수)';
COMMENT ON COLUMN catalog_standard_domain.data_scale IS '숫자 스케일 (소수 자릿수)';
COMMENT ON COLUMN catalog_standard_domain.description IS '도메인 설명';
COMMENT ON COLUMN catalog_standard_domain.code_group_id IS '연결 코드 그룹 (catalog_code_group(id) 참조)';
COMMENT ON COLUMN catalog_standard_domain.status IS '상태 (ACTIVE/INACTIVE)';
COMMENT ON COLUMN catalog_standard_domain.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_standard_domain.updated_at IS '수정 시각';

-- catalog_standard_term
COMMENT ON COLUMN catalog_standard_term.id IS 'PK';
COMMENT ON COLUMN catalog_standard_term.dictionary_id IS '소속 표준 사전 (catalog_standard_dictionary(id) 참조)';
COMMENT ON COLUMN catalog_standard_term.term_name IS '용어 한글명 (예: 고객번호)';
COMMENT ON COLUMN catalog_standard_term.term_english IS '용어 영문명 (예: Customer Number)';
COMMENT ON COLUMN catalog_standard_term.term_abbr IS '용어 영문약어 (예: CUST_NO)';
COMMENT ON COLUMN catalog_standard_term.physical_name IS '물리 컬럼명 (예: cust_no)';
COMMENT ON COLUMN catalog_standard_term.domain_id IS '연결된 표준 도메인 (catalog_standard_domain(id) 참조)';
COMMENT ON COLUMN catalog_standard_term.description IS '용어 설명';
COMMENT ON COLUMN catalog_standard_term.status IS '용어 상태 (ACTIVE/INACTIVE)';
COMMENT ON COLUMN catalog_standard_term.created_by IS '생성자';
COMMENT ON COLUMN catalog_standard_term.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_standard_term.updated_at IS '수정 시각';

-- catalog_standard_term_words
COMMENT ON COLUMN catalog_standard_term_words.id IS 'PK';
COMMENT ON COLUMN catalog_standard_term_words.term_id IS '표준 용어 ID (catalog_standard_term(id) 참조, 삭제 시 CASCADE)';
COMMENT ON COLUMN catalog_standard_term_words.word_id IS '구성 단어 ID (catalog_standard_word(id) 참조, 삭제 시 CASCADE)';
COMMENT ON COLUMN catalog_standard_term_words.ordinal IS '용어 내 단어 배치 순서 (term_id, word_id와 UNIQUE)';

-- catalog_standard_word
COMMENT ON COLUMN catalog_standard_word.id IS 'PK';
COMMENT ON COLUMN catalog_standard_word.dictionary_id IS '소속 표준 사전 (catalog_standard_dictionary(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_standard_word.word_name IS '단어 한글명 (예: 고객)';
COMMENT ON COLUMN catalog_standard_word.word_english IS '단어 영문명 (예: Customer)';
COMMENT ON COLUMN catalog_standard_word.word_abbr IS '단어 영문 약어 (예: CUST)';
COMMENT ON COLUMN catalog_standard_word.description IS '단어 설명';
COMMENT ON COLUMN catalog_standard_word.word_type IS '단어 유형 (GENERAL/SUFFIX/PREFIX)';
COMMENT ON COLUMN catalog_standard_word.is_forbidden IS '금칙어 여부 (true/false)';
COMMENT ON COLUMN catalog_standard_word.synonym_group_id IS '이음동의어 그룹 식별자';
COMMENT ON COLUMN catalog_standard_word.status IS '단어 상태 (ACTIVE 등)';
COMMENT ON COLUMN catalog_standard_word.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_standard_word.updated_at IS '수정 시각';

-- catalog_systems
COMMENT ON TABLE catalog_systems IS '조직이 운영하는 데이터 소스 묶음(시스템/앱/서비스 배포) 정의';
COMMENT ON COLUMN catalog_systems.id IS 'PK';
COMMENT ON COLUMN catalog_systems.code IS '시스템 고유 코드 (전역 unique)';
COMMENT ON COLUMN catalog_systems.name IS '시스템 이름 (org_id 내 unique)';
COMMENT ON COLUMN catalog_systems.org_id IS '소속 조직 catalog_organizations(id) 참조 (NULL=미분류)';
COMMENT ON COLUMN catalog_systems.summary IS '한 줄 요약';
COMMENT ON COLUMN catalog_systems.description IS '상세 설명';
COMMENT ON COLUMN catalog_systems.owner IS '담당자';
COMMENT ON COLUMN catalog_systems.status IS '상태 (ACTIVE/INACTIVE/DEPRECATED)';
COMMENT ON COLUMN catalog_systems.sort_order IS '표시 정렬 순서';
COMMENT ON COLUMN catalog_systems.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_systems.updated_at IS '수정 시각';

-- catalog_tags
COMMENT ON COLUMN catalog_tags.id IS 'PK';
COMMENT ON COLUMN catalog_tags.name IS '태그 이름 (고유)';
COMMENT ON COLUMN catalog_tags.description IS '태그 설명';
COMMENT ON COLUMN catalog_tags.color IS '표시 색상 (HEX, 예: #3b82f6)';
COMMENT ON COLUMN catalog_tags.created_at IS '생성 시각';

-- catalog_taxonomies
COMMENT ON TABLE catalog_taxonomies IS '분류체계(scheme) — 이름 붙은 분류 트리의 루트 정의';
COMMENT ON COLUMN catalog_taxonomies.id IS 'PK';
COMMENT ON COLUMN catalog_taxonomies.code IS '분류체계 slug 코드 (자동 생성, 고유)';
COMMENT ON COLUMN catalog_taxonomies.name IS '분류체계 이름 (예: 업무 도메인, 데이터 등급, 고유)';
COMMENT ON COLUMN catalog_taxonomies.description IS '분류체계 상세 설명';
COMMENT ON COLUMN catalog_taxonomies.sort_order IS '형제 분류체계 정렬 순서';
COMMENT ON COLUMN catalog_taxonomies.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_taxonomies.updated_at IS '수정 시각';

-- catalog_term_column_mapping
COMMENT ON COLUMN catalog_term_column_mapping.id IS 'PK';
COMMENT ON COLUMN catalog_term_column_mapping.term_id IS '표준 용어 ID (catalog_standard_term(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_term_column_mapping.dataset_id IS '데이터셋 ID (catalog_datasets(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_term_column_mapping.schema_id IS '데이터셋 컬럼/스키마 ID (catalog_dataset_schemas(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_term_column_mapping.mapping_type IS '매핑 유형 (MATCHED/SIMILAR/VIOLATION)';
COMMENT ON COLUMN catalog_term_column_mapping.created_at IS '생성 시각';


-- ===========================================================================
-- Federation (카탈로그 페더레이션) — 연합 대상 peer 인스턴스 레지스트리
-- ===========================================================================

CREATE TABLE IF NOT EXISTS federation_instances (
    id SERIAL PRIMARY KEY,
    instance_key VARCHAR(64) NOT NULL UNIQUE,
    name VARCHAR(200) NOT NULL,
    base_url VARCHAR(500) NOT NULL,
    auth_token TEXT,
    mode VARCHAR(20) NOT NULL DEFAULT 'LIVE',
    sync_interval_sec INT NOT NULL DEFAULT 900,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    -- 소비자(허브) 표시 선택 — 이 peer 에서 화면에 표시할 capability 키 JSON 배열(NULL=전부)
    display_fields TEXT,
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 기존 배포(컬럼이 없던 DB)도 멱등하게 수렴
ALTER TABLE federation_instances ADD COLUMN IF NOT EXISTS display_fields TEXT;

COMMENT ON TABLE federation_instances IS '연합(federation) 대상 peer Argus Catalog 인스턴스 레지스트리';
COMMENT ON COLUMN federation_instances.instance_key IS '허브 내 peer 식별 키 (페더레이션 참조 키 앞부분)';
COMMENT ON COLUMN federation_instances.base_url IS 'peer base URL (예: https://catalog.team-a.internal)';
COMMENT ON COLUMN federation_instances.auth_token IS 'peer 호출용 서비스 토큰(선택). Phase 1 에서 암호화 전환 예정';
COMMENT ON COLUMN federation_instances.mode IS '연합 모드 (HARVEST/LIVE/HYBRID)';
COMMENT ON COLUMN federation_instances.sync_interval_sec IS 'HARVEST 동기화 주기(초) — 후속 단계 사용';
COMMENT ON COLUMN federation_instances.status IS '상태 (ACTIVE=연합검색 포함 / PAUSED=제외)';


-- ===========================================================================
-- Federation HARVEST 미러 — peer 메타데이터 로컬 복제 + 허브 모델 재임베딩
-- ===========================================================================

CREATE TABLE IF NOT EXISTS federation_datasets (
    id SERIAL PRIMARY KEY,
    instance_id INT NOT NULL REFERENCES federation_instances(id) ON DELETE CASCADE,
    remote_urn VARCHAR(500) NOT NULL,
    federated_urn VARCHAR(600) NOT NULL UNIQUE,
    name VARCHAR(255) NOT NULL,
    display_name VARCHAR(255),
    datasource_name VARCHAR(200),
    datasource_type VARCHAR(100),
    summary VARCHAR(200),
    description TEXT,
    qualified_name VARCHAR(500),
    origin VARCHAR(50),
    field_count INT NOT NULL DEFAULT 0,
    has_sample BOOLEAN NOT NULL DEFAULT false,
    source_text TEXT,
    remote_created_at TIMESTAMPTZ,
    remote_updated_at TIMESTAMPTZ,
    harvested_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (instance_id, remote_urn)
);
-- 기존 배포(컬럼이 없던 DB)도 멱등하게 수렴
ALTER TABLE federation_datasets ADD COLUMN IF NOT EXISTS display_name VARCHAR(255);
ALTER TABLE federation_datasets ADD COLUMN IF NOT EXISTS field_count INT NOT NULL DEFAULT 0;
ALTER TABLE federation_datasets ADD COLUMN IF NOT EXISTS has_sample BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE federation_datasets ADD COLUMN IF NOT EXISTS remote_created_at TIMESTAMPTZ;
-- 배포본(dcat:distribution) JSON 배열 — peer 가 '배포본' 항목을 노출하고 허브가 표시할 때만 (TODO-096)
ALTER TABLE federation_datasets ADD COLUMN IF NOT EXISTS distributions TEXT;
COMMENT ON COLUMN federation_datasets.distributions IS '배포본 목록 JSON 배열(로컬 배포본 칸만, 검사 통과분) — peer 비노출·허브 표시 해제면 NULL';
CREATE INDEX IF NOT EXISTS ix_federation_datasets_instance
    ON federation_datasets (instance_id);

CREATE TABLE IF NOT EXISTS federation_dataset_embeddings (
    id SERIAL PRIMARY KEY,
    federation_dataset_id INT NOT NULL UNIQUE
        REFERENCES federation_datasets(id) ON DELETE CASCADE,
    embedding vector(384) NOT NULL,
    source_text TEXT NOT NULL,
    model_name VARCHAR(200) NOT NULL,
    provider VARCHAR(50) NOT NULL,
    dimension INT NOT NULL DEFAULT 384,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_federation_dataset_embeddings_ivfflat
    ON federation_dataset_embeddings
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

CREATE TABLE IF NOT EXISTS federation_sync_runs (
    id SERIAL PRIMARY KEY,
    instance_id INT NOT NULL REFERENCES federation_instances(id) ON DELETE CASCADE,
    status VARCHAR(20) NOT NULL DEFAULT 'RUNNING',
    datasets_total INT NOT NULL DEFAULT 0,
    datasets_seen INT NOT NULL DEFAULT 0,
    datasets_upserted INT NOT NULL DEFAULT 0,
    datasets_embedded INT NOT NULL DEFAULT 0,
    datasets_pruned INT NOT NULL DEFAULT 0,
    phase VARCHAR(20) NOT NULL DEFAULT 'FETCH',
    phase_done INT NOT NULL DEFAULT 0,
    phase_total INT NOT NULL DEFAULT 0,
    is_full BOOLEAN NOT NULL DEFAULT FALSE,
    watermark TIMESTAMPTZ,
    error TEXT,
    started_at TIMESTAMPTZ DEFAULT now(),
    finished_at TIMESTAMPTZ
);
-- 기존 배포(컬럼이 없던 DB)도 멱등하게 수렴
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS datasets_total INT NOT NULL DEFAULT 0;
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS phase VARCHAR(20) NOT NULL DEFAULT 'FETCH';
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS phase_done INT NOT NULL DEFAULT 0;
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS phase_total INT NOT NULL DEFAULT 0;
-- 전체 동기화 여부 / 증분 watermark(SUCCESS 실행만 기록 — 부분 실패가 watermark 를 전진시키지 않도록)
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS is_full BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS watermark TIMESTAMPTZ;
COMMENT ON COLUMN federation_sync_runs.is_full IS '전체 동기화(prune 포함) 여부';
COMMENT ON COLUMN federation_sync_runs.watermark IS '다음 증분 동기화 기준 시각(성공 실행에서 관측한 peer updated_at 최댓값)';
CREATE INDEX IF NOT EXISTS ix_federation_sync_runs_instance
    ON federation_sync_runs (instance_id);

COMMENT ON TABLE federation_datasets IS 'HARVEST 로 가져온 peer 데이터셋 로컬 미러 (read-only)';
COMMENT ON TABLE federation_dataset_embeddings IS 'HARVEST 미러 데이터셋의 허브 모델 재임베딩 (pgvector)';
COMMENT ON TABLE federation_sync_runs IS '페더레이션 HARVEST 실행 이력 (관측성)';


-- ===========================================================================
-- Federation 리니지 미러 — peer 리니지 엣지(URN→URN) cross-instance stitching
-- ===========================================================================

CREATE TABLE IF NOT EXISTS federation_lineage (
    id SERIAL PRIMARY KEY,
    instance_id INT NOT NULL REFERENCES federation_instances(id) ON DELETE CASCADE,
    source_urn VARCHAR(500) NOT NULL,
    target_urn VARCHAR(500) NOT NULL,
    relation_type VARCHAR(32) NOT NULL DEFAULT 'READ_WRITE',
    lineage_source VARCHAR(32) NOT NULL DEFAULT 'QUERY_AGGREGATED',
    description TEXT,
    harvested_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (instance_id, source_urn, target_urn, relation_type)
);
CREATE INDEX IF NOT EXISTS ix_federation_lineage_instance
    ON federation_lineage (instance_id);
CREATE INDEX IF NOT EXISTS ix_federation_lineage_source ON federation_lineage (source_urn);
CREATE INDEX IF NOT EXISTS ix_federation_lineage_target ON federation_lineage (target_urn);

COMMENT ON TABLE federation_lineage IS 'HARVEST 로 가져온 peer 리니지 엣지(URN→URN, cross-instance stitching)';


-- ===========================================================================
-- MCP Server 카탈로그 (design/mcp-server-catalog.md)
--   정의(catalog_mcp_servers) / 배포 인스턴스(catalog_mcp_deployments) 2계층.
--   필드 출처(MCP 표준 / Registry server.json / 서버 설정 / Argus 전용)는
--   backend/app/mcp_servers/origins.py 에서 관리한다.
-- ===========================================================================

CREATE TABLE IF NOT EXISTS catalog_mcp_servers (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    urn VARCHAR(500) NOT NULL UNIQUE,
    display_name VARCHAR(255),
    description TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'draft',
    version VARCHAR(50) NOT NULL DEFAULT '0.1.0',
    owner_email VARCHAR(200),
    department VARCHAR(200),
    category VARCHAR(100),
    tags JSON,
    provider_type VARCHAR(30) NOT NULL DEFAULT 'community',
    vendor VARCHAR(200),
    framework VARCHAR(50) NOT NULL DEFAULT 'generic',
    target_platform VARCHAR(100),
    source_repo VARCHAR(500),
    source_path VARCHAR(500),
    registry_name VARCHAR(255),
    title VARCHAR(255),
    website_url VARCHAR(1000),
    repository_url VARCHAR(1000),
    license VARCHAR(100),
    packages JSON,
    remotes JSON,
    package_checksum VARCHAR(200),
    oci_artifact_ref VARCHAR(500),
    supported_transports JSON,
    launch_config JSON,
    server_info JSON,
    protocol_version VARCHAR(30),
    capabilities JSON,
    instructions TEXT,
    capability_hash VARCHAR(64),
    last_synced_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    created_by VARCHAR(200),
    updated_by VARCHAR(200)
);

CREATE TABLE IF NOT EXISTS catalog_mcp_server_tool_groups (
    id SERIAL PRIMARY KEY,
    mcp_server_id INT NOT NULL REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    group_key VARCHAR(100) NOT NULL,
    label VARCHAR(200),
    description TEXT,
    config_key VARCHAR(300),
    default_enabled BOOLEAN NOT NULL DEFAULT true,
    default_risk VARCHAR(20) NOT NULL DEFAULT 'medium',
    mutating BOOLEAN NOT NULL DEFAULT false,
    sort_order INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_mcp_tool_group_key UNIQUE (mcp_server_id, group_key)
);

CREATE TABLE IF NOT EXISTS catalog_mcp_server_tools (
    id SERIAL PRIMARY KEY,
    mcp_server_id INT NOT NULL REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    group_id INT REFERENCES catalog_mcp_server_tool_groups(id) ON DELETE SET NULL,
    name VARCHAR(200) NOT NULL,
    title VARCHAR(300),
    description TEXT,
    input_schema JSON,
    output_schema JSON,
    annotations JSON,
    meta JSON,
    mutating BOOLEAN NOT NULL DEFAULT false,
    risk VARCHAR(20),
    risk_confirmed BOOLEAN NOT NULL DEFAULT false,
    requires_approval BOOLEAN NOT NULL DEFAULT false,
    resource_types JSON,
    notes TEXT,
    source VARCHAR(30) NOT NULL DEFAULT 'manual',
    removed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_mcp_tool_name UNIQUE (mcp_server_id, name)
);

CREATE TABLE IF NOT EXISTS catalog_mcp_server_resources (
    id SERIAL PRIMARY KEY,
    mcp_server_id INT NOT NULL REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    uri VARCHAR(1000) NOT NULL,
    is_template BOOLEAN NOT NULL DEFAULT false,
    name VARCHAR(300),
    title VARCHAR(300),
    description TEXT,
    mime_type VARCHAR(200),
    annotations JSON,
    source VARCHAR(30) NOT NULL DEFAULT 'manual',
    removed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_mcp_resource_uri UNIQUE (mcp_server_id, uri)
);

CREATE TABLE IF NOT EXISTS catalog_mcp_server_prompts (
    id SERIAL PRIMARY KEY,
    mcp_server_id INT NOT NULL REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    name VARCHAR(300) NOT NULL,
    title VARCHAR(300),
    description TEXT,
    arguments JSON,
    source VARCHAR(30) NOT NULL DEFAULT 'manual',
    removed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_mcp_prompt_name UNIQUE (mcp_server_id, name)
);

CREATE TABLE IF NOT EXISTS catalog_mcp_deployments (
    id SERIAL PRIMARY KEY,
    mcp_server_id INT NOT NULL REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL UNIQUE,
    urn VARCHAR(500) NOT NULL UNIQUE,
    display_name VARCHAR(255),
    description TEXT,
    environment VARCHAR(20) NOT NULL DEFAULT 'DEV',
    status VARCHAR(20) NOT NULL DEFAULT 'draft',
    owner_email VARCHAR(200),
    department VARCHAR(200),
    tags JSON,
    transport VARCHAR(30) NOT NULL DEFAULT 'streamable_http',
    endpoint VARCHAR(1000),
    rest_api_base VARCHAR(1000),
    auth_method VARCHAR(30) NOT NULL DEFAULT 'none',
    auth_config JSON,
    deployment_scope VARCHAR(30) NOT NULL DEFAULT 'shared',
    host VARCHAR(300),
    target_endpoint VARCHAR(1000),
    datasource_id INT REFERENCES catalog_datasources(id) ON DELETE SET NULL,
    service_principal VARCHAR(300),
    principal_auth VARCHAR(50),
    limits JSON,
    security_warnings JSON,
    deployed_version VARCHAR(100),
    server_info JSON,
    protocol_version VARCHAR(30),
    policy_mode VARCHAR(20) NOT NULL DEFAULT 'observe',
    policy_version VARCHAR(100),
    collect_interval_minutes INT,
    health_status VARCHAR(20) NOT NULL DEFAULT 'unknown',
    last_health_check_at TIMESTAMPTZ,
    latency_ms INT,
    instance_id VARCHAR(200),
    observed_hash VARCHAR(64),
    last_observed_at TIMESTAMPTZ,
    observed_source VARCHAR(30),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    created_by VARCHAR(200),
    updated_by VARCHAR(200)
);
CREATE INDEX IF NOT EXISTS ix_mcp_deployments_server ON catalog_mcp_deployments (mcp_server_id);

CREATE TABLE IF NOT EXISTS catalog_mcp_deployment_credentials (
    id SERIAL PRIMARY KEY,
    deployment_id INT NOT NULL UNIQUE REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    kind VARCHAR(30) NOT NULL DEFAULT 'bearer',
    header_name VARCHAR(100),
    username VARCHAR(200),
    secret_encrypted TEXT NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT now(),
    updated_by VARCHAR(200)
);

CREATE TABLE IF NOT EXISTS catalog_mcp_deployment_group_states (
    id SERIAL PRIMARY KEY,
    deployment_id INT NOT NULL REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    group_id INT NOT NULL REFERENCES catalog_mcp_server_tool_groups(id) ON DELETE CASCADE,
    observed_enabled BOOLEAN,
    observed_basis VARCHAR(20),
    approved_enabled BOOLEAN,
    updated_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_mcp_dep_group_state UNIQUE (deployment_id, group_id)
);

CREATE TABLE IF NOT EXISTS catalog_mcp_deployment_tool_states (
    id SERIAL PRIMARY KEY,
    deployment_id INT NOT NULL REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    tool_id INT NOT NULL REFERENCES catalog_mcp_server_tools(id) ON DELETE CASCADE,
    observed_exposed BOOLEAN,
    observed_at TIMESTAMPTZ,
    approved_blocked BOOLEAN NOT NULL DEFAULT false,
    approved_requires_approval BOOLEAN,
    CONSTRAINT uq_mcp_dep_tool_state UNIQUE (deployment_id, tool_id)
);

CREATE TABLE IF NOT EXISTS catalog_mcp_resource_scopes (
    id SERIAL PRIMARY KEY,
    deployment_id INT NOT NULL REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    agent_link_id INT REFERENCES catalog_ai_agent_mcp_servers(id) ON DELETE CASCADE,
    layer VARCHAR(20) NOT NULL DEFAULT 'observed',
    resource_type VARCHAR(50) NOT NULL,
    action VARCHAR(20) NOT NULL DEFAULT 'any',
    effect VARCHAR(20) NOT NULL,
    patterns JSON NOT NULL,
    match_type VARCHAR(20) NOT NULL DEFAULT 'fnmatch',
    config_key VARCHAR(300),
    description TEXT,
    source VARCHAR(30) NOT NULL DEFAULT 'manual',
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mcp_resource_scopes_deployment ON catalog_mcp_resource_scopes (deployment_id);
-- 에이전트 연결별 범위 조회(정책 번들 agents) · 연결 삭제 CASCADE 검사용
CREATE INDEX IF NOT EXISTS ix_mcp_resource_scopes_agent_link ON catalog_mcp_resource_scopes (agent_link_id);

CREATE TABLE IF NOT EXISTS catalog_mcp_status_history (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(20) NOT NULL,
    entity_id INT NOT NULL,
    from_status VARCHAR(20),
    to_status VARCHAR(20) NOT NULL,
    note TEXT,
    changed_by VARCHAR(200),
    changed_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mcp_status_history_entity ON catalog_mcp_status_history (entity_type, entity_id);

CREATE TABLE IF NOT EXISTS catalog_mcp_sync_log (
    id SERIAL PRIMARY KEY,
    mcp_server_id INT NOT NULL REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    deployment_id INT REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    kind VARCHAR(30) NOT NULL,
    source VARCHAR(30),
    ok BOOLEAN NOT NULL,
    message TEXT,
    diff JSON,
    duration_ms INT,
    triggered_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mcp_sync_log_deployment ON catalog_mcp_sync_log (deployment_id);
-- 서버 정의별 실행 이력(최신순) 조회용
CREATE INDEX IF NOT EXISTS ix_mcp_sync_log_server ON catalog_mcp_sync_log (mcp_server_id, id);

-- ---------------------------------------------------------------------------
-- Phase 2: 승인 정책 · finding · 감사 이벤트 · 서버 버전
-- ---------------------------------------------------------------------------
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS approved_limits JSON;
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS approved_version VARCHAR(100);
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS policy_updated_at TIMESTAMPTZ;
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS policy_updated_by VARCHAR(200);
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS ingest_token_hash VARCHAR(64);
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS ingest_token_hint VARCHAR(20);
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS ingest_token_created_at TIMESTAMPTZ;
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS audit_retention_days INT NOT NULL DEFAULT 180;
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS health_fail_count INT NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS catalog_mcp_deployment_findings (
    id SERIAL PRIMARY KEY,
    deployment_id INT NOT NULL REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    kind VARCHAR(50) NOT NULL,
    fingerprint VARCHAR(300) NOT NULL,
    subject VARCHAR(500),
    severity VARCHAR(20) NOT NULL DEFAULT 'medium',
    title VARCHAR(500) NOT NULL,
    detail JSON,
    status VARCHAR(20) NOT NULL DEFAULT 'open',
    first_seen_at TIMESTAMPTZ DEFAULT now(),
    last_seen_at TIMESTAMPTZ DEFAULT now(),
    resolved_at TIMESTAMPTZ,
    acknowledged_by VARCHAR(200),
    acknowledged_at TIMESTAMPTZ,
    ack_note TEXT,
    alert_id INT,
    CONSTRAINT uq_mcp_finding_fp UNIQUE (deployment_id, fingerprint)
);
CREATE INDEX IF NOT EXISTS ix_mcp_findings_status ON catalog_mcp_deployment_findings (status, severity);

CREATE TABLE IF NOT EXISTS catalog_mcp_policy_history (
    id SERIAL PRIMARY KEY,
    deployment_id INT NOT NULL REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    policy_version VARCHAR(100) NOT NULL,
    snapshot JSON NOT NULL,
    note TEXT,
    changed_by VARCHAR(200),
    changed_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mcp_policy_history_deployment ON catalog_mcp_policy_history (deployment_id);

CREATE TABLE IF NOT EXISTS catalog_mcp_audit_events (
    id BIGSERIAL PRIMARY KEY,
    deployment_id INT NOT NULL REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    ts TIMESTAMPTZ NOT NULL,
    session_id VARCHAR(200),
    tool_name VARCHAR(200) NOT NULL,
    tool_id INT REFERENCES catalog_mcp_server_tools(id) ON DELETE SET NULL,
    group_key VARCHAR(100),
    risk VARCHAR(20),
    user_name VARCHAR(200),
    args JSON,
    ok BOOLEAN NOT NULL DEFAULT true,
    error VARCHAR(500),
    result_id VARCHAR(300),
    resources JSON,
    policy_decision VARCHAR(20),
    policy_reason VARCHAR(500),
    event_hash VARCHAR(64) NOT NULL,
    received_via VARCHAR(20),
    received_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_mcp_audit_event UNIQUE (deployment_id, event_hash)
);
-- id 는 BIGINT — 계속 쌓이는 기록이라 32비트 번호는 초당 수백 건이면 몇 달 만에 바닥난다(DEF-AGT-005).
-- 예전 설치(SERIAL)는 아래 두 문장이 바꾼다. 이미 BIGINT 면 아무 일도 하지 않는다. 처음 바꿀 때는 표를 다시 쓰므로
-- 행이 많으면 그동안 수집이 기다린다(백만 행에 수 초~수십 초) — 업그레이드는 수집을 멈춘 시간에 한다.
ALTER TABLE catalog_mcp_audit_events ALTER COLUMN id TYPE BIGINT;
ALTER SEQUENCE IF EXISTS catalog_mcp_audit_events_id_seq AS BIGINT;
CREATE INDEX IF NOT EXISTS ix_mcp_audit_events_ts ON catalog_mcp_audit_events (deployment_id, ts);
-- 배포 조건 없는 최신순 목록(통제 현황 최근 호출 · 전체 감사 이벤트)용
CREATE INDEX IF NOT EXISTS ix_mcp_audit_events_ts_id ON catalog_mcp_audit_events (ts, id);

CREATE TABLE IF NOT EXISTS catalog_mcp_server_versions (
    id SERIAL PRIMARY KEY,
    mcp_server_id INT NOT NULL REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    capability_hash VARCHAR(64) NOT NULL,
    reported_version VARCHAR(100),
    tool_count INT NOT NULL DEFAULT 0,
    snapshot JSON NOT NULL,
    diff JSON,
    source VARCHAR(30),
    deployment_id INT REFERENCES catalog_mcp_deployments(id) ON DELETE SET NULL,
    created_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mcp_server_versions_server ON catalog_mcp_server_versions (mcp_server_id);

-- 알림: 데이터셋이 아닌 엔터티(MCP 배포 등) 알림 지원
ALTER TABLE argus_lineage_alert ALTER COLUMN source_dataset_id DROP NOT NULL;
ALTER TABLE argus_lineage_alert ADD COLUMN IF NOT EXISTS entity_type VARCHAR(50);
ALTER TABLE argus_lineage_alert ADD COLUMN IF NOT EXISTS entity_ref VARCHAR(500);
CREATE INDEX IF NOT EXISTS idx_lineage_alert_entity ON argus_lineage_alert (entity_type, entity_ref);

-- AI Agent ↔ MCP 배포 연결 (NULL = 직접 입력한 "미등록 MCP")
ALTER TABLE catalog_ai_agent_mcp_servers ADD COLUMN IF NOT EXISTS mcp_deployment_id INT
    REFERENCES catalog_mcp_deployments(id) ON DELETE SET NULL;
ALTER TABLE catalog_ai_agent_mcp_servers ADD COLUMN IF NOT EXISTS allowed_groups JSON;
ALTER TABLE catalog_ai_agent_mcp_servers ADD COLUMN IF NOT EXISTS allowed_tools JSON;
-- 배포에 연결된 에이전트 조회(정책 번들 agents · 배포 요약 에이전트 수)용
CREATE INDEX IF NOT EXISTS ix_ai_agent_mcp_servers_deployment ON catalog_ai_agent_mcp_servers (mcp_deployment_id);

COMMENT ON TABLE catalog_mcp_servers IS 'MCP 서버 정의 (제품/패키지 단위)';
COMMENT ON TABLE catalog_mcp_server_tool_groups IS 'MCP 도구 그룹 (Forge allow.<그룹> 또는 annotation 기반 자동 그룹)';
COMMENT ON TABLE catalog_mcp_server_tools IS 'MCP 서버가 제공하는 도구 (MCP 표준 필드 + Argus 위험도·승인 속성)';
COMMENT ON TABLE catalog_mcp_server_resources IS 'MCP resources / resource templates';
COMMENT ON TABLE catalog_mcp_server_prompts IS 'MCP prompts';
COMMENT ON TABLE catalog_mcp_deployments IS 'MCP 서버 배포 인스턴스 (endpoint·환경·대상 시스템·실행 계정·헬스)';
COMMENT ON TABLE catalog_mcp_deployment_credentials IS 'MCP 배포 접속 자격증명 (Fernet 암호문)';
COMMENT ON TABLE catalog_mcp_deployment_group_states IS '배포별 도구 그룹 on/off (observed: 수집값, approved: 승인값)';
COMMENT ON TABLE catalog_mcp_deployment_tool_states IS '배포별 도구 노출 상태(observed)와 차단(approved)';
COMMENT ON TABLE catalog_mcp_resource_scopes IS 'MCP 리소스 범위 규칙 (resource_type × action × effect × patterns)';
COMMENT ON TABLE catalog_mcp_status_history IS 'MCP 서버 정의·배포 상태 변경 이력';
COMMENT ON TABLE catalog_mcp_sync_log IS 'MCP 수집·헬스체크·가져오기 실행 이력';
COMMENT ON COLUMN catalog_mcp_servers.framework IS 'argus-forge / generic — 수집 경로·설정 매핑 선택';
COMMENT ON COLUMN catalog_mcp_servers.registry_name IS 'MCP Registry server.json name (reverse-DNS, 예: io.github.org/server)';
COMMENT ON COLUMN catalog_mcp_server_tools.source IS '행 출처: manual / mcp / forge_rest / registry / forge_seed / config';
COMMENT ON COLUMN catalog_mcp_deployments.service_principal IS '대상 시스템 접속 계정 (서버 설정에서 수집)';
COMMENT ON COLUMN catalog_mcp_deployments.policy_mode IS 'observe(수집·표시) / enforce(서버가 카탈로그 정책을 pull, Phase 3)';
COMMENT ON COLUMN catalog_mcp_resource_scopes.effect IS 'allow / deny / protect(쓰기 금지, allow 보다 우선) / mask(값 가림)';
COMMENT ON COLUMN catalog_ai_agent_mcp_servers.mcp_deployment_id IS 'MCP Server 카탈로그 배포 참조 (NULL = 미등록 MCP)';
COMMENT ON COLUMN catalog_ai_agent_mcp_servers.allowed_groups IS '이 에이전트에 허용한 도구 그룹 (NULL = 전체)';
COMMENT ON COLUMN catalog_ai_agent_mcp_servers.allowed_tools IS '이 에이전트에 허용한 도구 이름 (NULL = 전체)';
COMMENT ON TABLE catalog_mcp_deployment_findings IS 'MCP 배포 드리프트·보안 finding (승인 정책 대비 관측값, 자동 해소·재오픈)';
COMMENT ON TABLE catalog_mcp_policy_history IS 'MCP 배포 승인 정책 저장 이력 (전체 스냅숏)';
COMMENT ON TABLE catalog_mcp_audit_events IS 'MCP 변경 도구 호출 감사 이벤트 (Forge Audit JSONL) + 승인 정책 판정';
COMMENT ON TABLE catalog_mcp_server_versions IS 'MCP 서버 capability 버전 스냅숏 (도구 추가·제거·정의 변경)';
COMMENT ON COLUMN catalog_mcp_deployments.ingest_token_hash IS '감사 이벤트 수집 토큰 sha256 (원문은 저장하지 않음)';
COMMENT ON COLUMN catalog_mcp_deployments.audit_retention_days IS '감사 이벤트 보존 기간(일)';
COMMENT ON COLUMN argus_lineage_alert.entity_type IS '데이터셋이 아닌 알림 대상 유형 (예: mcp_deployment)';

-- ---------------------------------------------------------------------------
-- MLflow 모델 메타 — 대표 flavor (기존 설치 업그레이드용, 재실행 안전)
-- ---------------------------------------------------------------------------
ALTER TABLE catalog_models ADD COLUMN IF NOT EXISTS flavor VARCHAR(50);
ALTER TABLE catalog_models ADD COLUMN IF NOT EXISTS flavor_version VARCHAR(50);

-- ---------------------------------------------------------------------------
-- MCP Server 카탈로그 Phase 3: 정책 번들 pull 기록 · 감사 이벤트 에이전트/서버 판정 (재실행 안전)
-- ---------------------------------------------------------------------------
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS policy_pulled_at TIMESTAMPTZ;
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS policy_pulled_version VARCHAR(100);
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS policy_pull_instance VARCHAR(200);
ALTER TABLE catalog_mcp_audit_events ADD COLUMN IF NOT EXISTS agent_name VARCHAR(300);
ALTER TABLE catalog_mcp_audit_events ADD COLUMN IF NOT EXISTS server_decision VARCHAR(20);
COMMENT ON COLUMN catalog_mcp_deployments.policy_pulled_at IS '서버가 정책 번들을 마지막으로 받아간 시각 (enforce)';
COMMENT ON COLUMN catalog_mcp_deployments.policy_pulled_version IS '마지막으로 받아간 번들 (policy_version@ETag 앞 8자)';
COMMENT ON COLUMN catalog_mcp_deployments.policy_pull_instance IS '번들을 받아간 서버 instance_id';
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS findings_evaluated_at TIMESTAMPTZ;
COMMENT ON COLUMN catalog_mcp_deployments.findings_evaluated_at IS '마지막 finding 전체 재계산 시각 (일일 작업이 하루 안에 재계산한 배포는 건너뜀)';
COMMENT ON COLUMN catalog_mcp_audit_events.agent_name IS '호출한 에이전트 (세션 토큰 agent 클레임)';
COMMENT ON COLUMN catalog_mcp_audit_events.server_decision IS '서버가 카탈로그 정책으로 거부했으면 denied';

-- ---------------------------------------------------------------------------
-- 데이터 소스·데이터셋 외래키 인덱스 (재실행 안전)
-- PostgreSQL 은 FK 컬럼에 인덱스를 자동으로 만들지 않는다. 데이터 소스 삭제·데이터셋 수 조회·
-- ERD·스키마 조회와 데이터셋 삭제 시 CASCADE 검사가 매번 전체 스캔이 되지 않도록 보강.
-- (MariaDB 는 FK 생성 시 인덱스를 자동으로 만든다.)
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_catalog_datasets_datasource ON catalog_datasets (datasource_id);
CREATE INDEX IF NOT EXISTS idx_catalog_dataset_schemas_dataset ON catalog_dataset_schemas (dataset_id);
CREATE INDEX IF NOT EXISTS idx_catalog_schema_snapshots_dataset ON catalog_schema_snapshots (dataset_id);
CREATE INDEX IF NOT EXISTS idx_catalog_dataset_tags_dataset ON catalog_dataset_tags (dataset_id);
CREATE INDEX IF NOT EXISTS idx_catalog_dataset_glossary_terms_dataset ON catalog_dataset_glossary_terms (dataset_id);
CREATE INDEX IF NOT EXISTS idx_catalog_owners_dataset ON catalog_owners (dataset_id);
CREATE INDEX IF NOT EXISTS idx_catalog_term_column_mapping_schema ON catalog_term_column_mapping (schema_id);
CREATE INDEX IF NOT EXISTS idx_argus_change_request_dataset ON argus_change_request (dataset_id);
CREATE INDEX IF NOT EXISTS idx_catalog_registered_models_datasource ON catalog_registered_models (datasource_id);
CREATE INDEX IF NOT EXISTS idx_catalog_mcp_deployments_datasource ON catalog_mcp_deployments (datasource_id);

-- ---------------------------------------------------------------------------
-- 카탈로그 엔티티 1단계 (design/catalog-entity-design.md, 재실행 안전)
-- 카탈로그 = 데이터셋을 묶는 거버넌스 단위, 데이터 소스 = 접속 정보. 둘을 연결 테이블로 잇는다.
-- 1단계는 데이터 소스마다 자동 카탈로그(catalog_key = datasource_id)를 1:1 로 만든다.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS catalog_catalogs (
    id SERIAL PRIMARY KEY,
    catalog_key VARCHAR(100) NOT NULL UNIQUE,
    name VARCHAR(200) NOT NULL,
    kind VARCHAR(100),
    source_type VARCHAR(20) NOT NULL DEFAULT 'EXTERNAL',
    auto_created BOOLEAN NOT NULL DEFAULT false,
    source_metadata TEXT,
    summary VARCHAR(200),
    description TEXT,
    owner VARCHAR(200),
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS catalog_catalog_connections (
    id SERIAL PRIMARY KEY,
    catalog_id INTEGER NOT NULL REFERENCES catalog_catalogs(id) ON DELETE CASCADE,
    datasource_id INTEGER NOT NULL REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL DEFAULT 'SYNC',
    remote_name VARCHAR(255),
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_catalog_connection UNIQUE (catalog_id, datasource_id)
);
CREATE INDEX IF NOT EXISTS ix_catalog_catalog_connections_catalog_id ON catalog_catalog_connections (catalog_id);
CREATE INDEX IF NOT EXISTS ix_catalog_catalog_connections_datasource_id ON catalog_catalog_connections (datasource_id);

ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS catalog_id INTEGER REFERENCES catalog_catalogs(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS ix_catalog_datasets_catalog_id ON catalog_datasets (catalog_id);

-- 백필: 기존 데이터 소스마다 자동 카탈로그 + SYNC 연결, 데이터셋 catalog_id 채우기 (이미 있으면 건너뜀)
-- 엔진(impala/trino)은 2단계부터 자체 카탈로그를 만들지 않는다 (datasource_metadata.DATASOURCE_ROLES).
-- 단, 이미 데이터셋을 가진 엔진(예전 Trino 동기화)은 "엔진 경유 수집" 카탈로그로 만든다.
INSERT INTO catalog_catalogs (catalog_key, name, kind, source_type, auto_created, status)
SELECT d.datasource_id, d.name, d.type, 'EXTERNAL', true, 'active'
FROM catalog_datasources d
WHERE (d.type NOT IN ('impala', 'trino')
       OR EXISTS (SELECT 1 FROM catalog_datasets ds WHERE ds.datasource_id = d.id))
  AND NOT EXISTS (SELECT 1 FROM catalog_catalogs c WHERE c.catalog_key = d.datasource_id)
  AND NOT EXISTS (SELECT 1 FROM catalog_catalog_connections x WHERE x.datasource_id = d.id AND x.role = 'SYNC');

INSERT INTO catalog_catalog_connections (catalog_id, datasource_id, role)
SELECT c.id, d.id, 'SYNC'
FROM catalog_datasources d
JOIN catalog_catalogs c ON c.catalog_key = d.datasource_id
WHERE NOT EXISTS (
    SELECT 1 FROM catalog_catalog_connections x
    WHERE x.datasource_id = d.id AND x.role = 'SYNC'
);

UPDATE catalog_datasets ds
SET catalog_id = x.catalog_id
FROM catalog_catalog_connections x
WHERE ds.catalog_id IS NULL
  AND x.datasource_id = ds.datasource_id
  AND x.role = 'SYNC';

-- 2단계: 1단계에서 엔진(impala/trino)에 만들어진 자동 카탈로그 중 데이터셋이 없고 엔진 외 연결도 없는 것 정리
-- (데이터셋이 있으면 "엔진 경유 수집" 카탈로그로 남긴다). 연결 행은 FK CASCADE.
DELETE FROM catalog_catalogs c
WHERE c.auto_created = true
  AND c.kind IN ('impala', 'trino')
  AND NOT EXISTS (SELECT 1 FROM catalog_datasets d WHERE d.catalog_id = c.id)
  AND NOT EXISTS (
      SELECT 1 FROM catalog_catalog_connections x
      JOIN catalog_datasources s ON s.id = x.datasource_id
      WHERE x.catalog_id = c.id AND s.type NOT IN ('impala', 'trino')
  );

COMMENT ON TABLE catalog_catalogs IS '카탈로그 — 데이터셋을 묶는 거버넌스 단위 (외부 카탈로그는 읽기 전용 미러)';
COMMENT ON COLUMN catalog_catalogs.id IS 'PK';
COMMENT ON COLUMN catalog_catalogs.catalog_key IS '외부 노출 고정 식별자 (자동 생성 카탈로그는 데이터 소스 datasource_id)';
COMMENT ON COLUMN catalog_catalogs.name IS '카탈로그 표시 이름';
COMMENT ON COLUMN catalog_catalogs.kind IS '기술 종류 (hive/iceberg-rest/unity_catalog/postgresql 등)';
COMMENT ON COLUMN catalog_catalogs.source_type IS 'EXTERNAL(외부 카탈로그 미러) / ARGUS(Argus 전용 논리 카탈로그)';
COMMENT ON COLUMN catalog_catalogs.auto_created IS '데이터 소스 생성 시 1:1 로 자동 생성된 카탈로그 여부';
COMMENT ON COLUMN catalog_catalogs.source_metadata IS '원본 메타 JSON (소유자·권한·태그 등, sync 가 매번 덮어씀)';
COMMENT ON COLUMN catalog_catalogs.summary IS '한 줄 요약 (큐레이션, sync 가 덮어쓰지 않음)';
COMMENT ON COLUMN catalog_catalogs.description IS '상세 설명 (큐레이션, sync 가 덮어쓰지 않음)';
COMMENT ON COLUMN catalog_catalogs.owner IS '담당자 (큐레이션, sync 가 덮어쓰지 않음)';
COMMENT ON COLUMN catalog_catalogs.status IS '상태 (active/removed)';
COMMENT ON COLUMN catalog_catalogs.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_catalogs.updated_at IS '수정 시각';
COMMENT ON TABLE catalog_catalog_connections IS '카탈로그 ↔ 데이터 소스 연결 (SYNC=메타 수집, QUERY=엔진 쿼리 이력·리니지)';
COMMENT ON COLUMN catalog_catalog_connections.id IS 'PK';
COMMENT ON COLUMN catalog_catalog_connections.catalog_id IS '카탈로그 catalog_catalogs(id) 참조';
COMMENT ON COLUMN catalog_catalog_connections.datasource_id IS '데이터 소스 catalog_datasources(id) 참조';
COMMENT ON COLUMN catalog_catalog_connections.role IS '연결 역할 (SYNC/QUERY)';
COMMENT ON COLUMN catalog_catalog_connections.remote_name IS '데이터 소스 쪽에서 이 카탈로그를 부르는 이름 (Trino 카탈로그명, UC catalog 등)';
COMMENT ON COLUMN catalog_catalog_connections.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_datasets.catalog_id IS '소속 카탈로그 catalog_catalogs(id) 참조 (NULL=미배정)';

-- =============================================================================
-- 데이터 소스 수집 — 범위·실행 이력 (design/datasource-sync-scope-design.md §6)
-- =============================================================================
CREATE TABLE IF NOT EXISTS catalog_datasource_sync_settings (
    datasource_id INTEGER PRIMARY KEY REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    scope_json TEXT,
    schedule_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    schedule_interval_minutes INTEGER,
    updated_by VARCHAR(200),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS catalog_datasource_sync_runs (
    id SERIAL PRIMARY KEY,
    datasource_id INTEGER NOT NULL REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    trigger_type VARCHAR(20) NOT NULL DEFAULT 'MANUAL',
    executor VARCHAR(20) NOT NULL,
    scope_json TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'QUEUED',
    phase VARCHAR(20),
    current_target VARCHAR(500),
    progress_done INTEGER NOT NULL DEFAULT 0,
    progress_total INTEGER,
    created_count INTEGER NOT NULL DEFAULT 0,
    updated_count INTEGER NOT NULL DEFAULT 0,
    removed_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    items_total INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    requested_by VARCHAR(200),
    cancel_requested_by VARCHAR(200),
    queued_at TIMESTAMPTZ DEFAULT now(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    heartbeat_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_catalog_datasource_sync_runs_datasource_id ON catalog_datasource_sync_runs (datasource_id);
CREATE INDEX IF NOT EXISTS ix_catalog_datasource_sync_runs_status ON catalog_datasource_sync_runs (status);

CREATE TABLE IF NOT EXISTS catalog_datasource_sync_run_items (
    id SERIAL PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES catalog_datasource_sync_runs(id) ON DELETE CASCADE,
    level VARCHAR(10) NOT NULL DEFAULT 'ERROR',
    target VARCHAR(500),
    message TEXT NOT NULL,
    occurred_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_catalog_datasource_sync_run_items_run_id ON catalog_datasource_sync_run_items (run_id);

COMMENT ON TABLE catalog_datasource_sync_settings IS '데이터 소스 수집 설정 — 범위·예약 (행이 없거나 범위가 비면 수집 차단)';
COMMENT ON COLUMN catalog_datasource_sync_settings.datasource_id IS '데이터 소스 catalog_datasources(id) 참조 (PK)';
COMMENT ON COLUMN catalog_datasource_sync_settings.scope_json IS '수집 범위 JSON {"include_all": bool, "include": [{"path": [...]}]}';
COMMENT ON COLUMN catalog_datasource_sync_settings.schedule_enabled IS '예약 수집 사용 여부';
COMMENT ON COLUMN catalog_datasource_sync_settings.schedule_interval_minutes IS '예약 수집 주기(분)';
COMMENT ON COLUMN catalog_datasource_sync_settings.updated_by IS '마지막으로 바꾼 사용자';
COMMENT ON COLUMN catalog_datasource_sync_settings.updated_at IS '수정 시각';
COMMENT ON TABLE catalog_datasource_sync_runs IS '데이터 소스 수집 실행 이력 — 백그라운드 작업의 상태·진행·결과';
COMMENT ON COLUMN catalog_datasource_sync_runs.id IS 'PK (metadata-sync 작업 id 로도 쓴다)';
COMMENT ON COLUMN catalog_datasource_sync_runs.datasource_id IS '데이터 소스 catalog_datasources(id) 참조';
COMMENT ON COLUMN catalog_datasource_sync_runs.trigger_type IS '시작 방식 (MANUAL/SCHEDULE)';
COMMENT ON COLUMN catalog_datasource_sync_runs.executor IS '실행 주체 (BUILTIN=백엔드 내장 sync, METADATA_SYNC=metadata-sync 작업)';
COMMENT ON COLUMN catalog_datasource_sync_runs.scope_json IS '실행 당시 수집 범위 JSON';
COMMENT ON COLUMN catalog_datasource_sync_runs.status IS '상태 (QUEUED/RUNNING/SUCCEEDED/PARTIAL/FAILED/CANCELLED)';
COMMENT ON COLUMN catalog_datasource_sync_runs.phase IS '단계 (LISTING/COLLECTING/REMOVING/DONE)';
COMMENT ON COLUMN catalog_datasource_sync_runs.current_target IS '지금 처리 중인 대상(테이블 경로)';
COMMENT ON COLUMN catalog_datasource_sync_runs.progress_done IS '처리한 테이블 수';
COMMENT ON COLUMN catalog_datasource_sync_runs.progress_total IS '전체 테이블 수 (대상 조회 전이면 NULL)';
COMMENT ON COLUMN catalog_datasource_sync_runs.created_count IS '생성한 데이터셋 수';
COMMENT ON COLUMN catalog_datasource_sync_runs.updated_count IS '갱신한 데이터셋 수';
COMMENT ON COLUMN catalog_datasource_sync_runs.removed_count IS '제거로 표시한 데이터셋 수';
COMMENT ON COLUMN catalog_datasource_sync_runs.failed_count IS '실패한 테이블 수';
COMMENT ON COLUMN catalog_datasource_sync_runs.items_total IS '실패·경고 항목 전체 수 (저장은 최대 1,000건)';
COMMENT ON COLUMN catalog_datasource_sync_runs.error_message IS '대표 오류 메시지';
COMMENT ON COLUMN catalog_datasource_sync_runs.requested_by IS '요청한 사용자 (예약이면 NULL)';
COMMENT ON COLUMN catalog_datasource_sync_runs.cancel_requested_by IS '취소를 요청한 사용자';
COMMENT ON COLUMN catalog_datasource_sync_runs.queued_at IS '접수 시각';
COMMENT ON COLUMN catalog_datasource_sync_runs.started_at IS '시작 시각';
COMMENT ON COLUMN catalog_datasource_sync_runs.finished_at IS '종료 시각';
COMMENT ON COLUMN catalog_datasource_sync_runs.heartbeat_at IS '마지막 진행 보고 시각 (응답 없음 판정)';
COMMENT ON TABLE catalog_datasource_sync_run_items IS '수집 실행의 실패·경고 항목 (성공은 건수만)';
COMMENT ON COLUMN catalog_datasource_sync_run_items.id IS 'PK';
COMMENT ON COLUMN catalog_datasource_sync_run_items.run_id IS '실행 catalog_datasource_sync_runs(id) 참조';
COMMENT ON COLUMN catalog_datasource_sync_run_items.level IS '수준 (ERROR/WARNING)';
COMMENT ON COLUMN catalog_datasource_sync_run_items.target IS '대상(테이블 경로)';
COMMENT ON COLUMN catalog_datasource_sync_run_items.message IS '사유';
COMMENT ON COLUMN catalog_datasource_sync_run_items.occurred_at IS '기록 시각';

-- ============================================================================
-- AI 에이전트 메타데이터 보강 (design/todo.md TODO-019·020·021·024)
-- 위험 등급·규제 준수, 실행 신원·권한, 기본 입출력 형식, 스킬, 데이터 접근
-- ============================================================================
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS risk_tier VARCHAR(20);
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS risk_rationale TEXT;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS impact_assessed_at DATE;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS impact_assessment_result VARCHAR(20);
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS impact_assessment_ref VARCHAR(1000);
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS compliance JSONB;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS log_retention_days INT;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS autonomy_level VARCHAR(20);
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS identity_type VARCHAR(30);
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS identity_principal VARCHAR(255);
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS identity_provider VARCHAR(100);
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS granted_scopes JSONB;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS on_behalf_of BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS default_input_modes JSONB;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS default_output_modes JSONB;
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agents_risk_tier ON catalog_ai_agents (risk_tier);

COMMENT ON COLUMN catalog_ai_agents.risk_tier IS '위험 등급 (minimal/limited/high/prohibited — EU AI Act 4단계와 같은 이름)';
COMMENT ON COLUMN catalog_ai_agents.risk_rationale IS '위험 등급을 매긴 근거';
COMMENT ON COLUMN catalog_ai_agents.impact_assessed_at IS '영향 평가 수행일';
COMMENT ON COLUMN catalog_ai_agents.impact_assessment_result IS '영향 평가 결과 (passed/conditional/failed/pending)';
COMMENT ON COLUMN catalog_ai_agents.impact_assessment_ref IS '영향 평가 문서 위치';
COMMENT ON COLUMN catalog_ai_agents.compliance IS '준수 대상 규제·표준 목록 (JSON 문자열 배열)';
COMMENT ON COLUMN catalog_ai_agents.log_retention_days IS '호출·판단 로그 보존 기간(일)';
COMMENT ON COLUMN catalog_ai_agents.autonomy_level IS '자율 수준 (advisory=제안만/supervised=사람 승인 후 실행/autonomous=자율 실행)';
COMMENT ON COLUMN catalog_ai_agents.identity_type IS '실행 신원 유형 (service_account/oauth_client/workload/user_delegated)';
COMMENT ON COLUMN catalog_ai_agents.identity_principal IS '실행 신원 식별자 (계정 ID·client_id·SPIFFE ID 등)';
COMMENT ON COLUMN catalog_ai_agents.identity_provider IS '신원 제공자 (keycloak/ldap/k8s/aws-iam 등)';
COMMENT ON COLUMN catalog_ai_agents.granted_scopes IS '부여된 권한 범위 (JSON 문자열 배열)';
COMMENT ON COLUMN catalog_ai_agents.on_behalf_of IS '사용자를 대신해 실행하는지 (OBO 위임)';
COMMENT ON COLUMN catalog_ai_agents.default_input_modes IS '기본 입력 MIME 형식 (A2A defaultInputModes, JSON 배열)';
COMMENT ON COLUMN catalog_ai_agents.default_output_modes IS '기본 출력 MIME 형식 (A2A defaultOutputModes, JSON 배열)';

CREATE TABLE IF NOT EXISTS catalog_ai_agent_skills (
    id SERIAL PRIMARY KEY,
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    skill_key VARCHAR(100) NOT NULL,
    name VARCHAR(200) NOT NULL,
    description TEXT,
    tags JSONB,
    examples JSONB,
    input_modes JSONB,
    output_modes JSONB,
    sort_order INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (agent_id, skill_key)
);
COMMENT ON TABLE catalog_ai_agent_skills IS '에이전트가 외부에 내세우는 스킬 (A2A AgentSkill — 호출하는 도구와 구분)';
COMMENT ON COLUMN catalog_ai_agent_skills.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agent_skills.agent_id IS '소속 에이전트 (catalog_ai_agents(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_skills.skill_key IS '스킬 ID (A2A skill id, 에이전트 안에서 고유)';
COMMENT ON COLUMN catalog_ai_agent_skills.name IS '스킬 이름';
COMMENT ON COLUMN catalog_ai_agent_skills.description IS '스킬 설명';
COMMENT ON COLUMN catalog_ai_agent_skills.tags IS '태그 (JSON 문자열 배열)';
COMMENT ON COLUMN catalog_ai_agent_skills.examples IS '예시 요청 (JSON 문자열 배열)';
COMMENT ON COLUMN catalog_ai_agent_skills.input_modes IS '입력 MIME 형식 (NULL = 에이전트 기본값)';
COMMENT ON COLUMN catalog_ai_agent_skills.output_modes IS '출력 MIME 형식 (NULL = 에이전트 기본값)';
COMMENT ON COLUMN catalog_ai_agent_skills.sort_order IS '표시 순서';
COMMENT ON COLUMN catalog_ai_agent_skills.created_at IS '생성 시각';

CREATE TABLE IF NOT EXISTS catalog_ai_agent_data_access (
    id SERIAL PRIMARY KEY,
    agent_id INT NOT NULL REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    datasource_id INT REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    dataset_id INT REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    access VARCHAR(20) NOT NULL DEFAULT 'read',
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT ck_ai_agent_data_access_one_target CHECK ((datasource_id IS NULL) <> (dataset_id IS NULL))
);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_data_access_agent_id ON catalog_ai_agent_data_access (agent_id);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_data_access_datasource_id ON catalog_ai_agent_data_access (datasource_id);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_data_access_dataset_id ON catalog_ai_agent_data_access (dataset_id);
COMMENT ON TABLE catalog_ai_agent_data_access IS '에이전트가 읽거나 쓰는 데이터 소스·데이터셋 (둘 중 하나만)';
COMMENT ON COLUMN catalog_ai_agent_data_access.id IS 'PK';
COMMENT ON COLUMN catalog_ai_agent_data_access.agent_id IS '소속 에이전트 (catalog_ai_agents(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_data_access.datasource_id IS '데이터 소스 전체 접근 (catalog_datasources(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_data_access.dataset_id IS '데이터셋 접근 (catalog_datasets(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_ai_agent_data_access.access IS '접근 종류 (read/write/read_write)';
COMMENT ON COLUMN catalog_ai_agent_data_access.description IS '용도 설명';
COMMENT ON COLUMN catalog_ai_agent_data_access.created_at IS '생성 시각';

-- ---------------------------------------------------------------------------
-- Data Quality - 건수 기반 결과, 진단 실행(워커 대기열), 워커 (TODO-087)
-- ---------------------------------------------------------------------------
ALTER TABLE catalog_quality_result ADD COLUMN IF NOT EXISTS checked_count BIGINT;
ALTER TABLE catalog_quality_result ADD COLUMN IF NOT EXISTS error_count BIGINT;
COMMENT ON COLUMN catalog_quality_result.checked_count IS '진단한 건수 (건수를 세지 않는 평가는 NULL)';
COMMENT ON COLUMN catalog_quality_result.error_count IS '진단한 건수 가운데 오류 건수';

CREATE TABLE IF NOT EXISTS catalog_quality_runs (
    id SERIAL PRIMARY KEY,
    dataset_id INT NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    engine VARCHAR(20) NOT NULL DEFAULT 'TRINO',
    engine_datasource_id INT REFERENCES catalog_datasources(id) ON DELETE SET NULL,
    engine_table VARCHAR(700),
    trigger_type VARCHAR(20) NOT NULL DEFAULT 'MANUAL',
    status VARCHAR(20) NOT NULL DEFAULT 'QUEUED',
    current_target VARCHAR(500),
    progress_done INT NOT NULL DEFAULT 0,
    progress_total INT,
    rules_total INT NOT NULL DEFAULT 0,
    rules_evaluated INT NOT NULL DEFAULT 0,
    checked_count BIGINT,
    error_count BIGINT,
    score NUMERIC(5,2),
    query_ids TEXT,
    plan_json TEXT,
    error_message TEXT,
    requested_by VARCHAR(200),
    cancel_requested_by VARCHAR(200),
    worker_id VARCHAR(200),
    queued_at TIMESTAMPTZ DEFAULT now(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    heartbeat_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_catalog_quality_runs_dataset_id ON catalog_quality_runs (dataset_id);
CREATE INDEX IF NOT EXISTS ix_catalog_quality_runs_status ON catalog_quality_runs (status);
COMMENT ON TABLE catalog_quality_runs IS '품질 진단 실행 — 품질 워커가 처리하는 대기열이자 모니터링 정본';
COMMENT ON COLUMN catalog_quality_runs.id IS 'PK';
COMMENT ON COLUMN catalog_quality_runs.dataset_id IS '대상 데이터셋 (catalog_datasets(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_quality_runs.engine IS '실행 엔진 (TRINO)';
COMMENT ON COLUMN catalog_quality_runs.engine_datasource_id IS '쿼리를 실행하는 엔진 데이터 소스 (catalog_datasources(id) 참조)';
COMMENT ON COLUMN catalog_quality_runs.engine_table IS '엔진 쪽 테이블 이름 (catalog.schema.table)';
COMMENT ON COLUMN catalog_quality_runs.trigger_type IS '시작 방식 (MANUAL/SCHEDULE)';
COMMENT ON COLUMN catalog_quality_runs.status IS '상태 (QUEUED/RUNNING/SUCCEEDED/PARTIAL/FAILED/CANCELLED)';
COMMENT ON COLUMN catalog_quality_runs.current_target IS '지금 실행 중인 쿼리 설명';
COMMENT ON COLUMN catalog_quality_runs.progress_done IS '끝난 쿼리 수';
COMMENT ON COLUMN catalog_quality_runs.progress_total IS '전체 쿼리 수';
COMMENT ON COLUMN catalog_quality_runs.rules_total IS '활성 규칙 수';
COMMENT ON COLUMN catalog_quality_runs.rules_evaluated IS '이번 실행에서 평가한 규칙 수';
COMMENT ON COLUMN catalog_quality_runs.checked_count IS '진단 건수 합계';
COMMENT ON COLUMN catalog_quality_runs.error_count IS '오류 건수 합계';
COMMENT ON COLUMN catalog_quality_runs.score IS '실행 직후 기록된 품질 점수';
COMMENT ON COLUMN catalog_quality_runs.query_ids IS '엔진 쿼리 ID (JSON 배열)';
ALTER TABLE catalog_quality_runs ADD COLUMN IF NOT EXISTS plan_json TEXT;
COMMENT ON COLUMN catalog_quality_runs.plan_json IS '실행 계획의 바탕 (규칙·컬럼 타입·참조 대상 JSON) - 결과 판정에 사용';
COMMENT ON COLUMN catalog_quality_runs.error_message IS '실패·부분 실패 사유';
COMMENT ON COLUMN catalog_quality_runs.requested_by IS '요청자';
COMMENT ON COLUMN catalog_quality_runs.cancel_requested_by IS '취소 요청자 (값이 있으면 워커가 중단)';
COMMENT ON COLUMN catalog_quality_runs.worker_id IS '처리한 워커';
COMMENT ON COLUMN catalog_quality_runs.queued_at IS '요청 시각';
COMMENT ON COLUMN catalog_quality_runs.started_at IS '시작 시각';
COMMENT ON COLUMN catalog_quality_runs.finished_at IS '종료 시각';
COMMENT ON COLUMN catalog_quality_runs.heartbeat_at IS '워커의 마지막 진행 보고 시각';
ALTER TABLE catalog_quality_runs ADD COLUMN IF NOT EXISTS kind VARCHAR(20) NOT NULL DEFAULT 'CHECK';
COMMENT ON COLUMN catalog_quality_runs.kind IS '실행 종류 (CHECK 규칙 진단 / PROFILE 컬럼 통계 수집)';

CREATE TABLE IF NOT EXISTS catalog_quality_workers (
    worker_id VARCHAR(200) PRIMARY KEY,
    hostname VARCHAR(255),
    version VARCHAR(50),
    started_at TIMESTAMPTZ DEFAULT now(),
    heartbeat_at TIMESTAMPTZ,
    current_run_id INT
);
COMMENT ON TABLE catalog_quality_workers IS '품질 워커 — 주기적으로 heartbeat 를 갱신 (모니터링용)';
COMMENT ON COLUMN catalog_quality_workers.worker_id IS '워커 식별자 (호스트-PID)';
COMMENT ON COLUMN catalog_quality_workers.hostname IS '호스트 이름';
ALTER TABLE catalog_quality_workers ADD COLUMN IF NOT EXISTS version VARCHAR(50);
COMMENT ON COLUMN catalog_quality_workers.version IS '워커 버전';
COMMENT ON COLUMN catalog_quality_workers.started_at IS '기동 시각';
COMMENT ON COLUMN catalog_quality_workers.heartbeat_at IS '마지막 heartbeat 시각';
COMMENT ON COLUMN catalog_quality_workers.current_run_id IS '처리 중인 실행 (없으면 NULL)';
ALTER TABLE catalog_quality_workers ADD COLUMN IF NOT EXISTS owner VARCHAR(200);
COMMENT ON COLUMN catalog_quality_workers.owner IS '이 워커 ID 를 등록한 인증 주체 (API 키, apikey:<id>)';

-- ---------------------------------------------------------------------------
-- 품질 진단 작업 (TODO-089, 예전 이름 품질 배치 작업) — 대상·품질 지표·주기를 정해 두고 주기적으로 진단
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS catalog_quality_jobs (
    id SERIAL PRIMARY KEY,
    name VARCHAR(200) NOT NULL UNIQUE,
    description TEXT,
    targets_json TEXT NOT NULL DEFAULT '[]',
    indicators VARCHAR(500),
    schedule_type VARCHAR(20) NOT NULL DEFAULT 'NONE',
    schedule_time VARCHAR(5),
    schedule_day INT,
    schedule_interval_hours INT,
    timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Seoul',
    enabled BOOLEAN NOT NULL DEFAULT true,
    next_run_at TIMESTAMPTZ,
    created_by VARCHAR(200),
    updated_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_catalog_quality_jobs_next_run_at ON catalog_quality_jobs (next_run_at);
COMMENT ON TABLE catalog_quality_jobs IS '품질 진단 작업 — 대상·품질 지표·주기의 정의';
COMMENT ON COLUMN catalog_quality_jobs.id IS 'PK';
COMMENT ON COLUMN catalog_quality_jobs.name IS '작업 이름 (유일)';
COMMENT ON COLUMN catalog_quality_jobs.description IS '설명';
COMMENT ON COLUMN catalog_quality_jobs.targets_json IS '대상 JSON 배열 (type: catalog/schema/dataset) - 카탈로그·스키마는 실행 시점에 데이터셋으로 푼다';
COMMENT ON COLUMN catalog_quality_jobs.indicators IS '측정할 품질 지표 키 (쉼표 구분, NULL 이면 전체)';
COMMENT ON COLUMN catalog_quality_jobs.schedule_type IS '주기 (NONE/HOURLY/DAILY/WEEKLY/MONTHLY)';
COMMENT ON COLUMN catalog_quality_jobs.schedule_time IS '실행 시각 HH:MM (DAILY/WEEKLY/MONTHLY)';
COMMENT ON COLUMN catalog_quality_jobs.schedule_day IS 'WEEKLY: 요일 0(월)~6(일), MONTHLY: 날짜 1~31 (없는 날은 말일)';
COMMENT ON COLUMN catalog_quality_jobs.schedule_interval_hours IS 'HOURLY: N 시간마다';
COMMENT ON COLUMN catalog_quality_jobs.timezone IS '주기를 해석하는 시간대';
COMMENT ON COLUMN catalog_quality_jobs.enabled IS '사용 여부 (false 면 주기 실행 안 함)';
COMMENT ON COLUMN catalog_quality_jobs.next_run_at IS '다음 주기 실행 시각';
COMMENT ON COLUMN catalog_quality_jobs.created_by IS '만든 사람';
COMMENT ON COLUMN catalog_quality_jobs.updated_by IS '마지막으로 고친 사람';
COMMENT ON COLUMN catalog_quality_jobs.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_quality_jobs.updated_at IS '수정 시각';

CREATE TABLE IF NOT EXISTS catalog_quality_job_runs (
    id SERIAL PRIMARY KEY,
    job_id INT NOT NULL REFERENCES catalog_quality_jobs(id) ON DELETE CASCADE,
    trigger_type VARCHAR(20) NOT NULL DEFAULT 'SCHEDULE',
    status VARCHAR(20) NOT NULL DEFAULT 'RUNNING',
    indicators VARCHAR(500),
    targets_total INT NOT NULL DEFAULT 0,
    runs_total INT NOT NULL DEFAULT 0,
    runs_succeeded INT NOT NULL DEFAULT 0,
    runs_failed INT NOT NULL DEFAULT 0,
    skipped_json TEXT,
    checked_count BIGINT,
    error_count BIGINT,
    message TEXT,
    requested_by VARCHAR(200),
    started_at TIMESTAMPTZ DEFAULT now(),
    finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_catalog_quality_job_runs_job_id ON catalog_quality_job_runs (job_id);
CREATE INDEX IF NOT EXISTS ix_catalog_quality_job_runs_status ON catalog_quality_job_runs (status);
COMMENT ON TABLE catalog_quality_job_runs IS '품질 진단 작업의 실행 1회 (작업 이력)';
COMMENT ON COLUMN catalog_quality_job_runs.id IS 'PK';
COMMENT ON COLUMN catalog_quality_job_runs.job_id IS '품질 진단 작업 (catalog_quality_jobs(id) 참조, CASCADE)';
COMMENT ON COLUMN catalog_quality_job_runs.trigger_type IS '시작 방식 (SCHEDULE/MANUAL)';
COMMENT ON COLUMN catalog_quality_job_runs.status IS '상태 (RUNNING/SUCCEEDED/PARTIAL/FAILED/CANCELLED/SKIPPED)';
COMMENT ON COLUMN catalog_quality_job_runs.indicators IS '실행 시점의 품질 지표 키 (쉼표 구분, NULL 이면 전체)';
COMMENT ON COLUMN catalog_quality_job_runs.targets_total IS '대상 데이터셋 수';
COMMENT ON COLUMN catalog_quality_job_runs.runs_total IS '대기열에 넣은 데이터셋 실행 수';
COMMENT ON COLUMN catalog_quality_job_runs.runs_succeeded IS '성공한 데이터셋 실행 수';
COMMENT ON COLUMN catalog_quality_job_runs.runs_failed IS '실패·일부 실패·취소된 데이터셋 실행 수';
COMMENT ON COLUMN catalog_quality_job_runs.skipped_json IS '실행하지 않은 데이터셋과 사유 (JSON 배열)';
COMMENT ON COLUMN catalog_quality_job_runs.checked_count IS '진단 건수 합계';
COMMENT ON COLUMN catalog_quality_job_runs.error_count IS '오류 건수 합계';
COMMENT ON COLUMN catalog_quality_job_runs.message IS '실패·건너뜀 사유';
COMMENT ON COLUMN catalog_quality_job_runs.requested_by IS '요청자 (주기 실행은 NULL)';
COMMENT ON COLUMN catalog_quality_job_runs.started_at IS '시작 시각';
COMMENT ON COLUMN catalog_quality_job_runs.finished_at IS '종료 시각';
ALTER TABLE catalog_quality_job_runs ADD COLUMN IF NOT EXISTS cancel_requested_by VARCHAR(200);
COMMENT ON COLUMN catalog_quality_job_runs.cancel_requested_by IS '취소 요청자 (값이 있으면 마감할 때 CANCELLED)';

ALTER TABLE catalog_quality_runs ADD COLUMN IF NOT EXISTS job_run_id INT REFERENCES catalog_quality_job_runs(id) ON DELETE SET NULL;
ALTER TABLE catalog_quality_runs ADD COLUMN IF NOT EXISTS indicators VARCHAR(500);
CREATE INDEX IF NOT EXISTS ix_catalog_quality_runs_job_run_id ON catalog_quality_runs (job_run_id);
COMMENT ON COLUMN catalog_quality_runs.job_run_id IS '이 실행을 넣은 작업 실행 (직접 요청한 실행은 NULL)';
COMMENT ON COLUMN catalog_quality_runs.indicators IS '측정한 품질 지표 키 (쉼표 구분, NULL 이면 전체)';
-- 측정할 품질 지표(미리 정의한 지표) 선택 — 배치 작업·배치 실행·진단 실행
ALTER TABLE catalog_quality_jobs ADD COLUMN IF NOT EXISTS definition_ids VARCHAR(2000);
COMMENT ON COLUMN catalog_quality_jobs.definition_ids IS '측정할 품질 지표 ID (catalog_quality_definition, 쉼표 구분, NULL 이면 전체)';
-- 진단과 함께 프로파일도 대기열에 넣기 (TODO-095)
ALTER TABLE catalog_quality_jobs ADD COLUMN IF NOT EXISTS include_profile BOOLEAN NOT NULL DEFAULT false;
COMMENT ON COLUMN catalog_quality_jobs.include_profile IS '진단과 함께 프로파일(컬럼 통계 수집) 실행도 대기열에 넣는다 (규칙 없는 대상 데이터셋도 프로파일)';
-- 작업 실행의 오류율이 이 값(%)을 넘으면 알림 (TODO-089, 알림 규칙 QUALITY_JOB_FAILED)
ALTER TABLE catalog_quality_jobs ADD COLUMN IF NOT EXISTS alert_error_rate NUMERIC(7,4);
COMMENT ON COLUMN catalog_quality_jobs.alert_error_rate IS '오류율 알림 임계(%) - 작업 실행의 오류율이 이 값을 넘으면 QUALITY_JOB_FAILED 알림 (NULL 이면 실패만 알림)';
ALTER TABLE catalog_quality_job_runs ADD COLUMN IF NOT EXISTS definition_ids VARCHAR(2000);
COMMENT ON COLUMN catalog_quality_job_runs.definition_ids IS '실행 시점에 고른 품질 지표 ID (쉼표 구분, NULL 이면 전체)';
ALTER TABLE catalog_quality_runs ADD COLUMN IF NOT EXISTS definition_ids VARCHAR(2000);
COMMENT ON COLUMN catalog_quality_runs.definition_ids IS '측정한 품질 지표 ID (쉼표 구분, NULL 이면 가리지 않음)';

ALTER TABLE catalog_quality_result ADD COLUMN IF NOT EXISTS run_id INT REFERENCES catalog_quality_runs(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS ix_catalog_quality_result_run_id ON catalog_quality_result (run_id);
-- 규칙마다 가장 최근 결과를 찾는 조회(service._latest_results — 완료 처리의 이어받기 · 점수 재계산) (TODO-094)
CREATE INDEX IF NOT EXISTS ix_quality_result_rule_checked ON catalog_quality_result (rule_id, checked_at, id);
COMMENT ON COLUMN catalog_quality_result.run_id IS '이 결과를 만든 진단 실행 (서버 검증·외부 반입은 NULL)';

-- ---------------------------------------------------------------------------
-- Data Quality - 규칙의 도메인: 같은 유형을 품질 지표 16개로 나눈다 (TODO-091)
-- ---------------------------------------------------------------------------
ALTER TABLE catalog_quality_rule ADD COLUMN IF NOT EXISTS domain VARCHAR(32);
COMMENT ON COLUMN catalog_quality_rule.domain IS '품질 지표를 가르는 도메인 (CODE/YN, AMOUNT/QUANTITY/RATE, TIME_ORDER/SEQUENCE). NULL 이면 컬럼 이름으로 정함';

-- 품질 지표 — 미리 정해 두고 컬럼에 할당하는 진단 기준. 할당하면 그 컬럼에 이 지표를 가리키는 규칙이 생긴다
CREATE TABLE IF NOT EXISTS catalog_quality_definition (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    category VARCHAR(32) NOT NULL,
    check_type VARCHAR(50) NOT NULL,
    expected_value TEXT,
    threshold DECIMAL(5,2) DEFAULT 100.00,
    severity VARCHAR(16) NOT NULL DEFAULT 'WARNING',
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
COMMENT ON TABLE catalog_quality_definition IS '품질 지표 — 미리 정해 두고 컬럼에 할당하는 진단 기준';
COMMENT ON COLUMN catalog_quality_definition.id IS 'PK';
COMMENT ON COLUMN catalog_quality_definition.name IS '지표 이름 (고유)';
COMMENT ON COLUMN catalog_quality_definition.category IS '분류 — 관리지침 진단 기준 키 (DATE/YN/CODE/AMOUNT/QUANTITY/RATE/NUMBER/REQUIRED/DUPLICATE/BROKEN_TEXT/WHITESPACE)';
COMMENT ON COLUMN catalog_quality_definition.check_type IS '규칙 유형 (NOT_NULL/UNIQUE/DATE_FORMAT/REGEX/ACCEPTED_VALUES/MIN_VALUE/MAX_VALUE/BROKEN_TEXT/WHITESPACE)';
COMMENT ON COLUMN catalog_quality_definition.expected_value IS '기준값 — 날짜 형식·허용 값·범위·정규식';
COMMENT ON COLUMN catalog_quality_definition.threshold IS '통과 임계값 (%)';
COMMENT ON COLUMN catalog_quality_definition.severity IS '심각도 (BREAKING/WARNING/INFO)';
COMMENT ON COLUMN catalog_quality_definition.description IS '설명';
COMMENT ON COLUMN catalog_quality_definition.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_quality_definition.updated_at IS '수정 시각';

ALTER TABLE catalog_quality_rule ADD COLUMN IF NOT EXISTS definition_id INT REFERENCES catalog_quality_definition(id) ON DELETE SET NULL;
COMMENT ON COLUMN catalog_quality_rule.definition_id IS '할당된 품질 지표 (catalog_quality_definition(id) 참조). NULL 이면 데이터셋에서 직접 정한 규칙';
CREATE INDEX IF NOT EXISTS idx_quality_rule_definition ON catalog_quality_rule (definition_id);

-- AI-Ready 메타데이터 — 「공공데이터의 인공지능 친화적 관리 가이드라인」 항목 (TODO-096 1단계,
-- design/ai-ready-public-data-guideline-review.md §5.2). 기존 설치 업그레이드용, 재실행 안전.
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS legal_basis TEXT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS publisher VARCHAR(200);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS landing_page VARCHAR(1000);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS contact_email VARCHAR(255);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS data_language VARCHAR(50);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS persistent_id VARCHAR(255);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS temporal_start DATE;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS temporal_end DATE;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS spatial_coverage VARCHAR(255);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS data_version VARCHAR(50);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS version_notes TEXT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS license VARCHAR(30);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS license_url VARCHAR(1000);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS rights TEXT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS allowed_uses VARCHAR(100);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS contains_synthetic VARCHAR(5);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS contains_machine_annotation VARCHAR(5);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS data_biases TEXT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS known_limitations TEXT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS missing_data_info TEXT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS missing_value_notation VARCHAR(100);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS privacy_measures TEXT;
COMMENT ON COLUMN catalog_datasets.legal_basis IS '관련법령 (dct:references)';
COMMENT ON COLUMN catalog_datasets.publisher IS '제공기관 (dct:publisher). NULL 이면 설정 ai_ready_publisher';
COMMENT ON COLUMN catalog_datasets.landing_page IS '제공시스템 URL (dcat:landingPage)';
COMMENT ON COLUMN catalog_datasets.contact_email IS '공용 문의 연락처 이메일 (dcat:contactPoint). NULL 이면 설정 ai_ready_contact_email';
COMMENT ON COLUMN catalog_datasets.data_language IS '언어 ISO 639-1 쉼표 구분 (dct:language). NULL 이면 설정 ai_ready_language';
COMMENT ON COLUMN catalog_datasets.persistent_id IS '영구 식별자 (dct:identifier). NULL 이면 URN';
COMMENT ON COLUMN catalog_datasets.temporal_start IS '시간범위 시작 (dct:temporal)';
COMMENT ON COLUMN catalog_datasets.temporal_end IS '시간범위 끝 (dct:temporal)';
COMMENT ON COLUMN catalog_datasets.spatial_coverage IS '공간범위 (dct:spatial)';
COMMENT ON COLUMN catalog_datasets.data_version IS '데이터 버전 (owl:versionInfo)';
COMMENT ON COLUMN catalog_datasets.version_notes IS '버전 노트 — 이전 버전 대비 변경 사항 (adms:versionNotes)';
COMMENT ON COLUMN catalog_datasets.license IS '라이선스 코드 (KOGL-1~4/CC-BY-4.0 등/CUSTOM). NULL 이면 설정 ai_ready_license';
COMMENT ON COLUMN catalog_datasets.license_url IS '라이선스·이용약관 URL';
COMMENT ON COLUMN catalog_datasets.rights IS '저작권·이용 조건 (dct:rights)';
COMMENT ON COLUMN catalog_datasets.allowed_uses IS '허용 이용 유형 쉼표 구분 (VIEW/ANALYSIS/COMBINE/AI_TRAINING)';
COMMENT ON COLUMN catalog_datasets.contains_synthetic IS '합성 데이터 포함 여부 (true/false)';
COMMENT ON COLUMN catalog_datasets.contains_machine_annotation IS '기계 자동 주석(라벨) 포함 여부 (true/false)';
COMMENT ON COLUMN catalog_datasets.data_biases IS '알려진 편향 (rai:dataBiases)';
COMMENT ON COLUMN catalog_datasets.known_limitations IS '한계·해석 유의사항 (rai:knownLimitations)';
COMMENT ON COLUMN catalog_datasets.missing_data_info IS '결측 비율·사유·처리 방식 (rai:dataCollectionMissingData)';
COMMENT ON COLUMN catalog_datasets.missing_value_notation IS '결측·특수값 표기 규칙';
COMMENT ON COLUMN catalog_datasets.privacy_measures IS '개인정보 보호조치 — 비식별·가명처리 방식, 적정성 검토';
-- 데이터 카드 '사용 시 고려사항' (TODO-150)
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS social_impact TEXT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS risk_mitigation TEXT;
COMMENT ON COLUMN catalog_datasets.social_impact IS '사회적 영향 — 활용 시 기대 효과·우려 (rai:dataSocialImpact)';
COMMENT ON COLUMN catalog_datasets.risk_mitigation IS '리스크 완화 권고 — 이용자가 지킬 조치';

-- AI-Ready 체크리스트 수동 판정 (TODO-096 2단계, app/catalog/ai_ready_check.py). 자동 판정은 저장하지 않고 조회 때 계산한다.
CREATE TABLE IF NOT EXISTS catalog_ai_ready_judgment (
    id SERIAL PRIMARY KEY,
    dataset_id INTEGER NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    item_key VARCHAR(10) NOT NULL,
    status VARCHAR(10) NOT NULL,
    note TEXT,
    judged_by VARCHAR(200),
    judged_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_ai_ready_judgment UNIQUE (dataset_id, item_key)
);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_ready_judgment_dataset_id ON catalog_ai_ready_judgment USING btree (dataset_id);
COMMENT ON TABLE catalog_ai_ready_judgment IS 'AI-Ready 체크리스트 항목의 수동 판정 — 자동 판정보다 우선, 행을 지우면 자동 판정으로 돌아감';
COMMENT ON COLUMN catalog_ai_ready_judgment.item_key IS '체크리스트 항목 키 — C01~C33(공통), T1~T5(유형별)';
COMMENT ON COLUMN catalog_ai_ready_judgment.status IS 'PASS(적정) / FAIL(미흡) / NA(해당없음)';
COMMENT ON COLUMN catalog_ai_ready_judgment.note IS '판정 근거 — 문서 링크·메모';
COMMENT ON COLUMN catalog_ai_ready_judgment.judged_by IS '판정한 사용자';
COMMENT ON COLUMN catalog_ai_ready_judgment.judged_at IS '판정 시각';

-- 데이터셋 배포본 (TODO-096 3단계, dcat:Distribution). Argus 는 데이터를 배포하지 않고 위치·형식·용량·체크섬만 기록한다.
CREATE TABLE IF NOT EXISTS catalog_dataset_distribution (
    id SERIAL PRIMARY KEY,
    dataset_id INTEGER NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    title VARCHAR(200),
    description TEXT,
    format VARCHAR(30),
    media_type VARCHAR(100),
    access_url VARCHAR(1000) NOT NULL,
    download_url VARCHAR(1000),
    byte_size BIGINT,
    checksum_algorithm VARCHAR(20),
    checksum VARCHAR(200),
    ordinal INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_distribution_dataset_id ON catalog_dataset_distribution USING btree (dataset_id);
COMMENT ON TABLE catalog_dataset_distribution IS '데이터셋 배포본 (dcat:Distribution) — 포털·API·파일 서버에 있는 배포본의 위치·형식·용량·체크섬';
COMMENT ON COLUMN catalog_dataset_distribution.title IS '배포본 이름 (dct:title)';
COMMENT ON COLUMN catalog_dataset_distribution.format IS '형식 (dct:format) — CSV/JSON/PARQUET/API 등';
COMMENT ON COLUMN catalog_dataset_distribution.media_type IS 'MIME (dcat:mediaType). NULL 이면 형식에서 정함';
COMMENT ON COLUMN catalog_dataset_distribution.access_url IS '접속 URL (dcat:accessURL)';
COMMENT ON COLUMN catalog_dataset_distribution.download_url IS '내려받기 URL (dcat:downloadURL)';
COMMENT ON COLUMN catalog_dataset_distribution.byte_size IS '용량 바이트 (dcat:byteSize)';
COMMENT ON COLUMN catalog_dataset_distribution.checksum_algorithm IS '체크섬 알고리즘 SHA-256/SHA-512/SHA-1/MD5 (spdx:algorithm)';
COMMENT ON COLUMN catalog_dataset_distribution.checksum IS '체크섬 값 16진수 (spdx:checksumValue)';

-- 오류 신고·개선 요청 처리 (TODO-096 4단계, 체크리스트 C31). 데이터셋의 최상위 댓글 중 분류가 bug·suggestion 인 것만 값이 있다.
ALTER TABLE catalog_comments ADD COLUMN IF NOT EXISTS status VARCHAR(20);
ALTER TABLE catalog_comments ADD COLUMN IF NOT EXISTS due_at TIMESTAMPTZ;
ALTER TABLE catalog_comments ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ;
ALTER TABLE catalog_comments ADD COLUMN IF NOT EXISTS resolution TEXT;
ALTER TABLE catalog_comments ADD COLUMN IF NOT EXISTS handled_by VARCHAR(100);
CREATE INDEX IF NOT EXISTS ix_catalog_comments_status ON catalog_comments USING btree (entity_type, status);
COMMENT ON COLUMN catalog_comments.status IS '오류 신고·개선 요청 처리 상태 OPEN/IN_PROGRESS/RESOLVED/REJECTED. 처리 대상이 아니면 NULL';
COMMENT ON COLUMN catalog_comments.due_at IS '처리 기한 — 접수 시각 + 설정 ai_ready_report_due_days';
COMMENT ON COLUMN catalog_comments.resolved_at IS '해결·소명한 시각';
COMMENT ON COLUMN catalog_comments.resolution IS '처리 결과 또는 소명 사유';
COMMENT ON COLUMN catalog_comments.handled_by IS '처리 상태를 마지막으로 바꾼 사용자';
-- 기존 댓글 중 처리 대상(데이터셋 최상위 오류 신고·개선 요청)은 접수 상태로, 기한은 작성 시각 + 10일
UPDATE catalog_comments SET status = 'OPEN', due_at = created_at + INTERVAL '10 days'
 WHERE status IS NULL AND entity_type = 'dataset' AND parent_id IS NULL AND is_deleted = false
   AND category IN ('bug', 'suggestion');

-- 데이터 버전 이력 (TODO-096 4단계, 체크리스트 C32). 데이터셋의 '버전'(owl:versionInfo)을 바꿀 때마다 한 줄.
CREATE TABLE IF NOT EXISTS catalog_dataset_version (
    id SERIAL PRIMARY KEY,
    dataset_id INTEGER NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    version VARCHAR(50) NOT NULL,
    notes TEXT,
    created_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_version_dataset_id ON catalog_dataset_version USING btree (dataset_id);
COMMENT ON TABLE catalog_dataset_version IS '데이터 버전 이력 — 버전 라벨·노트·바꾼 사람·시각 (가이드라인 §3 버전 관리)';
COMMENT ON COLUMN catalog_dataset_version.version IS '버전 라벨 (owl:versionInfo)';
COMMENT ON COLUMN catalog_dataset_version.notes IS '버전 노트 — 이전 버전 대비 변경 사항 (adms:versionNotes)';
COMMENT ON COLUMN catalog_dataset_version.created_by IS '버전을 붙인 사용자';
-- 이용자 평가 (TODO-096 남은 일 5, 가이드라인 §3 권고) — 데이터셋마다 사용자 한 명이 별점 하나(1~5)와 사용 사례(선택)
CREATE TABLE IF NOT EXISTS catalog_dataset_rating (
    id SERIAL PRIMARY KEY,
    dataset_id INTEGER NOT NULL REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    username VARCHAR(100) NOT NULL,
    author_name VARCHAR(200),
    rating INTEGER NOT NULL,
    usage_case TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_dataset_rating_user UNIQUE (dataset_id, username)
);
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_rating_dataset_id ON catalog_dataset_rating (dataset_id);
COMMENT ON TABLE catalog_dataset_rating IS '데이터셋 이용자 평가 — 별점 1~5 · 사용 사례, (데이터셋, 사용자)마다 하나';
COMMENT ON COLUMN catalog_dataset_rating.username IS '평가한 사용자 (삭제 권한 · 하나만 남기기 기준)';
COMMENT ON COLUMN catalog_dataset_rating.author_name IS '표시명 "성이름(username)" — 쓸 때의 이름';
COMMENT ON COLUMN catalog_dataset_rating.rating IS '별점 1~5';
COMMENT ON COLUMN catalog_dataset_rating.usage_case IS '사용 사례 (선택, 1000자까지)';

-- 데이터 사전 — 컬럼 단위·산정기준 (TODO-096, 체크리스트 C08). 담당자가 쓰는 값이라 수집(metadata-sync)이 덮어쓰지 않는다.
ALTER TABLE catalog_dataset_schemas ADD COLUMN IF NOT EXISTS unit VARCHAR(50);
ALTER TABLE catalog_dataset_schemas ADD COLUMN IF NOT EXISTS calculation TEXT;
COMMENT ON COLUMN catalog_dataset_schemas.unit IS '단위 — 원, %, km, 명 등 (데이터 사전, Croissant sc:unitText). 수집이 덮어쓰지 않음';
COMMENT ON COLUMN catalog_dataset_schemas.calculation IS '산정기준 — 값을 계산·집계하는 방식 (데이터 사전). 수집이 덮어쓰지 않음';

-- AI 제안의 근거 (TODO-096) — AI-Ready 초안의 관련법령 · 허용 이용 유형을 고른 이유. 제안 창에 보여 준다.
ALTER TABLE catalog_ai_generation_log ADD COLUMN IF NOT EXISTS reason TEXT;
COMMENT ON COLUMN catalog_ai_generation_log.reason IS '제안 근거 — AI-Ready 초안의 관련법령 · 허용 이용 유형을 고른 이유 (없으면 NULL)';

-- 수동 데이터셋 · 데이터 소스 매핑 (TODO-CAT-001, design/catalog-registration-design.md 4.2, 재실행 안전).
-- 수동 데이터셋(ARGUS 카탈로그의 수동 등록 데이터 소스 type='manual' 소속)이 실제로 어느 데이터 소스의 어느 테이블인지.
-- 매핑해도 데이터셋 소속 · URN 은 그대로이고, 수집은 매핑된 경로의 테이블을 건너뛴다.
CREATE TABLE IF NOT EXISTS catalog_dataset_source_maps (
    id SERIAL PRIMARY KEY,
    dataset_id INTEGER NOT NULL UNIQUE REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    datasource_id INTEGER NOT NULL REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    remote_path VARCHAR(500) NOT NULL,
    check_status VARCHAR(20),
    check_detail TEXT,
    checked_at TIMESTAMPTZ,
    created_by VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_dataset_source_map_path UNIQUE (datasource_id, remote_path)
);
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_source_maps_datasource_id ON catalog_dataset_source_maps (datasource_id);
COMMENT ON TABLE catalog_dataset_source_maps IS '수동 데이터셋 → 실제 데이터 소스 · 원천 경로 매핑 (수집은 매핑된 경로를 건너뜀)';
COMMENT ON COLUMN catalog_dataset_source_maps.id IS 'PK';
COMMENT ON COLUMN catalog_dataset_source_maps.dataset_id IS '수동 데이터셋 catalog_datasets(id) 참조 (데이터셋당 하나)';
COMMENT ON COLUMN catalog_dataset_source_maps.datasource_id IS '실제 데이터 소스 catalog_datasources(id) 참조';
COMMENT ON COLUMN catalog_dataset_source_maps.remote_path IS '원천 경로 (원본 탐색의 경로 — 수집 데이터셋 qualified_name 과 같거나 그 끝부분, 대소문자 보존) — 데이터 소스 안에서 유일(비교는 대소문자 무시)';
COMMENT ON COLUMN catalog_dataset_source_maps.check_status IS '마지막 원천 확인 결과 (MATCH/DIFF/NOT_FOUND/UNREACHABLE/UNSUPPORTED, NULL=확인 안 함)';
COMMENT ON COLUMN catalog_dataset_source_maps.check_detail IS '스키마 비교 상세 JSON (추가 · 누락 · 타입 다른 컬럼)';
COMMENT ON COLUMN catalog_dataset_source_maps.checked_at IS '마지막 원천 확인 시각';
COMMENT ON COLUMN catalog_dataset_source_maps.created_by IS '매핑한 사용자';
COMMENT ON COLUMN catalog_dataset_source_maps.created_at IS '생성 시각';
COMMENT ON COLUMN catalog_dataset_source_maps.updated_at IS '수정 시각';
-- 수집 실행의 건너뜀 수 — 수동 데이터셋에 원천 매핑된 테이블은 수집하지 않는다(TODO-CAT-001)
ALTER TABLE catalog_datasource_sync_runs ADD COLUMN IF NOT EXISTS skipped_count INTEGER NOT NULL DEFAULT 0;
COMMENT ON COLUMN catalog_datasource_sync_runs.skipped_count IS '수동 데이터셋에 원천 매핑돼 건너뛴 테이블 수';
-- 수집 실행 이력 · 설정 표시 보완(TODO-031) — "이번 한 번만" 실행 구분, 대상 조회 진행, 범위 · 예약 변경자 분리
ALTER TABLE catalog_datasource_sync_runs ADD COLUMN IF NOT EXISTS scope_override BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE catalog_datasource_sync_runs ADD COLUMN IF NOT EXISTS listing_done INTEGER;
ALTER TABLE catalog_datasource_sync_runs ADD COLUMN IF NOT EXISTS listing_total INTEGER;
COMMENT ON COLUMN catalog_datasource_sync_runs.scope_override IS '"이번 한 번만" — 저장 범위가 아닌 요청 범위로 돈 수동 실행';
COMMENT ON COLUMN catalog_datasource_sync_runs.listing_done IS '대상 조회(LISTING) 단계에서 조회를 마친 컨테이너 수';
COMMENT ON COLUMN catalog_datasource_sync_runs.listing_total IS '대상 조회(LISTING) 단계의 컨테이너 수 (모르면 NULL — 전체 범위)';
ALTER TABLE catalog_datasource_sync_settings ADD COLUMN IF NOT EXISTS scope_updated_by VARCHAR(200);
ALTER TABLE catalog_datasource_sync_settings ADD COLUMN IF NOT EXISTS scope_updated_at TIMESTAMPTZ;
ALTER TABLE catalog_datasource_sync_settings ADD COLUMN IF NOT EXISTS schedule_updated_by VARCHAR(200);
ALTER TABLE catalog_datasource_sync_settings ADD COLUMN IF NOT EXISTS schedule_updated_at TIMESTAMPTZ;
COMMENT ON COLUMN catalog_datasource_sync_settings.scope_updated_by IS '수집 범위를 마지막으로 바꾼 사용자';
COMMENT ON COLUMN catalog_datasource_sync_settings.scope_updated_at IS '수집 범위를 마지막으로 바꾼 시각';
COMMENT ON COLUMN catalog_datasource_sync_settings.schedule_updated_by IS '예약 수집을 마지막으로 바꾼 사용자';
COMMENT ON COLUMN catalog_datasource_sync_settings.schedule_updated_at IS '예약 수집을 마지막으로 바꾼 시각';

-- =========================================================================
-- 정보공유(사용자 포털) — 공지사항 · 활용 사례 · 자주 묻는 질문 (TODO-UI-004)
-- =========================================================================
CREATE TABLE IF NOT EXISTS argus_notice (
    id SERIAL PRIMARY KEY,
    category VARCHAR(20) NOT NULL DEFAULT 'NOTICE',
    title VARCHAR(300) NOT NULL,
    content TEXT NOT NULL,
    content_plain TEXT,
    pinned BOOLEAN NOT NULL DEFAULT FALSE,
    important BOOLEAN NOT NULL DEFAULT FALSE,
    department VARCHAR(200),
    status VARCHAR(20) NOT NULL DEFAULT 'PUBLISHED',
    maint_start TIMESTAMPTZ,
    maint_end TIMESTAMPTZ,
    view_count INT NOT NULL DEFAULT 0,
    notified_at TIMESTAMPTZ,
    published_at TIMESTAMPTZ,
    author VARCHAR(100) NOT NULL,
    author_name VARCHAR(200),
    updated_by VARCHAR(100),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_notice_list ON argus_notice (status, pinned, published_at);
COMMENT ON TABLE argus_notice IS '포털 공지사항 — 구분(NOTICE/INFO/NEW/API/MAINT), 상단 고정, 중요(전 사용자 알림), 점검 기간';
COMMENT ON COLUMN argus_notice.content IS '본문(정화한 HTML)';
COMMENT ON COLUMN argus_notice.content_plain IS '검색용 평문';
COMMENT ON COLUMN argus_notice.status IS 'DRAFT(초안) / PUBLISHED(게시)';
COMMENT ON COLUMN argus_notice.maint_start IS '점검 시작(MAINT 구분) — 기간 안이면 포털 상단 띠';
COMMENT ON COLUMN argus_notice.notified_at IS '중요 공지 알림을 보낸 시각(한 번만 보냄)';

CREATE TABLE IF NOT EXISTS argus_use_case (
    id SERIAL PRIMARY KEY,
    title VARCHAR(300) NOT NULL,
    summary VARCHAR(500),
    content TEXT,
    content_plain TEXT,
    case_type VARCHAR(20) NOT NULL DEFAULT 'SERVICE',
    category_id INT,
    team VARCHAR(200),
    link_url VARCHAR(1000),
    status VARCHAR(20) NOT NULL DEFAULT 'PUBLISHED',
    view_count INT NOT NULL DEFAULT 0,
    author VARCHAR(100) NOT NULL,
    author_name VARCHAR(200),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_use_case_list ON argus_use_case (status, created_at);
COMMENT ON TABLE argus_use_case IS '포털 활용 사례 — 유형(SERVICE/REPORT/MODEL/ETC), 업무 분야(분류), 팀, 서비스 주소';
COMMENT ON COLUMN argus_use_case.category_id IS '업무 분야 — catalog_categories.id (FK 없음, 지워지면 표시만 빠짐)';
COMMENT ON COLUMN argus_use_case.status IS 'PUBLISHED(게시) / HIDDEN(숨김)';

CREATE TABLE IF NOT EXISTS argus_use_case_asset (
    id SERIAL PRIMARY KEY,
    use_case_id INT NOT NULL REFERENCES argus_use_case(id) ON DELETE CASCADE,
    kind VARCHAR(20) NOT NULL,
    ref VARCHAR(300) NOT NULL,
    label VARCHAR(300),
    sort_order INT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_use_case_asset_use_case ON argus_use_case_asset (use_case_id);
CREATE INDEX IF NOT EXISTS ix_use_case_asset_ref ON argus_use_case_asset (kind, ref);
COMMENT ON TABLE argus_use_case_asset IS '활용 사례에 쓰인 데이터 — dataset(id) / api / mlflow / oci / agent / mcp(이름)';

CREATE TABLE IF NOT EXISTS argus_faq (
    id SERIAL PRIMARY KEY,
    category VARCHAR(100) NOT NULL,
    question VARCHAR(500) NOT NULL,
    answer TEXT NOT NULL,
    answer_plain TEXT,
    sort_order INT NOT NULL DEFAULT 0,
    published BOOLEAN NOT NULL DEFAULT TRUE,
    view_count INT NOT NULL DEFAULT 0,
    author VARCHAR(100) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
COMMENT ON TABLE argus_faq IS '포털 자주 묻는 질문 — 분야 · 질문 · 답(정화한 HTML)';

-- ---------------------------------------------------------------------------
-- 데이터 요청 지원센터 — 데이터 제공 요청(TODO-UI-007). 오류 신고는 catalog_comments 신고(TODO-096)를 쓴다.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS argus_data_request (
    id SERIAL PRIMARY KEY,
    req_code VARCHAR(32) UNIQUE,
    req_type VARCHAR(20) NOT NULL,
    title VARCHAR(300) NOT NULL,
    content TEXT NOT NULL,
    content_plain TEXT,
    purpose VARCHAR(20) NOT NULL,
    owner_dept VARCHAR(200),
    period_from DATE,
    period_to DATE,
    status VARCHAR(16) NOT NULL DEFAULT 'SUBMITTED',
    requester VARCHAR(100) NOT NULL,
    requester_name VARCHAR(200),
    requester_dept VARCHAR(200),
    assignee VARCHAR(100),
    result_dataset_id INT,
    closed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_data_request_requester ON argus_data_request (requester, created_at);
CREATE INDEX IF NOT EXISTS ix_data_request_status ON argus_data_request (status);
COMMENT ON TABLE argus_data_request IS '데이터 제공 요청 — 카탈로그에 없는 데이터의 등록 · 제공 요청';
COMMENT ON COLUMN argus_data_request.req_type IS 'NEW(신규 등록) · ADD_FIELDS(항목 추가) · REFRESH(갱신 주기 변경)';
COMMENT ON COLUMN argus_data_request.status IS 'SUBMITTED · IN_REVIEW · IN_PROGRESS · DONE · REJECTED · CANCELLED';
COMMENT ON COLUMN argus_data_request.assignee IS '처리 담당 username(없으면 요청 관리자)';

CREATE TABLE IF NOT EXISTS argus_data_request_event (
    id SERIAL PRIMARY KEY,
    request_id INT NOT NULL REFERENCES argus_data_request(id) ON DELETE CASCADE,
    kind VARCHAR(16) NOT NULL,
    actor VARCHAR(100) NOT NULL,
    actor_name VARCHAR(200),
    from_status VARCHAR(16),
    to_status VARCHAR(16),
    body TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_data_request_event_req ON argus_data_request_event (request_id, id);
COMMENT ON TABLE argus_data_request_event IS '데이터 제공 요청 처리 기록 — SUBMIT · COMMENT · STATUS · ASSIGN · REOPEN · CANCEL';

-- ---------------------------------------------------------------------------
-- 마이페이지 — 관심 데이터(TODO-UI-008)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS argus_user_favorite (
    id SERIAL PRIMARY KEY,
    username VARCHAR(200) NOT NULL,
    target_type VARCHAR(20) NOT NULL,
    target_key VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_user_favorite UNIQUE (username, target_type, target_key)
);
CREATE INDEX IF NOT EXISTS ix_argus_user_favorite_username ON argus_user_favorite (username);
COMMENT ON TABLE argus_user_favorite IS '관심 데이터 — 사용자가 마이페이지에 담은 자산(대상이 지워지면 읽을 때 함께 지움)';
COMMENT ON COLUMN argus_user_favorite.target_type IS 'dataset · api · model · agent';
COMMENT ON COLUMN argus_user_favorite.target_key IS '데이터셋은 id, 나머지는 이름';
