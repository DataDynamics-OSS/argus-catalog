# SPDX-License-Identifier: Apache-2.0
"""Cloudera Manager REST API 기반 Impala 쿼리 수집기.

CM ``/impalaQueries`` 엔드포인트를 주기적으로 폴링해 종료된(FINISHED/EXCEPTION) 쿼리를 DB 에
저장한다. 새로 저장된 쿼리는 스케줄러(``ImpalaCollectorScheduler``)가 lineage 파서로 넘긴다.

Cloudera Manager API:
  GET /api/v{ver}/clusters/{cluster}/services/{service}/impalaQueries
  - Basic 인증(username/password)
  - TLS 지원(인증서 검증 생략 옵션 포함)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import requests
import urllib3

from sync.core.database import get_session
from sync.datasources.impala.models import ImpalaQueryHistory

logger = logging.getLogger(__name__)


class ImpalaQueryCollector:
    """Cloudera Manager API 에서 Impala 쿼리 이력을 수집한다(폴링 커서는 인스턴스 메모리에 보관)."""

    def __init__(
        self,
        cm_host: str,
        cm_port: int,
        cm_username: str,
        cm_password: str,
        cluster_name: str,
        service_name: str,
        datasource_id: str,
        tls_enabled: bool = False,
        tls_verify: bool = True,
        api_version: int = 19,
    ) -> None:
        self.datasource_id = datasource_id
        self.cluster_name = cluster_name
        self.service_name = service_name
        self.api_version = api_version

        scheme = "https" if tls_enabled else "http"
        self.base_url = (
            f"{scheme}://{cm_host}:{cm_port}/api/v{api_version}"
            f"/clusters/{cluster_name}/services/{service_name}/impalaQueries"
        )
        self.auth = (cm_username, cm_password)
        self.verify = tls_verify if tls_enabled else True

        # Suppress InsecureRequestWarning when TLS cert verification is off
        if tls_enabled and not tls_verify:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        self._last_poll_time: datetime | None = None

    def collect(self) -> list[ImpalaQueryHistory]:
        """CM 에서 새 Impala 쿼리를 폴링해 저장한다.

        첫 폴링(커서 없음)은 오늘 0시(UTC)부터 조회한다. 구간을 모두 받은 경우에만 커서를 전진한다.

        Returns:
            새로 저장된 ImpalaQueryHistory 목록(기존 Agent 행을 갱신한 것은 제외).
        """
        now = datetime.now(timezone.utc)
        from_time = self._last_poll_time or datetime(
            now.year, now.month, now.day, tzinfo=timezone.utc,
        )

        logger.debug("Impala CM 폴링: from=%s to=%s", from_time.isoformat(), now.isoformat())
        queries, complete = self._fetch_queries(from_time, now)
        # 일부 페이지만 받아도 저장은 한다(query_id dedup 으로 재조회 시 중복 없음).
        # 저장 실패는 예외로 전파되어 커서가 전진하지 않는다.
        records = self._save_queries(queries) if queries else []

        if complete:
            self._last_poll_time = now
        else:
            # CM 장애/타임아웃 — 커서를 유지(최초 폴링이면 시작 시각으로 고정)해 다음 폴링이
            # 같은 구간부터 재시도하게 한다. 전진시키면 장애 구간이 영구 누락된다.
            self._last_poll_time = from_time
            logger.warning(
                "Impala CM fetch incomplete — cursor kept at %s, will retry next poll",
                from_time.isoformat(),
            )

        if not queries:
            logger.debug("Impala CM 폴링 결과 없음: cluster=%s service=%s",
                         self.cluster_name, self.service_name)
            return records

        logger.info(
            "Collected %d Impala queries (%d new) from CM %s/%s",
            len(queries), len(records), self.cluster_name, self.service_name,
        )
        return records

    def _fetch_queries(
        self, from_time: datetime, to_time: datetime,
    ) -> tuple[list[dict], bool]:
        """CM API 에서 구간 내 종료된 Impala 쿼리를 페이지(100건) 단위로 모두 가져온다.

        Returns:
            (queries, complete): complete 는 구간의 모든 페이지를 오류 없이 받았는지 여부.
        """
        all_queries: list[dict] = []
        offset = 0
        limit = 100

        while True:
            params = {
                "from": from_time.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "to": to_time.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "filter": "queryState = FINISHED OR queryState = EXCEPTION",
                "limit": limit,
                "offset": offset,
            }

            try:
                resp = requests.get(
                    self.base_url,
                    params=params,
                    auth=self.auth,
                    verify=self.verify,
                    timeout=30,
                )
                resp.raise_for_status()
                data = resp.json()
            except (requests.RequestException, ValueError) as e:
                logger.error("Failed to fetch Impala queries from CM: %s", e)
                return all_queries, False

            queries = data.get("queries", [])
            if not queries:
                break

            all_queries.extend(queries)
            logger.debug("Impala CM 페이지 수신: offset=%d count=%d", offset, len(queries))

            if len(queries) < limit:
                break
            offset += limit

        return all_queries, True

    def _save_queries(self, queries: list[dict]) -> list[ImpalaQueryHistory]:
        """쿼리를 DB 에 저장한다 — 이미 있는 query_id 는 건너뛰되, Agent 가 먼저 저장한
        PLANNED 행은 CM 의 실제 상태·상세로 갱신한다.

        Raises:
            Exception: DB 오류 시 롤백 후 전파(커서 전진 방지).
        """
        session = get_session()
        records: list[ImpalaQueryHistory] = []
        seen: set[str] = set()
        # 기존 Agent 행을 CM 값으로 갱신했는지. session.dirty 로는 안 된다 — 다음 조회의 autoflush 가
        # UPDATE 를 내보내면 dirty 에서 빠져 commit 이 생략되고, close() 가 갱신을 롤백한다.
        updated = False
        try:
            for q in queries:
                query_id = q.get("queryId", "")
                # 페이지 경계가 밀려 같은 쿼리가 두 번 올 수 있다 — 배치 내 중복도 skip
                # (안 하면 UNIQUE 위반으로 배치 전체가 롤백되고 같은 구간을 무한 재시도)
                if not query_id or query_id in seen:
                    continue
                seen.add(query_id)

                # Skip if already collected
                existing = (
                    session.query(ImpalaQueryHistory)
                    .filter_by(query_id=query_id)
                    .first()
                )
                if existing:
                    # Agent 가 실제 queryId 로 먼저 저장한 행(PLANNED)이면 CM 의 실제 상태·상세로 갱신.
                    # lineage 는 Agent 수신 시 이미 처리됐으므로 records 에는 넣지 않는다(이중 처리 방지).
                    if existing.query_state == "PLANNED":
                        _apply_cm_details(existing, q)
                        updated = True
                    continue

                record = ImpalaQueryHistory(
                    query_id=query_id,
                    query_type=q.get("queryType"),
                    query_state=q.get("queryState"),
                    statement=q.get("statement"),
                    database=q.get("database"),
                    username=q.get("user"),
                    coordinator_host=_extract_host(q.get("coordinator")),
                    start_time=_parse_datetime(q.get("startTime")),
                    end_time=_parse_datetime(q.get("endTime")),
                    duration_ms=q.get("durationMillis"),
                    rows_produced=q.get("rowsProduced"),
                    datasource_id=self.datasource_id,
                )
                session.add(record)
                records.append(record)

            if records or updated:
                session.commit()
                for r in records:
                    session.refresh(r)
            logger.debug("Impala 쿼리 저장: received=%d new=%d agent_rows_updated=%s",
                         len(queries), len(records), updated)

            return records
        except Exception:
            session.rollback()
            logger.exception("Failed to save Impala queries")
            raise
        finally:
            session.close()


def _apply_cm_details(record: ImpalaQueryHistory, q: dict) -> None:
    """CM 쿼리 정보로 Agent 행의 상태·실행 상세를 채운다(statement/plan/사용자 정보는 Agent 값 유지)."""
    record.query_state = q.get("queryState") or record.query_state
    record.query_type = q.get("queryType") or record.query_type
    record.database = q.get("database") or record.database
    record.coordinator_host = _extract_host(q.get("coordinator")) or record.coordinator_host
    record.start_time = _parse_datetime(q.get("startTime")) or record.start_time
    record.end_time = _parse_datetime(q.get("endTime")) or record.end_time
    if q.get("durationMillis") is not None:
        record.duration_ms = q.get("durationMillis")
    if q.get("rowsProduced") is not None:
        record.rows_produced = q.get("rowsProduced")


def _extract_host(coordinator: dict | None) -> str | None:
    """CM ApiHostRef 객체에서 호스트 식별자(``hostId`` 우선, 없으면 ``hostname``)를 꺼낸다."""
    if coordinator and isinstance(coordinator, dict):
        return coordinator.get("hostId") or coordinator.get("hostname")
    return None


def _parse_datetime(value: str | None) -> datetime | None:
    """CM API 의 ISO 8601 시각 문자열을 datetime 으로 변환한다(실패하면 None)."""
    if not value:
        return None
    try:
        # CM returns: "2026-03-21T14:30:45.123Z"
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
