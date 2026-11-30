# SPDX-License-Identifier: Apache-2.0
"""실행 루프 — 카탈로그에서 실행을 가져와 Trino 에 쿼리를 내고 결과를 돌려준다.

한 실행(job)은 단계(step)의 목록이다. 단계마다 쿼리 하나를 실행해 첫 행을 모은다. 단계에 ``fallback`` 이
있으면(같은 테이블의 규칙을 묶은 스캔 쿼리) 그 쿼리가 실패했을 때 대신 실행할 규칙별 쿼리들이다 — 잘못된
정규식 하나가 나머지 규칙을 막지 않게 한다.

Trino 경로에서는 원본 DB 에 접속하지 않는다(Trino 가 접속한다). 규칙의 뜻도 모른다(카탈로그가 SQL 로 바꿔 준다).

Trino 연결이 없는 데이터셋은 카탈로그가 ``engine: DIRECT`` 실행을 준다 — 원천 DB 를 직접 읽어 규칙 명세를
Python 으로 계산한다(``direct.py``). 판정은 두 경로 모두 카탈로그가 한다.

한 실행이 두 경로를 함께 쓸 수도 있다 — Trino 실행에 커스텀 Python 규칙이 있으면 그 단계에만 ``engine: DIRECT`` 가 붙고,
실행에 원천 접속 정보(``direct``)가 함께 온다. 단계마다 ``engine`` 을 보고(없으면 실행의 ``engine``) 실행 방법을 고른다.

프로파일 실행(``kind: PROFILE``)은 단계 하나(``kind: profile``)다 — 모든 컬럼의 통계를 묶은 쿼리를 내고, 실패하면
컬럼별 쿼리(``fallback``)를 낸 뒤, 고유값이 적은 컬럼(``top_max`` 이하)만 최빈값 쿼리(``top``)를 낸다. 같은 단계를
경로(Trino / 원천 직접)에 맞는 연결로 실행한다.

위반 샘플: 결과를 제출하면 카탈로그가 실패한 규칙의 샘플 쿼리(``samples``)를 돌려준다. 워커는 이어서 그 쿼리를 내
``/runs/{id}/samples`` 로 보낸다 — 실행은 이미 끝났으므로 진행 보고 · 취소 확인 없이, 실패해도 로그만 남긴다.
원천 직접 경로는 읽는 동안 위반 행을 모아(``direct.Probe``) 결과와 함께 보낸다.
"""

from __future__ import annotations

import asyncio
import logging
import time

import httpx

from quality_worker import direct, trino_client
from quality_worker.catalog_client import CatalogClient, CatalogError, RunGone
from quality_worker.config import Settings

logger = logging.getLogger(__name__)

# 결과 제출 재시도 — 카탈로그가 잠깐 내려가도 끝낸 진단을 버리지 않는다(합계 약 1분)
COMPLETE_RETRY_DELAYS = (2, 5, 10, 20, 30)


class _Cancelled(Exception):
    """사용자가 실행을 취소했다."""


class _SubmitFailed(Exception):
    """결과를 카탈로그에 제출하지 못했다 — 실행을 실패로 알린다."""


class _Abandoned(Exception):
    """카탈로그가 이 실행을 다른 상태로 바꿨다 — 조용히 그만둔다."""


class _QueryFailed(Exception):
    """프로파일 쿼리 하나가 실패했다 — 그 쿼리의 오류로 결과에 남기고 다음 쿼리로 넘어간다."""

    def __init__(self, error: str, error_type: str | None = None):
        super().__init__(error)
        self.message = error
        self.error_type = error_type


class Runner:
    def __init__(self, settings: Settings, catalog: CatalogClient, trino_http: httpx.AsyncClient | None = None):
        self.settings = settings
        self.catalog = catalog
        self._trino_http = trino_http  # 테스트용 — None 이면 쿼리마다 새 클라이언트
        # 상태 확인(/health)이 읽는 값
        self.started = time.time()
        self.current_run_id: int | None = None
        self.runs_done = 0
        self.catalog_ok_at: float | None = None
        self.catalog_error: str | None = None

    # ------------------------------------------------------------------ 카탈로그 통신 상태

    def _ok(self) -> None:
        self.catalog_ok_at = time.time()
        self.catalog_error = None

    def _fail(self, e: Exception) -> None:
        message = str(e).strip() or type(e).__name__
        if isinstance(e, CatalogError) and e.status in (401, 403):
            message = (f"카탈로그가 인증을 거부했습니다({e.status}: {message}). API 키(범위 catalog:write, 역할 관리자)를 "
                       "확인하세요 — ARGUS_CATALOG_API_KEY 또는 catalog.api_key")
        if message != self.catalog_error:
            logger.error("카탈로그 요청 실패: %s", message)
        self.catalog_error = message

    # ------------------------------------------------------------------ 한 실행

    async def _run_query(self, job: dict, sql: str, state: "_JobState | _Quiet", step: dict | None = None,
                         *, all_rows: bool = False, with_columns: bool = False):
        """쿼리 하나를 실행해 첫 행(``all_rows`` 면 모든 행, ``with_columns`` 면 (컬럼 이름, 모든 행))을 돌려준다.
        ``step`` 의 ``catalog``·``schema`` 는 세션의 기본값."""
        trino = job["trino"]
        endpoint = trino_client.TrinoEndpoint(
            base_url=trino["base_url"], user=trino.get("user") or "argus", password=trino.get("password") or None)
        try:
            result = await trino_client.execute(
                endpoint, sql,
                source=job.get("source"),
                client_tags=tuple(job.get("client_tags") or ()),
                session=job.get("session") or None,
                catalog=(step or {}).get("catalog") or None,
                schema=(step or {}).get("schema") or None,
                on_poll=state.on_poll,
                request_timeout=self.settings.trino_request_timeout,
                verify=self.settings.trino_verify_ssl,
                client=self._trino_http,
            )
        except trino_client.TrinoQueryCancelled as e:
            raise (_Abandoned() if state.abandoned else _Cancelled()) from e
        state.add_query(result.query_id)
        if with_columns:
            return list(result.columns), result.rows
        if all_rows:
            return result.rows
        if not result.rows:
            raise trino_client.TrinoQueryError("Trino 가 결과 행을 돌려주지 않았습니다.", query_id=result.query_id)
        return result.rows[0]

    async def _run_step(self, job: dict, step: dict, state: "_JobState") -> list[dict]:
        """단계 하나를 실행한다. 반환: 결과 목록(``{key, row}`` 또는 ``{key, error}``)."""
        await state.report(current_target=step.get("label") or step["key"])
        try:
            row = await self._run_query(job, step["sql"], state, step)
            return [{"key": step["key"], "row": row}]
        except trino_client.TrinoUnavailableError as e:
            # Trino 에 닿지 못했다 — 규칙별로 다시 내도 같을 것이므로 이 단계만 실패로 적고, 앞 단계의 결과는 살린다
            logger.warning("Trino 접속 실패로 단계를 건너뜀: run_id=%s %s", job["run_id"], e)
            return [_error(step["key"], e)]
        except trino_client.TrinoQueryError as e:
            results = [_error(step["key"], e)]
            fallback = step.get("fallback") or []
            if not fallback:
                return results
            logger.warning("묶은 쿼리 실패 — 규칙별로 다시 실행: run_id=%s %s", job["run_id"], e)
            state.total += len(fallback)
            for sub in fallback:
                await state.report(current_target=sub.get("label") or sub["key"])
                try:
                    results.append({"key": sub["key"], "row": await self._run_query(job, sub["sql"], state)})
                except (trino_client.TrinoQueryError, trino_client.TrinoUnavailableError) as sub_error:
                    results.append(_error(sub["key"], sub_error))
                state.done += 1
            return results

    async def _profile_query(self, job: dict, sql: str, state: "_JobState", *, limit: int = 1) -> list[list]:
        """프로파일 쿼리 하나 — 경로에 맞게 실행해 앞 ``limit`` 행. 실패는 ``_QueryFailed``(결과로 남길 오류)."""
        if job.get("engine") == "DIRECT":
            try:
                return await direct.fetch_rows(
                    job["direct"], sql, limit=limit, connect_timeout=self.settings.direct_connect_timeout,
                    query_timeout=self.settings.direct_query_timeout, should_stop=state.should_stop)
            except direct.Stopped as e:
                raise (_Abandoned() if state.abandoned else _Cancelled()) from e
            except direct.DirectError as e:
                raise _QueryFailed(_message(e), e.error_type) from e
        try:
            rows = await self._run_query(job, sql, state, all_rows=True)
        except (trino_client.TrinoQueryError, trino_client.TrinoUnavailableError) as e:
            failure = _error("", e)
            raise _QueryFailed(failure["error"], failure["error_type"]) from e
        return rows[:limit]

    async def _run_samples(self, job: dict, steps: list[dict]) -> None:
        """실패한 규칙의 위반 샘플 쿼리를 내 카탈로그에 보낸다. 덤이라 어떤 실패도 실행 결과를 바꾸지 않는다."""
        if not steps:
            return
        quiet = _Quiet()
        results: list[dict] = []
        for step in steps:
            try:
                if job.get("engine") == "DIRECT":
                    columns, rows = await direct.fetch_table(
                        job["direct"], step["sql"], limit=5, connect_timeout=self.settings.direct_connect_timeout,
                        query_timeout=self.settings.direct_query_timeout)
                else:
                    columns, rows = await self._run_query(job, step["sql"], quiet, step, with_columns=True)
                results.append({"key": step["key"], "columns": columns, "rows": rows[:5]})
            except (direct.DirectError, trino_client.TrinoQueryError, trino_client.TrinoUnavailableError,
                    trino_client.TrinoQueryCancelled, httpx.HTTPError) as e:
                logger.warning("위반 샘플 쿼리 실패: run_id=%s %s %s", job["run_id"], step.get("key"), _message(e))
                results.append({"key": step["key"], "error": _message(e)})
        try:
            await self.catalog.samples(job["run_id"], results)
            self._ok()
            logger.info("위반 샘플 제출: run_id=%s 규칙 %d개", job["run_id"], len(results))
        except RunGone:
            pass
        except (httpx.HTTPError, CatalogError) as e:
            self._fail(e)

    async def _run_profile_step(self, job: dict, step: dict, state: "_JobState") -> list[dict]:
        """프로파일 단계 — 묶은 통계 쿼리, 실패하면 컬럼별 쿼리, 이어서 고유값이 적은 컬럼의 최빈값 쿼리."""
        await state.report(current_target=step.get("label") or step["key"])
        results: list[dict] = []
        rows: dict[str, list] = {}

        async def one(key: str, label: str | None, sql: str, limit: int | None = None) -> None:
            """``limit`` 이 없으면 첫 행(``row``), 있으면 앞 ``limit`` 행(``rows``)을 결과로 남긴다."""
            await state.report(current_target=label or key)
            try:
                got = await self._profile_query(job, sql, state, limit=limit or 1)
            except _QueryFailed as e:
                results.append({"key": key, "error": e.message, "error_type": e.error_type})
                return
            if limit is None:
                if not got:
                    results.append({"key": key, "error": "결과 행이 없습니다"})
                    return
                rows[key] = got[0]
                results.append({"key": key, "row": got[0]})
            else:
                results.append({"key": key, "rows": got})

        await one(step["key"], step.get("label"), step["sql"])
        if step["key"] not in rows and step.get("fallback"):
            logger.warning("묶은 프로파일 쿼리 실패 — 컬럼별로 다시 실행: run_id=%s", job["run_id"])
            state.total += len(step["fallback"])
            for sub in step["fallback"]:
                await one(sub["key"], sub.get("label"), sub["sql"])
                state.done += 1
        top_max = int(step.get("top_max") or 0)
        for top in step.get("top") or []:
            main = rows.get(step["key"])
            row, at = (main, top["at"]) if main is not None else (rows.get(top.get("fallback_key") or ""), top.get("fallback_at"))
            try:
                distinct = int(row[at]) if row is not None and at is not None else 0
            except (TypeError, ValueError, IndexError):
                distinct = 0
            if 0 < distinct <= top_max:
                await one(top["key"], top.get("label"), top["sql"], limit=distinct)
        return results

    async def _run_direct_step(self, job: dict, step: dict, state: "_JobState") -> list[dict]:
        """직접 진단 단계 하나.

        읽기 단계(``probes``·``python`` 이 있음)는 원천을 한 번 읽어 규칙별 결과와 읽기 요약(``direct``)을 돌려주고,
        쿼리 단계(원천 집계 · 참조관계)는 원천에 쿼리를 내 첫 행을 돌려준다. 원천 집계가 실패하면 ``fallback`` 의
        규칙별 쿼리를 다시 낸다(Trino 스캔과 같다).
        """
        label = step.get("label") or step["key"]
        await state.report(current_target=label)
        if "probes" not in step and "python" not in step:
            async def one(key: str, sql: str) -> dict:
                try:
                    row = await direct.fetch_row(
                        job["direct"], sql, connect_timeout=self.settings.direct_connect_timeout,
                        query_timeout=self.settings.direct_query_timeout, should_stop=state.should_stop)
                except direct.Stopped as e:
                    raise (_Abandoned() if state.abandoned else _Cancelled()) from e
                except direct.DirectError as e:
                    logger.warning("원천 쿼리 실패: run_id=%s %s %s", job["run_id"], key, e)
                    return {"key": key, "error": _message(e), "error_type": e.error_type}
                return {"key": key, "row": row}

            first = await one(step["key"], step["sql"])
            if "row" in first or not step.get("fallback"):
                return [first]
            # 원천 집계 쿼리가 실패했다 — 규칙별 쿼리를 다시 내 문제 규칙만 실패로 남긴다
            logger.warning("원천 집계 실패 — 규칙별로 다시 실행: run_id=%s", job["run_id"])
            results = [first]
            state.total += len(step["fallback"])
            for sub in step["fallback"]:
                if await state.report(current_target=sub.get("label") or sub["key"]):
                    raise (_Abandoned() if state.abandoned else _Cancelled())
                results.append(await one(sub["key"], sub["sql"]))
                state.done += 1
            return results
        evaluator = direct.Evaluator(step, keep_rows=bool(step.get("python")))

        async def on_batch(rows: int) -> bool:
            state.target = f"{label} — {rows:,}행 읽음"
            return await state.report(force=False)

        try:
            rows, truncated = await direct.scan(
                job["direct"], step["sql"], evaluator,
                max_rows=self.settings.direct_max_rows, fetch_size=self.settings.direct_fetch_size,
                connect_timeout=self.settings.direct_connect_timeout,
                query_timeout=self.settings.direct_query_timeout, on_batch=on_batch,
            )
        except direct.Stopped as e:
            raise (_Abandoned() if state.abandoned else _Cancelled()) from e
        except direct.DirectError as e:
            logger.warning("원천 직접 읽기 실패: run_id=%s %s", job["run_id"], e)
            return [{"key": step["key"], "error": _message(e), "error_type": e.error_type}]
        if truncated:
            logger.warning("행 수 상한(direct.max_rows=%d)으로 앞부분만 평가: run_id=%s", rows, job["run_id"])
        python: list[dict] = []
        if step.get("python"):
            await state.report(current_target=f"{label} — 커스텀 Python {len(step['python'])}개")
            # 플러그인은 동기 코드라 스레드에서 — 그동안에도 진행 보고가 끊기지 않게
            python = await asyncio.to_thread(evaluator.run_python, step["python"], self.settings.direct_checks_dir)
        return [*evaluator.results(), *python, {"key": direct.META_KEY, "rows_read": rows, "truncated": truncated}]

    async def process(self, job: dict) -> None:
        """실행 하나를 처음부터 끝까지 처리한다. 어떤 경우에도 카탈로그에 끝 상태(또는 대기)를 알린다."""
        run_id = job["run_id"]
        steps = job.get("steps") or []
        state = _JobState(self, run_id, total=len(steps))
        self.current_run_id = run_id
        logger.info("품질 진단 실행 시작: run_id=%s engine=%s table=%s 단계 %d개",
                    run_id, job.get("engine") or "TRINO", job.get("table"), len(steps))
        try:
            results: list[dict] = []
            for step in steps:
                if step.get("kind") == "profile":
                    run_step = self._run_profile_step
                elif (step.get("engine") or job.get("engine")) == "DIRECT":
                    run_step = self._run_direct_step
                else:
                    run_step = self._run_step
                results.extend(await run_step(job, step, state))
                state.done += 1
                await state.report()
            run = await self._complete(run_id, results, state.query_ids)
            logger.info("품질 진단 실행 종료: run_id=%s status=%s", run_id, run.get("status"))
            await self._run_samples(job, run.get("samples") or [])
        except _Cancelled:
            await self._finish(run_id, "CANCELLED", "사용자가 중지했습니다.", state.query_ids)
            logger.info("품질 진단 실행 취소: run_id=%s", run_id)
        except (_Abandoned, RunGone):
            logger.warning("실행이 카탈로그에서 다른 상태로 바뀌어 그만둡니다: run_id=%s", run_id)
        except _SubmitFailed as e:
            # 조용히 그만두면 5분 뒤 "워커 응답 없음" 으로 남아 원인을 알 수 없다 — 사유를 알린다
            await self._finish(run_id, "FAILED", f"진단 결과를 카탈로그에 제출하지 못했습니다: {_message(e)}", state.query_ids)
            logger.error("결과 제출 실패: run_id=%s %s", run_id, e)
        except asyncio.CancelledError:
            # 워커 종료 — Trino 쿼리는 trino_client 가 취소했다. 다른 워커가 다시 잡도록 되돌린다.
            await asyncio.shield(self._finish(run_id, "REQUEUE", None, state.query_ids))
            logger.info("워커 종료로 실행을 대기열에 되돌림: run_id=%s", run_id)
            raise
        except httpx.HTTPError as e:
            await self._finish(run_id, "FAILED", f"Trino 에 접속하지 못했습니다: {type(e).__name__}", state.query_ids)
            logger.warning("Trino 접속 실패: run_id=%s %r", run_id, e)
        except Exception as e:  # noqa: BLE001 — 실행 하나의 오류가 워커를 멈추지 않게
            logger.exception("품질 진단 실행 오류: run_id=%s", run_id)
            await self._finish(run_id, "FAILED", f"실행 중 오류가 발생했습니다: {type(e).__name__}", state.query_ids)
        finally:
            self.current_run_id = None
            self.runs_done += 1

    async def _complete(self, run_id: int, results: list[dict], query_ids: list[str]) -> dict:
        for delay in (*COMPLETE_RETRY_DELAYS, None):
            try:
                run = await self.catalog.complete(run_id, results, query_ids)
                self._ok()
                return run
            except RunGone:
                raise
            except (httpx.HTTPError, CatalogError) as e:
                self._fail(e)
                if delay is None or (isinstance(e, CatalogError) and e.status < 500):
                    raise _SubmitFailed(_message(e)) from e
                await asyncio.sleep(delay)
        raise AssertionError("unreachable")

    async def _finish(self, run_id: int, outcome: str, message: str | None, query_ids: list[str]) -> None:
        try:
            await self.catalog.finish(run_id, outcome, message, query_ids)
            self._ok()
        except RunGone:
            pass
        except (httpx.HTTPError, CatalogError) as e:
            # 알리지 못해도 카탈로그가 보고 없는 실행을 5분 뒤 실패로 정리한다
            self._fail(e)

    # ------------------------------------------------------------------ 루프

    async def run_once(self) -> bool:
        """대기 실행 하나를 가져와 처리한다. 처리했으면 True."""
        try:
            job = await self.catalog.claim()
            self._ok()
        except (httpx.HTTPError, CatalogError) as e:
            self._fail(e)
            return False
        if not job:
            return False
        await self.process(job)
        return True

    async def run_forever(self, stop: asyncio.Event) -> None:
        """종료 신호(``stop``)를 받을 때까지 대기열을 폴링한다."""
        stopper = asyncio.create_task(stop.wait())
        try:
            while not stop.is_set():
                job = asyncio.create_task(self.run_once())
                await asyncio.wait({job, stopper}, return_when=asyncio.FIRST_COMPLETED)
                if not job.done():
                    job.cancel()
                    try:
                        await job
                    except asyncio.CancelledError:
                        pass
                    break
                try:
                    worked = job.result()
                except Exception:  # noqa: BLE001 — 예상하지 못한 오류로 워커가 죽지 않게
                    logger.exception("대기열 처리 오류 — 잠시 뒤 다시 시도")
                    worked = False
                if not worked:
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=self.settings.poll_seconds)
                    except asyncio.TimeoutError:
                        pass
        finally:
            stopper.cancel()


def _message(e: Exception) -> str:
    return (str(e).strip() or type(e).__name__)[:500]


def _error(key: str, e: Exception) -> dict:
    """실패한 쿼리의 결과 — ``error_type`` 은 Trino 의 errorType(쿼리 잘못인지 일시적 문제인지 카탈로그가 가른다)."""
    name = getattr(e, "error_name", None)
    # 관리자가 Trino 에서 쿼리를 죽인 것은 규칙의 잘못이 아니다
    kind = None if name == "USER_CANCELED" else getattr(e, "error_type", None)
    return {"key": key, "error": _message(e), "error_type": kind}


class _Quiet:
    """끝난 실행의 덤 쿼리(위반 샘플)용 — 진행을 보고하지 않고 취소도 확인하지 않는다."""

    def add_query(self, query_id: str | None) -> bool:
        return False

    async def on_poll(self, query_id: str | None) -> bool:
        return False


class _JobState:
    """한 실행의 진행 상태 — 카탈로그에 보고하고 취소 요청을 읽는다."""

    def __init__(self, runner: Runner, run_id: int, total: int):
        self.runner = runner
        self.run_id = run_id
        self.total = total
        self.done = 0
        self.target: str | None = None
        self.query_ids: list[str] = []
        self.abandoned = False
        self._last = 0.0

    def add_query(self, query_id: str | None) -> bool:
        if query_id and query_id not in self.query_ids:
            self.query_ids.append(query_id)
            return True
        return False

    async def should_stop(self) -> bool:
        """원본 쿼리를 도는 동안 묻는다 — 보고 간격(``worker.heartbeat_seconds``)마다 카탈로그에 확인한다."""
        return await self.report(force=False)

    async def report(self, *, force: bool = True, current_target: str | None = None) -> bool:
        """진행을 보고하고 "이 쿼리를 멈춰야 하는가" 를 돌려준다. 카탈로그에 닿지 않으면 계속 실행한다."""
        if current_target is not None:
            self.target = current_target
        now = time.monotonic()
        if not force and now - self._last < self.runner.settings.heartbeat_seconds:
            return False
        self._last = now
        try:
            reply = await self.runner.catalog.heartbeat(
                self.run_id, progress_done=self.done, progress_total=self.total,
                current_target=self.target, query_ids=self.query_ids)
            self.runner._ok()
        except RunGone:
            self.abandoned = True
            return True
        except (httpx.HTTPError, CatalogError) as e:
            self.runner._fail(e)
            return False
        if reply.get("active") is False:
            self.abandoned = True
            return True
        return bool(reply.get("cancel"))

    async def on_poll(self, query_id: str | None) -> bool:
        # 새 쿼리 ID 를 받으면 바로 알린다 — 화면에서 Trino UI 로 따라갈 수 있게
        return await self.report(force=self.add_query(query_id))
