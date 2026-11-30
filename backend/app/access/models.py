# SPDX-License-Identifier: Apache-2.0
"""이용 신청 ORM 모델 — DDL 은 ``backend/packaging/config/argus-catalog-{postgresql,mariadb}.sql``.

- argus_access_request        : 이용 신청(결재 흐름의 마스터)
- argus_access_approval_step  : 결재 단계 — 단계마다 후보 여러 명, 그중 한 명이 결정한다
- argus_dataset_grant         : 이용 권한 대장 — 승인되면 만든다, 이행 · 회수 · 만료(1-b)
"""

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)

from app.core.database import Base


class AccessRequest(Base):
    """이용 신청.

    상태: SUBMITTED → APPROVING → APPROVED | REJECTED | CANCELLED (자동 승인은 SUBMITTED → APPROVED)
    """

    __tablename__ = "argus_access_request"

    id = Column(Integer, primary_key=True, autoincrement=True)
    req_code = Column(String(32), nullable=False, unique=True)          # AR-2026-00001
    dataset_id = Column(Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False)
    requester = Column(String(200), nullable=False)                     # 사용자 아이디
    access_level = Column(String(16), nullable=False)                   # READ / READ_MASKED / EXPORT
    columns = Column(Text)                                              # JSON 배열, NULL = 전체
    purpose = Column(Text, nullable=False)
    usage = Column(String(32), nullable=False)                          # ANALYSIS / ETL / DASHBOARD / ML_TRAINING / REPORTING / OTHER
    consumer_system = Column(String(200))
    valid_from = Column(Date, nullable=False)
    valid_until = Column(Date, nullable=False)
    status = Column(String(16), nullable=False)
    renew_of_grant_id = Column(Integer)                                 # 연장 신청이면 원 권한
    sensitivity_snapshot = Column(String(20))                           # 신청 시점 민감도(결재선 근거)
    excluded_approvers = Column(Text)                                   # JSON [{name, reason}] — 결재 후보에서 뺀 사람
    workflow_id = Column(String(200))
    decided_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AccessApprovalStep(Base):
    """결재 단계 — 후보(candidates) 중 한 명이 결정한다(설계 §13-2 결정: ANY)."""

    __tablename__ = "argus_access_approval_step"

    id = Column(Integer, primary_key=True, autoincrement=True)
    request_id = Column(Integer, ForeignKey("argus_access_request.id", ondelete="CASCADE"), nullable=False)
    step_order = Column(Integer, nullable=False)                        # 1부터
    role = Column(String(32), nullable=False)                           # OWNER / STEWARD / SECURITY / ADMIN
    candidates = Column(Text, nullable=False)                           # JSON 배열(사용자 아이디)
    quorum = Column(String(8), nullable=False, default="ANY")           # ANY (ALL 은 자리만)
    decision = Column(String(16), nullable=False, default="PENDING")    # PENDING / APPROVED / CONDITIONAL / REJECTED / TIMEOUT / SKIPPED
    decided_by = Column(String(200))
    comment = Column(Text)
    conditions = Column(Text)                                           # 조건부 승인 내용 JSON {valid_until, access_level}
    due_at = Column(DateTime(timezone=True))
    decided_at = Column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("request_id", "step_order", name="uq_access_step_order"),)


class DatasetGrant(Base):
    """이용 권한 대장 — 누가 · 무엇을 · 어떤 수준으로 · 언제까지."""

    __tablename__ = "argus_dataset_grant"

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False)
    grantee = Column(String(200), nullable=False)
    access_level = Column(String(16), nullable=False)
    columns = Column(Text)
    valid_from = Column(Date, nullable=False)
    valid_until = Column(Date, nullable=False)
    status = Column(String(24), nullable=False)                         # PENDING_FULFILLMENT / ACTIVE / EXPIRED / REVOKED
    request_id = Column(Integer, ForeignKey("argus_access_request.id", ondelete="SET NULL"))
    consumer_id = Column(Integer, ForeignKey("argus_change_consumer.id", ondelete="SET NULL"))
    fulfilled_by = Column(String(200))
    fulfilled_at = Column(DateTime(timezone=True))
    fulfillment_note = Column(Text)
    revoked_by = Column(String(200))
    revoked_at = Column(DateTime(timezone=True))
    revoke_reason = Column(Text)
    # 1-b: 만료 · 회수 뒤 원천 시스템 권한을 거둔 것을 담당자가 확인한 기록
    revoke_confirmed_by = Column(String(200))
    revoke_confirmed_at = Column(DateTime(timezone=True))
    expiry_notice = Column(String(8))                                   # 보낸 만료 예정 알림 단계 D7 / D1
    created_at = Column(DateTime(timezone=True), server_default=func.now())
