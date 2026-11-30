# SPDX-License-Identifier: Apache-2.0
"""수집 작업 큐·워커·진행 보고(design/datasource-sync-scope-design.md §5.2, §7.1).

- 작업은 메모리 큐에 들어가고 워커 스레드(기본 4개)가 꺼내 실행한다. 같은 데이터 소스는 동시에 하나만.
- 진행은 단계(LISTING → COLLECTING → REMOVING)와 처리한 테이블 수로 잰다. 대상 조회(LISTING) 진행은 따로
  ``listing_done/listing_total``(컨테이너 수, 범위가 전체면 모름=None)로 보고한다(TODO-031 — 예전 백엔드는 이 키를 무시한다). 모든 어댑터가 테이블마다
  ``client.get_dataset_by_urn`` 을 한 번 호출하므로 클라이언트를 감싸 그 호출을 센다.
- 진행 보고는 카탈로그 ``PATCH /internal/sync-runs/{id}`` 로 밀어 넣는다 — 바뀐 내용은 최대 5초 간격으로 묶고,
  변화가 없어도 30초마다 보내 하트비트로 쓴다. 끝난 작업은 결과와 실패 항목을 보낸다.
- 취소는 협조적이다 — 다음 테이블로 넘어갈 때 확인하고 ``JobCancelled`` 로 빠져나온다. 어댑터의
  ``except Exception`` 에 잡히지 않도록 ``BaseException`` 을 상속한다.
- 접속 정보(config)는 작업이 끝나면 메모리에서 지우고, 조회 응답·로그에는 넣지 않는다.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sync.jobs.adapters import JobConfigError, build_job_sync, scope_containers, validate_job

logger = logging.getLogger(__name__)

TERMINAL = frozenset({"SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"})
MAX_ITEMS = 1000


class JobCancelled(BaseException):
    """취소 요청으로 작업을 멈춤. 어댑터의 ``except Exception`` 을 통과하도록 BaseException."""


class DatasourceBusyError(Exception):
    """같은 데이터 소스의 작업이 이미 대기·실행 중."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


@dataclass
class Job:
    job_id: int
    type: str
    datasource_key: str
    scope: dict
    config: dict | None = field(default=None, repr=False)
    status: str = "QUEUED"
    phase: str | None = None
    current_target: str | None = None
    progress_done: int = 0
    progress_total: int | None = None
    # 대상 조회(LISTING) 단계 진행 — 컨테이너 단위. 범위가 전체면 수를 모른다(None)
    listing_done: int | None = None
    listing_total: int | None = None
    created: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    removed: int = 0
    errors: list[str] = field(default_factory=list)
    error_message: str | None = None
    queued_at: datetime = field(default_factory=_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    cancel_requested: bool = False
    # 보고 상태
    dirty: bool = True
    last_reported: float = 0.0
    final_reported: bool = False

    def check_cancel(self) -> None:
        if self.cancel_requested:
            raise JobCancelled()

    def public(self) -> dict:
        """조회 응답 — 접속 정보는 담지 않는다."""
        return {
            "job_id": self.job_id, "type": self.type, "datasource_key": self.datasource_key,
            "scope": self.scope, "status": self.status, "phase": self.phase,
            "current_target": self.current_target,
            "progress_done": self.progress_done, "progress_total": self.progress_total,
            "listing_done": self.listing_done, "listing_total": self.listing_total,
            "created": self.created, "updated": self.updated, "skipped": self.skipped,
            "failed": self.failed, "removed": self.removed,
            "error_message": self.error_message, "cancel_requested": self.cancel_requested,
            "queued_at": _iso(self.queued_at), "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
        }

    def report_payload(self) -> dict:
        payload = {k: v for k, v in self.public().items()
                   if k not in ("job_id", "type", "datasource_key", "scope", "queued_at", "cancel_requested")}
        if self.status in TERMINAL:
            payload["items"] = [{"level": "ERROR", "message": e[:1000]} for e in self.errors[:MAX_ITEMS]]
            payload["items_total"] = len(self.errors)
        return payload


def _count_in_scope(sync, items: list[dict]) -> int:
    """탐색 결과 중 이번 범위(일부 테이블·제외 패턴)에 드는 테이블 수 — 진행률의 전체 수."""
    rules = getattr(sync, "scope_rules", None)
    if rules is None or not rules.filters_tables:
        return len(items)
    count = 0
    for d in items:
        q = d.get("qualified_name") or ".".join(
            str(d[k]) for k in ("database", "schema", "table") if d.get(k))
        if q and sync._in_scope(q):
            count += 1
    return count


class _ProgressClient:
    """카탈로그 클라이언트 대리자 — 테이블 단위 호출(``get_dataset_by_urn``)로 진행을 세고 취소를 확인한다."""

    def __init__(self, inner, job: Job):
        self._inner = inner
        self._job = job

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def get_dataset_by_urn(self, urn: str):
        job = self._job
        job.check_cancel()
        job.progress_done += 1
        # URN → 화면에는 경로(qualified_name)만
        from sync.core.urn import try_parse
        parsed = try_parse(urn)
        job.current_target = parsed.name if parsed is not None else urn
        job.dirty = True
        return self._inner.get_dataset_by_urn(urn)


class JobManager:
    """메모리 큐 + 워커 풀 + 진행 보고 스레드."""

    def __init__(self, base_settings, client_factory: Callable, *, max_workers: int = 4,
                 report_interval: float = 5.0, heartbeat_interval: float = 30.0,
                 retain_seconds: float = 3600.0, reporter: Callable[[Job], None] | None = None):
        self._settings = base_settings
        self._client_factory = client_factory
        self.max_workers = max(1, int(max_workers))
        self._pool = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="sync-job")
        self._lock = threading.Lock()
        self._jobs: dict[int, Job] = {}
        self._active_keys: dict[str, int] = {}
        self._running = 0
        self._report_interval = report_interval
        self._heartbeat_interval = heartbeat_interval
        self._retain_seconds = retain_seconds
        self._reporter = reporter or self._report_to_catalog
        self._report_client = None
        self._stop = threading.Event()
        self._reporter_thread: threading.Thread | None = None

    # ------------------------------------------------------------------ 수명주기

    def start(self) -> None:
        if self._reporter_thread and self._reporter_thread.is_alive():
            return
        self._stop.clear()
        self._reporter_thread = threading.Thread(target=self._report_loop, name="sync-job-reporter", daemon=True)
        self._reporter_thread.start()
        logger.info("수집 작업 관리자 시작: workers=%d", self.max_workers)

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            for job in self._jobs.values():
                if job.status not in TERMINAL:
                    job.cancel_requested = True
        self._pool.shutdown(wait=False, cancel_futures=True)
        logger.info("수집 작업 관리자 종료")

    # ------------------------------------------------------------------ API

    def submit(self, job_id: int, ds_type: str, datasource_key: str, config: dict, scope: dict) -> tuple[Job, bool]:
        """작업을 큐에 넣는다. 같은 id 가 있으면 그 작업을 그대로 돌려준다(재시도 안전).

        반환: ``(job, created)``. 설정 오류는 ``JobConfigError``, 같은 데이터 소스 실행 중이면 ``DatasourceBusyError``.
        """
        with self._lock:
            existing = self._jobs.get(job_id)
            if existing is not None:
                return existing, False
            if datasource_key in self._active_keys:
                raise DatasourceBusyError(
                    f"데이터 소스 '{datasource_key}' 의 수집 작업(#{self._active_keys[datasource_key]})이 이미 진행 중입니다.")
            # 요청 단계에서 설정·범위를 검증한다(실행 중 실패보다 바로 422 가 낫다)
            validate_job(self._settings, ds_type, config, datasource_key, scope)
            job = Job(job_id=job_id, type=ds_type, datasource_key=datasource_key, scope=scope, config=dict(config))
            self._jobs[job_id] = job
            self._active_keys[datasource_key] = job_id
        logger.info("수집 작업 접수: job=%d type=%s datasource=%s", job_id, ds_type, datasource_key)
        self._pool.submit(self._run, job)
        return job, True

    def get(self, job_id: int) -> Job | None:
        return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.queued_at, reverse=True)

    def cancel(self, job_id: int) -> Job | None:
        job = self._jobs.get(job_id)
        if job is None:
            return None
        if job.status not in TERMINAL and not job.cancel_requested:
            job.cancel_requested = True
            job.dirty = True
            logger.info("수집 작업 취소 요청: job=%d datasource=%s", job_id, job.datasource_key)
        return job

    def status(self) -> dict:
        with self._lock:
            queued = sum(1 for j in self._jobs.values() if j.status == "QUEUED")
            return {"workers": self.max_workers, "running": self._running, "queued": queued,
                    "retained": len(self._jobs)}

    # ------------------------------------------------------------------ 실행

    def _run(self, job: Job) -> None:
        if job.cancel_requested:
            self._finish(job, "CANCELLED", "실행 전에 중지되었습니다.")
            return
        with self._lock:
            self._running += 1
        job.status, job.started_at, job.phase, job.dirty = "RUNNING", _now(), "LISTING", True
        sync = None
        try:
            client = _ProgressClient(self._client_factory(self._settings), job)
            sync = build_job_sync(client, self._settings, job.type, job.config or {}, job.datasource_key, job.scope)
            if not sync.connect():
                # 어댑터가 사유를 분류해 두었으면(드라이버 없음 등) 그 문구를 쓴다 — 연결 테스트와 같게(DEF-SYNC-001)
                reason = getattr(sync, "connect_error", None)
                self._finish(job, "FAILED", reason or "원본에 연결하지 못했습니다 — 접속 정보와 네트워크를 확인하세요.")
                return
            job.check_cancel()
            try:
                containers = scope_containers(job.scope)
            except JobConfigError:
                containers = []
            if containers:
                job.listing_done, job.listing_total, job.dirty = 0, len(containers), True
            try:
                job.progress_total = _count_in_scope(sync, sync.discover())
                if containers:
                    job.listing_done = len(containers)
            except Exception as e:  # noqa: BLE001 — 전체 수만 모를 뿐 수집은 계속
                logger.warning("수집 대상 조회 실패(진행률 없이 계속): job=%d err=%s", job.job_id, e)
                job.progress_total = None
            job.check_cancel()
            job.phase, job.dirty = "COLLECTING", True
            original_remove = sync._mark_removed_datasets

            def _removing(result, _orig=original_remove):
                job.check_cancel()
                job.phase, job.current_target, job.dirty = "REMOVING", None, True
                return _orig(result)

            sync._mark_removed_datasets = _removing
            result = sync.sync()
            job.created, job.updated, job.skipped = result.created, result.updated, result.skipped
            job.failed, job.removed, job.errors = result.failed, result.removed, list(result.errors)
            if result.aborted:
                self._finish(job, "FAILED", result.errors[0] if result.errors else "수집을 시작하지 못했습니다.")
            elif result.failed or result.errors:
                self._finish(job, "PARTIAL", result.errors[0] if result.errors else None)
            else:
                self._finish(job, "SUCCEEDED", None)
        except JobCancelled:
            self._finish(job, "CANCELLED", "중지되었습니다.")
        except JobConfigError as e:
            self._finish(job, "FAILED", str(e))
        except Exception as e:  # noqa: BLE001 — 작업 실패로 기록, 상세는 로그
            logger.exception("수집 작업 실패: job=%d datasource=%s", job.job_id, job.datasource_key)
            self._finish(job, "FAILED", f"수집 중 오류: {type(e).__name__}: {str(e)[:300]}")
        finally:
            if sync is not None:
                try:
                    sync.disconnect()
                except Exception:  # noqa: BLE001
                    logger.debug("연결 해제 실패 무시: job=%d", job.job_id)
            with self._lock:
                if job.started_at is not None:
                    self._running = max(0, self._running - 1)

    def _finish(self, job: Job, status: str, message: str | None) -> None:
        job.status, job.finished_at = status, _now()
        job.phase = "DONE"
        job.current_target = None
        if message and not job.error_message:
            job.error_message = message[:1000]
        job.config = None  # 접속 정보는 끝나면 버린다
        job.dirty = True
        with self._lock:
            if self._active_keys.get(job.datasource_key) == job.job_id:
                del self._active_keys[job.datasource_key]
        logger.info("수집 작업 종료: job=%d status=%s created=%d updated=%d failed=%d removed=%d",
                    job.job_id, status, job.created, job.updated, job.failed, job.removed)

    # ------------------------------------------------------------------ 보고

    def _report_to_catalog(self, job: Job) -> None:
        if self._report_client is None:
            self._report_client = self._client_factory(self._settings)
        self._report_client.report_sync_run(job.job_id, job.report_payload())

    def report_due(self, now: float | None = None) -> None:
        """보고할 작업을 보낸다(보고 스레드가 1초마다 호출, 테스트에서 직접 호출)."""
        now = time.monotonic() if now is None else now
        for job in list(self._jobs.values()):
            if job.final_reported:
                continue
            terminal = job.status in TERMINAL
            elapsed = now - job.last_reported
            due = (terminal and job.dirty) or (job.dirty and elapsed >= self._report_interval) \
                or (not terminal and elapsed >= self._heartbeat_interval)
            if not due:
                continue
            try:
                self._reporter(job)
            except Exception as e:  # noqa: BLE001 — 다음 주기에 다시 시도
                logger.warning("수집 작업 진행 보고 실패(재시도 예정): job=%d err=%s", job.job_id, e)
                job.last_reported = now
                continue
            job.dirty = False
            job.last_reported = now
            if terminal:
                job.final_reported = True
        self._evict(now)

    def _evict(self, now: float) -> None:
        """보고를 마치고 보관 시간이 지난 작업을 지운다(백엔드가 GET 으로 가져갈 시간을 준다)."""
        cutoff = _now().timestamp() - self._retain_seconds
        with self._lock:
            for job_id in [j.job_id for j in self._jobs.values()
                           if j.status in TERMINAL and j.finished_at and j.finished_at.timestamp() < cutoff]:
                del self._jobs[job_id]

    def _report_loop(self) -> None:
        while not self._stop.wait(1.0):
            try:
                self.report_due()
            except Exception:  # noqa: BLE001
                logger.exception("진행 보고 루프 오류")
