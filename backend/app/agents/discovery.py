# SPDX-License-Identifier: Apache-2.0
"""미등록 에이전트 발견.

실행 환경(Execution Plane)이 카탈로그에 없는 이름으로 호출 기록(``/invocations``)·정책 판정 기록(``/hook-events``)을
보내면 지금처럼 404 를 돌려주되, 이름별로 발견 기록(``catalog_ai_agent_discoveries``)에 모은다. 관리 화면에서
'미등록 에이전트'로 보여 주고, 초안 에이전트로 등록하거나 무시할 수 있다.

설계: design/ai-agent-bulk-registration-design.md §5

남용 방지
- 이름 형식 제한(영문·숫자로 시작, 영문·숫자·점·하이픈·밑줄, 최대 255자) — 어긋나면 기록하지 않는다.
- 최근 24시간 동안 새로 기록되는 이름 수 상한(``MAX_NEW_PER_DAY``). 이미 있는 이름의 횟수 갱신은 상한과 무관.
- 기록 실패는 호출 응답(404)에 영향을 주지 않는다.
"""

from __future__ import annotations

import datetime as _dt
import logging
import re

from sqlalchemy import func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import AIAgent, AIAgentDiscovery
from app.agents.schemas import (
    AIAgentDiscoveryRegister,
    AIAgentDiscoveryResponse,
    AIAgentSummary,
    PaginatedAIAgentDiscoveries,
)
from app.core.sql import LIKE_ESCAPE, like_contains
from app.core.urn import agent_urn

logger = logging.getLogger(__name__)

# 영문·숫자로 시작, 이후 영문·숫자·점·하이픈·밑줄, 전체 1~255자
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")
MAX_NEW_PER_DAY = 1000
SOURCES = ("invocation", "hook_event")
STATUSES = ("new", "ignored", "registered")


def missing_required(owner_email: str | None, department: str | None, category: str | None) -> str | None:
    """새 에이전트 필수 항목(소유자 이메일·부서·분류) 검사 — 문제 있으면 사유, 없으면 None.

    화면 등록(``POST /ai-agents``)과 발견 기록 등록이 같은 규칙을 쓴다.
    """
    missing = [label for label, v in (("소유자 이메일(owner_email)", owner_email),
                                      ("부서(department)", department), ("분류(category)", category))
               if not (v and v.strip())]
    if missing:
        return f"필수 항목이 비어 있습니다: {', '.join(missing)}"
    if "@" not in owner_email:
        return "소유자는 이메일 형식이어야 합니다."
    return None


class RequiredFieldsError(ValueError):
    """새로 만들 에이전트의 필수 항목이 비었거나 형식이 틀림 → HTTP 422."""


class DiscoveryStateError(ValueError):
    """현재 상태에서 할 수 없는 처리 — HTTP 409."""


def _now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


async def record(
    session: AsyncSession, name: str, source: str, reported_by: str | None, consumer: str | None = None,
) -> bool:
    """없는 이름으로 들어온 기록을 발견 기록에 반영한다. 기록했으면 True.

    호출한 쪽의 세션을 그대로 쓰며 여기서 커밋한다. 오류는 삼키고 로그만 남긴다(호출 응답은 계속 404).
    """
    if source not in SOURCES or not NAME_PATTERN.match(name or ""):
        logger.warning("미등록 에이전트 기록 건너뜀(형식 불일치): %r", (name or "")[:80])
        return False
    for attempt in range(DEADLOCK_RETRIES + 1):
        try:
            return await _record(session, name, source, reported_by, consumer)
        except OperationalError as e:
            await session.rollback()
            if attempt < DEADLOCK_RETRIES and _is_deadlock(e):
                # MariaDB/InnoDB 는 같은 새 이름의 INSERT … ON DUPLICATE KEY UPDATE 가 동시에 오면 교착으로 한쪽을 되돌린다 — 다시 시도
                logger.debug("미등록 에이전트 기록 교착 — 다시 시도(%d): %s", attempt + 1, name)
                continue
            logger.exception("미등록 에이전트 기록 실패: %s", name)
            return False
        except Exception:
            await session.rollback()
            logger.exception("미등록 에이전트 기록 실패: %s", name)
            return False
    return False


DEADLOCK_RETRIES = 3  # 교착(동시 첫 기록)으로 되돌려졌을 때 다시 시도하는 횟수


def _is_deadlock(e: OperationalError) -> bool:
    """MySQL/MariaDB 1213(교착) · 1205(잠금 대기 초과), PostgreSQL 40P01(교착)."""
    orig = getattr(e, "orig", None)
    code = getattr(orig, "args", [None])[0] if orig is not None else None
    return code in (1213, 1205) or getattr(orig, "sqlstate", None) == "40P01" or "deadlock" in str(e).lower()


def _insert_or_count(dialect: str, values: dict):
    """새 이름이면 행을 넣고, 동시에 다른 요청이 먼저 넣었으면 그 행의 횟수에 더하는 INSERT 문(원자적)."""
    table = AIAgentDiscovery.__table__
    add = ("seen_count", "invocation_count", "hook_event_count")
    if dialect in ("mysql", "mariadb"):
        from sqlalchemy.dialects.mysql import insert as my_insert

        stmt = my_insert(table).values(**values)
        new = stmt.inserted
        sets = {c: table.c[c] + new[c] for c in add}
        sets.update(last_seen_at=new.last_seen_at, reported_by=new.reported_by,
                    last_consumer=func.coalesce(new.last_consumer, table.c.last_consumer))
        return stmt.on_duplicate_key_update(sets)
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as lite_insert

        stmt = lite_insert(table).values(**values)
    else:
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        stmt = pg_insert(table).values(**values)
    new = stmt.excluded
    sets = {c: table.c[c] + new[c] for c in add}
    sets.update(last_seen_at=new.last_seen_at, reported_by=new.reported_by,
                last_consumer=func.coalesce(new.last_consumer, table.c.last_consumer))
    return stmt.on_conflict_do_update(index_elements=["name"], set_=sets)


async def _record(session, name, source, reported_by, consumer) -> bool:
    """발견 기록 반영 본체 — 횟수는 DB 에서 원자적으로 더한다(동시 요청에도 유실 없음).

    1) 이미 있는 이름: 등록했던 에이전트가 삭제된 행이면 처리 전으로 되돌리고, 횟수·마지막 시각을 UPDATE 로 더한다.
    2) 없는 이름: 24시간 상한을 검사한 뒤 INSERT … ON CONFLICT(이름) DO UPDATE — 같은 이름이 동시에 처음 들어와도
       한쪽은 넣고 다른 쪽은 더한다.
    """
    from app.agents.metering import _dialect

    d = AIAgentDiscovery
    now = _now()
    inv, hook = (1, 0) if source == "invocation" else (0, 1)
    last_consumer = consumer[:200] if consumer else None
    # 등록했던 에이전트가 삭제된 뒤 다시 들어오면 처리 전으로 되돌린다(FK 가 agent_id 를 NULL 로 바꾸지만, 바꾸지
    # 않는 DB 설정도 있어 에이전트가 있는지도 본다)
    agent_gone = d.agent_id.is_(None) | ~select(AIAgent.id).where(AIAgent.id == d.agent_id).exists()
    reset = await session.execute(
        update(d).where(d.name == name, d.status == "registered", agent_gone)
        .values(status="new", agent_id=None, status_changed_by=None, status_changed_at=now)
        .execution_options(synchronize_session=False)
    )
    if reset.rowcount:
        logger.info("미등록 에이전트 재발견(등록 에이전트 삭제됨) — 처리 전으로 되돌림: %s", name)
    values = dict(last_seen_at=now, reported_by=reported_by)
    if last_consumer:
        values["last_consumer"] = last_consumer
    res = await session.execute(
        update(d).where(d.name == name).values(
            seen_count=d.seen_count + 1, invocation_count=d.invocation_count + inv,
            hook_event_count=d.hook_event_count + hook, **values,
        ).execution_options(synchronize_session=False)
    )
    if not res.rowcount:
        since = now - _dt.timedelta(hours=24)
        recent = await session.scalar(select(func.count(d.id)).where(d.first_seen_at >= since)) or 0
        if recent >= MAX_NEW_PER_DAY:
            await session.rollback()
            logger.warning("미등록 에이전트 기록 상한 도달(24시간 %d건) — 건너뜀: %s (보낸 계정 %s)",
                           recent, name, reported_by)
            return False
        await session.execute(_insert_or_count(_dialect(session), dict(
            name=name, first_seen_at=now, last_seen_at=now, seen_count=1, invocation_count=inv,
            hook_event_count=hook, reported_by=reported_by, last_consumer=last_consumer, status="new",
        )))
        logger.info("미등록 에이전트 발견: %s (출처 %s, 보낸 계정 %s)", name, source, reported_by)
    await session.commit()
    logger.debug("미등록 에이전트 기록 갱신: %s (출처 %s)", name, source)
    return True


async def mark_registered(session: AsyncSession, name: str, agent_id: int, by: str | None) -> None:
    """에이전트가 생성될 때(화면·정의 파일·발견 등록) 같은 이름의 발견 기록을 '등록됨'으로. 커밋은 호출한 쪽."""
    row = (await session.execute(select(AIAgentDiscovery).where(AIAgentDiscovery.name == name))).scalars().first()
    if row is not None and row.status != "registered":
        row.status, row.agent_id, row.status_changed_by, row.status_changed_at = "registered", agent_id, by, _now()
        logger.info("발견 기록을 등록됨으로 표시: %s (agent_id=%d)", name, agent_id)


async def list_discoveries(
    session: AsyncSession, status: str | None = "new", search: str | None = None, page: int = 1, page_size: int = 20,
) -> PaginatedAIAgentDiscoveries:
    """발견 기록 목록(마지막 발견 시각 내림차순). 등록된 기록은 연결된 에이전트 이름을 붙인다."""
    base = select(AIAgentDiscovery)
    if status:
        base = base.where(AIAgentDiscovery.status == status)
    if search:
        base = base.where(AIAgentDiscovery.name.ilike(like_contains(search), escape=LIKE_ESCAPE))
    total = await session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = (await session.execute(
        base.order_by(AIAgentDiscovery.last_seen_at.desc(), AIAgentDiscovery.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()
    names = {}
    ids = [r.agent_id for r in rows if r.agent_id]
    if ids:
        names = dict((await session.execute(select(AIAgent.id, AIAgent.name).where(AIAgent.id.in_(ids)))).all())
    items = []
    for r in rows:
        item = AIAgentDiscoveryResponse.model_validate(r)
        item.agent_name = names.get(r.agent_id)
        items.append(item)
    return PaginatedAIAgentDiscoveries(items=items, total=total, page=page, page_size=page_size)


async def count_new(session: AsyncSession) -> int:
    """처리 전(new) 발견 기록 수 — 대시보드 지표용."""
    return await session.scalar(
        select(func.count(AIAgentDiscovery.id)).where(AIAgentDiscovery.status == "new")
    ) or 0


async def _get(session: AsyncSession, discovery_id: int) -> AIAgentDiscovery | None:
    return await session.get(AIAgentDiscovery, discovery_id)


async def register(
    session: AsyncSession, discovery_id: int, user, req: AIAgentDiscoveryRegister | None = None,
) -> tuple[AIAgentDiscovery, AIAgentSummary] | None:
    """발견 기록으로 초안(draft) 에이전트를 만든다. 같은 이름이 이미 있으면 그 에이전트에 연결만 한다.

    새로 만들 때는 소유자 이메일·부서·분류가 필수(화면 등록과 같은 규칙). 소유자·부서는 비우면
    로그인 사용자 값으로 채운다. 없는 기록이면 None, 이미 등록됨이면 ``DiscoveryStateError``,
    필수 항목이 비면 ``RequiredFieldsError``.
    """
    row = await _get(session, discovery_id)
    if row is None:
        return None
    if row.status == "registered" and row.agent_id and await session.get(AIAgent, row.agent_id):
        raise DiscoveryStateError(f"'{row.name}' 은(는) 이미 등록되었습니다.")
    agent = (await session.execute(select(AIAgent).where(AIAgent.name == row.name))).scalars().first()
    created = agent is None
    if created:
        from app.agents.views import _department_of

        req = req or AIAgentDiscoveryRegister()
        owner = (req.owner_email or "").strip() or (user.email or "")
        dept = (req.department or "").strip() or await _department_of(session, user)
        category = (req.category or "").strip()
        problem = missing_required(owner, dept, category)
        if problem:
            raise RequiredFieldsError(problem)
        agent = AIAgent(
            name=row.name, urn=agent_urn(row.name), status="draft", version="0.1.0",
            owner_email=owner, department=dept, category=category,
            created_by=user.username, updated_by=user.username,
            managed_by="discovered", usage_count=0, is_multi_agent=False, streaming=False, hitl_required=False,
            description=f"실행 기록에서 발견된 에이전트 — {row.first_seen_at:%Y-%m-%d} 처음 발견, {row.seen_count}회 기록",
        )
        session.add(agent)
        await session.flush()
    row.status, row.agent_id, row.status_changed_by, row.status_changed_at = "registered", agent.id, user.username, _now()
    await session.commit()
    await session.refresh(agent)
    logger.info("미등록 에이전트 %s: %s (요청자 %s)", "등록" if created else "기존 에이전트에 연결", row.name, user.username)
    if created:
        from app.embedding.service import embed_entity_background

        await embed_entity_background("ai_agent", agent.id)
    return row, AIAgentSummary.model_validate(agent)


async def set_status(session: AsyncSession, discovery_id: int, status: str, user) -> AIAgentDiscovery | None:
    """무시(new→ignored) 또는 되돌리기(ignored→new). 등록된 기록은 바꿀 수 없다."""
    row = await _get(session, discovery_id)
    if row is None:
        return None
    if row.status == "registered":
        raise DiscoveryStateError(f"'{row.name}' 은(는) 이미 등록되어 상태를 바꿀 수 없습니다.")
    if row.status != status:
        row.status, row.status_changed_by, row.status_changed_at = status, user.username, _now()
        await session.commit()
        logger.info("미등록 에이전트 상태 변경: %s → %s (요청자 %s)", row.name, status, user.username)
    return row
