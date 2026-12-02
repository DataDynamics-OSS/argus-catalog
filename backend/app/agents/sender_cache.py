"""텔레메트리 수집 권한 확인용 에이전트 캐시(TODO-AGT-005).

호출 기록 · 훅 이벤트 수집은 요청마다 "이 이름의 에이전트가 있는지, 보낸 쪽이 등록자 · 소유자인지"를 확인한다. 예전에는
요청마다 에이전트 행 전체를 읽고 저장 함수가 id 를 한 번 더 읽었다 — 수집 요청당 API CPU 의 1할이 넘었다
(design/perf-improvement-phase1.md). 여기서는 권한 확인에 필요한 세 값(id · 등록자 · 소유자 이메일)만 읽어 프로세스
메모리에 잠깐 둔다.

- 수명: 설정 ``agents.telemetry_sender_cache_seconds``(기본 5초, 0 이하면 캐시하지 않음).
- 같은 프로세스에서 에이전트가 바뀌면(등록 · 수정 · 삭제 — ``policy_cache`` 가 정책 세대를 올리는 커밋) 바로 비운다.
  다른 프로세스는 수명만큼 늦게 본다 — 소유자를 바꾸거나 에이전트를 지운 직후 최대 수명 동안 예전 권한으로 수집될 수 있다
  (계정 · 역할 캐시의 5초와 같은 성격).
- 없는 이름은 기억하지 않는다(미등록 에이전트 발견 기록은 매번 남긴다).
"""

from __future__ import annotations

import logging
from typing import NamedTuple

from cachetools import TTLCache

from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_ENTRIES = 20000


class Sender(NamedTuple):
    agent_id: int
    created_by: str | None
    owner_email: str | None


_cache: TTLCache | None = None
_ttl: float | None = None


def _store() -> TTLCache | None:
    """현재 설정의 캐시. 수명이 0 이하면 None. 설정이 바뀌면(테스트 · 재설정) 새로 만든다."""
    global _cache, _ttl
    ttl = float(settings.agent_telemetry_sender_cache_seconds)
    if ttl <= 0:
        _cache, _ttl = None, ttl
        return None
    if _cache is None or _ttl != ttl:
        _cache, _ttl = TTLCache(maxsize=MAX_ENTRIES, ttl=ttl), ttl
    return _cache


def get(name: str) -> Sender | None:
    store = _store()
    return store.get(name) if store is not None else None


def put(name: str, sender: Sender) -> None:
    store = _store()
    if store is not None:
        store[name] = sender


def clear() -> None:
    """캐시를 비운다 — 이 프로세스에서 에이전트가 바뀐 커밋 뒤, 그리고 테스트에서."""
    if _cache is not None:
        _cache.clear()
