"""사용자 포털 — 관심 데이터(TODO-UI-008)."""

from sqlalchemy import Column, DateTime, Integer, String, UniqueConstraint, func

from app.core.database import Base


class UserFavorite(Base):
    """사용자가 관심 데이터로 담은 자산. 대상은 종류 + 키(데이터셋은 id, 나머지는 이름)로 가리킨다 —
    대상이 지워지면 목록을 읽을 때 함께 지운다."""

    __tablename__ = "argus_user_favorite"
    __table_args__ = (UniqueConstraint("username", "target_type", "target_key", name="uq_user_favorite"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(200), nullable=False, index=True)
    target_type = Column(String(20), nullable=False)   # dataset · api · model · agent
    target_key = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
