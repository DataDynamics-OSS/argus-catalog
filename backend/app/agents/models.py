# SPDX-License-Identifier: Apache-2.0
"""AI Agent 카탈로그의 SQLAlchemy ORM 모델 정의.

데이터셋/모델 카탈로그와 동급의 1급 엔티티로 AI 에이전트를 등록·관리한다.
기존 메타데이터 위에 "에이전트 고유" 속성(tools, MCP, 실행정책, 가드레일,
거버넌스, 평가/관측)을 얹는 형태로 설계되었다. 설계 근거는
``design/ai-agent-catalog.md`` 의 통합 메타데이터 모델(G1~G12) 참조.

주요 테이블:
  - ``catalog_ai_agents``              : 메인 엔티티 (식별/모델/실행/인터페이스/거버넌스/관측)
  - ``catalog_ai_agent_versions``      : 사양 버전 이력 (system_prompt 스냅샷 포함)
  - ``catalog_ai_agent_tools``         : 호출 가능 도구 + 스키마
  - ``catalog_ai_agent_mcp_servers``   : 연결된 MCP 서버
  - ``catalog_ai_agent_lineage``       : 에이전트 ↔ 에이전트/모델/데이터셋 의존 관계
  - ``catalog_ai_agent_skills``        : 외부에 내세우는 스킬 (A2A AgentSkill)
  - ``catalog_ai_agent_data_access``   : 읽거나 쓰는 데이터 소스·데이터셋

이름/버전 규칙:
  - ``name``    : 전사 고유 식별자 (예: ``cs.payment-refund-assistant``)
  - ``urn``     : ``{name}.agent`` (예: ``cs.payment-refund-assistant.agent``)
  - ``version`` : SemVer 문자열 (예: ``1.3.0-release``)

상태(``status``) 라이프사이클:
  ``draft`` → ``staging`` → ``active`` → ``blocked`` / ``deprecated`` / ``retired``
  삭제는 하드 삭제(하위 테이블 FK CASCADE)이며 소프트 삭제 상태는 따로 없다.
  목록 조회는 ``retired`` 도 기본으로 제외하지 않고 ``status`` 필터로만 좁힌다.

JSON 컬럼:
  capabilities/input_schema/output_schema/guardrails 등 구조화 메타데이터는
  SQLAlchemy 제네릭 ``JSON`` 타입으로 저장한다(PostgreSQL JSON / MariaDB JSON).
"""

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)

from app.core.database import BIG_ID, Base


class AIAgent(Base):
    """등록된 AI 에이전트 (메인 엔티티).

    스칼라 컬럼은 검색·필터·정렬 대상 핵심 속성을, JSON 컬럼은 구조화된
    에이전트 고유 메타데이터(입출력 계약, 가드레일, RAG 설정 등)를 담는다.
    """

    __tablename__ = "catalog_ai_agents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 전사 고유 식별자 (display 가 아닌 머신용 키)
    name = Column(String(255), nullable=False, unique=True)
    # URN: {name}.agent (service._generate_agent_urn)
    urn =Column(String(500), nullable=False, unique=True)
    # UI 노출명
    display_name = Column(String(255))
    # LLM 자동생성 + 휴먼 승인 대상
    description = Column(Text)
    # SemVer 문자열 (결정 2)
    version = Column(String(50), nullable=False, default="0.1.0")
    # draft / staging / active / blocked / deprecated / retired
    status = Column(String(20), nullable=False, default="draft")
    owner_email = Column(String(200))
    department = Column(String(200))
    # 데이터분석 / 고객지원 / 코드생성 등
    category = Column(String(100))

    # --- 모델 정보 (G3): 자유 문자열 + 선택적 사내 레지스트리 FK (결정 4) ---
    base_model = Column(String(255))
    base_model_ref = Column(
        Integer,
        ForeignKey("catalog_registered_models.id", ondelete="SET NULL"),
        nullable=True,
    )
    model_provider = Column(String(100))

    # --- 아키텍처 / 실행 (G5) ---
    framework = Column(String(100))
    # ReAct / Plan-Execute / Sequential / Reflection
    execution_policy = Column(String(50))
    max_steps = Column(Integer)
    # stateless / short-term / long-term
    memory_type = Column(String(30))
    is_multi_agent = Column(Boolean, nullable=False, default=False)

    # --- 인터페이스 / 호출 (G7) ---
    endpoint = Column(String(1000))
    # REST / MCP / A2A
    protocol = Column(String(30))
    # sync / async / streaming
    invocation_method = Column(String(30))
    # 스트리밍 응답 지원 여부 (A2A 카드 streaming)
    streaming = Column(Boolean, nullable=False, server_default="false")
    # API key / OAuth2.1(PKCE) / SSO
    auth_method = Column(String(50))

    # --- 거버넌스 / 보안 (G8) — "그림자 액션" 방지 1차 필수 ---
    pii_handling = Column(String(30))
    data_residency = Column(String(100))
    budget_limit = Column(Numeric(12, 4))
    hitl_required = Column(Boolean, nullable=False, default=False)
    audit_log_ref = Column(String(500))

    # --- 위험 등급·규제 준수 (TODO-020) ---
    # minimal / limited / high / prohibited (EU AI Act 4단계와 같은 이름)
    risk_tier = Column(String(20))
    risk_rationale = Column(Text)  # 등급을 매긴 근거
    impact_assessed_at = Column(Date)  # 영향 평가 수행일
    # passed / conditional / failed / pending
    impact_assessment_result = Column(String(20))
    impact_assessment_ref = Column(String(1000))  # 평가 문서 위치
    compliance = Column(JSON)  # list[str] 준수 대상 (예: ["PIPA", "EU AI Act", "ISO 42001"])
    log_retention_days = Column(Integer)  # 호출·판단 로그 보존 기간(일)
    # advisory(제안만) / supervised(사람 승인 후 실행) / autonomous(자율 실행)
    autonomy_level = Column(String(20))

    # --- 실행 신원·권한·위임 (TODO-021) ---
    # service_account / oauth_client / workload / user_delegated
    identity_type = Column(String(30))
    identity_principal = Column(String(255))  # 계정 ID·client_id·SPIFFE ID 등
    identity_provider = Column(String(100))  # keycloak / ldap / k8s / aws-iam ...
    granted_scopes = Column(JSON)  # list[str] 부여된 권한 범위
    on_behalf_of = Column(Boolean, nullable=False, server_default="false")  # 사용자 대신 실행(OBO)

    # --- 관측 / 성능 (G9) — 미터링 집계 캐시 ---
    latency_p50 = Column(Integer)
    latency_p95 = Column(Integer)
    error_rate = Column(Numeric(5, 4))
    avg_token_usage = Column(Integer)
    cost_per_call = Column(Numeric(12, 6))
    # 성공률·평점·에러빈도 종합 신뢰등급 (파생, G10)
    reputation_score = Column(Numeric(5, 2))

    # --- 구조화 메타데이터 (JSON) ---
    capabilities = Column(JSON)  # list[str]
    input_schema = Column(JSON)  # JSON Schema dict
    output_schema = Column(JSON)  # JSON Schema dict
    supported_languages = Column(JSON)  # list[str] e.g. ["ko","en"]
    use_cases = Column(JSON)  # list[str]
    limitations = Column(JSON)  # list[str]
    inference_params = Column(JSON)  # dict (temperature, top_p ...)
    guardrails = Column(JSON)  # dict (입출력 필터, 금지 행위)
    rag_config = Column(JSON)  # dict (vectorstore, retriever, top_k)
    network_allowlist = Column(JSON)  # list[str] egress 허용 도메인
    dlp_policies = Column(JSON)  # list[str]
    hitl_config = Column(JSON)  # dict (중요 액션 사람 서명 정책)
    sub_agents = Column(JSON)  # list[dict] 하위 에이전트 구성
    tags = Column(JSON)  # list[str] (MVP: 단순 문자열 태그)
    # 기본 입출력 MIME 형식 (A2A defaultInputModes/defaultOutputModes, TODO-024)
    default_input_modes = Column(JSON)  # list[str]
    default_output_modes = Column(JSON)  # list[str]

    # --- 라이프사이클 / 사용 통계 (G12) ---
    usage_count = Column(Integer, nullable=False, default=0)
    last_invoked_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    created_by = Column(String(200))
    updated_by = Column(String(200))

    # --- 관리 방식 (정의 파일 일괄 등록) ---
    # ui: 화면/개별 API 로 등록, manifest: 정의 파일(agent.yaml) 반영으로 관리,
    # discovered: 미등록 에이전트 발견 기록에서 초안으로 등록
    managed_by = Column(String(20), nullable=False, server_default="ui")
    source_ref = Column(String(1000))  # 정의 파일 위치(저장소·경로) — 반영 도구가 넘김
    last_applied_at = Column(DateTime(timezone=True))
    last_applied_by = Column(String(200))


class AIAgentVersion(Base):
    """에이전트 사양 버전 이력 (system_prompt 스냅샷 포함).

    SemVer 문자열을 키로 사용한다. 새 버전 생성 시 당시의 system_prompt 와
    변경 사유(changelog)를 함께 보관해 롤백/감사를 지원한다.
    """

    __tablename__ = "catalog_ai_agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), nullable=False
    )
    # SemVer 문자열
    version = Column(String(50), nullable=False)
    # Git repo, 아티팩트 경로 등 사양 원본 위치
    source = Column(String(1000))
    # 해당 버전의 system_prompt 스냅샷 (버전 관리 대상)
    system_prompt = Column(Text)
    changelog = Column(Text)
    status = Column(String(30), nullable=False, default="active")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    created_by = Column(String(200))


class AIAgentTool(Base):
    """에이전트가 자율 판단 하에 호출할 수 있는 도구 + 스키마 (G4)."""

    __tablename__ = "catalog_ai_agent_tools"

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(200), nullable=False)
    description = Column(Text)
    # 함수 호출 파라미터 스키마 (JSON Schema)
    tool_schema = Column(JSON)
    # 위험도(low/medium/high/critical) 및 실행 전 승인 필요 여부
    risk = Column(String(20))
    requires_approval = Column(Boolean, nullable=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AIAgentMcpServer(Base):
    """에이전트가 연결한 Model Context Protocol(MCP) 서버 (G4)."""

    __tablename__ = "catalog_ai_agent_mcp_servers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(200), nullable=False)
    url = Column(String(1000))
    # API key / OAuth2.1 / none
    auth_method = Column(String(50))
    description = Column(Text)
    # MCP Server 카탈로그 배포 인스턴스 참조 (NULL = 직접 입력한 "미등록 MCP")
    mcp_deployment_id = Column(
        Integer, ForeignKey("catalog_mcp_deployments.id", ondelete="SET NULL")
    )
    # 에이전트별 허용 범위 (NULL = 인스턴스에서 노출·승인된 전체)
    allowed_groups = Column(JSON)
    allowed_tools = Column(JSON)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AIAgentSkill(Base):
    """에이전트가 외부에 내세우는 스킬 (A2A AgentSkill, TODO-024).

    도구(tool)는 에이전트가 내부에서 호출하는 함수이고, 스킬은 호출자에게 "이 에이전트가 할 수 있는 일"
    을 알리는 단위다. 에이전트 카드의 ``skills[]`` 로 내보낸다.
    """

    __tablename__ = "catalog_ai_agent_skills"
    __table_args__ = (UniqueConstraint("agent_id", "skill_key"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), nullable=False
    )
    skill_key = Column(String(100), nullable=False)  # A2A skill id (에이전트 안에서 고유)
    name = Column(String(200), nullable=False)
    description = Column(Text)
    tags = Column(JSON)  # list[str]
    examples = Column(JSON)  # list[str] 예시 요청
    input_modes = Column(JSON)  # list[str] MIME (NULL = 에이전트 기본값)
    output_modes = Column(JSON)  # list[str] MIME (NULL = 에이전트 기본값)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AIAgentDataAccess(Base):
    """에이전트가 읽거나 쓰는 데이터 소스·데이터셋 (TODO-019).

    ``datasource_id`` 와 ``dataset_id`` 중 정확히 하나를 채운다. 데이터셋·데이터 소스 상세의
    "이 자원을 쓰는 에이전트" 역방향 조회에 쓴다.
    """

    __tablename__ = "catalog_ai_agent_data_access"
    __table_args__ = (
        CheckConstraint("(datasource_id IS NULL) <> (dataset_id IS NULL)", name="ck_ai_agent_data_access_one_target"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    datasource_id = Column(
        Integer, ForeignKey("catalog_datasources.id", ondelete="CASCADE"), index=True
    )
    dataset_id = Column(
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), index=True
    )
    # read / write / read_write
    access = Column(String(20), nullable=False, default="read")
    description = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AIAgentLineage(Base):
    """에이전트 ↔ 다른 에이전트/모델/데이터셋 의존 관계 (G11).

    ``relation`` 으로 방향/성격을 구분한다:
      - ``depends_on``  : 이 에이전트가 의존하는 대상
      - ``consumed_by`` : 이 에이전트를 호출하는 주체
      - ``related``     : 연관 에이전트
    ``target_type`` 은 ``agent`` / ``model`` / ``dataset``, ``target_ref`` 는
    대상의 name 또는 URN(외부 대상도 자유 문자열로 허용).
    """

    __tablename__ = "catalog_ai_agent_lineage"

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), nullable=False
    )
    # agent / model / dataset
    target_type = Column(String(20), nullable=False, default="agent")
    # 대상 name 또는 URN
    target_ref = Column(String(500), nullable=False)
    # depends_on / consumed_by / related
    relation = Column(String(20), nullable=False, default="depends_on")
    description = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AIAgentEval(Base):
    """에이전트 평가 결과 (G10).

    판독전용 LLM/벤치마크/휴먼 피드백이 산출한 정성·정량 점수를 적재한다.
    실제 채점은 외부 Execution Plane(또는 평가 잡)이 수행하고, 카탈로그는
    결과만 수신·집계한다(Control/Execution Plane 분리 — 결정 3).

    ``eval_type`` 예시: accuracy / task_success / hallucination / safety /
    user_rating. ``metric_value`` 는 0~1 정규화 권장(평판 점수 산출에 사용).
    """

    __tablename__ = "catalog_ai_agent_evals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), nullable=False
    )
    # 평가 대상 사양 버전 (SemVer, nullable)
    version = Column(String(50))
    # accuracy / task_success / hallucination / safety / user_rating ...
    eval_type = Column(String(50), nullable=False)
    metric_key = Column(String(100), nullable=False)
    metric_value = Column(Numeric(10, 4), nullable=False)
    # 평가 데이터셋/케이스 참조
    dataset_ref = Column(String(500))
    passed = Column(Boolean)
    notes = Column(Text)
    evaluated_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    created_by = Column(String(200))


class AIAgentInvocationLog(Base):
    """에이전트 호출 미터링 원장 (G9·G12).

    외부 런타임이 호출마다 텔레메트리(토큰·비용·지연·성공여부·소비자)를
    push 한다. 집계 결과는 메인 엔티티의 관측 컬럼(latency_p50/p95,
    error_rate, avg_token_usage, cost_per_call, usage_count, reputation_score)에
    캐시된다.
    """

    __tablename__ = "catalog_ai_agent_invocation_log"

    id = Column(BIG_ID, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    invoked_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    # 호출 주체 (사용자/팀/에이전트 식별자)
    consumer = Column(String(200))
    # success / error
    status = Column(String(20), nullable=False, default="success")
    error_type = Column(String(100))
    latency_ms = Column(Integer)
    input_tokens = Column(Integer)
    output_tokens = Column(Integer)
    cost = Column(Numeric(12, 6))
    session_id = Column(String(200))


class AIAgentInvocationDaily(Base):
    """호출 미터링 일 단위 누적 — (에이전트, 일(UTC), 소비자, 칸)마다 한 행.

    수집(``POST /invocations``)은 원장에 한 행을 넣고 이 행에 더하기만 한다. 미터링 조회와 에이전트 관측 캐시 컬럼은
    원장 전체가 아니라 이 표에서 계산하므로 원장이 쌓여도 수집·조회 비용이 늘지 않는다. 소비자가 없으면 ``consumer`` 는 ''.
    """

    __tablename__ = "catalog_ai_agent_invocation_daily"

    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), primary_key=True
    )
    day = Column(Date, primary_key=True)
    consumer = Column(String(200), primary_key=True, default="")
    # 같은 (에이전트, 일, 소비자)에 수집이 몰릴 때 한 행의 잠금을 기다리지 않도록 나눈 칸(0~15, 요청마다 무작위). 조회는 칸을 합한다.
    shard = Column(SmallInteger, primary_key=True, default=0, autoincrement=False)
    total_count = Column(BigInteger, nullable=False, default=0)
    success_count = Column(BigInteger, nullable=False, default=0)
    input_tokens = Column(BigInteger, nullable=False, default=0)
    output_tokens = Column(BigInteger, nullable=False, default=0)
    cost = Column(Numeric(18, 6), nullable=False, default=0)
    # 지연 값이 있는 호출 수 · 지연 합(ms) — 평균 지연용
    latency_count = Column(BigInteger, nullable=False, default=0)
    latency_sum = Column(BigInteger, nullable=False, default=0)
    last_invoked_at = Column(DateTime(timezone=True))
    # 마지막으로 더한 시각 — 관측 캐시 갱신 작업이 바뀐 에이전트만 고르는 데 쓴다
    updated_at = Column(DateTime(timezone=True), index=True)


class AIAgentInvocationLatency(Base):
    """호출 지연 히스토그램 일 단위 누적 — (에이전트, 일(UTC), 구간)마다 호출 수.

    구간 경계는 ``app.agents.metering.LATENCY_BOUNDS``(약 10% 간격 기하 구간)이고 p50/p95 는 이 표로 근사한다.
    """

    __tablename__ = "catalog_ai_agent_invocation_latency"

    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), primary_key=True
    )
    day = Column(Date, primary_key=True)
    bucket = Column(SmallInteger, primary_key=True, autoincrement=False)
    shard = Column(SmallInteger, primary_key=True, default=0, autoincrement=False)
    count = Column(BigInteger, nullable=False, default=0)


class AIAgentMeteringState(Base):
    """미터링 작업 상태 값(이름 → 정수). 옛 원장 일괄 집계(backfill) 진행 위치와 관측 캐시 갱신 기준 시각을 둔다."""

    __tablename__ = "catalog_ai_agent_metering_state"

    name = Column(String(50), primary_key=True)
    value = Column(BigInteger, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True))


class PolicyEpoch(Base):
    """정책 번들 변경 세대 — 정책 번들에 영향을 주는 표가 바뀔 때마다 1 씩 오른다(``app.agents.policy_cache``).

    정책 받기(``GET /ai-agents/{name}/policy``)는 이 값이 그대로면 미리 만든 번들을 그대로 돌려준다.
    한 행(id=1)만 둔다. 여러 프로세스·인스턴스가 같은 값을 보므로 어느 쪽에서 바꿔도 모두 다시 만든다.
    """

    __tablename__ = "catalog_policy_epoch"

    id = Column(Integer, primary_key=True, autoincrement=False)
    epoch = Column(BigInteger, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True))


class AIAgentHookEvent(Base):
    """집행(Enforcement) 훅 이벤트 — 외부 Execution Plane이 push 하는 감사 기록.

    Phase 3 연동 인터페이스(Control/Execution Plane 분리 — 결정 3)의 일부.
    카탈로그는 정책을 *정의*하고(``GET /policy``), 외부 런타임은 3-단계 인라인
    훅(Access / Pre-Execution / Post-Execution)에서 정책을 *집행*한 뒤 그 결과를
    이 테이블로 보고한다. 카탈로그는 집행을 수행하지 않고 결과만 수신·보관한다.

    예) egress 차단, PII 마스킹, HITL 승인 요청/승인, 예산 초과 거부.
    """

    __tablename__ = "catalog_ai_agent_hook_events"
    # 에이전트별 최신순 조회(``list_hook_events``) · 보존 기간 정리
    __table_args__ = (Index("idx_ai_agent_hook_agent_time", "agent_id", "occurred_at"),)

    id = Column(BIG_ID, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    occurred_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    # access / pre_exec / post_exec
    stage = Column(String(20), nullable=False)
    # allow / deny / mask / require_approval / approved / modified
    decision = Column(String(30), nullable=False)
    # tool_call / network_egress / data_write / budget_spend / browse ...
    action_type = Column(String(50))
    # 대상(도메인/도구명/데이터셋 등)
    target = Column(String(500))
    # 발동된 정책 키 (network_allowlist / dlp_policies / hitl_config / guardrails ...)
    policy_ref = Column(String(100))
    reason = Column(Text)
    session_id = Column(String(200))
    consumer = Column(String(200))
    event_metadata = Column(JSON)


class AIAgentStatusHistory(Base):
    """에이전트 상태 변경 이력 (자동 기록)."""

    __tablename__ = "catalog_ai_agent_status_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("catalog_ai_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_status = Column(String(20))
    to_status = Column(String(20), nullable=False)
    note = Column(Text)
    changed_by = Column(String(200))
    changed_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class AIAgentDiscovery(Base):
    """미등록 에이전트 발견 기록.

    실행 환경이 카탈로그에 없는 이름으로 호출 기록·정책 판정 기록을 보내면(HTTP 404) 버리지 않고 이름별로 모은다.
    같은 이름은 한 행에 횟수·마지막 시각만 갱신한다. ``status``: new(처리 전) / ignored(무시) / registered(등록됨).
    설계: design/ai-agent-bulk-registration-design.md §5
    """

    __tablename__ = "catalog_ai_agent_discoveries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, unique=True)
    first_seen_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    last_seen_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    seen_count = Column(Integer, nullable=False, default=1)
    invocation_count = Column(Integer, nullable=False, default=0)  # 호출 기록으로 발견된 횟수
    hook_event_count = Column(Integer, nullable=False, default=0)  # 정책 판정 기록으로 발견된 횟수
    reported_by = Column(String(200))  # 마지막으로 보낸 계정(실행 환경 서비스 계정)
    last_consumer = Column(String(200))  # 마지막 호출자(호출 기록의 consumer)
    status = Column(String(20), nullable=False, default="new", index=True)
    agent_id = Column(Integer, ForeignKey("catalog_ai_agents.id", ondelete="SET NULL"))
    status_changed_by = Column(String(200))
    status_changed_at = Column(DateTime(timezone=True))


class AIAgentView(Base):
    """에이전트 목록의 저장된 보기(필터·정렬 조합).

    ``owner_sub`` 는 만든 사람(토큰 ``sub``). ``shared`` 면 모두에게 보이고, 만든 사람·관리자만 고치거나 지운다.
    ``query`` 는 목록 질의 값(dict). 설계: design/ai-agent-ownership-design.md §4.3
    """

    __tablename__ = "catalog_ai_agent_views"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    owner_sub = Column(String(100), nullable=False, index=True)
    owner_name = Column(String(200))
    shared = Column(Boolean, nullable=False, default=False, server_default="false")
    query = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# catalog_ai_agent_mcp_servers.mcp_deployment_id 가 참조하는 MCP Server 카탈로그 테이블을
# 같은 메타데이터에 등록한다(에이전트 모델만 import 하는 스크립트·테스트에서도 FK 해석 가능).
from app.mcp_servers import models as _mcp_models  # noqa: E402,F401, I001

# 정책 번들 캐시의 변경 감지(정책에 영향을 주는 표를 바꾼 커밋마다 catalog_policy_epoch 를 올린다)
from app.agents import policy_cache as _policy_cache  # noqa: E402, I001

_policy_cache.install()
