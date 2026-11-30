# SPDX-License-Identifier: Apache-2.0
"""Impala 쿼리 이력 수집기 — Java Agent 가 보낸 이벤트를 받아 저장한다."""

import hashlib
import logging
from datetime import datetime, timezone

from pydantic import AliasChoices, BaseModel, Field

from sync.core.database import get_or_create, get_session
from sync.datasources.impala.models import ImpalaQueryHistory

logger = logging.getLogger(__name__)

# Agent 이벤트의 query_state — 계획 단계 캡처라 실행 성공 여부를 모른다(query-service 와 같은 값).
AGENT_PLANNED_STATE = "PLANNED"


class ImpalaQueryEvent(BaseModel):
    """Impala Java Agent(ASM 계측)가 보내는 쿼리 이벤트.

    필드는 QuerySender.java 가 보내는 JSON 과 같다:
    - queryId: Impala 실제 쿼리 ID(신 Agent 만, 없으면 내용 해시로 대체)
    - timestamp: query start time (epoch millis)
    - query: SQL query text
    - plan: query execution plan (may be null)
    - connectedUser: authenticated user (session.connected_user)
    - delegateUser: delegated/proxy user (session.delegated_user, may be null)
    - effectiveUser: resolved effective user (TSessionStateUtil.getEffectiveUser)
    - datasourceId: Argus Catalog datasource ID
    """

    # Impala 실제 쿼리 ID(``TQueryCtx.query_id`` → ``hi:lo`` 16진, CM ``queryId`` 와 같은 형식). 신 Agent 만 보냄.
    queryId: str | None = None
    timestamp: int | None = None
    query: str | None = None
    plan: str | None = None
    connectedUser: str | None = None   # session.connected_user
    delegateUser: str | None = None    # session.delegated_user
    effectiveUser: str | None = None   # TSessionStateUtil.getEffectiveUser()
    # 카탈로그 datasource 식별자. 수집 hook/agent 4종은 ``platformId`` 키로 보내므로 둘 다 받는다.
    datasourceId: str | None = Field(
        default=None, validation_alias=AliasChoices("datasourceId", "platformId"))


def save_impala_query_event(event: ImpalaQueryEvent) -> ImpalaQueryHistory:
    """Java Agent 의 Impala 쿼리 이벤트 하나를 저장한다(query_id 단위 멱등). 저장된 행을 반환.

    이미 같은 query_id 행이 있으면 갱신하지 않고 그대로 돌려준다.
    """
    logger.debug("Received Impala query event: connected=%s, delegate=%s, effective=%s, datasource=%s",
                 event.connectedUser, event.delegateUser, event.effectiveUser, event.datasourceId)

    # 신 Agent 는 Impala 실제 query ID 를 보낸다 — CM 수집기와 같은 id 라 같은 행으로 병합된다.
    # 구 Agent(ID 없음)는 이벤트 내용으로 **결정적** id 를 만든다: (timestamp|statement|user|datasource)
    # 해시 → 동일 이벤트 재전송 시 같은 id 로 dedup.
    effective_user = event.effectiveUser or event.connectedUser or ""
    if event.queryId and event.queryId.strip():
        query_id = event.queryId.strip()[:256]
    else:
        basis = "|".join([
            str(event.timestamp or ""),
            event.query or "",
            effective_user,
            event.datasourceId or "",
        ])
        query_id = "agent-" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]
        logger.debug("Agent 이벤트에 queryId 없음 — 내용 해시 id 사용: query_id=%s", query_id)

    start_time = None
    if event.timestamp:
        start_time = datetime.fromtimestamp(event.timestamp / 1000, tz=timezone.utc)

    session = get_session()
    try:
        record, _created = get_or_create(
            session, ImpalaQueryHistory,
            defaults=dict(
                query_type="QUERY",
                # Agent 는 계획 시점(createExecRequest)에 캡처하므로 실행 결과를 모른다 — CM 수집분이
                # 같은 queryId 로 오면 실제 상태(FINISHED/EXCEPTION)로 덮어쓴다(collector._save_queries).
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
        logger.debug("Saved Impala query history: id=%d, queryId=%s, user=%s",
                     record.id, record.query_id, record.username)
        return record
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
