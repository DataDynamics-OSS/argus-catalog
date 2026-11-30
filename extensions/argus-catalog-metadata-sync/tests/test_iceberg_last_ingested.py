# SPDX-License-Identifier: Apache-2.0
"""Iceberg 수집이 데이터를 바꾼 마지막 스냅샷 시각을 최종 적재 시각으로 보낸다(TODO-155)."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from sync.datasources.iceberg_rest.sync import ingested_update, last_data_snapshot_at


def _snap(ts: int, op: str | None):
    summary = None if op is None else SimpleNamespace(operation=SimpleNamespace(name=op.upper()))
    return SimpleNamespace(timestamp_ms=ts, summary=summary)


def test_last_data_snapshot_skips_replace() -> None:
    meta = SimpleNamespace(snapshots=[_snap(1_000, "append"), _snap(3_000, "replace"), _snap(2_000, "overwrite")])
    assert last_data_snapshot_at(meta) == datetime.fromtimestamp(2, tz=timezone.utc)
    assert last_data_snapshot_at(SimpleNamespace(snapshots=[])) is None
    assert last_data_snapshot_at(SimpleNamespace()) is None
    # summary 가 없는 스냅샷은 데이터를 바꾼 것으로 본다
    assert last_data_snapshot_at(SimpleNamespace(snapshots=[_snap(5_000, None)])) == datetime.fromtimestamp(5, tz=timezone.utc)


def test_ingested_update_only_moves_forward() -> None:
    at = datetime(2026, 11, 20, 1, 0, tzinfo=timezone.utc)
    assert ingested_update(None, at) == {"last_ingested_at": at.isoformat()}
    assert ingested_update({"last_ingested_at": None}, at) == {"last_ingested_at": at.isoformat()}
    assert ingested_update({"last_ingested_at": "2026-11-19T00:00:00Z"}, at) == {"last_ingested_at": at.isoformat()}
    # 카탈로그에 더 늦은(또는 같은) 값이 있으면 보내지 않는다 — 시간대 없는 값은 UTC
    assert ingested_update({"last_ingested_at": "2026-11-20T01:00:00"}, at) == {}
    assert ingested_update({"last_ingested_at": "2026-11-21T00:00:00+09:00"}, at) == {}
    assert ingested_update({"last_ingested_at": "oops"}, at) == {"last_ingested_at": at.isoformat()}
    assert ingested_update({}, None) == {}
