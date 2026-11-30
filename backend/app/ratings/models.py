# SPDX-License-Identifier: Apache-2.0
"""이용자 평가(별점 · 사용 사례) ORM 모델 — TODO-096 남은 일 5, 가이드라인 §3 "이용자 평가·피드백" 권고.

데이터셋마다 사용자 한 명이 평가 하나(1~5점)를 남기고 고칠 수 있다. 사용 사례(어디에 어떻게 썼는지)는 선택.
체크리스트 항목은 아니며, 평균은 데이터셋 머리글과 데이터 카드에 보인다.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func

from app.core.database import Base


class DatasetRating(Base):
    """데이터셋 이용자 평가 한 건 — (데이터셋, 사용자)마다 하나."""

    __tablename__ = "catalog_dataset_rating"
    __table_args__ = (UniqueConstraint("dataset_id", "username", name="uq_dataset_rating_user"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(
        Integer, ForeignKey("catalog_datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    username = Column(String(100), nullable=False)    # 평가한 사용자(권한 판단 · 하나만 남기기의 기준)
    author_name = Column(String(200))                 # 표시명 "성이름(username)" — 쓸 때의 이름
    rating = Column(Integer, nullable=False)          # 별점 1~5
    usage_case = Column(Text)                         # 사용 사례(선택) — 어디에 어떻게 썼는지
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
