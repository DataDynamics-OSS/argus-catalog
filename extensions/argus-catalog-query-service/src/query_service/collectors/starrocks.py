# SPDX-License-Identifier: Apache-2.0
"""StarRocks 쿼리 수집 — AuditPlugin 이벤트를 받아 즉시 저장(파싱 없음).

StarRocks 의 ``AuditPlugin``(QuerySender.java)이 쿼리 감사 이벤트를 ``/collector/starrocks/query`` 로
push 한다. native 입출력 메타데이터는 제공하지 않으므로(statement 위주), lineage/관계는 배치가
저장된 SQL 을 파싱해 처리한다. 이 모듈은 저장만 한다.
"""

import logging

from query_service.database import get_or_create, get_session
from query_service.collectors.models import StarRocksQueryHistory

logger = logging.getLogger(__name__)


def save_starrocks_query_event(event: dict) -> StarRocksQueryHistory:
    """수집된 StarRocks 쿼리 이벤트 한 건을 즉시 DB 에 저장한다(파싱 없음).

    ``event`` 는 AuditPlugin 이 보낸 JSON dict. ``query_id`` 단위 멱등 insert 로 재전송에 안전하다.
    """
    query_id = event.get("queryId", "")
    if not query_id:
        raise ValueError("queryId is required")

    logger.debug("StarRocks 쿼리 이벤트 수신: queryId=%s, state=%s, user=%s",
                 query_id, event.get("state"), event.get("user"))

    session = get_session()
    try:
        record, _created = get_or_create(
            session, StarRocksQueryHistory,
            defaults=dict(
                statement=event.get("query"),
                digest=event.get("digest"),                 # 쿼리 지문(정규화 해시)
                username=event.get("user"),
                authorized_user=event.get("authorizedUser"),
                client_ip=event.get("clientIp"),
                database=event.get("database"),
                catalog=event.get("catalog"),
                state=event.get("state"),                   # EOF/ERR/OK
                error_code=event.get("errorCode"),
                query_time_ms=event.get("queryTimeMs"),
                scan_rows=event.get("scanRows"),
                scan_bytes=event.get("scanBytes"),
                return_rows=event.get("returnRows"),
                cpu_cost_ns=event.get("cpuCostNs"),
                mem_cost_bytes=event.get("memCostBytes"),
                pending_time_ms=event.get("pendingTimeMs"),
                is_query=1 if event.get("isQuery") else 0,  # 1=조회성, 0=비조회성
                fe_ip=event.get("feIp"),
                event_timestamp=event.get("timestamp"),
                # 수집 플러그인은 ``platformId`` 키로 보낸다(구 계약). 둘 다 수용.
                datasource_id=event.get("datasourceId") or event.get("platformId"),
            ),
            query_id=query_id,
        )
        session.commit()
        session.refresh(record)
        logger.debug("StarRocks 쿼리 이력 저장: id=%d, queryId=%s, created=%s",
                     record.id, record.query_id, _created)
        return record
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
