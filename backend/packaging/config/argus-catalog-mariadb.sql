-- Argus Catalog Server - MariaDB DDL
-- Auto-generated from database schema

-- ---------------------------------------------------------------------------
-- Datasource Registry
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasources (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(100) NOT NULL COMMENT '데이터 소스 표시 이름',
    logo_url VARCHAR(500) COMMENT '데이터 소스 로고 이미지 URL',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    datasource_id VARCHAR(36) NOT NULL UNIQUE COMMENT '데이터 소스 외부 식별자 ({type}-{ms타임스탬프hex}{랜덤hex} 형식, 고유)',
    type VARCHAR(100) NOT NULL COMMENT '데이터 소스 플랫폼 유형 (예: hive/trino/postgres)',
    origin VARCHAR(20) NOT NULL DEFAULT 'DEV' COMMENT '환경 구분 (DEV/STAGING/PROD), 수정 가능 — 변경 시 소속 데이터셋 origin 에 전파'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Datasource Configuration
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasource_configurations (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    datasource_id INT NOT NULL UNIQUE COMMENT '데이터소스 (catalog_datasources(id) 참조, UNIQUE·ON DELETE CASCADE)' REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    config_json TEXT NOT NULL COMMENT '접속·인증·옵션 설정 JSON (JDBC URL, 자격 증명 등)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Dataset
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasets (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    urn VARCHAR(500) NOT NULL UNIQUE COMMENT '데이터셋 URN urn:argus:dataset:{카탈로그 키}:{경로} (unique, design/urn-design.md)',
    name VARCHAR(255) NOT NULL COMMENT '데이터셋 물리명',
    datasource_id INT NOT NULL COMMENT '소속 데이터 소스 (catalog_datasources(id) 참조)' REFERENCES catalog_datasources(id),
    summary VARCHAR(200) COMMENT '한 줄 요약 (목록·검색·대시보드 카드 노출용, 최대 200자)',
    description TEXT COMMENT '데이터셋 상세 설명 (리치 텍스트 / 마크다운 본문)',
    origin VARCHAR(50) NOT NULL COMMENT '환경 구분 (DEV/STAGING/PROD)',
    qualified_name VARCHAR(500) COMMENT '경로 — 플랫폼별 고정 깊이, 인코딩하지 않음 (예: db.schema.table)',
    status VARCHAR(20) NOT NULL COMMENT '데이터셋 상태 (active/inactive 등)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    table_type VARCHAR(100) COMMENT '테이블 유형 (TABLE/VIEW/TOPIC/FILE 등)',
    storage_format VARCHAR(100) COMMENT '저장 포맷 (PARQUET/ORC/CSV 등)',
    datasource_properties TEXT COMMENT '데이터 소스별 부가 메타데이터 (JSON)',
    ddl TEXT COMMENT 'CREATE TABLE DDL 원문 (sync 어댑터가 채움)',
    is_synced VARCHAR(5) DEFAULT 'false' COMMENT '메타데이터 동기화 여부 ("true"/"false")'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Dataset Properties
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_dataset_properties (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '소속 데이터셋 (catalog_datasets(id) 참조, 삭제 시 CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    property_key VARCHAR(100) NOT NULL COMMENT '속성 키 (dataset_id와 함께 유일)',
    property_value TEXT NOT NULL COMMENT '속성 값 (문자열)',
    UNIQUE (dataset_id, property_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Dataset Schema
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_dataset_schemas (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '소속 데이터셋 (catalog_datasets(id) 참조, 삭제 시 CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    field_path VARCHAR(500) NOT NULL COMMENT '필드(컬럼) 경로/이름',
    field_type VARCHAR(100) NOT NULL COMMENT '논리 데이터 타입',
    native_type VARCHAR(100) COMMENT '데이터 소스 원본 타입',
    description TEXT COMMENT '필드 설명',
    nullable VARCHAR(5) COMMENT 'NULL 허용 여부 ("true"/"false")',
    ordinal INT NOT NULL COMMENT '필드 정렬 순서(0-base)',
    is_primary_key VARCHAR(5) DEFAULT 'false' COMMENT '기본키 여부 ("true"/"false")',
    is_indexed VARCHAR(5) DEFAULT 'false' COMMENT '인덱스 여부 ("true"/"false")',
    is_unique VARCHAR(5) DEFAULT 'false' COMMENT '유니크 제약 여부 ("true"/"false")',
    is_partition_key VARCHAR(5) DEFAULT 'false' COMMENT '파티션 키 여부 ("true"/"false")',
    is_distribution_key VARCHAR(5) DEFAULT 'false' COMMENT '분산 키 여부 ("true"/"false")'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Schema Snapshots (change history)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_schema_snapshots (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '대상 데이터셋 (catalog_datasets(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '스냅샷 생성(동기화) 시각',
    schema_json TEXT NOT NULL COMMENT '전체 스키마 본문 (JSON 배열)',
    field_count INT COMMENT '스냅샷의 컬럼/필드 개수',
    change_summary VARCHAR(500) COMMENT '변경 요약 (예: "Added 2, Modified 1, Dropped 1")',
    changes_json TEXT COMMENT '개별 변경 내역 (JSON 배열, ADD/MODIFY/DROP)'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Confluent 호환 스키마 레지스트리 — 데이터셋 Avro 본문 지문마다 한 행(id = 스키마 id). 행은 고치거나 지우지 않는다.
CREATE TABLE IF NOT EXISTS argus_schema_registry_version (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'Confluent 스키마 id',
    dataset_id INT NOT NULL COMMENT '대상 데이터셋 (catalog_datasets(id) 참조, ON DELETE CASCADE)',
    version INT NOT NULL COMMENT 'subject(데이터셋) 안의 버전 번호 (1부터)',
    fingerprint VARCHAR(64) NOT NULL COMMENT 'Avro 본문(키 정렬 JSON) SHA-256',
    schema_text LONGTEXT NOT NULL COMMENT 'Avro 스키마 (압축 JSON 문자열)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '등록 시각',
    CONSTRAINT uq_schema_registry_version UNIQUE (dataset_id, version),
    CONSTRAINT uq_schema_registry_fingerprint UNIQUE (dataset_id, fingerprint),
    CONSTRAINT fk_schema_registry_dataset FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Tags
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_tags (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(100) NOT NULL UNIQUE COMMENT '태그 이름 (고유)',
    description TEXT COMMENT '태그 설명',
    color VARCHAR(7) COMMENT '표시 색상 (HEX, 예: #3b82f6)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Dataset-Tag Mapping
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_dataset_tags (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '데이터셋 ID (catalog_datasets(id) 참조, 삭제 시 CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    tag_id INT NOT NULL COMMENT '태그 ID (catalog_tags(id) 참조, 삭제 시 CASCADE)' REFERENCES catalog_tags(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Glossary Terms
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_glossary_terms (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(200) NOT NULL COMMENT '용어명 (유형(term_type)별 고유)',
    description TEXT COMMENT '용어 설명',
    parent_id INT COMMENT '상위 용어 ID (catalog_glossary_terms(id) 자기참조, 계층 구조)' REFERENCES catalog_glossary_terms(id),
    term_type VARCHAR(20) NOT NULL DEFAULT 'TERM' COMMENT '항목 유형 (CATEGORY/TERM)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    -- 이름은 유형별로 유일: 분류 '고객' 과 용어 '고객' 은 공존 가능
    CONSTRAINT uq_glossary_terms_type_name UNIQUE (term_type, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Dataset-Glossary Mapping
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_dataset_glossary_terms (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '데이터셋 ID (catalog_datasets(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    term_id INT NOT NULL COMMENT '용어집 용어 ID (catalog_glossary_terms(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_glossary_terms(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Ownership
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_owners (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '대상 데이터셋 (catalog_datasets(id) 참조)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    owner_name VARCHAR(200) NOT NULL COMMENT '소유자 이름(사람 또는 팀)',
    owner_type VARCHAR(50) NOT NULL COMMENT '소유자 유형 (TECHNICAL_OWNER/BUSINESS_OWNER 등)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Datasource Metadata - Data Types
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasource_data_types (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    datasource_id INT NOT NULL COMMENT '소속 데이터 소스 (catalog_datasources(id) 참조, CASCADE)' REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    type_name VARCHAR(100) NOT NULL COMMENT '데이터 타입 이름 (예: VARCHAR, BIGINT, TIMESTAMP)',
    type_category VARCHAR(50) NOT NULL COMMENT '타입 분류 (예: STRING/NUMERIC/DATETIME/BINARY)',
    description VARCHAR(500) COMMENT '타입 설명',
    ordinal INT NOT NULL COMMENT '표시 정렬 순서',
    UNIQUE (datasource_id, type_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Datasource Metadata - Table Types
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasource_table_types (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    datasource_id INT NOT NULL COMMENT '소속 데이터소스 (catalog_datasources(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    type_name VARCHAR(100) NOT NULL COMMENT '테이블 타입 코드 (TABLE/VIEW/MATERIALIZED_VIEW 등)',
    display_name VARCHAR(200) NOT NULL COMMENT 'UI 표시용 타입 이름',
    description VARCHAR(500) COMMENT '타입 설명',
    is_default VARCHAR(5) COMMENT '기본 선택 타입 여부 (문자열 ''true''/''false'')',
    ordinal INT NOT NULL COMMENT 'UI 정렬 순서 (오름차순)',
    UNIQUE (datasource_id, type_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Datasource Metadata - Storage Formats
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasource_storage_formats (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    datasource_id INT NOT NULL COMMENT '소속 데이터소스 (catalog_datasources(id) 참조, CASCADE 삭제)' REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    format_name VARCHAR(100) NOT NULL COMMENT '포맷 식별 코드 (예: PARQUET/ORC/CSV)',
    display_name VARCHAR(200) NOT NULL COMMENT '화면 표시용 포맷 이름',
    description VARCHAR(500) COMMENT '포맷 설명',
    is_default VARCHAR(5) COMMENT '기본 포맷 여부 (true/false 문자열)',
    ordinal INT NOT NULL COMMENT '표시 정렬 순서',
    UNIQUE (datasource_id, format_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Datasource Metadata - Features
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_datasource_features (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    datasource_id INT NOT NULL COMMENT '소속 데이터소스 (catalog_datasources(id) 참조, CASCADE 삭제)' REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    feature_key VARCHAR(100) NOT NULL COMMENT '파라미터 식별 키 (datasource_id와 함께 유니크)',
    display_name VARCHAR(200) NOT NULL COMMENT '화면 표시용 이름',
    description VARCHAR(500) COMMENT '파라미터 설명',
    value_type VARCHAR(50) NOT NULL COMMENT '값 자료형 (string/int/bool 등)',
    is_required VARCHAR(5) COMMENT '필수 입력 여부 (문자열 true/false)',
    ordinal INT NOT NULL COMMENT '표시 정렬 순서',
    UNIQUE (datasource_id, feature_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Role Management
--   argus_users 가 role_id FK 로 참조하므로 반드시 먼저 생성해야 한다.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_roles (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK (auto-increment)',
    name VARCHAR(50) NOT NULL COMMENT '화면 표시용 역할 이름 (예: Admin, Superuser, User)',
    description VARCHAR(255) COMMENT '역할 설명 (선택)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    role_id VARCHAR(50) NOT NULL COMMENT '역할 식별자, Keycloak realm role 이름과 1:1 매칭 (예: argus-admin), UNIQUE'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- User Management
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_users (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    username VARCHAR(100) NOT NULL UNIQUE COMMENT '로그인 식별자 (UNIQUE)',
    email VARCHAR(255) NOT NULL UNIQUE COMMENT '이메일 주소 (UNIQUE)',
    first_name VARCHAR(100) NOT NULL COMMENT '이름',
    last_name VARCHAR(100) NOT NULL COMMENT '성',
    phone_number VARCHAR(30) COMMENT '연락처 전화번호 (선택)',
    password_hash VARCHAR(255) NOT NULL COMMENT '비밀번호 SHA-256 해시 (평문 저장 금지)',
    status VARCHAR(20) NOT NULL COMMENT '계정 상태 (active/inactive)',
    must_change_password TINYINT(1) NOT NULL DEFAULT 0 COMMENT '최초 로그인 시 비밀번호 강제 변경(LDAP 동기화 등 임시 비번 계정)',
    role_id INT NOT NULL COMMENT '역할 참조, argus_roles(id) 참조' REFERENCES argus_roles(id),
    last_login_at TIMESTAMP NULL DEFAULT NULL COMMENT '마지막 로그인 성공 시각 (로컬·Keycloak 공통)',
    failed_login_count INT NOT NULL DEFAULT 0 COMMENT '로컬 로그인 연속 실패 횟수 (성공·잠금 시 0)',
    locked_until TIMESTAMP NULL DEFAULT NULL COMMENT '로그인 잠금 해제 시각 (연속 실패 시 설정, 관리자 잠금 해제·비밀번호 재설정으로 해제)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 기존 배포(컬럼이 없던 DB)도 멱등하게 수렴시키기 위한 컬럼 추가(이미 있으면 무시)
ALTER TABLE argus_users ADD COLUMN IF NOT EXISTS must_change_password TINYINT(1) NOT NULL DEFAULT 0
    COMMENT '최초 로그인 시 비밀번호 강제 변경(LDAP 동기화 등 임시 비번 계정)';
-- 기존 배포(컬럼이 없던 DB)도 수렴시키는 로그인 기록 · 잠금 컬럼 (DEF-AUTH-004)
ALTER TABLE argus_users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP NULL DEFAULT NULL COMMENT '마지막 로그인 성공 시각 (로컬·Keycloak 공통)';
ALTER TABLE argus_users ADD COLUMN IF NOT EXISTS failed_login_count INT NOT NULL DEFAULT 0 COMMENT '로컬 로그인 연속 실패 횟수 (성공·잠금 시 0)';
ALTER TABLE argus_users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMP NULL DEFAULT NULL COMMENT '로그인 잠금 해제 시각 (연속 실패 시 설정, 관리자 잠금 해제·비밀번호 재설정으로 해제)';


-- ---------------------------------------------------------------------------
-- User Preferences (per-user UI preferences keyed by token sub)
--   로컬 인증: sub = str(argus_users.id)
--   Keycloak 인증: sub = Keycloak user UUID
-- 두 인증 모드에서 동일한 키로 동작하도록 별도 테이블로 분리
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_user_preferences (
    sub VARCHAR(100) PRIMARY KEY COMMENT 'PK, 사용자 식별자 (로컬=argus_users.id 문자열, Keycloak=user UUID)',
    avatar_preset_id VARCHAR(50) COMMENT '선택한 아바타 preset 식별자',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 관리 감사 로그 — 사용자 관리·설정(API 키 포함)·권한 관리 변경 기록 (DEF-075: 예전 MariaDB DDL 에 빠져 있었음)
CREATE TABLE IF NOT EXISTS argus_admin_audit_log (
    id BIGINT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '기록 시각',
    actor VARCHAR(100) COMMENT '작업자 (사용자 아이디 또는 apikey#<id>)',
    category VARCHAR(30) NOT NULL COMMENT 'users / settings / permissions',
    action VARCHAR(60) NOT NULL COMMENT '작업 (예: user.create, settings.llm, apikey.create)',
    target VARCHAR(200) COMMENT '대상',
    summary VARCHAR(500) COMMENT '요약',
    detail TEXT COMMENT '변경 내용 JSON (비밀값은 값 없이 "변경됨")',
    client_ip VARCHAR(64) COMMENT '요청자 IP',
    INDEX idx_admin_audit_created (created_at),
    INDEX idx_admin_audit_category (category, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- API 키 — 백엔드를 부르는 프로그램(수집·AI·품질·SDK·NiFi 등)의 장기 자격 (TODO-056). 평문은 저장하지 않고 SHA-256 해시만.
-- 폐기한 키는 지우지 않고 status='revoked' 로 남긴다.
CREATE TABLE IF NOT EXISTS argus_api_key (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK (작업자 표기 apikey#<id>)',
    name VARCHAR(100) NOT NULL COMMENT '키 이름(어느 프로그램이 쓰는지)',
    description VARCHAR(500) COMMENT '설명',
    key_prefix VARCHAR(20) NOT NULL COMMENT '표시용 앞부분(복원 불가)',
    key_hash VARCHAR(64) NOT NULL UNIQUE COMMENT '평문 키 SHA-256',
    role_id VARCHAR(50) NOT NULL COMMENT '역할 식별자 (argus-admin/argus-superuser/argus-user)',
    scopes VARCHAR(200) NOT NULL COMMENT '허용 범위(쉼표 구분: catalog:read, catalog:write, external:read, schema-registry:read)',
    status VARCHAR(20) NOT NULL DEFAULT 'active' COMMENT 'active / disabled / revoked',
    expires_at TIMESTAMP NULL COMMENT '만료 시각 (NULL 이면 무기한)',
    last_used_at TIMESTAMP NULL COMMENT '마지막 사용 시각(몇 분 간격으로 기록)',
    last_used_ip VARCHAR(64) COMMENT '마지막 사용 IP',
    created_by VARCHAR(100) COMMENT '발급한 관리자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '발급 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    rotated_at TIMESTAMP NULL COMMENT '마지막 재발급 시각',
    revoked_at TIMESTAMP NULL COMMENT '폐기 시각',
    revoked_by VARCHAR(100) COMMENT '폐기한 관리자',
    INDEX idx_api_key_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;



-- ---------------------------------------------------------------------------
-- ML Model Registry - Registered Models
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_registered_models (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(255) NOT NULL UNIQUE COMMENT '3단 모델 이름 (catalog.schema.model, 전역 고유)',
    urn VARCHAR(500) NOT NULL UNIQUE COMMENT '모델 URN urn:argus:model:{name} (전역 고유)',
    datasource_id INT COMMENT '연결된 데이터소스 (catalog_datasources(id) 참조, 삭제 시 NULL)' REFERENCES catalog_datasources(id) ON DELETE SET NULL,
    description TEXT COMMENT '모델 설명',
    owner VARCHAR(200) COMMENT '모델 소유자',
    storage_location VARCHAR(1000) COMMENT '아티팩트 기본 저장 경로 (file:// 또는 s3://)',
    max_version_number INT NOT NULL COMMENT '생성된 최대 버전 번호 (버전마다 자동 증가)',
    status VARCHAR(20) NOT NULL COMMENT '모델 상태 (active/deleted, soft delete)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    created_by VARCHAR(200) COMMENT '생성자',
    updated_by VARCHAR(200) COMMENT '수정자',
    storage_type VARCHAR(20) NOT NULL DEFAULT 'local' COMMENT '저장소 유형 (local/s3)',
    bucket_name VARCHAR(255) COMMENT 'S3 버킷 이름 (storage_type=s3 일 때)'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
-- 누적 다운로드 수(비정규화, DEF-MDL-001) — 목록·상세·통계가 다운로드 로그를 GROUP BY 하지 않게 한다.
-- 처음 추가할 때 지금까지의 로그 수로 채운다 — 아래 catalog_model_download_log 생성 뒤의 UPDATE.
ALTER TABLE catalog_registered_models ADD COLUMN IF NOT EXISTS download_count BIGINT NOT NULL DEFAULT 0 COMMENT '누적 다운로드 수 (비정규화 집계, 다운로드 기록 때 +1)';


-- ---------------------------------------------------------------------------
-- ML Model Registry - Model Versions
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_model_versions (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    model_id INT NOT NULL COMMENT '등록 모델 (catalog_registered_models(id) 참조)',
    version INT NOT NULL COMMENT '모델별 자동 증가 버전 번호 (1,2,3...)',
    source VARCHAR(1000) COMMENT 'MLflow 아티팩트 소스 URI (예: models:/m-abc123)',
    run_id VARCHAR(255) COMMENT '이 버전을 생성한 MLflow run ID',
    run_link VARCHAR(1000) COMMENT 'MLflow run UI 링크 (선택)',
    description TEXT COMMENT '버전 설명',
    status VARCHAR(30) NOT NULL COMMENT '등록 상태 (PENDING_REGISTRATION/READY/FAILED_REGISTRATION)',
    status_message TEXT COMMENT '상태 사유 메시지 (예: 등록 중 모델 삭제)',
    storage_location VARCHAR(1000) COMMENT '버전별 아티팩트 저장 경로 (file:///.../{name}/versions/{ver}/)',
    artifact_count INT COMMENT 'finalize 시점 집계한 아티팩트 파일 수',
    artifact_size INT COMMENT 'finalize 시점 집계한 아티팩트 총 크기(byte)',
    finished_at TIMESTAMP COMMENT 'finalize 호출 시각 (NULL=미완료)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    stage VARCHAR(20) DEFAULT 'NONE' COMMENT '배포 스테이지 (NONE/STAGING/PRODUCTION/ARCHIVED)',
    stage_changed_at TIMESTAMP NULL COMMENT '스테이지 변경 시각',
    stage_changed_by VARCHAR(200) COMMENT '스테이지 변경자',
    created_by VARCHAR(200) COMMENT '생성자',
    updated_by VARCHAR(200) COMMENT '수정자',
    UNIQUE (model_id, version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- ML Model Registry - Model Metadata
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_models (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    model_version_id INT NOT NULL COMMENT 'catalog_model_versions(id) 참조 (ON DELETE CASCADE)',
    model_name VARCHAR(255) NOT NULL COMMENT '모델 이름 (version과 UNIQUE)',
    version INT NOT NULL COMMENT '모델 버전 번호 (model_name과 UNIQUE)',
    predict_fn VARCHAR(100) COMMENT 'MLmodel의 예측 함수명 (예: predict)',
    python_version VARCHAR(20) COMMENT '모델 학습 환경 Python 버전',
    serialization_format VARCHAR(50) COMMENT '모델 직렬화 포맷 (예: cloudpickle)',
    sklearn_version VARCHAR(20) COMMENT 'scikit-learn 버전',
    mlflow_version VARCHAR(20) COMMENT 'MLflow 버전',
    mlflow_model_id VARCHAR(100) COMMENT 'MLflow 모델 식별자',
    flavor VARCHAR(50) COMMENT '대표 MLflow flavor (python_function 제외 첫 flavor — sklearn/pytorch/xgboost 등)',
    flavor_version VARCHAR(50) COMMENT '대표 flavor 라이브러리 버전',
    model_size_bytes BIGINT COMMENT '모델 아티팩트 크기(byte)',
    utc_time_created VARCHAR(50) COMMENT 'MLmodel 생성 시각 (UTC 원본 문자열)',
    time_created TIMESTAMP COMMENT '생성 시각 (서버 로컬 타임존 변환값)',
    requirements TEXT COMMENT 'requirements.txt 원본 내용',
    conda TEXT COMMENT 'conda.yaml 원본 내용',
    python_env TEXT COMMENT 'python_env.yaml 원본 내용',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '레코드 생성 시각',
    manifest TEXT COMMENT 'OCI 매니페스트 원본 내용',
    config TEXT COMMENT 'OCI config 원본 내용',
    content_digest VARCHAR(100) COMMENT 'OCI 콘텐츠 다이제스트 해시',
    source_type VARCHAR(50) COMMENT '모델 출처 (mlflow/huggingface/local/oras)',
    UNIQUE (model_name, version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Model Download Log
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_model_download_log (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    model_name VARCHAR(255) NOT NULL COMMENT '대상 모델 이름',
    version INT NOT NULL COMMENT '모델 버전 번호',
    download_type VARCHAR(20) NOT NULL COMMENT '다운로드 유형 (load=MLflow, pull=SDK, download=단일 파일)',
    client_ip VARCHAR(45) COMMENT '요청 클라이언트 IP (IPv4/IPv6)',
    user_agent VARCHAR(500) COMMENT '요청 User-Agent 문자열',
    downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '다운로드 발생 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


CREATE INDEX IF NOT EXISTS ix_catalog_model_download_log_downloaded_at ON catalog_model_download_log (downloaded_at);
CREATE INDEX IF NOT EXISTS ix_catalog_model_download_log_model_name ON catalog_model_download_log (model_name);
-- catalog_registered_models.download_count 처음 채우기(DEF-MDL-001) — 지금까지의 로그 수.
-- 이미 센 모델(download_count > 0)은 건드리지 않아 다시 실행해도 안전하다.
UPDATE catalog_registered_models r
  JOIN (SELECT model_name, count(*) AS cnt FROM catalog_model_download_log GROUP BY model_name) d
    ON d.model_name = r.name
   SET r.download_count = d.cnt
 WHERE r.download_count = 0;

-- ---------------------------------------------------------------------------
-- OCI Model Hub - Models
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_oci_models (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(255) NOT NULL UNIQUE COMMENT '모델 고유 이름 (UNIQUE, 식별자)',
    display_name VARCHAR(255) COMMENT '화면 표시용 모델 이름',
    description TEXT COMMENT '모델 요약 설명',
    readme TEXT COMMENT '모델 상세 문서 (Markdown README)',
    task VARCHAR(50) COMMENT '수행 작업 유형 (예: classification/nlp 등 task 코드)',
    framework VARCHAR(50) COMMENT '사용 프레임워크 (예: pytorch/tensorflow)',
    language VARCHAR(50) COMMENT '지원 언어 코드 (예: ko/en)',
    license VARCHAR(100) COMMENT '라이선스 식별자 (예: Apache-2.0)',
    source_type VARCHAR(50) COMMENT '모델 출처 유형 (예: huggingface/upload 등)',
    source_id VARCHAR(500) COMMENT '출처 식별자 (원본 모델 ID/경로)',
    source_revision VARCHAR(100) COMMENT '출처 리비전 (커밋/브랜치/태그)',
    bucket VARCHAR(255) COMMENT '아티팩트 저장 OCI 버킷명',
    storage_prefix VARCHAR(500) COMMENT '버킷 내 저장 경로 prefix',
    owner VARCHAR(200) COMMENT '모델 소유자(담당자)',
    version_count INT NOT NULL COMMENT '등록된 버전 수 (비정규화 집계)',
    total_size BIGINT COMMENT '전체 아티팩트 크기(byte, 비정규화 집계)',
    download_count INT NOT NULL COMMENT '누적 다운로드 횟수 (비정규화 집계)',
    status VARCHAR(20) NOT NULL COMMENT '라이프사이클 상태 (draft/review/approved/production/deprecated/archived)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- OCI Model Hub - Versions
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_oci_model_versions (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    model_id INT NOT NULL COMMENT '소속 모델 (catalog_oci_models(id) 참조, CASCADE 삭제)' REFERENCES catalog_oci_models(id) ON DELETE CASCADE,
    version INT NOT NULL COMMENT '모델 버전 번호 (model_id별 UNIQUE)',
    manifest TEXT COMMENT 'OCI manifest.json 원문',
    content_digest VARCHAR(100) COMMENT '아티팩트 콘텐츠 다이제스트 (sha256 해시)',
    file_count INT COMMENT '버전에 포함된 파일 개수',
    total_size BIGINT COMMENT '아티팩트 전체 크기(byte)',
    metadata JSON COMMENT '추가 메타데이터 (JSONB)',
    status VARCHAR(20) NOT NULL COMMENT '버전 상태 (ready 등)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE (model_id, version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
-- 마지막 변경 시각 — 가져오는 동안 진행 표시(heartbeat)로 갱신, 멈춘 importing 만 정리(DEF-MDL-004)
ALTER TABLE catalog_oci_model_versions ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP COMMENT '마지막 변경 시각 (가져오는 동안 진행 표시로 주기 갱신)';


-- ---------------------------------------------------------------------------
-- OCI Model Hub - Tags
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_oci_model_tags (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    model_id INT NOT NULL COMMENT 'OCI 모델 ID (catalog_oci_models(id) 참조, CASCADE 삭제)' REFERENCES catalog_oci_models(id) ON DELETE CASCADE,
    tag_id INT NOT NULL COMMENT '태그 ID (catalog_tags(id) 참조, CASCADE 삭제)' REFERENCES catalog_tags(id) ON DELETE CASCADE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE (model_id, tag_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- OCI Model Hub - Lineage
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_oci_model_lineage (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    model_id INT NOT NULL COMMENT '대상 OCI 모델 (catalog_oci_models(id) 참조, CASCADE)' REFERENCES catalog_oci_models(id) ON DELETE CASCADE,
    source_type VARCHAR(20) NOT NULL COMMENT '연관 자원 유형 (dataset/model/huggingface 등)',
    source_id VARCHAR(255) NOT NULL COMMENT '연관 자원 식별자',
    source_name VARCHAR(255) COMMENT '연관 자원 표시명',
    relation_type VARCHAR(30) NOT NULL COMMENT '관계 유형 (trained_on/derived_from 등)',
    description TEXT COMMENT '관계 설명',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- OCI Model Hub - Download Log
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_oci_model_download_log (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    model_name VARCHAR(255) NOT NULL COMMENT '다운로드 대상 모델 이름',
    version INT NOT NULL COMMENT '다운로드 대상 모델 버전',
    download_type VARCHAR(20) NOT NULL COMMENT '다운로드 유형 (download/pull)',
    client_ip VARCHAR(45) COMMENT '요청 클라이언트 IP (IPv4/IPv6)',
    user_agent VARCHAR(500) COMMENT '요청 클라이언트 User-Agent',
    downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '다운로드 발생 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


CREATE INDEX IF NOT EXISTS ix_catalog_oci_model_download_log_downloaded_at ON catalog_oci_model_download_log (downloaded_at);
CREATE INDEX IF NOT EXISTS ix_catalog_oci_model_download_log_model_name ON catalog_oci_model_download_log (model_name);

-- ---------------------------------------------------------------------------
-- Comments
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_comments (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    entity_type VARCHAR(50) NOT NULL COMMENT '댓글 대상 엔티티 유형 (dataset/model/glossary 등)',
    entity_id VARCHAR(255) NOT NULL COMMENT '댓글 대상 엔티티 식별자 (FK 아님, 다형성 참조)',
    parent_id INT COMMENT '부모 댓글 (catalog_comments(id) 참조, NULL이면 최상위)' REFERENCES catalog_comments(id) ON DELETE CASCADE,
    root_id INT COMMENT '스레드 최상위 댓글 (catalog_comments(id) 참조)' REFERENCES catalog_comments(id) ON DELETE CASCADE,
    depth INT NOT NULL COMMENT '댓글 중첩 깊이 (0=최상위)',
    content TEXT NOT NULL COMMENT '댓글 본문 (서식 포함)',
    content_plain TEXT COMMENT '댓글 본문 평문 (검색·미리보기용)',
    author_name VARCHAR(100) NOT NULL COMMENT '작성자 표시 이름',
    author_email VARCHAR(255) COMMENT '작성자 이메일',
    author_avatar VARCHAR(500) COMMENT '작성자 아바타 이미지 URL',
    reply_count INT NOT NULL COMMENT '보이는 직접 답글 수 (삭제됐어도 보이는 답글이 있으면 포함, 비정규화 캐시값)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    is_deleted TINYINT(1) NOT NULL DEFAULT 0 COMMENT '소프트 삭제 여부',
    category VARCHAR(20) NOT NULL DEFAULT 'general' COMMENT '댓글 분류 (general/suggestion/feature/bug)'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


CREATE INDEX IF NOT EXISTS ix_catalog_comments_entity_id ON catalog_comments (entity_id);
CREATE INDEX IF NOT EXISTS ix_catalog_comments_entity_type ON catalog_comments (entity_type);

-- ---------------------------------------------------------------------------
-- Configuration
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_configuration (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    category VARCHAR(50) NOT NULL COMMENT '설정 분류 카테고리 (예: storage)',
    config_key VARCHAR(100) NOT NULL UNIQUE COMMENT '설정 키 (고유)',
    config_value VARCHAR(500) NOT NULL COMMENT '설정 값 (문자열)',
    description VARCHAR(255) COMMENT '설정 항목 설명',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Collector - Hive Query History
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_collector_hive_query_history (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    query_id VARCHAR(256) NOT NULL UNIQUE COMMENT 'Hive 쿼리 식별자 (unique)',
    short_username VARCHAR(128) COMMENT '실행 사용자 짧은 이름',
    username VARCHAR(256) COMMENT '실행 사용자 전체 이름',
    operation_name VARCHAR(64) COMMENT '작업 유형 (QUERY/DDL 등)',
    start_time BIGINT COMMENT '쿼리 시작 시각(epoch ms)',
    end_time BIGINT COMMENT '쿼리 종료 시각(epoch ms)',
    duration_ms BIGINT COMMENT '쿼리 수행 시간(ms)',
    query TEXT COMMENT '실행된 SQL 원문',
    status VARCHAR(16) NOT NULL COMMENT '실행 상태 (SUCCESS/FAILED 등)',
    error_msg TEXT COMMENT '실패 시 오류 메시지',
    datasource_id VARCHAR(100) COMMENT '수집 출처 데이터소스 식별자 (hook 의 platformId)',
    inputs_json TEXT COMMENT 'hook 권위 입력 테이블(JSON 배열). 배치 write-lineage 우선 사용',
    outputs_json TEXT COMMENT 'hook 권위 출력 테이블(JSON 배열)',
    output_columns_json TEXT COMMENT 'hook 출력 테이블별 컬럼 순서(JSON 객체). 컬럼 목록 없는 INSERT 의 위치 매핑',
    received_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수집 서버 수신 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- query_id 는 UNIQUE 제약이 인덱스를 겸하므로 별도 인덱스 불필요.
CREATE INDEX IF NOT EXISTS idx_hive_query_history_status ON argus_collector_hive_query_history (status);

-- 기존 설치 업그레이드용(재실행 안전): 수집기 ORM 이 쓰는 datasource_id 컬럼.
ALTER TABLE argus_collector_hive_query_history ADD COLUMN IF NOT EXISTS datasource_id VARCHAR(100) COMMENT '수집 출처 데이터소스 식별자 (hook 의 platformId)';
-- 기존 설치 업그레이드용(재실행 안전): hook 권위 입출력 테이블(배치 write-lineage 가 SELECT 함).
ALTER TABLE argus_collector_hive_query_history ADD COLUMN IF NOT EXISTS inputs_json TEXT COMMENT 'hook 권위 입력 테이블(JSON 배열). 배치 write-lineage 우선 사용';
ALTER TABLE argus_collector_hive_query_history ADD COLUMN IF NOT EXISTS outputs_json TEXT COMMENT 'hook 권위 출력 테이블(JSON 배열)';
ALTER TABLE argus_collector_hive_query_history ADD COLUMN IF NOT EXISTS output_columns_json TEXT COMMENT 'hook 출력 테이블별 컬럼 순서(JSON 객체). 컬럼 목록 없는 INSERT 의 위치 매핑';

-- ---------------------------------------------------------------------------
-- Collector - Impala Query History
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_collector_impala_query_history (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    query_id VARCHAR(256) NOT NULL UNIQUE COMMENT 'Impala 쿼리 고유 식별자 (unique)',
    query_type VARCHAR(32) COMMENT '쿼리 유형 (DML/DDL/QUERY/UNKNOWN)',
    query_state VARCHAR(32) COMMENT '쿼리 실행 상태 (FINISHED/EXCEPTION 등)',
    statement TEXT COMMENT '실행된 SQL 문',
    plan TEXT COMMENT '실행 계획 (Java Agent 가 줄 때)',
    database VARCHAR(256) COMMENT '쿼리 대상 데이터베이스명',
    username VARCHAR(256) COMMENT '실효 사용자 (delegate 지정 시 그 값, 아니면 접속 사용자)',
    connected_user VARCHAR(256) COMMENT '인증된 접속 사용자',
    delegate_user VARCHAR(256) COMMENT '위임/프록시 사용자',
    coordinator_host VARCHAR(512) COMMENT '쿼리를 조정한 coordinator 호스트',
    start_time TIMESTAMP COMMENT '쿼리 시작 시각',
    end_time TIMESTAMP COMMENT '쿼리 종료 시각',
    duration_ms BIGINT COMMENT '쿼리 실행 소요 시간(ms)',
    rows_produced BIGINT COMMENT '쿼리가 생성한 행 수',
    datasource_id VARCHAR(100) COMMENT '수집 출처 데이터소스 식별자',
    received_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수집 적재 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 기존 설치 업그레이드용(재실행 안전): 수집기 ORM 이 쓰는 Impala Agent 필드.
ALTER TABLE argus_collector_impala_query_history ADD COLUMN IF NOT EXISTS plan TEXT COMMENT '실행 계획 (Java Agent 가 줄 때)';
ALTER TABLE argus_collector_impala_query_history ADD COLUMN IF NOT EXISTS connected_user VARCHAR(256) COMMENT '인증된 접속 사용자';
ALTER TABLE argus_collector_impala_query_history ADD COLUMN IF NOT EXISTS delegate_user VARCHAR(256) COMMENT '위임/프록시 사용자';

-- CM 폴러 ↔ Java Agent 동일 쿼리 병합 조회(datasource + 시작시각 근접)용.
CREATE INDEX IF NOT EXISTS idx_impala_query_history_ds_start ON argus_collector_impala_query_history (datasource_id, start_time);


-- ---------------------------------------------------------------------------
-- Collector - Trino Query History
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_collector_trino_query_history (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    query_id VARCHAR(256) NOT NULL UNIQUE COMMENT 'Trino 쿼리 고유 ID (unique)',
    query_state VARCHAR(32) COMMENT '쿼리 종료 상태 (FINISHED/FAILED)',
    query_type VARCHAR(32) COMMENT '쿼리 유형 (SELECT/INSERT 등)',
    statement TEXT COMMENT '실행된 SQL 원문',
    plan TEXT COMMENT '쿼리 실행 계획(plan)',
    username VARCHAR(256) COMMENT '실효 사용자명',
    principal VARCHAR(256) COMMENT '인증 주체 (Kerberos/OAuth principal)',
    source VARCHAR(256) COMMENT '클라이언트 도구 (trino-cli 등)',
    catalog VARCHAR(256) COMMENT '대상 카탈로그명',
    schema VARCHAR(256) COMMENT '대상 스키마명',
    remote_client_address VARCHAR(256) COMMENT '클라이언트 원격 주소(IP)',
    create_time TIMESTAMP COMMENT '쿼리 생성 시각',
    execution_start_time TIMESTAMP COMMENT '실행 시작 시각',
    end_time TIMESTAMP COMMENT '실행 종료 시각',
    wall_time_ms BIGINT COMMENT '총 실행 경과 시간(ms)',
    cpu_time_ms BIGINT COMMENT 'CPU 사용 시간(ms)',
    physical_input_bytes BIGINT COMMENT '물리 입력 데이터 크기(bytes)',
    physical_input_rows BIGINT COMMENT '물리 입력 행 수',
    output_bytes BIGINT COMMENT '출력 데이터 크기(bytes)',
    output_rows BIGINT COMMENT '출력 행 수',
    peak_memory_bytes BIGINT COMMENT '최대 메모리 사용량(bytes)',
    error_code VARCHAR(128) COMMENT '오류 코드',
    error_message TEXT COMMENT '오류 메시지',
    inputs_json TEXT COMMENT '입력 테이블 목록 JSON ([{catalog,schema,table,columns}])',
    output_json TEXT COMMENT '출력 테이블 정보 JSON ({catalog,schema,table,columns})',
    datasource_id VARCHAR(100) COMMENT '수집 대상 데이터소스 식별자',
    received_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수집(수신) 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


CREATE INDEX IF NOT EXISTS idx_trino_query_history_datasource_id ON argus_collector_trino_query_history (datasource_id);
CREATE INDEX IF NOT EXISTS idx_trino_query_history_query_id ON argus_collector_trino_query_history (query_id);
CREATE INDEX IF NOT EXISTS idx_trino_query_history_username ON argus_collector_trino_query_history (username);

-- ---------------------------------------------------------------------------
-- Collector - StarRocks Query History
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_collector_starrocks_query_history (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    query_id VARCHAR(256) NOT NULL UNIQUE COMMENT 'StarRocks 쿼리 고유 ID (unique)',
    statement TEXT COMMENT '실행된 SQL 원문',
    digest VARCHAR(64) COMMENT '쿼리 지문(fingerprint) 해시',
    username VARCHAR(256) COMMENT '실제 적용된 유효 사용자명',
    authorized_user VARCHAR(256) COMMENT '인증된 사용자명',
    client_ip VARCHAR(64) COMMENT '클라이언트 IP',
    database VARCHAR(256) COMMENT '실행 대상 데이터베이스',
    catalog VARCHAR(256) COMMENT '실행 대상 카탈로그',
    state VARCHAR(16) COMMENT '쿼리 종료 상태 (EOF/ERR/OK)',
    error_code VARCHAR(512) COMMENT '오류 코드/메시지',
    query_time_ms BIGINT COMMENT '쿼리 실행 시간(ms)',
    scan_rows BIGINT COMMENT '스캔한 행 수',
    scan_bytes BIGINT COMMENT '스캔한 바이트 수',
    return_rows BIGINT COMMENT '반환한 행 수',
    cpu_cost_ns BIGINT COMMENT 'CPU 비용(ns)',
    mem_cost_bytes BIGINT COMMENT '메모리 비용(bytes)',
    pending_time_ms BIGINT COMMENT '대기 시간(ms)',
    is_query INT COMMENT '쿼리 여부 (1=query, 0=non-query)',
    fe_ip VARCHAR(128) COMMENT '처리한 FE 노드 IP',
    event_timestamp BIGINT COMMENT 'AuditEvent 발생 시각(epoch millis)',
    datasource_id VARCHAR(100) COMMENT '데이터소스 식별자',
    received_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수집 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


CREATE INDEX IF NOT EXISTS idx_starrocks_query_history_datasource_id ON argus_collector_starrocks_query_history (datasource_id);
CREATE INDEX IF NOT EXISTS idx_starrocks_query_history_query_id ON argus_collector_starrocks_query_history (query_id);
CREATE INDEX IF NOT EXISTS idx_starrocks_query_history_username ON argus_collector_starrocks_query_history (username);

-- ---------------------------------------------------------------------------
-- Lineage - Query Lineage (per-query source→target table mapping)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_query_lineage (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    query_hist_id INT COMMENT '원본 쿼리 이력 ID (argus_query_history(id) 참조)',
    datasource_id VARCHAR(100) NOT NULL DEFAULT '' COMMENT '쿼리를 실행한 엔진 데이터 소스 식별자(catalog_datasources.datasource_id, 모르면 빈 값)',
    source_catalog VARCHAR(128) NOT NULL DEFAULT '' COMMENT '소스 테이블의 엔진 쪽 카탈로그 이름(Trino hive 등, 모르면 빈 값)',
    source_table VARCHAR(512) NOT NULL COMMENT '소스 테이블 정규화 이름 (schema.table)',
    target_catalog VARCHAR(128) NOT NULL DEFAULT '' COMMENT '타깃 테이블의 엔진 쪽 카탈로그 이름(모르면 빈 값)',
    target_table VARCHAR(512) NOT NULL COMMENT '타깃 테이블 정규화 이름 (schema.table)',
    source_dataset_id INT COMMENT '소스 데이터셋 ID (catalog_datasets(id) 참조, 매칭 시)',
    target_dataset_id INT COMMENT '타깃 데이터셋 ID (catalog_datasets(id) 참조, 매칭 시)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    -- 멱등성: 엔진·카탈로그별 (source→target) 엣지 dedup. utf8mb4 키 길이 한계(3072B)로 테이블명은 prefix 인덱스.
    UNIQUE KEY uq_query_lineage_edge_v2 (datasource_id, source_catalog, target_catalog, source_table(200), target_table(200))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 기존 설치 업그레이드용(재실행 안전): 엔진·카탈로그 컬럼을 더하고 유일 키를 엔진·카탈로그 포함으로 바꾼다.
ALTER TABLE argus_query_lineage ADD COLUMN IF NOT EXISTS datasource_id VARCHAR(100) NOT NULL DEFAULT '' COMMENT '쿼리를 실행한 엔진 데이터 소스 식별자(catalog_datasources.datasource_id, 모르면 빈 값)' AFTER query_hist_id;
ALTER TABLE argus_query_lineage ADD COLUMN IF NOT EXISTS source_catalog VARCHAR(128) NOT NULL DEFAULT '' COMMENT '소스 테이블의 엔진 쪽 카탈로그 이름(Trino hive 등, 모르면 빈 값)' AFTER datasource_id;
ALTER TABLE argus_query_lineage ADD COLUMN IF NOT EXISTS target_catalog VARCHAR(128) NOT NULL DEFAULT '' COMMENT '타깃 테이블의 엔진 쪽 카탈로그 이름(모르면 빈 값)' AFTER source_table;
ALTER TABLE argus_query_lineage DROP INDEX IF EXISTS uq_query_lineage_edge;
CREATE UNIQUE INDEX IF NOT EXISTS uq_query_lineage_edge_v2 ON argus_query_lineage (datasource_id, source_catalog, target_catalog, source_table(200), target_table(200));


-- ---------------------------------------------------------------------------
-- Lineage - Column Lineage (per-query source→target column mapping)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_column_lineage (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    query_lineage_id INT NOT NULL COMMENT '소속 쿼리 리니지 ID (argus_query_lineage(id) 참조)',
    source_column VARCHAR(256) NOT NULL COMMENT '원본(source) 컬럼명',
    target_column VARCHAR(256) NOT NULL COMMENT '대상(target) 컬럼명',
    transform_type VARCHAR(64) NOT NULL DEFAULT 'DIRECT' COMMENT '변환 유형 (기본 DIRECT)',
    -- 멱등성: 동일 query_lineage 내 (source_col→target_col) 매핑 dedup
    UNIQUE KEY uq_column_lineage_edge (query_lineage_id, source_column, target_column)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Lineage - Data Pipeline (ETL/CDC/file-export pipeline registry)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_data_pipeline (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    pipeline_name VARCHAR(255) NOT NULL UNIQUE COMMENT '파이프라인 고유 이름 (unique)',
    description TEXT COMMENT '파이프라인 설명',
    pipeline_type VARCHAR(64) NOT NULL COMMENT '파이프라인 유형 (ETL/FILE_EXPORT/CDC/REPLICATION/API/MANUAL)',
    schedule VARCHAR(100) COMMENT '실행 주기 (cron 표현식, 예: "0 2 * * *")',
    owner VARCHAR(200) COMMENT '파이프라인 담당자',
    status VARCHAR(20) NOT NULL COMMENT '파이프라인 상태 (ACTIVE/INACTIVE/DEPRECATED)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ---------------------------------------------------------------------------
-- Lineage - Dataset Lineage (aggregated dataset-to-dataset relationships)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_dataset_lineage (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    source_dataset_id INT NOT NULL COMMENT '원본(데이터 제공) 데이터셋, catalog_datasets(id) 참조' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    target_dataset_id INT NOT NULL COMMENT '대상(데이터 수신) 데이터셋, catalog_datasets(id) 참조' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    relation_type VARCHAR(32) NOT NULL COMMENT '관계 유형 (ETL/FILE_EXPORT/CDC/REPLICATION/DERIVED/READ_WRITE)',
    lineage_source VARCHAR(32) NOT NULL COMMENT '리니지 출처 (QUERY_AGGREGATED/PIPELINE/MANUAL)',
    pipeline_id INT COMMENT '파이프라인 참조 (PIPELINE 출처일 때), argus_data_pipeline(id) 참조' REFERENCES argus_data_pipeline(id) ON DELETE SET NULL,
    description TEXT COMMENT '리니지 관계 설명',
    created_by VARCHAR(200) COMMENT '등록한 사용자',
    query_count INT NOT NULL COMMENT '이 관계를 확인한 쿼리 수 (자동 수집 시)',
    last_query_id VARCHAR(256) COMMENT '마지막으로 확인된 쿼리 ID',
    last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '마지막 확인 시각',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE (source_dataset_id, target_dataset_id, relation_type, lineage_source)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


CREATE INDEX IF NOT EXISTS idx_dataset_lineage_pipeline ON argus_dataset_lineage (pipeline_id);
CREATE INDEX IF NOT EXISTS idx_dataset_lineage_source ON argus_dataset_lineage (source_dataset_id);
CREATE INDEX IF NOT EXISTS idx_dataset_lineage_target ON argus_dataset_lineage (target_dataset_id);

-- ---------------------------------------------------------------------------
-- Lineage - Dataset Column Mapping (cross-datasource column-level lineage)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_dataset_column_mapping (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_lineage_id INT NOT NULL COMMENT '소속 리니지 (argus_dataset_lineage(id) 참조, CASCADE)' REFERENCES argus_dataset_lineage(id) ON DELETE CASCADE,
    source_column VARCHAR(256) NOT NULL COMMENT '원본 컬럼명',
    target_column VARCHAR(256) NOT NULL COMMENT '대상 컬럼명',
    transform_type VARCHAR(64) NOT NULL COMMENT '변환 유형 (DIRECT/CAST/EXPRESSION/DERIVED)',
    transform_expr VARCHAR(500) COMMENT '변환 수식 (CAST/EXPRESSION 시, 예: CAST(emp_id AS BIGINT))',
    UNIQUE (dataset_lineage_id, source_column, target_column)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


CREATE INDEX IF NOT EXISTS idx_dataset_column_mapping_lineage ON argus_dataset_column_mapping (dataset_lineage_id);

-- ---------------------------------------------------------------------------
-- Relationship - Column Relationship (사용 기반 컬럼 관계, 쿼리 JOIN 키 빈도)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_column_relationship (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_a_id INT NOT NULL COMMENT '무방향 한쪽 데이터셋(정규화 시 작은 쪽), catalog_datasets(id) 참조' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    field_a VARCHAR(500) NOT NULL COMMENT 'dataset_a 의 컬럼(field_path)',
    dataset_b_id INT NOT NULL COMMENT '무방향 다른 쪽 데이터셋, catalog_datasets(id) 참조' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    field_b VARCHAR(500) NOT NULL COMMENT 'dataset_b 의 컬럼(field_path)',
    relation_type VARCHAR(32) NOT NULL DEFAULT 'JOIN_KEY' COMMENT '관계 유형: JOIN_KEY (확장: FILTER_EQ, CO_GROUP)',
    join_count INT NOT NULL DEFAULT 0 COMMENT 'confidence — 이 관계가 등장한 쿼리 수(명시+암묵)',
    explicit_count INT NOT NULL DEFAULT 0 COMMENT '명시적 JOIN ... ON 으로 관측된 횟수',
    implicit_count INT NOT NULL DEFAULT 0 COMMENT '암묵 조인(WHERE 등치)으로 관측된 횟수',
    distinct_users INT NOT NULL DEFAULT 0 COMMENT '관측된 사용자 다양성(선택)',
    first_seen_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '최초 관측 시각',
    last_seen_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '최근 관측 시각',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE (dataset_a_id, field_a, dataset_b_id, field_b, relation_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='사용 기반 컬럼 관계 — 쿼리 JOIN 키에서 발견한 무방향 컬럼쌍';

CREATE INDEX IF NOT EXISTS idx_column_relationship_a ON catalog_column_relationship (dataset_a_id);
CREATE INDEX IF NOT EXISTS idx_column_relationship_b ON catalog_column_relationship (dataset_b_id);

-- ---------------------------------------------------------------------------
-- Relationship Analyzer — 2단계 파이프라인(관측치 → 롤업) staging/watermark
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS relationship_observations (
    id            BIGINT AUTO_INCREMENT PRIMARY KEY,
    query_id      VARCHAR(256) NOT NULL,
    datasource_id VARCHAR(100) NOT NULL,
    a_table       VARCHAR(512) NOT NULL,
    a_col         VARCHAR(512) NOT NULL,
    b_table       VARCHAR(512) NOT NULL,
    b_col         VARCHAR(512) NOT NULL,
    kind          VARCHAR(16)  NOT NULL DEFAULT 'explicit',
    query_user    VARCHAR(256),
    observed_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_relobs (query_id, a_table(150), a_col(150), b_table(150), b_col(150)),
    INDEX idx_relobs_datasource (datasource_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='쿼리 JOIN 키 관측치(staging). rollup 이 집계';
CREATE INDEX IF NOT EXISTS idx_relobs_observed_at ON relationship_observations (observed_at);  -- 보존 기간 삭제용

CREATE TABLE IF NOT EXISTS relationship_ingest_offset (
    partition_key   VARCHAR(100) PRIMARY KEY,
    last_event_id   BIGINT NOT NULL DEFAULT 0,
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='analyzer 워터마크(파티션=플랫폼)';

CREATE TABLE IF NOT EXISTS lineage_ingest_offset (
    partition_key   VARCHAR(100) PRIMARY KEY,
    last_event_id   BIGINT NOT NULL DEFAULT 0,
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='query-service write-lineage 배치 워터마크(파티션=플랫폼)';

-- ---------------------------------------------------------------------------
-- Alert - Alert Rule (what to watch, when to trigger, who to notify)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_alert_rule (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    rule_name VARCHAR(255) NOT NULL COMMENT '규칙 이름',
    description TEXT COMMENT '규칙 설명',
    scope_type VARCHAR(32) NOT NULL COMMENT '감시 범위 (DATASET/TAG/LINEAGE/DATASOURCE/ALL)',
    scope_id INT COMMENT '감시 대상 ID (ALL이면 NULL)',
    trigger_type VARCHAR(64) NOT NULL COMMENT '트리거 유형 (ANY/SCHEMA_CHANGE/COLUMN_WATCH/MAPPING_BROKEN/SYNC_STALE/QUALITY_FAILED)',
    trigger_config TEXT DEFAULT '{}' COMMENT '트리거 조건 상세 (JSON)',
    severity_override VARCHAR(16) COMMENT '심각도 강제 지정 (NULL이면 자동 판정)',
    channels VARCHAR(200) NOT NULL DEFAULT 'IN_APP' COMMENT '알림 채널 (콤마 구분, 예: IN_APP/WEBHOOK/EMAIL)',
    notify_owners VARCHAR(5) NOT NULL DEFAULT 'true' COMMENT '데이터셋 Owner 알림 여부 (true/false)',
    webhook_url VARCHAR(500) COMMENT 'WEBHOOK 전송 URL',
    subscribers VARCHAR(2000) COMMENT '구독자 목록 (콤마 구분)',
    is_active VARCHAR(5) NOT NULL DEFAULT 'true' COMMENT '활성화 여부 (true/false)',
    created_by VARCHAR(200) COMMENT '생성자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    INDEX idx_alert_rule_scope (scope_type, scope_id),
    INDEX idx_alert_rule_active (is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Alert - Lineage Alert (schema change impact events)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_lineage_alert (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    alert_type VARCHAR(32) NOT NULL COMMENT '알림 유형 (SCHEMA_CHANGE/QUALITY_FAILED/MCP_POLICY_DRIFT/MCP_SECURITY_WARNING)',
    severity VARCHAR(16) NOT NULL COMMENT '심각도 (INFO/WARNING/BREAKING)',
    source_dataset_id INT NOT NULL COMMENT '변경 발생 원본 데이터셋, catalog_datasets(id) 참조' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    affected_dataset_id INT COMMENT '영향받은 하위 데이터셋, catalog_datasets(id) 참조' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    lineage_id INT COMMENT '관련 리니지 관계, argus_dataset_lineage(id) 참조' REFERENCES argus_dataset_lineage(id) ON DELETE SET NULL,
    rule_id INT COMMENT '이 알림을 생성한 규칙, argus_alert_rule(id) 참조' REFERENCES argus_alert_rule(id) ON DELETE SET NULL,
    change_summary VARCHAR(500) NOT NULL COMMENT '변경 요약 메시지',
    change_detail TEXT COMMENT '변경 상세 내용',
    status VARCHAR(20) NOT NULL COMMENT '처리 상태 (OPEN/ACKNOWLEDGED/RESOLVED/DISMISSED)',
    resolved_by VARCHAR(200) COMMENT '해결 처리자',
    resolved_at TIMESTAMP NULL COMMENT '해결 시각',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    INDEX idx_lineage_alert_affected (affected_dataset_id),
    INDEX idx_lineage_alert_source (source_dataset_id),
    INDEX idx_lineage_alert_status (status),
    INDEX idx_lineage_alert_rule (rule_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Alert - Notification Log (delivery records)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS argus_alert_notification (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    alert_id INT NOT NULL COMMENT '대상 알림 (argus_lineage_alert(id) 참조)' REFERENCES argus_lineage_alert(id) ON DELETE CASCADE,
    channel VARCHAR(32) NOT NULL COMMENT '전달 채널 (IN_APP/WEBHOOK/EMAIL)',
    recipient VARCHAR(200) NOT NULL COMMENT '수신자 (이메일/URL/사용자 식별자)',
    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '전송 시각',
    status VARCHAR(20) NOT NULL COMMENT '전송 상태 (SENT/FAILED 등)'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


CREATE INDEX IF NOT EXISTS idx_alert_notification_alert ON argus_alert_notification (alert_id);

CREATE TABLE IF NOT EXISTS argus_user_notification (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    recipient VARCHAR(100) NOT NULL COMMENT '받는 사람 username',
    kind VARCHAR(32) NOT NULL COMMENT '종류 (MENTION/ALERT)',
    title VARCHAR(500) NOT NULL COMMENT '한 줄 내용',
    link VARCHAR(1000) COMMENT '화면 경로',
    actor VARCHAR(200) COMMENT '일으킨 사람 표시명',
    source_type VARCHAR(50) COMMENT '출처 종류 (comment/alert)',
    source_id VARCHAR(255) COMMENT '출처 id',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    read_at TIMESTAMP NULL COMMENT '읽은 시각 (NULL 이면 읽지 않음)'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='사용자별 받은 알림(내 알림) — 댓글 멘션 · 알림 규칙 알림';

CREATE INDEX IF NOT EXISTS idx_user_notification_recipient ON argus_user_notification (recipient, read_at);

-- ---------------------------------------------------------------------------
-- Data Standard - Dictionary (표준 사전)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_dictionary (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dict_name VARCHAR(200) NOT NULL UNIQUE COMMENT '표준 사전 이름 (고유)',
    description TEXT COMMENT '표준 사전 설명',
    version VARCHAR(50) COMMENT '표준 사전 버전',
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE' COMMENT '상태 (ACTIVE/INACTIVE)',
    effective_date DATE COMMENT '적용 시작일',
    expiry_date DATE COMMENT '적용 만료일',
    created_by VARCHAR(200) COMMENT '생성자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Standard - Word (표준 단어)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_word (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dictionary_id INT NOT NULL COMMENT '소속 표준 사전 (catalog_standard_dictionary(id) 참조, CASCADE)',
    word_name VARCHAR(100) NOT NULL COMMENT '단어 한글명 (예: 고객)',
    word_english VARCHAR(100) NOT NULL COMMENT '단어 영문명 (예: Customer)',
    word_abbr VARCHAR(50) NOT NULL COMMENT '단어 영문 약어 (예: CUST)',
    description TEXT COMMENT '단어 설명',
    word_type VARCHAR(20) NOT NULL DEFAULT 'GENERAL' COMMENT '단어 유형 (GENERAL/SUFFIX/PREFIX)',
    is_forbidden VARCHAR(5) DEFAULT 'false' COMMENT '금칙어 여부 (true/false)',
    synonym_group_id INT COMMENT '이음동의어 그룹 식별자',
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE' COMMENT '단어 상태 (ACTIVE 등)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE KEY uq_std_word (dictionary_id, word_name),
    INDEX idx_std_word_dict (dictionary_id),
    INDEX idx_std_word_type (word_type),
    FOREIGN KEY (dictionary_id) REFERENCES catalog_standard_dictionary(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Standard - Code Group (코드 그룹)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_code_group (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dictionary_id INT NOT NULL COMMENT '소속 표준 사전 (catalog_standard_dictionary(id) 참조)',
    group_name VARCHAR(200) NOT NULL COMMENT '코드 그룹 한글명',
    group_english VARCHAR(200) COMMENT '코드 그룹 영문명',
    description TEXT COMMENT '코드 그룹 설명',
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE' COMMENT '상태 (ACTIVE/INACTIVE)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE KEY uq_code_group (dictionary_id, group_name),
    FOREIGN KEY (dictionary_id) REFERENCES catalog_standard_dictionary(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Standard - Code Value (코드 값)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_code_value (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    code_group_id INT NOT NULL COMMENT '소속 코드 그룹 (catalog_code_group(id) 참조, CASCADE 삭제)',
    code_value VARCHAR(100) NOT NULL COMMENT '코드 값 (예: M)',
    code_name VARCHAR(200) NOT NULL COMMENT '코드명 한글 (예: 남성)',
    code_english VARCHAR(200) COMMENT '코드명 영문 (예: Male)',
    description TEXT COMMENT '코드 설명',
    sort_order INT NOT NULL DEFAULT 0 COMMENT '정렬 순서 (오름차순)',
    is_active VARCHAR(5) DEFAULT 'true' COMMENT '활성 여부 (true/false)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE KEY uq_code_value (code_group_id, code_value),
    INDEX idx_code_value_group (code_group_id),
    FOREIGN KEY (code_group_id) REFERENCES catalog_code_group(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Standard - Domain (표준 도메인)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_domain (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dictionary_id INT NOT NULL COMMENT '소속 표준 사전 (catalog_standard_dictionary(id) 참조)',
    domain_name VARCHAR(100) NOT NULL COMMENT '도메인명 (예: 번호, 금액)',
    domain_group VARCHAR(100) COMMENT '도메인 그룹 (예: 문자형, 숫자형)',
    data_type VARCHAR(50) NOT NULL COMMENT '데이터 타입 (예: VARCHAR)',
    data_length INT COMMENT '데이터 길이',
    data_precision INT COMMENT '숫자 정밀도 (전체 자릿수)',
    data_scale INT COMMENT '숫자 스케일 (소수 자릿수)',
    description TEXT COMMENT '도메인 설명',
    code_group_id INT COMMENT '연결 코드 그룹 (catalog_code_group(id) 참조)',
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE' COMMENT '상태 (ACTIVE/INACTIVE)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE KEY uq_std_domain (dictionary_id, domain_name),
    INDEX idx_std_domain_dict (dictionary_id),
    FOREIGN KEY (dictionary_id) REFERENCES catalog_standard_dictionary(id) ON DELETE CASCADE,
    FOREIGN KEY (code_group_id) REFERENCES catalog_code_group(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Standard - Term (표준 용어)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_term (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dictionary_id INT NOT NULL COMMENT '소속 표준 사전 (catalog_standard_dictionary(id) 참조)',
    term_name VARCHAR(200) NOT NULL COMMENT '용어 한글명 (예: 고객번호)',
    term_english VARCHAR(200) NOT NULL COMMENT '용어 영문명 (예: Customer Number)',
    term_abbr VARCHAR(100) NOT NULL COMMENT '용어 영문약어 (예: CUST_NO)',
    physical_name VARCHAR(100) NOT NULL COMMENT '물리 컬럼명 (예: cust_no)',
    domain_id INT COMMENT '연결된 표준 도메인 (catalog_standard_domain(id) 참조)',
    description TEXT COMMENT '용어 설명',
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE' COMMENT '용어 상태 (ACTIVE/INACTIVE)',
    created_by VARCHAR(200) COMMENT '생성자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE KEY uq_std_term (dictionary_id, term_name),
    INDEX idx_std_term_dict (dictionary_id),
    INDEX idx_std_term_physical (physical_name),
    FOREIGN KEY (dictionary_id) REFERENCES catalog_standard_dictionary(id) ON DELETE CASCADE,
    FOREIGN KEY (domain_id) REFERENCES catalog_standard_domain(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Standard - Term Words (용어 구성 단어)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_term_words (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    term_id INT NOT NULL COMMENT '표준 용어 ID (catalog_standard_term(id) 참조, 삭제 시 CASCADE)',
    word_id INT NOT NULL COMMENT '구성 단어 ID (catalog_standard_word(id) 참조, 삭제 시 CASCADE)',
    ordinal INT NOT NULL COMMENT '용어 내 단어 배치 순서 (term_id, word_id와 UNIQUE)',
    UNIQUE KEY uq_term_words (term_id, word_id, ordinal),
    INDEX idx_std_term_words_term (term_id),
    FOREIGN KEY (term_id) REFERENCES catalog_standard_term(id) ON DELETE CASCADE,
    FOREIGN KEY (word_id) REFERENCES catalog_standard_word(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Standard - Term-Column Mapping (표준 용어 ↔ 실제 컬럼 매핑)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_term_column_mapping (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    term_id INT NOT NULL COMMENT '표준 용어 ID (catalog_standard_term(id) 참조, CASCADE)',
    dataset_id INT NOT NULL COMMENT '데이터셋 ID (catalog_datasets(id) 참조, CASCADE)',
    schema_id INT NOT NULL COMMENT '데이터셋 컬럼/스키마 ID (catalog_dataset_schemas(id) 참조, CASCADE)',
    mapping_type VARCHAR(20) NOT NULL DEFAULT 'MATCHED' COMMENT '매핑 유형 (MATCHED/SIMILAR/VIOLATION)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE KEY uq_term_col (term_id, schema_id),
    INDEX idx_term_col_mapping_term (term_id),
    INDEX idx_term_col_mapping_dataset (dataset_id),
    FOREIGN KEY (term_id) REFERENCES catalog_standard_term(id) ON DELETE CASCADE,
    FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    FOREIGN KEY (schema_id) REFERENCES catalog_dataset_schemas(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Standard - Change Log (변경 이력)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_standard_change_log (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    entity_type VARCHAR(20) NOT NULL COMMENT '변경 대상 엔티티 유형 (WORD/DOMAIN/TERM/CODE_GROUP/CODE_VALUE)',
    entity_id INT NOT NULL COMMENT '변경 대상 엔티티 ID',
    change_type VARCHAR(20) NOT NULL COMMENT '변경 유형 (CREATE/UPDATE/DELETE)',
    field_name VARCHAR(100) COMMENT '변경된 필드명',
    old_value TEXT COMMENT '변경 전 값',
    new_value TEXT COMMENT '변경 후 값',
    changed_by VARCHAR(200) COMMENT '변경 수행자',
    changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '변경 시각',
    INDEX idx_std_change_log_entity (entity_type, entity_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Quality - Profile
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_data_profile (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '대상 데이터셋 (catalog_datasets(id) 참조, CASCADE 삭제)',
    row_count BIGINT NOT NULL DEFAULT 0 COMMENT '프로파일링 시점의 전체 행 수',
    profile_json TEXT NOT NULL COMMENT '컬럼별 통계 결과 JSON 배열 (null 비율·distinct·min/max 등)',
    profiled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '프로파일링 수행 시각',
    INDEX idx_data_profile_dataset (dataset_id),
    FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Quality - Rule
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_quality_rule (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '검사 대상 데이터셋 (catalog_datasets(id) 참조)',
    rule_name VARCHAR(255) NOT NULL COMMENT '룰 이름',
    check_type VARCHAR(50) NOT NULL COMMENT '검사 유형 (NOT_NULL/UNIQUE/MIN_VALUE/MAX_VALUE/ACCEPTED_VALUES/REGEX/ROW_COUNT/FRESHNESS/CUSTOM_SQL)',
    column_name VARCHAR(256) COMMENT '검사 대상 컬럼명 (테이블 단위 검사면 NULL)',
    expected_value TEXT COMMENT '기대값·검사 설정 (JSON)',
    threshold DECIMAL(5,2) DEFAULT 100.00 COMMENT '통과 임계값 (%)',
    severity VARCHAR(16) NOT NULL DEFAULT 'WARNING' COMMENT '심각도 (WARNING/ERROR 등, 기본 WARNING)',
    is_active VARCHAR(5) NOT NULL DEFAULT 'true' COMMENT '활성화 여부 (true/false)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    INDEX idx_quality_rule_dataset (dataset_id),
    FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Quality - Result
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_quality_result (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    rule_id INT NOT NULL COMMENT '품질 규칙 ID (catalog_quality_rule(id) 참조)',
    dataset_id INT NOT NULL COMMENT '대상 데이터셋 ID (catalog_datasets(id) 참조)',
    passed VARCHAR(5) NOT NULL COMMENT '규칙 통과 여부 (true/false)',
    actual_value TEXT COMMENT '실제 측정값 또는 위반 건수',
    detail TEXT COMMENT '실행 상세 메시지/사유',
    checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '검사 실행 시각',
    INDEX idx_quality_result_rule (rule_id),
    INDEX idx_quality_result_dataset (dataset_id),
    FOREIGN KEY (rule_id) REFERENCES catalog_quality_rule(id) ON DELETE CASCADE,
    FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- Data Quality - Score
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS catalog_quality_score (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '대상 데이터셋 (catalog_datasets(id) 참조, 삭제 시 CASCADE)',
    score DECIMAL(5,2) NOT NULL DEFAULT 0 COMMENT '품질 점수 (통과/전체*100, %)',
    total_rules INT NOT NULL DEFAULT 0 COMMENT '평가한 전체 규칙 수',
    passed_rules INT NOT NULL DEFAULT 0 COMMENT '통과한 규칙 수',
    warning_rules INT NOT NULL DEFAULT 0 COMMENT '경고(WARNING) 발생 규칙 수',
    failed_rules INT NOT NULL DEFAULT 0 COMMENT '실패한 규칙 수',
    scored_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '점수 산정 시각',
    INDEX idx_quality_score_dataset (dataset_id),
    FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- AI Metadata Generation
-- ---------------------------------------------------------------------------

-- Add PII type column to dataset schemas (idempotent via procedure)
SET @col_exists = (SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'catalog_dataset_schemas' AND COLUMN_NAME = 'pii_type');
SET @sql = IF(@col_exists = 0,
    'ALTER TABLE catalog_dataset_schemas ADD COLUMN pii_type VARCHAR(50)', 'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- Logical(display) name 컬럼 — physical name 과 분리된 표시용 라벨.
SET @col_exists = (SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'catalog_datasets' AND COLUMN_NAME = 'display_name');
SET @sql = IF(@col_exists = 0,
    'ALTER TABLE catalog_datasets ADD COLUMN display_name VARCHAR(255)', 'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists = (SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'catalog_dataset_schemas' AND COLUMN_NAME = 'display_name');
SET @sql = IF(@col_exists = 0,
    'ALTER TABLE catalog_dataset_schemas ADD COLUMN display_name VARCHAR(255)', 'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- AI generation log for audit, preview/apply workflow, and cost tracking
CREATE TABLE IF NOT EXISTS catalog_ai_generation_log (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    entity_type VARCHAR(20) NOT NULL COMMENT '대상 엔티티 유형 (dataset/column/tag/pii)',
    entity_id INT NOT NULL COMMENT '대상 엔티티 ID (dataset_id 또는 schema_field_id)',
    dataset_id INT NOT NULL COMMENT '소속 데이터셋 ID (catalog_datasets(id) 참조, CASCADE 삭제)',
    field_name VARCHAR(500) COMMENT '컬럼 단위 생성 시 대상 컬럼명',
    generation_type VARCHAR(30) NOT NULL COMMENT '생성 유형 (description/tag_suggestion/pii_detection)',
    generated_text TEXT NOT NULL COMMENT 'AI가 생성한 결과 텍스트',
    applied TINYINT(1) DEFAULT 0 COMMENT '생성 결과 실제 적용 여부',
    provider VARCHAR(50) NOT NULL COMMENT 'AI 제공자 (예: openai/anthropic)',
    model VARCHAR(100) NOT NULL COMMENT '사용한 모델명',
    prompt_tokens INT COMMENT '프롬프트 입력 토큰 수',
    completion_tokens INT COMMENT '응답 생성 토큰 수',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    CONSTRAINT fk_ai_gen_log_dataset FOREIGN KEY (dataset_id)
        REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    INDEX idx_ai_gen_log_dataset (dataset_id),
    INDEX idx_ai_gen_log_applied (applied)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- AI 어시스턴트 답변 평가(👍/👎) — 답변 하나에 사용자당 한 건 (TODO-068)
CREATE TABLE IF NOT EXISTS catalog_ai_assistant_feedback (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    user_sub VARCHAR(200) NOT NULL COMMENT '평가한 사용자 (토큰 sub)',
    username VARCHAR(200) COMMENT '평가한 사용자 이름',
    conversation_id VARCHAR(100) COMMENT '대화 ID',
    answer_id VARCHAR(64) NOT NULL COMMENT '화면이 답변마다 만든 식별자',
    rating SMALLINT NOT NULL COMMENT '평가 (1 = 좋음, -1 = 나쁨)',
    comment TEXT COMMENT '의견',
    question TEXT COMMENT '질문 (앞 2,000자)',
    answer TEXT COMMENT '답변 (앞 8,000자)',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '평가 시각',
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '평가 변경 시각',
    UNIQUE KEY uq_ai_assistant_feedback_answer (user_sub, answer_id),
    INDEX idx_ai_assistant_feedback_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='AI 어시스턴트 답변 평가 (👍/👎)';

-- ---------------------------------------------------------------------------
-- 테이블 한글 설명 (``SHOW CREATE TABLE`` / information_schema 조회 시 노출)
-- ORM 의 docstring/주석과 동일한 의미를 DB 메타에도 남겨 두기 위함.
-- ---------------------------------------------------------------------------

ALTER TABLE catalog_datasources COMMENT = '카탈로그가 연결되는 외부 데이터 플랫폼 레지스트리';
ALTER TABLE catalog_datasource_configurations COMMENT = '플랫폼별 접속·인증·옵션 설정 (JDBC URL, 자격 증명 등)';
ALTER TABLE catalog_datasets COMMENT = '데이터셋 본체 — 플랫폼·이름·소유자·라이프사이클 상태';
ALTER TABLE catalog_dataset_properties COMMENT = '데이터셋 부가 속성(key/value)';
ALTER TABLE catalog_dataset_schemas COMMENT = '데이터셋의 컬럼 스키마 (현재 시점)';
ALTER TABLE catalog_schema_snapshots COMMENT = '스키마 변경 이력 — 시점별 전체 스냅샷';
ALTER TABLE argus_schema_registry_version COMMENT = '스키마 레지스트리 버전 — 데이터셋 Avro 본문 지문마다 한 행(id = Confluent 스키마 id)';
ALTER TABLE catalog_tags COMMENT = '태그 마스터(이름·색상·설명)';
ALTER TABLE catalog_dataset_tags COMMENT = '데이터셋 ↔ 태그 매핑';
ALTER TABLE catalog_glossary_terms COMMENT = '용어집 항목';
ALTER TABLE catalog_dataset_glossary_terms COMMENT = '데이터셋 ↔ 용어집 매핑';
ALTER TABLE catalog_owners COMMENT = '데이터셋 소유자(사람·팀)';
ALTER TABLE catalog_datasource_data_types COMMENT = '플랫폼별 지원 데이터 타입 메타';
ALTER TABLE catalog_datasource_table_types COMMENT = '플랫폼별 지원 테이블 타입(테이블/뷰/머터리얼라이즈드 등)';
ALTER TABLE catalog_datasource_storage_formats COMMENT = '플랫폼별 지원 저장 포맷(Parquet/ORC 등)';
ALTER TABLE catalog_datasource_features COMMENT = '플랫폼별 지원 기능 플래그';
ALTER TABLE argus_users COMMENT = '로컬 인증 사용자 계정';
ALTER TABLE argus_roles COMMENT = '권한 역할 정의';
ALTER TABLE argus_admin_audit_log COMMENT = '관리 감사 로그 — 사용자·설정·권한 관리 변경 기록';
ALTER TABLE argus_api_key COMMENT = 'API 키 — 프로그램용 장기 자격(평문 없이 SHA-256 해시, 폐기도 행 유지)';
ALTER TABLE argus_user_preferences COMMENT = '사용자별 UI 환경 설정(아바타 등) — 토큰 sub 키로 로컬·Keycloak 인증 공용';
ALTER TABLE catalog_registered_models COMMENT = 'MLflow 모델 레지스트리 — 등록 모델';
ALTER TABLE catalog_model_versions COMMENT = 'MLflow 모델 버전 (PENDING_REGISTRATION → READY / FAILED_REGISTRATION)';
-- ---- 보충(A): 기존 ALTER COMMENT 가 참조하는 model/embedding 테이블 (선재 누락 수정) ----
-- 임베딩 컬럼은 pgvector 미지원으로 TEXT fallback.

CREATE TABLE IF NOT EXISTS catalog_dataset_embeddings (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL UNIQUE COMMENT '대상 데이터셋 (catalog_datasets(id) 참조, UNIQUE, CASCADE 삭제)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    embedding TEXT NOT NULL COMMENT '임베딩 벡터 (pgvector, 384차원)',
    source_text TEXT NOT NULL COMMENT '임베딩 생성에 사용된 원본 텍스트 (변경 감지용)',
    model_name VARCHAR(200) NOT NULL COMMENT '임베딩 생성 모델명',
    provider VARCHAR(50) NOT NULL COMMENT '임베딩 제공자 (예: openai/huggingface)',
    dimension INT NOT NULL COMMENT '임베딩 벡터 차원 수 (기본 384)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_entity_embeddings (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    entity_type VARCHAR(30) NOT NULL COMMENT '대상 엔티티 종류 (glossary_term/ai_agent/api)',
    entity_id INT NOT NULL COMMENT '엔티티 식별자 (entity_type별 원본 테이블 PK 참조)',
    embedding TEXT NOT NULL COMMENT 'pgvector 임베딩 벡터 (384차원)',
    source_text TEXT NOT NULL COMMENT '임베딩 생성에 사용된 원본 텍스트 (변경 감지용)',
    model_name VARCHAR(200) NOT NULL COMMENT '임베딩 생성 모델명',
    provider VARCHAR(50) NOT NULL COMMENT '임베딩 제공자 (provider 식별자)',
    dimension INT NOT NULL COMMENT '임베딩 벡터 차원 수 (기본 384)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE (entity_type, entity_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_model_card (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    model_id INT NOT NULL UNIQUE COMMENT '대상 모델 (catalog_registered_models(id) 참조, 1:1)' REFERENCES catalog_registered_models(id) ON DELETE CASCADE,
    purpose TEXT COMMENT '모델의 용도·목적 설명',
    performance TEXT COMMENT '성능 지표·평가 결과 설명',
    limitations TEXT COMMENT '모델의 한계·주의사항',
    training_data TEXT COMMENT '학습 데이터 출처·구성 설명',
    framework VARCHAR(200) COMMENT '학습/추론 프레임워크명',
    license VARCHAR(200) COMMENT '모델 라이선스',
    contact VARCHAR(200) COMMENT '담당자·문의처',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_model_dataset_lineage (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    model_id INT NOT NULL COMMENT '등록 모델 ID (catalog_registered_models(id) 참조, CASCADE)' REFERENCES catalog_registered_models(id) ON DELETE CASCADE,
    model_version INT COMMENT '연관된 모델 버전 번호',
    dataset_id INT NOT NULL COMMENT '데이터셋 ID (catalog_datasets(id) 참조, CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    relation_type VARCHAR(30) NOT NULL COMMENT '연관 유형 (TRAINING_DATA/EVALUATION_DATA/FEATURE_SOURCE)',
    description TEXT COMMENT '리니지 설명',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_model_metrics (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    model_id INT NOT NULL COMMENT '등록 모델 ID (catalog_registered_models(id) 참조, CASCADE)' REFERENCES catalog_registered_models(id) ON DELETE CASCADE,
    version INT NOT NULL COMMENT '모델 버전 번호',
    metric_key VARCHAR(100) NOT NULL COMMENT '지표 이름 (예: accuracy, f1, precision)',
    metric_value DECIMAL(15,6) NOT NULL COMMENT '지표 값 (DECIMAL(15,6))',
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '기록 시각',
    UNIQUE (model_id, version, metric_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

ALTER TABLE catalog_model_dataset_lineage COMMENT = '모델 ↔ 학습/평가 데이터셋 리니지';
ALTER TABLE catalog_model_metrics COMMENT = '모델 버전별 성능 지표(accuracy, f1 등)';
ALTER TABLE catalog_model_card COMMENT = '모델 카드 — 목적·성능·한계·라이선스 등 거버넌스 문서';
ALTER TABLE catalog_models COMMENT = 'MLflow 산출 메타데이터(predict_fn, sklearn_version 등)';
ALTER TABLE catalog_model_download_log COMMENT = 'MLflow 모델 다운로드 이벤트 로그';
ALTER TABLE catalog_oci_models COMMENT = 'OCI 모델 허브 — 모델 본체 (HuggingFace 스타일)';
ALTER TABLE catalog_oci_model_versions COMMENT = 'OCI 모델 허브 — 버전별 아티팩트 + OCI manifest';
ALTER TABLE catalog_oci_model_tags COMMENT = 'OCI 모델 ↔ 태그 매핑 (catalog_tags 재사용)';
ALTER TABLE catalog_oci_model_lineage COMMENT = 'OCI 모델 — 학습 데이터·부모 모델 등 외부 자원 관계';
ALTER TABLE catalog_oci_model_download_log COMMENT = 'OCI 모델 다운로드 이벤트 로그';
ALTER TABLE catalog_comments COMMENT = '댓글 — 데이터셋·모델 등 엔티티에 공통으로 달리는 본문';
ALTER TABLE catalog_configuration COMMENT = '시스템 전역 설정(key/value)';
ALTER TABLE argus_collector_hive_query_history COMMENT = '외부 Hive 엔진 쿼리 히스토리 (collector 가 적재)';
ALTER TABLE argus_collector_impala_query_history COMMENT = '외부 Impala 엔진 쿼리 히스토리 (collector 가 적재)';
ALTER TABLE argus_collector_trino_query_history COMMENT = '외부 Trino 엔진 쿼리 히스토리 (collector 가 적재)';
ALTER TABLE argus_collector_starrocks_query_history COMMENT = '외부 StarRocks 엔진 쿼리 히스토리 (collector 가 적재)';
ALTER TABLE argus_query_lineage COMMENT = '쿼리 단위 source → target 테이블 매핑';
ALTER TABLE argus_column_lineage COMMENT = '쿼리 단위 source → target 컬럼 매핑';
ALTER TABLE argus_data_pipeline COMMENT = 'ETL/CDC/파일-export 등 외부 파이프라인 레지스트리';
ALTER TABLE argus_dataset_lineage COMMENT = '집계된 데이터셋 ↔ 데이터셋 관계 (lineage)';
ALTER TABLE argus_dataset_column_mapping COMMENT = '크로스 플랫폼 컬럼-레벨 lineage';
ALTER TABLE argus_alert_rule COMMENT = '알림 규칙 — 감시 대상 + 트리거 조건 + 알림 채널 설정';
ALTER TABLE argus_lineage_alert COMMENT = '스키마 변경 영향 알림';
ALTER TABLE argus_alert_notification COMMENT = '알림 전달 기록 (IN_APP / WEBHOOK / EMAIL)';
ALTER TABLE catalog_standard_dictionary COMMENT = '표준 사전 — 단어·도메인·코드·용어를 묶는 상위 그룹';
ALTER TABLE catalog_standard_word COMMENT = '표준 단어 (영문/한글 명칭·약어)';
ALTER TABLE catalog_code_group COMMENT = '코드 그룹 (예: 거래 상태)';
ALTER TABLE catalog_code_value COMMENT = '코드 값 (예: PENDING, COMPLETED)';
ALTER TABLE catalog_standard_domain COMMENT = '표준 도메인 — 논리 데이터 타입';
ALTER TABLE catalog_standard_term COMMENT = '표준 용어 — 단어 조합으로 만든 컬럼명 후보';
ALTER TABLE catalog_standard_term_words COMMENT = '표준 용어 ↔ 구성 단어 매핑';
ALTER TABLE catalog_term_column_mapping COMMENT = '표준 용어 ↔ 실제 데이터셋 컬럼 매핑';
ALTER TABLE catalog_standard_change_log COMMENT = '표준 단어/도메인/용어/코드의 변경 이력';
ALTER TABLE catalog_data_profile COMMENT = '데이터 프로파일링 결과 (Method A/B 산출 통계)';
ALTER TABLE catalog_quality_rule COMMENT = '데이터 품질 규칙';
ALTER TABLE catalog_quality_result COMMENT = '품질 검사 실행 결과';
ALTER TABLE catalog_quality_score COMMENT = '데이터셋별 품질 점수';
ALTER TABLE catalog_dataset_embeddings COMMENT = '데이터셋 메타데이터 임베딩 (시맨틱 검색용)';
ALTER TABLE catalog_ai_generation_log COMMENT = 'AI 생성 호출 이력 (설명/태그/PII 자동 생성)';


-- ============================================================================
-- AI Agent 카탈로그 (catalog_ai_agents 및 서브리소스)
-- 설계: design/ai-agent-catalog.md (통합 메타데이터 모델 G1~G12)
-- ============================================================================

CREATE TABLE IF NOT EXISTS catalog_ai_agents (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(255) NOT NULL UNIQUE COMMENT '전사 고유 머신 식별자 (예: cs.payment-refund-assistant)',
    urn VARCHAR(500) NOT NULL UNIQUE COMMENT 'URN urn:argus:agent:{name}',
    display_name VARCHAR(255) COMMENT 'UI 노출명',
    description TEXT COMMENT '에이전트 설명 (LLM 자동생성 + 휴먼 승인)',
    version VARCHAR(50) NOT NULL DEFAULT '0.1.0' COMMENT '사양 버전 (SemVer 문자열)',
    status VARCHAR(20) NOT NULL DEFAULT 'draft' COMMENT '라이프사이클 상태 (draft/staging/active/blocked/deprecated/retired)',
    owner_email VARCHAR(200) COMMENT '소유자 이메일',
    department VARCHAR(200) COMMENT '소속 부서',
    category VARCHAR(100) COMMENT '분류 (데이터분석/고객지원/코드생성 등)',
    base_model VARCHAR(255) COMMENT '베이스 모델명 (자유 문자열)',
    base_model_ref INT COMMENT '사내 등록 모델 참조 catalog_registered_models(id)' REFERENCES catalog_registered_models(id) ON DELETE SET NULL,
    model_provider VARCHAR(100) COMMENT '모델 제공자',
    framework VARCHAR(100) COMMENT '구현 프레임워크',
    execution_policy VARCHAR(50) COMMENT '실행 정책 (ReAct/Plan-Execute/Sequential/Reflection)',
    max_steps INT COMMENT '최대 실행 스텝 수',
    memory_type VARCHAR(30) COMMENT '메모리 유형 (stateless/short-term/long-term)',
    is_multi_agent BOOLEAN NOT NULL DEFAULT FALSE COMMENT '멀티 에이전트 여부',
    endpoint VARCHAR(1000) COMMENT '호출 엔드포인트 URL',
    protocol VARCHAR(30) COMMENT '호출 프로토콜 (REST/MCP/A2A)',
    invocation_method VARCHAR(30) COMMENT '호출 방식 (sync/async/streaming)',
    auth_method VARCHAR(50) COMMENT '인증 방식 (API key/OAuth2.1(PKCE)/SSO)',
    pii_handling VARCHAR(30) COMMENT 'PII 처리 정책',
    data_residency VARCHAR(100) COMMENT '데이터 거주지(리전)',
    budget_limit DECIMAL(12, 4) COMMENT '예산 한도',
    hitl_required BOOLEAN NOT NULL DEFAULT FALSE COMMENT '휴먼 개입(HITL) 필수 여부',
    audit_log_ref VARCHAR(500) COMMENT '감사 로그 참조 위치',
    latency_p50 INT COMMENT '응답 지연 p50 (ms, 집계 캐시)',
    latency_p95 INT COMMENT '응답 지연 p95 (ms, 집계 캐시)',
    error_rate DECIMAL(5, 4) COMMENT '에러율 (0~1, 집계 캐시)',
    avg_token_usage INT COMMENT '평균 토큰 사용량 (집계 캐시)',
    cost_per_call DECIMAL(12, 6) COMMENT '호출당 평균 비용 (집계 캐시)',
    reputation_score DECIMAL(5, 2) COMMENT '종합 신뢰등급 점수 (파생값)',
    capabilities JSON COMMENT '능력 목록 (JSON list[str])',
    input_schema JSON COMMENT '입력 계약 (JSON Schema)',
    output_schema JSON COMMENT '출력 계약 (JSON Schema)',
    supported_languages JSON COMMENT '지원 언어 목록 (JSON list, 예: [ko,en])',
    use_cases JSON COMMENT '활용 사례 목록 (JSON list[str])',
    limitations JSON COMMENT '제약/한계 목록 (JSON list[str])',
    inference_params JSON COMMENT '추론 파라미터 (JSON dict, temperature/top_p 등)',
    guardrails JSON COMMENT '가드레일 정책 (JSON dict, 입출력 필터/금지 행위)',
    rag_config JSON COMMENT 'RAG 설정 (JSON dict, vectorstore/retriever/top_k)',
    network_allowlist JSON COMMENT 'egress 허용 도메인 목록 (JSON list[str])',
    dlp_policies JSON COMMENT 'DLP 정책 목록 (JSON list[str])',
    hitl_config JSON COMMENT 'HITL 정책 설정 (JSON dict, 중요 액션 사람 서명)',
    sub_agents JSON COMMENT '하위 에이전트 구성 (JSON list[dict])',
    tags JSON COMMENT '태그 목록 (JSON list[str])',
    usage_count INT NOT NULL DEFAULT 0 COMMENT '누적 호출 횟수',
    last_invoked_at TIMESTAMP NULL COMMENT '최근 호출 시각',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    created_by VARCHAR(200) COMMENT '생성자',
    updated_by VARCHAR(200) COMMENT '수정자'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_ai_agent_versions (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    agent_id INT NOT NULL COMMENT '소속 에이전트 (catalog_ai_agents(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    version VARCHAR(50) NOT NULL COMMENT '사양 버전 (SemVer 문자열, agent_id와 함께 UNIQUE)',
    source VARCHAR(1000) COMMENT '사양 원본 위치 (Git repo·아티팩트 경로 등)',
    system_prompt TEXT COMMENT '해당 버전의 system_prompt 스냅샷',
    changelog TEXT COMMENT '버전 변경 사유·내역',
    status VARCHAR(30) NOT NULL DEFAULT 'active' COMMENT '버전 상태 (기본 active)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    created_by VARCHAR(200) COMMENT '생성자 (사용자 식별자/이메일)',
    UNIQUE (agent_id, version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_ai_agent_tools (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    agent_id INT NOT NULL COMMENT '소속 에이전트 (catalog_ai_agents(id) 참조, CASCADE 삭제)' REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    name VARCHAR(200) NOT NULL COMMENT '도구 이름 (에이전트 내 함수/툴 식별자)',
    description TEXT COMMENT '도구 설명 (LLM이 호출 판단에 사용하는 용도 설명)',
    tool_schema JSON COMMENT '함수 호출 파라미터 스키마 (JSON Schema)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_ai_agent_mcp_servers (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    agent_id INT NOT NULL COMMENT '소속 에이전트 (catalog_ai_agents(id) 참조, 삭제 시 CASCADE)' REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    name VARCHAR(200) NOT NULL COMMENT 'MCP 서버 이름',
    url VARCHAR(1000) COMMENT 'MCP 서버 접속 URL',
    auth_method VARCHAR(50) COMMENT '인증 방식 (API key/OAuth2.1/none)',
    description TEXT COMMENT 'MCP 서버 설명',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_ai_agent_lineage (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    agent_id INT NOT NULL COMMENT '대상 에이전트 (catalog_ai_agents(id) 참조, CASCADE)' REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    target_type VARCHAR(20) NOT NULL DEFAULT 'agent' COMMENT '의존 대상 종류 (agent/model/dataset)',
    target_ref VARCHAR(500) NOT NULL COMMENT '의존 대상 식별자 (name 또는 URN, 외부 대상 허용)',
    relation VARCHAR(20) NOT NULL DEFAULT 'depends_on' COMMENT '관계 종류 (depends_on/consumed_by/related)',
    description TEXT COMMENT '관계 설명',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---- AI Agent 평가/미터링 (Phase 2) ----

CREATE TABLE IF NOT EXISTS catalog_ai_agent_evals (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    agent_id INT NOT NULL COMMENT '평가 대상 에이전트 (catalog_ai_agents(id) 참조, CASCADE)' REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    version VARCHAR(50) COMMENT '평가 대상 사양 버전 (SemVer)',
    eval_type VARCHAR(50) NOT NULL COMMENT '평가 유형 (accuracy/task_success/hallucination/safety/user_rating)',
    metric_key VARCHAR(100) NOT NULL COMMENT '지표 키 (측정 항목 식별자)',
    metric_value DECIMAL(10, 4) NOT NULL COMMENT '지표 값 (0~1 정규화 권장)',
    dataset_ref VARCHAR(500) COMMENT '평가 데이터셋/케이스 참조',
    passed BOOLEAN COMMENT '합격 여부',
    notes TEXT COMMENT '평가 비고',
    evaluated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '평가 시각',
    created_by VARCHAR(200) COMMENT '평가 등록자',
    INDEX idx_ai_agent_evals_agent (agent_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_ai_agent_invocation_log (
    id BIGINT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    agent_id INT NOT NULL COMMENT '호출된 에이전트 (catalog_ai_agents(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    invoked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '호출 시각',
    consumer VARCHAR(200) COMMENT '호출 주체 (사용자/팀/에이전트 식별자)',
    status VARCHAR(20) NOT NULL DEFAULT 'success' COMMENT '호출 결과 상태 (success/error)',
    error_type VARCHAR(100) COMMENT '실패 시 오류 유형',
    latency_ms INT COMMENT '응답 지연(ms)',
    input_tokens INT COMMENT '입력 토큰 수',
    output_tokens INT COMMENT '출력 토큰 수',
    cost DECIMAL(12, 6) COMMENT '호출 비용',
    session_id VARCHAR(200) COMMENT '호출 세션 식별자',
    INDEX idx_ai_agent_invlog_agent (agent_id),
    INDEX idx_ai_agent_invlog_time (invoked_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
-- 보존 기간 정리(에이전트별 오래된 행)
-- id 는 BIGINT(DEF-AGT-005) — 예전 설치(INT)를 바꾼다. 같은 정의면 그대로 둔다. 처음 바꿀 때는 표를 다시 쓴다.
ALTER TABLE catalog_ai_agent_invocation_log MODIFY COLUMN id BIGINT NOT NULL AUTO_INCREMENT COMMENT 'PK';
CREATE INDEX IF NOT EXISTS idx_ai_agent_invlog_agent_time ON catalog_ai_agent_invocation_log(agent_id, invoked_at);

-- 호출 미터링 일 단위 누적 — 수집은 원장에 넣고 여기에 더하기만 한다(app.agents.metering)
CREATE TABLE IF NOT EXISTS catalog_ai_agent_invocation_daily (
    agent_id INT NOT NULL COMMENT '에이전트 (catalog_ai_agents(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    day DATE NOT NULL COMMENT '호출 일자 (UTC)',
    consumer VARCHAR(200) NOT NULL DEFAULT '' COMMENT '호출 주체 (없으면 빈 문자열)',
    shard SMALLINT NOT NULL DEFAULT 0 COMMENT '동시 수집의 행 잠금 경합을 나누는 칸 (0~15, 조회 때 합산)',
    total_count BIGINT NOT NULL DEFAULT 0 COMMENT '호출 수',
    success_count BIGINT NOT NULL DEFAULT 0 COMMENT '성공(status=success) 호출 수',
    input_tokens BIGINT NOT NULL DEFAULT 0 COMMENT '입력 토큰 합',
    output_tokens BIGINT NOT NULL DEFAULT 0 COMMENT '출력 토큰 합',
    cost DECIMAL(18, 6) NOT NULL DEFAULT 0 COMMENT '비용 합',
    latency_count BIGINT NOT NULL DEFAULT 0 COMMENT '지연 값이 있는 호출 수',
    latency_sum BIGINT NOT NULL DEFAULT 0 COMMENT '지연 합(ms)',
    last_invoked_at TIMESTAMP NULL COMMENT '마지막 호출 시각',
    updated_at TIMESTAMP NULL COMMENT '마지막으로 더한 시각 (관측 캐시 갱신 대상 선별)',
    PRIMARY KEY (agent_id, day, consumer, shard),
    INDEX idx_ai_agent_invdaily_updated (updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_ai_agent_invocation_latency (
    agent_id INT NOT NULL COMMENT '에이전트 (catalog_ai_agents(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    day DATE NOT NULL COMMENT '호출 일자 (UTC)',
    bucket SMALLINT NOT NULL COMMENT '지연 구간 번호 (app.agents.metering.LATENCY_BOUNDS, 약 10% 간격)',
    shard SMALLINT NOT NULL DEFAULT 0 COMMENT '동시 수집의 행 잠금 경합을 나누는 칸 (0~15, 조회 때 합산)',
    count BIGINT NOT NULL DEFAULT 0 COMMENT '구간에 든 호출 수',
    PRIMARY KEY (agent_id, day, bucket, shard)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_ai_agent_metering_state (
    name VARCHAR(50) PRIMARY KEY COMMENT '상태 이름 (backfill_upto·backfill_done·refresh_watermark)',
    value BIGINT NOT NULL DEFAULT 0 COMMENT '상태 값 (원장 id 또는 epoch 초)',
    updated_at TIMESTAMP NULL COMMENT '마지막 변경 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
-- 업그레이드 전에 쌓인 원장을 누적 표로 옮길 범위 — 처음 적용할 때 한 번만 기록된다(이후 재실행은 그대로 둔다)
INSERT IGNORE INTO catalog_ai_agent_metering_state (name, value, updated_at)
SELECT 'backfill_upto', COALESCE(MAX(id), 0), CURRENT_TIMESTAMP FROM catalog_ai_agent_invocation_log;
INSERT IGNORE INTO catalog_ai_agent_metering_state (name, value, updated_at) VALUES ('backfill_done', 0, CURRENT_TIMESTAMP);

-- 정책 번들 변경 세대 (한 행) — 정책 받기 캐시(app.agents.policy_cache)
CREATE TABLE IF NOT EXISTS catalog_policy_epoch (
    id INT PRIMARY KEY COMMENT 'PK (늘 1)',
    epoch BIGINT NOT NULL DEFAULT 0 COMMENT '정책 번들 변경 세대',
    updated_at TIMESTAMP NULL COMMENT '마지막 변경 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
INSERT IGNORE INTO catalog_policy_epoch (id, epoch, updated_at) VALUES (1, 0, CURRENT_TIMESTAMP);
-- DDL 을 다시 적용하면(업그레이드) 캐시된 번들을 모두 다시 만들게 한다
UPDATE catalog_policy_epoch SET epoch = epoch + 1, updated_at = CURRENT_TIMESTAMP WHERE id = 1;

-- ---- AI Agent 집행 훅 이벤트 (Phase 3 연동 인터페이스) ----

CREATE TABLE IF NOT EXISTS catalog_ai_agent_hook_events (
    id BIGINT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    agent_id INT NOT NULL COMMENT '대상 AI 에이전트 (catalog_ai_agents(id) 참조, CASCADE)' REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    occurred_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '훅 이벤트 발생 시각',
    stage VARCHAR(20) NOT NULL COMMENT '집행 단계 (access/pre_exec/post_exec)',
    decision VARCHAR(30) NOT NULL COMMENT '집행 결정 (allow/deny/mask/require_approval/approved/modified)',
    action_type VARCHAR(50) COMMENT '행위 유형 (tool_call/network_egress/data_write/budget_spend/browse 등)',
    target VARCHAR(500) COMMENT '집행 대상 (도메인/도구명/데이터셋 등)',
    policy_ref VARCHAR(100) COMMENT '발동된 정책 키 (network_allowlist/dlp_policies/hitl_config/guardrails 등)',
    reason TEXT COMMENT '결정 사유 설명',
    session_id VARCHAR(200) COMMENT '세션 식별자',
    consumer VARCHAR(200) COMMENT '요청 소비자(호출 주체) 식별자',
    event_metadata JSON COMMENT '이벤트 부가 메타데이터 (JSONB)',
    INDEX idx_ai_agent_hook_agent (agent_id),
    INDEX idx_ai_agent_hook_time (occurred_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
-- 에이전트별 최신순 조회 · 보존 기간 정리
-- id 는 BIGINT(DEF-AGT-005) — 예전 설치(INT)를 바꾼다. 같은 정의면 그대로 둔다. 처음 바꿀 때는 표를 다시 쓴다.
ALTER TABLE catalog_ai_agent_hook_events MODIFY COLUMN id BIGINT NOT NULL AUTO_INCREMENT COMMENT 'PK';
CREATE INDEX IF NOT EXISTS idx_ai_agent_hook_agent_time ON catalog_ai_agent_hook_events(agent_id, occurred_at);

-- ===========================================================================
-- 보충(B) — ORM 모델 대비 누락분 (API 카탈로그 / 변경관리 / 조직·시스템·분류)
-- 라이브 스키마(Base.metadata.create_all) 기준.
-- ===========================================================================

CREATE TABLE IF NOT EXISTS argus_change_request (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    cr_code VARCHAR(32) NOT NULL UNIQUE COMMENT '변경 요청 코드 (예: CR-2026-0001, 고유)',
    title VARCHAR(500) NOT NULL COMMENT '변경 요청 제목',
    description TEXT COMMENT '변경 요청 상세 설명',
    dataset_id INT NOT NULL COMMENT '대상 데이터셋 (catalog_datasets(id) 참조)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    change_type VARCHAR(32) NOT NULL COMMENT '변경 유형 (BREAKING/NON_BREAKING/ADDITIVE/COSMETIC)',
    priority VARCHAR(16) NOT NULL COMMENT '우선순위 (EMERGENCY/HIGH/NORMAL/LOW)',
    status VARCHAR(24) NOT NULL COMMENT '결재 상태 (기본 DRAFT)',
    schema_before TEXT COMMENT '변경 전 스키마 (JSON)',
    schema_after TEXT COMMENT '변경 후 스키마 (JSON, COSMETIC은 생략 가능)',
    impact_report TEXT COMMENT '자동 생성된 영향 분석 결과 (JSON)',
    rollback_plan TEXT NOT NULL COMMENT '롤백 계획 (필수)',
    business_justification TEXT NOT NULL COMMENT '비즈니스 정당성 근거 (필수)',
    scheduled_at TIMESTAMP COMMENT '적용 예정 시각',
    applied_at TIMESTAMP COMMENT '실제 적용 시각',
    workflow_id VARCHAR(200) COMMENT 'Temporal 워크플로우 ID',
    requested_by VARCHAR(200) NOT NULL COMMENT '변경 요청자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 변경 요청 코드의 연도별 일련번호(TODO-164) — 번호는 올리기만 해 지운 요청의 코드를 다시 내지 않는다.
-- 행이 없는 해는 첫 발급 때 기존 코드의 최대 번호로 만든다(백엔드가 처리 — 따로 채울 필요 없음).
CREATE TABLE IF NOT EXISTS argus_change_request_seq (
    cr_year INT NOT NULL PRIMARY KEY COMMENT '코드의 연도 (UTC)',
    last_seq INT NOT NULL COMMENT '마지막으로 발급한 일련번호'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='변경 요청 코드(CR-YYYY-NNNN)의 연도별 일련번호 카운터 — 재발급 방지';

CREATE TABLE IF NOT EXISTS argus_change_approval_step (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    cr_id INT NOT NULL COMMENT '변경 요청 ID (argus_change_request(id) 참조, CASCADE 삭제)' REFERENCES argus_change_request(id) ON DELETE CASCADE,
    step_order INT NOT NULL COMMENT '결재 단계 순서 (1부터 시작)',
    approver VARCHAR(200) NOT NULL COMMENT '결재자 식별자(사용자/이메일)',
    role VARCHAR(64) COMMENT '결재자 역할 (OWNER/DOMAIN_LEAD/DG_COMMITTEE 등)',
    decision VARCHAR(16) COMMENT '결재 결과 (APPROVED/REJECTED/DELEGATED/PENDING)',
    comment TEXT COMMENT '결재 의견/사유',
    decided_at TIMESTAMP COMMENT '결재 처리 시각',
    delegated_to VARCHAR(200) COMMENT '위임 결재 시 대결자 식별자',
    due_at TIMESTAMP COMMENT '결재 처리 기한',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE (cr_id, step_order)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS argus_change_consumer (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '소비 대상 데이터셋 (catalog_datasets(id) 참조)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    consumer_name VARCHAR(200) NOT NULL COMMENT '소비자 시스템 또는 조직 이름',
    consumer_type VARCHAR(32) NOT NULL COMMENT '소비자 유형 (SYSTEM/ORGANIZATION/TEAM)',
    `usage` VARCHAR(64) COMMENT '사용 용도 (ETL/DASHBOARD/ML_TRAINING/REGULATORY 등)',
    criticality VARCHAR(16) NOT NULL COMMENT '중요도 (MISSION_CRITICAL/IMPORTANT/NORMAL)',
    contact_emails VARCHAR(2000) COMMENT '연락 이메일 목록 (콤마 구분)',
    webhook_url VARCHAR(500) COMMENT '통지용 Webhook URL',
    slack_channel VARCHAR(200) COMMENT '통지용 Slack 채널',
    auto_detected BOOLEAN NOT NULL COMMENT '쿼리 로그 기반 자동 탐지 등록 여부',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE (dataset_id, consumer_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS argus_change_referrer (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    cr_id INT NOT NULL COMMENT '변경 요청 ID (argus_change_request(id) 참조, CASCADE)' REFERENCES argus_change_request(id) ON DELETE CASCADE,
    name VARCHAR(200) COMMENT '참조자 표시명 (선택)',
    email VARCHAR(300) COMMENT '참조자 이메일 (EMAIL 채널 대상)',
    channel VARCHAR(16) NOT NULL COMMENT '통지 채널 (EMAIL/SLACK/MATTERMOST)',
    slack_target VARCHAR(200) COMMENT 'Slack/Mattermost 채널 또는 멘션 대상 (선택)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_argus_change_referrer_cr_id ON argus_change_referrer (cr_id);

CREATE TABLE IF NOT EXISTS argus_change_notification_log (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    cr_id INT NOT NULL COMMENT '변경 요청 ID (argus_change_request(id) 참조, CASCADE)' REFERENCES argus_change_request(id) ON DELETE CASCADE,
    consumer_id INT COMMENT '통지 대상 소비자 ID (argus_change_consumer(id) 참조, nullable)' REFERENCES argus_change_consumer(id) ON DELETE CASCADE,
    referrer_id INT COMMENT '통지 대상 참조자(CC) ID (argus_change_referrer(id) 참조, nullable)' REFERENCES argus_change_referrer(id) ON DELETE CASCADE,
    recipient VARCHAR(300) COMMENT '수신자 (이메일/채널 대상)',
    channel VARCHAR(32) NOT NULL COMMENT '통지 채널 (EMAIL/SLACK/MATTERMOST/WEBHOOK/IN_APP)',
    stage VARCHAR(16) NOT NULL COMMENT '통지 단계 (SUBMITTED/T_MINUS_30/T_MINUS_7/APPLIED 등)',
    status VARCHAR(16) NOT NULL COMMENT '통지 상태 (PENDING/SENT/DELIVERED/ACKED/FAILED/REJECTED/DEFERRED)',
    sent_at TIMESTAMP COMMENT '발송 시각',
    acked_at TIMESTAMP COMMENT '수신 확인(ACK) 시각',
    ack_comment TEXT COMMENT '수신 확인 코멘트',
    error TEXT COMMENT '발송 실패 오류 메시지',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 데이터셋 이용 신청(TODO-083, design/dataset-access-request-design.md)
CREATE TABLE IF NOT EXISTS argus_access_request (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    req_code VARCHAR(32) NOT NULL UNIQUE COMMENT '신청 코드 (AR-연도-id)',
    dataset_id INT NOT NULL COMMENT '신청 데이터셋 (catalog_datasets(id) 참조)',
    requester VARCHAR(200) NOT NULL COMMENT '신청자 아이디',
    access_level VARCHAR(16) NOT NULL COMMENT '접근 수준 READ/READ_MASKED/EXPORT',
    columns TEXT COMMENT '컬럼 범위 JSON 배열, NULL=전체',
    purpose TEXT NOT NULL COMMENT '이용 목적',
    `usage` VARCHAR(32) NOT NULL COMMENT '사용 방식 ANALYSIS/ETL/DASHBOARD/ML_TRAINING/REPORTING/OTHER',
    consumer_system VARCHAR(200) COMMENT '사용 시스템 이름',
    valid_from DATE NOT NULL COMMENT '이용 시작일',
    valid_until DATE NOT NULL COMMENT '이용 종료일',
    status VARCHAR(16) NOT NULL COMMENT 'SUBMITTED/APPROVING/APPROVED/REJECTED/CANCELLED',
    renew_of_grant_id INT COMMENT '연장 신청이면 원 권한 id',
    sensitivity_snapshot VARCHAR(20) COMMENT '신청 시점 민감도(결재선 근거)',
    excluded_approvers TEXT COMMENT '결재 후보에서 뺀 사람 JSON [{name, reason}]',
    workflow_id VARCHAR(200) COMMENT 'Temporal 워크플로우 ID',
    decided_at TIMESTAMP NULL COMMENT '결재 종료 시각',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    INDEX ix_access_request_dataset (dataset_id, status),
    INDEX ix_access_request_requester (requester, status),
    FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='데이터셋 이용 신청 — 목적·수준·기간과 결재 상태';

CREATE TABLE IF NOT EXISTS argus_access_approval_step (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    request_id INT NOT NULL COMMENT '이용 신청 (argus_access_request(id) 참조)',
    step_order INT NOT NULL COMMENT '결재 단계 순서 (1부터)',
    role VARCHAR(32) NOT NULL COMMENT 'OWNER/STEWARD/SECURITY/ADMIN',
    candidates TEXT NOT NULL COMMENT '결재 후보 아이디 JSON 배열',
    quorum VARCHAR(8) NOT NULL DEFAULT 'ANY' COMMENT 'ANY(한 명) — ALL 은 예약',
    decision VARCHAR(16) NOT NULL DEFAULT 'PENDING' COMMENT 'PENDING/APPROVED/CONDITIONAL/REJECTED/TIMEOUT',
    decided_by VARCHAR(200) COMMENT '결정한 사람',
    comment TEXT COMMENT '의견 · 반려 사유',
    conditions TEXT COMMENT '조건부 승인 내용 JSON',
    due_at TIMESTAMP NULL COMMENT '단계 처리 기한',
    decided_at TIMESTAMP NULL COMMENT '결정 시각',
    UNIQUE (request_id, step_order),
    FOREIGN KEY (request_id) REFERENCES argus_access_request(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='이용 신청 결재 단계';

CREATE TABLE IF NOT EXISTS argus_dataset_grant (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '데이터셋 (catalog_datasets(id) 참조)',
    grantee VARCHAR(200) NOT NULL COMMENT '권한 받은 사용자 아이디',
    access_level VARCHAR(16) NOT NULL COMMENT 'READ/READ_MASKED/EXPORT',
    columns TEXT COMMENT '컬럼 범위 JSON 배열, NULL=전체',
    valid_from DATE NOT NULL COMMENT '시작일',
    valid_until DATE NOT NULL COMMENT '종료일',
    status VARCHAR(24) NOT NULL COMMENT 'PENDING_FULFILLMENT/ACTIVE/EXPIRED/REVOKED',
    request_id INT COMMENT '근거 신청 (argus_access_request(id) 참조)',
    consumer_id INT COMMENT '자동 등록한 소비자 (argus_change_consumer(id) 참조)',
    fulfilled_by VARCHAR(200) COMMENT '이행 완료 표시한 사람',
    fulfilled_at TIMESTAMP NULL COMMENT '이행 완료 시각',
    fulfillment_note TEXT COMMENT '이행 메모',
    revoked_by VARCHAR(200) COMMENT '회수한 사람',
    revoked_at TIMESTAMP NULL COMMENT '회수 시각',
    revoke_reason TEXT COMMENT '회수 사유',
    revoke_confirmed_by VARCHAR(200) COMMENT '원천 권한 회수 확인한 사람',
    revoke_confirmed_at TIMESTAMP NULL COMMENT '원천 권한 회수 확인 시각',
    expiry_notice VARCHAR(8) COMMENT '보낸 만료 예정 알림 단계 D7/D1',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    INDEX ix_grant_lookup (grantee, dataset_id, status),
    FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    FOREIGN KEY (request_id) REFERENCES argus_access_request(id) ON DELETE SET NULL,
    FOREIGN KEY (consumer_id) REFERENCES argus_change_consumer(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='데이터셋 이용 권한 대장';
ALTER TABLE argus_dataset_grant ADD COLUMN IF NOT EXISTS revoke_confirmed_by VARCHAR(200) COMMENT '원천 권한 회수 확인한 사람';
ALTER TABLE argus_dataset_grant ADD COLUMN IF NOT EXISTS revoke_confirmed_at TIMESTAMP NULL COMMENT '원천 권한 회수 확인 시각';
ALTER TABLE argus_dataset_grant ADD COLUMN IF NOT EXISTS expiry_notice VARCHAR(8) COMMENT '보낸 만료 예정 알림 단계 D7/D1';


CREATE TABLE IF NOT EXISTS argus_permissions (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    kind VARCHAR(10) NOT NULL COMMENT '권한 유형 (MENU/FEATURE/MENU_VIEW 메뉴 보기 전용/ROLE 사용자 정의 역할의 기반 역할)',
    perm_key VARCHAR(100) NOT NULL COMMENT '메뉴/기능 key (프런트 레지스트리와 일치), ROLE 이면 사용자 정의 역할 ID',
    role_id VARCHAR(50) NOT NULL COMMENT '허용 대상 역할 ID (argus-superuser/argus-user/사용자 정의 역할, __none__ 은 관리자 전용), ROLE 이면 기반 역할',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE (kind, perm_key, role_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_ai_agent_status_history (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    agent_id INT NOT NULL COMMENT '대상 에이전트 (catalog_ai_agents(id) 참조, 삭제 시 CASCADE)' REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    from_status VARCHAR(20) COMMENT '변경 전 상태 (draft/staging/active/blocked/deprecated/retired)',
    to_status VARCHAR(20) NOT NULL COMMENT '변경 후 상태 (draft/staging/active/blocked/deprecated/retired)',
    note TEXT COMMENT '상태 변경 사유·메모',
    changed_by VARCHAR(200) COMMENT '상태를 변경한 사용자',
    changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '상태 변경 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_status_history_agent_id ON catalog_ai_agent_status_history (agent_id);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_status_history_changed_at ON catalog_ai_agent_status_history (changed_at);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_discoveries (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(255) NOT NULL UNIQUE COMMENT '실행 환경이 보낸 에이전트 이름(카탈로그 미등록)',
    first_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '처음 발견 시각',
    last_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '마지막 발견 시각',
    seen_count INT NOT NULL DEFAULT 1 COMMENT '발견 횟수(전체)',
    invocation_count INT NOT NULL DEFAULT 0 COMMENT '호출 기록으로 발견된 횟수',
    hook_event_count INT NOT NULL DEFAULT 0 COMMENT '정책 판정 기록으로 발견된 횟수',
    reported_by VARCHAR(200) COMMENT '마지막으로 보낸 계정',
    last_consumer VARCHAR(200) COMMENT '마지막 호출자',
    status VARCHAR(20) NOT NULL DEFAULT 'new' COMMENT 'new / ignored / registered',
    agent_id INT COMMENT '등록된 에이전트 (catalog_ai_agents(id) 참조, 삭제 시 NULL)' REFERENCES catalog_ai_agents(id) ON DELETE SET NULL,
    status_changed_by VARCHAR(200) COMMENT '상태를 바꾼 사용자',
    status_changed_at TIMESTAMP NULL COMMENT '상태 변경 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_discoveries_status ON catalog_ai_agent_discoveries (status);
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_discoveries_last_seen_at ON catalog_ai_agent_discoveries (last_seen_at);
-- 24시간 새 이름 상한 검사
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_discoveries_first_seen_at ON catalog_ai_agent_discoveries (first_seen_at);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_views (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(100) NOT NULL COMMENT '보기 이름',
    owner_sub VARCHAR(100) NOT NULL COMMENT '만든 사람(토큰 sub)',
    owner_name VARCHAR(200) COMMENT '만든 사람 이름(표시용)',
    shared BOOLEAN NOT NULL DEFAULT FALSE COMMENT '공유 여부(모두에게 보임)',
    query JSON NOT NULL COMMENT '목록 질의 값(필터·정렬)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agent_views_owner_sub ON catalog_ai_agent_views (owner_sub);

CREATE TABLE IF NOT EXISTS catalog_apis (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(255) NOT NULL UNIQUE COMMENT 'API 고유 이름 (unique)',
    urn VARCHAR(500) NOT NULL UNIQUE COMMENT 'API URN urn:argus:api:{name} (unique)',
    display_name VARCHAR(255) COMMENT '화면 표시명',
    description TEXT COMMENT 'API 설명',
    version VARCHAR(50) NOT NULL COMMENT 'API 버전 (기본 1.0.0)',
    status VARCHAR(20) NOT NULL COMMENT '상태 (draft/published/deprecated/retired)',
    owner_email VARCHAR(200) COMMENT '소유자 이메일',
    department VARCHAR(200) COMMENT '담당 부서',
    category VARCHAR(100) COMMENT '분류 카테고리',
    protocol VARCHAR(30) COMMENT '프로토콜 (REST/GraphQL/gRPC/AsyncAPI)',
    source VARCHAR(10) NOT NULL COMMENT '엔드포인트 출처 (spec=스펙 파싱/manual=수동 등록)',
    spec_format VARCHAR(20) COMMENT '스펙 형식 (openapi2/openapi3/asyncapi 등)',
    base_url VARCHAR(1000) COMMENT '대표 서버 기본 base URL',
    base_url_overridden VARCHAR(5) COMMENT 'Base URL 수동 지정 여부 (true 면 스펙이 덮어쓰지 않음)',
    contract_text TEXT COMMENT '계약/스키마 문서 원문 (SDL/WSDL/.proto/AsyncAPI 등)',
    contract_url VARCHAR(1000) COMMENT '계약/스키마 문서 URL',
    certification VARCHAR(20) COMMENT '인증 상태',
    tier VARCHAR(20) COMMENT '등급 tier',
    tags JSON COMMENT '태그 목록 (list[str])',
    note TEXT COMMENT '비고/메모',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    created_by VARCHAR(200) COMMENT '생성자',
    updated_by VARCHAR(200) COMMENT '수정자'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_api_alerts (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    api_id INT NOT NULL COMMENT '대상 API (catalog_apis(id) 참조, CASCADE)' REFERENCES catalog_apis(id) ON DELETE CASCADE,
    from_spec_id INT COMMENT '변경 전 current 스펙 ID',
    to_spec_id INT COMMENT '새로 업로드된 스펙 ID',
    from_version VARCHAR(50) COMMENT '변경 전 스펙 버전',
    to_version VARCHAR(50) COMMENT '변경 후 스펙 버전',
    severity VARCHAR(16) NOT NULL COMMENT '심각도 (BREAKING)',
    breaking_count INT NOT NULL COMMENT '감지된 Breaking 변경 건수',
    summary VARCHAR(500) NOT NULL COMMENT '변경 요약 (한 줄)',
    detail TEXT COMMENT '변경 상세 (JSON: removed/changed)',
    status VARCHAR(20) NOT NULL COMMENT '처리 상태 (OPEN/ACKNOWLEDGED)',
    created_by VARCHAR(200) COMMENT '알림 생성자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    acknowledged_by VARCHAR(200) COMMENT '확인 처리자',
    acknowledged_at TIMESTAMP COMMENT '확인 처리 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_api_alerts_api_id ON catalog_api_alerts (api_id);
CREATE INDEX IF NOT EXISTS ix_catalog_api_alerts_created_at ON catalog_api_alerts (created_at);

CREATE TABLE IF NOT EXISTS catalog_api_credentials (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    api_id INT NOT NULL COMMENT '대상 API (catalog_apis(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_apis(id) ON DELETE CASCADE,
    scheme_name VARCHAR(100) COMMENT '연결된 보안 스킴 키 (있으면)',
    label VARCHAR(200) NOT NULL COMMENT '자격증명 표시 이름',
    type VARCHAR(30) NOT NULL COMMENT '인증 방식 (apiKey/bearer/basic/oauth2)',
    secret TEXT NOT NULL COMMENT '암호화된 시크릿 JSON (Fernet)',
    created_by VARCHAR(200) COMMENT '생성자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_api_credentials_api_id ON catalog_api_credentials (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_endpoints (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    api_id INT NOT NULL COMMENT '소속 API (catalog_apis(id) 참조, CASCADE 삭제)' REFERENCES catalog_apis(id) ON DELETE CASCADE,
    method VARCHAR(40) NOT NULL COMMENT '오퍼레이션 유형 (REST: GET/POST 등, GraphQL: query/mutation, gRPC: unary 등)',
    path VARCHAR(1000) NOT NULL COMMENT '오퍼레이션 식별자 (REST: 경로, GraphQL: 이름, gRPC: Service.Method)',
    operation_id VARCHAR(255) COMMENT '오퍼레이션 고유 ID (operationId)',
    summary TEXT COMMENT '오퍼레이션 요약',
    description TEXT COMMENT '오퍼레이션 상세 설명',
    tags JSON COMMENT '분류 태그 목록 (list[str], JSON)',
    parameters JSON COMMENT '인자/파라미터 정의 목록 (list[dict], JSON)',
    request_body JSON COMMENT '요청/입력 스키마 (dict, JSON)',
    responses JSON COMMENT '응답/출력 정의 (dict, JSON)',
    security JSON COMMENT '보안 요구 사항 목록 (list, JSON)',
    extra JSON COMMENT '프로토콜별 추가 속성 (soap_action/grpc 메시지/graphql 반환타입 등, JSON)',
    sort_order INT COMMENT '표시 정렬 순서'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_api_endpoints_api_id ON catalog_api_endpoints (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_favorites (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    user_key VARCHAR(200) NOT NULL COMMENT '즐겨찾기 소유 사용자 식별자 (username 또는 email)',
    api_id INT NOT NULL COMMENT '대상 API (catalog_apis(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_apis(id) ON DELETE CASCADE,
    method VARCHAR(10) NOT NULL COMMENT '엔드포인트 HTTP 메서드 (GET/POST/PUT/DELETE 등)',
    path VARCHAR(2000) NOT NULL COMMENT '엔드포인트 경로',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE (user_key, api_id, method, path)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_api_favorites_api_id ON catalog_api_favorites (api_id);
CREATE INDEX IF NOT EXISTS ix_catalog_api_favorites_user_key ON catalog_api_favorites (user_key);

CREATE TABLE IF NOT EXISTS catalog_api_invocations (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    api_id INT NOT NULL COMMENT '호출된 API (catalog_apis(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_apis(id) ON DELETE CASCADE,
    method VARCHAR(10) NOT NULL COMMENT 'HTTP 메서드 (GET/POST/PUT/DELETE 등)',
    url VARCHAR(2000) NOT NULL COMMENT '실제 호출된 요청 URL',
    status_code INT NOT NULL COMMENT 'HTTP 응답 상태 코드 (0=네트워크/예외)',
    ok VARCHAR(5) NOT NULL COMMENT '성공 여부 문자열 (2xx/3xx면 true)',
    latency_ms INT NOT NULL COMMENT '응답 지연(ms)',
    error TEXT COMMENT '오류 메시지 (실패 시)',
    called_by VARCHAR(200) COMMENT '호출 사용자 (username 또는 email)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    endpoint_method VARCHAR(10) COMMENT '엔드포인트 템플릿 메서드',
    endpoint_path VARCHAR(2000) COMMENT '엔드포인트 템플릿 경로 (파라미터 치환 전)',
    request_input JSON COMMENT '입력 파라미터 이력 (path/query/headers(마스킹)/body JSON)'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_api_invocations_api_id ON catalog_api_invocations (api_id);
CREATE INDEX IF NOT EXISTS ix_catalog_api_invocations_created_at ON catalog_api_invocations (created_at);
-- 관측 탭 집계(API·기간 조건) 용 복합 인덱스
CREATE INDEX IF NOT EXISTS ix_catalog_api_invocations_api_created ON catalog_api_invocations (api_id, created_at);
-- 엔드포인트별 호출 이력(API·메서드 조건, 최근 순) 용 복합 인덱스 — endpoint_path(VARCHAR 2000)는 길이 한도로 제외
CREATE INDEX IF NOT EXISTS ix_catalog_api_invocations_api_endpoint ON catalog_api_invocations (api_id, endpoint_method, id);

CREATE TABLE IF NOT EXISTS catalog_api_lineage (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    api_id INT NOT NULL COMMENT '대상 API (catalog_apis(id) 참조, CASCADE)' REFERENCES catalog_apis(id) ON DELETE CASCADE,
    relation VARCHAR(20) NOT NULL COMMENT '관계 유형 (provides/consumes/depends_on)',
    target_type VARCHAR(20) NOT NULL COMMENT '대상 종류 (api/dataset/model/agent/system)',
    target_ref VARCHAR(300) NOT NULL COMMENT '대상 식별자 (이름/URN/외부 참조)',
    target_label VARCHAR(300) COMMENT '대상 표시명 (선택)',
    note TEXT COMMENT '부가 설명 메모',
    created_by VARCHAR(200) COMMENT '생성자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE (api_id, relation, target_type, target_ref)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_api_lineage_api_id ON catalog_api_lineage (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_security_schemes (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    api_id INT NOT NULL COMMENT '소속 API (catalog_apis(id) 참조, CASCADE)' REFERENCES catalog_apis(id) ON DELETE CASCADE,
    scheme_name VARCHAR(100) NOT NULL COMMENT '스펙상 보안 스킴 키 이름',
    type VARCHAR(30) COMMENT '인증 방식 (apiKey/oauth2/http/openIdConnect/mutualTLS)',
    config JSON COMMENT '스킴 상세 설정 JSON (in/name/scheme/flows 등)'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_api_security_schemes_api_id ON catalog_api_security_schemes (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_servers (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    api_id INT NOT NULL COMMENT '소속 API (catalog_apis(id) 참조, CASCADE)' REFERENCES catalog_apis(id) ON DELETE CASCADE,
    url VARCHAR(1000) NOT NULL COMMENT '서버 base URL',
    description VARCHAR(500) COMMENT '서버 설명',
    env VARCHAR(20) COMMENT '배포 환경 (PROD/STAGING/DEV, 선택)'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_api_servers_api_id ON catalog_api_servers (api_id);

CREATE TABLE IF NOT EXISTS catalog_api_specs (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    api_id INT NOT NULL COMMENT '소속 API (catalog_apis(id) 참조, CASCADE 삭제)' REFERENCES catalog_apis(id) ON DELETE CASCADE,
    version VARCHAR(50) NOT NULL COMMENT '스펙 버전 (api_id별 UNIQUE)',
    format VARCHAR(20) COMMENT '스펙 포맷 (openapi2/openapi3 등)',
    raw MEDIUMTEXT COMMENT '원본 스펙 텍스트 (JSON/YAML 정규화 JSON, 최대 16MB — apis.max_spec_bytes 기본 10MiB)',
    parsed JSON COMMENT '파싱 요약 (info/servers/securitySchemes 등)',
    source_url VARCHAR(1000) COMMENT '스펙 원본 URL',
    is_current VARCHAR(5) NOT NULL DEFAULT 'true' COMMENT '현재 버전 여부 (문자열 ''true''/''false'')',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    created_by VARCHAR(200) COMMENT '생성자',
    UNIQUE (api_id, version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_api_specs_api_id ON catalog_api_specs (api_id);
-- TEXT(64KB)였던 기존 DB 를 MEDIUMTEXT 로 (DEF-API-003, 이미 MEDIUMTEXT 면 변화 없음)
ALTER TABLE catalog_api_specs MODIFY COLUMN raw MEDIUMTEXT COMMENT '원본 스펙 텍스트 (JSON/YAML 정규화 JSON, 최대 16MB — apis.max_spec_bytes 기본 10MiB)';

CREATE TABLE IF NOT EXISTS catalog_api_status_history (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    api_id INT NOT NULL COMMENT '대상 API (catalog_apis(id) 참조, CASCADE 삭제)' REFERENCES catalog_apis(id) ON DELETE CASCADE,
    from_status VARCHAR(20) COMMENT '변경 전 상태 (draft/published/deprecated/retired)',
    to_status VARCHAR(20) NOT NULL COMMENT '변경 후 상태 (draft/published/deprecated/retired)',
    note TEXT COMMENT '변경 사유·비고 메모',
    changed_by VARCHAR(200) COMMENT '상태를 변경한 사용자',
    changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '상태 변경 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_api_status_history_changed_at ON catalog_api_status_history (changed_at);
CREATE INDEX IF NOT EXISTS ix_catalog_api_status_history_api_id ON catalog_api_status_history (api_id);

CREATE TABLE IF NOT EXISTS catalog_taxonomies (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    code VARCHAR(100) UNIQUE COMMENT '분류체계 slug 코드 (자동 생성, 고유)',
    name VARCHAR(200) NOT NULL UNIQUE COMMENT '분류체계 이름 (예: 업무 도메인, 데이터 등급, 고유)',
    description TEXT COMMENT '분류체계 상세 설명',
    sort_order INT NOT NULL COMMENT '형제 분류체계 정렬 순서',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS catalog_categories (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    taxonomy_id INT NOT NULL COMMENT '소속 분류체계 (catalog_taxonomies(id) 참조, CASCADE)' REFERENCES catalog_taxonomies(id) ON DELETE CASCADE,
    parent_id INT COMMENT '상위 분류 노드 (catalog_categories(id) 참조, NULL=루트)' REFERENCES catalog_categories(id) ON DELETE RESTRICT,
    code VARCHAR(100) COMMENT '분류 코드/slug (선택)',
    name VARCHAR(200) NOT NULL COMMENT '분류 노드 이름',
    description TEXT COMMENT '분류 노드 설명',
    sort_order INT NOT NULL COMMENT '형제 노드 간 정렬 순서',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE (taxonomy_id, parent_id, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_categories_taxonomy_id ON catalog_categories (taxonomy_id);
CREATE INDEX IF NOT EXISTS ix_catalog_categories_parent_id ON catalog_categories (parent_id);

CREATE TABLE IF NOT EXISTS catalog_dataset_categories (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '데이터셋 ID (catalog_datasets(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    category_id INT NOT NULL COMMENT '분류 노드 ID (catalog_categories(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_categories(id) ON DELETE CASCADE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE (dataset_id, category_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_categories_category_id ON catalog_dataset_categories (category_id);
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_categories_dataset_id ON catalog_dataset_categories (dataset_id);

CREATE TABLE IF NOT EXISTS catalog_organizations (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    code VARCHAR(100) UNIQUE COMMENT 'URL/외부참조용 slug (고유, 자동 생성)',
    name VARCHAR(200) NOT NULL COMMENT '조직 이름 (동일 부모 내 중복 불가)',
    parent_id INT COMMENT '상위 조직 ID (catalog_organizations(id) 참조, NULL=루트)' REFERENCES catalog_organizations(id) ON DELETE RESTRICT,
    description TEXT COMMENT '조직 상세 설명',
    sort_order INT NOT NULL COMMENT '같은 부모 내 형제 정렬 순서',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE (parent_id, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_organizations_parent_id ON catalog_organizations (parent_id);

CREATE TABLE IF NOT EXISTS catalog_systems (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    code VARCHAR(100) UNIQUE COMMENT '시스템 고유 코드 (전역 unique)',
    name VARCHAR(200) NOT NULL COMMENT '시스템 이름 (org_id 내 unique)',
    org_id INT COMMENT '소속 조직 catalog_organizations(id) 참조 (NULL=미분류)' REFERENCES catalog_organizations(id) ON DELETE RESTRICT,
    summary VARCHAR(200) COMMENT '한 줄 요약',
    description TEXT COMMENT '상세 설명',
    owner VARCHAR(200) COMMENT '담당자',
    status VARCHAR(20) NOT NULL COMMENT '상태 (ACTIVE/INACTIVE/DEPRECATED)',
    sort_order INT NOT NULL COMMENT '표시 정렬 순서',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE (org_id, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX IF NOT EXISTS ix_catalog_systems_org_id ON catalog_systems (org_id);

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
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS last_applied_at TIMESTAMP NULL;
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS last_applied_by VARCHAR(200);
ALTER TABLE catalog_dataset_schemas ADD COLUMN IF NOT EXISTS display_name VARCHAR(255);
ALTER TABLE catalog_dataset_schemas ADD COLUMN IF NOT EXISTS pii_type VARCHAR(50);
ALTER TABLE catalog_datasources ADD COLUMN IF NOT EXISTS system_id INT REFERENCES catalog_systems(id) ON DELETE SET NULL;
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
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS last_ingested_at TIMESTAMP;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS retention_days INT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS purge_days INT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS data_category VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS data_format VARCHAR(30);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS compression VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS encoding VARCHAR(30);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS row_count BIGINT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS byte_size BIGINT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS file_count INT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS sensitivity VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS contains_pii VARCHAR(5);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS pii_fields TEXT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS compliance_tags VARCHAR(255);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS tier VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS certification VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS steward VARCHAR(255);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS view_count INT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS query_count INT;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS last_accessed_at TIMESTAMP;
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS quality_score DECIMAL(5,1);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS quality_status VARCHAR(20);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS show_quality_score VARCHAR(5);
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS note TEXT;

-- 품질 점수를 소수 한 자리로(TODO-156) — 정수(INT)로 만든 기존 설치를 바꾸고, 정수로 반올림해 둔 값을
-- 최신 점수 기록(catalog_quality_score)의 값으로 다시 채운다. MODIFY COLUMN 은 같은 정의면 그대로 두므로
-- 여러 번 실행해도 안전하다(이 컬럼에는 COMMENT 가 없어 잃는 정의도 없다).
ALTER TABLE catalog_datasets MODIFY COLUMN quality_score DECIMAL(5,1) NULL;
UPDATE catalog_datasets SET quality_score = (
    SELECT s.score FROM catalog_quality_score s WHERE s.dataset_id = catalog_datasets.id
    ORDER BY s.scored_at DESC, s.id DESC LIMIT 1)
WHERE quality_score IS NOT NULL
  AND EXISTS (SELECT 1 FROM catalog_quality_score s WHERE s.dataset_id = catalog_datasets.id);

-- 추가 테이블 주석
ALTER TABLE argus_change_approval_step COMMENT = '변경 요청(CR)의 결재 단계별 처리 이력을 저장';
ALTER TABLE argus_change_consumer COMMENT = '데이터셋별 소비자(시스템/조직) 등록부 — 스키마 변경 시 통지 대상 기준';
ALTER TABLE argus_change_notification_log COMMENT = '변경 요청에 대한 다운스트림 소비자·참조자별 통지 발송 및 ACK 기록';
ALTER TABLE argus_change_referrer COMMENT = '변경 요청(CR)의 참조자(CC) — 결재권 없이 통지만 받는 대상';
ALTER TABLE argus_change_request COMMENT = '스키마 변경 요청(CR) 마스터 — 결재 흐름의 중심 엔티티';
ALTER TABLE argus_permissions COMMENT = '역할별 메뉴/기능 허용 권한 매트릭스 (open-by-default 정책)';
ALTER TABLE catalog_ai_agent_evals COMMENT = 'AI 에이전트 평가 결과 (정확도/성공률/환각/안전 등 지표별 측정값)';
ALTER TABLE catalog_ai_agent_hook_events COMMENT = '외부 Execution Plane이 보고한 정책 집행 훅 이벤트 감사 로그(egress 차단/PII 마스킹/HITL 등)';
ALTER TABLE catalog_ai_agent_invocation_log COMMENT = '에이전트 호출 미터링 원장 (호출별 토큰·비용·지연·성공여부 텔레메트리)';
ALTER TABLE catalog_ai_agent_invocation_daily COMMENT = '에이전트 호출 미터링 일 단위 누적 ((에이전트, 일(UTC), 소비자)별 합계)';
ALTER TABLE catalog_ai_agent_invocation_latency COMMENT = '에이전트 호출 지연 히스토그램 일 단위 누적 ((에이전트, 일, 구간)별 호출 수)';
ALTER TABLE catalog_ai_agent_metering_state COMMENT = '에이전트 미터링 작업 상태 (일괄 집계 진행 위치·관측 캐시 갱신 기준)';
ALTER TABLE catalog_policy_epoch COMMENT = '정책 번들 변경 세대 (정책에 영향을 주는 변경이 커밋될 때마다 1 증가)';
ALTER TABLE catalog_ai_agent_lineage COMMENT = 'AI 에이전트의 에이전트/모델/데이터셋 의존 관계(리니지)를 저장';
ALTER TABLE catalog_ai_agent_mcp_servers COMMENT = 'AI 에이전트가 연결한 MCP(Model Context Protocol) 서버 목록';
ALTER TABLE catalog_ai_agent_status_history COMMENT = 'AI 에이전트의 상태 변경 이력 (자동 기록)';
ALTER TABLE catalog_ai_agent_tools COMMENT = 'AI 에이전트가 자율 판단으로 호출 가능한 도구와 호출 스키마 목록';
ALTER TABLE catalog_ai_agent_versions COMMENT = 'AI 에이전트 사양 버전 이력 (system_prompt 스냅샷·changelog 보관, 롤백/감사용)';
ALTER TABLE catalog_ai_agents COMMENT = '등록된 AI 에이전트 메인 엔티티 (식별/모델/실행/인터페이스/거버넌스/관측 메타데이터)';
ALTER TABLE catalog_api_alerts COMMENT = 'API 스펙 업로드 시 Breaking 변경 감지로 자동 생성되는 알림';
ALTER TABLE catalog_api_credentials COMMENT = 'API 호출용 자격증명 저장 (시크릿은 Fernet 암호화, Try-it 콘솔에서 서버가 복호화해 주입)';
ALTER TABLE catalog_api_endpoints COMMENT = 'API 엔드포인트(오퍼레이션) — 메서드/경로/요청·응답 스키마/보안 정의';
ALTER TABLE catalog_api_favorites COMMENT = '사용자별 API 엔드포인트 즐겨찾기 (method+path 로 식별해 스펙 재업로드에도 유지)';
ALTER TABLE catalog_api_invocations COMMENT = 'Try-it 콘솔(프록시) API 호출 로그 — 사용량 관측·미터링·입력 이력';
ALTER TABLE catalog_api_lineage COMMENT = 'API의 제공/소비/의존 리니지 엣지(관계) 저장';
ALTER TABLE catalog_api_security_schemes COMMENT = 'API의 인증 스킴 정의(OpenAPI securitySchemes) 저장';
ALTER TABLE catalog_api_servers COMMENT = 'API별 서버/환경(base URL) 목록 — OpenAPI servers 항목';
ALTER TABLE catalog_api_specs COMMENT = 'API 스펙 버전 이력 (원본 raw 텍스트 + 파싱 요약 결과 저장)';
ALTER TABLE catalog_api_status_history COMMENT = 'API 상태 전이 이력 — 상태 변경 시 자동 기록';
ALTER TABLE catalog_apis COMMENT = '등록된 API 메인 엔티티 (식별/소유/분류/상태/버전/스펙 출처)';
ALTER TABLE catalog_categories COMMENT = '분류체계(taxonomy) 내부의 분류 노드 — 자기참조 트리 구조';
ALTER TABLE catalog_dataset_categories COMMENT = '데이터셋과 분류 노드의 N:M 매핑 테이블';
ALTER TABLE catalog_entity_embeddings COMMENT = '비-데이터셋 카탈로그 엔티티(용어집/AI Agent/API)의 시맨틱 검색용 벡터 임베딩 저장';
ALTER TABLE catalog_organizations COMMENT = '조직 계층(부서/팀) 트리를 저장하는 마스터 테이블';
ALTER TABLE catalog_systems COMMENT = '조직이 운영하는 데이터 소스 묶음(시스템/앱/서비스 배포) 정의';
ALTER TABLE catalog_taxonomies COMMENT = '분류체계(scheme) — 이름 붙은 분류 트리의 루트 정의';


-- ===========================================================================
-- Federation (카탈로그 페더레이션) — 연합 대상 peer 인스턴스 레지스트리
-- ===========================================================================

CREATE TABLE IF NOT EXISTS federation_instances (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    instance_key VARCHAR(64) NOT NULL UNIQUE COMMENT '허브 내 peer 식별 키 (페더레이션 참조 키 앞부분)',
    name VARCHAR(200) NOT NULL COMMENT '표시용 이름',
    base_url VARCHAR(500) NOT NULL COMMENT 'peer base URL (예: https://catalog.team-a.internal)',
    auth_token TEXT COMMENT 'peer 호출용 서비스 토큰(선택). Phase 1 에서 암호화 전환 예정',
    mode VARCHAR(20) NOT NULL DEFAULT 'LIVE' COMMENT '연합 모드 (HARVEST/LIVE/HYBRID)',
    sync_interval_sec INT NOT NULL DEFAULT 900 COMMENT 'HARVEST 동기화 주기(초) — 후속 단계 사용',
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE' COMMENT '상태 (ACTIVE=연합검색 포함 / PAUSED=제외)',
    display_fields TEXT COMMENT '소비자(허브) 표시 선택 — 화면에 표시할 capability 키 JSON 배열(NULL=전부)',
    description TEXT COMMENT '설명',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='연합(federation) 대상 peer Argus Catalog 인스턴스 레지스트리';

-- 기존 배포(컬럼이 없던 DB)도 멱등하게 수렴
ALTER TABLE federation_instances ADD COLUMN IF NOT EXISTS display_fields TEXT
    COMMENT '소비자(허브) 표시 선택 — 화면에 표시할 capability 키 JSON 배열(NULL=전부)';


-- ===========================================================================
-- Federation HARVEST 미러 — peer 메타데이터 로컬 복제 + 허브 모델 재임베딩
--   임베딩 컬럼은 pgvector 미지원으로 TEXT fallback (시맨틱 검색은 PostgreSQL 한정).
-- ===========================================================================

CREATE TABLE IF NOT EXISTS federation_datasets (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    instance_id INT NOT NULL COMMENT 'peer 인스턴스 federation_instances(id) 참조, CASCADE' REFERENCES federation_instances(id) ON DELETE CASCADE,
    remote_urn VARCHAR(500) NOT NULL COMMENT 'peer 내부 URN',
    federated_urn VARCHAR(600) NOT NULL UNIQUE COMMENT '페더레이션 참조 키 ({instance_key}::{remote_urn})',
    name VARCHAR(255) NOT NULL COMMENT '데이터셋 물리명(예: sakila.actor)',
    display_name VARCHAR(255) COMMENT '데이터셋 논리명(예: 배우) — 없으면 NULL',
    datasource_name VARCHAR(200) COMMENT '데이터소스 이름',
    datasource_type VARCHAR(100) COMMENT '데이터소스 유형',
    summary VARCHAR(200) COMMENT '한 줄 요약',
    description TEXT COMMENT '설명',
    qualified_name VARCHAR(500) COMMENT '정규화 이름',
    origin VARCHAR(50) COMMENT '환경(DEV/STAGING/PROD)',
    field_count INT NOT NULL DEFAULT 0 COMMENT 'peer 측 스키마 컬럼 개수(가져오기 시점)',
    has_sample BOOLEAN NOT NULL DEFAULT false COMMENT '미러 샘플 데이터 보유 여부(federation/samples)',
    source_text TEXT COMMENT '재임베딩 변경 감지용 원본 텍스트',
    remote_created_at TIMESTAMP NULL COMMENT 'peer 측 등록 시각(원본 created_at)',
    remote_updated_at TIMESTAMP NULL COMMENT 'peer 측 최종 수정 시각(증분 동기화 watermark)',
    harvested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '가져온 시각',
    UNIQUE (instance_id, remote_urn),
    INDEX ix_federation_datasets_instance (instance_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='HARVEST 로 가져온 peer 데이터셋 로컬 미러 (read-only)';
-- 기존 배포(컬럼이 없던 DB)도 멱등하게 수렴
ALTER TABLE federation_datasets ADD COLUMN IF NOT EXISTS display_name VARCHAR(255) COMMENT '데이터셋 논리명(예: 배우)';
ALTER TABLE federation_datasets ADD COLUMN IF NOT EXISTS field_count INT NOT NULL DEFAULT 0 COMMENT 'peer 측 스키마 컬럼 개수(가져오기 시점)';
ALTER TABLE federation_datasets ADD COLUMN IF NOT EXISTS has_sample BOOLEAN NOT NULL DEFAULT false COMMENT '미러 샘플 데이터 보유 여부(federation/samples)';
ALTER TABLE federation_datasets ADD COLUMN IF NOT EXISTS remote_created_at TIMESTAMP NULL COMMENT 'peer 측 등록 시각(원본 created_at)';
ALTER TABLE federation_datasets ADD COLUMN IF NOT EXISTS distributions TEXT NULL COMMENT '배포본 목록 JSON 배열(로컬 배포본 칸만, 검사 통과분, TODO-096) — peer 비노출·허브 표시 해제면 NULL';

CREATE TABLE IF NOT EXISTS federation_dataset_embeddings (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    federation_dataset_id INT NOT NULL UNIQUE COMMENT '미러 데이터셋 federation_datasets(id) 참조, CASCADE' REFERENCES federation_datasets(id) ON DELETE CASCADE,
    embedding TEXT NOT NULL COMMENT '임베딩 벡터 (pgvector, 384차원 — MariaDB 는 TEXT fallback)',
    source_text TEXT NOT NULL COMMENT '임베딩 원본 텍스트',
    model_name VARCHAR(200) NOT NULL COMMENT '임베딩 모델명',
    provider VARCHAR(50) NOT NULL COMMENT '임베딩 제공자',
    dimension INT NOT NULL DEFAULT 384 COMMENT '벡터 차원',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='HARVEST 미러 데이터셋의 허브 모델 재임베딩';

CREATE TABLE IF NOT EXISTS federation_sync_runs (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    instance_id INT NOT NULL COMMENT 'peer 인스턴스 federation_instances(id) 참조, CASCADE' REFERENCES federation_instances(id) ON DELETE CASCADE,
    status VARCHAR(20) NOT NULL DEFAULT 'RUNNING' COMMENT '상태 (RUNNING/SUCCESS/FAILED)',
    datasets_total INT NOT NULL DEFAULT 0 COMMENT 'peer 가 보고한 전체 데이터셋 수(진행률 표시용)',
    datasets_seen INT NOT NULL DEFAULT 0 COMMENT '가져올 때 관측한 데이터셋 수',
    datasets_upserted INT NOT NULL DEFAULT 0 COMMENT 'upsert 한 데이터셋 수',
    datasets_embedded INT NOT NULL DEFAULT 0 COMMENT '재임베딩한 데이터셋 수',
    datasets_pruned INT NOT NULL DEFAULT 0 COMMENT '정리(prune)한 데이터셋 수',
    phase VARCHAR(20) NOT NULL DEFAULT 'FETCH' COMMENT '현재 단계 (FETCH/EMBED/FINALIZE)',
    phase_done INT NOT NULL DEFAULT 0 COMMENT '현재 단계 진척 분자',
    phase_total INT NOT NULL DEFAULT 0 COMMENT '현재 단계 진척 분모',
    is_full BOOLEAN NOT NULL DEFAULT FALSE COMMENT '전체 동기화(prune 포함) 여부',
    watermark TIMESTAMP NULL COMMENT '다음 증분 동기화 기준 시각(성공 실행에서 관측한 peer updated_at 최댓값)',
    error TEXT COMMENT '실패 사유',
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '시작 시각',
    finished_at TIMESTAMP NULL COMMENT '종료 시각',
    INDEX ix_federation_sync_runs_instance (instance_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='페더레이션 HARVEST 실행 이력 (관측성)';

-- 기존 배포(컬럼이 없던 DB)도 멱등하게 수렴
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS datasets_total INT NOT NULL DEFAULT 0
    COMMENT 'peer 가 보고한 전체 데이터셋 수(진행률 표시용)';
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS phase VARCHAR(20) NOT NULL DEFAULT 'FETCH'
    COMMENT '현재 단계 (FETCH/EMBED/FINALIZE)';
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS phase_done INT NOT NULL DEFAULT 0
    COMMENT '현재 단계 진척 분자';
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS phase_total INT NOT NULL DEFAULT 0
    COMMENT '현재 단계 진척 분모';
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS is_full BOOLEAN NOT NULL DEFAULT FALSE
    COMMENT '전체 동기화(prune 포함) 여부';
ALTER TABLE federation_sync_runs ADD COLUMN IF NOT EXISTS watermark TIMESTAMP NULL
    COMMENT '다음 증분 동기화 기준 시각(성공 실행에서 관측한 peer updated_at 최댓값)';


-- ===========================================================================
-- Federation 리니지 미러 — peer 리니지 엣지(URN→URN) cross-instance stitching
-- ===========================================================================

CREATE TABLE IF NOT EXISTS federation_lineage (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    instance_id INT NOT NULL COMMENT '엣지를 보고한 peer federation_instances(id) 참조, CASCADE' REFERENCES federation_instances(id) ON DELETE CASCADE,
    source_urn VARCHAR(500) NOT NULL COMMENT '원본 데이터셋 URN(peer 내부)',
    target_urn VARCHAR(500) NOT NULL COMMENT '대상 데이터셋 URN(peer 내부)',
    relation_type VARCHAR(32) NOT NULL DEFAULT 'READ_WRITE' COMMENT '관계 유형',
    lineage_source VARCHAR(32) NOT NULL DEFAULT 'QUERY_AGGREGATED' COMMENT '리니지 출처',
    description TEXT COMMENT '설명',
    harvested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '가져온 시각',
    UNIQUE (instance_id, source_urn, target_urn, relation_type),
    INDEX ix_federation_lineage_instance (instance_id),
    INDEX ix_federation_lineage_source (source_urn),
    INDEX ix_federation_lineage_target (target_urn)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='HARVEST 로 가져온 peer 리니지 엣지(URN→URN, cross-instance stitching)';


-- ===========================================================================
-- MCP Server 카탈로그 (design/mcp-server-catalog.md)
--   정의(catalog_mcp_servers) / 배포 인스턴스(catalog_mcp_deployments) 2계층.
--   필드 출처(MCP 표준 / Registry server.json / 서버 설정 / Argus 전용)는
--   backend/app/mcp_servers/origins.py 에서 관리한다.
-- ===========================================================================

CREATE TABLE IF NOT EXISTS catalog_mcp_servers (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(255) NOT NULL UNIQUE COMMENT '카탈로그 이름 (예: hive-mcp)',
    urn VARCHAR(500) NOT NULL UNIQUE COMMENT 'URN urn:argus:mcp:{name}',
    display_name VARCHAR(255) COMMENT 'UI 노출명',
    description TEXT COMMENT '설명 (Registry server.json description)',
    status VARCHAR(20) NOT NULL DEFAULT 'draft' COMMENT '상태 (draft/staging/active/blocked/deprecated/retired)',
    version VARCHAR(50) NOT NULL DEFAULT '0.1.0' COMMENT '정의 버전 (SemVer)',
    owner_email VARCHAR(200) COMMENT '소유자 이메일',
    department VARCHAR(200) COMMENT '소속 부서',
    category VARCHAR(100) COMMENT '분류',
    tags JSON COMMENT '태그 목록',
    provider_type VARCHAR(30) NOT NULL DEFAULT 'community' COMMENT 'internal / vendor / community',
    vendor VARCHAR(200) COMMENT '제공사',
    framework VARCHAR(50) NOT NULL DEFAULT 'generic' COMMENT 'argus-forge / generic — 수집 경로·설정 매핑 선택',
    target_platform VARCHAR(100) COMMENT '대상 시스템 종류 (hive, kafka …)',
    source_repo VARCHAR(500) COMMENT '소스 저장소',
    source_path VARCHAR(500) COMMENT '저장소 내 경로',
    registry_name VARCHAR(255) COMMENT 'MCP Registry server.json name (reverse-DNS)',
    title VARCHAR(255) COMMENT 'server.json title',
    website_url VARCHAR(1000) COMMENT 'server.json websiteUrl',
    repository_url VARCHAR(1000) COMMENT 'server.json repository.url',
    license VARCHAR(100) COMMENT '라이선스 (SPDX)',
    packages JSON COMMENT 'server.json packages',
    remotes JSON COMMENT 'server.json remotes',
    package_checksum VARCHAR(200) COMMENT '배포 산출물 체크섬',
    oci_artifact_ref VARCHAR(500) COMMENT 'OCI 이미지 참조',
    supported_transports JSON COMMENT '지원 전송 (stdio / streamable_http / sse)',
    launch_config JSON COMMENT 'stdio 실행 템플릿 (command, args, env 키 이름만)',
    server_info JSON COMMENT 'initialize serverInfo',
    protocol_version VARCHAR(30) COMMENT 'MCP 프로토콜 버전',
    capabilities JSON COMMENT 'initialize capabilities',
    instructions TEXT COMMENT 'initialize instructions',
    capability_hash VARCHAR(64) COMMENT '수집 결과 해시 (변경 감지)',
    last_synced_at TIMESTAMP NULL COMMENT '마지막 수집 시각',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    created_by VARCHAR(200) COMMENT '생성자',
    updated_by VARCHAR(200) COMMENT '수정자'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP 서버 정의 (제품/패키지 단위)';

CREATE TABLE IF NOT EXISTS catalog_mcp_server_tool_groups (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    mcp_server_id INT NOT NULL COMMENT '서버 정의',
    group_key VARCHAR(100) NOT NULL COMMENT '그룹 키 (read / write / dml / destructive …)',
    label VARCHAR(200) COMMENT '표시명',
    description TEXT COMMENT '설명',
    config_key VARCHAR(300) COMMENT '서버 설정 키 (예: hive allow.dml)',
    default_enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '서버 기본값',
    default_risk VARCHAR(20) NOT NULL DEFAULT 'medium' COMMENT '기본 위험도',
    mutating TINYINT(1) NOT NULL DEFAULT 0 COMMENT '변경 도구 그룹 여부',
    sort_order INT NOT NULL DEFAULT 0 COMMENT '정렬',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE KEY uq_mcp_tool_group_key (mcp_server_id, group_key),
    FOREIGN KEY (mcp_server_id) REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP 도구 그룹';

CREATE TABLE IF NOT EXISTS catalog_mcp_server_tools (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    mcp_server_id INT NOT NULL COMMENT '서버 정의',
    group_id INT NULL COMMENT '도구 그룹',
    name VARCHAR(200) NOT NULL COMMENT '도구 이름 (MCP)',
    title VARCHAR(300) COMMENT '제목 (MCP)',
    description TEXT COMMENT '설명 (MCP)',
    input_schema JSON COMMENT 'inputSchema (MCP)',
    output_schema JSON COMMENT 'outputSchema (MCP)',
    annotations JSON COMMENT 'annotations (MCP)',
    meta JSON COMMENT '_meta (MCP)',
    mutating TINYINT(1) NOT NULL DEFAULT 0 COMMENT '변경 도구 여부',
    risk VARCHAR(20) COMMENT '위험도 (low/medium/high/critical)',
    risk_confirmed TINYINT(1) NOT NULL DEFAULT 0 COMMENT '위험도 사람 확정 여부',
    requires_approval TINYINT(1) NOT NULL DEFAULT 0 COMMENT '실행 전 승인 필요 권고',
    resource_types JSON COMMENT '다루는 리소스 종류',
    notes TEXT COMMENT '메모',
    source VARCHAR(30) NOT NULL DEFAULT 'manual' COMMENT '행 출처: manual / mcp / forge_rest / registry / forge_seed / config',
    removed_at TIMESTAMP NULL COMMENT '서버에서 사라진 시각',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE KEY uq_mcp_tool_name (mcp_server_id, name),
    FOREIGN KEY (mcp_server_id) REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    FOREIGN KEY (group_id) REFERENCES catalog_mcp_server_tool_groups(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP 서버가 제공하는 도구';

CREATE TABLE IF NOT EXISTS catalog_mcp_server_resources (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    mcp_server_id INT NOT NULL COMMENT '서버 정의',
    uri VARCHAR(1000) NOT NULL COMMENT 'uri 또는 uriTemplate',
    is_template TINYINT(1) NOT NULL DEFAULT 0 COMMENT 'resource template 여부',
    name VARCHAR(300) COMMENT '이름',
    title VARCHAR(300) COMMENT '제목',
    description TEXT COMMENT '설명',
    mime_type VARCHAR(200) COMMENT 'MIME 타입',
    annotations JSON COMMENT 'annotations',
    source VARCHAR(30) NOT NULL DEFAULT 'manual' COMMENT '행 출처',
    removed_at TIMESTAMP NULL COMMENT '서버에서 사라진 시각',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE KEY uq_mcp_resource_uri (mcp_server_id, uri(700)),
    FOREIGN KEY (mcp_server_id) REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP resources / resource templates';

CREATE TABLE IF NOT EXISTS catalog_mcp_server_prompts (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    mcp_server_id INT NOT NULL COMMENT '서버 정의',
    name VARCHAR(300) NOT NULL COMMENT '이름',
    title VARCHAR(300) COMMENT '제목',
    description TEXT COMMENT '설명',
    arguments JSON COMMENT 'arguments',
    source VARCHAR(30) NOT NULL DEFAULT 'manual' COMMENT '행 출처',
    removed_at TIMESTAMP NULL COMMENT '서버에서 사라진 시각',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE KEY uq_mcp_prompt_name (mcp_server_id, name),
    FOREIGN KEY (mcp_server_id) REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP prompts';

CREATE TABLE IF NOT EXISTS catalog_mcp_deployments (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    mcp_server_id INT NOT NULL COMMENT '서버 정의',
    name VARCHAR(255) NOT NULL UNIQUE COMMENT '배포 이름 (예: hive-mcp-prod)',
    urn VARCHAR(500) NOT NULL UNIQUE COMMENT 'URN urn:argus:mcp-deployment:{서버}:{환경}',
    display_name VARCHAR(255) COMMENT 'UI 노출명',
    description TEXT COMMENT '설명',
    environment VARCHAR(20) NOT NULL DEFAULT 'DEV' COMMENT 'DEV / STG / PROD',
    status VARCHAR(20) NOT NULL DEFAULT 'draft' COMMENT '상태',
    owner_email VARCHAR(200) COMMENT '운영 책임자',
    department VARCHAR(200) COMMENT '부서',
    tags JSON COMMENT '태그',
    transport VARCHAR(30) NOT NULL DEFAULT 'streamable_http' COMMENT 'stdio / streamable_http / sse',
    endpoint VARCHAR(1000) COMMENT 'MCP endpoint URL',
    rest_api_base VARCHAR(1000) COMMENT 'Forge 도구 REST 기준 경로',
    auth_method VARCHAR(30) NOT NULL DEFAULT 'none' COMMENT 'none / bearer / api_key / basic / oauth2',
    auth_config JSON COMMENT '비밀이 아닌 인증 설정 (헤더 이름 등)',
    deployment_scope VARCHAR(30) NOT NULL DEFAULT 'shared' COMMENT 'shared / external / local',
    host VARCHAR(300) COMMENT '실행 호스트',
    target_endpoint VARCHAR(1000) COMMENT '대상 시스템 주소 (서버 설정 수집)',
    datasource_id INT NULL COMMENT '대상 데이터 소스 catalog_datasources(id)',
    service_principal VARCHAR(300) COMMENT '대상 시스템 접속 계정 (서버 설정 수집)',
    principal_auth VARCHAR(50) COMMENT '대상 시스템 인증 방식',
    limits JSON COMMENT '결과 크기 상한 (서버 설정 수집)',
    security_warnings JSON COMMENT '설정 보안 경고',
    deployed_version VARCHAR(100) COMMENT '구동 버전 (serverInfo.version)',
    server_info JSON COMMENT 'initialize serverInfo',
    protocol_version VARCHAR(30) COMMENT 'MCP 프로토콜 버전',
    policy_mode VARCHAR(20) NOT NULL DEFAULT 'observe' COMMENT 'observe / enforce (Phase 3)',
    policy_version VARCHAR(100) COMMENT '승인 정책 버전 토큰',
    collect_interval_minutes INT COMMENT '주기 수집 간격(분)',
    health_status VARCHAR(20) NOT NULL DEFAULT 'unknown' COMMENT 'unknown / healthy / degraded / down',
    last_health_check_at TIMESTAMP NULL COMMENT '마지막 헬스체크',
    latency_ms INT COMMENT '응답 시간(ms)',
    instance_id VARCHAR(200) COMMENT 'Forge /readyz instance_id',
    observed_hash VARCHAR(64) COMMENT '마지막 수집 해시',
    last_observed_at TIMESTAMP NULL COMMENT '마지막 수집 시각',
    observed_source VARCHAR(30) COMMENT '마지막 수집 경로 (mcp / forge_rest / config)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    created_by VARCHAR(200) COMMENT '생성자',
    updated_by VARCHAR(200) COMMENT '수정자',
    INDEX ix_mcp_deployments_server (mcp_server_id),
    FOREIGN KEY (mcp_server_id) REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    FOREIGN KEY (datasource_id) REFERENCES catalog_datasources(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP 서버 배포 인스턴스';

CREATE TABLE IF NOT EXISTS catalog_mcp_deployment_credentials (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    deployment_id INT NOT NULL UNIQUE COMMENT '배포',
    kind VARCHAR(30) NOT NULL DEFAULT 'bearer' COMMENT 'bearer / api_key / basic',
    header_name VARCHAR(100) COMMENT 'api_key 헤더 이름',
    username VARCHAR(200) COMMENT 'basic 사용자',
    secret_encrypted TEXT NOT NULL COMMENT 'Fernet 암호문',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    updated_by VARCHAR(200) COMMENT '수정자',
    FOREIGN KEY (deployment_id) REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP 배포 접속 자격증명 (암호화)';

CREATE TABLE IF NOT EXISTS catalog_mcp_deployment_group_states (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    deployment_id INT NOT NULL COMMENT '배포',
    group_id INT NOT NULL COMMENT '도구 그룹',
    observed_enabled TINYINT(1) NULL COMMENT '관측 on/off (NULL = 모름)',
    observed_basis VARCHAR(20) COMMENT 'config / manifest / inferred',
    approved_enabled TINYINT(1) NULL COMMENT '승인 on/off (Phase 2)',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE KEY uq_mcp_dep_group_state (deployment_id, group_id),
    FOREIGN KEY (deployment_id) REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    FOREIGN KEY (group_id) REFERENCES catalog_mcp_server_tool_groups(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='배포별 도구 그룹 on/off';

CREATE TABLE IF NOT EXISTS catalog_mcp_deployment_tool_states (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    deployment_id INT NOT NULL COMMENT '배포',
    tool_id INT NOT NULL COMMENT '도구',
    observed_exposed TINYINT(1) NULL COMMENT '서버가 실제 등록했는지',
    observed_at TIMESTAMP NULL COMMENT '관측 시각',
    approved_blocked TINYINT(1) NOT NULL DEFAULT 0 COMMENT '카탈로그 차단 (Phase 2/3)',
    approved_requires_approval TINYINT(1) NULL COMMENT '배포별 승인 필요 재정의',
    UNIQUE KEY uq_mcp_dep_tool_state (deployment_id, tool_id),
    FOREIGN KEY (deployment_id) REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    FOREIGN KEY (tool_id) REFERENCES catalog_mcp_server_tools(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='배포별 도구 노출 상태와 차단';

CREATE TABLE IF NOT EXISTS catalog_mcp_resource_scopes (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    deployment_id INT NOT NULL COMMENT '배포',
    agent_link_id INT NULL COMMENT '에이전트별 추가 제한 catalog_ai_agent_mcp_servers(id)',
    layer VARCHAR(20) NOT NULL DEFAULT 'observed' COMMENT 'observed / approved',
    resource_type VARCHAR(50) NOT NULL COMMENT '리소스 종류 (topic, bucket, znode_path …)',
    action VARCHAR(20) NOT NULL DEFAULT 'any' COMMENT 'read / write / delete / any',
    effect VARCHAR(20) NOT NULL COMMENT 'allow / deny / protect / mask',
    patterns JSON NOT NULL COMMENT '패턴 목록',
    match_type VARCHAR(20) NOT NULL DEFAULT 'fnmatch' COMMENT 'fnmatch / regex / exact',
    config_key VARCHAR(300) COMMENT '원래 서버 설정 키',
    description TEXT COMMENT '설명',
    source VARCHAR(30) NOT NULL DEFAULT 'manual' COMMENT 'config / manual',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    INDEX ix_mcp_resource_scopes_deployment (deployment_id),
    FOREIGN KEY (deployment_id) REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    FOREIGN KEY (agent_link_id) REFERENCES catalog_ai_agent_mcp_servers(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP 리소스 범위 규칙';
-- 에이전트 연결별 범위 조회(정책 번들 agents)용
CREATE INDEX IF NOT EXISTS ix_mcp_resource_scopes_agent_link ON catalog_mcp_resource_scopes (agent_link_id);

CREATE TABLE IF NOT EXISTS catalog_mcp_status_history (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    entity_type VARCHAR(20) NOT NULL COMMENT 'server / deployment',
    entity_id INT NOT NULL COMMENT '대상 id',
    from_status VARCHAR(20) COMMENT '이전 상태',
    to_status VARCHAR(20) NOT NULL COMMENT '변경 상태',
    note TEXT COMMENT '메모',
    changed_by VARCHAR(200) COMMENT '변경자',
    changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '변경 시각',
    INDEX ix_mcp_status_history_entity (entity_type, entity_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP 서버 정의·배포 상태 변경 이력';

CREATE TABLE IF NOT EXISTS catalog_mcp_sync_log (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    mcp_server_id INT NOT NULL COMMENT '서버 정의',
    deployment_id INT NULL COMMENT '배포',
    kind VARCHAR(30) NOT NULL COMMENT 'collect / health / config_import',
    source VARCHAR(30) COMMENT 'mcp / forge_rest / config',
    ok TINYINT(1) NOT NULL COMMENT '성공 여부',
    message TEXT COMMENT '메시지',
    diff JSON COMMENT '변경 요약',
    duration_ms INT COMMENT '소요(ms)',
    triggered_by VARCHAR(200) COMMENT '실행자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '실행 시각',
    INDEX ix_mcp_sync_log_deployment (deployment_id),
    FOREIGN KEY (mcp_server_id) REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    FOREIGN KEY (deployment_id) REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP 수집·헬스체크·가져오기 실행 이력';
-- 서버 정의별 실행 이력(최신순) 조회용
CREATE INDEX IF NOT EXISTS ix_mcp_sync_log_server ON catalog_mcp_sync_log (mcp_server_id, id);

-- AI Agent ↔ MCP 배포 연결 (NULL = 직접 입력한 "미등록 MCP")
ALTER TABLE catalog_ai_agent_mcp_servers ADD COLUMN IF NOT EXISTS mcp_deployment_id INT NULL
    COMMENT 'MCP Server 카탈로그 배포 참조 (NULL = 미등록 MCP)';
ALTER TABLE catalog_ai_agent_mcp_servers ADD COLUMN IF NOT EXISTS allowed_groups JSON
    COMMENT '이 에이전트에 허용한 도구 그룹 (NULL = 전체)';
ALTER TABLE catalog_ai_agent_mcp_servers ADD COLUMN IF NOT EXISTS allowed_tools JSON
    COMMENT '이 에이전트에 허용한 도구 이름 (NULL = 전체)';
SET @fk_exists = (SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'catalog_ai_agent_mcp_servers'
      AND CONSTRAINT_NAME = 'fk_agent_mcp_deployment');
SET @sql = IF(@fk_exists = 0,
    'ALTER TABLE catalog_ai_agent_mcp_servers ADD CONSTRAINT fk_agent_mcp_deployment FOREIGN KEY (mcp_deployment_id) REFERENCES catalog_mcp_deployments(id) ON DELETE SET NULL',
    'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;
-- 배포에 연결된 에이전트 조회(정책 번들 agents · 배포 요약 에이전트 수)용
CREATE INDEX IF NOT EXISTS ix_ai_agent_mcp_servers_deployment ON catalog_ai_agent_mcp_servers (mcp_deployment_id);

-- ---------------------------------------------------------------------------
-- Phase 2: 승인 정책 · finding · 감사 이벤트 · 서버 버전
-- ---------------------------------------------------------------------------
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS approved_limits JSON;
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS approved_version VARCHAR(100);
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS policy_updated_at DATETIME;
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS policy_updated_by VARCHAR(200);
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS ingest_token_hash VARCHAR(64);
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS ingest_token_hint VARCHAR(20);
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS ingest_token_created_at DATETIME;
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS audit_retention_days INT NOT NULL DEFAULT 180;
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS health_fail_count INT NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS catalog_mcp_deployment_findings (
    id INT AUTO_INCREMENT PRIMARY KEY,
    deployment_id INT NOT NULL,
    kind VARCHAR(50) NOT NULL,
    fingerprint VARCHAR(300) NOT NULL,
    subject VARCHAR(500),
    severity VARCHAR(20) NOT NULL DEFAULT 'medium',
    title VARCHAR(500) NOT NULL,
    detail JSON,
    status VARCHAR(20) NOT NULL DEFAULT 'open',
    first_seen_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_seen_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    resolved_at DATETIME,
    acknowledged_by VARCHAR(200),
    acknowledged_at DATETIME,
    ack_note TEXT,
    alert_id INT,
    CONSTRAINT uq_mcp_finding_fp UNIQUE (deployment_id, fingerprint),
    INDEX ix_mcp_findings_status (status, severity),
    CONSTRAINT fk_mcp_finding_dep FOREIGN KEY (deployment_id) REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='MCP 배포 드리프트·보안 finding';

CREATE TABLE IF NOT EXISTS catalog_mcp_policy_history (
    id INT AUTO_INCREMENT PRIMARY KEY,
    deployment_id INT NOT NULL,
    policy_version VARCHAR(100) NOT NULL,
    snapshot JSON NOT NULL,
    note TEXT,
    changed_by VARCHAR(200),
    changed_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    INDEX ix_mcp_policy_history_deployment (deployment_id),
    CONSTRAINT fk_mcp_policy_hist_dep FOREIGN KEY (deployment_id) REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='MCP 배포 승인 정책 저장 이력';

CREATE TABLE IF NOT EXISTS catalog_mcp_audit_events (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    deployment_id INT NOT NULL,
    ts DATETIME NOT NULL,
    session_id VARCHAR(200),
    tool_name VARCHAR(200) NOT NULL,
    tool_id INT,
    group_key VARCHAR(100),
    risk VARCHAR(20),
    user_name VARCHAR(200),
    args JSON,
    ok BOOLEAN NOT NULL DEFAULT TRUE,
    error VARCHAR(500),
    result_id VARCHAR(300),
    resources JSON,
    policy_decision VARCHAR(20),
    policy_reason VARCHAR(500),
    event_hash VARCHAR(64) NOT NULL,
    received_via VARCHAR(20),
    received_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_mcp_audit_event UNIQUE (deployment_id, event_hash),
    INDEX ix_mcp_audit_events_ts (deployment_id, ts),
    CONSTRAINT fk_mcp_audit_dep FOREIGN KEY (deployment_id) REFERENCES catalog_mcp_deployments(id) ON DELETE CASCADE,
    CONSTRAINT fk_mcp_audit_tool FOREIGN KEY (tool_id) REFERENCES catalog_mcp_server_tools(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='MCP 변경 도구 호출 감사 이벤트';
-- 배포 조건 없는 최신순 목록(통제 현황 최근 호출 · 전체 감사 이벤트)용
-- id 는 BIGINT(DEF-AGT-005) — 예전 설치(INT)를 바꾼다. 같은 정의면 그대로 둔다. 처음 바꿀 때는 표를 다시 쓴다.
ALTER TABLE catalog_mcp_audit_events MODIFY COLUMN id BIGINT NOT NULL AUTO_INCREMENT;
CREATE INDEX IF NOT EXISTS ix_mcp_audit_events_ts_id ON catalog_mcp_audit_events (ts, id);

CREATE TABLE IF NOT EXISTS catalog_mcp_server_versions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    mcp_server_id INT NOT NULL,
    capability_hash VARCHAR(64) NOT NULL,
    reported_version VARCHAR(100),
    tool_count INT NOT NULL DEFAULT 0,
    snapshot JSON NOT NULL,
    diff JSON,
    source VARCHAR(30),
    deployment_id INT,
    created_by VARCHAR(200),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    INDEX ix_mcp_server_versions_server (mcp_server_id),
    CONSTRAINT fk_mcp_version_server FOREIGN KEY (mcp_server_id) REFERENCES catalog_mcp_servers(id) ON DELETE CASCADE,
    CONSTRAINT fk_mcp_version_dep FOREIGN KEY (deployment_id) REFERENCES catalog_mcp_deployments(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='MCP 서버 capability 버전 스냅숏';

-- 알림: 데이터셋이 아닌 엔터티(MCP 배포 등) 알림 지원
ALTER TABLE argus_lineage_alert MODIFY COLUMN source_dataset_id INT NULL COMMENT '변경 발생 원본 데이터셋 (엔터티 알림이면 NULL)';
ALTER TABLE argus_lineage_alert ADD COLUMN IF NOT EXISTS entity_type VARCHAR(50);
ALTER TABLE argus_lineage_alert ADD COLUMN IF NOT EXISTS entity_ref VARCHAR(500);
CREATE INDEX IF NOT EXISTS idx_lineage_alert_entity ON argus_lineage_alert (entity_type, entity_ref);

-- ---------------------------------------------------------------------------
-- MLflow 모델 메타 — 대표 flavor (기존 설치 업그레이드용, 재실행 안전)
-- ---------------------------------------------------------------------------
ALTER TABLE catalog_models ADD COLUMN IF NOT EXISTS flavor VARCHAR(50) COMMENT '대표 MLflow flavor (python_function 제외 첫 flavor)';
ALTER TABLE catalog_models ADD COLUMN IF NOT EXISTS flavor_version VARCHAR(50) COMMENT '대표 flavor 라이브러리 버전';

-- ---------------------------------------------------------------------------
-- MCP Server 카탈로그 Phase 3: 정책 번들 pull 기록 · 감사 이벤트 에이전트/서버 판정 (재실행 안전)
-- ---------------------------------------------------------------------------
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS policy_pulled_at DATETIME COMMENT '서버가 정책 번들을 마지막으로 받아간 시각 (enforce)';
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS policy_pulled_version VARCHAR(100) COMMENT '마지막으로 받아간 번들 (policy_version@ETag 앞 8자)';
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS policy_pull_instance VARCHAR(200) COMMENT '번들을 받아간 서버 instance_id';
ALTER TABLE catalog_mcp_deployments ADD COLUMN IF NOT EXISTS findings_evaluated_at DATETIME COMMENT '마지막 finding 전체 재계산 시각 (일일 작업이 하루 안에 재계산한 배포는 건너뜀)';
ALTER TABLE catalog_mcp_audit_events ADD COLUMN IF NOT EXISTS agent_name VARCHAR(300) COMMENT '호출한 에이전트 (세션 토큰 agent 클레임)';
ALTER TABLE catalog_mcp_audit_events ADD COLUMN IF NOT EXISTS server_decision VARCHAR(20) COMMENT '서버가 카탈로그 정책으로 거부했으면 denied';

-- ---------------------------------------------------------------------------
-- 카탈로그 엔티티 1단계 (design/catalog-entity-design.md, 재실행 안전)
-- 카탈로그 = 데이터셋을 묶는 거버넌스 단위, 데이터 소스 = 접속 정보. 둘을 연결 테이블로 잇는다.
-- 1단계는 데이터 소스마다 자동 카탈로그(catalog_key = datasource_id)를 1:1 로 만든다.
-- (MariaDB 는 컬럼 인라인 REFERENCES 를 무시하므로 FK 는 테이블 수준으로 선언한다)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS catalog_catalogs (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    catalog_key VARCHAR(100) NOT NULL UNIQUE COMMENT '외부 노출 고정 식별자 (자동 생성 카탈로그는 데이터 소스 datasource_id)',
    name VARCHAR(200) NOT NULL COMMENT '카탈로그 표시 이름',
    kind VARCHAR(100) COMMENT '기술 종류 (hive/iceberg-rest/unity_catalog/postgresql 등)',
    source_type VARCHAR(20) NOT NULL DEFAULT 'EXTERNAL' COMMENT 'EXTERNAL(외부 카탈로그 미러) / ARGUS(Argus 전용 논리 카탈로그)',
    auto_created BOOLEAN NOT NULL DEFAULT false COMMENT '데이터 소스 생성 시 1:1 로 자동 생성된 카탈로그 여부',
    source_metadata TEXT COMMENT '원본 메타 JSON (소유자·권한·태그 등, sync 가 매번 덮어씀)',
    summary VARCHAR(200) COMMENT '한 줄 요약 (큐레이션, sync 가 덮어쓰지 않음)',
    description TEXT COMMENT '상세 설명 (큐레이션, sync 가 덮어쓰지 않음)',
    owner VARCHAR(200) COMMENT '담당자 (큐레이션, sync 가 덮어쓰지 않음)',
    status VARCHAR(20) NOT NULL DEFAULT 'active' COMMENT '상태 (active/removed)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='카탈로그 — 데이터셋을 묶는 거버넌스 단위 (외부 카탈로그는 읽기 전용 미러)';

CREATE TABLE IF NOT EXISTS catalog_catalog_connections (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    catalog_id INT NOT NULL COMMENT '카탈로그 catalog_catalogs(id) 참조',
    datasource_id INT NOT NULL COMMENT '데이터 소스 catalog_datasources(id) 참조',
    role VARCHAR(20) NOT NULL DEFAULT 'SYNC' COMMENT '연결 역할 (SYNC/QUERY)',
    remote_name VARCHAR(255) COMMENT '데이터 소스 쪽에서 이 카탈로그를 부르는 이름 (Trino 카탈로그명, UC catalog 등)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    CONSTRAINT uq_catalog_connection UNIQUE (catalog_id, datasource_id),
    FOREIGN KEY (catalog_id) REFERENCES catalog_catalogs(id) ON DELETE CASCADE,
    FOREIGN KEY (datasource_id) REFERENCES catalog_datasources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='카탈로그 ↔ 데이터 소스 연결 (SYNC=메타 수집, QUERY=엔진 쿼리 이력·리니지)';
CREATE INDEX IF NOT EXISTS ix_catalog_catalog_connections_datasource_id ON catalog_catalog_connections (datasource_id);

ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS catalog_id INT NULL COMMENT '소속 카탈로그 catalog_catalogs(id) 참조 (NULL=미배정)';
ALTER TABLE catalog_datasets ADD CONSTRAINT fk_catalog_datasets_catalog_id FOREIGN KEY IF NOT EXISTS (catalog_id) REFERENCES catalog_catalogs(id) ON DELETE SET NULL;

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
JOIN catalog_catalog_connections x ON x.datasource_id = ds.datasource_id AND x.role = 'SYNC'
SET ds.catalog_id = x.catalog_id
WHERE ds.catalog_id IS NULL;

-- 2단계: 1단계에서 엔진(impala/trino)에 만들어진 자동 카탈로그 중 데이터셋이 없고 엔진 외 연결도 없는 것 정리
-- (데이터셋이 있으면 "엔진 경유 수집" 카탈로그로 남긴다). 연결 행은 FK CASCADE.
DELETE c FROM catalog_catalogs c
WHERE c.auto_created = true
  AND c.kind IN ('impala', 'trino')
  AND NOT EXISTS (SELECT 1 FROM catalog_datasets d WHERE d.catalog_id = c.id)
  AND NOT EXISTS (
      SELECT 1 FROM catalog_catalog_connections x
      JOIN catalog_datasources s ON s.id = x.datasource_id
      WHERE x.catalog_id = c.id AND s.type NOT IN ('impala', 'trino')
  );

-- =============================================================================
-- 데이터 소스 수집 — 범위·실행 이력 (design/datasource-sync-scope-design.md §6)
-- =============================================================================
CREATE TABLE IF NOT EXISTS catalog_datasource_sync_settings (
    datasource_id INT PRIMARY KEY COMMENT '데이터 소스 catalog_datasources(id) 참조 (PK)',
    scope_json TEXT COMMENT '수집 범위 JSON {"include_all": bool, "include": [{"path": [...]}]}',
    schedule_enabled BOOLEAN NOT NULL DEFAULT FALSE COMMENT '예약 수집 사용 여부',
    schedule_interval_minutes INT COMMENT '예약 수집 주기(분)',
    updated_by VARCHAR(200) COMMENT '마지막으로 바꾼 사용자',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    FOREIGN KEY (datasource_id) REFERENCES catalog_datasources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='데이터 소스 수집 설정 — 범위·예약 (행이 없거나 범위가 비면 수집 차단)';

CREATE TABLE IF NOT EXISTS catalog_datasource_sync_runs (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK (metadata-sync 작업 id 로도 쓴다)',
    datasource_id INT NOT NULL COMMENT '데이터 소스 catalog_datasources(id) 참조',
    trigger_type VARCHAR(20) NOT NULL DEFAULT 'MANUAL' COMMENT '시작 방식 (MANUAL/SCHEDULE)',
    executor VARCHAR(20) NOT NULL COMMENT '실행 주체 (BUILTIN=백엔드 내장 sync, METADATA_SYNC=metadata-sync 작업)',
    scope_json TEXT NOT NULL COMMENT '실행 당시 수집 범위 JSON',
    status VARCHAR(20) NOT NULL DEFAULT 'QUEUED' COMMENT '상태 (QUEUED/RUNNING/SUCCEEDED/PARTIAL/FAILED/CANCELLED)',
    phase VARCHAR(20) COMMENT '단계 (LISTING/COLLECTING/REMOVING/DONE)',
    current_target VARCHAR(500) COMMENT '지금 처리 중인 대상(테이블 경로)',
    progress_done INT NOT NULL DEFAULT 0 COMMENT '처리한 테이블 수',
    progress_total INT COMMENT '전체 테이블 수 (대상 조회 전이면 NULL)',
    created_count INT NOT NULL DEFAULT 0 COMMENT '생성한 데이터셋 수',
    updated_count INT NOT NULL DEFAULT 0 COMMENT '갱신한 데이터셋 수',
    removed_count INT NOT NULL DEFAULT 0 COMMENT '제거로 표시한 데이터셋 수',
    failed_count INT NOT NULL DEFAULT 0 COMMENT '실패한 테이블 수',
    items_total INT NOT NULL DEFAULT 0 COMMENT '실패·경고 항목 전체 수 (저장은 최대 1,000건)',
    error_message TEXT COMMENT '대표 오류 메시지',
    requested_by VARCHAR(200) COMMENT '요청한 사용자 (예약이면 NULL)',
    cancel_requested_by VARCHAR(200) COMMENT '취소를 요청한 사용자',
    queued_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '접수 시각',
    started_at TIMESTAMP NULL COMMENT '시작 시각',
    finished_at TIMESTAMP NULL COMMENT '종료 시각',
    heartbeat_at TIMESTAMP NULL COMMENT '마지막 진행 보고 시각 (응답 없음 판정)',
    FOREIGN KEY (datasource_id) REFERENCES catalog_datasources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='데이터 소스 수집 실행 이력 — 백그라운드 작업의 상태·진행·결과';
CREATE INDEX IF NOT EXISTS ix_catalog_datasource_sync_runs_datasource_id ON catalog_datasource_sync_runs (datasource_id);
CREATE INDEX IF NOT EXISTS ix_catalog_datasource_sync_runs_status ON catalog_datasource_sync_runs (status);

CREATE TABLE IF NOT EXISTS catalog_datasource_sync_run_items (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    run_id INT NOT NULL COMMENT '실행 catalog_datasource_sync_runs(id) 참조',
    level VARCHAR(10) NOT NULL DEFAULT 'ERROR' COMMENT '수준 (ERROR/WARNING)',
    target VARCHAR(500) COMMENT '대상(테이블 경로)',
    message TEXT NOT NULL COMMENT '사유',
    occurred_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '기록 시각',
    FOREIGN KEY (run_id) REFERENCES catalog_datasource_sync_runs(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='수집 실행의 실패·경고 항목 (성공은 건수만)';
CREATE INDEX IF NOT EXISTS ix_catalog_datasource_sync_run_items_run_id ON catalog_datasource_sync_run_items (run_id);

-- ============================================================================
-- AI 에이전트 메타데이터 보강 (design/todo.md TODO-019·020·021·024)
-- 위험 등급·규제 준수, 실행 신원·권한, 기본 입출력 형식, 스킬, 데이터 접근
-- ============================================================================
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS risk_tier VARCHAR(20)
    COMMENT '위험 등급 (minimal/limited/high/prohibited — EU AI Act 4단계와 같은 이름)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS risk_rationale TEXT COMMENT '위험 등급을 매긴 근거';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS impact_assessed_at DATE NULL COMMENT '영향 평가 수행일';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS impact_assessment_result VARCHAR(20)
    COMMENT '영향 평가 결과 (passed/conditional/failed/pending)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS impact_assessment_ref VARCHAR(1000) COMMENT '영향 평가 문서 위치';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS compliance JSON COMMENT '준수 대상 규제·표준 목록 (JSON 문자열 배열)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS log_retention_days INT COMMENT '호출·판단 로그 보존 기간(일)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS autonomy_level VARCHAR(20)
    COMMENT '자율 수준 (advisory=제안만/supervised=사람 승인 후 실행/autonomous=자율 실행)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS identity_type VARCHAR(30)
    COMMENT '실행 신원 유형 (service_account/oauth_client/workload/user_delegated)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS identity_principal VARCHAR(255)
    COMMENT '실행 신원 식별자 (계정 ID·client_id·SPIFFE ID 등)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS identity_provider VARCHAR(100)
    COMMENT '신원 제공자 (keycloak/ldap/k8s/aws-iam 등)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS granted_scopes JSON COMMENT '부여된 권한 범위 (JSON 문자열 배열)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS on_behalf_of BOOLEAN NOT NULL DEFAULT false
    COMMENT '사용자를 대신해 실행하는지 (OBO 위임)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS default_input_modes JSON
    COMMENT '기본 입력 MIME 형식 (A2A defaultInputModes, JSON 배열)';
ALTER TABLE catalog_ai_agents ADD COLUMN IF NOT EXISTS default_output_modes JSON
    COMMENT '기본 출력 MIME 형식 (A2A defaultOutputModes, JSON 배열)';
CREATE INDEX IF NOT EXISTS ix_catalog_ai_agents_risk_tier ON catalog_ai_agents (risk_tier);

CREATE TABLE IF NOT EXISTS catalog_ai_agent_skills (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    agent_id INT NOT NULL COMMENT '소속 에이전트 (catalog_ai_agents(id) 참조, CASCADE)',
    skill_key VARCHAR(100) NOT NULL COMMENT '스킬 ID (A2A skill id, 에이전트 안에서 고유)',
    name VARCHAR(200) NOT NULL COMMENT '스킬 이름',
    description TEXT COMMENT '스킬 설명',
    tags JSON COMMENT '태그 (JSON 문자열 배열)',
    examples JSON COMMENT '예시 요청 (JSON 문자열 배열)',
    input_modes JSON COMMENT '입력 MIME 형식 (NULL = 에이전트 기본값)',
    output_modes JSON COMMENT '출력 MIME 형식 (NULL = 에이전트 기본값)',
    sort_order INT NOT NULL DEFAULT 0 COMMENT '표시 순서',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    UNIQUE KEY uq_ai_agent_skill (agent_id, skill_key),
    FOREIGN KEY (agent_id) REFERENCES catalog_ai_agents(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='에이전트가 외부에 내세우는 스킬 (A2A AgentSkill — 호출하는 도구와 구분)';

CREATE TABLE IF NOT EXISTS catalog_ai_agent_data_access (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    agent_id INT NOT NULL COMMENT '소속 에이전트 (catalog_ai_agents(id) 참조, CASCADE)',
    datasource_id INT NULL COMMENT '데이터 소스 전체 접근 (catalog_datasources(id) 참조, CASCADE)',
    dataset_id INT NULL COMMENT '데이터셋 접근 (catalog_datasets(id) 참조, CASCADE)',
    access VARCHAR(20) NOT NULL DEFAULT 'read' COMMENT '접근 종류 (read/write/read_write)',
    description TEXT COMMENT '용도 설명',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    INDEX ix_catalog_ai_agent_data_access_agent_id (agent_id),
    INDEX ix_catalog_ai_agent_data_access_datasource_id (datasource_id),
    INDEX ix_catalog_ai_agent_data_access_dataset_id (dataset_id),
    CONSTRAINT ck_ai_agent_data_access_one_target CHECK ((datasource_id IS NULL) <> (dataset_id IS NULL)),
    FOREIGN KEY (agent_id) REFERENCES catalog_ai_agents(id) ON DELETE CASCADE,
    FOREIGN KEY (datasource_id) REFERENCES catalog_datasources(id) ON DELETE CASCADE,
    FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='에이전트가 읽거나 쓰는 데이터 소스·데이터셋 (둘 중 하나만)';

-- ---------------------------------------------------------------------------
-- Data Quality - 건수 기반 결과, 진단 실행(워커 대기열), 워커 (TODO-087)
-- ---------------------------------------------------------------------------
ALTER TABLE catalog_quality_result ADD COLUMN IF NOT EXISTS checked_count BIGINT COMMENT '진단한 건수 (건수를 세지 않는 평가는 NULL)';
ALTER TABLE catalog_quality_result ADD COLUMN IF NOT EXISTS error_count BIGINT COMMENT '진단한 건수 가운데 오류 건수';

CREATE TABLE IF NOT EXISTS catalog_quality_runs (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '대상 데이터셋 (catalog_datasets(id) 참조, CASCADE)',
    engine VARCHAR(20) NOT NULL DEFAULT 'TRINO' COMMENT '실행 엔진 (TRINO)',
    engine_datasource_id INT NULL COMMENT '쿼리를 실행하는 엔진 데이터 소스 (catalog_datasources(id) 참조)',
    engine_table VARCHAR(700) COMMENT '엔진 쪽 테이블 이름 (catalog.schema.table)',
    trigger_type VARCHAR(20) NOT NULL DEFAULT 'MANUAL' COMMENT '시작 방식 (MANUAL/SCHEDULE)',
    status VARCHAR(20) NOT NULL DEFAULT 'QUEUED' COMMENT '상태 (QUEUED/RUNNING/SUCCEEDED/PARTIAL/FAILED/CANCELLED)',
    current_target VARCHAR(500) COMMENT '지금 실행 중인 쿼리 설명',
    progress_done INT NOT NULL DEFAULT 0 COMMENT '끝난 쿼리 수',
    progress_total INT COMMENT '전체 쿼리 수',
    rules_total INT NOT NULL DEFAULT 0 COMMENT '활성 규칙 수',
    rules_evaluated INT NOT NULL DEFAULT 0 COMMENT '이번 실행에서 평가한 규칙 수',
    checked_count BIGINT COMMENT '진단 건수 합계',
    error_count BIGINT COMMENT '오류 건수 합계',
    score DECIMAL(5,2) COMMENT '실행 직후 기록된 품질 점수',
    query_ids TEXT COMMENT '엔진 쿼리 ID (JSON 배열)',
    plan_json TEXT COMMENT '실행 계획의 바탕 (규칙·컬럼 타입·참조 대상 JSON) - 결과 판정에 사용',
    error_message TEXT COMMENT '실패·부분 실패 사유',
    requested_by VARCHAR(200) COMMENT '요청자',
    cancel_requested_by VARCHAR(200) COMMENT '취소 요청자 (값이 있으면 워커가 중단)',
    worker_id VARCHAR(200) COMMENT '처리한 워커',
    queued_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '요청 시각',
    started_at TIMESTAMP NULL COMMENT '시작 시각',
    finished_at TIMESTAMP NULL COMMENT '종료 시각',
    heartbeat_at TIMESTAMP NULL COMMENT '워커의 마지막 진행 보고 시각',
    INDEX ix_catalog_quality_runs_dataset_id (dataset_id),
    INDEX ix_catalog_quality_runs_status (status),
    FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    FOREIGN KEY (engine_datasource_id) REFERENCES catalog_datasources(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='품질 진단 실행 — 품질 워커가 처리하는 대기열이자 모니터링 정본';

CREATE TABLE IF NOT EXISTS catalog_quality_workers (
    worker_id VARCHAR(200) PRIMARY KEY COMMENT '워커 식별자 (호스트-PID)',
    hostname VARCHAR(255) COMMENT '호스트 이름',
    version VARCHAR(50) COMMENT '워커 버전',
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '기동 시각',
    heartbeat_at TIMESTAMP NULL COMMENT '마지막 heartbeat 시각',
    current_run_id INT COMMENT '처리 중인 실행 (없으면 NULL)'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='품질 워커 — 주기적으로 heartbeat 를 갱신 (모니터링용)';

-- 0.8.0 개발 중(개발 버전 0.7.5)에 위 두 테이블을 먼저 만든 DB 용 (새로 만든 DB 에서는 아무 일도 하지 않는다)
ALTER TABLE catalog_quality_runs ADD COLUMN IF NOT EXISTS plan_json TEXT COMMENT '실행 계획의 바탕 (규칙·컬럼 타입·참조 대상 JSON) - 결과 판정에 사용';
ALTER TABLE catalog_quality_runs ADD COLUMN IF NOT EXISTS kind VARCHAR(20) NOT NULL DEFAULT 'CHECK' COMMENT '실행 종류 (CHECK 규칙 진단 / PROFILE 컬럼 통계 수집)';
ALTER TABLE catalog_quality_workers ADD COLUMN IF NOT EXISTS version VARCHAR(50) COMMENT '워커 버전';
ALTER TABLE catalog_quality_workers ADD COLUMN IF NOT EXISTS owner VARCHAR(200) COMMENT '이 워커 ID 를 등록한 인증 주체 (API 키, apikey:<id>)';

-- ---------------------------------------------------------------------------
-- 품질 진단 작업 (TODO-089, 예전 이름 품질 배치 작업) — 대상·품질 지표·주기를 정해 두고 주기적으로 진단
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS catalog_quality_jobs (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(200) NOT NULL UNIQUE COMMENT '작업 이름 (유일)',
    description TEXT COMMENT '설명',
    targets_json TEXT NOT NULL COMMENT '대상 JSON 배열 (type: catalog/schema/dataset) - 카탈로그·스키마는 실행 시점에 데이터셋으로 푼다',
    indicators VARCHAR(500) COMMENT '측정할 품질 지표 키 (쉼표 구분, NULL 이면 전체)',
    schedule_type VARCHAR(20) NOT NULL DEFAULT 'NONE' COMMENT '주기 (NONE/HOURLY/DAILY/WEEKLY/MONTHLY)',
    schedule_time VARCHAR(5) COMMENT '실행 시각 HH:MM (DAILY/WEEKLY/MONTHLY)',
    schedule_day INT COMMENT 'WEEKLY: 요일 0(월)~6(일), MONTHLY: 날짜 1~31 (없는 날은 말일)',
    schedule_interval_hours INT COMMENT 'HOURLY: N 시간마다',
    timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Seoul' COMMENT '주기를 해석하는 시간대',
    enabled BOOLEAN NOT NULL DEFAULT TRUE COMMENT '사용 여부 (false 면 주기 실행 안 함)',
    next_run_at TIMESTAMP NULL COMMENT '다음 주기 실행 시각',
    created_by VARCHAR(200) COMMENT '만든 사람',
    updated_by VARCHAR(200) COMMENT '마지막으로 고친 사람',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    INDEX ix_catalog_quality_jobs_next_run_at (next_run_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='품질 진단 작업 — 대상·품질 지표·주기의 정의';

CREATE TABLE IF NOT EXISTS catalog_quality_job_runs (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    job_id INT NOT NULL COMMENT '품질 진단 작업 (catalog_quality_jobs(id) 참조, CASCADE)',
    trigger_type VARCHAR(20) NOT NULL DEFAULT 'SCHEDULE' COMMENT '시작 방식 (SCHEDULE/MANUAL)',
    status VARCHAR(20) NOT NULL DEFAULT 'RUNNING' COMMENT '상태 (RUNNING/SUCCEEDED/PARTIAL/FAILED/CANCELLED/SKIPPED)',
    indicators VARCHAR(500) COMMENT '실행 시점의 품질 지표 키 (쉼표 구분, NULL 이면 전체)',
    targets_total INT NOT NULL DEFAULT 0 COMMENT '대상 데이터셋 수',
    runs_total INT NOT NULL DEFAULT 0 COMMENT '대기열에 넣은 데이터셋 실행 수',
    runs_succeeded INT NOT NULL DEFAULT 0 COMMENT '성공한 데이터셋 실행 수',
    runs_failed INT NOT NULL DEFAULT 0 COMMENT '실패·일부 실패·취소된 데이터셋 실행 수',
    skipped_json TEXT COMMENT '실행하지 않은 데이터셋과 사유 (JSON 배열)',
    checked_count BIGINT COMMENT '진단 건수 합계',
    error_count BIGINT COMMENT '오류 건수 합계',
    message TEXT COMMENT '실패·건너뜀 사유',
    requested_by VARCHAR(200) COMMENT '요청자 (주기 실행은 NULL)',
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '시작 시각',
    finished_at TIMESTAMP NULL COMMENT '종료 시각',
    INDEX ix_catalog_quality_job_runs_job_id (job_id),
    INDEX ix_catalog_quality_job_runs_status (status),
    FOREIGN KEY (job_id) REFERENCES catalog_quality_jobs(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='품질 진단 작업의 실행 1회 (작업 이력)';
ALTER TABLE catalog_quality_job_runs ADD COLUMN IF NOT EXISTS cancel_requested_by VARCHAR(200) COMMENT '취소 요청자 (값이 있으면 마감할 때 CANCELLED)';

ALTER TABLE catalog_quality_runs ADD COLUMN IF NOT EXISTS job_run_id INT COMMENT '이 실행을 넣은 작업 실행 (직접 요청한 실행은 NULL)';
ALTER TABLE catalog_quality_runs ADD COLUMN IF NOT EXISTS indicators VARCHAR(500) COMMENT '측정한 품질 지표 키 (쉼표 구분, NULL 이면 전체)';
-- 측정할 품질 지표(미리 정의한 지표) 선택 — 배치 작업·배치 실행·진단 실행
ALTER TABLE catalog_quality_jobs ADD COLUMN IF NOT EXISTS definition_ids VARCHAR(2000) COMMENT '측정할 품질 지표 ID (catalog_quality_definition, 쉼표 구분, NULL 이면 전체)';
-- 진단과 함께 프로파일도 대기열에 넣기 (TODO-095)
ALTER TABLE catalog_quality_jobs ADD COLUMN IF NOT EXISTS include_profile BOOLEAN NOT NULL DEFAULT FALSE COMMENT '진단과 함께 프로파일(컬럼 통계 수집) 실행도 대기열에 넣는다 (규칙 없는 대상 데이터셋도 프로파일)';
-- 작업 실행의 오류율이 이 값(%)을 넘으면 알림 (TODO-089, 알림 규칙 QUALITY_JOB_FAILED)
ALTER TABLE catalog_quality_jobs ADD COLUMN IF NOT EXISTS alert_error_rate DECIMAL(7,4) COMMENT '오류율 알림 임계(%) - 작업 실행의 오류율이 이 값을 넘으면 QUALITY_JOB_FAILED 알림 (NULL 이면 실패만 알림)';
ALTER TABLE catalog_quality_job_runs ADD COLUMN IF NOT EXISTS definition_ids VARCHAR(2000) COMMENT '실행 시점에 고른 품질 지표 ID (쉼표 구분, NULL 이면 전체)';
ALTER TABLE catalog_quality_runs ADD COLUMN IF NOT EXISTS definition_ids VARCHAR(2000) COMMENT '측정한 품질 지표 ID (쉼표 구분, NULL 이면 가리지 않음)';
CREATE INDEX IF NOT EXISTS ix_catalog_quality_runs_job_run_id ON catalog_quality_runs (job_run_id);
ALTER TABLE catalog_quality_result ADD COLUMN IF NOT EXISTS run_id INT COMMENT '이 결과를 만든 진단 실행 (서버 검증·외부 반입은 NULL)';
CREATE INDEX IF NOT EXISTS ix_catalog_quality_result_run_id ON catalog_quality_result (run_id);
-- 규칙마다 가장 최근 결과를 찾는 조회(service._latest_results — 완료 처리의 이어받기 · 점수 재계산) (TODO-094)
CREATE INDEX IF NOT EXISTS ix_quality_result_rule_checked ON catalog_quality_result (rule_id, checked_at, id);
ALTER TABLE catalog_quality_runs ADD CONSTRAINT fk_quality_runs_job_run_id FOREIGN KEY IF NOT EXISTS (job_run_id) REFERENCES catalog_quality_job_runs(id) ON DELETE SET NULL;
ALTER TABLE catalog_quality_result ADD CONSTRAINT fk_quality_result_run_id FOREIGN KEY IF NOT EXISTS (run_id) REFERENCES catalog_quality_runs(id) ON DELETE SET NULL;

-- Data Quality - 규칙의 도메인: 같은 유형을 품질 지표 16개로 나눈다 (TODO-091)
ALTER TABLE catalog_quality_rule ADD COLUMN IF NOT EXISTS domain VARCHAR(32) COMMENT '품질 지표를 가르는 도메인 (CODE/YN, AMOUNT/QUANTITY/RATE, TIME_ORDER/SEQUENCE). NULL 이면 컬럼 이름으로 정함';

-- 품질 지표 — 미리 정해 두고 컬럼에 할당하는 진단 기준. 할당하면 그 컬럼에 이 지표를 가리키는 규칙이 생긴다
CREATE TABLE IF NOT EXISTS catalog_quality_definition (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    name VARCHAR(255) NOT NULL COMMENT '지표 이름 (고유)',
    category VARCHAR(32) NOT NULL COMMENT '분류 — 관리지침 진단 기준 키 (DATE/YN/CODE/AMOUNT/QUANTITY/RATE/NUMBER/REQUIRED/DUPLICATE/BROKEN_TEXT/WHITESPACE)',
    check_type VARCHAR(50) NOT NULL COMMENT '규칙 유형 (NOT_NULL/UNIQUE/DATE_FORMAT/REGEX/ACCEPTED_VALUES/MIN_VALUE/MAX_VALUE/BROKEN_TEXT/WHITESPACE)',
    expected_value TEXT COMMENT '기준값 — 날짜 형식·허용 값·범위·정규식',
    threshold DECIMAL(5,2) DEFAULT 100.00 COMMENT '통과 임계값 (%)',
    severity VARCHAR(16) NOT NULL DEFAULT 'WARNING' COMMENT '심각도 (BREAKING/WARNING/INFO)',
    description TEXT COMMENT '설명',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    UNIQUE KEY uq_quality_definition_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='품질 지표 — 미리 정해 두고 컬럼에 할당하는 진단 기준';

ALTER TABLE catalog_quality_rule ADD COLUMN IF NOT EXISTS definition_id INT NULL COMMENT '할당된 품질 지표 (catalog_quality_definition(id) 참조). NULL 이면 데이터셋에서 직접 정한 규칙';
CREATE INDEX IF NOT EXISTS idx_quality_rule_definition ON catalog_quality_rule (definition_id);
ALTER TABLE catalog_quality_rule ADD CONSTRAINT fk_quality_rule_definition FOREIGN KEY IF NOT EXISTS (definition_id) REFERENCES catalog_quality_definition(id) ON DELETE SET NULL;

-- AI-Ready 메타데이터 — 「공공데이터의 인공지능 친화적 관리 가이드라인」 항목 (TODO-096 1단계,
-- design/ai-ready-public-data-guideline-review.md §5.2). 기존 설치 업그레이드용, 재실행 안전.
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS legal_basis TEXT NULL COMMENT '관련법령 (dct:references)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS publisher VARCHAR(200) NULL COMMENT '제공기관 (dct:publisher). NULL 이면 설정 ai_ready_publisher';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS landing_page VARCHAR(1000) NULL COMMENT '제공시스템 URL (dcat:landingPage)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS contact_email VARCHAR(255) NULL COMMENT '공용 문의 연락처 이메일 (dcat:contactPoint). NULL 이면 설정 ai_ready_contact_email';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS data_language VARCHAR(50) NULL COMMENT '언어 ISO 639-1 쉼표 구분 (dct:language). NULL 이면 설정 ai_ready_language';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS persistent_id VARCHAR(255) NULL COMMENT '영구 식별자 (dct:identifier). NULL 이면 URN';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS temporal_start DATE NULL COMMENT '시간범위 시작 (dct:temporal)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS temporal_end DATE NULL COMMENT '시간범위 끝 (dct:temporal)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS spatial_coverage VARCHAR(255) NULL COMMENT '공간범위 (dct:spatial)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS data_version VARCHAR(50) NULL COMMENT '데이터 버전 (owl:versionInfo)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS version_notes TEXT NULL COMMENT '버전 노트 — 이전 버전 대비 변경 사항 (adms:versionNotes)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS license VARCHAR(30) NULL COMMENT '라이선스 코드 (KOGL-1~4/CC-BY-4.0 등/CUSTOM). NULL 이면 설정 ai_ready_license';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS license_url VARCHAR(1000) NULL COMMENT '라이선스·이용약관 URL';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS rights TEXT NULL COMMENT '저작권·이용 조건 (dct:rights)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS allowed_uses VARCHAR(100) NULL COMMENT '허용 이용 유형 쉼표 구분 (VIEW/ANALYSIS/COMBINE/AI_TRAINING)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS contains_synthetic VARCHAR(5) NULL COMMENT '합성 데이터 포함 여부 (true/false)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS contains_machine_annotation VARCHAR(5) NULL COMMENT '기계 자동 주석(라벨) 포함 여부 (true/false)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS data_biases TEXT NULL COMMENT '알려진 편향 (rai:dataBiases)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS known_limitations TEXT NULL COMMENT '한계·해석 유의사항 (rai:knownLimitations)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS missing_data_info TEXT NULL COMMENT '결측 비율·사유·처리 방식 (rai:dataCollectionMissingData)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS missing_value_notation VARCHAR(100) NULL COMMENT '결측·특수값 표기 규칙';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS privacy_measures TEXT NULL COMMENT '개인정보 보호조치 — 비식별·가명처리 방식, 적정성 검토';
-- 데이터 카드 '사용 시 고려사항' (TODO-150)
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS social_impact TEXT NULL COMMENT '사회적 영향 — 활용 시 기대 효과·우려 (rai:dataSocialImpact)';
ALTER TABLE catalog_datasets ADD COLUMN IF NOT EXISTS risk_mitigation TEXT NULL COMMENT '리스크 완화 권고 — 이용자가 지킬 조치';

-- AI-Ready 체크리스트 수동 판정 (TODO-096 2단계, app/catalog/ai_ready_check.py). 자동 판정은 저장하지 않고 조회 때 계산한다.
CREATE TABLE IF NOT EXISTS catalog_ai_ready_judgment (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '데이터셋 ID (catalog_datasets(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    item_key VARCHAR(10) NOT NULL COMMENT '체크리스트 항목 키 — C01~C33(공통), T1~T5(유형별)',
    status VARCHAR(10) NOT NULL COMMENT 'PASS(적정) / FAIL(미흡) / NA(해당없음)',
    note TEXT NULL COMMENT '판정 근거 — 문서 링크·메모',
    judged_by VARCHAR(200) NULL COMMENT '판정한 사용자',
    judged_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '판정 시각',
    CONSTRAINT uq_ai_ready_judgment UNIQUE (dataset_id, item_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='AI-Ready 체크리스트 항목의 수동 판정 — 자동 판정보다 우선';
CREATE INDEX IF NOT EXISTS ix_catalog_ai_ready_judgment_dataset_id ON catalog_ai_ready_judgment (dataset_id);

-- 데이터셋 배포본 (TODO-096 3단계, dcat:Distribution). Argus 는 데이터를 배포하지 않고 위치·형식·용량·체크섬만 기록한다.
CREATE TABLE IF NOT EXISTS catalog_dataset_distribution (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '데이터셋 ID (catalog_datasets(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    title VARCHAR(200) NULL COMMENT '배포본 이름 (dct:title)',
    description TEXT NULL COMMENT '설명 (dct:description)',
    format VARCHAR(30) NULL COMMENT '형식 (dct:format) — CSV/JSON/PARQUET/API 등',
    media_type VARCHAR(100) NULL COMMENT 'MIME (dcat:mediaType). NULL 이면 형식에서 정함',
    access_url VARCHAR(1000) NOT NULL COMMENT '접속 URL (dcat:accessURL)',
    download_url VARCHAR(1000) NULL COMMENT '내려받기 URL (dcat:downloadURL)',
    byte_size BIGINT NULL COMMENT '용량 바이트 (dcat:byteSize)',
    checksum_algorithm VARCHAR(20) NULL COMMENT '체크섬 알고리즘 SHA-256/SHA-512/SHA-1/MD5 (spdx:algorithm)',
    checksum VARCHAR(200) NULL COMMENT '체크섬 값 16진수 (spdx:checksumValue)',
    ordinal INT NOT NULL DEFAULT 0 COMMENT '표시 순서',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='데이터셋 배포본 (dcat:Distribution)';
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_distribution_dataset_id ON catalog_dataset_distribution (dataset_id);

-- 오류 신고·개선 요청 처리 (TODO-096 4단계, 체크리스트 C31). 데이터셋의 최상위 댓글 중 분류가 bug·suggestion 인 것만 값이 있다.
ALTER TABLE catalog_comments ADD COLUMN IF NOT EXISTS status VARCHAR(20) NULL COMMENT '오류 신고·개선 요청 처리 상태 OPEN/IN_PROGRESS/RESOLVED/REJECTED. 처리 대상이 아니면 NULL';
ALTER TABLE catalog_comments ADD COLUMN IF NOT EXISTS due_at TIMESTAMP NULL COMMENT '처리 기한 — 접수 시각 + 설정 ai_ready_report_due_days';
ALTER TABLE catalog_comments ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMP NULL COMMENT '해결·소명한 시각';
ALTER TABLE catalog_comments ADD COLUMN IF NOT EXISTS resolution TEXT NULL COMMENT '처리 결과 또는 소명 사유';
ALTER TABLE catalog_comments ADD COLUMN IF NOT EXISTS handled_by VARCHAR(100) NULL COMMENT '처리 상태를 마지막으로 바꾼 사용자';
CREATE INDEX IF NOT EXISTS ix_catalog_comments_status ON catalog_comments (entity_type, status);
UPDATE catalog_comments SET status = 'OPEN', due_at = DATE_ADD(created_at, INTERVAL 10 DAY)
 WHERE status IS NULL AND entity_type = 'dataset' AND parent_id IS NULL AND is_deleted = 0
   AND category IN ('bug', 'suggestion');

-- 데이터 버전 이력 (TODO-096 4단계, 체크리스트 C32). 데이터셋의 '버전'(owl:versionInfo)을 바꿀 때마다 한 줄.
CREATE TABLE IF NOT EXISTS catalog_dataset_version (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '데이터셋 ID (catalog_datasets(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    version VARCHAR(50) NOT NULL COMMENT '버전 라벨 (owl:versionInfo)',
    notes TEXT NULL COMMENT '버전 노트 — 이전 버전 대비 변경 사항 (adms:versionNotes)',
    created_by VARCHAR(200) NULL COMMENT '버전을 붙인 사용자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='데이터 버전 이력';
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_version_dataset_id ON catalog_dataset_version (dataset_id);
-- 이용자 평가 (TODO-096 남은 일 5, 가이드라인 §3 권고) — 데이터셋마다 사용자 한 명이 별점 하나(1~5)와 사용 사례(선택)
CREATE TABLE IF NOT EXISTS catalog_dataset_rating (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '데이터셋 ID (catalog_datasets(id) 참조, ON DELETE CASCADE)' REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    username VARCHAR(100) NOT NULL COMMENT '평가한 사용자 (삭제 권한 · 하나만 남기기 기준)',
    author_name VARCHAR(200) NULL COMMENT '표시명 "성이름(username)" — 쓸 때의 이름',
    rating INT NOT NULL COMMENT '별점 1~5',
    usage_case TEXT NULL COMMENT '사용 사례 (선택, 1000자까지)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    CONSTRAINT uq_dataset_rating_user UNIQUE (dataset_id, username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='데이터셋 이용자 평가 — 별점 · 사용 사례';
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_rating_dataset_id ON catalog_dataset_rating (dataset_id);

-- 데이터 사전 — 컬럼 단위·산정기준 (TODO-096, 체크리스트 C08). 담당자가 쓰는 값이라 수집(metadata-sync)이 덮어쓰지 않는다.
ALTER TABLE catalog_dataset_schemas ADD COLUMN IF NOT EXISTS unit VARCHAR(50) NULL COMMENT '단위 — 원, %, km, 명 등 (데이터 사전, Croissant sc:unitText). 수집이 덮어쓰지 않음';
ALTER TABLE catalog_dataset_schemas ADD COLUMN IF NOT EXISTS calculation TEXT NULL COMMENT '산정기준 — 값을 계산·집계하는 방식 (데이터 사전). 수집이 덮어쓰지 않음';

-- AI 제안의 근거 (TODO-096) — AI-Ready 초안의 관련법령 · 허용 이용 유형을 고른 이유. 제안 창에 보여 준다.
ALTER TABLE catalog_ai_generation_log ADD COLUMN IF NOT EXISTS reason TEXT NULL COMMENT '제안 근거 — AI-Ready 초안의 관련법령 · 허용 이용 유형을 고른 이유 (없으면 NULL)';

-- 수동 데이터셋 · 데이터 소스 매핑 (TODO-CAT-001, design/catalog-registration-design.md 4.2, 재실행 안전).
-- 수동 데이터셋(ARGUS 카탈로그의 수동 등록 데이터 소스 type='manual' 소속)이 실제로 어느 데이터 소스의 어느 테이블인지.
-- 매핑해도 데이터셋 소속 · URN 은 그대로이고, 수집은 매핑된 경로의 테이블을 건너뛴다.
CREATE TABLE IF NOT EXISTS catalog_dataset_source_maps (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    dataset_id INT NOT NULL COMMENT '수동 데이터셋 catalog_datasets(id) 참조 (데이터셋당 하나)',
    datasource_id INT NOT NULL COMMENT '실제 데이터 소스 catalog_datasources(id) 참조',
    remote_path VARCHAR(500) NOT NULL COMMENT '원천 경로 (원본 탐색의 경로 — 수집 데이터셋 qualified_name 과 같거나 그 끝부분, 대소문자 보존) — 데이터 소스 안에서 유일(비교는 대소문자 무시)',
    check_status VARCHAR(20) NULL COMMENT '마지막 원천 확인 결과 (MATCH/DIFF/NOT_FOUND/UNREACHABLE/UNSUPPORTED, NULL=확인 안 함)',
    check_detail TEXT NULL COMMENT '스키마 비교 상세 JSON (추가 · 누락 · 타입 다른 컬럼)',
    checked_at TIMESTAMP NULL COMMENT '마지막 원천 확인 시각',
    created_by VARCHAR(200) NULL COMMENT '매핑한 사용자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    CONSTRAINT uq_dataset_source_map_dataset UNIQUE (dataset_id),
    CONSTRAINT uq_dataset_source_map_path UNIQUE (datasource_id, remote_path),
    FOREIGN KEY (dataset_id) REFERENCES catalog_datasets(id) ON DELETE CASCADE,
    FOREIGN KEY (datasource_id) REFERENCES catalog_datasources(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='수동 데이터셋 → 실제 데이터 소스 · 원천 경로 매핑 (수집은 매핑된 경로를 건너뜀)';
CREATE INDEX IF NOT EXISTS ix_catalog_dataset_source_maps_datasource_id ON catalog_dataset_source_maps (datasource_id);
-- 수집 실행의 건너뜀 수 — 수동 데이터셋에 원천 매핑된 테이블은 수집하지 않는다(TODO-CAT-001)
ALTER TABLE catalog_datasource_sync_runs ADD COLUMN IF NOT EXISTS skipped_count INT NOT NULL DEFAULT 0 COMMENT '수동 데이터셋에 원천 매핑돼 건너뛴 테이블 수';
-- 수집 실행 이력 · 설정 표시 보완(TODO-031) — "이번 한 번만" 실행 구분, 대상 조회 진행, 범위 · 예약 변경자 분리
ALTER TABLE catalog_datasource_sync_runs ADD COLUMN IF NOT EXISTS scope_override TINYINT(1) NOT NULL DEFAULT 0 COMMENT '"이번 한 번만" — 저장 범위가 아닌 요청 범위로 돈 수동 실행';
ALTER TABLE catalog_datasource_sync_runs ADD COLUMN IF NOT EXISTS listing_done INT NULL COMMENT '대상 조회(LISTING) 단계에서 조회를 마친 컨테이너 수';
ALTER TABLE catalog_datasource_sync_runs ADD COLUMN IF NOT EXISTS listing_total INT NULL COMMENT '대상 조회(LISTING) 단계의 컨테이너 수 (모르면 NULL — 전체 범위)';
ALTER TABLE catalog_datasource_sync_settings ADD COLUMN IF NOT EXISTS scope_updated_by VARCHAR(200) NULL COMMENT '수집 범위를 마지막으로 바꾼 사용자';
ALTER TABLE catalog_datasource_sync_settings ADD COLUMN IF NOT EXISTS scope_updated_at TIMESTAMP NULL COMMENT '수집 범위를 마지막으로 바꾼 시각';
ALTER TABLE catalog_datasource_sync_settings ADD COLUMN IF NOT EXISTS schedule_updated_by VARCHAR(200) NULL COMMENT '예약 수집을 마지막으로 바꾼 사용자';
ALTER TABLE catalog_datasource_sync_settings ADD COLUMN IF NOT EXISTS schedule_updated_at TIMESTAMP NULL COMMENT '예약 수집을 마지막으로 바꾼 시각';

-- =========================================================================
-- 정보공유(사용자 포털) — 공지사항 · 활용 사례 · 자주 묻는 질문 (TODO-UI-004)
-- =========================================================================
CREATE TABLE IF NOT EXISTS argus_notice (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    category VARCHAR(20) NOT NULL DEFAULT 'NOTICE' COMMENT '구분 (NOTICE/INFO/NEW/API/MAINT)',
    title VARCHAR(300) NOT NULL COMMENT '제목',
    content LONGTEXT NOT NULL COMMENT '본문(정화한 HTML)',
    content_plain LONGTEXT COMMENT '검색용 평문',
    pinned TINYINT(1) NOT NULL DEFAULT 0 COMMENT '상단 고정',
    important TINYINT(1) NOT NULL DEFAULT 0 COMMENT '중요 — 게시할 때 전 사용자 알림',
    department VARCHAR(200) COMMENT '작성 부서',
    status VARCHAR(20) NOT NULL DEFAULT 'PUBLISHED' COMMENT 'DRAFT(초안) / PUBLISHED(게시)',
    maint_start TIMESTAMP NULL COMMENT '점검 시작(MAINT 구분)',
    maint_end TIMESTAMP NULL COMMENT '점검 종료(MAINT 구분)',
    view_count INT NOT NULL DEFAULT 0 COMMENT '조회수',
    notified_at TIMESTAMP NULL COMMENT '중요 공지 알림을 보낸 시각',
    published_at TIMESTAMP NULL COMMENT '게시 시각',
    author VARCHAR(100) NOT NULL COMMENT '작성자 username',
    author_name VARCHAR(200) COMMENT '작성자 표시명',
    updated_by VARCHAR(100) COMMENT '마지막 수정자',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='포털 공지사항 — 구분, 상단 고정, 중요(전 사용자 알림), 점검 기간';
CREATE INDEX IF NOT EXISTS ix_notice_list ON argus_notice (status, pinned, published_at);

CREATE TABLE IF NOT EXISTS argus_use_case (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    title VARCHAR(300) NOT NULL COMMENT '제목',
    summary VARCHAR(500) COMMENT '한두 줄 요약',
    content LONGTEXT COMMENT '본문(정화한 HTML)',
    content_plain LONGTEXT COMMENT '검색용 평문',
    case_type VARCHAR(20) NOT NULL DEFAULT 'SERVICE' COMMENT '유형 (SERVICE/REPORT/MODEL/ETC)',
    category_id INT COMMENT '업무 분야 — catalog_categories.id (FK 없음)',
    team VARCHAR(200) COMMENT '만든 팀',
    link_url VARCHAR(1000) COMMENT '서비스 주소(http/https)',
    status VARCHAR(20) NOT NULL DEFAULT 'PUBLISHED' COMMENT 'PUBLISHED(게시) / HIDDEN(숨김)',
    view_count INT NOT NULL DEFAULT 0 COMMENT '조회수',
    author VARCHAR(100) NOT NULL COMMENT '작성자 username',
    author_name VARCHAR(200) COMMENT '작성자 표시명',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='포털 활용 사례';
CREATE INDEX IF NOT EXISTS ix_use_case_list ON argus_use_case (status, created_at);

CREATE TABLE IF NOT EXISTS argus_use_case_asset (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    use_case_id INT NOT NULL COMMENT '활용 사례 id',
    kind VARCHAR(20) NOT NULL COMMENT 'dataset/api/mlflow/oci/agent/mcp',
    ref VARCHAR(300) NOT NULL COMMENT '데이터셋 id 또는 이름',
    label VARCHAR(300) COMMENT '보일 이름',
    sort_order INT NOT NULL DEFAULT 0 COMMENT '표시 순서',
    CONSTRAINT fk_use_case_asset_case FOREIGN KEY (use_case_id) REFERENCES argus_use_case(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='활용 사례에 쓰인 데이터';
CREATE INDEX IF NOT EXISTS ix_use_case_asset_ref ON argus_use_case_asset (kind, ref);

CREATE TABLE IF NOT EXISTS argus_faq (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    category VARCHAR(100) NOT NULL COMMENT '분야',
    question VARCHAR(500) NOT NULL COMMENT '질문',
    answer LONGTEXT NOT NULL COMMENT '답(정화한 HTML)',
    answer_plain LONGTEXT COMMENT '검색용 평문',
    sort_order INT NOT NULL DEFAULT 0 COMMENT '표시 순서',
    published TINYINT(1) NOT NULL DEFAULT 1 COMMENT '게시 여부',
    view_count INT NOT NULL DEFAULT 0 COMMENT '조회수',
    author VARCHAR(100) NOT NULL COMMENT '작성자 username',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='포털 자주 묻는 질문';

-- ---------------------------------------------------------------------------
-- 데이터 요청 지원센터 — 데이터 제공 요청(TODO-UI-007). 오류 신고는 catalog_comments 신고(TODO-096)를 쓴다.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS argus_data_request (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    req_code VARCHAR(32) UNIQUE COMMENT '접수번호(REQ-연도-id)',
    req_type VARCHAR(20) NOT NULL COMMENT 'NEW · ADD_FIELDS · REFRESH',
    title VARCHAR(300) NOT NULL COMMENT '요청 데이터명',
    content LONGTEXT NOT NULL COMMENT '상세 내용(정화한 HTML)',
    content_plain LONGTEXT COMMENT '검색용 평문',
    purpose VARCHAR(20) NOT NULL COMMENT '이용 목적',
    owner_dept VARCHAR(200) COMMENT '소유 부서(선택)',
    period_from DATE COMMENT '희망 이용 기간 시작',
    period_to DATE COMMENT '희망 이용 기간 끝',
    status VARCHAR(16) NOT NULL DEFAULT 'SUBMITTED' COMMENT 'SUBMITTED · IN_REVIEW · IN_PROGRESS · DONE · REJECTED · CANCELLED',
    requester VARCHAR(100) NOT NULL COMMENT '신청자 username',
    requester_name VARCHAR(200) COMMENT '신청자 표시명',
    requester_dept VARCHAR(200) COMMENT '신청자 부서',
    assignee VARCHAR(100) COMMENT '처리 담당 username',
    result_dataset_id INT COMMENT '제공 완료 때 연결한 데이터셋',
    closed_at TIMESTAMP NULL COMMENT '완료 · 반려 시각',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '생성 시각',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '수정 시각',
    INDEX ix_data_request_requester (requester, created_at),
    INDEX ix_data_request_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='데이터 제공 요청';

CREATE TABLE IF NOT EXISTS argus_data_request_event (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    request_id INT NOT NULL COMMENT '요청 id',
    kind VARCHAR(16) NOT NULL COMMENT 'SUBMIT · COMMENT · STATUS · ASSIGN · REOPEN · CANCEL',
    actor VARCHAR(100) NOT NULL COMMENT '한 사람 username',
    actor_name VARCHAR(200) COMMENT '한 사람 표시명',
    from_status VARCHAR(16) COMMENT '이전 상태',
    to_status VARCHAR(16) COMMENT '바뀐 상태',
    body LONGTEXT COMMENT '의견 · 답변(정화한 HTML)',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '시각',
    INDEX ix_data_request_event_req (request_id, id),
    CONSTRAINT fk_data_request_event FOREIGN KEY (request_id) REFERENCES argus_data_request(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='데이터 제공 요청 처리 기록';

-- ---------------------------------------------------------------------------
-- 마이페이지 — 관심 데이터(TODO-UI-008)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS argus_user_favorite (
    id INT AUTO_INCREMENT PRIMARY KEY COMMENT 'PK',
    username VARCHAR(200) NOT NULL COMMENT '사용자 username',
    target_type VARCHAR(20) NOT NULL COMMENT 'dataset · api · model · agent',
    target_key VARCHAR(255) NOT NULL COMMENT '데이터셋은 id, 나머지는 이름',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP COMMENT '담은 시각',
    CONSTRAINT uq_user_favorite UNIQUE (username, target_type, target_key),
    INDEX ix_argus_user_favorite_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='관심 데이터';
