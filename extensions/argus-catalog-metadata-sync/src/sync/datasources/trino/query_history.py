# SPDX-License-Identifier: Apache-2.0
"""Trino 쿼리 이력 수집기 — EventListener 플러그인 이벤트를 저장하고 네이티브 I/O 메타로 lineage 를 만든다."""

import json
import logging
from datetime import datetime, timezone

from sync.core.database import get_or_create, get_session
from sync.datasources.trino.models import TrinoQueryHistory

logger = logging.getLogger(__name__)


def save_trino_query_event(event: dict) -> TrinoQueryHistory:
    """Trino EventListener 의 쿼리 이벤트를 저장한다(query_id 단위 멱등 insert).

    event dict 는 QueryAuditListener.java 가 보내는 JSON 과 같다: queryId, query, queryState,
    queryType, user, principal, source, catalog, schema, inputs(list), output(dict), plan,
    시간 필드, failureInfo, datasourceId(또는 platformId). 이미 같은 query_id 가 있으면 갱신하지 않는다.

    Raises:
        ValueError: queryId 가 없을 때(API 가 422 로 변환).
    """
    query_id = event.get("queryId", "")
    if not query_id:
        logger.warning("queryId 없는 Trino 이벤트 거절")
        raise ValueError("queryId is required")

    logger.debug("Received Trino query event: queryId=%s, state=%s, user=%s",
                 query_id, event.get("queryState"), event.get("user"))

    # Serialize input/output for storage
    inputs_json = json.dumps(event.get("inputs", []))
    output_json = json.dumps(event.get("output")) if event.get("output") else None

    # Error info
    failure = event.get("failureInfo")
    error_code = failure.get("errorCode") if failure else None
    error_message = failure.get("failureMessage") if failure else None

    session = get_session()
    try:
        # query_id 단위 멱등 insert — EventListener 재전송 시 중복/충돌 방지.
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
        return record
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def save_trino_lineage(record: TrinoQueryHistory) -> int:
    """Trino 네이티브 입출력 메타데이터에서 lineage 를 추출해 저장한다.

    Returns:
        테이블 엣지 수(입력 소스 테이블 수). 메타 없음·JSON 오류·저장 실패면 0(예외는 삼킨다).

    테이블 엣지는 Trino 가 해소한 inputs × output 을 그대로 쓴다. 컬럼 매핑은 리스너의
    ``output.columnLineage``(출력 컬럼별 소스 컬럼)를 쓰고, 이 필드가 없는 구 리스너 이벤트는
    SQL 파서의 column lineage 로 대체한다. ``inputs[].columns`` 는 "읽은" 컬럼(WHERE/JOIN 전용 포함)
    이라 출력 컬럼과의 대응을 알 수 없으므로 매핑을 지어내지 않는다.
    """
    from sync.datasources.hive.lineage_service import (
        _parser,
        _save_column_lineage,
        get_or_create_column_lineage,
        get_or_create_query_lineage,
    )

    if not record.inputs_json or not record.output_json:
        return 0

    try:
        inputs = json.loads(record.inputs_json)
        output = json.loads(record.output_json)
    except (json.JSONDecodeError, TypeError) as e:
        logger.warning("Trino lineage 입출력 JSON 파싱 실패: query_id=%s error=%s",
                       record.query_id, e)
        return 0

    if not inputs or not isinstance(output, dict):
        return 0

    target_table = f"{output.get('schema', '')}.{output.get('table', '')}"

    session = get_session()
    try:
        ql_by_source: dict = {}
        for inp in inputs:
            source_table = f"{inp.get('schema', '')}.{inp.get('table', '')}"
            if source_table in ql_by_source:
                continue
            ql = get_or_create_query_lineage(
                session, record.id, source_table, target_table,
            )
            if ql is not None:
                ql_by_source[source_table] = ql
        count = len(ql_by_source)

        col_lineage = output.get("columnLineage")
        if count and isinstance(col_lineage, list):
            # 리스너가 보낸 출력 컬럼별 소스 컬럼(별칭·표현식 반영). Trino 는 변환 종류를 주지 않으므로
            # 소스 1개면 DIRECT, 여러 개면 EXPRESSION.
            for entry in col_lineage:
                if not isinstance(entry, dict) or not entry.get("column"):
                    continue
                sources = [src for src in (entry.get("sources") or [])
                           if isinstance(src, dict) and src.get("table") and src.get("column")]
                kind = "DIRECT" if len(sources) == 1 else "EXPRESSION"
                for src in sources:
                    source_table = f"{src.get('schema', '')}.{src.get('table', '')}"
                    ql = ql_by_source.get(source_table)
                    if ql is None:
                        ql = get_or_create_query_lineage(session, record.id, source_table, target_table)
                        if ql is None:
                            continue
                        ql_by_source[source_table] = ql
                    get_or_create_column_lineage(
                        session, ql.id, f"{source_table}.{src['column']}", entry["column"], kind,
                    )
        elif count and record.statement:
            # 구 리스너(columnLineage 없음) — 테이블 엣지는 native 유지, 컬럼은 SQL 파서 결과
            try:
                parsed = _parser.parse(record.statement, dialect="trino")
            except Exception as e:
                logger.debug("Trino SQL 파싱 실패 — 컬럼 lineage 생략: query_id=%s error=%s",
                             record.query_id, e)
                parsed = None
            if parsed is not None:
                _save_column_lineage(session, list(ql_by_source.values()), parsed)

        session.commit()
        logger.debug("Saved %d lineage records for Trino query %s", count, record.query_id)
        return count
    except Exception:
        session.rollback()
        logger.exception("Failed to save Trino lineage for query %s", record.query_id)
        return 0
    finally:
        session.close()


def _parse_epoch(value) -> datetime | None:
    """epoch 밀리초를 UTC datetime 으로 변환한다(None·변환 실패면 None)."""
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)
    except (ValueError, TypeError, OSError):
        return None
