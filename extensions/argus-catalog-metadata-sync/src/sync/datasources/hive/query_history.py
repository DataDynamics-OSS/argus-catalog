# SPDX-License-Identifier: Apache-2.0
"""Hive 쿼리 이력 수집기 — 감사 이벤트를 받아 즉시 DB 에 저장한다."""

import json
import logging

from pydantic import AliasChoices, BaseModel, Field

from sync.core.database import get_or_create, get_session
from sync.datasources.hive.models import HiveQueryHistory

logger = logging.getLogger(__name__)


class HiveQueryEvent(BaseModel):
    """QueryAuditHook 이 보내는 쿼리 감사 이벤트(필드명은 hook 의 camelCase 그대로)."""

    queryId: str
    shortUsername: str | None = None
    username: str | None = None
    operationName: str | None = None
    startTime: str | None = None
    endTime: str | None = None
    durationMs: str | None = None
    query: str | None = None
    status: str
    errorMsg: str | None = None
    # 카탈로그 datasource 식별자. 수집 hook/agent 4종은 ``platformId`` 키로 보내므로 둘 다 받는다.
    datasourceId: str | None = Field(
        default=None, validation_alias=AliasChoices("datasourceId", "platformId"))
    inputs: list[str] | None = None   # source tables from HookContext.getInputs()
    outputs: list[str] | None = None  # target tables from HookContext.getOutputs()
    # 출력 테이블별 컬럼 순서(파티션 컬럼 제외) — 컬럼 목록 없는 INSERT … SELECT 의 위치 매핑(구 hook 은 없음)
    outputColumns: dict[str, list[str]] | None = None


def save_query_event(event: HiveQueryEvent) -> HiveQueryHistory:
    """쿼리 감사 이벤트 하나를 즉시 저장한다(query_id 단위 upsert). 저장된 행을 반환.

    Raises:
        Exception: DB 오류 시 롤백 후 그대로 전파(API 가 422/500 으로 변환).
    """
    logger.debug("Received Hive query event: queryId=%s, status=%s, user=%s",
                 event.queryId, event.status, event.shortUsername)

    session = get_session()
    try:
        # query_id 단위 1행 — 재전송은 dedup, 후속 이벤트(RUNNING → SUCCESS/FAILED)는 병합.
        fields = dict(
            short_username=event.shortUsername,
            username=event.username,
            operation_name=event.operationName,
            start_time=_parse_bigint(event.startTime),
            end_time=_parse_bigint(event.endTime),
            duration_ms=_parse_bigint(event.durationMs),
            query=event.query,
            status=event.status,
            error_msg=event.errorMsg,
            datasource_id=event.datasourceId,
            # 권위 입출력 보존(배치 write-lineage 입력) — query-service Hive 수집기와 동일 형식.
            inputs_json=json.dumps(event.inputs) if event.inputs else None,
            outputs_json=json.dumps(event.outputs) if event.outputs else None,
            output_columns_json=json.dumps(event.outputColumns) if event.outputColumns else None,
        )
        record, created = get_or_create(
            session, HiveQueryHistory, defaults=fields, query_id=event.queryId,
        )
        if not created:
            _merge_lifecycle_event(record, fields)
        session.commit()
        session.refresh(record)
        logger.debug("Saved Hive query history: id=%d, queryId=%s, status=%s",
                     record.id, record.query_id, record.status)
        return record
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _merge_lifecycle_event(record, fields: dict) -> None:
    """같은 ``query_id`` 로 다시 온 이벤트를 기존 행에 병합한다.

    hook 은 한 쿼리에 대해 RUNNING(pre) → SUCCESS/FAILED(post/failure) 이벤트를 같은 queryId 로
    보낸다. 첫 이벤트만 남기면 종료 시각·소요 시간·오류·최종 상태가 유실되므로, 새 이벤트의
    non-null 값으로 갱신한다. 단 이미 종료 상태인 행을 늦게 도착한(재전송) RUNNING 이벤트로
    되돌리지는 않는다.
    """
    if fields.get("status") == "RUNNING" and record.status != "RUNNING":
        logger.debug("늦게 도착한 RUNNING 이벤트 무시: query_id=%s status=%s",
                     record.query_id, record.status)
        return
    for key, value in fields.items():
        if value is not None:
            setattr(record, key, value)


def _parse_bigint(value: str | None) -> int | None:
    """문자열을 int 로 변환한다. None·변환 실패면 None."""
    if value is None:
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None
