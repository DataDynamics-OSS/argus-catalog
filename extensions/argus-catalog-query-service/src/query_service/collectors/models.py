# SPDX-License-Identifier: Apache-2.0
"""query_history + lineage ORM 모델 (metadata-sync 에서 이전).

테이블명·컬럼은 기존과 동일하게 유지한다 — argus-relationship-analyzer 가 테이블명으로
raw SQL 읽고, 외부 SQL DDL 이 스키마를 전담하기 때문. 단 Hive 에는 hook 이 주는 권위
input/output(``inputs_json``/``outputs_json``)을 보존하도록 컬럼을 추가했다(배치 write-lineage용).
"""

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)

from query_service.database import Base


# ---------------------------------------------------------------------------
# query_history (수집 저장 대상)
# ---------------------------------------------------------------------------

class HiveQueryHistory(Base):
    """Hive 쿼리 실행 이력 — QueryAuditHook 이 push 한 이벤트를 저장."""

    __tablename__ = "argus_collector_hive_query_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    query_id = Column(String(256), nullable=False, unique=True, index=True)
    short_username = Column(String(128), nullable=True)
    username = Column(String(256), nullable=True)
    operation_name = Column(String(64), nullable=True)
    start_time = Column(BigInteger, nullable=True)
    end_time = Column(BigInteger, nullable=True)
    duration_ms = Column(BigInteger, nullable=True)
    query = Column(Text, nullable=True)
    status = Column(String(16), nullable=False, index=True)
    error_msg = Column(Text, nullable=True)
    datasource_id = Column(String(100), nullable=True, index=True)
    # hook 이 주는 권위 입출력 테이블(HookContext.getInputs()/getOutputs()) 보존 — 배치 write-lineage 가
    # SQL 파싱보다 우선 사용. JSON 배열 문자열(예: '["db.t1","db.t2"]').
    inputs_json = Column(Text, nullable=True)
    outputs_json = Column(Text, nullable=True)
    # hook 출력 테이블별 컬럼 순서(JSON 객체) — 배치가 컬럼 목록 없는 INSERT 를 위치로 매핑
    output_columns_json = Column(Text, nullable=True)
    received_at = Column(DateTime, server_default=func.now(), nullable=False)


class ImpalaQueryHistory(Base):
    """Impala 쿼리 실행 이력 — Cloudera Manager API(pull) 또는 Java Agent(push)에서 수집."""

    __tablename__ = "argus_collector_impala_query_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    query_id = Column(String(256), nullable=False, unique=True, index=True)
    query_type = Column(String(32), nullable=True)
    query_state = Column(String(32), nullable=True)
    statement = Column(Text, nullable=True)
    plan = Column(Text, nullable=True)
    database = Column(String(256), nullable=True)
    username = Column(String(256), nullable=True)
    connected_user = Column(String(256), nullable=True)
    delegate_user = Column(String(256), nullable=True)
    coordinator_host = Column(String(512), nullable=True)
    start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)
    duration_ms = Column(BigInteger, nullable=True)
    rows_produced = Column(BigInteger, nullable=True)
    datasource_id = Column(String(100), nullable=True, index=True)
    received_at = Column(DateTime, server_default=func.now(), nullable=False)

    # CM 폴러 ↔ Java Agent 동일 쿼리 병합 조회용(DDL 의 idx_impala_query_history_ds_start 와 동일)
    __table_args__ = (
        Index("idx_impala_query_history_ds_start", "datasource_id", "start_time"),
    )


class TrinoQueryHistory(Base):
    """Trino 쿼리 실행 이력 — EventListener 플러그인이 push 한 이벤트를 저장."""

    __tablename__ = "argus_collector_trino_query_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    query_id = Column(String(256), nullable=False, unique=True, index=True)
    query_state = Column(String(32), nullable=True)
    query_type = Column(String(32), nullable=True)
    statement = Column(Text, nullable=True)
    plan = Column(Text, nullable=True)
    username = Column(String(256), nullable=True)
    principal = Column(String(256), nullable=True)
    source = Column(String(256), nullable=True)
    catalog = Column(String(256), nullable=True)
    schema = Column(String(256), nullable=True)
    remote_client_address = Column(String(256), nullable=True)
    create_time = Column(DateTime, nullable=True)
    execution_start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)
    wall_time_ms = Column(BigInteger, nullable=True)
    cpu_time_ms = Column(BigInteger, nullable=True)
    physical_input_bytes = Column(BigInteger, nullable=True)
    physical_input_rows = Column(BigInteger, nullable=True)
    output_bytes = Column(BigInteger, nullable=True)
    output_rows = Column(BigInteger, nullable=True)
    peak_memory_bytes = Column(BigInteger, nullable=True)
    error_code = Column(String(128), nullable=True)
    error_message = Column(Text, nullable=True)
    inputs_json = Column(Text, nullable=True)
    output_json = Column(Text, nullable=True)
    datasource_id = Column(String(100), nullable=True, index=True)
    received_at = Column(DateTime, server_default=func.now(), nullable=False)


class StarRocksQueryHistory(Base):
    """StarRocks 쿼리 실행 이력 — AuditPlugin 이 push 한 이벤트를 저장."""

    __tablename__ = "argus_collector_starrocks_query_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    query_id = Column(String(256), nullable=False, unique=True, index=True)
    statement = Column(Text, nullable=True)
    digest = Column(String(64), nullable=True)
    username = Column(String(256), nullable=True)
    authorized_user = Column(String(256), nullable=True)
    client_ip = Column(String(64), nullable=True)
    database = Column(String(256), nullable=True)
    catalog = Column(String(256), nullable=True)
    state = Column(String(16), nullable=True)
    error_code = Column(String(512), nullable=True)
    query_time_ms = Column(BigInteger, nullable=True)
    scan_rows = Column(BigInteger, nullable=True)
    scan_bytes = Column(BigInteger, nullable=True)
    return_rows = Column(BigInteger, nullable=True)
    cpu_cost_ns = Column(BigInteger, nullable=True)
    mem_cost_bytes = Column(BigInteger, nullable=True)
    pending_time_ms = Column(BigInteger, nullable=True)
    is_query = Column(Integer, nullable=True)
    fe_ip = Column(String(128), nullable=True)
    event_timestamp = Column(BigInteger, nullable=True)
    datasource_id = Column(String(100), nullable=True, index=True)
    received_at = Column(DateTime, server_default=func.now(), nullable=False)


# ---------------------------------------------------------------------------
# lineage (배치 write-lineage 산출물)
# ---------------------------------------------------------------------------

class QueryLineage(Base):
    """source→target 테이블 lineage 엣지(write-lineage 배치가 적재).

    (엔진 데이터 소스, 소스 카탈로그, 타깃 카탈로그, source_table, target_table) 조합당 1행
    (``uq_query_lineage_edge_v2``) — 같은 엣지를 만든 쿼리가 여럿이어도 행은 하나이며, ``query_hist_id`` 는
    그 엣지를 마지막으로 만든(갱신한) 쿼리 이력 id 다(``lineage.batch.get_or_create_query_lineage`` 가
    기존 행의 값을 덮어씀).

    ``datasource_id`` 는 쿼리를 실행한 엔진(query_history 의 datasource_id), ``source_catalog``·
    ``target_catalog`` 는 엔진 쪽 카탈로그 이름(Trino ``hive`` 등)이다. 모르면 빈 문자열이다. 백엔드가
    이 값과 카탈로그 연결(``remote_name``)로 테이블이 속한 카탈로그를 정해 데이터셋을 찾는다.
    """

    __tablename__ = "argus_query_lineage"

    id = Column(Integer, primary_key=True, autoincrement=True)
    query_hist_id = Column(Integer, nullable=True, index=True)
    datasource_id = Column(String(100), nullable=False, default="", server_default="")
    source_catalog = Column(String(128), nullable=False, default="", server_default="")
    source_table = Column(String(512), nullable=False, index=True)
    target_catalog = Column(String(128), nullable=False, default="", server_default="")
    target_table = Column(String(512), nullable=False, index=True)
    source_dataset_id = Column(Integer, nullable=True)
    target_dataset_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("datasource_id", "source_catalog", "target_catalog", "source_table", "target_table",
                         name="uq_query_lineage_edge_v2"),
    )


class ColumnLineage(Base):
    """테이블 lineage 엣지(``query_lineage_id``)별 source→target 컬럼 매핑(+ 변환 유형).

    (query_lineage_id, source_column, target_column) 조합당 1행(``uq_column_lineage_edge``).
    """

    __tablename__ = "argus_column_lineage"

    id = Column(Integer, primary_key=True, autoincrement=True)
    query_lineage_id = Column(Integer, nullable=False, index=True)
    source_column = Column(String(256), nullable=False)
    target_column = Column(String(256), nullable=False)
    transform_type = Column(String(64), nullable=False, default="DIRECT")

    __table_args__ = (
        UniqueConstraint(
            "query_lineage_id", "source_column", "target_column",
            name="uq_column_lineage_edge",
        ),
    )


# ---------------------------------------------------------------------------
# 배치 워터마크 (lineage 증분 처리용)
# ---------------------------------------------------------------------------

class LineageIngestOffset(Base):
    """lineage 배치의 플랫폼별 단조 id 워터마크."""

    __tablename__ = "lineage_ingest_offset"

    partition_key = Column(String(64), primary_key=True)
    last_event_id = Column(BigInteger, nullable=False, default=0)
    updated_at = Column(DateTime, server_default=func.now(), nullable=False)
