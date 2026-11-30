# SPDX-License-Identifier: Apache-2.0
"""카탈로그 안 실데이터 통제(TODO-083 1-c, 설계 §7 · §11 · §13-1).

판정 함수 :func:`check_dataset_access` 하나를 샘플 · 프로파일 값 · 품질 위반 샘플 · 규칙 추천 값이 함께 쓴다.
메타데이터(이름 · 설명 · 스키마)는 막지 않는다.

설정 ``access_request_enforce``:
- ``off``(기본) — 지금처럼 판정하지 않는다(기능 권한 ``datasets.sample-view`` 만).
- ``audit`` — 판정은 하되 막지 않고, 막혔을 요청을 감사 로그(ACCESS_DENY_OBSERVED)에 남긴다. 켜기 전에 영향을 본다.
- ``on`` — 판정대로 막는다(ACCESS_DENIED).

판정 순서(on · audit):
1. AI 어시스턴트(``X-Argus-Client: assistant``) — 누구나 열람할 수 있는 데이터셋만(§13-1 결정 b). 관리자 계정이어도 같다.
2. 관리자 · 데이터셋 소유자 → 허용
3. 누구나 열람할 수 있는 데이터셋(민감도가 ``access_open_sensitivities``(기본 PUBLIC, INTERNAL)이고 개인정보 없음) → 허용
4. 이용 중(ACTIVE, 기간 안) 권한 — 조회 · 반출이면 허용, 마스킹 조회면 개인정보 컬럼을 가린다. 권한의 컬럼 범위 밖 컬럼도 가린다.
5. 그 밖 → 거부(403, ``access_request: true`` — 화면이 신청 단추를 띄우는 신호)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import approvers, models, schemas
from app.access.policy import AccessPolicy, load_policy

logger = logging.getLogger(__name__)

ASSISTANT_CLIENT = "assistant"
CLIENT_HEADER = "X-Argus-Client"
DENY_MESSAGE = "이 데이터셋의 실데이터를 보려면 이용 권한이 필요합니다. 데이터 허브에서 이용 신청을 하세요."
MASK = "***"


@dataclass
class Decision:
    allowed: bool                                  # 값을 보여도 되는가(audit 모드는 막혔을 요청도 True)
    reason: str                                    # OFF · ADMIN · OWNER · OPEN · GRANT · NO_GRANT · ASSISTANT
    masked: set[str] = field(default_factory=set)  # 가릴 컬럼
    observed_deny: bool = False                    # audit 모드에서 on 이었다면 막혔을 요청

    @property
    def reveal_all(self) -> bool:
        return self.allowed and not self.masked


async def _pii_columns(session: AsyncSession, dataset) -> set[str]:
    from app.catalog.models import DatasetSchema

    rows = (await session.execute(
        select(DatasetSchema.field_path, DatasetSchema.pii_type).where(DatasetSchema.dataset_id == dataset.id)
    )).all()
    return approvers.pii_columns([(p, t) for p, t in rows], dataset.pii_fields)


async def _all_columns(session: AsyncSession, dataset_id: int) -> set[str]:
    from app.catalog.models import DatasetSchema

    return set((await session.execute(
        select(DatasetSchema.field_path).where(DatasetSchema.dataset_id == dataset_id))).scalars().all())


def is_open(policy: AccessPolicy, dataset, pii_cols: set[str]) -> bool:
    """누구나 열람할 수 있는 데이터셋 — 열린 민감도이고 개인정보가 없다."""
    sens = policy.effective_sensitivity(dataset.sensitivity)
    has_pii = (dataset.contains_pii or "").lower() == "true" or bool(pii_cols)
    return sens in policy.open_sensitivities and not has_pii


async def _decide(session: AsyncSession, user, dataset, level: str, client: str | None,
                  policy: AccessPolicy) -> Decision:
    from app.access.service import _today, level_rank
    from app.catalog.dataset_owner import is_dataset_owner

    pii = await _pii_columns(session, dataset)
    if client == ASSISTANT_CLIENT:
        return Decision(is_open(policy, dataset, pii), "ASSISTANT")
    if user is not None and user.is_admin:
        return Decision(True, "ADMIN")
    if user is not None and await is_dataset_owner(session, dataset.id, user.username):
        return Decision(True, "OWNER")
    if is_open(policy, dataset, pii):
        return Decision(True, "OPEN")
    if user is None:
        return Decision(False, "NO_GRANT")
    today = _today()
    grants = (await session.execute(
        select(models.DatasetGrant).where(
            models.DatasetGrant.dataset_id == dataset.id, models.DatasetGrant.grantee == user.username,
            models.DatasetGrant.status == schemas.GrantStatus.ACTIVE.value,
            models.DatasetGrant.valid_from <= today, models.DatasetGrant.valid_until >= today)
    )).scalars().all()
    min_rank = level_rank("EXPORT") if level == "EXPORT" else level_rank("READ_MASKED")
    best: tuple[int, set[str]] | None = None
    for g in grants:
        rank = level_rank(g.access_level)
        if rank < min_rank:
            continue
        hidden: set[str] = set(pii) if g.access_level == "READ_MASKED" else set()
        scope = approvers_cols(g.columns)
        if scope is not None:          # 컬럼 범위 밖은 가린다
            hidden |= (await _all_columns(session, dataset.id)) - set(scope)
        # 가리는 컬럼이 적은 권한, 같으면 수준이 높은 권한
        if best is None or (len(hidden), -rank) < (len(best[1]), -best[0]):
            best = (rank, hidden)
    if best is None:
        return Decision(False, "NO_GRANT")
    return Decision(True, "GRANT", masked=best[1])


def approvers_cols(raw: str | None) -> list[str] | None:
    import json

    if not raw:
        return None
    try:
        v = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return [c for c in v if isinstance(c, str)] if isinstance(v, list) else None


async def check_dataset_access(session: AsyncSession, user, dataset, level: str = "READ", *,
                               client: str | None = None, path: str | None = None,
                               policy: AccessPolicy | None = None) -> Decision:
    """실데이터를 보여도 되는지. 막혔으면(또는 audit 모드에서 막혔을 요청이면) 감사 로그를 남긴다."""
    policy = policy or await load_policy(session)
    if policy.enforce == "off":
        return Decision(True, "OFF")
    # 응답 모델(DatasetResponse)이 와도 DB 행으로 판정한다 — 개인정보 필드 형식이 다르다
    from app.catalog.models import Dataset

    row = await session.get(Dataset, dataset.id)
    if row is None:
        return Decision(True, "OFF")
    dataset = row
    d = await _decide(session, user, dataset, level, client, policy)
    if d.allowed:
        return d
    actor = getattr(user, "username", None) or "anonymous"
    detail = {"dataset_id": dataset.id, "level": level, "path": path, "client": client, "reason": d.reason}
    from app.audit.service import record

    if policy.enforce == "audit":
        await record(None, user or "anonymous", "access", "ACCESS_DENY_OBSERVED", target=f"dataset:{dataset.id}",
                     summary=f"관찰 모드 — 통제를 켜면 막힐 요청: {actor} {path or ''}", detail=detail)
        return Decision(True, d.reason, observed_deny=True)
    await record(None, user or "anonymous", "access", "ACCESS_DENIED", target=f"dataset:{dataset.id}",
                 summary=f"이용 권한 없음으로 실데이터 거부: {actor} {path or ''}", detail=detail)
    logger.info("실데이터 거부(이용 권한 없음): user=%s dataset_id=%s path=%s", actor, dataset.id, path)
    return d


def mask_rows(columns: list[str], rows: list[list], masked: set[str]) -> list[list]:
    """표(열 이름 · 행 목록)에서 가릴 컬럼 값을 ``***`` 로. 빈 값(None · 빈 문자열)은 그대로 둔다."""
    if not masked:
        return rows
    idx = [i for i, c in enumerate(columns) if c in masked]
    if not idx:
        return rows
    out = []
    for r in rows:
        r = list(r)
        for i in idx:
            if i < len(r) and r[i] not in (None, ""):
                r[i] = MASK
        out.append(r)
    return out


def mask_dicts(items: list[dict], masked: set[str]) -> list[dict]:
    """행 dict 목록(품질 위반 샘플)에서 가릴 컬럼 값을 ``***`` 로."""
    if not masked:
        return items
    return [{k: (MASK if k in masked and v not in (None, "") else v) for k, v in it.items()} for it in items]

