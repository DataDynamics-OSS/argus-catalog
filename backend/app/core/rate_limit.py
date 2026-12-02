# SPDX-License-Identifier: Apache-2.0
"""프로세스 안 토큰 버킷 속도 제한.

에이전트 텔레메트리 수집처럼 외부 런타임이 대량으로 보내는 요청이 정책 받기(통제 기능)를 굶기지 않도록 호출자별로
초당 허용 건수를 둔다. 값은 프로세스마다 따로 센다 — 여러 프로세스·인스턴스면 실제 한도는 그 수만큼 곱해진다.

속도 제한(``check_telemetry_rate``, 기본 끔)과 별개로, 수집이 동시에 처리하는 요청 수 상한(``telemetry_slot``, 기본 켬)이
있다 — 아래 "텔레메트리 수집 동시 처리 상한" 참고.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import OrderedDict, deque

from fastapi import HTTPException, Request


class TokenBucketLimiter:
    """키별 토큰 버킷. ``rate`` 가 0 이하이면 제한하지 않는다. 키는 최근 ``max_keys`` 개만 기억한다."""

    def __init__(self, rate: float, burst: int, max_keys: int = 10000) -> None:
        self.rate = float(rate)
        self.burst = float(burst if burst > 0 else max(1.0, self.rate * 2))
        self.max_keys = max_keys
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    @property
    def enabled(self) -> bool:
        return self.rate > 0

    def try_acquire(self, key: str, cost: float = 1.0) -> float:
        """허용되면 0, 아니면 다시 시도할 때까지 기다릴 초를 돌려준다."""
        if not self.enabled:
            return 0.0
        now = time.monotonic()
        tokens, last = self._buckets.pop(key, (self.burst, now))
        tokens = min(self.burst, tokens + (now - last) * self.rate)
        # 한 요청의 비용이 버킷보다 크면(큰 묶음) 가득 찬 버킷이면 통과시키고 음수로 빚을 진다
        if tokens >= cost or tokens >= self.burst:
            tokens -= cost
            wait = 0.0
        else:
            wait = (min(cost, self.burst) - tokens) / self.rate
        self._buckets[key] = (tokens, now)
        while len(self._buckets) > self.max_keys:
            self._buckets.popitem(last=False)
        return wait


_telemetry: TokenBucketLimiter | None = None


def telemetry_limiter() -> TokenBucketLimiter:
    """에이전트 텔레메트리 수집용 제한기(설정 ``agents.telemetry_rate_limit``)."""
    global _telemetry
    if _telemetry is None:
        from app.core.config import settings

        _telemetry = TokenBucketLimiter(settings.agent_telemetry_rate_per_second, settings.agent_telemetry_rate_burst)
    return _telemetry


def check_telemetry_rate(key: str, cost: float = 1.0) -> None:
    """한도를 넘으면 429(Retry-After) 를 던진다."""
    wait = telemetry_limiter().try_acquire(key, cost)
    if wait > 0:
        raise HTTPException(
            status_code=429,
            detail="텔레메트리 수집 한도를 넘었습니다. 잠시 뒤 다시 보내거나 묶음 수집(invocations/batch)을 쓰세요.",
            headers={"Retry-After": str(max(1, int(wait + 0.999)))},
        )


# ---------------------------------------------------------------------------
# 텔레메트리 수집 동시 처리 상한 (DEF-AGT-006)
# ---------------------------------------------------------------------------
# 수집 요청이 몰리면 요청마다 DB 연결을 하나씩 잡아 연결 풀이 바닥나고, 풀을 기다리던 요청은 수집이든 정책 받기든
# 가리지 않고 실패했다. 수집이 동시에 쓰는 자리를 풀보다 작게 묶어 두면 남는 연결로 정책 받기(통제 기능)가 계속 돈다.
# 자리가 없으면 잠깐 기다리고, 그래도 없으면 503 + Retry-After 로 돌려보낸다 — 런타임은 모아 두었다가 다시 보낸다.


class ConcurrencyGate:
    """동시에 ``limit`` 건까지만 통과시키는 문. 빈 자리를 ``timeout`` 초까지 기다린다."""

    def __init__(self, limit: int, timeout: float) -> None:
        self.limit = max(1, int(limit))
        self.timeout = max(0.0, float(timeout))
        self._active = 0
        self._waiters: deque[asyncio.Future] = deque()

    @property
    def active(self) -> int:
        return self._active

    @property
    def waiting(self) -> int:
        return len(self._waiters)

    async def acquire(self) -> bool:
        """자리를 얻으면 True. ``timeout`` 안에 얻지 못하면 False."""
        if self._active < self.limit:
            self._active += 1
            return True
        if self.timeout <= 0:
            return False
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiters.append(fut)
        try:
            await asyncio.wait_for(fut, self.timeout)
            return True
        except asyncio.TimeoutError:
            # 시간 초과와 동시에 자리를 넘겨받았으면 그 자리를 쓴다(버리면 자리 하나가 샌다)
            return fut.done() and not fut.cancelled()
        except asyncio.CancelledError:
            # 자리를 넘겨받은 직후 취소됐으면 그 자리를 다음 대기자에게 돌려준다
            if fut.done() and not fut.cancelled():
                self.release()
            raise
        finally:
            if not fut.done() or fut.cancelled():
                try:
                    self._waiters.remove(fut)
                except ValueError:
                    pass

    def release(self) -> None:
        """자리를 돌려준다 — 기다리는 요청이 있으면 그쪽에 바로 넘긴다(먼저 온 순서)."""
        while self._waiters:
            fut = self._waiters.popleft()
            if not fut.done():
                fut.set_result(None)
                return
        self._active = max(0, self._active - 1)


_gate: ConcurrencyGate | None = None
_gate_ready = False


def telemetry_gate() -> ConcurrencyGate | None:
    """텔레메트리 수집용 문(설정 ``agents.telemetry_admission``). 꺼져 있으면 None."""
    global _gate, _gate_ready
    if not _gate_ready:
        from app.core.config import settings

        limit = settings.agent_telemetry_max_concurrent
        if limit == 0:
            limit = max(1, (settings.db_pool_size + settings.db_pool_max_overflow) * 3 // 4)
        _gate = ConcurrencyGate(limit, settings.agent_telemetry_queue_timeout) if limit > 0 else None
        _gate_ready = True
    return _gate


def reset_telemetry_gate() -> None:
    """설정을 바꾼 뒤 문을 다시 만들게 한다(테스트용)."""
    global _gate, _gate_ready
    _gate, _gate_ready = None, False


# 수집 경로 — ``POST /api/v1/ai-agents/{name}/hook-events`` · ``/invocations`` · ``/invocations/batch``
_INGEST_PREFIX = "/api/v1/ai-agents/"
_INGEST_TAILS = frozenset({"hook-events", "invocations", "invocations/batch"})
# 미들웨어가 자리를 이미 쥐었다는 표시(ASGI scope). 있으면 라우트 의존성 ``telemetry_slot`` 은 다시 잡지 않는다.
SLOT_SCOPE_KEY = "argus.telemetry_slot"
_REJECT_DETAIL = "텔레메트리 수집이 밀려 있습니다. 잠시 뒤 다시 보내거나 묶음 수집(invocations/batch)을 쓰세요."
_REJECT_BODY = json.dumps({"detail": _REJECT_DETAIL}, ensure_ascii=False).encode()
_REJECT_HEADERS = [
    (b"content-type", b"application/json"),
    (b"content-length", str(len(_REJECT_BODY)).encode()),
    (b"retry-after", b"1"),
]


def is_telemetry_ingest(method: str, path: str) -> bool:
    """동시 처리 상한을 거치는 수집 요청인지."""
    if method != "POST" or not path.startswith(_INGEST_PREFIX):
        return False
    name, _, tail = path[len(_INGEST_PREFIX):].partition("/")
    return bool(name) and tail in _INGEST_TAILS


class TelemetryAdmissionMiddleware:
    """수집 요청의 동시 처리 상한을 요청 처리 맨 앞에서 적용한다(순수 ASGI, TODO-AGT-005 · TODO-AGT-004).

    상한이 라우트 의존성에만 있을 때는 거절할 요청도 경로 찾기 · 로그인 게이트 · 인증 · DB 세션 생성을 다 거친 뒤에야
    503 을 받았다 — 부하가 용량을 크게 넘으면 거절에 CPU 를 써서 저장량이 줄었다(design/perf-improvement-phase1.md).
    여기서는 메서드와 경로만 보고 자리를 잡는다. 자리를 얻지 못하면 바로 503 + ``Retry-After: 1``.

    **인증보다 앞이다** — 수집이 밀려 있을 때는 인증되지 않은 수집 요청도 401 이 아니라 503 을 받는다(본문은 고정 문구).
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or not is_telemetry_ingest(scope["method"], scope["path"]):
            await self.app(scope, receive, send)
            return
        gate = telemetry_gate()
        if gate is None:
            await self.app(scope, receive, send)
            return
        if not await gate.acquire():
            await send({"type": "http.response.start", "status": 503, "headers": _REJECT_HEADERS})
            await send({"type": "http.response.body", "body": _REJECT_BODY})
            return
        scope[SLOT_SCOPE_KEY] = True
        try:
            await self.app(scope, receive, send)
        finally:
            gate.release()


async def telemetry_slot(request: Request):
    """FastAPI 의존성 — 텔레메트리 수집 요청 한 건이 처리되는 동안 자리 하나를 쥔다. 자리가 없으면 503.

    ``TelemetryAdmissionMiddleware`` 가 이미 자리를 쥔 요청이면 아무것도 하지 않는다. 미들웨어 없이 라우터만 쓰는
    앱(테스트 · 임베드)에서는 여기서 상한을 건다.
    """
    if request.scope.get(SLOT_SCOPE_KEY):
        yield
        return
    gate = telemetry_gate()
    if gate is None:
        yield
        return
    if not await gate.acquire():
        raise HTTPException(status_code=503, detail=_REJECT_DETAIL, headers={"Retry-After": "1"})
    try:
        yield
    finally:
        gate.release()
