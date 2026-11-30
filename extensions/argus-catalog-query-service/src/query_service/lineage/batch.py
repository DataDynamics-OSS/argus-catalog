# SPDX-License-Identifier: Apache-2.0
"""write-lineage 배치 — query_history 를 워터마크로 증분 읽어 데이터흐름 lineage 적재.

수집 시점 인라인 파싱(구 metadata-sync lineage_service)을 대체한다. 원칙:
- **write 쿼리(target 있는 것)만** 처리한다(읽기 전용 쿼리는 lineage 대상 아님).
- source/target 테이블은 **저장된 hook 권위 io 우선**(Hive inputs/outputs_json, Trino inputs/output_json),
  없으면 ``HiveLineageParser`` 로 SQL 파싱(Impala/StarRocks).
- 컬럼 lineage 는 파서의 ``column_lineages`` 중 **JOIN_KEY/IMPLICIT_JOIN 을 제외**한 순수
  데이터흐름(DIRECT/AGGREGATION/EXPRESSION)만 저장한다 — 조인키(관계)는 analyzer 가 담당.
- 멱등: (source→target) 엣지, (query_lineage, source_col→target_col) 매핑 1행 dedup.
- **성공 종료 쿼리만** 처리하고, 진행 중(Hive RUNNING) 행에서는 워터마크를 멈춘다(``run_lineage_batch``).
- 컬럼 매핑은 그 컬럼의 실제 소스 테이블 엣지에 붙인다(``argus_sql_parse.pick_edge``).
- 엣지마다 쿼리를 실행한 엔진(query_history ``datasource_id``)과 테이블의 엔진 쪽 카탈로그 이름을 함께
  저장한다(``source_catalog``/``target_catalog``). Trino 는 native io 의 catalog, 파싱 경로는 SQL 의 3단 이름
  → 세션 카탈로그(Trino·StarRocks) 순. 백엔드가 이 값과 카탈로그 연결(``remote_name``)로 데이터셋을 찾는다.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from argus_relationship_analyzer.event_source import _ripe_expr
from argus_sql_parse import HiveLineageParser, drop_internal_tables, pick_edge

from query_service.collectors.models import ColumnLineage, LineageIngestOffset, QueryLineage
from query_service.database import get_session

logger = logging.getLogger(__name__)

_parser = HiveLineageParser()

# 관계(조인키)는 lineage 가 아니라 analyzer 의 영역 — write-lineage 저장에서 제외.
_RELATION_TRANSFORMS = {"JOIN_KEY", "IMPLICIT_JOIN"}

# (platform, table, sql_col, dialect, io_kind)
#   io_kind: "hive_tables"=inputs/outputs_json 가 테이블명 JSON 배열,
#            "trino_struct"=inputs_json [{schema,table,columns}] + output_json {schema,table},
#            None=저장된 io 없음 → SQL 파싱.
_PLATFORMS = [
    ("hive", "argus_collector_hive_query_history", "query", "hive", "hive_tables"),
    ("impala", "argus_collector_impala_query_history", "statement", "impala", None),
    ("trino", "argus_collector_trino_query_history", "statement", "trino", "trino_struct"),
    ("starrocks", "argus_collector_starrocks_query_history", "statement", "starrocks", None),
]

# 성공 종료된 쿼리만 lineage 대상 — 실패 쿼리는 데이터를 쓰지 않았다.
#   platform: (상태 컬럼, 성공 상태들, 진행 중(비종료) 상태들)
#   - hive:      hook RUNNING(pre) → SUCCESS/FAILED(post) 가 query_id 로 같은 행에 병합됨
#   - impala:    CM 수집은 FINISHED/EXCEPTION, Java Agent 는 계획 단계 캡처라 PLANNED(성공 여부 미상).
#                PLANNED 는 처리 대상 — Agent 단독 운영이면 실패 판정 근거가 없으므로 종전(FINISHED 저장)과
#                동일하게 lineage 를 만든다. CM 폴러가 같은 query_id 로 병합하면 실제 상태로 덮어쓴다
#                (단, 이미 처리된 행은 워터마크가 지나 재평가되지 않는다 — grace 이전 병합분만 반영).
#   - trino:     queryCompleted 이벤트만 수집 — FINISHED/FAILED
#   - starrocks: AuditPlugin state — EOF(결과셋 성공)/OK(비조회 성공)/ERR(실패)
# 상태가 NULL/빈 값이면(구 수집기·미전송) 실패 증거가 없으므로 기존처럼 처리한다.
_STATUS = {
    "hive": ("status", {"SUCCESS"}, {"RUNNING"}),
    "impala": ("query_state", {"FINISHED", "PLANNED"}, set()),
    "trino": ("query_state", {"FINISHED"}, set()),
    "starrocks": ("state", {"EOF", "OK"}, set()),
}

# 진행 중(RUNNING) 행이 이 시간보다 오래되면 종료 이벤트 유실로 보고 워터마크를 넘긴다(아래 참고).
_DEFAULT_RUNNING_GRACE_SEC = 24 * 3600

# 세션 카탈로그 컬럼이 있는 플랫폼 — 카탈로그 없이 쓴 테이블(``db.t``)은 이 카탈로그의 것이다.
_SESSION_CATALOG_PLATFORMS = {"trino", "starrocks"}
# 엔진의 내부(기본) 카탈로그 이름 — 엔진 자신의 카탈로그를 뜻하므로 "이름 없음"과 같게 둔다.
# 백엔드는 이름 없는 테이블을 엔진에 연결된 카탈로그가 하나뿐일 때(또는 SYNC 카탈로그로) 해석한다.
_INTERNAL_CATALOGS = {"starrocks": {"default_catalog"}}


# ---------------------------------------------------------------------------
# 멱등 저장 헬퍼 (구 hive/lineage_service 에서 이전)
# ---------------------------------------------------------------------------

def _col_len(model, name: str) -> int:
    """ORM 모델 컬럼의 String 길이(DDL 상한)."""
    return model.__table__.c[name].type.length


# DDL 컬럼 길이(문자 수) — argus_query_lineage.source/target_table, argus_column_lineage.source/
# target_column. 초과 값은 엄격 모드 DB 에서 DataError 로 그 행(쿼리)의 엣지 전체를 롤백시키므로
# 개별 엣지/매핑 단위로 건너뛴다(잘라 저장하면 다른 컬럼과 충돌·오표시되므로 자르지 않음).
_MAX_TABLE_LEN = _col_len(QueryLineage, "source_table")
_MAX_COLUMN_LEN = _col_len(ColumnLineage, "source_column")
_MAX_TRANSFORM_LEN = _col_len(ColumnLineage, "transform_type")
_MAX_CATALOG_LEN = _col_len(QueryLineage, "source_catalog")
_MAX_DATASOURCE_LEN = _col_len(QueryLineage, "datasource_id")


def _norm_catalog(platform: str, catalog) -> str:
    """엔진 쪽 카탈로그 이름 정리 — 없음·내부 카탈로그·길이 초과는 빈 값(모름)."""
    name = (catalog or "").strip() if isinstance(catalog, str) else ""
    if not name or name.lower() in _INTERNAL_CATALOGS.get(platform, ()):
        return ""
    if len(name) > _MAX_CATALOG_LEN:
        logger.warning("lineage catalog name exceeds %d chars — treated as unknown: %.80s…",
                       _MAX_CATALOG_LEN, name)
        return ""
    return name


def _norm_datasource(value) -> str:
    """엔진 데이터 소스 식별자 정리 — 없음·길이 초과는 빈 값(모름)."""
    key = str(value).strip() if value is not None else ""
    return key if len(key) <= _MAX_DATASOURCE_LEN else ""


# 저장하지 못한(건너뛴) 엣지 수 — 세션 단위 카운터. 배치가 플랫폼별로 0 으로 초기화해 결과에 싣는다.
_SKIPPED_EDGES_KEY = "lineage_skipped_edges"


def _note_skipped_edge(session) -> None:
    """세션 카운터(``_SKIPPED_EDGES_KEY``)에 건너뛴 엣지 1건을 더한다."""
    session.info[_SKIPPED_EDGES_KEY] = session.info.get(_SKIPPED_EDGES_KEY, 0) + 1


def get_or_create_query_lineage(session, query_hist_id, source_table, target_table,
                                datasource_id: str = "", source_catalog: str = "", target_catalog: str = ""):
    """(엔진, 카탈로그, source_table → target_table) 테이블 엣지를 멱등 저장하고 행을 반환한다.

    ``datasource_id`` 는 쿼리를 실행한 엔진, ``source_catalog``/``target_catalog`` 는 엔진 쪽 카탈로그
    이름이다(모르면 빈 값). 이미 있으면 ``query_hist_id`` 를 이번 쿼리로 갱신한다. 테이블명이 DDL 길이를
    넘거나 MariaDB 접두 UNIQUE 충돌로 저장할 수 없으면 None 을 반환하고 skipped 카운터를 올린다.
    """
    key = {"datasource_id": datasource_id or "", "source_catalog": source_catalog or "",
           "target_catalog": target_catalog or "", "source_table": source_table,
           "target_table": target_table}
    if len(source_table or "") > _MAX_TABLE_LEN or len(target_table or "") > _MAX_TABLE_LEN:
        logger.warning("lineage edge skipped — table name exceeds %d chars: %.80s… -> %.80s…",
                       _MAX_TABLE_LEN, source_table, target_table)
        _note_skipped_edge(session)
        return None
    existing = session.query(QueryLineage).filter_by(**key).first()
    if existing is not None:
        if query_hist_id is not None:
            existing.query_hist_id = query_hist_id
        return existing
    obj = QueryLineage(query_hist_id=query_hist_id, **key)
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
        found = session.query(QueryLineage).filter_by(**key).first()
        if found is None:
            # 정확 일치 행이 없는데 UNIQUE 충돌 — MariaDB 접두 UNIQUE(source_table(200),
            # target_table(200)) 에서 앞 200자가 같은 다른 이름이 이미 있는 경우. 엣지는 저장 불가.
            logger.warning("lineage edge skipped — unique key collision without exact match "
                           "(prefix-index clash?): %.80s… -> %.80s…", source_table, target_table)
            _note_skipped_edge(session)
        return found


def get_or_create_column_lineage(session, query_lineage_id, source_column, target_column, transform_type):
    """엣지(``query_lineage_id``)에 컬럼 매핑을 멱등 저장하고 행을 반환한다.

    이미 있으면 변환 유형만 갱신한다. 컬럼명이 길이 상한을 넘으면 None(건너뜀), 변환 유형이
    너무 길면 "EXPRESSION" 으로 대체한다.
    """
    if len(source_column or "") > _MAX_COLUMN_LEN or len(target_column or "") > _MAX_COLUMN_LEN:
        logger.warning("column lineage skipped — column exceeds %d chars (query_lineage_id=%s): "
                       "%.80s… -> %.80s…", _MAX_COLUMN_LEN, query_lineage_id, source_column, target_column)
        return None
    if transform_type and len(transform_type) > _MAX_TRANSFORM_LEN:
        transform_type = "EXPRESSION"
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


# ---------------------------------------------------------------------------
# 쿼리 1건 → lineage 산출
# ---------------------------------------------------------------------------

def _trino_lineage(session, hist_id, inputs_json, output_json, sql=None, ds_key: str = "",
                   session_catalog: str = "") -> int:
    """Trino native io(구조화)로 테이블/컬럼 lineage 저장.

    - 테이블 엣지: ``inputs`` × ``output`` (플래너가 해소한 권위 io).
    - 컬럼 매핑: 리스너가 보낸 ``output.columnLineage``(출력 컬럼별 소스 컬럼) 를 쓴다. 이 필드가 없는
      구 리스너 이벤트는 SQL 파서의 column lineage 로 대체한다. ``inputs[].columns`` 는 "읽은" 컬럼
      (WHERE/JOIN 에만 쓰인 컬럼 포함)일 뿐 어느 출력 컬럼으로 갔는지 모르므로 매핑을 만들지 않는다
      — ``SELECT a AS x ... WHERE b > 0`` 를 a→a, b→b 로 지어내던 문제.
    - 카탈로그: io 의 ``catalog``(없으면 세션 카탈로그)를 엣지에 함께 저장한다.
    """
    if not inputs_json or not output_json:
        return 0
    try:
        inputs = json.loads(inputs_json)
        output = json.loads(output_json)
    except (json.JSONDecodeError, TypeError) as e:
        logger.warning("Trino native io JSON 파싱 실패 — SQL 파싱으로 대체: id=%s error=%s", hist_id, e)
        return 0
    if not inputs or not isinstance(output, dict):
        return 0
    target_table = f"{output.get('schema', '')}.{output.get('table', '')}"
    target_catalog = _norm_catalog("trino", output.get("catalog") or session_catalog)
    # (source_catalog, source_table) → QueryLineage. 저장에 실패한(건너뛴) 소스는 None 으로 캐시해
    # columnLineage 처리에서 컬럼마다 재시도·skipped_edges 중복 집계하지 않는다.
    ql_by_source: dict = {}
    for inp in inputs:
        source_table = f"{inp.get('schema', '')}.{inp.get('table', '')}"
        source_catalog = _norm_catalog("trino", inp.get("catalog") or session_catalog)
        if (source_catalog, source_table) in ql_by_source:
            continue
        ql_by_source[(source_catalog, source_table)] = get_or_create_query_lineage(
            session, hist_id, source_table, target_table, ds_key, source_catalog, target_catalog)
    saved = {k: v for k, v in ql_by_source.items() if v is not None}
    if not saved:
        return 0

    parsed = None
    if sql:
        try:
            parsed = _parser.parse(sql, dialect="trino")
        except Exception as e:  # 파싱 실패해도 native 테이블 엣지는 유지
            logger.debug("Trino SQL 파싱 실패 — native 테이블 엣지만 유지: id=%s error=%s", hist_id, e)
            parsed = None
    col_lineage = output.get("columnLineage")
    if isinstance(col_lineage, list):
        _save_trino_native_columns(session, hist_id, target_table, col_lineage, ql_by_source, parsed,
                                   ds_key, target_catalog, session_catalog)
    elif parsed is not None:
        _save_column_lineage(session, list(saved.values()), parsed)
    return sum(1 for v in ql_by_source.values() if v is not None)


def _save_trino_native_columns(session, hist_id, target_table, col_lineage, ql_by_source, parsed,
                               ds_key: str = "", target_catalog: str = "", session_catalog: str = "") -> None:
    """``output.columnLineage`` = ``[{column, sources:[{catalog,schema,table,column}]}]`` 저장.

    Trino 는 변환 종류를 주지 않으므로 파서 결과에 같은 (소스 컬럼 → 타깃 컬럼) 이 있으면 그 종류를,
    없으면 소스가 1개면 DIRECT, 여러 개면 EXPRESSION 으로 둔다.
    """
    kinds: dict = {}
    if parsed is not None:
        for e in parsed.column_lineages:
            if e.transform_type in _RELATION_TRANSFORMS:
                continue
            key = ((e.source.table or "").lower().rsplit(".", 1)[-1],
                   (e.source.column or "").lower(), (e.target.column or "").lower())
            kinds.setdefault(key, e.transform_type)
    for entry in col_lineage:
        if not isinstance(entry, dict) or not entry.get("column"):
            continue
        target_col = entry["column"]
        sources = [s for s in (entry.get("sources") or [])
                   if isinstance(s, dict) and s.get("table") and s.get("column")]
        for src in sources:
            source_table = f"{src.get('schema', '')}.{src.get('table', '')}"
            source_catalog = _norm_catalog("trino", src.get("catalog") or session_catalog)
            edge_key = (source_catalog, source_table)
            if edge_key not in ql_by_source:
                # 플래너가 해소한 소스 — inputs 에 없더라도 엣지를 만든다(실패도 None 으로 캐시)
                ql_by_source[edge_key] = get_or_create_query_lineage(
                    session, hist_id, source_table, target_table, ds_key, source_catalog, target_catalog)
            ql = ql_by_source[edge_key]
            if ql is None:  # 이미 건너뛴 엣지 — 재시도/재집계하지 않는다
                continue
            kind = kinds.get((src["table"].lower(), src["column"].lower(), target_col.lower()))
            if kind is None:
                kind = "DIRECT" if len(sources) == 1 else "EXPRESSION"
            get_or_create_column_lineage(
                session, ql.id, f"{source_table}.{src['column']}", target_col, kind,
            )


def _save_column_lineage(session, ql_records, parsed) -> None:
    """파서 column_lineages 중 조인키(JOIN_KEY/IMPLICIT_JOIN) 제외하고 저장.

    각 컬럼 매핑은 **그 컬럼의 소스 테이블 엣지**(source→target)에 붙인다 — 백엔드가
    ``query_lineage.source_dataset_id`` 기준으로 컬럼 매핑을 보여주므로, 첫 엣지에 몰아 붙이면
    ``A JOIN B → T`` 의 B 컬럼이 A 데이터셋 아래에 표시된다. 소스 엣지를 특정할 수 없는
    엔트리(상수/미해결 컬럼 + 소스 여러 개)는 버린다.
    """
    if not parsed.column_lineages:
        return
    edges = [(rec.source_table, rec.target_table) for rec in ql_records]
    for entry in parsed.column_lineages:
        if entry.transform_type in _RELATION_TRANSFORMS:
            continue  # 조인키는 관계(analyzer) 영역 — lineage 오염 방지
        idx = pick_edge(edges, entry.source.table, entry.target.table)
        if idx is None:
            logger.debug("column lineage edge not found: %s.%s -> %s.%s",
                         entry.source.table, entry.source.column,
                         entry.target.table, entry.target.column)
            continue
        ql_id = ql_records[idx].id
        source_str = (
            f"{entry.source.table}.{entry.source.column}"
            if entry.source.table else entry.source.column
        )
        get_or_create_column_lineage(
            session, ql_id, source_str, entry.target.column, entry.transform_type,
        )


def _parsed_lineage(session, hist_id, sql, dialect, io_tables, target_schema=None,
                    ds_key: str = "", platform: str = "", session_catalog: str = "") -> int:
    """SQL 파싱 기반 테이블/컬럼 lineage. io_tables=(sources, targets) 가 있으면 테이블은 그것을 우선.

    target_schema — 출력 테이블별 컬럼 순서(Hive hook ``outputColumns``). 컬럼 목록 없는 INSERT 를 위치로 매핑.
    카탈로그 — SQL 의 3단 이름(``parsed.table_catalogs``), 없으면 세션 카탈로그(``session_catalog``).
    """
    parsed = _parser.parse(sql, dialect=dialect, target_schema=target_schema or None)
    sources, targets = io_tables if io_tables else (None, None)
    if parsed is not None:
        if not sources:
            sources = parsed.source_tables
        if not targets:
            targets = parsed.target_tables
    if not sources or not targets:
        return 0

    named = parsed.table_catalogs if parsed is not None else {}

    def catalog_of(table: str) -> str:
        return _norm_catalog(platform, named.get(table) or session_catalog)

    ql_records = []
    seen = set()
    for target in targets:
        for source in sources:
            if (source, target) in seen:
                continue
            seen.add((source, target))
            rec = get_or_create_query_lineage(session, hist_id, source, target, ds_key,
                                              catalog_of(source), catalog_of(target))
            if rec is not None:
                ql_records.append(rec)
    if parsed is not None and ql_records:
        _save_column_lineage(session, ql_records, parsed)
    return len(ql_records)


def _process_row(session, platform, dialect, io_kind, row) -> int:
    """query_history 1행 → lineage 저장. 저장한 테이블 엣지 수를 반환한다.

    Trino 는 native io → (없으면) SQL 파싱, Hive 는 hook 권위 io + SQL 파서(컬럼 매핑),
    Impala/StarRocks 는 SQL 파싱만 쓴다.
    """
    sql = row.sql_text
    ds_key = _norm_datasource(getattr(row, "ds_key", None))
    session_catalog = getattr(row, "session_catalog", None) or ""
    if io_kind == "trino_struct":
        # Trino: native io 우선. io 없으면 파싱 폴백.
        n = _trino_lineage(session, row.id, row.inputs_json, row.output_json, sql, ds_key, session_catalog)
        if n:
            return n
        return _parsed_lineage(session, row.id, sql, dialect, None, None, ds_key, platform,
                               session_catalog) if sql else 0

    io_tables = None
    target_schema = None
    if io_kind == "hive_tables":
        # Hive: hook 권위 입출력 테이블명(JSON 배열) 우선.
        try:
            # Hive 내부 가짜 테이블(_dummy_database._dummy_table)은 실제 출처가 아니므로 뺀다
            src = drop_internal_tables(json.loads(row.inputs_json)) if row.inputs_json else None
            tgt = drop_internal_tables(json.loads(row.outputs_json)) if row.outputs_json else None
            if src or tgt:
                io_tables = (src or [], tgt or [])
        except (json.JSONDecodeError, TypeError) as e:
            logger.warning("Hive hook 입출력 JSON 파싱 실패 — SQL 파싱으로 대체: id=%s error=%s", row.id, e)
            io_tables = None
        try:
            cols = json.loads(row.output_columns_json) if row.output_columns_json else None
            target_schema = cols if isinstance(cols, dict) else None
        except (json.JSONDecodeError, TypeError, AttributeError):
            target_schema = None
    if not sql:
        return 0
    return _parsed_lineage(session, row.id, sql, dialect, io_tables, target_schema, ds_key, platform,
                           session_catalog)


# ---------------------------------------------------------------------------
# 워터마크 배치
# ---------------------------------------------------------------------------

def _get_offset(session, partition: str) -> int:
    """플랫폼(파티션) 워터마크 — 마지막으로 처리한 query_history id (없으면 0)."""
    row = session.get(LineageIngestOffset, partition)
    return row.last_event_id if row else 0


def _set_offset(session, partition: str, last_id: int) -> None:
    """플랫폼(파티션) 워터마크를 갱신(없으면 생성)한다 — 커밋은 호출자 몫."""
    row = session.get(LineageIngestOffset, partition)
    if row is None:
        session.add(LineageIngestOffset(partition_key=partition, last_event_id=last_id))
    else:
        row.last_event_id = last_id


def _recv_stale_expr(dialect: str) -> str:
    """``received_at`` 이 ``:rgrace`` 초보다 오래됐는지(1/0, NULL 이면 NULL) — DB 자신의 시계로 비교.

    MariaDB TIMESTAMP 는 세션 TZ 의 naive 값으로 돌아오므로 파이썬에서 UTC 로 간주해 나이를 재면
    KST(+09:00) 서버에서 9시간 어려 보인다(정체 RUNNING 행이 grace 를 넘지 못해 워터마크가 막힘).
    ``_ripe_expr`` 와 같은 방식으로 비교를 SQL 안에서 CURRENT_TIMESTAMP 기준으로 한다.
    """
    if dialect in ("mysql", "mariadb"):
        cutoff = "CURRENT_TIMESTAMP - INTERVAL :rgrace SECOND"
    elif dialect == "sqlite":
        cutoff = "datetime('now', '-' || :rgrace || ' seconds')"
    else:
        cutoff = "CURRENT_TIMESTAMP - (:rgrace * INTERVAL '1 second')"
    return (f"CASE WHEN received_at IS NULL THEN NULL "
            f"WHEN received_at <= {cutoff} THEN 1 ELSE 0 END")


def _select_cols(platform: str, io_kind: str, sql_col: str, dialect: str = "sqlite") -> str:
    """플랫폼별 SELECT 컬럼 목록 — 공통(id·SQL·상태·엔진) + 세션 카탈로그 + 진행 중 판정용 시각 + 저장된 io 컬럼."""
    status_col = _STATUS[platform][0]
    # 'sql' 은 MariaDB 예약어. datasource_id 는 쿼리를 실행한 엔진(데이터 소스 식별자).
    base = f"id, {sql_col} AS sql_text, {status_col} AS q_status, datasource_id AS ds_key"
    if platform in _SESSION_CATALOG_PLATFORMS:
        base += ", catalog AS session_catalog"
    if _STATUS[platform][2]:  # 진행 중 상태가 있는 플랫폼 — 정체 판정용 시각
        base += f", start_time, received_at, {_recv_stale_expr(dialect)} AS recv_stale"
    if io_kind == "hive_tables":
        return base + ", inputs_json, outputs_json, output_columns_json"
    if io_kind == "trino_struct":
        return base + ", inputs_json, output_json"
    return base


def _is_stale(row, now: datetime, grace_sec: float) -> bool:
    """진행 중 행이 grace 를 넘겼는지.

    hook 시작시각(epoch ms, TZ 무관) 우선. 없으면(0/NULL) 수신 시각 — SQL 이 DB 시계로 계산한
    ``recv_stale`` 를 쓴다(naive TIMESTAMP 의 TZ 해석 오류 회피). 그 컬럼이 없는 행(직접 호출)만
    파이썬 계산(:func:`_row_age_sec`)으로 폴백한다.
    """
    start_ms = getattr(row, "start_time", None)
    if start_ms:
        try:
            return now.timestamp() - int(start_ms) / 1000.0 > grace_sec
        except (TypeError, ValueError):
            pass
    stale = getattr(row, "recv_stale", None)
    if stale is not None:
        return bool(int(stale))
    if hasattr(row, "recv_stale"):  # SQL 계산 결과 NULL = received_at 없음 → 판정 불가
        return False
    age = _row_age_sec(row, now)
    return age is not None and age > grace_sec


def _row_age_sec(row, now: datetime) -> float | None:
    """행 나이(초). hook 시작시각(epoch ms) 우선, 없으면(0/NULL) 수신 시각. 둘 다 없으면 None.

    수신 시각 경로는 naive 값을 UTC 로 간주한다 — 배치는 이 대신 SQL 의 ``recv_stale`` 를 쓴다.
    """
    start_ms = getattr(row, "start_time", None)
    if start_ms:
        try:
            return now.timestamp() - int(start_ms) / 1000.0
        except (TypeError, ValueError):
            pass
    received = getattr(row, "received_at", None)
    if isinstance(received, str):  # sqlite 는 문자열로 돌려줄 수 있음
        try:
            received = datetime.fromisoformat(received)
        except ValueError:
            received = None
    if isinstance(received, datetime):
        if received.tzinfo is None:  # naive 는 UTC 로 간주(sqlite CURRENT_TIMESTAMP 등)
            received = received.replace(tzinfo=timezone.utc)
        return (now - received).total_seconds()
    return None


def _classify(platform: str, row, now: datetime, grace_sec: float) -> str:
    """행 상태 → ``"process"`` | ``"skip"``(실패 등 비성공 종료) | ``"wait"``(아직 진행 중)."""
    _col, success, pending = _STATUS[platform]
    status = (row.q_status or "").strip().upper()
    if not status or status in success:
        return "process"
    if status in pending:
        if _is_stale(row, now, grace_sec):
            # 종료 이벤트 유실(hook 크래시 등)로 영원히 RUNNING 인 행이 파티션 전체를 막지 않도록.
            logger.warning("lineage: %s id=%s 가 %ds 넘게 %s — 종료 이벤트 유실로 보고 건너뜀",
                           platform, row.id, int(grace_sec), status)
            return "skip"
        return "wait"
    return "skip"


# 수집 후 이 시간(초)이 지난 행만 처리 — id 는 할당 순서일 뿐 커밋 순서가 아니므로, 더 작은 id 의
# 미커밋 트랜잭션이 끝날 시간을 준다(analyzer ``ARGUS_RELATIONSHIP_INGEST_GRACE_SECONDS`` 와 같은 규칙).
_DEFAULT_INGEST_GRACE_SEC = 120


def run_lineage_batch(settings=None, batch: int = 2000, max_batches: int = 100000,
                      running_grace_sec: float | None = None,
                      ingest_grace_sec: float | None = None) -> dict:
    """플랫폼별 query_history 를 워터마크 이후로 읽어 write-lineage 적재.

    **성공 종료된 쿼리만** 처리한다(``_STATUS``). 실패 쿼리는 워터마크만 넘기고 lineage 를 만들지 않는다.

    진행 중 행과 워터마크: Hive 는 RUNNING 으로 먼저 저장된 행이 나중에 SUCCESS/FAILED 로 *같은 id*
    에 병합된다. id 워터마크가 RUNNING 행을 지나치면 그 쿼리는 성공해도 다시 읽히지 않으므로,
    **첫 진행 중 행 직전까지만** 처리하고 워터마크를 거기서 멈춘다(그 뒤 행들은 다음 실행에서 재시도).
    대가로 오래 도는 쿼리 하나가 그 뒤 쿼리들의 lineage 를 종료 시까지 지연시킨다. 종료 이벤트가
    유실되어 영원히 RUNNING 인 행은 ``running_grace_sec``(기본 24h, settings
    ``lineage_running_grace_sec``) 초과 시 건너뛴다 — 그 뒤 늦게 성공해도 lineage 는 생성되지 않는다.

    커밋 순서: SERIAL/AUTO_INCREMENT id 는 할당 순서라, 동시 적재 중 id 102 가 101 보다 먼저 커밋되면
    102 까지 읽어 워터마크를 올리는 순간 101 은 영원히 누락된다. 그래서 ``received_at`` 이
    ``ingest_grace_sec``(기본 120s, settings ``lineage_ingest_grace_sec``) 이상 지난 행만 처리하고, 처음
    만나는 "너무 새로운" 행에서 멈춘다(다음 실행에서 재시도).

    Returns {"events", "lineage", "failed", "skipped_edges", "per_platform": {platform: {"events": n,
    "lineage": m, "failed": f, "skipped_edges": k, "waiting": bool}}}. ``failed`` = 처리 중 예외로
    savepoint 롤백된 행 수(워터마크는 전진). ``skipped_edges`` = 저장하지 못하고 건너뛴 테이블 엣지 수
    (이름 길이 초과, MariaDB 접두 UNIQUE 충돌 등 — WARNING 로그 동반).
    """
    if ingest_grace_sec is None:
        ingest_grace_sec = getattr(settings, "lineage_ingest_grace_sec", None)
        if ingest_grace_sec is None:
            ingest_grace_sec = _DEFAULT_INGEST_GRACE_SEC
    ingest_grace_sec = max(0, int(ingest_grace_sec))
    if running_grace_sec is None:
        # 0 도 유효한 설정(RUNNING 행을 기다리지 않음)이므로 ``or`` 가 아니라 None 만 기본값으로 바꾼다
        running_grace_sec = getattr(settings, "lineage_running_grace_sec", None)
        if running_grace_sec is None:
            running_grace_sec = _DEFAULT_RUNNING_GRACE_SEC
    running_grace_sec = max(0, int(running_grace_sec))
    per_platform: dict[str, dict] = {}
    for platform, table, sql_col, dialect, io_kind in _PLATFORMS:
        events = 0
        lineage = 0
        failed = 0
        waiting = False
        session = get_session()
        session.info[_SKIPPED_EDGES_KEY] = 0
        try:
            db_dialect = session.get_bind().dialect.name
            cols = _select_cols(platform, io_kind, sql_col, db_dialect)
            ripe = _ripe_expr(db_dialect)
            offset = _get_offset(session, platform)
            logger.debug("lineage 배치 시작: platform=%s offset=%d", platform, offset)
            for _ in range(max_batches):
                rows = session.execute(text(
                    f"SELECT {cols}, {ripe} AS ripe FROM {table} "
                    f"WHERE id > :after ORDER BY id ASC LIMIT :lim"
                ), {"after": offset, "lim": batch, "grace": ingest_grace_sec,
                    "rgrace": int(running_grace_sec)}).fetchall()
                if not rows:
                    break
                now = datetime.now(timezone.utc)
                for row in rows:
                    if not int(row.ripe):
                        waiting = True  # 수집 직후 — 더 작은 id 의 미커밋 행을 기다리며 여기서 멈춤
                        break
                    verdict = _classify(platform, row, now, running_grace_sec)
                    if verdict == "wait":
                        waiting = True  # 진행 중 — 워터마크를 이 행 앞에서 멈춤
                        break
                    if verdict == "process":
                        # 행 단위 savepoint — 한 쿼리 실패(DB 오류 포함)가 배치 트랜잭션을 깨지 않도록
                        sp = session.begin_nested()
                        try:
                            lineage += _process_row(session, platform, dialect, io_kind, row)
                            sp.commit()
                        except Exception as e:
                            sp.rollback()
                            failed += 1
                            logger.warning("lineage row failed (%s id=%s): %s", platform, row.id, e)
                    events += 1
                    offset = row.id
                _set_offset(session, platform, offset)
                session.commit()
                if waiting:
                    break
        except Exception:
            session.rollback()
            logger.exception("lineage batch failed for %s", platform)
        finally:
            skipped_edges = session.info.pop(_SKIPPED_EDGES_KEY, 0)
            session.close()
        per_platform[platform] = {"events": events, "lineage": lineage, "failed": failed,
                                  "skipped_edges": skipped_edges, "waiting": waiting}
        logger.debug("lineage 배치 완료: platform=%s events=%d lineage=%d failed=%d skipped_edges=%d "
                     "waiting=%s", platform, events, lineage, failed, skipped_edges, waiting)
    total_events = sum(p["events"] for p in per_platform.values())
    total_lineage = sum(p["lineage"] for p in per_platform.values())
    total_failed = sum(p["failed"] for p in per_platform.values())
    total_skipped = sum(p["skipped_edges"] for p in per_platform.values())
    return {"events": total_events, "lineage": total_lineage, "failed": total_failed,
            "skipped_edges": total_skipped, "per_platform": per_platform}
