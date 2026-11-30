# SPDX-License-Identifier: Apache-2.0
"""Spring Boot 기본 물리 명명 전략(CamelCaseToUnderscoresNamingStrategy) 적용.

Spring Boot 는 Hibernate 의 물리 명명 전략 기본값을 ``CamelCaseToUnderscoresNamingStrategy``
(2.6 이전 ``SpringPhysicalNamingStrategy``, 동작 동일)로 바꾼다. 그래서 ``@Table`` 이 없는 엔티티
``UserGroup`` 의 실제 테이블은 ``user_group`` 이고, 명시 이름 ``@Table(name = "UserGroup")`` 도
``user_group`` 이 된다(이미 소문자/스네이크 이름은 그대로). 순수 JPA/Hibernate(비 Spring Boot)의
기본값은 이름을 그대로 쓰는 ``PhysicalNamingStrategyStandardImpl`` 이다.

``spring.jpa.hibernate.naming.physical-strategy``(또는 ``spring.jpa.properties.hibernate.
physical_naming_strategy``)로 다른 전략을 지정했으면 그 전략을 따른다 — 표준 구현이면 그대로,
알 수 없는 사용자 정의 전략이면 추측하지 않고 그대로 둔다.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

# 물리 명명 전략 설정 키(relaxed binding: physical-strategy / physical_strategy / physicalStrategy)
_STRATEGY_KEYS = re.compile(
    r"^spring\.jpa\.(?:hibernate\.naming\.physical[-_]?strategy|"
    r"properties\.hibernate\.physical_naming_strategy)$",
    re.IGNORECASE,
)
_SNAKE_STRATEGIES = ("CamelCaseToUnderscoresNamingStrategy", "SpringPhysicalNamingStrategy")
_IDENTITY_STRATEGIES = ("PhysicalNamingStrategyStandardImpl",)


def spring_physical_name(name: str) -> str:
    """식별자 하나(``catalog.schema.table`` 이면 점 구분 각 부분)에 Spring 의 기본 전략을 적용한다.

    Spring 구현과 같이 (소문자|숫자) 다음 대문자 다음 (소문자|숫자) 자리에 ``_`` 를 넣고 소문자로
    바꾼다: ``UserGroup`` → ``user_group``, ``HTMLParser`` → ``htmlparser``, ``user_group`` → 그대로.
    따옴표로 감싼(quoted) 식별자는 대소문자를 보존한다.
    """
    return ".".join(_apply(part) for part in name.split("."))


def _apply(part: str) -> str:
    """식별자 한 부분에 snake_case 변환 적용. 인용 식별자·동적 자리표시자는 그대로 둔다."""
    if not part:
        return part
    if part[0] in "\"`[" or "__dynamic_sql__" in part:
        return part
    b = list(part)
    i = 1
    while i < len(b) - 1:
        before, cur, after = b[i - 1], b[i], b[i + 1]
        if ((before.islower() or before.isdigit()) and cur.isupper()
                and (after.islower() or after.isdigit())):
            b.insert(i, "_")
            i += 1
        i += 1
    return "".join(b).lower()


def _flatten_yaml(text: str) -> dict[str, str]:
    """application.yml 의 단순 키/값을 점 구분 키로 평탄화한다(목록·멀티라인 값은 무시).

    프로필 문서 구분(``---``)은 무시하고 모든 문서의 키를 모은다.
    """
    out: dict[str, str] = {}
    stack: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.strip() == "---":
            stack = []
            continue
        m = re.match(r"^(\s*)([\w.\-\"']+)\s*:\s*(.*)$", line)
        if not m:
            continue
        indent, key, val = len(m.group(1)), m.group(2).strip("\"'"), m.group(3).strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        full = ".".join([k for _, k in stack] + [key])
        if val:
            out[full] = val.strip("\"'")
        else:
            stack.append((indent, key))
    return out


def _read_props(path: Path) -> dict[str, str]:
    """``.properties``(key=value / key: value) 또는 ``.yml``/``.yaml`` 을 평탄한 dict 로 읽는다. 읽기 실패 시 빈 dict."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        logger.warning("설정 파일 읽기 실패, 건너뜀: path=%s error=%s", path, e)
        return {}
    if path.suffix in (".yml", ".yaml"):
        return _flatten_yaml(text)
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in "#!":
            continue
        m = re.match(r"([^=:\s]+)\s*[=:]\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def find_physical_strategy(config_files: list[Path]) -> str | None:
    """application*.properties / application*.yml 에 지정된 물리 명명 전략 클래스(없으면 None).

    여러 파일(프로필)에 서로 다른 값이 있으면 표준(그대로) 쪽이 아닌 값을 단정하지 않도록
    snake 계열이 아닌 값을 우선 반환한다.
    """
    found: list[str] = []
    for f in config_files:
        for key, val in _read_props(f).items():
            if _STRATEGY_KEYS.match(key) and val:
                found.append(val)
    if not found:
        return None
    logger.debug("물리 명명 전략 설정 발견: values=%s", found)
    non_snake = [v for v in found if not any(s in v for s in _SNAKE_STRATEGIES)]
    return non_snake[0] if non_snake else found[0]


def uses_snake_case(is_spring_boot: bool, strategy: str | None) -> bool:
    """테이블 이름을 Spring 기본 전략(snake_case)으로 바꿔 보고할지.

    - 지정된 전략이 snake 계열이면 True(Spring Boot 여부와 무관 — 명시 설정).
    - 표준 구현(PhysicalNamingStrategyStandardImpl)이거나 알 수 없는 사용자 정의 전략이면 False.
    - 지정이 없으면 Spring Boot 프로젝트일 때만 True(Boot 의 기본값).
    """
    if strategy:
        if any(s in strategy for s in _SNAKE_STRATEGIES):
            return True
        if not any(s in strategy for s in _IDENTITY_STRATEGIES):
            logger.info("사용자 정의 물리 명명 전략(%s) — 테이블 이름을 변환하지 않습니다", strategy)
        return False
    return is_spring_boot
