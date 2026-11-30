# SPDX-License-Identifier: Apache-2.0
"""정보공유 ORM 모델 — 공지사항 · 활용 사례(+ 사용 데이터) · 자주 묻는 질문(TODO-UI-004).

게시판 엔진을 두지 않고 세 가지를 각자 작은 테이블로 둔다(design/user-portal/info-share.md).
본문은 댓글과 같은 리치 HTML(서버에서 거른 것)이고, 검색용 평문을 함께 둔다.
"""

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, func

from app.core.database import Base


class Notice(Base):
    """공지 한 건 — 구분(NOTICE · INFO · NEW · API · MAINT), 상단 고정, 중요(알림 발송), 점검 기간."""

    __tablename__ = "argus_notice"
    __table_args__ = (Index("ix_notice_list", "status", "pinned", "published_at"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    category = Column(String(20), nullable=False, default="NOTICE")
    title = Column(String(300), nullable=False)
    content = Column(Text, nullable=False)
    content_plain = Column(Text)
    pinned = Column(Boolean, nullable=False, default=False)
    important = Column(Boolean, nullable=False, default=False)
    department = Column(String(200))
    status = Column(String(20), nullable=False, default="PUBLISHED")   # DRAFT · PUBLISHED
    maint_start = Column(DateTime(timezone=True))
    maint_end = Column(DateTime(timezone=True))
    view_count = Column(Integer, nullable=False, default=0)
    notified_at = Column(DateTime(timezone=True))                        # 중요 공지 알림을 보낸 시각(한 번만)
    published_at = Column(DateTime(timezone=True))
    author = Column(String(100), nullable=False)
    author_name = Column(String(200))
    updated_by = Column(String(100))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class UseCase(Base):
    """활용 사례 한 건 — 유형(SERVICE · REPORT · MODEL · ETC), 업무 분야(분류), 팀, 서비스 주소."""

    __tablename__ = "argus_use_case"
    __table_args__ = (Index("ix_use_case_list", "status", "created_at"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(300), nullable=False)
    summary = Column(String(500))
    content = Column(Text)
    content_plain = Column(Text)
    case_type = Column(String(20), nullable=False, default="SERVICE")
    category_id = Column(Integer)                                       # 분류 체계의 분류(지워지면 표시만 빠짐)
    team = Column(String(200))
    link_url = Column(String(1000))
    status = Column(String(20), nullable=False, default="PUBLISHED")    # PUBLISHED · HIDDEN
    view_count = Column(Integer, nullable=False, default=0)
    author = Column(String(100), nullable=False)
    author_name = Column(String(200))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class UseCaseAsset(Base):
    """사례에 쓰인 데이터 — 데이터셋(id) · API · MLflow · OCI · 에이전트 · MCP(이름)."""

    __tablename__ = "argus_use_case_asset"
    __table_args__ = (Index("ix_use_case_asset_ref", "kind", "ref"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    use_case_id = Column(Integer, ForeignKey("argus_use_case.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)
    ref = Column(String(300), nullable=False)
    label = Column(String(300))
    sort_order = Column(Integer, nullable=False, default=0)


class Faq(Base):
    """자주 묻는 질문 한 건 — 분야(자유 입력) · 질문 · 답."""

    __tablename__ = "argus_faq"

    id = Column(Integer, primary_key=True, autoincrement=True)
    category = Column(String(100), nullable=False)
    question = Column(String(500), nullable=False)
    answer = Column(Text, nullable=False)
    answer_plain = Column(Text)
    sort_order = Column(Integer, nullable=False, default=0)
    published = Column(Boolean, nullable=False, default=True)
    view_count = Column(Integer, nullable=False, default=0)
    author = Column(String(100), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
