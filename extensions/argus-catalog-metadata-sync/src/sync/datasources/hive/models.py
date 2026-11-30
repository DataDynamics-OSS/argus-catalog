# SPDX-License-Identifier: Apache-2.0
"""Hive 쿼리 이력 수집·쿼리 lineage 용 SQLAlchemy 모델(스키마는 SQL DDL 이 관리)."""

from sqlalchemy import BigInteger, Column, DateTime, Integer, String, Text, UniqueConstraint, func

from sync.core.database import Base


class HiveQueryHistory(Base):
    """QueryAuditHook 이 보낸 Hive 쿼리 실행 이력(query_id 당 1행)."""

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
    # hook 권위 입출력 테이블(JSON 배열 문자열). query-service 배치 write-lineage 가 SQL 파싱보다 우선 사용.
    inputs_json = Column(Text, nullable=True)
    outputs_json = Column(Text, nullable=True)
    # hook 출력 테이블별 컬럼 순서(JSON 객체 {"db.t": ["c1", …]}) — 컬럼 목록 없는 INSERT 의 위치 매핑
    output_columns_json = Column(Text, nullable=True)
    received_at = Column(DateTime, server_default=func.now(), nullable=False)


class QueryLineage(Base):
    """쿼리에서 추출한 source→target 테이블 엣지((source, target) 당 1행으로 dedup)."""

    __tablename__ = "argus_query_lineage"

    id = Column(Integer, primary_key=True, autoincrement=True)
    query_hist_id = Column(Integer, nullable=True, index=True)
    # 엔진·카탈로그 — 이 레거시 경로(--mode server, deprecated)는 채우지 않아 빈 값으로 남는다.
    # 백엔드는 빈 엔진 행을 종전처럼 이름만으로 해석한다(query-service 배치가 채우는 값).
    datasource_id = Column(String(100), nullable=False, default="", server_default="")
    source_catalog = Column(String(128), nullable=False, default="", server_default="")
    source_table = Column(String(512), nullable=False, index=True)
    target_catalog = Column(String(128), nullable=False, default="", server_default="")
    target_table = Column(String(512), nullable=False, index=True)
    source_dataset_id = Column(Integer, nullable=True)
    target_dataset_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)

    # 멱등성: 엔진·카탈로그별 (source→target) 엣지는 1행으로 dedup (query_hist_id 는 최근 실행 추적용).
    __table_args__ = (
        UniqueConstraint("datasource_id", "source_catalog", "target_catalog", "source_table", "target_table",
                         name="uq_query_lineage_edge_v2"),
    )


class ColumnLineage(Base):
    """테이블 엣지에 딸린 source→target 컬럼 매핑과 변환 유형."""

    __tablename__ = "argus_column_lineage"

    id = Column(Integer, primary_key=True, autoincrement=True)
    query_lineage_id = Column(Integer, nullable=False, index=True)
    source_column = Column(String(256), nullable=False)
    target_column = Column(String(256), nullable=False)
    transform_type = Column(String(64), nullable=False, default="DIRECT")

    # 멱등성: 동일 query_lineage 의 (source_col→target_col) 매핑은 1행으로 dedup.
    __table_args__ = (
        UniqueConstraint(
            "query_lineage_id", "source_column", "target_column",
            name="uq_column_lineage_edge",
        ),
    )


# NOTE: dataset 레벨 집계 리니지(argus_dataset_lineage)는 메인 앱(backend/app/catalog/models.py)이
# 소유한다. 과거 이 확장에도 divergent 모델이 있었으나 스키마 불일치(unique 키/컬럼)로 제거했다.
