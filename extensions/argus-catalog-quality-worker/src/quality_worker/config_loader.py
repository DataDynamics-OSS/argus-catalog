# SPDX-License-Identifier: Apache-2.0
"""properties 변수 치환을 지원하는 설정 로더.

``config.properties``(Java 스타일 key=value)와 ``config.yml`` 을 읽고, YAML 값 안의
``${variable}`` / ``${variable:default}`` 자리표시자를 properties 값으로 치환한다.
"""

import logging
import re
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

# ``${name}`` 또는 ``${name:default}`` — group(1)=변수명, group(2)=기본값(없으면 None).
_VAR_PATTERN = re.compile(r"\$\{([^}:]+)(?::([^}]*))?\}")

DEFAULT_CONFIG_DIR = Path("/etc/argus-catalog-quality-worker")


def load_properties(path: Path) -> dict[str, str]:
    """Java 스타일 .properties 파일을 dict 로 읽는다(파일이 없으면 빈 dict).

    ``#``/``!`` 주석 행은 건너뛰고, 각 행은 ``=`` 를 우선 구분자로, 없으면 ``:`` 로 나눈다.
    """
    props: dict[str, str] = {}

    if not path.is_file():
        logger.debug("Properties file not found: %s", path)
        return props

    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("!"):
                continue

            for sep in ("=", ":"):
                idx = line.find(sep)
                if idx >= 0:
                    key = line[:idx].strip()
                    value = line[idx + 1 :].strip()
                    props[key] = value
                    break

    logger.debug("properties 로드: path=%s keys=%d", path, len(props))
    return props


def _resolve_value(value: str, props: dict[str, str]) -> str:
    """``${variable}`` / ``${variable:default}`` 자리표시자를 치환한다.

    properties 에 없고 기본값도 없으면 경고 후 원문 그대로 남긴다.
    """

    def replacer(match: re.Match) -> str:
        var_name = match.group(1)
        default_value = match.group(2)

        if var_name in props:
            return props[var_name]

        if default_value is not None:
            return default_value

        logger.warning("Unresolved variable: ${%s}", var_name)
        return match.group(0)

    return _VAR_PATTERN.sub(replacer, value)


def _resolve_dict(data: dict[str, Any], props: dict[str, str]) -> dict[str, Any]:
    """dict 를 재귀 순회하며 문자열 값(리스트 안의 문자열 포함)의 자리표시자를 치환한다."""
    resolved = {}
    for key, value in data.items():
        if isinstance(value, str):
            resolved[key] = _resolve_value(value, props)
        elif isinstance(value, dict):
            resolved[key] = _resolve_dict(value, props)
        elif isinstance(value, list):
            resolved[key] = [
                _resolve_value(item, props) if isinstance(item, str) else item for item in value
            ]
        else:
            resolved[key] = value
    return resolved


def load_yaml(path: Path) -> dict[str, Any]:
    """YAML 파일을 dict 로 읽는다. 파일이 없거나 최상위가 dict 가 아니면 빈 dict."""
    if not path.is_file():
        logger.debug("YAML config file not found: %s", path)
        return {}

    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)

    return data if isinstance(data, dict) else {}


def load_config(
    config_dir: Path | None = None,
    yaml_file: str = "config.yml",
    properties_file: str = "config.properties",
    yaml_path: Path | str | None = None,
    properties_path: Path | str | None = None,
) -> dict[str, Any]:
    """YAML 설정을 읽어 properties 변수로 치환한 dict 를 반환한다.

    ``yaml_path``/``properties_path`` 가 주어지면 그 경로를, 아니면 ``config_dir``
    (기본 ``/etc/argus-catalog-quality-worker``) 아래의 파일명을 쓴다. YAML 이 비어 있으면 빈 dict.
    """
    base_dir = config_dir or DEFAULT_CONFIG_DIR

    props_file = Path(properties_path) if properties_path else base_dir / properties_file
    yaml_config_file = Path(yaml_path) if yaml_path else base_dir / yaml_file

    props = load_properties(props_file)
    raw_config = load_yaml(yaml_config_file)

    if not raw_config:
        # 기본 경로에 파일이 없는 것은 흔한 경우(import 시점 로드 — 로깅 설정 전)라 DEBUG 로만 남기고,
        # 명시한 경로이거나 파일은 있는데 비어 있으면 WARNING
        if yaml_path or yaml_config_file.exists():
            logger.warning("설정 YAML 이 없거나 비어 있어 기본 설정을 사용합니다: path=%s", yaml_config_file)
        else:
            logger.debug("기본 경로에 설정 YAML 이 없어 기본 설정을 사용합니다: path=%s", yaml_config_file)
        return {}

    logger.info("설정 로드 완료: yaml=%s properties=%s(keys=%d)",
                yaml_config_file, props_file, len(props))
    return _resolve_dict(raw_config, props)
