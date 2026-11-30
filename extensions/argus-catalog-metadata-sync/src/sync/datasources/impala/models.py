# SPDX-License-Identifier: Apache-2.0
"""Impala 쿼리 이력 수집용 SQLAlchemy 모델(스키마는 SQL DDL 이 관리)."""

from sqlalchemy import BigInteger, Column, DateTime, Integer, String, Text, func

from sync.core.database import Base


class ImpalaQueryHistory(Base):
    """CM API 또는 Java Agent 로 수집한 Impala 쿼리 실행 이력(query_id 당 1행)."""

    __tablename__ = "argus_collector_impala_query_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    query_id = Column(String(256), nullable=False, unique=True, index=True)
    query_type = Column(String(32), nullable=True)       # DML, DDL, QUERY, UNKNOWN
    query_state = Column(String(32), nullable=True)       # FINISHED, EXCEPTION, PLANNED(Agent) 등
    statement = Column(Text, nullable=True)
    plan = Column(Text, nullable=True)                    # Query execution plan
    database = Column(String(256), nullable=True)
    username = Column(String(256), nullable=True)          # Effective user (delegate if set, else connected)
    connected_user = Column(String(256), nullable=True)   # Authenticated connected user
    delegate_user = Column(String(256), nullable=True)    # Delegated/proxy user
    coordinator_host = Column(String(512), nullable=True)
    start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)
    duration_ms = Column(BigInteger, nullable=True)
    rows_produced = Column(BigInteger, nullable=True)
    datasource_id = Column(String(100), nullable=True, index=True)
    received_at = Column(DateTime, server_default=func.now(), nullable=False)
