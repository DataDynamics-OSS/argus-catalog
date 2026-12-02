# SPDX-License-Identifier: Apache-2.0
"""정책 번들 캐시 — 변경 세대(epoch)가 그대로면 미리 만든 번들·ETag 를 그대로 돌려준다.

예전에는 정책 받기(``GET /ai-agents/{name}/policy``)마다 번들을 처음부터 조립하고(에이전트·도구·MCP 연결마다 배포·
실효 도구 조회) JSON 으로 만든 뒤 해시를 내어 ETag 를 비교했다. 그래서 바뀐 것이 없어 304 를 돌려줄 때도 비용이 같았다.

지금 구조
- ``catalog_policy_epoch``(한 행)의 ``epoch`` 는 번들에 영향을 주는 표를 바꾼 트랜잭션이 커밋될 때 같은 트랜잭션에서 1 씩 오른다.
  ORM 세션의 flush(추가·수정·삭제)와 ORM 으로 실행한 일괄 UPDATE/DELETE/INSERT 를 SQLAlchemy 이벤트로 잡는다
  (``install``). 감시 대상은 ``WATCHED_TABLES``, 관측용 컬럼만 바뀐 경우(호출 수·헬스 체크 등)는 올리지 않는다.
- 요청은 epoch 한 값만 읽고, 캐시에 같은 epoch 로 만든 번들이 있으면 그대로 쓴다. 다르면 다시 만든다(같은 에이전트를
  동시에 여러 요청이 다시 만들지 않게 하나만 만들고 나머지는 기다린다).
- 안전망: 캐시 항목은 ``MAX_AGE_SECONDS`` 가 지나면 epoch 와 관계없이 다시 만든다. 이벤트로 잡지 못하는 경로
  (원시 SQL 등)가 있어도 그 시간 안에 바로잡힌다.

epoch 는 DB 에 있으므로 프로세스·인스턴스가 여럿이어도 어느 쪽에서 바꾼 정책이든 모두 다시 만든다.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass

from sqlalchemy import event, select, text
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

MAX_AGE_SECONDS = 60.0
MAX_ENTRIES = 10000

# 번들 조립(service.get_policy_bundle · mcp_servers.service.effective_tools_for_link)과
# MCP 배포 정책 번들(mcp_servers.bundle — 승인·에이전트 리소스 범위 포함)이 읽는 표
WATCHED_TABLES = frozenset({
    "catalog_ai_agents",
    "catalog_ai_agent_tools",
    "catalog_ai_agent_mcp_servers",
    "catalog_ai_agent_data_access",
    "catalog_mcp_servers",
    "catalog_mcp_server_tool_groups",
    "catalog_mcp_server_tools",
    "catalog_mcp_deployments",
    "catalog_mcp_deployment_group_states",
    "catalog_mcp_deployment_tool_states",
    "catalog_mcp_resource_scopes",
})

# 이 컬럼만 바뀌면 번들이 그대로다 — 관측·통계·헬스 체크 값
OBSERVED_COLUMNS = {
    "catalog_ai_agents": frozenset({
        "usage_count", "last_invoked_at", "latency_p50", "latency_p95", "error_rate", "avg_token_usage",
        "reputation_score", "cost_per_call",
    }),
    "catalog_mcp_deployments": frozenset({
        "policy_pulled_at", "policy_pulled_version", "policy_pull_instance", "health_fail_count", "health_status",
        "last_health_check_at", "latency_ms", "instance_id", "observed_hash", "last_observed_at", "observed_source",
        "ingest_token_hash", "ingest_token_hint", "ingest_token_created_at", "findings_evaluated_at",
    }),
    # 노출 상태 관측 시각 — 수집마다 바뀌지만 번들에는 실리지 않는다
    "catalog_mcp_deployment_tool_states": frozenset({"observed_at"}),
}
# 번들에 실리지 않는 컬럼. updated_at 은 무시하지 않는다 — 코드가 직접 넣으면(정책 버전 올리기) 번들의
# policy_version 이 바뀐다. onupdate 로 flush 때 채워지는 값은 flush 전 변경 이력에 없으므로 여기에 걸리지 않는다.
_ALWAYS_IGNORED = frozenset({"updated_by"})

SKIP_OPTION = "argus_skip_policy_epoch"

_BUMP_SQL = text("UPDATE catalog_policy_epoch SET epoch = epoch + 1, updated_at = CURRENT_TIMESTAMP WHERE id = 1")


def _table_of(obj) -> str | None:
    table = getattr(type(obj), "__table__", None)
    return getattr(table, "name", None)


def _changes_policy(obj) -> bool:
    """수정된 객체가 번들에 영향을 주는 컬럼을 바꿨는지."""
    table = _table_of(obj)
    ignored = OBSERVED_COLUMNS.get(table, frozenset()) | _ALWAYS_IGNORED
    state = sa_inspect(obj)
    for attr in state.mapper.column_attrs:
        if attr.key in ignored:
            continue
        hist = state.attrs[attr.key].history
        if hist.has_changes():
            return True
    return False


def _flush_touches_policy(session: Session) -> bool:
    for obj in session.new:
        if _table_of(obj) in WATCHED_TABLES:
            return True
    for obj in session.deleted:
        if _table_of(obj) in WATCHED_TABLES:
            return True
    for obj in session.dirty:
        if _table_of(obj) in WATCHED_TABLES and session.is_modified(obj) and _changes_policy(obj):
            return True
    return False


def _mark(session: Session) -> None:
    session.info["_policy_dirty"] = True


def _before_flush(session: Session, flush_context, instances) -> None:
    if not session.info.get("_policy_dirty") and _flush_touches_policy(session):
        _mark(session)


def _statement_table(stmt) -> str | None:
    table = getattr(stmt, "table", None)
    return getattr(table, "name", None)


def _do_orm_execute(state) -> None:
    if not (state.is_update or state.is_delete or state.is_insert):
        return
    if state.execution_options.get(SKIP_OPTION) or state.local_execution_options.get(SKIP_OPTION):
        return
    if _statement_table(state.statement) in WATCHED_TABLES:
        _mark(state.session)


_has_epoch_table: dict[int, bool] = {}


def _epoch_table_exists(conn) -> bool:
    """이 엔진에 ``catalog_policy_epoch`` 가 있는지(엔진마다 한 번만 확인). DDL 을 적용하지 않은 DB 에서 UPDATE 가 실패해
    (PostgreSQL 은 트랜잭션 전체가 중단된다) 정책 변경 커밋이 깨지지 않게 한다."""
    key = id(conn.engine)
    found = _has_epoch_table.get(key)
    if found is None:
        found = conn.dialect.has_table(conn, "catalog_policy_epoch")
        _has_epoch_table[key] = found
    return found


def _before_commit(session: Session) -> None:
    """정책에 영향을 준 트랜잭션이면 커밋 바로 앞에서 세대를 올린다(같은 트랜잭션 — 데이터와 함께 커밋 · 롤백).

    세대 행 잠금은 그 트랜잭션이 마지막으로 잡는 잠금이고 곧바로 커밋하므로 아주 짧게만 쥔다 — 이 잠금을 쥔 쪽은 다른
    잠금을 기다리지 않으므로 교착이 생기지 않는다. 커밋 직전의 마지막 flush 도 여기서 먼저 해 그 변경까지 본다.
    """
    if session.new or session.dirty or session.deleted:
        session.flush()
    if not session.info.pop("_policy_dirty", False):
        return
    session.info["_sender_dirty"] = True  # 커밋 뒤 수집 권한 캐시를 비운다(_after_commit)
    try:
        conn = session.connection()
        if _epoch_table_exists(conn):
            conn.execute(_BUMP_SQL)
    except Exception as e:  # noqa: BLE001 — 세대를 못 올려도 커밋은 계속(캐시 수명 안에 반영)
        logger.warning("정책 세대 올리기 실패 — 캐시 수명(%ss) 안에 반영됨: %s", MAX_AGE_SECONDS, e)


def _after_commit(session: Session) -> None:
    """에이전트 · MCP 정책이 바뀐 커밋 뒤 이 프로세스의 수집 권한 캐시를 비운다(소유자 변경 · 삭제를 바로 반영)."""
    if session.info.pop("_sender_dirty", False):
        from app.agents import sender_cache

        sender_cache.clear()


def _after_rollback(session: Session, *args) -> None:
    session.info.pop("_policy_dirty", None)
    session.info.pop("_sender_dirty", None)


_installed = False


def install() -> None:
    """모든 ORM 세션에 변경 감지 이벤트를 건다(한 번만). ``app.agents`` 패키지를 불러올 때 실행된다."""
    global _installed
    if _installed:
        return
    event.listen(Session, "before_flush", _before_flush)
    event.listen(Session, "do_orm_execute", _do_orm_execute)
    event.listen(Session, "before_commit", _before_commit)
    event.listen(Session, "after_commit", _after_commit)
    event.listen(Session, "after_rollback", _after_rollback)
    _installed = True


# ---------------------------------------------------------------------------
# 캐시
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CachedBundle:
    epoch: int
    built_at: float
    etag: str
    body: str
    policy_version: str


_cache: OrderedDict[str, CachedBundle] = OrderedDict()
_inflight: dict[str, asyncio.Future] = {}


def clear() -> None:
    """캐시를 비운다(테스트용)."""
    _cache.clear()
    _inflight.clear()


async def current_epoch(session: AsyncSession) -> int | None:
    """현재 정책 세대. 표가 없거나 읽지 못하면 None(캐시를 쓰지 않는다)."""
    try:
        from app.agents.models import PolicyEpoch

        return await session.scalar(select(PolicyEpoch.epoch).where(PolicyEpoch.id == 1))
    except Exception as e:  # noqa: BLE001 — DDL 미적용 · DB 과부하: 수명 안의 캐시가 있으면 그것으로, 없으면 조립
        logger.debug("정책 세대 읽기 실패: %s", e)
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001 — 연결을 얻지 못한 세션
            pass
        return None


def _etag_for(body: str) -> str:
    return '"' + hashlib.sha256(body.encode()).hexdigest()[:32] + '"'


async def _build(session: AsyncSession, name: str, epoch: int | None) -> CachedBundle | None:
    from app.agents import service

    bundle = await service.get_policy_bundle(session, name)
    if bundle is None:
        return None
    # 응답 모델 직렬화와 같게 별칭(by_alias)으로 — 도구 스키마 키는 'schema'
    body = bundle.model_dump_json(by_alias=True)
    return CachedBundle(epoch=epoch if epoch is not None else -1, built_at=time.monotonic(), etag=_etag_for(body),
                        body=body, policy_version=bundle.policy_version)


async def get_bundle(session: AsyncSession, name: str) -> CachedBundle | None:
    """에이전트 정책 번들(본문·ETag). 에이전트가 없으면 None."""
    epoch = await current_epoch(session)
    hit = _cache.get(name)
    if epoch is None:
        # 세대를 읽지 못했다(DB 과부하 · 연결 풀 대기 초과 등). 수명 안의 번들이 있으면 그것으로 답한다 — 통제 경로인
        # 정책 받기는 DB 가 잠깐 막혀도 계속 돌아야 한다(DEF-AGT-006). 세대 표가 없는 설치는 캐시에 넣지 않으므로 늘 조립한다.
        if hit is not None and time.monotonic() - hit.built_at < MAX_AGE_SECONDS:
            return hit
        return await _build(session, name, None)
    if hit is not None and hit.epoch == epoch and time.monotonic() - hit.built_at < MAX_AGE_SECONDS:
        _cache.move_to_end(name)
        return hit
    key = f"{name}\x00{epoch}"
    pending = _inflight.get(key)
    if pending is not None:
        # 같은 번들을 만드는 중인 요청이 있으면 그 결과를 쓴다 — 그쪽이 실패·취소되면 직접 만든다
        await asyncio.wait({pending})
        if not pending.cancelled() and pending.exception() is None:
            return pending.result()
        return await _build(session, name, epoch)
    fut: asyncio.Future = asyncio.get_running_loop().create_future()
    _inflight[key] = fut
    try:
        built = await _build(session, name, epoch)
        if built is not None:
            _cache[name] = built
            _cache.move_to_end(name)
            while len(_cache) > MAX_ENTRIES:
                _cache.popitem(last=False)
        else:
            _cache.pop(name, None)
        fut.set_result(built)
        return built
    except BaseException:
        fut.cancel()
        raise
    finally:
        _inflight.pop(key, None)
