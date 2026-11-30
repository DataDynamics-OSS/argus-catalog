# SPDX-License-Identifier: Apache-2.0
"""ACME 플러그인 라우터 — 고객사 전용 '정산' API.

코어 라우터 등록(/api/v1) 뒤에 붙으므로 최종 경로는 /api/v1/acme/... 가 된다.
프론트의 plugins/acme/billing-screen.tsx 가 이 엔드포인트를 호출하면 된다.
"""

import logging

from fastapi import APIRouter, Depends

from app.core.auth import get_current_user

logger = logging.getLogger(__name__)

# 플러그인 엔드포인트도 코어와 같은 인증을 거치도록 라우터 전체에 현재 사용자 가드를 건다.
# 관리자 전용이면 app.core.auth.require_admin 을, 기능 단위 통제가 필요하면
# app.permissions.router.require_feature("<key>") 를 개별 라우트에 추가한다.
router = APIRouter(
    prefix="/acme",
    tags=["acme-plugin"],
    dependencies=[Depends(get_current_user)],
)


@router.get("/billing/summary")
def billing_summary() -> dict:
    """정산 요약 — 데모용 정적 응답. 실제로는 고객 DB/서비스를 조회한다."""
    logger.debug("ACME 정산 요약 조회(데모 정적 응답)")
    return {
        "month_total": 12_400_000,
        "currency": "KRW",
        "unsettled_count": 37,
        "overdue_count": 2,
    }
