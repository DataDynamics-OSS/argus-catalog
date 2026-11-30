# SPDX-License-Identifier: Apache-2.0
"""테이블 매핑 결과 JSON 출력."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from java_source_analyzer.models import TableMapping


def write_json(
    mappings: list[TableMapping],
    output_path: str | Path | None = None,
    indent: int = 2,
) -> str:
    """테이블 매핑을 JSON 으로 만든다.

    Args:
        mappings: TableMapping 목록.
        output_path: 쓸 파일 경로. None 이면 파일에 쓰지 않는다.
        indent: JSON 들여쓰기 칸 수.

    Returns:
        JSON 문자열(파일에 쓴 경우에도 항상 반환).
    """
    data = [asdict(m) for m in mappings]
    content = json.dumps(data, ensure_ascii=False, indent=indent)

    if output_path is not None:
        Path(output_path).write_text(content, encoding="utf-8")

    return content
