# SPDX-License-Identifier: Apache-2.0
"""Impala 쿼리 수집 스케줄러.

metadata sync 스케줄러와 독립된 daemon 타이머 스레드로 ``ImpalaQueryCollector`` 를 주기 실행하고,
새로 수집된 쿼리의 lineage 를 파싱한다.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from sync.datasources.impala.collector import ImpalaQueryCollector

logger = logging.getLogger(__name__)


class ImpalaCollectorScheduler:
    """Impala 쿼리 수집 주기 스케줄러(수집이 끝난 뒤 다음 실행을 예약)."""

    def __init__(
        self,
        collector: ImpalaQueryCollector,
        interval_minutes: int = 5,
    ) -> None:
        self.collector = collector
        self.interval_minutes = interval_minutes
        self._timer: threading.Timer | None = None
        self._stop = threading.Event()
        self.next_run: datetime | None = None

    def start(self) -> None:
        """주기 수집을 시작한다 — 첫 수집은 즉시(지연 0) 백그라운드에서 실행."""
        self._stop.clear()
        # 첫 수집도 백그라운드에서 — CM 이 느리거나 응답이 없으면 서비스 기동(lifespan)이 막힌다.
        self._timer = threading.Timer(0, self._run)
        self._timer.daemon = True
        self._timer.start()
        logger.info(
            "Impala collector started (every %d minutes, datasource=%s)",
            self.interval_minutes, self.collector.datasource_id,
        )

    def stop(self) -> None:
        """주기 수집을 멈춘다(진행 중인 수집은 끝까지 돈다)."""
        self._stop.set()
        if self._timer:
            self._timer.cancel()
            self._timer = None
        self.next_run = None
        logger.info("Impala collector stopped")

    def _schedule_next(self) -> None:
        if self._stop.is_set() or self.interval_minutes <= 0:
            return
        delay = self.interval_minutes * 60
        self.next_run = datetime.now() + timedelta(seconds=delay)
        self._timer = threading.Timer(delay, self._run)
        self._timer.daemon = True
        self._timer.start()

    def _run(self) -> None:
        """수집 1회 + lineage 파싱. 예외는 로그만 남기고 항상 다음 실행을 예약한다."""
        if self._stop.is_set():
            return
        try:
            records = self.collector.collect()

            # Trigger lineage parsing for each collected query
            if records:
                try:
                    from sync.datasources.impala.lineage_service import (
                        process_impala_query_lineage,
                    )
                    lineage_count = 0
                    for record in records:
                        lineage_count += process_impala_query_lineage(record)
                    if lineage_count:
                        logger.info(
                            "Parsed %d lineage record(s) from %d Impala queries",
                            lineage_count, len(records),
                        )
                except Exception as e:
                    logger.warning("Impala lineage parsing failed: %s", e)

        except Exception:
            logger.exception("Impala query collection failed")
        finally:
            self._schedule_next()
