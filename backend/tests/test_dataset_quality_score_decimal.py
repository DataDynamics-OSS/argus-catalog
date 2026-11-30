# SPDX-License-Identifier: Apache-2.0
"""TODO-156 — 데이터셋 품질 점수는 품질 탭 · 점수 기록과 같은 소수 한 자리(33.3)로 저장 · 응답한다.

실행:
    cd backend
    PYTHONPATH=$(pwd) python -m pytest -q tests/test_dataset_quality_score_decimal.py
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import app.catalog.models as cm
from app.catalog.schemas import DatasetResponse
from app.federation.importer import _apply_extended
from app.quality import service
from tests.test_quality_scoring_fixes import (  # noqa: F401
    _imp,
    _make_sessionmaker,
    _no_alerts,
    _run,
    _seed,
)

_RULES = [{"check_type": "NOT_NULL"}, {"check_type": "UNIQUE"}, {"check_type": "ROW_COUNT"}]


def test_dataset_score_keeps_one_decimal(tmp_path, _no_alerts) -> None:  # noqa: F811
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, (r1, r2, r3) = asyncio.run(_seed(sm, _RULES))
    _run(sm, lambda s: service.import_results(s, ds_id, _imp((r1, True), (r2, False), (r3, False))))

    ds = _run(sm, lambda s: s.get(cm.Dataset, ds_id))
    assert ds.quality_score == 33.3 and isinstance(ds.quality_score, float), "정수 33 으로 잘리지 않는다"

    # 데이터셋 응답(헤더 · 메타데이터 요약)도 정수로 바꾸지 않는다
    field = DatasetResponse.model_fields["quality_score"]
    assert field.annotation == (float | None)

def test_federation_import_keeps_decimal_score() -> None:
    d = cm.Dataset()
    _apply_extended(d, {"quality_score": "33.3", "view_count": "7"})
    assert (d.quality_score, d.view_count) == (33.3, 7)
    _apply_extended(d, {"quality_score": 87})
    assert d.quality_score == 87.0


def test_ddl_changes_existing_integer_column() -> None:
    """옛 설치(INTEGER/INT)를 소수 한 자리로 바꾸는 문장이 두 DDL 에 모두 있다 — 다시 실행해도 안전한 형태."""
    cfg = Path(__file__).resolve().parents[1] / "packaging" / "config"
    pg = (cfg / "argus-catalog-postgresql.sql").read_text(encoding="utf-8")
    maria = (cfg / "argus-catalog-mariadb.sql").read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS quality_score NUMERIC(5,1);" in pg
    assert "ALTER TABLE catalog_datasets ALTER COLUMN quality_score TYPE NUMERIC(5,1);" in pg
    assert "ADD COLUMN IF NOT EXISTS quality_score DECIMAL(5,1);" in maria
    assert "ALTER TABLE catalog_datasets MODIFY COLUMN quality_score DECIMAL(5,1) NULL;" in maria
    for sql in (pg, maria):
        assert "quality_score INTEGER;" not in sql and "quality_score INT;" not in sql
