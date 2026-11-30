# SPDX-License-Identifier: Apache-2.0
"""프로세스 안 토큰 버킷 속도 제한.

에이전트 텔레메트리 수집처럼 외부 런타임이 대량으로 보내는 요청이 정책 받기(통제 기능)를 굶기지 않도록 호출자별로
초당 허용 건수를 둔다. 값은 프로세스마다 따로 센다 — 여러 프로세스·인스턴스면 실제 한도는 그 수만큼 곱해진다.
"""

from __future__ import annotations

import time
from collections import OrderedDict

from fastapi import HTTPException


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
