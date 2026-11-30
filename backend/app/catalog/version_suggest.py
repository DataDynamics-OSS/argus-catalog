# SPDX-License-Identifier: Apache-2.0
"""데이터 버전 올림 제안 — 스키마가 크게 바뀌면 담당자에게 버전을 올리자고 알린다(TODO-096 남은 일 5).

가이드라인 §3 "스키마 주요 변경은 활용 기관에 사전 통보, 버전별 변경 내용 기록". 버전은 담당자가 붙이는 라벨이므로
**자동으로 올리지 않고 제안만** 한다. 제안은 조회 때 계산하고 저장하지 않는다 — 담당자가 버전을 올리면
(새 버전 이력 줄이 생기면) 그 뒤의 스키마 변경만 보므로 제안이 저절로 사라진다.

"주요 변경"은 보수적으로 — 기존 이용자의 쿼리·적재가 깨질 수 있는 것만:

- 컬럼 삭제(DROP)
- 컬럼 타입 변경(``field_type`` 이 바뀐 MODIFY — 길이·정밀도만 다른 ``native_type`` 변경은 넣지 않음)
- 기본키 변경(``is_primary_key`` 가 바뀐 MODIFY, 기본키로 추가된 컬럼)

컬럼 추가 · Null 허용 · 인덱스 · 파티션 변경은 넣지 않는다. 근거는 스키마 변경 이력(``catalog_schema_snapshots.changes_json``,
``service.save_schema_snapshot``)이고, 기준 시각은 가장 최근 버전 이력(``catalog_dataset_version``)이 생긴 때다.
현재 버전이 없거나 버전 이력이 없으면(이력 기능 전에 적은 버전) 기준을 알 수 없어 제안하지 않는다.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.ai_ready import norm_text
from app.catalog.models import Dataset, DatasetVersion, SchemaSnapshot

logger = logging.getLogger(__name__)

CRITERIA = "컬럼 삭제 · 컬럼 타입 변경 · 기본키 변경"
# 응답·노트에 담는 변경 수 상한(스냅샷은 데이터셋당 20개까지라 보통 넘지 않음)
_MAX_CHANGES = 50

_SEMVER_RE = re.compile(r"^(v?)(\d+)((?:\.\d+)*)$", re.IGNORECASE)
_TRAILING_NUM_RE = re.compile(r"^(.*?)(\d+)$")


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def bump_version(label: str | None) -> str | None:
    """다음 버전 라벨 제안 — 주요 변경이므로 큰 번호를 올린다. 모르는 모양이면 None(담당자가 직접 적음).

    - ``1.2.3`` → ``2.0.0``, ``v3`` → ``v4`` (첫 번호가 1000 미만인 점 구분 번호)
    - 그 밖에 숫자로 끝나면 끝 번호 + 1, 자릿수 유지: ``2025.01.v1`` → ``2025.01.v2``, ``2025.09`` → ``2025.10``
    """
    v = norm_text(label)
    if not v:
        return None
    m = _SEMVER_RE.match(v)
    if m and int(m.group(2)) < 1000:
        rest = m.group(3)
        zeros = ".0" * rest.count(".")
        return f"{m.group(1)}{int(m.group(2)) + 1}{zeros}"
    m = _TRAILING_NUM_RE.match(v)
    if m:
        num = m.group(2)
        return f"{m.group(1)}{str(int(num) + 1).zfill(len(num))}"
    return None


def significant_changes(changes: list[dict]) -> list[dict]:
    """스키마 변경 목록(``detect_schema_changes`` 모양)에서 주요 변경만 — [{kind, field, before, after}].

    kind: ``DROP``(컬럼 삭제) · ``TYPE``(타입 변경) · ``PK``(기본키 변경).
    """
    out: list[dict] = []
    for c in changes or []:
        if not isinstance(c, dict):
            continue
        kind, field = c.get("type"), c.get("field")
        before = c.get("before") if isinstance(c.get("before"), dict) else {}
        after = c.get("after") if isinstance(c.get("after"), dict) else {}
        if kind == "DROP":
            out.append({"kind": "DROP", "field": field, "before": before.get("field_type"), "after": None})
        elif kind == "ADD":
            if after.get("is_primary_key") == "true":
                out.append({"kind": "PK", "field": field, "before": "false", "after": "true"})
        elif kind == "MODIFY":
            if "field_type" in before or "field_type" in after:
                out.append({"kind": "TYPE", "field": field,
                            "before": before.get("field_type"), "after": after.get("field_type")})
            if "is_primary_key" in before or "is_primary_key" in after:
                out.append({"kind": "PK", "field": field,
                            "before": before.get("is_primary_key"), "after": after.get("is_primary_key")})
    return out


def draft_notes(changes: list[dict]) -> str:
    """버전 노트 초안 — '스키마 주요 변경 — 컬럼 삭제: a, b · 타입 변경: c(INT→BIGINT) · 기본키 변경: d'."""
    drops = [c["field"] for c in changes if c["kind"] == "DROP"]
    types = [f"{c['field']}({c['before'] or '?'}→{c['after'] or '?'})" for c in changes if c["kind"] == "TYPE"]
    pks = [c["field"] for c in changes if c["kind"] == "PK"]
    parts = []
    if drops:
        parts.append("컬럼 삭제: " + ", ".join(dict.fromkeys(drops)))
    if types:
        parts.append("타입 변경: " + ", ".join(dict.fromkeys(types)))
    if pks:
        parts.append("기본키 변경: " + ", ".join(dict.fromkeys(pks)))
    return "스키마 주요 변경 — " + " · ".join(parts) if parts else ""


async def version_suggestion(session: AsyncSession, dataset_id: int) -> dict | None:
    """데이터 버전 올림 제안. 데이터셋이 없으면 None.

    반환: ``{suggest, criteria, current_version, since, changes[{kind, field, before, after, synced_at}],
    suggested_version, suggested_notes}`` — ``suggest`` 가 False 면 나머지는 비거나 참고용.
    """
    row = (await session.execute(
        select(Dataset.data_version).where(Dataset.id == dataset_id)
    )).first()
    if row is None:
        return None
    current = norm_text(row[0])
    out: dict = {"suggest": False, "criteria": CRITERIA, "current_version": current, "since": None,
                 "changes": [], "suggested_version": None, "suggested_notes": None}
    if not current:
        return out
    latest = (await session.execute(
        select(DatasetVersion.created_at).where(DatasetVersion.dataset_id == dataset_id)
        .order_by(DatasetVersion.id.desc()).limit(1)
    )).scalar()
    since = _aware(latest)
    if since is None:
        logger.debug("버전 제안 생략 — 버전 이력 없음: dataset_id=%d", dataset_id)
        return out
    out["since"] = since

    snaps = (await session.execute(
        select(SchemaSnapshot.synced_at, SchemaSnapshot.changes_json)
        .where(SchemaSnapshot.dataset_id == dataset_id, SchemaSnapshot.synced_at > latest)  # DB 가 돌려준 값 그대로 비교
        .order_by(SchemaSnapshot.synced_at.asc(), SchemaSnapshot.id.asc())
    )).all()
    found: list[dict] = []
    for synced_at, raw in snaps:
        try:
            changes = json.loads(raw) if raw else []
        except ValueError:
            continue
        for c in significant_changes(changes if isinstance(changes, list) else []):
            found.append({**c, "synced_at": _aware(synced_at)})
    if not found:
        return out
    found = found[:_MAX_CHANGES]
    out.update(
        suggest=True, changes=found,
        suggested_version=bump_version(current),
        suggested_notes=draft_notes(found),
    )
    logger.debug("버전 올림 제안: dataset_id=%d version=%s changes=%d", dataset_id, current, len(found))
    return out
