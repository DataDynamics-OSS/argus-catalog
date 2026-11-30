# SPDX-License-Identifier: Apache-2.0
"""스펙 계산 결과(린트·버전 비교·태그 정의) 프로세스 안 LRU 캐시.

저장된 스펙 버전은 바뀌지 않으므로 같은 원문에 대한 계산 결과는 늘 같다. 키는 원문 내용의 해시라
(스펙 id 가 아니라) 다른 DB·지운 뒤 다시 쓰인 id 에서도 틀린 결과를 돌려주지 않는다.
값은 호출 측이 고치지 않도록 깊은 복사본을 돌려준다.
"""

from __future__ import annotations

import copy
import hashlib
import threading
from collections import OrderedDict
from typing import Any


def content_key(raw: str | None) -> str:
    """원문 내용 키(blake2b 128비트). 큰 원문이면 스레드에서 부른다."""
    return hashlib.blake2b((raw or "").encode("utf-8"), digest_size=16).hexdigest()


class LruCache:
    """크기 상한이 있는 LRU — 스레드에서도 쓸 수 있게 잠금으로 보호."""

    def __init__(self, maxsize: int) -> None:
        self.maxsize = maxsize
        self._data: OrderedDict[Any, Any] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Any) -> Any | None:
        with self._lock:
            if key not in self._data:
                return None
            self._data.move_to_end(key)
            return copy.deepcopy(self._data[key])

    def put(self, key: Any, value: Any) -> None:
        with self._lock:
            self._data[key] = copy.deepcopy(value)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        return len(self._data)


# 린트 결과: content_key(raw) → lint_spec 결과 dict
lint_cache = LruCache(256)
# 버전 비교: (content_key(from), content_key(to)) → diff_endpoints 결과 dict
diff_cache = LruCache(256)
# 태그 정의(parsed 에 tag_defs 가 없는 옛 스펙 버전): content_key(raw) → list
tag_defs_cache = LruCache(512)


def clear_all() -> None:
    """모든 캐시 비우기(테스트용)."""
    for c in (lint_cache, diff_cache, tag_defs_cache):
        c.clear()
