# SPDX-License-Identifier: Apache-2.0
"""sync 스케줄러 — 데이터 소스별 주기 sync 잡을 관리한다.

데이터 소스마다 독립 타이머 스레드를 두어 한 데이터 소스의 스케줄 변경이 다른 데이터 소스에
영향을 주지 않는다. 같은 데이터 소스의 동시 실행은 ``_running`` 플래그로 막는다.
"""

import functools
import logging
import threading
from datetime import datetime, timedelta

from sync.core.base import BaseDatasourceSync, SyncResult

logger = logging.getLogger(__name__)


class _DatasourceJob:
    """데이터 소스 하나의 반복 타이머. 실행이 끝난 뒤 다음 실행을 예약한다(고정 지연 방식)."""

    def __init__(self, name: str, run_fn, interval_minutes: int):
        self.name = name
        self._run_fn = run_fn
        self.interval_minutes = interval_minutes
        self._timer: threading.Timer | None = None
        self._stop = threading.Event()
        self.next_run: datetime | None = None

    def start(self) -> None:
        self._stop.clear()
        self._schedule_next()

    def stop(self) -> None:
        self._stop.set()
        if self._timer:
            self._timer.cancel()
            self._timer = None
        self.next_run = None

    def reschedule(self, interval_minutes: int) -> None:
        """주기를 바꿔 타이머를 다시 시작한다(다음 실행은 지금부터 새 주기 뒤)."""
        self.stop()
        self.interval_minutes = interval_minutes
        self.start()

    def _schedule_next(self) -> None:
        if self._stop.is_set() or self.interval_minutes <= 0:
            return
        delay = self.interval_minutes * 60
        self.next_run = datetime.now() + timedelta(seconds=delay)
        self._timer = threading.Timer(delay, self._tick)
        self._timer.daemon = True
        self._timer.start()
        logger.debug("다음 sync 예약: datasource=%s next_run=%s", self.name, self.next_run)

    def _tick(self) -> None:
        if self._stop.is_set():
            return
        self._run_fn(self.name)
        self._schedule_next()


def _registry_locked(fn):
    """등록/해제/재스케줄을 직렬화 — API 핸들러가 threadpool 에서 동시에 호출될 수 있다."""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._reg_lock:
            return fn(self, *args, **kwargs)
    return wrapper


class SyncScheduler:
    """Manages periodic synchronization jobs for multiple datasources."""

    def __init__(self):
        self._syncs: dict[str, BaseDatasourceSync] = {}
        self._jobs: dict[str, _DatasourceJob] = {}
        self._last_results: dict[str, SyncResult] = {}
        self._running: dict[str, bool] = {}
        # 키별 마지막 스케줄 설정(interval, enabled) — 비활성 잡은 ``_jobs`` 에 없으므로 따로 보관.
        self._schedules: dict[str, tuple[int, bool]] = {}
        self._lock = threading.Lock()
        self._reg_lock = threading.RLock()

    # ---- registration ----

    @_registry_locked
    def register(
        self,
        datasource_sync: BaseDatasourceSync,
        interval_minutes: int,
        enabled: bool = True,
    ) -> None:
        """sync 어댑터를 등록하고, ``enabled`` 이고 주기가 양수면 반복 스케줄을 건다.

        같은 키로 재등록하면 기존 잡을 멈추고 교체한다.
        """
        # 스케줄러 키 = datasource_name. 설정에서 datasource_id 를 지정하면 어댑터가
        # datasource_name 을 그 id 로 덮어쓰므로, run/status/schedule API 도 동일하게
        # datasource_id 로 호출된다(미설정 시엔 type 문자열). 양쪽이 같은 키를 쓴다.
        name = datasource_sync.datasource_name

        # Stop existing job if re-registering (비활성 재등록 시 상태에 남지 않도록 제거)
        if name in self._jobs:
            self._jobs.pop(name).stop()

        self._syncs[name] = datasource_sync
        self._running.setdefault(name, False)
        self._schedules[name] = (interval_minutes, bool(enabled))

        if enabled and interval_minutes > 0:
            job = _DatasourceJob(name, self._run_sync, interval_minutes)
            self._jobs[name] = job
            job.start()
            logger.info("Scheduled %s sync every %d minutes", name, interval_minutes)
        else:
            logger.info("Datasource %s registered (schedule disabled)", name)

    @_registry_locked
    def unregister(self, datasource: str) -> None:
        """등록 해제 — 잡을 멈추고 sync 객체/상태를 제거한다. 진행 중인 실행은 끝까지 돈다."""
        job = self._jobs.pop(datasource, None)
        if job:
            job.stop()
        self._syncs.pop(datasource, None)
        self._schedules.pop(datasource, None)
        self._last_results.pop(datasource, None)
        with self._lock:
            if not self._running.get(datasource):
                self._running.pop(datasource, None)
        logger.info("Datasource %s unregistered", datasource)

    @_registry_locked
    def replace(
        self,
        datasource_sync: BaseDatasourceSync,
        interval_minutes: int,
        enabled: bool = True,
    ) -> None:
        """연결 설정 변경용 재등록 — 같은 어댑터 타입이 다른 키로 등록돼 있으면 먼저 제거한다.

        datasource_id 가 바뀌면 키(datasource_name)도 바뀌는데, ``register`` 만 하면 옛 키의 잡이
        남아 (공유 settings 를 읽어) 새 설정으로 이중 sync 한다. 타입당 인스턴스는 하나다.
        """
        new_name = datasource_sync.datasource_name
        for name, existing in list(self._syncs.items()):
            if name != new_name and type(existing) is type(datasource_sync):
                logger.info("Datasource key changed: %s -> %s", name, new_name)
                self.unregister(name)
        self.register(datasource_sync, interval_minutes=interval_minutes, enabled=enabled)

    # ---- dynamic schedule control ----

    @_registry_locked
    def update_schedule(self, datasource: str, interval_minutes: int, enabled: bool) -> bool:
        """등록된 데이터 소스의 스케줄을 바꾼다 — 즉시 반영. 미등록 키면 False."""
        if datasource not in self._syncs:
            logger.warning("미등록 데이터 소스의 스케줄 변경 요청 무시: datasource=%s", datasource)
            return False

        if datasource in self._jobs:
            self._jobs[datasource].stop()
            del self._jobs[datasource]

        self._schedules[datasource] = (interval_minutes, bool(enabled))
        if enabled and interval_minutes > 0:
            job = _DatasourceJob(datasource, self._run_sync, interval_minutes)
            self._jobs[datasource] = job
            job.start()
            logger.info("Rescheduled %s sync every %d minutes", datasource, interval_minutes)
        else:
            logger.info("Disabled schedule for %s", datasource)

        return True

    def get_schedule(self, datasource: str) -> dict | None:
        """등록된 키의 현재 스케줄 설정. 미등록이면 None.

        ``enabled`` 는 설정 의도(활성 여부)이며 ``scheduled`` 는 실제 타이머 존재 여부다
        (interval 0 이하면 enabled 여도 잡이 없다).
        """
        with self._reg_lock:
            if datasource not in self._syncs:
                return None
            interval, enabled = self._schedules.get(datasource, (0, False))
            return {
                "datasource": datasource,
                "interval_minutes": interval,
                "enabled": enabled,
                "scheduled": datasource in self._jobs,
            }

    # ---- manual trigger ----

    def run_now(self, datasource: str) -> SyncResult | None:
        """데이터 소스 sync 를 즉시 실행(호출 스레드에서 동기 실행). 미등록 키면 None."""
        if datasource not in self._syncs:
            logger.debug("미등록 데이터 소스의 수동 sync 요청: datasource=%s", datasource)
            return None
        return self._run_sync(datasource)

    # ---- internal ----

    def _run_sync(self, datasource: str) -> SyncResult:
        """연결/해제를 감싸 sync 를 실행하고 결과를 ``_last_results`` 에 저장한다.

        이미 실행 중이면 건너뛰고 "Sync already in progress" 결과를 돌려준다(저장 안 함).
        예외는 삼켜 aborted 결과로 변환한다.
        """
        sync = self._syncs.get(datasource)
        if sync is None:  # 타이머 발화 직전에 unregister 된 경우
            logger.warning("등록 해제된 데이터 소스의 sync 요청 무시: datasource=%s", datasource)
            return SyncResult(
                datasource=datasource,
                finished_at=datetime.now(),
                errors=["Datasource is not registered"],
            )

        with self._lock:
            if self._running.get(datasource):
                logger.warning("Sync for %s already running, skipping", datasource)
                return SyncResult(
                    datasource=datasource,
                    finished_at=datetime.now(),
                    errors=["Sync already in progress"],
                )
            self._running[datasource] = True

        logger.info("Starting sync for %s", datasource)
        try:
            if not sync.connect():
                logger.warning("데이터 소스 연결 실패로 sync 중단: datasource=%s", datasource)
                result = SyncResult(
                    datasource=datasource,
                    finished_at=datetime.now(),
                    errors=["Failed to connect"],
                    aborted=True,
                )
                self._last_results[datasource] = result
                return result

            result = sync.sync()
            self._last_results[datasource] = result
            elapsed = (
                (result.finished_at - result.started_at).total_seconds()
                if result.finished_at else -1.0
            )
            logger.info(
                "sync 완료: datasource=%s success=%s created=%d updated=%d skipped=%d "
                "failed=%d removed=%d errors=%d elapsed=%.1fs",
                datasource, result.success, result.created, result.updated, result.skipped,
                result.failed, result.removed, len(result.errors), elapsed,
            )
            return result
        except Exception as e:
            logger.error("Sync error for %s: %s", datasource, e)
            result = SyncResult(
                datasource=datasource,
                finished_at=datetime.now(),
                errors=[str(e)],
                aborted=True,
            )
            self._last_results[datasource] = result
            return result
        finally:
            sync.disconnect()
            with self._lock:
                self._running[datasource] = False

    # ---- status ----

    def get_status(self, datasource: str) -> dict:
        """데이터 소스의 등록·스케줄·실행 중 여부와 마지막 결과·다음 실행 시각."""
        info: dict = {
            "datasource": datasource,
            "registered": datasource in self._syncs,
            "scheduled": datasource in self._jobs,
            "running": self._running.get(datasource, False),
            "interval_minutes": None,
            "last_result": None,
            "next_run": None,
        }
        if datasource in self._jobs:
            job = self._jobs[datasource]
            info["interval_minutes"] = job.interval_minutes
            info["next_run"] = job.next_run.isoformat() if job.next_run else None
        if datasource in self._last_results:
            info["last_result"] = self._last_results[datasource].to_dict()
        return info

    def get_all_status(self) -> list[dict]:
        """등록된 모든 데이터 소스의 상태 목록."""
        return [self.get_status(name) for name in self._syncs]

    # ---- lifecycle ----

    def start(self) -> None:
        """등록된 잡 중 타이머가 없는 것을 시작한다(앱 시작 시 호출)."""
        for job in self._jobs.values():
            if not job._timer:
                job.start()
        logger.info("Scheduler started (%d datasources)", len(self._jobs))

    def stop(self) -> None:
        """모든 잡의 타이머를 멈춘다(진행 중인 sync 는 끝까지 돈다)."""
        for job in self._jobs.values():
            job.stop()
        logger.info("Scheduler stopped")
