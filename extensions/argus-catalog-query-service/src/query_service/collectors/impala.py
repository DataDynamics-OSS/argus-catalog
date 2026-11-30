# SPDX-License-Identifier: Apache-2.0
"""Impala 쿼리 수집 — Java Agent 이벤트를 받아 즉시 저장(파싱 없음).

Impala 에는 Hive 같은 표준 audit hook 이 없어, ASM 바이트코드 계측 기반 **Java Agent**가
impalad 프로세스에 부착되어 쿼리 실행 정보를 ``/collector/impala/query`` 로 push 한다.
이 모듈은 저장만 하며, lineage/관계는 배치가 ``query_history`` 를 읽어 처리한다.
(Cloudera Manager API 를 폴링하는 pull 수집 경로는 ``impala_cm`` 참고.)

**수집 경로 중복(CM 폴러 + Java Agent 동시 운영)**: 두 경로가 같은 쿼리를 서로 다른 query_id 로
저장하면 이력이 2건이 되고 관계 analyzer 의 join_count 가 두 배가 된다. 그래서:

- Agent 가 Impala 실제 query id(``TQueryCtx.query_id`` → ``hi:lo`` 16진, CM ``queryId`` 와 같은 형식)를
  ``queryId`` 로 보내면 그것을 그대로 쓴다 — 두 경로가 같은 UNIQUE query_id 로 자연 병합된다(권장).
- 구 Agent(``queryId`` 없음)는 결정적 ``agent-<hash>`` id 를 쓰며, 이때만 보수적 휴리스틱 병합
  (``find_cross_source_duplicate``: 같은 datasource·같은 SQL·같은 사용자·시작시각 ±5초)을 한다.
  운영 권장은 **플랫폼당 수집 경로 하나**(README 참고).
"""

import hashlib
import logging
from datetime import datetime, timedelta, timezone

from pydantic import AliasChoices, BaseModel, Field

from query_service.config import settings
from query_service.database import get_or_create, get_session
from query_service.collectors.models import ImpalaQueryHistory

logger = logging.getLogger(__name__)

# 구 Agent(실제 query id 없음)가 만드는 결정적 id 접두어. Impala 실제 id(``hi:lo`` 16진)와 겹치지 않는다.
AGENT_ID_PREFIX = "agent-"

# Agent 는 계획 단계(``createExecRequest``)에서 캡처하므로 실행 결과(성공/실패)를 모른다 — "FINISHED" 로
# 단정하지 않고 "PLANNED" 로 저장한다. CM 폴러가 같은 쿼리를 수집하면 CM 의 실제 상태로 덮어쓴다
# (``impala_cm._save_queries``). lineage 배치는 PLANNED 를 처리 대상으로 본다(Agent 단독 운영 시 종전과 동일).
AGENT_PLANNED_STATE = "PLANNED"

# CM 폴러 ↔ 구 Agent 동일 쿼리 판정 시작시각 허용 오차. Agent 시각은 계획(createExecRequest) 진입,
# CM 시각은 쿼리 등록 시점이라 같은 coordinator 에서 보통 1초 이내로 차이 난다.
_MERGE_WINDOW = timedelta(seconds=5)


def _as_utc(value: datetime) -> datetime:
    """naive datetime 을 UTC 로 간주해 tz 를 붙인다.

    DB 에 따라 naive 로 돌아온다(sqlite/MariaDB) — 저장 시 UTC 였으므로 UTC 로 간주.
    """
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def find_cross_source_duplicate(session, *, from_agent: bool, datasource_id, statement,
                                username, start_time):
    """다른 수집 경로가 이미 저장한 **같은 쿼리** 행을 찾는다(없으면 None).

    ``from_agent=True`` 면 구 Agent 행(``agent-*``)을, False 면 CM 행(실제 id)을 찾는다.
    보수적 판정 — datasource 동일, SQL 원문(앞뒤 공백 무시) 동일, 사용자 동일(둘 다 있을 때),
    시작시각 ±``_MERGE_WINDOW``. 후보가 여럿이면 시각이 가장 가까운 것. 같은 SQL 을 몇 초 안에
    여러 번 실행한 경우엔 경로별 행 수가 같으면 1:1 로 짝지어지므로 과소 집계는 없다.
    """
    if not statement or start_time is None:
        return None
    m = ImpalaQueryHistory
    ds_cond = m.datasource_id == datasource_id if datasource_id else m.datasource_id.is_(None)
    is_agent = m.query_id.like(AGENT_ID_PREFIX + "%")
    rows = (
        session.query(m)
        .filter(ds_cond,
                m.start_time.between(start_time - _MERGE_WINDOW, start_time + _MERGE_WINDOW),
                is_agent if from_agent else ~is_agent)
        .limit(50)
        .all()
    )
    want = statement.strip()
    best = None
    for row in rows:
        if (row.statement or "").strip() != want:
            continue
        if username and row.username and row.username != username:
            continue
        if row.start_time is None:
            continue
        gap = abs(_as_utc(row.start_time) - _as_utc(start_time))
        if best is None or gap < best[0]:
            best = (gap, row)
    return best[1] if best else None


class ImpalaQueryEvent(BaseModel):
    """Impala Java Agent(ASM 계측, QuerySender.java)가 보내는 쿼리 이벤트 페이로드."""

    timestamp: int | None = None        # 쿼리 시작 시각(epoch ms)
    query: str | None = None            # SQL 원문
    plan: str | None = None             # 실행 계획(있을 때)
    connectedUser: str | None = None    # 인증된 접속 사용자(session.connected_user)
    delegateUser: str | None = None     # 위임/프록시 사용자(session.delegated_user)
    effectiveUser: str | None = None    # 유효 사용자(TSessionStateUtil.getEffectiveUser())
    # Impala 실제 query id(``TQueryCtx.query_id`` 를 ``%016x:%016x`` 로). 보내는 Agent 면 CM 과 같은 id.
    queryId: str | None = None
    # 카탈로그 datasource 식별자. 수집 hook/agent 4종은 ``platformId`` 키로 보내므로 둘 다 받는다.
    datasourceId: str | None = Field(
        default=None, validation_alias=AliasChoices("datasourceId", "platformId"))


def save_impala_query_event(event: ImpalaQueryEvent) -> ImpalaQueryHistory:
    """수집된 Impala 쿼리 이벤트 한 건을 즉시 DB 에 저장한다(파싱 없음).

    query_id: Agent 가 ``queryId``(Impala 실제 id)를 주면 그것을 쓴다 — CM 폴러와 같은 id 라 중복 저장이
    없다. 구 Agent 는 이벤트 내용으로 **결정적** id 를 만든다 — ``(timestamp|query|user|datasource)``
    해시(재전송 시 같은 id → 멱등). 이때 CM 폴러가 켜져 있으면 CM 이 이미 저장한 같은 쿼리를 찾아
    새 행을 만들지 않는다(``find_cross_source_duplicate``).
    """
    logger.debug("Impala 쿼리 이벤트 수신: connected=%s, delegate=%s, effective=%s, datasource=%s",
                 event.connectedUser, event.delegateUser, event.effectiveUser, event.datasourceId)

    effective_user = event.effectiveUser or event.connectedUser or ""
    basis = "|".join([
        str(event.timestamp or ""),
        event.query or "",
        effective_user,
        event.datasourceId or "",
    ])
    real_id = (event.queryId or "").strip()
    query_id = real_id or AGENT_ID_PREFIX + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]

    start_time = None
    if event.timestamp:
        # epoch ms → UTC datetime
        start_time = datetime.fromtimestamp(event.timestamp / 1000, tz=timezone.utc)

    session = get_session()
    try:
        if not real_id and settings.impala_cm_enabled:
            dup = session.query(ImpalaQueryHistory).filter_by(query_id=query_id).first()
            if dup is None:
                dup = find_cross_source_duplicate(
                    session, from_agent=False, datasource_id=event.datasourceId,
                    statement=event.query, username=effective_user or None, start_time=start_time,
                )
                if dup is not None:
                    logger.debug("Impala Agent 이벤트가 CM 수집 행(queryId=%s)과 같은 쿼리 — 저장 생략",
                                 dup.query_id)
                    return dup
        record, _created = get_or_create(
            session, ImpalaQueryHistory,
            defaults=dict(
                query_type="QUERY",
                query_state=AGENT_PLANNED_STATE,
                statement=event.query,
                plan=event.plan,
                username=event.effectiveUser or event.connectedUser,
                connected_user=event.connectedUser,
                delegate_user=event.delegateUser,
                start_time=start_time,
                datasource_id=event.datasourceId,
            ),
            query_id=query_id,
        )
        session.commit()
        session.refresh(record)
        logger.debug("Impala 쿼리 이력 저장: id=%d, queryId=%s, user=%s",
                     record.id, record.query_id, record.username)
        return record
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
