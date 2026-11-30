# SPDX-License-Identifier: Apache-2.0
# ruff: noqa: F811 — env 는 test_ai_ready_check 의 픽스처
"""최종 적재 시각 자동 기록(TODO-155).

- 적재 보고 API ``POST /catalog/datasets/{id}/ingested`` — 기본 지금, 앞으로만, 행 수, 미래 시각 거부, 소유자 · 관리자만
- 프로파일 · 품질 진단이 센 행 수가 이전 값과 다르면 최종 적재 시각을 올림(처음 세는 경우는 그대로)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

import app.catalog.models as cm
from app.catalog import ingest
from app.quality import execution
from tests.test_ai_ready_check import V1, _tu, env  # noqa: F401 — env 는 픽스처


def _dataset(run, dataset_id: int) -> cm.Dataset:
    out = {}

    async def _go(db):
        out["d"] = (await db.execute(select(cm.Dataset).where(cm.Dataset.id == dataset_id))).scalars().one()
    run(_go)
    return out["d"]


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def test_ingest_report_api(env) -> None:
    c, who, ids, run = env
    url = f"{V1}/catalog/datasets/{ids['bare']}/ingested"
    t1 = datetime(2026, 11, 20, 1, 0, tzinfo=timezone.utc)
    r = c.post(url, json={"ingested_at": t1.isoformat(), "row_count": 120})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["advanced"] is True and body["row_count"] == 120
    assert _aware(_dataset(run, ids["bare"]).last_ingested_at) == t1

    # 더 이른 시각은 바꾸지 않는다(앞으로만)
    r = c.post(url, json={"ingested_at": (t1 - timedelta(days=1)).isoformat()})
    assert r.status_code == 200 and r.json()["advanced"] is False
    assert _aware(_dataset(run, ids["bare"]).last_ingested_at) == t1

    # 시각을 비우면 지금, 시간대 없는 값은 UTC
    r = c.post(url, json={})
    assert r.status_code == 200 and r.json()["advanced"] is True
    assert _aware(_dataset(run, ids["bare"]).last_ingested_at) > t1

    # 미래 시각 · 음수 행 수는 422
    future = datetime.now(timezone.utc) + timedelta(hours=2)
    assert c.post(url, json={"ingested_at": future.isoformat()}).status_code == 422
    assert c.post(url, json={"row_count": -1}).status_code == 422

    # 소유자가 아니면 403, 관리자는 통과, 없는 데이터셋은 404
    who["user"] = _tu("mallory")
    assert c.post(url, json={}).status_code == 403
    who["user"] = _tu("root", admin=True)
    assert c.post(f"{V1}/catalog/datasets/{ids['other']}/ingested", json={}).status_code == 200
    assert c.post(f"{V1}/catalog/datasets/99999/ingested", json={}).status_code == 404


def test_row_count_change_advances_last_ingested(env) -> None:
    _c, _who, ids, run = env
    ds_id = ids["bare"]

    async def _count(db, rows):
        await execution._update_row_count(db, ds_id, rows)
        await db.commit()

    run(lambda db: _count(db, 100))                      # 처음 센 행 수 — 적재 여부를 모름
    d = _dataset(run, ds_id)
    assert d.row_count == 100 and d.last_ingested_at is None
    run(lambda db: _count(db, 100))                      # 같으면 그대로
    assert _dataset(run, ds_id).last_ingested_at is None
    run(lambda db: _count(db, 130))                      # 달라지면 지금
    d = _dataset(run, ds_id)
    assert d.row_count == 130 and d.last_ingested_at is not None


def test_advance_and_report_time_helpers() -> None:
    class _D:
        last_ingested_at = None

    d = _D()
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert ingest.advance_last_ingested(d, t) and d.last_ingested_at == t
    assert not ingest.advance_last_ingested(d, t - timedelta(seconds=1))
    assert ingest.advance_last_ingested(d, datetime(2026, 1, 2))          # 시간대 없으면 UTC
    now = datetime(2026, 1, 3, tzinfo=timezone.utc)
    assert ingest.check_report_time(None, now) == now
    assert ingest.check_report_time(now + timedelta(minutes=4), now)
    try:
        ingest.check_report_time(now + timedelta(minutes=6), now)
        raise AssertionError("미래 시각은 거부")
    except ValueError:
        pass
