# SPDX-License-Identifier: Apache-2.0
"""이용 신청 서비스 — 신청 · 조회 · 인박스 · 결정 · 취소, 승인 시 권한 행 만들기.

커밋은 라우터 · 액티비티가 한다(여기서는 flush 까지).
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import approvers, models, schemas
from app.access.policy import ACCESS_LEVELS, DEFAULT_VALID_DAYS, AccessPolicy

logger = logging.getLogger(__name__)

EXPIRING_DAYS = 7          # 만료 이만큼 전부터 "만료 예정"
NOTIFY_KIND = "ACCESS"


class AccessError(Exception):
    """사용자에게 그대로 보이는 오류 — 라우터가 ``status`` 로 응답한다."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _loads(raw: str | None, default):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def level_rank(level: str) -> int:
    return ACCESS_LEVELS.index(level) if level in ACCESS_LEVELS else -1


# ---------------------------------------------------------------------------
# 조회
# ---------------------------------------------------------------------------

async def get_dataset(session: AsyncSession, dataset_id: int):
    from app.catalog.models import Dataset

    return await session.get(Dataset, dataset_id)


async def dataset_names(session: AsyncSession, ids: list[int]) -> dict[int, str]:
    from app.catalog.models import Dataset

    if not ids:
        return {}
    rows = await session.execute(select(Dataset.id, Dataset.name).where(Dataset.id.in_(set(ids))))
    return {i: n for i, n in rows.all()}


async def get_request(session: AsyncSession, request_id: int) -> models.AccessRequest | None:
    return await session.get(models.AccessRequest, request_id)


async def list_steps(session: AsyncSession, request_ids: list[int]) -> dict[int, list[models.AccessApprovalStep]]:
    if not request_ids:
        return {}
    rows = (await session.execute(
        select(models.AccessApprovalStep).where(models.AccessApprovalStep.request_id.in_(request_ids))
        .order_by(models.AccessApprovalStep.request_id, models.AccessApprovalStep.step_order)
    )).scalars().all()
    out: dict[int, list[models.AccessApprovalStep]] = {}
    for s in rows:
        out.setdefault(s.request_id, []).append(s)
    return out


def current_step(steps: list[models.AccessApprovalStep]) -> models.AccessApprovalStep | None:
    """지금 결재 차례 — 가장 낮은 PENDING 단계(결재는 순서대로)."""
    pending = [s for s in steps if s.decision == schemas.StepDecision.PENDING.value]
    return min(pending, key=lambda s: s.step_order) if pending else None


def step_candidates(step: models.AccessApprovalStep) -> list[str]:
    return [c for c in _loads(step.candidates, []) if isinstance(c, str)]


async def list_requests(session: AsyncSession, *, requester: str | None = None, dataset_id: int | None = None,
                        status: str | None = None, limit: int = 200) -> list[models.AccessRequest]:
    stmt = select(models.AccessRequest).order_by(models.AccessRequest.id.desc()).limit(limit)
    if requester:
        stmt = stmt.where(models.AccessRequest.requester == requester)
    if dataset_id:
        stmt = stmt.where(models.AccessRequest.dataset_id == dataset_id)
    if status:
        stmt = stmt.where(models.AccessRequest.status.in_([s.strip().upper() for s in status.split(",") if s.strip()]))
    return list((await session.execute(stmt)).scalars().all())


async def list_grants(session: AsyncSession, *, grantee: str, limit: int = 200) -> list[models.DatasetGrant]:
    """이용 권한 — 이용 중 · 이행 대기가 먼저, 그다음 끝난 것(최근 순)."""
    rows = list((await session.execute(
        select(models.DatasetGrant).where(models.DatasetGrant.grantee == grantee)
        .order_by(models.DatasetGrant.id.desc()).limit(limit)
    )).scalars().all())
    return sorted(rows, key=lambda g: (g.status not in schemas.LIVE_GRANT_STATUSES, -g.id))


async def list_inbox(session: AsyncSession, username: str) -> list[tuple[models.AccessRequest, list[models.AccessApprovalStep]]]:
    """내가 지금 결재할 차례인 신청 — 결재 중이고 현재 단계 후보에 내가 있다."""
    reqs = list((await session.execute(
        select(models.AccessRequest).where(models.AccessRequest.status == schemas.RequestStatus.APPROVING.value)
        .order_by(models.AccessRequest.id.desc())
    )).scalars().all())
    by_req = await list_steps(session, [r.id for r in reqs])
    out = []
    for r in reqs:
        steps = by_req.get(r.id, [])
        cur = current_step(steps)
        if cur is not None and username in step_candidates(cur):
            out.append((r, steps))
    return out


async def live_grant(session: AsyncSession, dataset_id: int, grantee: str) -> models.DatasetGrant | None:
    """이용 중(ACTIVE) · 이행 대기 권한 중 기한이 가장 늦은 것."""
    rows = (await session.execute(
        select(models.DatasetGrant).where(
            models.DatasetGrant.dataset_id == dataset_id, models.DatasetGrant.grantee == grantee,
            models.DatasetGrant.status.in_(schemas.LIVE_GRANT_STATUSES))
        .order_by(models.DatasetGrant.valid_until.desc())
    )).scalars().all()
    return rows[0] if rows else None


async def open_request(session: AsyncSession, dataset_id: int, requester: str) -> models.AccessRequest | None:
    return (await session.execute(
        select(models.AccessRequest).where(
            models.AccessRequest.dataset_id == dataset_id, models.AccessRequest.requester == requester,
            models.AccessRequest.status.in_(schemas.OPEN_REQUEST_STATUSES))
        .order_by(models.AccessRequest.id.desc()).limit(1)
    )).scalars().first()


def grant_state(grant: models.DatasetGrant | None, today: date | None = None) -> str:
    """권한 → 화면 상태. ACTIVE 이고 기한이 7일 안이면 EXPIRING, 이행 대기는 PENDING."""
    if grant is None:
        return "NONE"
    if grant.status == schemas.GrantStatus.PENDING_FULFILLMENT.value:
        return "PENDING"
    today = today or _today()
    if grant.valid_until < today:
        return "NONE"
    return "EXPIRING" if (grant.valid_until - today).days <= EXPIRING_DAYS else "ACTIVE"


async def my_statuses(session: AsyncSession, username: str, dataset_ids: list[int]) -> dict[int, str]:
    """목록 배지용 — 데이터셋마다 NONE / PENDING / ACTIVE / EXPIRING / OWNER (설계 §8)."""
    from app.catalog.dataset_owner import managed_dataset_ids

    ids = sorted(set(dataset_ids))
    if not ids:
        return {}
    owned = await managed_dataset_ids(session, username, set(ids))
    out = {i: ("OWNER" if i in owned else "NONE") for i in ids}
    grants = (await session.execute(
        select(models.DatasetGrant).where(
            models.DatasetGrant.grantee == username, models.DatasetGrant.dataset_id.in_(ids),
            models.DatasetGrant.status.in_(schemas.LIVE_GRANT_STATUSES))
    )).scalars().all()
    for g in sorted(grants, key=lambda g: g.valid_until):
        if out[g.dataset_id] != "OWNER":
            out[g.dataset_id] = grant_state(g)
    pending_ids = (await session.execute(
        select(models.AccessRequest.dataset_id).where(
            models.AccessRequest.requester == username, models.AccessRequest.dataset_id.in_(ids),
            models.AccessRequest.status.in_(schemas.OPEN_REQUEST_STATUSES))
    )).scalars().all()
    for i in pending_ids:
        if out[i] == "NONE":
            out[i] = "PENDING"
    return out


# ---------------------------------------------------------------------------
# 신청
# ---------------------------------------------------------------------------

def validate_period(valid_from: date | None, valid_until: date | None, max_days: int,
                    today: date | None = None) -> tuple[date, date]:
    """기간 기본값과 상한 — 시작일은 오늘부터, 종료일은 시작일 다음 날부터 상한까지."""
    today = today or _today()
    start = valid_from or today
    if start < today:
        raise AccessError(422, "시작일은 오늘 이후여야 합니다.")
    if start > today + timedelta(days=365):
        raise AccessError(422, "시작일은 1년 안이어야 합니다.")
    end = valid_until or (start + timedelta(days=min(DEFAULT_VALID_DAYS, max_days)))
    if end <= start:
        raise AccessError(422, "종료일은 시작일보다 뒤여야 합니다.")
    if (end - start).days > max_days:
        raise AccessError(422, f"이 데이터셋의 이용 기간은 최대 {max_days}일입니다.")
    return start, end


async def _schema_columns(session: AsyncSession, dataset_id: int) -> set[str]:
    from app.catalog.models import DatasetSchema

    return set((await session.execute(
        select(DatasetSchema.field_path).where(DatasetSchema.dataset_id == dataset_id)
    )).scalars().all())


async def _assign_code(session: AsyncSession, req: models.AccessRequest) -> None:
    """id 로 코드를 정한다(AR-연도-id). 지운 신청의 번호를 다시 쓰지 않는다."""
    req.req_code = f"AR-TMP-{uuid.uuid4().hex[:20]}"
    session.add(req)
    await session.flush()
    req.req_code = f"AR-{_today().year}-{req.id:05d}"
    await session.flush()


async def create_request(session: AsyncSession, user, data: schemas.AccessRequestCreate,
                         policy: AccessPolicy) -> tuple[models.AccessRequest, approvers.ChainPlan]:
    """신청을 만들고 결재 단계를 저장한다. 자동 승인이면 바로 승인 처리까지 한다.

    결재가 필요한 신청은 SUBMITTED 로 두고, 라우터가 워크플로우를 시작한다.
    """
    from app.catalog.dataset_owner import is_dataset_owner

    ds = await get_dataset(session, data.dataset_id)
    if ds is None:
        raise AccessError(404, "데이터셋을 찾을 수 없습니다.")
    if (ds.status or "active") == "removed":
        raise AccessError(409, "원본에서 사라진 데이터셋은 신청할 수 없습니다.")
    if await is_dataset_owner(session, ds.id, user.username):
        raise AccessError(409, "이 데이터셋의 소유자는 신청 없이 이용할 수 있습니다.")

    if data.columns is not None:
        unknown = sorted(set(data.columns) - await _schema_columns(session, ds.id))
        if unknown:
            raise AccessError(422, f"데이터셋에 없는 컬럼입니다: {', '.join(unknown[:10])}")

    renew_grant = None
    if data.renew_of_grant_id is not None:
        renew_grant = await session.get(models.DatasetGrant, data.renew_of_grant_id)
        if (renew_grant is None or renew_grant.grantee != user.username or renew_grant.dataset_id != ds.id
                or renew_grant.status not in schemas.LIVE_GRANT_STATUSES):
            raise AccessError(422, "연장할 수 있는 내 이용 권한이 아닙니다.")
    else:
        if await open_request(session, ds.id, user.username):
            raise AccessError(409, "이 데이터셋에 진행 중인 신청이 있습니다. 결과를 기다리거나 취소한 뒤 다시 신청하세요.")
        g = await live_grant(session, ds.id, user.username)
        if g is not None and level_rank(g.access_level) >= level_rank(data.access_level) and g.valid_until >= _today():
            raise AccessError(409, "이미 이 수준 이상의 이용 권한이 있습니다. 기한을 늘리려면 연장 신청을 하세요.")

    plan = await approvers.resolve_chain(session, ds, user.username, data.access_level, data.columns, policy)
    start = data.valid_from
    if renew_grant is not None and start is None:
        start = max(_today(), renew_grant.valid_from)
    valid_from, valid_until = validate_period(start, data.valid_until, plan.max_valid_days)

    req = models.AccessRequest(
        dataset_id=ds.id, requester=user.username, access_level=data.access_level,
        columns=approvers.dumps(data.columns) if data.columns is not None else None,
        purpose=data.purpose, usage=data.usage, consumer_system=(data.consumer_system or None),
        valid_from=valid_from, valid_until=valid_until, status=schemas.RequestStatus.SUBMITTED.value,
        renew_of_grant_id=renew_grant.id if renew_grant else None, sensitivity_snapshot=plan.sensitivity,
        excluded_approvers=approvers.dumps(plan.excluded) if plan.excluded else None,
    )
    await _assign_code(session, req)
    for i, st in enumerate(plan.steps, start=1):
        session.add(models.AccessApprovalStep(
            request_id=req.id, step_order=i, role=st.role, candidates=approvers.dumps(st.candidates),
            quorum="ANY", decision=schemas.StepDecision.PENDING.value))
    await session.flush()
    if plan.auto_approve:
        await approve_request(session, req, policy, auto=True)
    logger.info("이용 신청: %s dataset=%s by=%s level=%s steps=%d auto=%s", req.req_code, ds.id, user.username,
                req.access_level, len(plan.steps), plan.auto_approve)
    return req, plan


async def approve_request(session: AsyncSession, req: models.AccessRequest, policy: AccessPolicy,
                          *, auto: bool = False) -> models.DatasetGrant:
    """승인 — 신청을 APPROVED 로, 권한 행을 만든다(연장이면 원 권한 기한을 늘린다). 커밋은 호출자."""
    req.status = schemas.RequestStatus.APPROVED.value
    req.decided_at = datetime.now(timezone.utc)
    grant = None
    if req.renew_of_grant_id:
        grant = await session.get(models.DatasetGrant, req.renew_of_grant_id)
        if grant is not None and grant.status in schemas.LIVE_GRANT_STATUSES:
            grant.valid_until = max(grant.valid_until, req.valid_until)
            grant.access_level = req.access_level
            grant.columns = req.columns
            grant.request_id = req.id
        else:
            grant = None
    if grant is None:
        status = (schemas.GrantStatus.PENDING_FULFILLMENT if policy.fulfillment_required else schemas.GrantStatus.ACTIVE).value
        grant = models.DatasetGrant(
            dataset_id=req.dataset_id, grantee=req.requester, access_level=req.access_level, columns=req.columns,
            valid_from=req.valid_from, valid_until=req.valid_until, status=status, request_id=req.id)
        if status == schemas.GrantStatus.ACTIVE.value:
            grant.fulfilled_by = "system"
            grant.fulfilled_at = datetime.now(timezone.utc)
        session.add(grant)
    grant.expiry_notice = None          # 연장되면 만료 예정 알림을 다시 보낸다
    await session.flush()
    await register_consumer(session, req, grant)
    pending = grant.status == schemas.GrantStatus.PENDING_FULFILLMENT.value
    await notify(session, [req.requester],
                 f"[{req.req_code}] 이용 신청이 {'자동 ' if auto else ''}승인되었습니다"
                 + (" — 담당자가 이용 권한을 준비하고 있습니다" if pending else ""),
                 requester_link(req), req.id)
    if pending:
        names = await dataset_names(session, [req.dataset_id])
        await notify(session, await fulfillers(session, req.dataset_id, policy),
                     f"[{req.req_code}] {names.get(req.dataset_id, '데이터셋')} 이용 권한 이행 대기 — {req.requester} "
                     f"({req.access_level}, ~{req.valid_until.isoformat()})", FULFILL_LINK, req.id)
    return grant


# ---------------------------------------------------------------------------
# 결정 · 취소 (라우터 검사, 실제 반영은 워크플로우 액티비티)
# ---------------------------------------------------------------------------

def check_conditions(req: models.AccessRequest, cond: schemas.Conditions | None) -> dict | None:
    """조건부 승인 내용 검사 — 기간은 줄이기만, 수준은 낮추기만. 반영할 dict 를 돌려준다."""
    if cond is None or (cond.valid_until is None and cond.access_level is None):
        raise AccessError(422, "조건부 승인에는 줄일 기간(valid_until)이나 낮출 수준(access_level)이 필요합니다.")
    out: dict = {}
    if cond.valid_until is not None:
        if not (req.valid_from < cond.valid_until <= req.valid_until):
            raise AccessError(422, "조건부 승인의 종료일은 시작일 뒤이고 신청한 종료일 이전이어야 합니다.")
        out["valid_until"] = cond.valid_until.isoformat()
    if cond.access_level is not None:
        level = cond.access_level.strip().upper()
        if level not in ACCESS_LEVELS or level_rank(level) > level_rank(req.access_level):
            raise AccessError(422, "조건부 승인은 접근 수준을 낮추기만 할 수 있습니다.")
        out["access_level"] = level
    return out


def apply_conditions(req: models.AccessRequest, conditions: dict | None) -> None:
    if not conditions:
        return
    if conditions.get("valid_until"):
        req.valid_until = date.fromisoformat(conditions["valid_until"])
    if conditions.get("access_level"):
        req.access_level = conditions["access_level"]


# ---------------------------------------------------------------------------
# 알림
# ---------------------------------------------------------------------------

def requester_link(req: models.AccessRequest) -> str:
    return f"/portal/my/requests/{req.id}"


APPROVER_LINK = "/portal/my/data?tab=requests"


async def notify(session: AsyncSession, recipients: list[str], title: str, link: str, request_id: int) -> int:
    """개인 알림(내 알림) — 사용자 계정인 사람만. 실패해도 흐름은 계속한다."""
    from app.notifications.models import UserNotification

    names = [n for n in dict.fromkeys(recipients) if n]
    try:
        for name in names:
            session.add(UserNotification(recipient=name, kind=NOTIFY_KIND, title=title[:500], link=link,
                                         source_type="access_request", source_id=str(request_id)))
        await session.flush()
        return len(names)
    except Exception:  # noqa: BLE001 — 알림 실패가 결재를 막지 않게
        logger.exception("이용 신청 알림 기록 실패: request_id=%s", request_id)
        return 0


# ---------------------------------------------------------------------------
# 1-b — 소비자 등록 · 이행 · 회수 · 만료
# ---------------------------------------------------------------------------

FULFILL_LINK = "/portal/my/data?tab=fulfillment"


async def owner_usernames(session: AsyncSession, dataset_id: int) -> list[str]:
    """데이터셋 소유자 아이디(소유자 목록 + 생성자) — 이행 · 회수 알림 대상."""
    from app.catalog.dataset_owner import owner_names, owner_username

    ds = await get_dataset(session, dataset_id)
    if ds is None:
        return []
    return list(dict.fromkeys(owner_username(n) for n, _t in await owner_names(session, dataset_id, ds.created_by)))


async def fulfillers(session: AsyncSession, dataset_id: int, policy: AccessPolicy) -> list[str]:
    return list(dict.fromkeys([*await owner_usernames(session, dataset_id), *policy.fulfillers]))


async def register_consumer(session: AsyncSession, req: models.AccessRequest, grant: models.DatasetGrant) -> None:
    """승인되면 신청자(또는 사용 시스템)를 데이터셋 소비자로 등록한다 — 스키마 변경 통지를 받는다(설계 §6)."""
    from app.change_mgmt.models import Consumer
    from app.usermgr.models import ArgusUser

    name = (req.consumer_system or "").strip() or f"user:{req.requester}"
    consumer = (await session.execute(
        select(Consumer).where(Consumer.dataset_id == req.dataset_id, Consumer.consumer_name == name)
    )).scalars().first()
    if consumer is None:
        email = (await session.execute(
            select(ArgusUser.email).where(ArgusUser.username == req.requester))).scalar_one_or_none()
        consumer = Consumer(dataset_id=req.dataset_id, consumer_name=name,
                            consumer_type="SYSTEM" if req.consumer_system else "USER", usage=req.usage,
                            criticality="NORMAL", contact_emails=email, auto_detected=False)
        session.add(consumer)
        await session.flush()
    grant.consumer_id = consumer.id
    await session.flush()


async def release_consumer(session: AsyncSession, grant: models.DatasetGrant) -> None:
    """권한이 끝나면 그 권한으로 만든 소비자 행을 지운다 — 다른 살아 있는 권한이 같은 행을 쓰면 남긴다.

    직접 등록하거나 자동 탐지한 소비자(이용 신청과 무관하게 있던 행)는 건드리지 않는다.
    """
    from app.change_mgmt.models import Consumer

    cid = grant.consumer_id
    grant.consumer_id = None
    if not cid:
        return
    others = (await session.execute(
        select(models.DatasetGrant.id).where(
            models.DatasetGrant.consumer_id == cid, models.DatasetGrant.id != grant.id,
            models.DatasetGrant.status.in_(schemas.LIVE_GRANT_STATUSES))
    )).first()
    consumer = await session.get(Consumer, cid)
    if others is None and consumer is not None and not consumer.auto_detected:
        await session.delete(consumer)
    await session.flush()


async def can_manage_grant(session: AsyncSession, user, grant: models.DatasetGrant, *, fulfill: bool = False) -> bool:
    """관리자 · 데이터셋 소유자는 이행 · 회수, 이행 담당(access.fulfill)은 이행 · 회수 확인만."""
    from app.catalog.dataset_owner import is_dataset_owner

    if user.is_admin or await is_dataset_owner(session, grant.dataset_id, user.username):
        return True
    if fulfill:
        from app.permissions.router import check_feature_granted

        return await check_feature_granted(session, user, "access.fulfill")
    return False


async def fulfill_grant(session: AsyncSession, grant: models.DatasetGrant, user, note: str | None) -> None:
    if grant.status != schemas.GrantStatus.PENDING_FULFILLMENT.value:
        raise AccessError(409, f"이행 대기 중인 권한만 이행 완료로 표시할 수 있습니다 (현재={grant.status}).")
    grant.status = schemas.GrantStatus.ACTIVE.value
    grant.fulfilled_by = user.username
    grant.fulfilled_at = datetime.now(timezone.utc)
    grant.fulfillment_note = (note or "").strip() or None
    names = await dataset_names(session, [grant.dataset_id])
    await notify(session, [grant.grantee],
                 f"{names.get(grant.dataset_id, '데이터셋')} 이용 권한이 준비되었습니다 — 이제 이용할 수 있습니다",
                 MY_GRANTS_LINK, grant.request_id or 0)
    await session.flush()


async def revoke_grant(session: AsyncSession, grant: models.DatasetGrant, user, reason: str, policy: AccessPolicy) -> None:
    if grant.status not in schemas.LIVE_GRANT_STATUSES:
        raise AccessError(409, f"이용 중 · 이행 대기 권한만 회수할 수 있습니다 (현재={grant.status}).")
    reason = (reason or "").strip()
    if not reason:
        raise AccessError(422, "회수 사유를 적어 주세요.")
    was_fulfilled = grant.status == schemas.GrantStatus.ACTIVE.value
    grant.status = schemas.GrantStatus.REVOKED.value
    grant.revoked_by = user.username
    grant.revoked_at = datetime.now(timezone.utc)
    grant.revoke_reason = reason
    if not was_fulfilled:          # 원천 권한을 준 적이 없으면 거둘 것도 없다
        grant.revoke_confirmed_by = "system"
        grant.revoke_confirmed_at = grant.revoked_at
    await release_consumer(session, grant)
    names = await dataset_names(session, [grant.dataset_id])
    dname = names.get(grant.dataset_id, "데이터셋")
    await notify(session, [grant.grantee], f"{dname} 이용 권한이 회수되었습니다 — {reason}", MY_GRANTS_LINK, grant.request_id or 0)
    if was_fulfilled:
        await notify(session, await fulfillers(session, grant.dataset_id, policy),
                     f"{dname} — {grant.grantee} 이용 권한 회수: 원천 시스템 권한을 거둬 주세요", FULFILL_LINK, grant.request_id or 0)
    await session.flush()


async def confirm_source_revoked(session: AsyncSession, grant: models.DatasetGrant, user) -> None:
    if grant.status not in (schemas.GrantStatus.EXPIRED.value, schemas.GrantStatus.REVOKED.value):
        raise AccessError(409, "만료 · 회수된 권한만 원천 권한 회수를 확인할 수 있습니다.")
    if grant.revoke_confirmed_at is not None:
        raise AccessError(409, "이미 원천 권한 회수를 확인했습니다.")
    grant.revoke_confirmed_by = user.username
    grant.revoke_confirmed_at = datetime.now(timezone.utc)
    await session.flush()


MY_GRANTS_LINK = "/portal/my/grants"


async def expire_and_notify(session: AsyncSession, policy: AccessPolicy, today: date | None = None) -> dict[str, int]:
    """만료 처리와 만료 예정 알림(하루 여러 번 돌아도 같은 알림을 두 번 보내지 않는다). 커밋은 호출자.

    - ``valid_until`` 이 지난 이용 중 · 이행 대기 권한 → EXPIRED, 소비자 정리, 이행 담당에게 원천 권한 회수 요청
    - 이용 중 권한이 7일 · 1일 안에 끝나면 이용자 · 소유자에게 만료 예정 알림(``expiry_notice`` D7 → D1)
    """
    today = today or _today()
    out = {"expired": 0, "d7": 0, "d1": 0}
    grants = (await session.execute(
        select(models.DatasetGrant).where(models.DatasetGrant.status.in_(schemas.LIVE_GRANT_STATUSES))
    )).scalars().all()
    for g in grants:
        names = await dataset_names(session, [g.dataset_id])
        dname = names.get(g.dataset_id, "데이터셋")
        if g.valid_until < today:
            was_fulfilled = g.status == schemas.GrantStatus.ACTIVE.value
            g.status = schemas.GrantStatus.EXPIRED.value
            if not was_fulfilled:
                g.revoke_confirmed_by = "system"
                g.revoke_confirmed_at = datetime.now(timezone.utc)
            await release_consumer(session, g)
            await notify(session, [g.grantee], f"{dname} 이용 권한이 만료되었습니다 — 계속 쓰려면 다시 신청하세요",
                         MY_GRANTS_LINK, g.request_id or 0)
            if was_fulfilled:
                await notify(session, await fulfillers(session, g.dataset_id, policy),
                             f"{dname} — {g.grantee} 이용 권한 만료: 원천 시스템 권한을 거둬 주세요", FULFILL_LINK, g.request_id or 0)
            out["expired"] += 1
            continue
        if g.status != schemas.GrantStatus.ACTIVE.value:
            continue
        left = (g.valid_until - today).days
        stage = "D1" if left <= 1 else ("D7" if left <= EXPIRING_DAYS else None)
        if stage and g.expiry_notice != stage and not (stage == "D7" and g.expiry_notice == "D1"):
            g.expiry_notice = stage
            await notify(session, [g.grantee, *await owner_usernames(session, g.dataset_id)],
                         f"{dname} — {g.grantee} 이용 권한이 {g.valid_until.isoformat()}에 끝납니다 (D-{left}). 계속 쓰려면 연장 신청하세요",
                         MY_GRANTS_LINK, g.request_id or 0)
            out["d1" if stage == "D1" else "d7"] += 1
    await session.flush()
    return out


async def managed_grants(session: AsyncSession, user, *, view: str, dataset_id: int | None = None) -> list[models.DatasetGrant]:
    """내가 관리하는 권한 — ``queue``: 이행 대기 + 원천 회수 확인 대기, ``holders``: 이용 중 · 이행 대기.

    관리자는 전체, 이행 담당(access.fulfill)은 queue 전체, 그 밖에는 내가 소유한 데이터셋만.
    """
    from sqlalchemy import and_, or_

    from app.catalog.dataset_owner import owned_dataset_ids
    from app.permissions.router import check_feature_granted

    stmt = select(models.DatasetGrant).order_by(models.DatasetGrant.id.desc()).limit(500)
    if view == "queue":
        stmt = stmt.where(or_(
            models.DatasetGrant.status == schemas.GrantStatus.PENDING_FULFILLMENT.value,
            and_(models.DatasetGrant.status.in_([schemas.GrantStatus.EXPIRED.value, schemas.GrantStatus.REVOKED.value]),
                 models.DatasetGrant.revoke_confirmed_at.is_(None))))
    else:
        stmt = stmt.where(models.DatasetGrant.status.in_(schemas.LIVE_GRANT_STATUSES))
    if dataset_id:
        stmt = stmt.where(models.DatasetGrant.dataset_id == dataset_id)
    see_all = user.is_admin or (view == "queue" and await check_feature_granted(session, user, "access.fulfill"))
    if not see_all:
        owned = await owned_dataset_ids(session, user.username)
        if not owned:
            return []
        stmt = stmt.where(models.DatasetGrant.dataset_id.in_(owned))
    return list((await session.execute(stmt)).scalars().all())


async def ledger(session: AsyncSession, *, dataset_id: int | None = None, grantee: str | None = None,
                 status: str | None = None, expiring_days: int | None = None, limit: int = 2000) -> list[models.DatasetGrant]:
    """이용 권한 대장 — 관리자 · access.ledger."""
    stmt = select(models.DatasetGrant).order_by(models.DatasetGrant.id.desc()).limit(limit)
    if dataset_id:
        stmt = stmt.where(models.DatasetGrant.dataset_id == dataset_id)
    if grantee:
        stmt = stmt.where(models.DatasetGrant.grantee == grantee.strip())
    if status:
        stmt = stmt.where(models.DatasetGrant.status.in_([s.strip().upper() for s in status.split(",") if s.strip()]))
    if expiring_days is not None:
        stmt = stmt.where(models.DatasetGrant.status.in_(schemas.LIVE_GRANT_STATUSES),
                          models.DatasetGrant.valid_until <= _today() + timedelta(days=expiring_days))
    return list((await session.execute(stmt)).scalars().all())


# ---------------------------------------------------------------------------
# 응답 만들기
# ---------------------------------------------------------------------------

def grant_response(g: models.DatasetGrant, names: dict[int, str] | None = None) -> schemas.GrantResponse:
    return schemas.GrantResponse(
        id=g.id, dataset_id=g.dataset_id, dataset_name=(names or {}).get(g.dataset_id), grantee=g.grantee,
        access_level=g.access_level, columns=_loads(g.columns, None), valid_from=g.valid_from, valid_until=g.valid_until,
        status=g.status, request_id=g.request_id, fulfilled_by=g.fulfilled_by, fulfilled_at=g.fulfilled_at,
        fulfillment_note=g.fulfillment_note, created_at=g.created_at, revoked_by=g.revoked_by, revoked_at=g.revoked_at,
        revoke_reason=g.revoke_reason, revoke_confirmed_by=g.revoke_confirmed_by, revoke_confirmed_at=g.revoke_confirmed_at)


def request_response(r: models.AccessRequest, steps: list[models.AccessApprovalStep],
                     names: dict[int, str] | None = None, department: str | None = None,
                     grant: models.DatasetGrant | None = None) -> schemas.AccessRequestResponse:
    cur = current_step(steps) if r.status == schemas.RequestStatus.APPROVING.value else None
    return schemas.AccessRequestResponse(
        id=r.id, req_code=r.req_code, dataset_id=r.dataset_id, dataset_name=(names or {}).get(r.dataset_id),
        requester=r.requester, requester_department=department, access_level=r.access_level,
        columns=_loads(r.columns, None), purpose=r.purpose, usage=r.usage, consumer_system=r.consumer_system,
        valid_from=r.valid_from, valid_until=r.valid_until, status=r.status, renew_of_grant_id=r.renew_of_grant_id,
        sensitivity_snapshot=r.sensitivity_snapshot, excluded_approvers=_loads(r.excluded_approvers, []),
        decided_at=r.decided_at, created_at=r.created_at,
        steps=[schemas.StepResponse(
            step_order=s.step_order, role=s.role, role_label=approvers.ROLE_LABEL.get(s.role, s.role),
            candidates=step_candidates(s), decision=s.decision, decided_by=s.decided_by, comment=s.comment,
            conditions=_loads(s.conditions, None), due_at=s.due_at, decided_at=s.decided_at) for s in steps],
        current_step=cur.step_order if cur else None,
        grant=grant_response(grant, names) if grant else None,
    )


async def departments(session: AsyncSession, usernames: list[str]) -> dict[str, str | None]:
    from app.usermgr.models import ArgusUser

    names = sorted(set(usernames))
    if not names:
        return {}
    rows = await session.execute(select(ArgusUser.username, ArgusUser.department).where(ArgusUser.username.in_(names)))
    return {u: d for u, d in rows.all()}


async def grant_of_request(session: AsyncSession, request_id: int) -> models.DatasetGrant | None:
    return (await session.execute(
        select(models.DatasetGrant).where(models.DatasetGrant.request_id == request_id).limit(1)
    )).scalars().first()
