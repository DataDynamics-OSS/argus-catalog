# SPDX-License-Identifier: Apache-2.0
"""StarRocks 쿼리 이력 수집기 — AuditPlugin 이벤트를 받아 저장한다."""

import logging

from sync.core.database import get_or_create, get_session
from sync.datasources.starrocks.models import StarRocksQueryHistory

logger = logging.getLogger(__name__)


def save_starrocks_query_event(event: dict) -> StarRocksQueryHistory:
    """StarRocks AuditPlugin 의 쿼리 이벤트를 저장한다(query_id 단위 멱등 insert).

    event dict 는 QuerySender.java 가 보내는 JSON 과 같다. 이미 같은 query_id 가 있으면 갱신하지 않는다.

    Raises:
        ValueError: queryId 가 없을 때(API 가 422 로 변환).
    """
    query_id = event.get("queryId", "")
    if not query_id:
        logger.warning("queryId 없는 StarRocks 이벤트 거절")
        raise ValueError("queryId is required")

    logger.debug("Received StarRocks query event: queryId=%s, state=%s, user=%s",
                 query_id, event.get("state"), event.get("user"))

    session = get_session()
    try:
        # query_id 단위 멱등 insert — AuditPlugin 재전송 시 중복/충돌 방지.
        record, _created = get_or_create(
            session, StarRocksQueryHistory,
            defaults=dict(
                statement=event.get("query"),
                digest=event.get("digest"),
                username=event.get("user"),
                authorized_user=event.get("authorizedUser"),
                client_ip=event.get("clientIp"),
                database=event.get("database"),
                catalog=event.get("catalog"),
                state=event.get("state"),
                error_code=event.get("errorCode"),
                query_time_ms=event.get("queryTimeMs"),
                scan_rows=event.get("scanRows"),
                scan_bytes=event.get("scanBytes"),
                return_rows=event.get("returnRows"),
                cpu_cost_ns=event.get("cpuCostNs"),
                mem_cost_bytes=event.get("memCostBytes"),
                pending_time_ms=event.get("pendingTimeMs"),
                is_query=1 if event.get("isQuery") else 0,
                fe_ip=event.get("feIp"),
                event_timestamp=event.get("timestamp"),
                # 수집 플러그인은 ``platformId`` 키로 보낸다(구 계약). 둘 다 수용.
                datasource_id=event.get("datasourceId") or event.get("platformId"),
            ),
            query_id=query_id,
        )
        session.commit()
        session.refresh(record)
        return record
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
