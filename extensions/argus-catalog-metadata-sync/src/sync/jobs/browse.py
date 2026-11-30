# SPDX-License-Identifier: Apache-2.0
"""원본 탐색 — 수집 범위 선택 화면에 보여 줄 컨테이너(데이터베이스·스키마·네임스페이스·카탈로그) 목록.

design/datasource-sync-scope-design.md 2단계. 연결된 어댑터(``build_job_sync`` + ``connect()``)의 내부 연결로
한 단계 아래 컨테이너와(3단계부터) 테이블을 돌려준다.

반환 항목: ``{"name": 표시 이름, "path": 전체 경로, "system": 시스템 컨테이너 여부, "expandable": 하위 탐색 가능,
"kind": "container" | "group" | "table"}``. ``table`` 은 범위에 넣을 ``container``(경로)와 ``table``(컨테이너 안 상대 이름)을
함께 준다 — Trino 는 카탈로그가 컨테이너라 테이블이 ``schema.table`` 이고, 그 사이의 스키마는 고를 수 없는 ``group`` 이다.
시스템 컨테이너(``sys``·``information_schema`` 등)는 숨기지 않고 표시만 해서 화면이 기본 해제 상태로 보여 준다.
"""

from __future__ import annotations

import logging

from sqlalchemy import text

from sync.jobs.adapters import JobConfigError

logger = logging.getLogger(__name__)

_HIVE_SYSTEM = {"sys", "information_schema"}
_TRINO_SYSTEM = {"system", "jmx"}


def _item(path: list[str], system: bool = False, expandable: bool = False, kind: str = "container") -> dict:
    return {"name": path[-1], "path": path, "system": system, "expandable": expandable, "kind": kind}


def _table(container: list[str], rel: str, path: list[str] | None = None) -> dict:
    p = path or [*container, rel]
    return {"name": p[-1], "path": p, "system": False, "expandable": False, "kind": "table",
            "container": container, "table": rel}


def _iceberg(sync, path: list[str]) -> list[dict]:
    parent = tuple(path)
    out: list[dict] = []
    seen: set[tuple[str, ...]] = set()
    for ns in sync._catalog.list_namespaces(parent) if parent else sync._catalog.list_namespaces():
        child = tuple(ns)
        # 일부 구현은 자기 자신이나 부모 경로를 빼고 마지막 부분만 돌려준다
        if parent and child[: len(parent)] != parent:
            child = parent + child
        if child == parent or child in seen:
            continue
        seen.add(child)
        out.append(_item(list(child), expandable=True))
    if parent:
        for ident in sync._catalog.list_tables(parent):
            out.append(_table(list(parent), ident[-1]))
    return out


def _hive(sync, path: list[str]) -> list[dict]:
    if len(path) == 1:
        return [_table(path, t) for t in sync._backend.get_tables(path[0])]
    if path:
        return []
    return [_item([db], system=db in _HIVE_SYSTEM, expandable=True) for db in sync._backend.get_databases()]


def _trino(sync, path: list[str]) -> list[dict]:
    with sync._engine.connect() as conn:
        if not path:
            rows = conn.execute(text("SHOW CATALOGS")).fetchall()
            return [_item([r[0]], system=r[0] in _TRINO_SYSTEM, expandable=True) for r in rows]
        if len(path) == 1:
            return [_item([path[0], s], system=s == "information_schema", expandable=True, kind="group")
                    for s in sync._get_schemas(conn, path[0])]
        if len(path) == 2:
            return [_table([path[0]], f"{path[1]}.{t['table_name']}", [path[0], path[1], t["table_name"]])
                    for t in sync._get_tables(conn, path[0], path[1])]
    return []


def _starrocks(sync, path: list[str]) -> list[dict]:
    from sync.datasources.starrocks.sync import _SQL_DATABASES, _SQL_TABLES

    with sync._engine.connect() as conn:
        if len(path) == 1:
            return [_table(path, r.TABLE_NAME) for r in conn.execute(_SQL_TABLES, {"db": path[0]}).fetchall()]
        if path:
            return []
        system = set(sync.settings.starrocks_exclude_databases or [])
        rows = conn.execute(_SQL_DATABASES).fetchall()
    return [_item([r.SCHEMA_NAME], system=r.SCHEMA_NAME in system, expandable=True) for r in rows]


def _greenplum(sync, path: list[str]) -> list[dict]:
    from sync.datasources.greenplum.sync import _SQL_SCHEMAS, _SQL_TABLES

    engine = next(iter(sync._engines.values()), None)
    if engine is None or len(path) > 1:
        return []
    with engine.connect() as conn:
        if path:
            return [_table(path, r.relname) for r in conn.execute(_SQL_TABLES, {"schema": path[0]}).fetchall()]
        rows = conn.execute(_SQL_SCHEMAS).fetchall()
    system = set(sync.settings.greenplum_exclude_schemas or [])
    return [_item([r.nspname], system=r.nspname in system, expandable=True) for r in rows]


def _oracle(sync, path: list[str]) -> list[dict]:
    """스키마(owner) → 테이블·뷰. 스키마 목록은 Oracle 관리 계정을 이미 뺐고, 설정의 제외 목록은 시스템으로 표시."""
    from sync.datasources.oracle.sync import _SQL_SCHEMAS, _SQL_TABLES, _SQL_VIEWS

    if len(path) > 1:
        return []
    with sync._engine.connect() as conn:
        if path:
            rows = conn.execute(_SQL_TABLES, {"schema": path[0]}).fetchall()
            views = conn.execute(_SQL_VIEWS, {"schema": path[0]}).fetchall()
            return ([_table(path, r.table_name) for r in rows]
                    + [_table(path, v.view_name) for v in views])
        rows = conn.execute(_SQL_SCHEMAS).fetchall()
    system = set(sync.settings.oracle_exclude_schemas or [])
    return [_item([r.username], system=r.username in system, expandable=True) for r in rows]


def _mssql(sync, path: list[str]) -> list[dict]:
    """데이터베이스(컨테이너) → 스키마(고를 수 없는 group) → 테이블·뷰. 테이블은 DB 안 ``schema.table``."""
    from sync.datasources.mssql.sync import _SQL_DATABASES, _SQL_SCHEMAS, _SQL_TABLES, _SQL_VIEWS

    if not path:
        engine = next(iter(sync._engines.values()), None)
        if engine is None:
            return []
        with engine.connect() as conn:
            rows = conn.execute(_SQL_DATABASES).fetchall()
        system = set(sync.settings.mssql_exclude_databases or [])
        return [_item([r.name], system=r.name in system, expandable=True) for r in rows]
    if len(path) > 2:
        return []
    db = path[0]
    engine = sync._get_engine(db)
    if engine is None:
        raise JobConfigError(f"데이터베이스 {db} 에 접속하지 못했습니다(권한 확인).")
    try:
        with engine.connect() as conn:
            if len(path) == 1:
                return [_item([db, s], system=s in set(sync.settings.mssql_exclude_schemas or []),
                              expandable=True, kind="group") for s in sync._get_schemas(conn)]
            schema = path[1]
            rows = conn.execute(_SQL_TABLES, {"schema": schema}).fetchall()
            views = conn.execute(_SQL_VIEWS, {"schema": schema}).fetchall()
            names = [r.table_name for r in rows] + [v.view_name for v in views]
            return [_table([db], f"{schema}.{n}", [db, schema, n]) for n in names]
    finally:
        # 초기 DB 가 아닌 엔진은 탐색할 때마다 새로 만들므로 닫는다
        if db not in sync._engines:
            engine.dispose()


def _kudu(sync, path: list[str]) -> list[dict]:
    raise JobConfigError("Kudu 는 아직 전체 수집만 지원합니다(탐색할 컨테이너가 없습니다).")


_BROWSERS = {
    "iceberg-rest": _iceberg,
    "iceberg-hadoop": _iceberg,
    "hive": _hive,
    "trino": _trino,
    "starrocks": _starrocks,
    "greenplum": _greenplum,
    "kudu": _kudu,
    "oracle": _oracle,
    "mssql": _mssql,
}


def browse(sync, ds_type: str, path: list[str] | None) -> list[dict]:
    """연결된 어댑터로 ``path`` 바로 아래 컨테이너·테이블 목록(컨테이너 먼저, 이름순)."""
    fn = _BROWSERS.get((ds_type or "").lower())
    if fn is None:
        raise JobConfigError(f"이 유형({ds_type})은 탐색을 지원하지 않습니다.")
    items = fn(sync, list(path or []))
    # 하위 컨테이너 먼저, 그다음 테이블 — 각각 이름순
    items.sort(key=lambda i: (i.get("kind") == "table", i["name"].lower()))
    logger.debug("탐색: type=%s path=%s items=%d", ds_type, path, len(items))
    return items
