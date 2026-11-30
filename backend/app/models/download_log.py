# SPDX-License-Identifier: Apache-2.0
"""모델 다운로드 로그 기록 및 사용량 통계.

모델 다운로드 이벤트(``catalog_model_download_log`` 테이블)를 적재하고, 시/일/주/월
단위 집계와 게시(READY 확정) 추이를 대시보드용으로 제공한다. 차트는 보통 최근 30일을
``date`` 단위로 그룹핑한 ``{"date", "count"}`` 시퀀스를 사용한다.
``date_trunc`` 를 쓰므로 PostgreSQL 전용이다.

로깅 정책: 로그 적재 자체는 빈도가 매우 높아 INFO 를 생략하고(DEBUG), 적재(커밋)
실패만 WARNING 으로 기록한다(주 요청 흐름은 계속).
"""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import ModelDownloadLog, ModelVersion, RegisteredModel

logger = logging.getLogger(__name__)


async def log_download(
    session: AsyncSession,
    model_name: str,
    version: int,
    download_type: str,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> None:
    """모델 다운로드 이벤트를 기록하고 모델의 누적 다운로드 수(``download_count``)를 1 올린다.

    누적 수는 DB 에서 원자적으로(``+ 1``) 올리고 ``updated_at`` 은 그대로 둔다(다운로드는 내용 변경이 아님 —
    수정순 목록이 흔들리지 않게). 목록 · 상세 · 통계는 로그를 GROUP BY 하지 않고 이 컬럼을 읽는다(DEF-MDL-001).
    user_agent 는 500자로 잘라낸다. 커밋 실패는 로깅·세션 롤백만 하고 전파하지 않는다 —
    다운로드 로깅이 주 요청 흐름을 깨뜨려서는 안 된다.
    """
    try:
        await session.execute(
            update(RegisteredModel)
            .where(RegisteredModel.name == model_name)
            .values(download_count=RegisteredModel.download_count + 1, updated_at=RegisteredModel.updated_at)
            .execution_options(synchronize_session=False)
        )
        entry = ModelDownloadLog(
            model_name=model_name,
            version=version,
            download_type=download_type,
            client_ip=client_ip,
            user_agent=user_agent[:500] if user_agent and len(user_agent) > 500 else user_agent,
        )
        session.add(entry)
        await session.commit()
        logger.debug("다운로드 로깅: %s v%d (%s)", model_name, version, download_type)
    except Exception as e:
        logger.warning("다운로드 로깅 실패 %s v%d: %s", model_name, version, e)
        # 실패한 트랜잭션을 되돌려 호출자가 같은 세션을 계속 쓸 수 있게 한다
        try:
            await session.rollback()
        except Exception as rb_err:  # noqa: BLE001 — 롤백 실패도 다운로드 자체는 막지 않는다
            logger.debug("다운로드 기록 롤백 실패: %s", rb_err)


async def get_total_download_count(session: AsyncSession) -> int:
    """삭제되지 않은 모델의 누적 다운로드 수 합계(모델별 ``download_count`` 합 — 로그 전체를 세지 않는다)."""
    result = await session.execute(
        select(func.coalesce(func.sum(RegisteredModel.download_count), 0))
        .where(RegisteredModel.status != "deleted")
    )
    return int(result.scalar() or 0)


async def get_download_count_by_model(session: AsyncSession, limit: int | None = None) -> dict[str, int]:
    """삭제되지 않은 모델별 누적 다운로드 수(많은 순, 0 제외). ``limit`` 이 있으면 상위 N개만."""
    query = (
        select(RegisteredModel.name, RegisteredModel.download_count)
        .where(RegisteredModel.status != "deleted", RegisteredModel.download_count > 0)
        .order_by(RegisteredModel.download_count.desc(), RegisteredModel.name)
    )
    if limit:
        query = query.limit(limit)
    result = await session.execute(query)
    return {name: count for name, count in result.all()}


async def get_hourly_download(
    session: AsyncSession, hours: int = 24,
) -> list[dict]:
    """최근 N시간의 시간별 다운로드 수를 반환(``date`` 는 ``HH:MM``)."""
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    result = await session.execute(
        select(
            func.date_trunc("hour", ModelDownloadLog.downloaded_at).label("hour"),
            func.count().label("count"),
        )
        .where(ModelDownloadLog.downloaded_at >= since)
        .group_by(text("hour"))
        .order_by(text("hour"))
    )
    return [
        {"date": row.hour.strftime("%H:%M") if row.hour else "", "count": row.count}
        for row in result.all()
    ]


async def get_daily_download(
    session: AsyncSession, days: int = 30,
) -> list[dict]:
    """최근 N일의 일별 다운로드 수를 반환."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    result = await session.execute(
        select(
            func.date(ModelDownloadLog.downloaded_at).label("day"),
            func.count().label("count"),
        )
        .where(ModelDownloadLog.downloaded_at >= since)
        .group_by(func.date(ModelDownloadLog.downloaded_at))
        .order_by(text("day"))
    )
    return [{"date": str(row.day), "count": row.count} for row in result.all()]


async def get_weekly_download(
    session: AsyncSession, weeks: int = 12,
) -> list[dict]:
    """최근 N주의 주별 다운로드 수를 반환(``date`` 는 주 시작일 ``YYYY-MM-DD``)."""
    since = datetime.now(timezone.utc) - timedelta(weeks=weeks)
    result = await session.execute(
        select(
            func.date_trunc("week", ModelDownloadLog.downloaded_at).label("week"),
            func.count().label("count"),
        )
        .where(ModelDownloadLog.downloaded_at >= since)
        .group_by(text("week"))
        .order_by(text("week"))
    )
    return [{"date": str(row.week)[:10], "count": row.count} for row in result.all()]


async def get_monthly_download(
    session: AsyncSession, months: int = 12,
) -> list[dict]:
    """최근 N개월(30일 × N 근사)의 월별 다운로드 수를 반환."""
    since = datetime.now(timezone.utc) - timedelta(days=months * 30)
    result = await session.execute(
        select(
            func.date_trunc("month", ModelDownloadLog.downloaded_at).label("month"),
            func.count().label("count"),
        )
        .where(ModelDownloadLog.downloaded_at >= since)
        .group_by(text("month"))
        .order_by(text("month"))
    )
    return [{"date": str(row.month)[:7], "count": row.count} for row in result.all()]


# ---------------------------------------------------------------------------
# 게시 통계 (catalog_model_versions.finished_at 중 status=READY 기준)
# ---------------------------------------------------------------------------


async def get_total_publish_count(session: AsyncSession) -> int:
    """READY 상태(게시된) 모델 버전의 총 개수를 반환."""
    result = await session.execute(
        select(func.count()).where(
            ModelVersion.status == "READY",
            ModelVersion.finished_at.is_not(None),
        )
    )
    return result.scalar() or 0


async def get_hourly_publish(
    session: AsyncSession, hours: int = 24,
) -> list[dict]:
    """최근 N시간의 시간별 게시 수를 반환."""
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    result = await session.execute(
        select(
            func.date_trunc("hour", ModelVersion.finished_at).label("hour"),
            func.count().label("count"),
        )
        .where(ModelVersion.status == "READY", ModelVersion.finished_at >= since)
        .group_by(text("hour"))
        .order_by(text("hour"))
    )
    return [
        {"date": row.hour.strftime("%H:%M") if row.hour else "", "count": row.count}
        for row in result.all()
    ]


async def get_daily_publish(
    session: AsyncSession, days: int = 30,
) -> list[dict]:
    """최근 N일의 일별 게시 수를 반환."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    result = await session.execute(
        select(
            func.date(ModelVersion.finished_at).label("day"),
            func.count().label("count"),
        )
        .where(ModelVersion.status == "READY", ModelVersion.finished_at >= since)
        .group_by(func.date(ModelVersion.finished_at))
        .order_by(text("day"))
    )
    return [{"date": str(row.day), "count": row.count} for row in result.all()]
