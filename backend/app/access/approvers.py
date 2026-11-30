# SPDX-License-Identifier: Apache-2.0
"""결재선 자동 결정(설계 §5.2).

- :func:`required_roles` · :func:`build_chain` 은 DB 없이 판단하는 순수 함수(단위 테스트 대상).
- :func:`resolve_chain` 이 데이터셋 · 소유자 · 사용자 표를 읽어 후보를 채운다.

| 조건 | 단계 |
|---|---|
| 자동 승인 민감도(기본 PUBLIC) · 개인정보 없음 · 반출 아님 | 없음(자동 승인) |
| INTERNAL | 소유자 |
| CONFIDENTIAL | 소유자 → 스튜어드 |
| RESTRICTED · 개인정보 컬럼 포함 · 반출(EXPORT) | 소유자 → 스튜어드 → 보안 담당 |
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.policy import AccessPolicy

OWNER, STEWARD, SECURITY, ADMIN = "OWNER", "STEWARD", "SECURITY", "ADMIN"
ROLE_LABEL = {OWNER: "데이터 소유자", STEWARD: "데이터 스튜어드", SECURITY: "보안 담당", ADMIN: "관리자(대결)"}


@dataclass
class StepPlan:
    role: str
    candidates: list[str]
    substitute_for: str | None = None      # 후보가 없어 관리자가 대결하면 원래 역할


@dataclass
class ChainPlan:
    sensitivity: str                        # 판단에 쓴 민감도(미지정이면 기본값)
    pii_in_scope: bool
    auto_approve: bool
    steps: list[StepPlan] = field(default_factory=list)
    excluded: list[dict] = field(default_factory=list)   # [{name, reason}]
    max_valid_days: int = 0


def required_roles(sensitivity: str, pii_in_scope: bool, access_level: str, auto_approve: set[str]) -> list[str]:
    """민감도 · 개인정보 · 접근 수준 → 결재 역할 순서. 빈 목록이면 자동 승인."""
    if sensitivity in auto_approve and not pii_in_scope and access_level != "EXPORT":
        return []
    if sensitivity == "RESTRICTED" or pii_in_scope or access_level == "EXPORT":
        return [OWNER, STEWARD, SECURITY]
    if sensitivity == "CONFIDENTIAL":
        return [OWNER, STEWARD]
    return [OWNER]


def _dedupe(names: list[str]) -> list[str]:
    out: list[str] = []
    for n in names:
        n = (n or "").strip()
        if n and n not in out:
            out.append(n)
    return out


def build_chain(roles: list[str], candidates_by_role: dict[str, list[str]], requester: str,
                admins: list[str]) -> tuple[list[StepPlan], list[dict]]:
    """역할 순서와 역할별 후보로 단계를 만든다.

    - 신청자는 후보에서 뺀다(자기 결재 금지). 빼고 나서 후보가 없으면 그 단계는 건너뛴다.
    - 처음부터 후보가 없는 단계는 관리자가 대결한다(관리자도 신청자뿐이면 건너뜀).
    """
    steps: list[StepPlan] = []
    excluded: list[dict] = []
    other_admins = [a for a in _dedupe(admins) if a != requester]
    for role in roles:
        cands = _dedupe(candidates_by_role.get(role, []))
        if requester in cands:
            excluded.append({"name": requester, "reason": f"{ROLE_LABEL[role]} 단계의 신청자 본인(자기 결재 금지)"})
            cands = [c for c in cands if c != requester]
            if not cands:
                continue
        if cands:
            steps.append(StepPlan(role=role, candidates=cands))
        elif other_admins:
            steps.append(StepPlan(role=ADMIN, candidates=other_admins, substitute_for=role))
    return steps, excluded


# ---------------------------------------------------------------------------
# DB 에서 후보 채우기
# ---------------------------------------------------------------------------

def pii_columns(fields: list[tuple[str, str | None]], pii_fields_raw: str | None) -> set[str]:
    """개인정보 컬럼 — 컬럼 ``pii_type`` 이 있거나 데이터셋 ``pii_fields`` 에 오른 컬럼."""
    from app.core.text_list import decode_list

    named = set(decode_list(pii_fields_raw))
    return {path for path, pii_type in fields if pii_type} | {n for n in named if n}


def pii_in_scope(contains_pii: str | None, pii_cols: set[str], columns: list[str] | None) -> bool:
    """신청 범위에 개인정보가 드는가. 컬럼 범위가 없으면(전체) 데이터셋에 개인정보가 있는지로 본다."""
    if columns is None:
        return (contains_pii or "").lower() == "true" or bool(pii_cols)
    return bool(set(columns) & pii_cols)


async def _active_admins(session: AsyncSession) -> list[str]:
    """관리자 역할의 활성 사용자 — 로컬 인증 모드만(Keycloak 은 역할이 토큰에만 있어 알 수 없다)."""
    from app.core.config import settings
    from app.usermgr.models import ArgusRole, ArgusUser

    if settings.auth_type != "local":
        return []
    rows = await session.execute(
        select(ArgusUser.username).join(ArgusRole, ArgusRole.id == ArgusUser.role_id)
        .where(ArgusRole.role_id == settings.auth_keycloak_admin_role, ArgusUser.status == "active")
        .order_by(ArgusUser.username)
    )
    return list(rows.scalars().all())


async def resolve_chain(session: AsyncSession, dataset, requester: str, access_level: str,
                        columns: list[str] | None, policy: AccessPolicy) -> ChainPlan:
    """데이터셋의 민감도 · 개인정보 · 소유자로 결재선을 정한다(설계 §5.2)."""
    from app.catalog.dataset_owner import owner_username
    from app.catalog.models import DatasetSchema, Owner
    from app.change_mgmt.service import unknown_approvers

    sensitivity = policy.effective_sensitivity(dataset.sensitivity)
    fields = (await session.execute(
        select(DatasetSchema.field_path, DatasetSchema.pii_type).where(DatasetSchema.dataset_id == dataset.id)
    )).all()
    pii = pii_in_scope(dataset.contains_pii, pii_columns([(f, t) for f, t in fields], dataset.pii_fields), columns)
    plan = ChainPlan(sensitivity=sensitivity, pii_in_scope=pii, auto_approve=False,
                     max_valid_days=policy.max_valid_days(sensitivity, pii))

    roles = required_roles(sensitivity, pii, access_level, policy.auto_approve_sensitivities)
    if not roles:
        plan.auto_approve = True
        return plan

    owners = (await session.execute(
        select(Owner.owner_name, Owner.owner_type).where(Owner.dataset_id == dataset.id).order_by(Owner.id)
    )).all()
    by_type: dict[str, list[str]] = {}
    for name, otype in owners:
        by_type.setdefault(otype, []).append(owner_username(name))
    owner_cands = by_type.get("BUSINESS_OWNER") or by_type.get("TECHNICAL_OWNER") or (
        [dataset.created_by] if dataset.created_by else [])
    steward_cands = by_type.get("DATA_STEWARD") or ([owner_username(dataset.steward)] if dataset.steward else [])
    candidates = {OWNER: owner_cands, STEWARD: steward_cands, SECURITY: list(policy.security_approvers)}

    # 없는 · 비활성 사용자는 후보에서 뺀다(로컬 인증 모드만 확인 가능)
    everyone = _dedupe([n for names in candidates.values() for n in names])
    missing = set(await unknown_approvers(session, everyone))
    excluded = [{"name": n, "reason": "등록되지 않았거나 비활성인 사용자"} for n in everyone if n in missing]
    candidates = {r: [n for n in names if n not in missing] for r, names in candidates.items()}

    steps, self_excluded = build_chain(roles, candidates, requester, await _active_admins(session))
    plan.steps = steps
    plan.excluded = excluded + self_excluded
    plan.auto_approve = not steps      # 모든 단계를 건너뛰면(예: 소유자 본인 신청) 결재 없이 승인
    return plan


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)
