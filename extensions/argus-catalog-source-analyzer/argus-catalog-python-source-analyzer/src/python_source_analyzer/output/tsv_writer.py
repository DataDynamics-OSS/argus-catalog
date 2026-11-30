# SPDX-License-Identifier: Apache-2.0
"""테이블 매핑 결과 TSV 출력(헤더는 한글 컬럼명)."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from python_source_analyzer.models import TableMapping

HEADERS = [
    "프로젝트명",
    "소스파일",
    "모듈경로",
    "클래스/함수",
    "Python Version",
    "프레임워크",
    "테이블명",
    "사용방식",
]


def write_tsv(
    mappings: list[TableMapping],
    output_path: str | Path | None = None,
) -> str:
    """테이블 매핑을 TSV 문자열로 만든다. ``output_path`` 가 있으면 파일에도 쓰고, 항상 문자열을 반환한다."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter="\t", lineterminator="\n")
    writer.writerow(HEADERS)
    for m in mappings:
        writer.writerow([
            m.project_name, m.source_file, m.module_path,
            m.class_or_function, m.python_version, m.framework,
            m.table_name, m.access_type,
        ])
    content = buf.getvalue()
    if output_path is not None:
        Path(output_path).write_text(content, encoding="utf-8")
    return content
