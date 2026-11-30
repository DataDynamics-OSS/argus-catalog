# SPDX-License-Identifier: Apache-2.0
"""서버 표시 시간대(TODO-157) — 서버가 만드는 글(알림 문구의 기한 날짜, 품질 리포트 PDF · 엑셀 시각, 데이터 카드 생성 시각)의 시간대.

설정 ``catalog_display_timezone``(카테고리 ``catalog``, 설정 › 카탈로그)에서 정하고 기본은 Asia/Seoul 이다.
서버(컨테이너) OS 시간대는 보통 UTC 라 쓰지 않는다. 값은 IANA 이름(``Asia/Seoul`` · ``UTC``) 또는 고정 오프셋(``+09:00``).
값이 비었거나 해석할 수 없으면 기본으로 돌아간다 — 표시 시간대 때문에 알림 · 리포트가 실패하지 않게.
"""

from __future__ import annotations

import logging
from datetime import timedelta, timezone, tzinfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

DISPLAY_TIMEZONE_KEY = "catalog_display_timezone"
DEFAULT_DISPLAY_TIMEZONE = "Asia/Seoul"
# tzdata 가 없는 환경의 기본 — 한국 표준시는 일광 절약 시간이 없어 고정 오프셋과 같다
_KST_FALLBACK = timezone(timedelta(hours=9), "KST")


def check_display_timezone(name: str) -> str:
    """저장 전 검증 — 앞뒤 공백을 떼고 해석되는 이름만 받는다(``ValueError``)."""
    from app.quality.rule_sql import resolve_timezone

    text = (name or "").strip()
    resolve_timezone(text)
    return text


def resolve_display_zone(name: str | None) -> tzinfo:
    """시간대 이름 → tzinfo. 비었거나 모르는 이름이면 기본(Asia/Seoul)."""
    from app.quality.rule_sql import resolve_timezone

    for candidate in ((name or "").strip(), DEFAULT_DISPLAY_TIMEZONE):
        if not candidate:
            continue
        try:
            return resolve_timezone(candidate)
        except ValueError:
            if candidate != DEFAULT_DISPLAY_TIMEZONE:
                logger.warning("표시 시간대를 해석하지 못해 기본(%s)을 씀: %s", DEFAULT_DISPLAY_TIMEZONE, candidate)
    return _KST_FALLBACK


async def display_timezone_name(session: AsyncSession) -> str:
    """설정된 표시 시간대 이름(행이 없거나 비면 기본 Asia/Seoul)."""
    from app.settings.models import CatalogConfiguration

    value = (await session.execute(
        select(CatalogConfiguration.config_value).where(CatalogConfiguration.config_key == DISPLAY_TIMEZONE_KEY)
    )).scalars().first()
    return (value or "").strip() or DEFAULT_DISPLAY_TIMEZONE


async def display_zone(session: AsyncSession) -> tzinfo:
    """설정된 표시 시간대(tzinfo)."""
    return resolve_display_zone(await display_timezone_name(session))
