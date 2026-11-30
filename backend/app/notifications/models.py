# SPDX-License-Identifier: Apache-2.0
"""사용자별 받은 알림(내 알림, TODO-159 · TODO-081) ORM 모델."""

from sqlalchemy import Column, DateTime, Index, Integer, String, func

from app.core.database import Base


class UserNotification(Base):
    """한 사용자에게 온 알림 1건 — 댓글 멘션, 그 사용자가 받는 알림 규칙의 알림.

    알림 메뉴 권한과 상관없이 본인(``recipient``) 것만 본다. ``read_at`` 이 NULL 이면 읽지 않음.
    """

    __tablename__ = "argus_user_notification"
    __table_args__ = (Index("idx_user_notification_recipient", "recipient", "read_at"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    recipient = Column(String(100), nullable=False)    # 받는 사람 username
    kind = Column(String(32), nullable=False)          # MENTION · ALERT
    title = Column(String(500), nullable=False)        # 한 줄 내용
    link = Column(String(1000))                        # 화면 경로(/console/...)
    actor = Column(String(200))                        # 일으킨 사람 표시명(멘션한 사람 등)
    source_type = Column(String(50))                   # comment · alert
    source_id = Column(String(255))                    # 댓글 id · 알림 id
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    read_at = Column(DateTime(timezone=True))
