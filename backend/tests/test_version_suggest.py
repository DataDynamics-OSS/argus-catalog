# SPDX-License-Identifier: Apache-2.0
"""데이터 버전 올림 제안 (TODO-096 남은 일 5) — 자기완결형, in-memory SQLite.

- 주요 변경 = 컬럼 삭제 · 타입(field_type) 변경 · 기본키 변경. 추가 · Null 허용 · native_type 길이만 바뀐 것은 아님.
- 기준은 가장 최근 버전 이력이 생긴 때 — 그 뒤 스냅샷만 본다. 버전이나 이력이 없으면 제안하지 않음.
- 다음 버전 라벨 · 버전 노트 초안, API ``GET /catalog/datasets/{id}/version-suggestion``.

실행:
    cd backend
    pytest tests/test_version_suggest.py
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
from app.catalog import version_suggest as vs
from tests.test_ai_ready_check import V1, env  # noqa: F401 — env 는 픽스처


def test_bump_version():
    assert vs.bump_version("1.2.3") == "2.0.0"
    assert vs.bump_version("v3") == "v4"
    assert vs.bump_version("V1.4") == "V2.0"
    assert vs.bump_version("2025.01.v1") == "2025.01.v2"
    assert vs.bump_version("2025.09") == "2025.10"       # 연도로 시작하면 끝 번호만
    assert vs.bump_version("r007") == "r008"             # 자릿수 유지
    assert vs.bump_version("최신판") is None
    assert vs.bump_version(None) is None and vs.bump_version("  ") is None


def test_significant_changes():
    changes = [
        {"type": "ADD", "field": "memo", "before": None, "after": {"field_type": "STRING", "is_primary_key": "false"}},
        {"type": "ADD", "field": "new_id", "before": None, "after": {"is_primary_key": "true"}},
        {"type": "DROP", "field": "old", "before": {"field_type": "INT"}, "after": None},
        {"type": "MODIFY", "field": "amt", "before": {"field_type": "INT"}, "after": {"field_type": "BIGINT"}},
        {"type": "MODIFY", "field": "name", "before": {"native_type": "varchar(50)"},
         "after": {"native_type": "varchar(100)"}},                                     # 길이만 — 주요 아님
        {"type": "MODIFY", "field": "nm", "before": {"nullable": "false"}, "after": {"nullable": "true"}},
        {"type": "MODIFY", "field": "id", "before": {"is_primary_key": "true"}, "after": {"is_primary_key": "false"}},
        "garbage",
    ]
    got = [(c["kind"], c["field"]) for c in vs.significant_changes(changes)]
    assert got == [("PK", "new_id"), ("DROP", "old"), ("TYPE", "amt"), ("PK", "id")]
    notes = vs.draft_notes(vs.significant_changes(changes))
    assert notes == "스키마 주요 변경 — 컬럼 삭제: old · 타입 변경: amt(INT→BIGINT) · 기본키 변경: new_id, id"
    assert vs.draft_notes([]) == ""


async def _session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        for t in ("catalog_datasources", "catalog_datasets", "catalog_schema_snapshots", "catalog_dataset_version"):
            await conn.run_sync(lambda sc, t=t: cm.Base.metadata.tables[t].create(sc, checkfirst=True))
    return async_sessionmaker(engine, expire_on_commit=False)


def _snap(ds_id: int, at: datetime, changes: list) -> cm.SchemaSnapshot:
    return cm.SchemaSnapshot(dataset_id=ds_id, synced_at=at, schema_json="[]", field_count=0,
                             change_summary="", changes_json=json.dumps(changes))


def test_version_suggestion_flow():
    async def run():
        session_factory = await _session()
        t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        drop = [{"type": "DROP", "field": "old", "before": {"field_type": "INT"}, "after": None}]
        add = [{"type": "ADD", "field": "memo", "before": None, "after": {"field_type": "STRING"}}]
        async with session_factory() as db:
            src = cm.Datasource(datasource_id="d1", name="ds", type="mysql", origin="PROD")
            db.add(src)
            await db.flush()
            d = cm.Dataset(urn="urn:argus:dataset:d1:a", name="a", datasource_id=src.id, origin="PROD", status="active")
            db.add(d)
            await db.flush()
            ds_id = d.id
            # 버전 전의 삭제(기준 이전) · 버전 뒤의 추가(주요 아님)
            db.add_all([_snap(ds_id, t0 - timedelta(days=1), drop), _snap(ds_id, t0 + timedelta(days=1), add)])
            await db.commit()

            assert await vs.version_suggestion(db, 99999) is None
            out = await vs.version_suggestion(db, ds_id)
            assert out["suggest"] is False and out["current_version"] is None    # 버전 없음 → 제안 없음

            d.data_version = "1.0"
            await db.commit()
            out = await vs.version_suggestion(db, ds_id)
            assert out["suggest"] is False and out["since"] is None              # 이력 없음 → 기준 모름

            db.add(cm.DatasetVersion(dataset_id=ds_id, version="1.0", created_at=t0))
            await db.commit()
            out = await vs.version_suggestion(db, ds_id)
            assert out["suggest"] is False                                       # 기준 뒤에는 추가만

            db.add(_snap(ds_id, t0 + timedelta(days=2), drop))
            await db.commit()
            out = await vs.version_suggestion(db, ds_id)
            assert out["suggest"] is True
            assert [(c["kind"], c["field"]) for c in out["changes"]] == [("DROP", "old")]
            assert out["suggested_version"] == "2.0"
            assert out["suggested_notes"] == "스키마 주요 변경 — 컬럼 삭제: old"
            assert out["criteria"] == vs.CRITERIA

            # 담당자가 버전을 올리면(새 이력 줄) 제안이 사라짐
            d.data_version = "2.0"
            db.add(cm.DatasetVersion(dataset_id=ds_id, version="2.0", created_at=t0 + timedelta(days=3)))
            await db.commit()
            assert (await vs.version_suggestion(db, ds_id))["suggest"] is False
    asyncio.run(run())


def test_version_suggestion_api(env):  # noqa: F811 — 픽스처 인자
    c, _who, ids, _run = env
    r = c.get(f"{V1}/catalog/datasets/{ids['bare']}/version-suggestion")
    assert r.status_code == 200 and r.json()["suggest"] is False
    assert c.get(f"{V1}/catalog/datasets/99999/version-suggestion").status_code == 404
