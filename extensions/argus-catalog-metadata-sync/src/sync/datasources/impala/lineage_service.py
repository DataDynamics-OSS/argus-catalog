# SPDX-License-Identifier: Apache-2.0
"""Impala lineage 서비스 — 수집된 쿼리를 파싱해 테이블·컬럼 lineage 를 저장한다(Hive 저장 로직 재사용)."""

from __future__ import annotations

import logging

from argus_sql_parse import HiveLineageParser

from sync.core.database import get_session
from sync.datasources.hive.lineage_service import (
    _save_column_lineage,
    get_or_create_query_lineage,
)
from sync.datasources.hive.models import QueryLineage
from sync.datasources.impala.models import ImpalaQueryHistory

logger = logging.getLogger(__name__)

# hive datasource 와 동일한 파서를 쓴다. impala 고유 구문은 dialect="impala" 가
# argus_sql_parse 내부에서 sqlglot_impala 전처리로 라우팅해 처리한다.
_parser = HiveLineageParser()


def process_impala_query_lineage(record: ImpalaQueryHistory) -> int:
    """Impala 쿼리를 파싱해 lineage 를 저장한다.

    FINISHED/PLANNED 상태이고 query_type 이 DML/QUERY 인 쿼리만 대상으로 한다.

    Args:
        record: id 와 statement 가 있는 저장된 ImpalaQueryHistory.

    Returns:
        저장(신규 생성 또는 기존 엣지 재사용)된 QueryLineage 수. 대상이 아니거나 저장 실패면 0
        (예외는 삼키고 로그만 남긴다).
    """
    if not record.statement:
        return 0

    # Only parse completed queries (FINISHED) — Agent 이벤트(PLANNED)는 실행 결과를 모르지만
    # 계획이 만들어진 쿼리이므로 기존처럼 lineage 대상으로 본다.
    if record.query_state not in ("FINISHED", "PLANNED"):
        return 0

    # Only parse DML/QUERY types (skip DDL-only)
    if record.query_type not in ("DML", "QUERY"):
        logger.debug("lineage 대상 아님(query_type): query_id=%s type=%s",
                     record.query_id, record.query_type)
        return 0

    parsed = _parser.parse(record.statement, dialect="impala")
    if parsed is None:
        logger.debug("Impala SQL 파싱 결과 없음: query_id=%s", record.query_id)
        return 0

    if not parsed.source_tables or not parsed.target_tables:
        return 0

    session = get_session()
    try:
        lineage_records: list[QueryLineage] = []
        seen: set[tuple[str, str]] = set()
        for target in parsed.target_tables:
            for source in parsed.source_tables:
                if (source, target) in seen:
                    continue
                seen.add((source, target))
                rec = get_or_create_query_lineage(session, record.id, source, target)
                if rec is not None:
                    lineage_records.append(rec)

        # 컬럼 매핑은 그 컬럼의 소스 테이블 엣지에 붙인다(첫 엣지 몰기 금지) — Hive 와 동일 규칙
        if lineage_records:
            _save_column_lineage(session, lineage_records, parsed)

        session.commit()
        count = len(lineage_records)
        logger.debug(
            "Saved %d lineage record(s) for Impala query %s",
            count, record.query_id,
        )
        return count
    except Exception:
        session.rollback()
        logger.exception("Failed to save lineage for Impala query %s", record.query_id)
        return 0
    finally:
        session.close()
