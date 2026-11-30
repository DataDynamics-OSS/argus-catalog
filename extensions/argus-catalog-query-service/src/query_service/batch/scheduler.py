# SPDX-License-Identifier: Apache-2.0
"""내장 배치 스케줄러 — interval 마다 run_all 을 데몬 스레드로 반복 실행.

metadata-sync core/scheduler 의 threading.Timer 패턴 차용(단일 잡). 중복 실행 방지를 위해
이전 실행이 끝난 뒤 다음 타이머를 건다.
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)


class BatchScheduler:
    """단일 배치 잡을 ``interval_minutes``(최소 1분) 간격으로 반복 실행한다.

    ``runner`` 는 인자 없는 호출 가능 객체. 타이머는 이전 실행이 끝난 뒤에 다시 걸리므로
    실제 간격은 "주기 + 실행 시간" 이다.
    """

    def __init__(self, interval_minutes: int, runner) -> None:
        self.interval = max(1, interval_minutes) * 60
        self._runner = runner
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._stopped = False

    def start(self) -> None:
        logger.info("BatchScheduler start — every %d min", self.interval // 60)
        self._schedule()

    def _schedule(self) -> None:
        with self._lock:
            if self._stopped:
                return
            self._timer = threading.Timer(self.interval, self._run)
            self._timer.daemon = True
            self._timer.start()

    def _run(self) -> None:
        from query_service.batch.runner import BatchAlreadyRunning
        logger.debug("예약 배치 실행")
        try:
            self._runner()
        except BatchAlreadyRunning:
            logger.info("scheduled batch skipped — another batch (manual trigger) is running")
        except Exception:
            logger.exception("scheduled batch run failed")
        finally:
            self._schedule()  # 이전 실행 종료 후 다음 예약(중복 방지)

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            if self._timer is not None:
                self._timer.cancel()
        logger.info("BatchScheduler stopped")
