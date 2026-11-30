# SPDX-License-Identifier: Apache-2.0
"""Hive 쿼리 lineage 저장 — SQL 파싱/hook 입출력 결과를 테이블·컬럼 lineage 로 적재한다."""

from __future__ import annotations

import logging

from sqlalchemy.exc import IntegrityError

from argus_sql_parse import HiveLineageParser, QueryLineageResult, drop_internal_tables, pick_edge

from sync.core.database import get_session
from sync.datasources.hive.models import ColumnLineage, QueryLineage

logger = logging.getLogger(__name__)

_parser = HiveLineageParser()


def process_query_lineage(
    query_hist_id: int,
    query_id: str,
    sql: str,
    hook_inputs: list[str] | None = None,
    hook_outputs: list[str] | None = None,
    output_columns: dict[str, list[str]] | None = None,
) -> list[QueryLineage]:
    """SQL 을 파싱해 lineage 레코드를 저장한다.

    테이블 수준은 hook 이 준 inputs/outputs 를 권위 있는 출처로 쓰고(둘 다 있을 때),
    없으면 SQLGlot 파싱 결과로 대체한다. 컬럼 수준은 항상 SQLGlot 파싱 결과를 쓴다.

    Args:
        query_hist_id: FK to argus_collector_hive_query_history.id.
        query_id: Hive query ID(로그 식별용).
        sql: The raw Hive SQL text.
        hook_inputs: Table names from HookContext.getInputs() (e.g. ["db.table"]).
        hook_outputs: Table names from HookContext.getOutputs() (e.g. ["db.table"]).
        output_columns: 출력 테이블별 컬럼 순서(hook ``outputColumns``). 컬럼 목록 없는
            ``INSERT … SELECT`` 의 컬럼 리니지를 위치로 매핑한다.

    Returns:
        저장(또는 기존 재사용)된 QueryLineage 목록. 매핑이 없으면 빈 목록.

    Raises:
        Exception: DB 저장 실패 시 롤백 후 전파.
    """
    # Parse with SQLGlot for column-level details
    parsed = _parser.parse(sql, target_schema=output_columns or None)

    # Hive 내부 가짜 테이블(_dummy_database._dummy_table — INSERT … VALUES 의 입력)은 실제 출처가 아니다
    hook_inputs = drop_internal_tables(hook_inputs)
    hook_outputs = drop_internal_tables(hook_outputs)

    # Determine source/target tables — prefer hook data over parsed
    if hook_inputs and hook_outputs:
        logger.debug("hook 입출력으로 테이블 lineage 결정: query_id=%s", query_id)
        source_tables = hook_inputs
        target_tables = hook_outputs
    elif parsed:
        logger.debug("SQL 파싱 결과로 테이블 lineage 결정: query_id=%s", query_id)
        source_tables = parsed.source_tables
        target_tables = parsed.target_tables
    else:
        logger.debug("No lineage info available for query %s", query_id)
        return []

    if not source_tables or not target_tables:
        logger.debug("No source→target mapping for query %s", query_id)
        return []

    session = get_session()
    try:
        records = _save_query_lineage(
            session, query_hist_id, source_tables, target_tables,
        )

        # Save column-level lineage from parsed result
        if parsed and records:
            _save_column_lineage(session, records, parsed)

        # NOTE: dataset 레벨 집계 리니지(argus_dataset_lineage)는 메인 앱이 소유한다.
        # 확장은 원시 테이블명 기반 per-query 리니지(argus_query_lineage)만 적재하고,
        # dataset_id 매핑/집계는 메인 앱 쪽에서 수행한다.
        session.commit()

        for r in records:
            session.refresh(r)

        logger.info(
            "Saved lineage for query %s: %d source(s) → %d target(s), %d record(s)",
            query_id, len(source_tables), len(target_tables), len(records),
        )
        return records
    except Exception:
        session.rollback()
        logger.exception("Failed to save lineage for query %s", query_id)
        raise
    finally:
        session.close()


def get_or_create_query_lineage(session, query_hist_id, source_table, target_table):
    """(source_table, target_table) 유니크 엣지를 get-or-create.

    이미 존재하면 query_hist_id 만 최근 실행으로 갱신한다(중복 행 누적 방지).
    동시 삽입으로 UNIQUE 충돌 시 savepoint 롤백 후 기존 행을 재조회한다.
    """
    existing = (
        session.query(QueryLineage)
        .filter_by(datasource_id="", source_catalog="", target_catalog="",
                   source_table=source_table, target_table=target_table)
        .first()
    )
    if existing is not None:
        if query_hist_id is not None:
            existing.query_hist_id = query_hist_id
        return existing
    obj = QueryLineage(
        query_hist_id=query_hist_id, source_table=source_table, target_table=target_table,
    )
    # savepoint 를 먼저 연다 — begin_nested() 는 진입 시 autoflush 하므로 add 를 먼저 하면
    # 동시 삽입 UNIQUE 충돌(IntegrityError)이 try 밖에서 터진다. add+flush 는 savepoint 안에서.
    sp = session.begin_nested()
    try:
        session.add(obj)
        session.flush()
        sp.commit()
        return obj
    except IntegrityError:
        sp.rollback()
        found = (
            session.query(QueryLineage)
            .filter_by(datasource_id="", source_catalog="", target_catalog="",
                       source_table=source_table, target_table=target_table)
            .first()
        )
        if found is None:
            # MariaDB 접두 UNIQUE(source_table(200), target_table(200)) 충돌 — 앞 200자가 같은
            # 다른 이름의 엣지가 이미 있다. 저장 불가이므로 유실을 로그로 드러낸다.
            logger.warning("lineage edge skipped — unique key collision without exact match "
                           "(prefix-index clash?): %.80s… -> %.80s…", source_table, target_table)
        return found


def get_or_create_column_lineage(session, query_lineage_id, source_column, target_column, transform_type):
    """(query_lineage_id, source_column, target_column) 유니크 매핑을 get-or-create."""
    existing = (
        session.query(ColumnLineage)
        .filter_by(
            query_lineage_id=query_lineage_id,
            source_column=source_column,
            target_column=target_column,
        )
        .first()
    )
    if existing is not None:
        if transform_type and existing.transform_type != transform_type:
            existing.transform_type = transform_type
        return existing
    obj = ColumnLineage(
        query_lineage_id=query_lineage_id,
        source_column=source_column,
        target_column=target_column,
        transform_type=transform_type,
    )
    sp = session.begin_nested()  # add 보다 먼저(위 get_or_create_query_lineage 주석 참고)
    try:
        session.add(obj)
        session.flush()
        sp.commit()
        return obj
    except IntegrityError:
        sp.rollback()
        return (
            session.query(ColumnLineage)
            .filter_by(
                query_lineage_id=query_lineage_id,
                source_column=source_column,
                target_column=target_column,
            )
            .first()
        )


def _save_query_lineage(
    session,
    query_hist_id: int,
    source_tables: list[str],
    target_tables: list[str],
) -> list[QueryLineage]:
    """source→target 쌍마다 QueryLineage 엣지를 멱등하게 upsert."""
    records: list[QueryLineage] = []
    seen: set[tuple[str, str]] = set()
    for target in target_tables:
        for source in source_tables:
            if (source, target) in seen:
                continue
            seen.add((source, target))
            rec = get_or_create_query_lineage(session, query_hist_id, source, target)
            if rec is not None:
                records.append(rec)
    return records


def _save_column_lineage(
    session,
    query_lineage_records: list[QueryLineage],
    parsed: QueryLineageResult,
) -> None:
    """컬럼 수준 lineage 를 해당 QueryLineage 엣지에 연결해 저장한다.

    각 컬럼 매핑은 **그 컬럼의 소스 테이블 엣지**(source→target)에 붙인다 — 백엔드가
    ``query_lineage.source_dataset_id`` 기준으로 보여주므로 첫 엣지에 몰면 ``A JOIN B → T`` 의
    B 컬럼이 A 아래에 표시된다. 엣지를 특정할 수 없는 엔트리(상수/미해결 + 소스 여러 개,
    '타깃'이 write 대상이 아닌 조인키 엔트리 등)는 버린다.
    """
    if not parsed.column_lineages:
        return

    edges = [(rec.source_table, rec.target_table) for rec in query_lineage_records]
    for entry in parsed.column_lineages:
        idx = pick_edge(edges, entry.source.table, entry.target.table)
        if idx is None:
            logger.debug("컬럼 lineage 엣지 특정 불가 — 버림: source=%s target=%s",
                         entry.source.table, entry.target.table)
            continue
        ql_id = query_lineage_records[idx].id

        source_str = f"{entry.source.table}.{entry.source.column}" if entry.source.table else entry.source.column
        target_str = entry.target.column

        get_or_create_column_lineage(
            session, ql_id, source_str, target_str, entry.transform_type,
        )
