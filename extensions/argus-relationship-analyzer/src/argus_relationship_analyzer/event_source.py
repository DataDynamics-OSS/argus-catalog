# SPDX-License-Identifier: Apache-2.0
"""관계 분석 이벤트 소스 — 쿼리 이벤트를 파티션·워터마크 단위로 공급한다.

기본 구현은 DB-log(``query_history`` 테이블)다. analyzer 는 이 인터페이스에만 의존하므로
추후 Kafka/Redpanda consumer 등으로 교체해도 analyzer 코드는 그대로다.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import text

logger = logging.getLogger(__name__)


@dataclass
class QueryEvent:
    """analyzer 가 처리할 쿼리 이벤트 한 건(query_history 1행)."""

    event_id: int               # 파티션 내 단조 증가 id (워터마크용)
    query_id: str
    sql: str | None
    datasource_id: str | None
    query_user: str | None
    partition: str              # 플랫폼(trino/hive/impala/starrocks)
    # 성공 종료(또는 상태 미상)면 True. 실패·정체 RUNNING 은 False — 워터마크만 넘기고 관측치를 만들지 않는다(DEF-006).
    succeeded: bool = True


# 플랫폼 → (query_history 테이블, SQL 컬럼, datasource 컬럼). datasource 컬럼이 None 이면 NULL 로
# 선택하고 analyzer 가 플랫폼명으로 폴백한다(현재는 4개 플랫폼 모두 datasource_id 를 가진다).
_PLATFORMS: list[tuple[str, str, str, str | None]] = [
    ("trino", "argus_collector_trino_query_history", "statement", "datasource_id"),
    ("hive", "argus_collector_hive_query_history", "query", "datasource_id"),
    ("impala", "argus_collector_impala_query_history", "statement", "datasource_id"),
    ("starrocks", "argus_collector_starrocks_query_history", "statement", "datasource_id"),
]


# 성공 종료된 쿼리의 조인만 관측치로 쓴다 — 실패(문법·권한 오류 등)·진행 중 쿼리의 조인은 관계 근거가 아니다(DEF-006).
#   플랫폼: (상태 컬럼, 성공 상태들, 진행 중(비종료) 상태들). query-service 리니지 배치(``lineage/batch.py`` ``_STATUS``)와 같은 규칙:
#   - hive:      hook RUNNING(pre) → SUCCESS/FAILED(post) 가 query_id 로 *같은 행*에 병합된다
#   - impala:    CM 수집 FINISHED/EXCEPTION, Java Agent 는 계획 단계 캡처라 PLANNED(성공 여부 미상 → 처리)
#   - trino:     queryCompleted 이벤트만 — FINISHED/FAILED
#   - starrocks: AuditPlugin state — EOF(결과셋 성공)/OK(비조회 성공)/ERR(실패)
#   상태가 NULL/빈 값이면(구 수집기) 실패 증거가 없으므로 처리한다.
_STATUS: dict[str, tuple[str, set[str], set[str]]] = {
    "hive": ("status", {"SUCCESS"}, {"RUNNING"}),
    "impala": ("query_state", {"FINISHED", "PLANNED"}, set()),
    "trino": ("query_state", {"FINISHED"}, set()),
    "starrocks": ("state", {"EOF", "OK"}, set()),
}

# 진행 중 행이 이 시간(초)보다 오래되면 종료 이벤트 유실로 보고 건너뛴다. env ``ARGUS_RELATIONSHIP_RUNNING_GRACE_SECONDS``.
DEFAULT_RUNNING_GRACE_SECONDS = 24 * 3600


class EventSource(ABC):
    """쿼리 이벤트 공급 인터페이스 — 파티션 목록과 워터마크 이후 이벤트 조회."""

    @abstractmethod
    def partitions(self) -> list[str]:
        """처리할 파티션(플랫폼) 이름 목록."""
        ...

    @abstractmethod
    def fetch(self, session, partition: str, after_id: int, limit: int) -> list[QueryEvent]:
        """``after_id`` 초과 이벤트를 id 오름차순으로 최대 ``limit`` 건 반환한다."""
        ...


# 커밋 순서 ≠ id 순서 대비 안전 지연(초) 기본값. env ``ARGUS_RELATIONSHIP_INGEST_GRACE_SECONDS`` 로 조정.
DEFAULT_GRACE_SECONDS = 120


def _ripe_expr(dialect: str) -> str:
    """``received_at`` 이 grace 초 이상 지났는지(1/0) — DB 자신의 시계로 비교한다.

    PG 는 TIMESTAMPTZ, MariaDB 는 TIMESTAMP(세션 TZ)라 파이썬 시각을 바인딩하면 TZ 가 어긋날 수
    있으므로 비교는 SQL 안에서 CURRENT_TIMESTAMP 기준으로 한다. received_at NULL 은 오래된 것으로 본다.
    """
    if dialect in ("mysql", "mariadb"):
        cutoff = "CURRENT_TIMESTAMP - INTERVAL :grace SECOND"
    elif dialect == "sqlite":
        cutoff = "datetime('now', '-' || :grace || ' seconds')"
    else:
        cutoff = "CURRENT_TIMESTAMP - (:grace * INTERVAL '1 second')"
    return f"CASE WHEN received_at IS NULL OR received_at <= {cutoff} THEN 1 ELSE 0 END"


def _recv_stale_expr(dialect: str) -> str:
    """``received_at`` 이 ``:rgrace`` 초보다 오래됐는지(1/0, NULL 이면 NULL) — ``_ripe_expr`` 처럼 DB 시계로 비교."""
    if dialect in ("mysql", "mariadb"):
        cutoff = "CURRENT_TIMESTAMP - INTERVAL :rgrace SECOND"
    elif dialect == "sqlite":
        cutoff = "datetime('now', '-' || :rgrace || ' seconds')"
    else:
        cutoff = "CURRENT_TIMESTAMP - (:rgrace * INTERVAL '1 second')"
    return f"CASE WHEN received_at IS NULL THEN NULL WHEN received_at <= {cutoff} THEN 1 ELSE 0 END"


def classify(partition: str, status: str | None, start_ms, recv_stale, now: datetime,
             running_grace: int) -> str:
    """행 상태 → ``"process"`` | ``"skip"``(실패 등 비성공 종료·정체) | ``"wait"``(아직 진행 중).

    진행 중 행의 정체 판정은 hook 시작 시각(epoch ms) 우선, 없으면 DB 가 계산한 ``recv_stale``.
    """
    _col, success, pending = _STATUS[partition]
    st = (status or "").strip().upper()
    if not st or st in success:
        return "process"
    if st not in pending:
        return "skip"
    stale = None
    if start_ms:
        try:
            stale = now.timestamp() - int(start_ms) / 1000.0 > running_grace
        except (TypeError, ValueError):
            stale = None
    if stale is None and recv_stale is not None:
        stale = bool(int(recv_stale))
    if stale:
        logger.warning("relationship: %s 쿼리가 %ds 넘게 %s — 종료 이벤트 유실로 보고 건너뜀",
                       partition, running_grace, st)
        return "skip"
    return "wait"


class QueryHistoryEventSource(EventSource):
    """query_history 테이블을 단조 ``id`` 워터마크로 읽는 DB-log 이벤트 소스.

    SERIAL/AUTO_INCREMENT id 는 할당 순서일 뿐 커밋 순서가 아니다. 동시 적재 중 id 102 가 먼저
    커밋되고 101 이 나중에 커밋되면, 102 까지 읽어 워터마크를 올린 순간 101 은 영원히 누락된다.
    그래서 ``received_at`` 이 grace 초 이상 지난(=그보다 작은 id 의 진행 중 트랜잭션은 이미 커밋됐을)
    행만 읽고, id 순으로 처음 "너무 새로운" 행을 만나면 배치를 거기서 끊는다(다음 실행에서 처리).
    """

    def __init__(self, grace_seconds: int = DEFAULT_GRACE_SECONDS,
                 running_grace_seconds: int = DEFAULT_RUNNING_GRACE_SECONDS):
        self.grace_seconds = max(0, int(grace_seconds))
        self.running_grace_seconds = max(0, int(running_grace_seconds))

    def partitions(self) -> list[str]:
        """지원 플랫폼(trino/hive/impala/starrocks) 목록."""
        return [p[0] for p in _PLATFORMS]

    def fetch(self, session, partition: str, after_id: int, limit: int) -> list[QueryEvent]:
        """플랫폼 query_history 에서 ``after_id`` 이후 행을 읽는다.

        grace 가 지나지 않은 행을 만나면 거기서 끊는다(그 행과 이후 행은 다음 실행에서 처리).
        진행 중(Hive RUNNING) 행도 거기서 끊는다 — 완료 상태가 *같은 id* 에 병합되므로 워터마크가 그 행을
        지나치면 성공해도 다시 읽히지 않는다. 실패 등 비성공 종료 행은 ``succeeded=False`` 로 돌려준다
        (워터마크는 넘기되 관측치는 만들지 않음, DEF-006). 모르는 파티션이면 빈 목록.
        """
        cfg = next((p for p in _PLATFORMS if p[0] == partition), None)
        if cfg is None:
            logger.warning("알 수 없는 파티션 — 이벤트 없음으로 처리: partition=%s", partition)
            return []
        _, table, sql_col, ds_col = cfg
        ds_expr = ds_col if ds_col else "NULL"
        dialect = session.get_bind().dialect.name
        ripe = _ripe_expr(dialect)
        status_col, _ok, pending = _STATUS[partition]
        extra = f", start_time, {_recv_stale_expr(dialect)} AS recv_stale" if pending else ""
        rows = session.execute(text(f"""
            SELECT id, query_id, {sql_col} AS sql_text, {ds_expr} AS datasource_id, username,
                   {status_col} AS q_status, {ripe} AS ripe{extra}
            FROM {table}
            WHERE id > :after
            ORDER BY id ASC
            LIMIT :lim
        """), {"after": after_id, "lim": limit, "grace": self.grace_seconds,
               "rgrace": self.running_grace_seconds}).fetchall()
        now = datetime.now(timezone.utc)
        events: list[QueryEvent] = []
        for r in rows:
            if not int(r.ripe):
                # 이후 id 는 건너뛰지 않는다 — 워터마크가 이 행 앞에서 멈춰야 누락이 없다.
                logger.debug("grace 미경과 행에서 중단: partition=%s id=%s grace=%ds",
                             partition, r.id, self.grace_seconds)
                break
            verdict = classify(partition, r.q_status, getattr(r, "start_time", None),
                               getattr(r, "recv_stale", None), now, self.running_grace_seconds)
            if verdict == "wait":
                logger.debug("진행 중 쿼리에서 중단: partition=%s id=%s status=%s", partition, r.id, r.q_status)
                break
            events.append(QueryEvent(
                event_id=r.id, query_id=r.query_id, sql=r.sql_text,
                datasource_id=r.datasource_id, query_user=r.username, partition=partition,
                succeeded=verdict == "process",
            ))
        return events
