# SPDX-License-Identifier: Apache-2.0
"""리포트(PDF · 엑셀)의 규칙 유형 · 심각도 한글 라벨이 화면과 같은지 (TODO-158, DEF-155).

``app.quality.reports`` 의 ``CHECK_TYPE_LABEL`` · ``SEVERITY_LABEL`` 은 화면
``features/quality/check-types.ts`` · ``lib/severity.ts`` 에서 손으로 옮긴 것이다. 규칙 유형을 더하거나
이름을 바꿀 때 한쪽만 고치면 이 테스트가 실패한다. 프런트엔드 소스가 없는 배포 사본에서는 건너뛴다.

실행:
    cd backend
    PYTHONPATH=$(pwd) python -m pytest tests/test_quality_labels_match_ui.py
"""

from __future__ import annotations

import pathlib
import re

import pytest

from app.quality import reports
from app.quality.schemas import SUPPORTED_CHECK_TYPES, SUPPORTED_SEVERITIES

WEB = pathlib.Path(__file__).resolve().parents[2] / "frontend/apps/web"


def _ts_record(path: pathlib.Path, name: str) -> dict[str, str]:
    """``export const NAME: Record<string, string> = { KEY: "값", ... }`` 를 읽는다."""
    if not path.exists():
        pytest.skip(f"프런트엔드 소스 없음: {path}")
    text = path.read_text(encoding="utf-8")
    m = re.search(r"export const " + name + r"\b[^=]*=\s*\{(.*?)\n\}", text, re.S)
    assert m, f"{path.name} 에서 {name} 을 찾지 못했습니다"
    pairs = re.findall(r'^\s*([A-Z_]+):\s*"([^"]*)",?\s*$', m.group(1), re.M)
    assert pairs, f"{path.name} 의 {name} 이 비었습니다"
    return dict(pairs)


def test_check_type_labels_match_ui() -> None:
    ui = _ts_record(WEB / "features/quality/check-types.ts", "CHECK_TYPE_LABEL")
    assert reports.CHECK_TYPE_LABEL == ui


def test_severity_labels_match_ui() -> None:
    ui = _ts_record(WEB / "lib/severity.ts", "SEVERITY_LABEL")
    assert reports.SEVERITY_LABEL == ui


def test_every_supported_check_type_has_label() -> None:
    """만들 수 있는 규칙 유형은 모두 라벨이 있다 — 없으면 리포트에 코드(NOT_NULL …)가 그대로 나온다."""
    assert set(SUPPORTED_CHECK_TYPES) <= set(reports.CHECK_TYPE_LABEL)
    assert set(SUPPORTED_SEVERITIES) <= set(reports.SEVERITY_LABEL)
