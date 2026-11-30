# SPDX-License-Identifier: Apache-2.0
"""품질 워커 단위 테스트 — 설정, 상태 확인, 실행 루프(카탈로그·Trino 는 가짜).

카탈로그의 워커용 API 와 맞물린 동작은 backend/tests/test_quality_trino_runs.py 가 양쪽 코드로 검증한다.
"""

from __future__ import annotations

import asyncio
import gc
import json

import httpx
import pytest

from quality_worker import health, runner as runner_module, trino_client
from quality_worker.catalog_client import CatalogClient, CatalogError
from quality_worker.config import API_KEY_ENV, Settings, load_settings
from quality_worker.runner import Runner


# ---------------------------------------------------------------- 설정

def _write(tmp_path, yml: str, props: str = "") -> None:
    (tmp_path / "config.yml").write_text(yml, encoding="utf-8")
    (tmp_path / "config.properties").write_text(props, encoding="utf-8")


def test_settings_resolve_properties_and_defaults(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv(API_KEY_ENV, raising=False)
    _write(tmp_path, """
server: {host: "${server.host:127.0.0.1}", port: "${server.port:4630}"}
logging: {dir: "${log.dir:logs}", filename: "${log.filename:worker.log}"}
catalog: {base_url: "${catalog.base_url:http://localhost:4600/api/v1}", api_key: "${catalog.api_key:}"}
worker: {poll_seconds: "${worker.poll_seconds:5}"}
trino: {verify_ssl: "${trino.verify_ssl:false}"}
""", "server.port=4999\ncatalog.base_url=https://catalog.example/api/v1/\ncatalog.api_key=argus_sk_file\nworker.poll_seconds=2\n")
    s = load_settings(tmp_path)
    s.validate()
    assert (s.health_host, s.health_port) == ("127.0.0.1", 4999)
    assert s.catalog_base_url == "https://catalog.example/api/v1" and s.catalog_api_key == "argus_sk_file"
    assert s.poll_seconds == 2.0 and s.heartbeat_seconds == 5.0 and s.trino_verify_ssl is False
    assert str(s.log_file()) == "logs/worker.log"

    monkeypatch.setenv(API_KEY_ENV, "argus_sk_env")
    assert load_settings(tmp_path).catalog_api_key == "argus_sk_env", "환경변수가 우선"


def test_settings_reject_bad_values(tmp_path) -> None:
    _write(tmp_path, "worker: {poll_seconds: abc}\n")
    with pytest.raises(ValueError, match="worker.poll_seconds"):
        load_settings(tmp_path)
    with pytest.raises(ValueError, match="catalog.base_url"):
        Settings(catalog_base_url="localhost:4600").validate()
    assert Settings(log_filename="").log_file() is None
    assert Settings(worker_id=" dq-1 ").resolved_worker_id() == "dq-1"


# ---------------------------------------------------------------- 가짜 카탈로그·Trino

class _Catalog:
    """카탈로그의 워커용 API 대역 (httpx.MockTransport)."""

    def __init__(self, jobs: list[dict]):
        self.jobs = list(jobs)
        self.calls: list[tuple[str, dict]] = []
        self.cancel = False
        self.fail_complete = 0  # complete 를 이 횟수만큼 503 으로 실패시킨다
        self.status = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1/quality/worker")
        body = json.loads(request.content) if request.content else {}
        self.calls.append((path, body))
        assert request.headers["X-API-Key"] == "argus_sk_test"
        if self.status != 200:
            return httpx.Response(self.status, json={"detail": "인증이 필요합니다."})
        if path == "/claim":
            return httpx.Response(200, json={"job": self.jobs.pop(0) if self.jobs else None})
        if path == "/heartbeat":
            return httpx.Response(200, json={"cancel": self.cancel, "active": True})
        if path.endswith("/complete"):
            if self.fail_complete:
                self.fail_complete -= 1
                return httpx.Response(503, json={"detail": "잠시 뒤"})
            return httpx.Response(200, json={"status": "SUCCEEDED"})
        return httpx.Response(200, json={"status": body.get("outcome")})

    def paths(self) -> list[str]:
        return [p for p, _ in self.calls]


def _runner(catalog: _Catalog) -> tuple[Runner, httpx.AsyncClient]:
    settings = Settings(catalog_base_url="http://catalog/api/v1", catalog_api_key="argus_sk_test")
    http = httpx.AsyncClient(transport=httpx.MockTransport(catalog.handler))
    return Runner(settings, CatalogClient(settings, "w1", "host", client=http)), http


def _job(steps: list[dict]) -> dict:
    return {"run_id": 7, "table": "c.s.t", "trino": {"base_url": "http://trino:8080", "user": "dq", "password": None},
            "source": "argus-dq", "client_tags": ["argus-dq"], "session": {"query_max_execution_time": "30m"},
            "steps": steps}


def _trino(monkeypatch, respond):
    seen: list[dict] = []

    async def execute(endpoint, sql, **kwargs):
        seen.append({"sql": sql, "url": endpoint.base_url, **kwargs})
        if kwargs.get("on_poll") and await kwargs["on_poll"](f"q{len(seen)}"):
            raise trino_client.TrinoQueryCancelled(f"q{len(seen)}")
        out = respond(sql)
        if isinstance(out, Exception):
            raise out
        return trino_client.TrinoResult(rows=[out], query_id=f"q{len(seen)}")

    monkeypatch.setattr(trino_client, "execute", execute)
    return seen


async def _once(runner: Runner, http: httpx.AsyncClient) -> bool:
    try:
        return await runner.run_once()
    finally:
        await http.aclose()


# ---------------------------------------------------------------- 실행 루프

def test_runs_steps_and_submits_rows(monkeypatch) -> None:
    catalog = _Catalog([_job([{"key": "scan", "label": "스캔", "sql": "SELECT 1", "fallback": []},
                              {"key": "rule:3", "label": "참조", "sql": "SELECT 2", "fallback": []}])])
    seen = _trino(monkeypatch, lambda sql: [10, 0] if sql == "SELECT 1" else [5, 1])
    runner, http = _runner(catalog)
    assert asyncio.run(_once(runner, http)) is True

    assert [c["sql"] for c in seen] == ["SELECT 1", "SELECT 2"]
    assert seen[0]["source"] == "argus-dq" and seen[0]["client_tags"] == ("argus-dq",)
    assert seen[0]["session"] == {"query_max_execution_time": "30m"} and seen[0]["verify"] is False
    path, body = catalog.calls[-1]
    assert path == "/runs/7/complete"
    assert body["results"] == [{"key": "scan", "row": [10, 0]}, {"key": "rule:3", "row": [5, 1]}]
    assert body["query_ids"] == ["q1", "q2"]
    beats = [b for p, b in catalog.calls if p == "/heartbeat"]
    assert beats[-1]["progress_done"] == 2 and beats[-1]["progress_total"] == 2
    assert runner.current_run_id is None and runner.runs_done == 1 and runner.catalog_error is None


def test_failed_scan_runs_fallback_queries(monkeypatch) -> None:
    catalog = _Catalog([_job([{"key": "scan", "label": "스캔", "sql": "SCAN", "fallback": [
        {"key": "rule:1", "label": "a", "sql": "A"}, {"key": "rule:2", "label": "b", "sql": "B"}]}])])

    def respond(sql):
        if sql == "A":
            return [3, 0]
        return trino_client.TrinoQueryError(f"bad {sql}", error_type="USER_ERROR" if sql == "B" else None)

    seen = _trino(monkeypatch, respond)
    runner, http = _runner(catalog)
    asyncio.run(_once(runner, http))
    assert [c["sql"] for c in seen] == ["SCAN", "A", "B"]
    results = catalog.calls[-1][1]["results"]
    # error_type 은 Trino 의 errorType — 규칙이 잘못된 것(USER_ERROR)인지 카탈로그가 가른다
    assert results == [{"key": "scan", "error": "bad SCAN", "error_type": None}, {"key": "rule:1", "row": [3, 0]},
                       {"key": "rule:2", "error": "bad B", "error_type": "USER_ERROR"}]
    assert [b for p, b in catalog.calls if p == "/heartbeat"][-1]["progress_total"] == 3


def test_cancel_and_trino_connection_failure(monkeypatch) -> None:
    step = [{"key": "scan", "label": "스캔", "sql": "S", "fallback": []}]
    catalog = _Catalog([_job(step)])
    catalog.cancel = True
    _trino(monkeypatch, lambda _sql: [1])
    runner, http = _runner(catalog)
    asyncio.run(_once(runner, http))
    assert catalog.calls[-1] == ("/runs/7/finish", {
        "worker_id": "w1", "outcome": "CANCELLED", "message": "사용자가 중지했습니다.", "query_ids": ["q1"]})

    catalog = _Catalog([_job(step)])
    _trino(monkeypatch, lambda _sql: httpx.ConnectError("refused"))
    runner, http = _runner(catalog)
    asyncio.run(_once(runner, http))
    path, body = catalog.calls[-1]
    assert path == "/runs/7/finish" and body["outcome"] == "FAILED" and "접속" in body["message"]


def test_trino_outage_keeps_earlier_results_and_submit_failure_is_reported(monkeypatch) -> None:
    # 둘째 단계에서 Trino 에 닿지 못해도 첫 단계의 결과는 제출한다 (DEF-095)
    steps = [{"key": "scan", "label": "스캔", "sql": "S", "fallback": [{"key": "rule:1", "label": "a", "sql": "A"}]},
             {"key": "rule:9", "label": "참조", "sql": "R", "fallback": []}]
    catalog = _Catalog([_job(steps)])
    seen = _trino(monkeypatch, lambda sql: [5, 0] if sql == "S" else trino_client.TrinoUnavailableError("HTTP 503"))
    runner, http = _runner(catalog)
    asyncio.run(_once(runner, http))
    path, body = catalog.calls[-1]
    assert path == "/runs/7/complete" and [c["sql"] for c in seen] == ["S", "R"]
    assert body["results"] == [{"key": "scan", "row": [5, 0]}, {"key": "rule:9", "error": "HTTP 503", "error_type": None}]

    # 관리자가 Trino 에서 죽인 쿼리는 규칙의 잘못이 아니다
    killed = trino_client.TrinoQueryError("Query was canceled", error_name="USER_CANCELED", error_type="USER_ERROR")
    assert runner_module._error("k", killed)["error_type"] is None

    # 결과 제출이 끝내 실패하면 조용히 그만두지 않고 사유와 함께 실패를 알린다
    monkeypatch.setattr(runner_module, "COMPLETE_RETRY_DELAYS", (0,))
    catalog = _Catalog([_job(steps[:1])])
    catalog.fail_complete = 99
    _trino(monkeypatch, lambda _sql: [1])
    runner, http = _runner(catalog)
    asyncio.run(_once(runner, http))
    path, body = catalog.calls[-1]
    assert path == "/runs/7/finish" and body["outcome"] == "FAILED" and "제출하지 못했습니다" in body["message"]


def test_trino_poll_retries_transient_failures_and_cancels_when_giving_up(monkeypatch) -> None:
    monkeypatch.setattr(trino_client, "POLL_RETRY_DELAYS", (0, 0))
    endpoint = trino_client.TrinoEndpoint("http://trino:8080", "dq")
    calls: list[str] = []

    def server(fail: int):
        left = {"n": fail}

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.method)
            if request.method == "POST":
                return httpx.Response(200, json={"id": "q1", "nextUri": "http://trino:8080/v1/statement/q1/1"})
            if request.method == "DELETE":
                return httpx.Response(204)
            if left["n"]:
                left["n"] -= 1
                return httpx.Response(503)
            return httpx.Response(200, json={"id": "q1", "columns": [{"name": "c"}], "data": [[7]]})
        return handler

    async def run(fail: int):
        async with httpx.AsyncClient(transport=httpx.MockTransport(server(fail))) as client:
            return await trino_client.execute(endpoint, "SELECT 1", client=client)

    # 503 두 번은 넘긴다
    assert asyncio.run(run(2)).rows == [[7]] and calls == ["POST", "GET", "GET", "GET"]
    # 계속 실패하면 그만두고 쿼리를 취소한다 — 원본을 계속 읽지 않게
    calls.clear()
    with pytest.raises(trino_client.TrinoUnavailableError):
        asyncio.run(run(99))
    assert calls == ["POST", "GET", "GET", "GET", "DELETE"]


def test_complete_is_retried_while_catalog_is_down(monkeypatch) -> None:
    monkeypatch.setattr(runner_module, "COMPLETE_RETRY_DELAYS", (0, 0))
    catalog = _Catalog([_job([{"key": "scan", "label": "스캔", "sql": "S", "fallback": []}])])
    catalog.fail_complete = 2
    _trino(monkeypatch, lambda _sql: [1])
    runner, http = _runner(catalog)
    asyncio.run(_once(runner, http))
    assert catalog.paths().count("/runs/7/complete") == 3 and runner.catalog_error is None


def test_auth_failure_is_reported_not_fatal() -> None:
    catalog = _Catalog([])
    catalog.status = 401
    runner, http = _runner(catalog)
    assert asyncio.run(_once(runner, http)) is False
    assert "API 키" in runner.catalog_error and runner.catalog_ok_at is None
    with pytest.raises(CatalogError):
        raise CatalogError("x", 401)


# ---------------------------------------------------------------- 상태 확인

def test_health_endpoint() -> None:
    async def go():
        runner, http = _runner(_Catalog([]))
        runner.current_run_id = 7
        server = await health.serve("127.0.0.1", 0, runner, "w1")
        port = server.sockets[0].getsockname()[1]
        try:
            async with httpx.AsyncClient() as client:
                ok = await client.get(f"http://127.0.0.1:{port}/health")
                missing = await client.get(f"http://127.0.0.1:{port}/runs")
        finally:
            server.close()
            await http.aclose()
        return ok, missing

    ok, missing = asyncio.run(go())
    body = ok.json()
    assert ok.status_code == 200 and body["status"] == "ok" and body["worker_id"] == "w1"
    assert body["current_run_id"] == 7 and body["catalog"] == {"last_ok_seconds": None, "error": None}
    assert missing.status_code == 404


# ---------------------------------------------------------------- 원천 직접 — 도는 쿼리 취소 (TODO-097)

def test_direct_query_is_stopped_at_source_when_cancel_requested(monkeypatch) -> None:
    """원본 쿼리가 도는 동안 취소 요청을 묻고, 멈추라면 MySQL 은 다른 연결로 KILL QUERY 를 내고 Stopped."""
    from quality_worker import direct

    monkeypatch.setattr(direct, "STOP_POLL_SECONDS", 0.01)
    issued: list[str] = []
    killed = asyncio.Event()

    class _Cur:
        description = [("n",)]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def execute(self, sql):
            issued.append(sql)
            if sql == "SELECT SLEEP(20)":
                await killed.wait()  # 원본은 KILL QUERY 를 받아야 끝난다
                raise RuntimeError("Query execution was interrupted")
            if sql.startswith("KILL QUERY"):
                killed.set()

        async def fetchmany(self, _n):
            return [(1,)]

    class _Conn:
        def __init__(self, tid):
            self.tid = tid

        def thread_id(self):
            return self.tid

        def cursor(self):
            return _Cur()

        def close(self):
            pass

    conns = iter([_Conn(41), _Conn(42)])

    async def connect(_source, _timeout):
        return next(conns)

    monkeypatch.setattr(direct, "_connect_mysql", connect)
    asks: list[int] = []

    async def should_stop() -> bool:
        asks.append(1)
        return len(asks) >= 3

    source = {"type": "mysql", "host": "h", "port": 3306, "user": "u", "password": "p", "database": "d"}
    with pytest.raises(direct.Stopped):
        asyncio.run(direct.fetch_row(source, "SELECT SLEEP(20)", connect_timeout=1, query_timeout=30,
                                     should_stop=should_stop))
    assert issued == ["START TRANSACTION READ ONLY", "SELECT SLEEP(20)", "KILL QUERY 41"]
    assert len(asks) == 3

    # 묻지 않으면(should_stop 없음) 그대로 결과를 돌려준다 — 끝난 쿼리는 멈추지 않는다
    conns = iter([_Conn(43)])
    monkeypatch.setattr(direct, "_connect_mysql", lambda *_: _ready(next(conns)))
    assert asyncio.run(direct.fetch_row(source, "SELECT 1", connect_timeout=1, query_timeout=30,
                                        should_stop=should_stop)) == [1]


async def _ready(value):
    return value


def test_direct_rejects_unsupported_source_before_connecting() -> None:
    from quality_worker import direct

    with pytest.raises(direct.DirectError, match="지원하지 않는"):
        asyncio.run(direct.fetch_rows({"type": "db2"}, "SELECT 1", limit=1, connect_timeout=1, query_timeout=1))


def test_oracle_and_sqlserver_tls_arguments() -> None:
    """SSL 을 켠 Oracle 은 TCPS(지갑 없이, 인증서 · DN 미검증), SQL Server 는 encryption=require — 끄면 예전 인자 그대로."""
    import ssl

    from quality_worker import direct

    ora = {"type": "oracle", "host": "db", "port": 2484, "user": "u", "password": "p", "service_name": "FREEPDB1"}
    plain = direct.oracle_connect_args(ora, 7)
    assert plain == {"user": "u", "password": "p", "host": "db", "port": 2484, "tcp_connect_timeout": 7.0,
                     "program": direct.APPLICATION_NAME, "service_name": "FREEPDB1"}
    tls = direct.oracle_connect_args({**ora, "ssl": True}, 7)
    assert (tls["protocol"], tls["ssl_server_dn_match"]) == ("tcps", False)
    assert isinstance(tls["ssl_context"], ssl.SSLContext) and tls["ssl_context"].verify_mode == ssl.CERT_NONE
    assert not tls["ssl_context"].check_hostname
    assert direct.oracle_connect_args({**ora, "service_name": "", "sid": "XE"}, 7)["sid"] == "XE"

    ms = {"type": "mssql", "host": "db", "port": 1433, "user": "sa", "password": "p", "database": "sales"}
    plain = direct.mssql_connect_args(ms, 7, 30.5)
    assert "encryption" not in plain
    assert (plain["server"], plain["port"], plain["database"], plain["login_timeout"], plain["timeout"]) == (
        "db", "1433", "sales", 7, 30)
    assert direct.mssql_connect_args({**ms, "ssl": True}, 7, 30)["encryption"] == "require"
    assert direct.mssql_connect_args({**ms, "database": ""}, 7, 30)["database"] == "master"


def test_oracle_and_sqlserver_connect_with_tls(monkeypatch) -> None:
    """SSL 을 켠 원천도 거절하지 않고 드라이버에 TLS 인자를 넘긴다(가짜 드라이버)."""
    import sys
    import types

    from quality_worker import direct

    seen: dict[str, dict] = {}

    class _OraConn:
        call_timeout = 0

    async def connect_async(**kw):
        seen["oracle"] = kw
        return _OraConn()

    oracledb = types.SimpleNamespace(defaults=types.SimpleNamespace(), connect_async=connect_async)
    monkeypatch.setitem(sys.modules, "oracledb", oracledb)

    def connect(**kw):
        seen["mssql"] = kw
        return object()

    monkeypatch.setitem(sys.modules, "pymssql", types.SimpleNamespace(connect=connect))
    ora = {"type": "oracle", "host": "db", "port": 2484, "service_name": "S", "ssl": True}
    conn = asyncio.run(direct._connect_oracle(ora, 5, 60))
    assert conn.call_timeout == 60_000 and seen["oracle"]["protocol"] == "tcps"
    asyncio.run(direct._connect_mssql({"type": "mssql", "host": "db", "port": 1433, "ssl": True}, 5, 60))
    assert seen["mssql"]["encryption"] == "require"
    assert direct._source_kind(ora) == "oracle"


# ---------------------------------------------------------------- 원천 직접 — Oracle · SQL Server

def test_limited_query_per_dialect() -> None:
    from quality_worker.direct import limited

    sql = 'SELECT "A", "B" FROM "S"."T"'
    assert limited("postgresql", sql, 11) == f"{sql} LIMIT 11"
    assert limited("oracle", sql, 11) == f"{sql} FETCH FIRST 11 ROWS ONLY"
    assert limited("mssql", "SELECT [a] FROM [s].[t]", 11) == "SELECT TOP (11) [a] FROM [s].[t]"
    assert limited("mssql", "WITH x AS (SELECT 1 AS a) SELECT a FROM x", 2).startswith("SELECT TOP (2) * FROM (WITH")


def _step():
    return {"columns": ["ID", "NAME"], "char_columns": ["NAME"],
            "probes": [{"key": "rule:1", "kind": "nulls", "column": "NAME"}]}


def test_oracle_scan_reads_in_batches_in_read_only_transaction(monkeypatch) -> None:
    from quality_worker import direct

    issued: list[str] = []
    rows = [(1, "a  "), (2, None), (3, "c")]

    class _Cur:
        arraysize = 100
        description = [("ID",), ("NAME",)]

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        async def execute(self, sql):
            issued.append(sql)
            self.left = list(rows)

        async def fetchmany(self, n):
            batch, self.left = self.left[:n], self.left[n:]
            return batch

    class _Conn:
        closed = False

        def cursor(self):
            return _Cur()

        def cancel(self):
            pass

        async def close(self):
            _Conn.closed = True

    monkeypatch.setattr(direct, "_connect_oracle", lambda *_: _ready(_Conn()))
    evaluator = direct.Evaluator(_step())

    async def on_batch(_n):
        return False

    source = {"type": "oracle", "host": "h", "port": 1521, "service_name": "FREEPDB1"}
    read, truncated = asyncio.run(direct.scan(source, 'SELECT "ID", "NAME" FROM "S"."T"', evaluator, max_rows=2,
                                              fetch_size=2, connect_timeout=1, query_timeout=30, on_batch=on_batch))
    assert issued == ["SET TRANSACTION READ ONLY", 'SELECT "ID", "NAME" FROM "S"."T" FETCH FIRST 3 ROWS ONLY']
    assert (read, truncated) == (2, True) and _Conn.closed
    assert evaluator.results() == [{"key": "rule:1", "row": [2, 1]}], "상한까지 두 행 — NULL 하나"


def test_mssql_fetch_is_cancelled_through_driver(monkeypatch) -> None:
    """SQL Server 는 동기 드라이버를 스레드에서 부른다 — 취소되면 드라이버 cancel 로 쿼리를 끊고 스레드를 기다린 뒤 닫는다."""
    import threading

    from quality_worker import direct

    monkeypatch.setattr(direct, "STOP_POLL_SECONDS", 0.01)
    events: list[str] = []
    interrupted = threading.Event()

    class _Low:
        def cancel(self):
            events.append("cancel")
            interrupted.set()

    class _Cur:
        description = [("n",)]

        def execute(self, sql):
            events.append(sql)
            if not interrupted.wait(5):
                raise AssertionError("cancel 이 오지 않았다")
            raise RuntimeError("query cancelled")

        def fetchmany(self, _n):
            return [(1,)]

    class _Conn:
        _conn = _Low()

        def cursor(self):
            return _Cur()

        def close(self):
            events.append("close")

    monkeypatch.setattr(direct, "_connect_mssql", lambda *_: _ready(_Conn()))
    asks: list[int] = []

    async def should_stop() -> bool:
        asks.append(1)
        return len(asks) >= 2

    source = {"type": "mssql", "host": "h", "port": 1433, "database": "d"}
    unretrieved: list[dict] = []

    async def run() -> None:
        asyncio.get_running_loop().set_exception_handler(lambda _loop, ctx: unretrieved.append(ctx))
        await direct.fetch_row(source, "SELECT n FROM [dbo].[t]", connect_timeout=1, query_timeout=30,
                               should_stop=should_stop)

    with pytest.raises(direct.Stopped):
        asyncio.run(run())
    gc.collect()
    assert events == ["SELECT n FROM [dbo].[t]", "cancel", "close"], "취소 → 스레드 끝 → 닫기 순서"
    # 끊긴 쿼리의 드라이버 오류(실제 pymssql 은 (0, 'Unknown error'))는 꺼내 버린다 — "Task exception was never retrieved" 없음
    assert not [c for c in unretrieved if "never retrieved" in str(c.get("message"))]


class _OraError:
    def __init__(self, code):
        self.code = code


def test_driver_errors_mark_bad_queries_as_user_errors() -> None:
    from quality_worker import direct

    def err(module, *args):
        cls = type("DatabaseError", (Exception,), {"__module__": module})
        return cls(*args)

    assert direct._is_driver_error(err("oracledb.exceptions", _OraError(942)))
    assert direct._driver_error(err("oracledb.exceptions", _OraError(942))).error_type == "USER_ERROR"
    assert direct._driver_error(err("oracledb.exceptions", _OraError(12541))).error_type is None  # 리스너 없음
    assert direct._is_driver_error(err("pymssql.exceptions", 208, b"Invalid object name"))
    assert direct._driver_error(err("pymssql.exceptions", 208, b"x")).error_type == "USER_ERROR"
    assert direct._driver_error(err("pymssql.exceptions", 18456, b"login failed")).error_type is None
    assert direct._driver_error(err("pymysql.err", 1146, "no table")).error_type == "USER_ERROR"


# ---------------------------------------------------------------- 날짜 상수 · 날짜끼리 비교

def test_date_literals_and_date_columns_compare() -> None:
    import datetime as dt

    from quality_worker import direct

    d = dt.date(2024, 3, 1)
    assert direct.compare(d, "<", dt.date(2024, 3, 2)) is True, "날짜끼리 비교가 AttributeError 로 깨지지 않는다"
    assert direct.compare(d, "=", dt.datetime(2024, 3, 1)) is True, "날짜는 그날 0시"
    assert direct.literal_for(d, {"date": "2024-03-01"}) == d
    assert direct.literal_for(dt.datetime(2024, 3, 1, 5), {"timestamp": "2024-03-01 05:00:00"}) == dt.datetime(2024, 3, 1, 5)
    zoned = dt.datetime(2024, 3, 1, tzinfo=dt.timezone.utc)
    assert direct.literal_for(zoned, {"date": "2024-03-01"}) == zoned
    with pytest.raises(direct.ProbeError):
        direct.literal_for("2024-03-01", {"date": "2024-03-01"})
    with pytest.raises(direct.ProbeError):
        direct.literal_for(5, {"timestamp": "2024-03-01 00:00:00"})

    # LOGICAL 이 DATE 컬럼 둘을 비교해도 실행 전체가 실패하지 않는다
    step = {"columns": ["a", "b"], "probes": [{"key": "rule:1", "kind": "logical",
            "when": {"or": [{"and": [{"col": "a", "op": "IS NOT NULL"}]}]},
            "then": {"or": [{"and": [{"col": "a", "op": "<=", "right": {"col": "b"}}]}]}}]}
    results, rows = direct.evaluate(step, [(dt.date(2024, 1, 1), dt.date(2024, 1, 2)),
                                           (dt.date(2024, 1, 3), dt.date(2024, 1, 2))])
    assert rows == 2 and results[0]["row"] == [2, 2, 1]


# ---------------------------------------------------------------- 괄호 조건 · 계산식 함수 · 날짜 범위 (TODO-091)

def test_nested_conditions_formula_functions_and_date_range() -> None:
    import datetime as dt
    from decimal import Decimal

    from quality_worker import direct

    nested = {"or": [{"and": [
        {"or": [{"and": [{"col": "a", "op": "=", "right": {"num": "1"}}]},
                {"and": [{"col": "b", "op": "=", "right": {"num": "2"}}]}]},
        {"col": "c", "op": "IS NULL"}]}]}
    assert direct.condition(nested, {"a": 0, "b": 2, "c": None}) is True
    assert direct.condition(nested, {"a": 0, "b": 0, "c": None}) is False
    assert direct.condition(nested, {"a": None, "b": 0, "c": None}) is None

    tree = {"fn": "round", "args": [{"op": "*", "l": {"col": "s"}, "r": {"num": "0.1"}}]}
    assert direct.formula(tree, {"s": Decimal("1005")}) == Decimal("101")
    assert direct.formula({"fn": "trunc", "args": [{"col": "s"}, {"neg": {"num": "1"}}]}, {"s": 19}) == 10
    assert direct.formula({"fn": "abs", "args": [{"col": "s"}]}, {"s": None}) is None

    probe = {"key": "rule:1", "kind": "daterange", "column": "d", "lower": "2000-01-01", "upper": "2024-12-31",
             "date": {"shape": "^\\d{4}\\d{2}\\d{2}$", "format": "%Y%m%d", "suffix": ""}}
    results, _ = direct.evaluate({"columns": ["d"], "probes": [probe]},
                                 [("19991231",), ("20240105",), ("20250101",), ("2024010x",), (None,)])
    assert results[0]["row"] == [5, 3, 2]
    dated = {**probe, "date": None}
    results, _ = direct.evaluate({"columns": ["d"], "probes": [dated]},
                                 [(dt.datetime(2025, 1, 1, 0, 1),), (dt.date(2010, 1, 1),), ("20100101",)])
    assert results[0]["row"] == [3, 2, 1], "날짜 · 시각 타입 컬럼은 그날로 — 형식이 없으면 문자열은 세지 않는다"


def test_missing_driver_names_its_extra(monkeypatch) -> None:
    """DEF-DQ-004 — 드라이버가 없으면 그 드라이버를 넣는 extra 를 알려준다(Oracle 은 [oracle], SQL Server 는 [mssql])."""
    import builtins

    import pytest

    from quality_worker import direct

    real = builtins.__import__

    def fake(name, *a, **kw):
        if name in ("oracledb", "pymssql", "asyncpg"):
            raise ImportError(name)
        return real(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake)
    for name, extra in (("oracledb", "oracle"), ("pymssql", "mssql"), ("asyncpg", "direct")):
        with pytest.raises(direct.DirectError) as e:
            direct._driver(name)
        assert f"argus-catalog-quality-worker[{extra}]" in str(e.value)
