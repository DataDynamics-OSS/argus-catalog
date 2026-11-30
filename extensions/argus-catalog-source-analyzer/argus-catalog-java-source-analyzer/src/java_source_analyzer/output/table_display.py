# SPDX-License-Identifier: Apache-2.0
"""TSV 파일을 터미널에 표 형태로 출력한다(CJK 전각 문자 폭 고려)."""

from __future__ import annotations

import csv
import sys
from pathlib import Path


def display_table(tsv_path: str | Path) -> None:
    """TSV 파일을 읽어 표로 출력한다. 파일이 없으면 오류 메시지 후 ``sys.exit(1)``."""
    path = Path(tsv_path)
    if not path.is_file():
        print(f"ERROR: File not found: {tsv_path}", file=sys.stderr)
        sys.exit(1)

    with open(path, encoding="utf-8") as f:
        reader = csv.reader(f, delimiter="\t")
        rows = list(reader)

    if not rows:
        print("(empty file)")
        return

    # 컬럼별 최대 표시 폭 계산(헤더 컬럼 수 기준)
    col_widths = [0] * len(rows[0])
    for row in rows:
        for i, cell in enumerate(row):
            if i < len(col_widths):
                col_widths[i] = max(col_widths[i], _display_width(cell))

    # Print header
    _print_separator(col_widths)
    _print_row(rows[0], col_widths)
    _print_separator(col_widths)

    # Print data rows
    for row in rows[1:]:
        _print_row(row, col_widths)

    _print_separator(col_widths)
    print(f"\nTotal: {len(rows) - 1} records")


def _display_width(s: str) -> int:
    """전각(CJK) 문자를 2칸으로 세는 표시 폭."""
    width = 0
    for ch in s:
        if ord(ch) > 0x1100 and _is_wide(ch):
            width += 2
        else:
            width += 1
    return width


def _is_wide(ch: str) -> bool:
    """전각(CJK·한글·전각 기호) 문자인지."""
    cp = ord(ch)
    return (
        (0x1100 <= cp <= 0x115F)
        or (0x2E80 <= cp <= 0x9FFF)
        or (0xAC00 <= cp <= 0xD7A3)
        or (0xF900 <= cp <= 0xFAFF)
        or (0xFE10 <= cp <= 0xFE6F)
        or (0xFF01 <= cp <= 0xFF60)
        or (0xFFE0 <= cp <= 0xFFE6)
        or (0x20000 <= cp <= 0x2FA1F)
    )


def _pad(s: str, width: int) -> str:
    """표시 폭 기준으로 오른쪽을 공백으로 채운다."""
    diff = width - _display_width(s)
    return s + " " * max(0, diff)


def _print_separator(col_widths: list[int]) -> None:
    parts = ["+" + "-" * (w + 2) for w in col_widths]
    print("".join(parts) + "+")


def _print_row(row: list[str], col_widths: list[int]) -> None:
    parts = []
    for i, cell in enumerate(row):
        w = col_widths[i] if i < len(col_widths) else 0
        parts.append("| " + _pad(cell, w) + " ")
    print("".join(parts) + "|")
