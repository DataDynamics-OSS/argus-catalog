# SPDX-License-Identifier: Apache-2.0
"""데이터 제공 요청 ORM(TODO-UI-007).

카탈로그에 없는 데이터를 등록 · 제공해 달라는 요청. 결재선 · 워크플로 없이 한 테이블과 처리 기록으로 둔다
(design/user-portal/requests.md §2). 오류 신고 · 개선 요청은 데이터셋 댓글 신고(TODO-096 4단계)를 그대로 쓴다.
"""

from sqlalchemy import Column, Date, DateTime, ForeignKey, Index, Integer, String, Text, func

from app.core.database import Base


class DataRequest(Base):
    """데이터 제공 요청 한 건."""

    __tablename__ = "argus_data_request"
    __table_args__ = (
        Index("ix_data_request_requester", "requester", "created_at"),
        Index("ix_data_request_status", "status"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    req_code = Column(String(32), unique=True)                      # REQ-2026-00012(저장 뒤 id 로 채움)
    req_type = Column(String(20), nullable=False)                   # NEW · ADD_FIELDS · REFRESH
    title = Column(String(300), nullable=False)                     # 요청 데이터명
    content = Column(Text, nullable=False)
    content_plain = Column(Text)
    purpose = Column(String(20), nullable=False)                    # ANALYSIS · ML · INTEGRATION · OTHER
    owner_dept = Column(String(200))
    period_from = Column(Date)
    period_to = Column(Date)
    status = Column(String(16), nullable=False, default="SUBMITTED")
    requester = Column(String(100), nullable=False)
    requester_name = Column(String(200))
    requester_dept = Column(String(200))
    assignee = Column(String(100))
    result_dataset_id = Column(Integer)
    closed_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DataRequestEvent(Base):
    """처리 기록 겸 대화 — 접수 · 의견 · 상태 변경 · 담당 지정 · 재검토 요청 · 취소."""

    __tablename__ = "argus_data_request_event"
    __table_args__ = (Index("ix_data_request_event_req", "request_id", "id"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    request_id = Column(Integer, ForeignKey("argus_data_request.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(16), nullable=False)                       # SUBMIT · COMMENT · STATUS · ASSIGN · REOPEN · CANCEL
    actor = Column(String(100), nullable=False)
    actor_name = Column(String(200))
    from_status = Column(String(16))
    to_status = Column(String(16))
    body = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
