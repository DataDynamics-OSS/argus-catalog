# SPDX-License-Identifier: Apache-2.0
"""테이블 매핑 결과 TSV 출력(헤더는 한글 컬럼명)."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from java_source_analyzer.models import TableMapping

HEADERS = [
    "프로젝트명",
    "소스파일",
    "패키지명",
    "클래스/함수",
    "Java Version",
    "Java EE Version",
    "프레임워크",
    "테이블명",
    "사용방식",
]


def write_tsv(
    mappings: list[TableMapping],
    output_path: str | Path | None = None,
) -> str:
    """테이블 매핑을 TSV 로 만든다.

    Args:
        mappings: TableMapping 목록.
        output_path: 쓸 파일 경로. None 이면 파일에 쓰지 않는다.

    Returns:
        TSV 문자열(파일에 쓴 경우에도 항상 반환).
    """
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter="\t", lineterminator="\n")
    writer.writerow(HEADERS)

    for m in mappings:
        writer.writerow([
            m.project_name,
            m.source_file,
            m.package_name,
            m.class_or_method,
            m.java_version,
            m.java_ee_version,
            m.framework,
            m.table_name,
            m.access_type,
        ])

    content = buf.getvalue()

    if output_path is not None:
        Path(output_path).write_text(content, encoding="utf-8")

    return content
