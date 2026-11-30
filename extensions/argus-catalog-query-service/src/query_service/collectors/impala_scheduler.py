# SPDX-License-Identifier: Apache-2.0
"""Impala CM 폴러 스케줄러 — 주기적으로 collect() 만 수행(저장 전용).

데몬 타이머 스레드로 ``ImpalaQueryCollector.collect()`` 를 ``interval_minutes`` 마다 반복한다.
구 metadata-sync 버전은 수집 직후 인라인 lineage 파싱을 트리거했으나, 새 구조에서는 lineage/관계를
배치(``query_service.batch``)가 ``query_history`` 를 읽어 처리하므로 여기서는 **수집(저장)만** 한다.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from query_service.collectors.impala_cm import ImpalaQueryCollector

logger = logging.getLogger(__name__)


class ImpalaCollectorScheduler:
    """Impala 쿼리 수집(CM pull)을 주기 실행하는 스케줄러."""

    def __init__(self, collector: ImpalaQueryCollector, interval_minutes: int = 5) -> None:
        self.collector = collector
        self.interval_minutes = interval_minutes
        self._timer: threading.Timer | None = None
        self._stop = threading.Event()
        self.next_run: datetime | None = None

    def start(self) -> None:
        """주기 수집을 시작한다 — 시작 즉시 1회 수행 후 interval 마다 반복."""
        self._stop.clear()
        # 첫 수집도 백그라운드에서 — CM 이 느리거나 응답이 없으면 서비스 기동(lifespan)이 막힌다.
        self._timer = threading.Timer(0, self._run)
        self._timer.daemon = True
        self._timer.start()
        logger.info(
            "Impala 수집기 시작(매 %d분, datasource=%s)",
            self.interval_minutes, self.collector.datasource_id,
        )

    def stop(self) -> None:
        """주기 수집을 중지하고 대기 중인 타이머를 취소한다."""
        self._stop.set()
        if self._timer:
            self._timer.cancel()
            self._timer = None
        self.next_run = None
        logger.info("Impala 수집기 중지")

    def _schedule_next(self) -> None:
        """다음 실행 타이머를 예약한다(중지 상태/비활성 주기면 예약하지 않음)."""
        if self._stop.is_set() or self.interval_minutes <= 0:
            return
        delay = self.interval_minutes * 60
        self.next_run = datetime.now() + timedelta(seconds=delay)
        self._timer = threading.Timer(delay, self._run)
        self._timer.daemon = True
        self._timer.start()

    def _run(self) -> None:
        """1회 수집(저장만) 후 다음 실행을 예약한다. 수집 예외는 삼켜서 루프를 끊지 않는다."""
        if self._stop.is_set():
            return
        try:
            self.collector.collect()  # 저장만 — lineage/관계는 배치 담당
        except Exception:
            logger.exception("Impala 쿼리 수집 실패")
        finally:
            self._schedule_next()  # 이전 실행 종료 후 다음 예약(중복 방지)
