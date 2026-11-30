# SPDX-License-Identifier: Apache-2.0
"""테이블 매핑 결과 JSON 출력."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from python_source_analyzer.models import TableMapping


def write_json(
    mappings: list[TableMapping],
    output_path: str | Path | None = None,
    indent: int = 2,
) -> str:
    """테이블 매핑을 JSON 문자열로 만든다. ``output_path`` 가 있으면 파일에도 쓰고, 항상 문자열을 반환한다."""
    data = [asdict(m) for m in mappings]
    content = json.dumps(data, ensure_ascii=False, indent=indent)
    if output_path is not None:
        Path(output_path).write_text(content, encoding="utf-8")
    return content
