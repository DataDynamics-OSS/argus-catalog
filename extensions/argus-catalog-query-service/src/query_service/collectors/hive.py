# SPDX-License-Identifier: Apache-2.0
"""Hive 쿼리 수집 — QueryAuditHook 이벤트를 받아 즉시 저장(파싱 없음).

Hive 의 ``QueryAuditHook`` 은 HiveServer2 내부에서 쿼리 실행 생명주기의 일부로 동작하며,
실행이 끝나면 쿼리 본문과 메타데이터를 이 서비스의 ``/collector/hive/query`` 로 POST(push)한다.
즉 이 서비스가 Hive 에 되묻는 것이 아니라, Hive 가 우리에게 밀어준다.

이 모듈은 **저장만** 한다 — SQL 파싱(lineage/관계)은 배치(``query_service.lineage`` / analyzer)가
``query_history`` 를 읽어 따로 수행한다. 특히 hook 이 컴파일 시점에 해소한 **권위 입출력 테이블**
(``inputs``/``outputs`` = ``HookContext.getInputs()``/``getOutputs()``)을 JSON 으로 보존한다.
이 값은 SQL 파싱 추정보다 정확(뷰 전개·실제 파티션·권한 반영)하므로 배치 write-lineage 가 우선 사용한다.
"""

import json
import logging

from pydantic import AliasChoices, BaseModel, Field

from query_service.database import get_or_create, get_session
from query_service.collectors.models import HiveQueryHistory

logger = logging.getLogger(__name__)


class HiveQueryEvent(BaseModel):
    """QueryAuditHook 이 보내는 Hive 쿼리 감사 이벤트 페이로드.

    필드는 hook(QueryAuditHook.java)이 직렬화하는 JSON 키와 1:1 대응한다.
    """

    queryId: str                        # Hive 쿼리 식별자(멱등 키)
    shortUsername: str | None = None    # 실행 사용자 짧은 이름
    username: str | None = None         # 실행 사용자 전체 이름
    operationName: str | None = None    # 작업 유형(QUERY/DDL 등)
    startTime: str | None = None        # 시작 시각(epoch ms 문자열)
    endTime: str | None = None          # 종료 시각(epoch ms 문자열)
    durationMs: str | None = None       # 수행 시간(ms 문자열)
    query: str | None = None            # 실행된 SQL 원문
    status: str                         # 실행 상태(SUCCESS/FAILED 등)
    errorMsg: str | None = None         # 실패 시 오류 메시지
    # 카탈로그 datasource 식별자. 수집 hook/agent 4종은 ``platformId`` 키로 보내므로 둘 다 받는다.
    datasourceId: str | None = Field(
        default=None, validation_alias=AliasChoices("datasourceId", "platformId"))
    inputs: list[str] | None = None     # 권위 입력 테이블 — HookContext.getInputs()
    outputs: list[str] | None = None    # 권위 출력 테이블 — HookContext.getOutputs()
    # 출력 테이블별 컬럼 순서(파티션 컬럼 제외) — 컬럼 목록 없는 INSERT … SELECT 의 위치 매핑(구 hook 은 없음)
    outputColumns: dict[str, list[str]] | None = None


def save_query_event(event: HiveQueryEvent) -> HiveQueryHistory:
    """수집된 Hive 감사 이벤트 한 건을 즉시 DB(``argus_collector_hive_query_history``)에 저장한다.

    파싱은 하지 않는다. hook 권위 입출력은 ``inputs_json``/``outputs_json`` 으로 보존한다.
    ``query_id`` 단위로 1행만 유지한다 — 재전송은 중복 행을 만들지 않고, 같은 쿼리의 후속
    이벤트(RUNNING → SUCCESS/FAILED)는 기존 행에 병합된다(``_merge_lifecycle_event``).
    """
    logger.debug("Hive 쿼리 이벤트 수신: queryId=%s, status=%s, user=%s",
                 event.queryId, event.status, event.shortUsername)

    session = get_session()
    try:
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
            # 권위 입출력 보존(배치 write-lineage 입력). 리스트를 JSON 문자열로 직렬화.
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
        logger.debug("Hive 쿼리 이력 저장: id=%d, queryId=%s, status=%s",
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
        return
    for key, value in fields.items():
        if value is not None:
            setattr(record, key, value)


def _parse_bigint(value: str | None) -> int | None:
    """epoch ms 등 정수 문자열을 int 로 변환. 변환 실패(빈 값/비정수)면 None."""
    if value is None:
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None
