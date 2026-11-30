# SPDX-License-Identifier: Apache-2.0
"""복합 타입(array/map/struct/row 등) 문자열 파싱 공용 유틸.

여러 어댑터(hive/trino/starrocks)가 중첩 타입 문자열을 top-level 구분자로 분리할 때
공통으로 사용한다. 각괄호(``<>``)와 소괄호(``()``)를 **모두** 깊이로 카운트하므로
``struct<a:decimal(10,2),b:int>`` 처럼 파라미터 타입이 섞여도 올바르게 분리한다.

(과거 hive 어댑터는 소괄호를 세지 않아 ``decimal(10,2)`` 내부 콤마에서 잘못 분리되는
잠재 버그가 있었고, 이 공용 구현으로 함께 교정된다.)
"""
from __future__ import annotations

_OPEN = ("(", "<")
_CLOSE = (")", ">")


def split_top_level(s: str, sep: str) -> tuple[str, str]:
    """첫 top-level 구분자에서 1회 분리한다. 구분자가 없으면 ``(s.strip(), "")``."""
    depth = 0
    for i, ch in enumerate(s):
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth -= 1
        elif ch == sep and depth == 0:
            return s[:i].strip(), s[i + 1:].strip()
    return s.strip(), ""


def split_top_level_all(s: str, sep: str) -> list[str]:
    """모든 top-level 구분자에서 분리한다."""
    parts: list[str] = []
    depth = 0
    start = 0
    for i, ch in enumerate(s):
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append(s[start:i].strip())
            start = i + 1
    parts.append(s[start:].strip())
    return parts
