# SPDX-License-Identifier: Apache-2.0
"""이용 신청 정책 값 — 설정(catalog_configuration, category ``access``)에서 읽고 없으면 기본값.

설계 §3 · §5 · §13 결정(2026-11-23):
- 민감도 미지정은 ``access_default_sensitivity``(기본 INTERNAL)로 본다.
- 자동 승인은 ``access_auto_approve_sensitivities``(기본 PUBLIC) — 개인정보 포함 · 반출(EXPORT)은 자동 승인하지 않는다.
- 기간 상한은 민감도별(``access_max_days_by_sensitivity``), 단계 처리 기한은 ``access_step_due_days``(기본 7일).
- 승인 즉시 이용 가능으로 둘지(``access_fulfillment_required=false``) 담당자 이행 표시를 기다릴지(기본 true).
- 이행 담당(``access_fulfillers``) — 데이터 소유자와 함께 이행 대기 · 원천 권한 회수 알림을 받는다.
- 카탈로그 안 실데이터 통제(``access_request_enforce`` off/audit/on, 기본 off)와 신청 없이 열람할 민감도
  (``access_open_sensitivities``, 기본 PUBLIC · INTERNAL) — 1-c, ``app/access/enforce.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

CATEGORY = "access"

SENSITIVITIES = ("PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED")
ACCESS_LEVELS = ("READ_MASKED", "READ", "EXPORT")       # 낮은 것부터
ENFORCE_MODES = ("off", "audit", "on")
USAGES = ("ANALYSIS", "ETL", "DASHBOARD", "ML_TRAINING", "REPORTING", "OTHER")

DEFAULT_MAX_DAYS = {"PUBLIC": 365, "INTERNAL": 365, "CONFIDENTIAL": 180, "RESTRICTED": 90}
PII_MAX_DAYS = 90
DEFAULT_VALID_DAYS = 90


def _csv(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def _truthy(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("true", "1", "yes", "on")


@dataclass
class AccessPolicy:
    default_sensitivity: str = "INTERNAL"
    auto_approve_sensitivities: set[str] = field(default_factory=lambda: {"PUBLIC"})
    security_approvers: list[str] = field(default_factory=list)
    fulfillers: list[str] = field(default_factory=list)      # 이행 담당 — 이행 대기 · 원천 권한 회수 알림을 받는다(소유자와 함께)
    max_days: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_MAX_DAYS))
    step_due_days: int = 7
    fulfillment_required: bool = True
    enforce: str = "off"                                     # 카탈로그 안 실데이터 통제(1-c): off / audit / on
    open_sensitivities: set[str] = field(default_factory=lambda: {"PUBLIC", "INTERNAL"})  # 신청 없이 열람

    def effective_sensitivity(self, sensitivity: str | None) -> str:
        s = (sensitivity or "").strip().upper()
        return s if s in SENSITIVITIES else self.default_sensitivity

    def max_valid_days(self, sensitivity: str, pii_in_scope: bool) -> int:
        days = self.max_days.get(sensitivity, DEFAULT_MAX_DAYS["INTERNAL"])
        return min(days, PII_MAX_DAYS) if pii_in_scope else days


def parse_policy(cfg: dict[str, str]) -> AccessPolicy:
    """설정 dict → 정책. 알 수 없는 값은 기본값으로 둔다(잘못 적힌 설정으로 신청이 막히지 않게)."""
    p = AccessPolicy()
    default = (cfg.get("access_default_sensitivity") or "").strip().upper()
    if default in SENSITIVITIES:
        p.default_sensitivity = default
    if "access_auto_approve_sensitivities" in cfg:   # 빈 값 = 자동 승인 없음
        p.auto_approve_sensitivities = {s.upper() for s in _csv(cfg["access_auto_approve_sensitivities"]) if s.upper() in SENSITIVITIES}
    p.security_approvers = _csv(cfg.get("access_security_approvers"))
    p.fulfillers = _csv(cfg.get("access_fulfillers"))
    for pair in _csv(cfg.get("access_max_days_by_sensitivity")):   # 예: "CONFIDENTIAL:120,RESTRICTED:60"
        k, _, v = pair.partition(":")
        if k.strip().upper() in SENSITIVITIES and v.strip().isdigit() and int(v) > 0:
            p.max_days[k.strip().upper()] = int(v)
    due = (cfg.get("access_step_due_days") or "").strip()
    if due.isdigit() and 0 < int(due) <= 90:
        p.step_due_days = int(due)
    p.fulfillment_required = _truthy(cfg.get("access_fulfillment_required"), True)
    enforce = (cfg.get("access_request_enforce") or "").strip().lower()
    if enforce in ENFORCE_MODES:
        p.enforce = enforce
    if "access_open_sensitivities" in cfg:   # 빈 값 = 모든 데이터셋에 이용 권한 필요
        p.open_sensitivities = {s.upper() for s in _csv(cfg["access_open_sensitivities"]) if s.upper() in SENSITIVITIES}
    return p


async def load_policy(session: AsyncSession) -> AccessPolicy:
    from app.settings.service import get_config_by_category

    return parse_policy(await get_config_by_category(session, CATEGORY))
