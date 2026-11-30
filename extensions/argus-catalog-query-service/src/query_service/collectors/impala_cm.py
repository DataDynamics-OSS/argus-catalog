# SPDX-License-Identifier: Apache-2.0
"""Impala 쿼리 수집 (Cloudera Manager REST API 폴러).

push 기반 Java Agent(``/collector/impala/query``) 외의 **pull 수집 경로**다. Cloudera Manager 의
``/impalaQueries`` 엔드포인트를 주기적으로 폴링해 새로 완료된 쿼리를 ``ImpalaQueryHistory`` 에
저장한다. 저장만 하며(파싱 없음), lineage/관계는 배치가 ``query_history`` 를 읽어 처리한다.

Cloudera Manager API:
  GET /api/v{ver}/clusters/{cluster}/services/{service}/impalaQueries
  - Basic Auth(username/password)
  - TLS 지원(인증서 검증 생략 가능)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import requests
import urllib3

from query_service.collectors.impala import AGENT_PLANNED_STATE, find_cross_source_duplicate
from query_service.collectors.models import ImpalaQueryHistory
from query_service.database import get_session

logger = logging.getLogger(__name__)


class ImpalaQueryCollector:
    """Cloudera Manager API 에서 Impala 쿼리 이력을 수집해 저장한다."""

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

        # TLS 인증서 검증을 끈 경우, urllib3 의 InsecureRequestWarning 소음을 억제.
        if tls_enabled and not tls_verify:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        # 마지막 폴링 시각 — 다음 폴링의 from 시각으로 사용(증분 수집).
        self._last_poll_time: datetime | None = None

    def collect(self) -> list[ImpalaQueryHistory]:
        """CM 을 폴링해 신규 Impala 쿼리를 저장하고, 저장·갱신된 레코드 목록을 반환한다.

        반환 목록에는 새로 만든 행뿐 아니라 CM 상세로 갱신한 Agent 행(PLANNED 갱신·``agent-*`` 병합)도
        포함된다. 조회 구간은 (직전 폴링 시각 ~ 현재). 최초 호출은 '오늘 0시(UTC) ~ 현재' 를 본다.
        """
        now = datetime.now(timezone.utc)
        from_time = self._last_poll_time or datetime(
            now.year, now.month, now.day, tzinfo=timezone.utc,
        )
        logger.debug("CM Impala 쿼리 폴링: from=%s to=%s datasource=%s",
                     from_time.isoformat(), now.isoformat(), self.datasource_id)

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
                "CM 조회 미완료 — 커서를 %s 에 유지, 다음 폴링에서 재시도", from_time.isoformat(),
            )

        if not queries:
            logger.debug("CM 폴링 결과 없음: complete=%s", complete)
            return records

        logger.info(
            "Impala 쿼리 %d건 수집(저장·갱신 %d건) — CM %s/%s",
            len(queries), len(records), self.cluster_name, self.service_name,
        )
        return records

    def _fetch_queries(
        self, from_time: datetime, to_time: datetime,
    ) -> tuple[list[dict], bool]:
        """CM API 에서 해당 구간의 Impala 쿼리를 페이지 단위로 모두 가져온다.

        완료/예외 상태(FINISHED, EXCEPTION)만 필터링한다.
        Returns (queries, complete) — complete 는 모든 페이지를 오류 없이 받았는지 여부.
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
                    self.base_url, params=params, auth=self.auth,
                    verify=self.verify, timeout=30,
                )
                resp.raise_for_status()
                data = resp.json()
            except (requests.RequestException, ValueError) as e:
                logger.error("CM 에서 Impala 쿼리 조회 실패: %s", e)
                return all_queries, False

            queries = data.get("queries", [])
            logger.debug("CM 쿼리 페이지 수신: offset=%d count=%d", offset, len(queries))
            if not queries:
                break
            all_queries.extend(queries)
            if len(queries) < limit:   # 마지막 페이지
                break
            offset += limit

        return all_queries, True

    def _save_queries(self, queries: list[dict]) -> list[ImpalaQueryHistory]:
        """쿼리들을 DB 에 저장하되 이미 수집된 query_id 는 건너뛴다(멱등)."""
        session = get_session()
        records: list[ImpalaQueryHistory] = []
        seen: set[str] = set()
        try:
            for q in queries:
                query_id = q.get("queryId", "")
                # 페이지 경계가 밀려 같은 쿼리가 두 번 올 수 있다 — 배치 내 중복도 skip
                # (안 하면 UNIQUE 위반으로 배치 전체가 롤백되고 같은 구간을 무한 재시도)
                if not query_id or query_id in seen:
                    continue
                seen.add(query_id)
                # 이미 수집된 쿼리면 skip — 단, 실제 query id 를 보내는 Agent 가 계획 단계에서 저장한
                # 행(PLANNED)이면 CM 의 실제 상태(FINISHED/EXCEPTION)·실행 상세로 갱신한다.
                existing = (
                    session.query(ImpalaQueryHistory)
                    .filter_by(query_id=query_id)
                    .first()
                )
                if existing is not None:
                    if existing.query_state == AGENT_PLANNED_STATE:
                        logger.debug("CM 쿼리 %s 로 Agent(PLANNED) 행 갱신", query_id)
                        _apply_cm_details(existing, q)
                        records.append(existing)
                    continue
                # 구 Java Agent(실제 query id 없음, ``agent-*``)가 이미 저장한 같은 쿼리면 새 행을 만들지 않고
                # 그 행을 실제 id·CM 상세로 승격한다 — 같은 쿼리 2건 저장(join_count 2배) 방지.
                agent_row = find_cross_source_duplicate(
                    session, from_agent=True, datasource_id=self.datasource_id,
                    statement=q.get("statement"), username=q.get("user"),
                    start_time=_parse_datetime(q.get("startTime")),
                )
                if agent_row is not None:
                    logger.debug("CM 쿼리 %s 를 Agent 행 %s 와 병합", query_id, agent_row.query_id)
                    agent_row.query_id = query_id
                    _apply_cm_details(agent_row, q)
                    records.append(agent_row)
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

            if records:
                session.commit()
                for r in records:
                    session.refresh(r)
            return records
        except Exception:
            session.rollback()
            logger.exception("Impala 쿼리 저장 실패")
            raise
        finally:
            session.close()


def _apply_cm_details(row: ImpalaQueryHistory, q: dict) -> None:
    """Agent 가 저장한 행에 CM 의 실행 결과(상태·종료시각·소요·결과 행수 등)를 덮어쓴다.

    상태는 CM 값이 권위(Agent 의 PLANNED → FINISHED/EXCEPTION). SQL·사용자는 Agent 값 유지.
    """
    row.query_type = q.get("queryType") or row.query_type
    row.query_state = q.get("queryState") or row.query_state
    row.database = q.get("database") or row.database
    row.username = row.username or q.get("user")
    row.coordinator_host = _extract_host(q.get("coordinator")) or row.coordinator_host
    row.start_time = _parse_datetime(q.get("startTime")) or row.start_time
    row.end_time = _parse_datetime(q.get("endTime")) or row.end_time
    row.duration_ms = q.get("durationMillis") if q.get("durationMillis") is not None else row.duration_ms
    row.rows_produced = q.get("rowsProduced") if q.get("rowsProduced") is not None else row.rows_produced


def _extract_host(coordinator: dict | None) -> str | None:
    """CM 의 ApiHostRef 객체에서 호스트 식별자를 뽑는다(프로파일 fetch 시 coordinator 접근용)."""
    if coordinator and isinstance(coordinator, dict):
        return coordinator.get("hostId") or coordinator.get("hostname")
    return None


def _parse_datetime(value: str | None) -> datetime | None:
    """CM 의 ISO 8601 시각 문자열(예: '2026-03-21T14:30:45.123Z')을 datetime 으로 파싱."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
