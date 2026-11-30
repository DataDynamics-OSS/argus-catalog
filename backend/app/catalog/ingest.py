# SPDX-License-Identifier: Apache-2.0
"""최종 적재 시각(``catalog_datasets.last_ingested_at``) 자동 기록 (TODO-155).

AI-Ready 최소 요건의 갱신 주기 판정(``ai_ready_check``)과 DCAT ``dct:modified`` 가 이 값을 쓴다. 화면에서 직접 적을 수도 있지만
(DEF-139) 다음 경로가 자동으로 채운다.

- 프로파일 · 품질 진단이 센 전체 행 수가 이전 값과 다르면 그 시각(``quality.execution._update_row_count``).
  처음 세는 행 수(이전 값 없음)는 적재가 있었는지 알 수 없어 건드리지 않는다. 행 수가 같은 재적재(덮어쓰기)는 보지 못한다.
- Iceberg 수집이 데이터를 바꾼 마지막 스냅샷(append · overwrite · delete — 정리(replace)는 뺌)의 시각을 보내면 그 시각
  (metadata-sync ``iceberg_rest``, 데이터셋 수정 API 의 ``last_ingested_at``).
- 적재 작업이 직접 알리는 API ``POST /catalog/datasets/{id}/ingested`` (``ingested_at`` · ``row_count``).

값은 앞으로만 간다 — 이미 적힌 시각(화면에서 적은 것 포함)보다 이르면 바꾸지 않는다.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

# 적재 보고의 시각이 서버 시계보다 이만큼 넘게 앞서면 받지 않는다(시계 차이는 봐줌)
FUTURE_TOLERANCE = timedelta(minutes=5)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def advance_last_ingested(dataset, at: datetime | None = None) -> bool:
    """``dataset.last_ingested_at`` 을 ``at``(기본 지금)으로 — 지금 값보다 늦을 때만. 바꿨으면 True."""
    at = _aware(at) or datetime.now(timezone.utc)
    current = _aware(dataset.last_ingested_at)
    if current is not None and current >= at:
        return False
    dataset.last_ingested_at = at
    return True


def check_report_time(at: datetime | None, now: datetime | None = None) -> datetime:
    """적재 보고의 시각 — 비면 지금, 시간대가 없으면 UTC 로 본다. 미래(허용 오차 넘음)는 ``ValueError``."""
    now = now or datetime.now(timezone.utc)
    at = _aware(at) or now
    if at > now + FUTURE_TOLERANCE:
        raise ValueError("적재 시각이 미래입니다 — 시간대를 확인하세요(시간대가 없으면 UTC 로 봅니다)")
    return at
