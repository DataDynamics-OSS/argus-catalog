# SPDX-License-Identifier: Apache-2.0
"""Trino 쿼리 수집 — EventListener 플러그인 이벤트를 받아 즉시 저장(파싱 없음).

Trino 의 ``EventListener`` 플러그인(QueryAuditListener.java)이 쿼리 완료 시 풍부한 메타데이터를
``/collector/trino/query`` 로 push 한다. 특히 Trino 는 **native 입출력 메타데이터**(컬럼 단위 포함)를
직접 제공하므로 ``inputs_json``/``output_json`` 으로 그대로 저장한다 — 배치 write-lineage 가 SQL 파싱
없이 이 권위 데이터를 사용한다.
"""

import json
import logging
from datetime import datetime, timezone

from query_service.database import get_or_create, get_session
from query_service.collectors.models import TrinoQueryHistory

logger = logging.getLogger(__name__)


def save_trino_query_event(event: dict) -> TrinoQueryHistory:
    """수집된 Trino 쿼리 이벤트 한 건을 즉시 DB 에 저장한다(파싱 없음).

    ``event`` 는 EventListener 가 보낸 JSON dict. ``query_id`` 단위 멱등 insert 로 재전송에 안전하다.
    입력 목록(``inputs``)과 출력(``output``)은 JSON 문자열로 직렬화해 보존한다.
    """
    query_id = event.get("queryId", "")
    if not query_id:
        raise ValueError("queryId is required")

    logger.debug("Trino 쿼리 이벤트 수신: queryId=%s, state=%s, user=%s",
                 query_id, event.get("queryState"), event.get("user"))

    # native 입출력(컬럼 포함)을 JSON 문자열로 저장 — 배치 write-lineage 가 파싱 없이 사용.
    inputs_json = json.dumps(event.get("inputs", []))
    output_json = json.dumps(event.get("output")) if event.get("output") else None

    # 실패 정보(있을 때)
    failure = event.get("failureInfo")
    error_code = failure.get("errorCode") if failure else None
    error_message = failure.get("failureMessage") if failure else None

    session = get_session()
    try:
        record, _created = get_or_create(
            session, TrinoQueryHistory,
            defaults=dict(
                query_state=event.get("queryState"),
                query_type=event.get("queryType"),
                statement=event.get("query"),
                plan=event.get("plan"),
                username=event.get("user"),
                principal=event.get("principal"),
                source=event.get("source"),
                catalog=event.get("catalog"),
                schema=event.get("schema"),
                remote_client_address=event.get("remoteClientAddress"),
                create_time=_parse_epoch(event.get("createTime")),
                execution_start_time=_parse_epoch(event.get("executionStartTime")),
                end_time=_parse_epoch(event.get("endTime")),
                wall_time_ms=event.get("wallTimeMs"),
                cpu_time_ms=event.get("cpuTimeMs"),
                physical_input_bytes=event.get("physicalInputBytes"),
                physical_input_rows=event.get("physicalInputRows"),
                output_bytes=event.get("outputBytes"),
                output_rows=event.get("outputRows"),
                peak_memory_bytes=event.get("peakMemoryBytes"),
                error_code=error_code,
                error_message=error_message,
                inputs_json=inputs_json,
                output_json=output_json,
                # 수집 플러그인은 ``platformId`` 키로 보낸다(구 계약). 둘 다 수용.
                datasource_id=event.get("datasourceId") or event.get("platformId"),
            ),
            query_id=query_id,
        )
        session.commit()
        session.refresh(record)
        logger.debug("Trino 쿼리 이력 저장: id=%d, queryId=%s, created=%s",
                     record.id, record.query_id, _created)
        return record
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _parse_epoch(value) -> datetime | None:
    """epoch ms 값을 UTC datetime 으로. 변환 실패면 None."""
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)
    except (ValueError, TypeError, OSError):
        return None
