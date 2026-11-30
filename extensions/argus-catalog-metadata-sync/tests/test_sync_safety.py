# SPDX-License-Identifier: Apache-2.0
"""재동기화 안전장치 회귀 테스트 — Hive SQL 백엔드 URL 인코딩·식별자 quoting, SyncResult 성공 판정.

description 보호·DB URL 인코딩·자격증명 경고의 일반 케이스는 upstream ``test_sync_core.py`` 가 검증한다."""

from types import SimpleNamespace

from sqlalchemy.engine import make_url

from sync.core.base import SyncResult

NASTY = "p@ss:w/o#rd?%&= x"


# ----- DB URL 인코딩(Hive 메타스토어 백엔드) -----

def test_hive_backend_sql_url_encodes_password(monkeypatch):
    from sync.datasources.hive import backend_sql

    captured = {}

    def fake_engine(url, **kw):
        captured["url"] = url
        raise RuntimeError("stop")

    monkeypatch.setattr(backend_sql, "create_engine", fake_engine)
    s = SimpleNamespace(
        hive_metastore_db_type="postgresql", hive_metastore_db_username="hive",
        hive_metastore_db_password=NASTY, hive_metastore_db_host="hms", hive_metastore_db_port=5432,
        hive_metastore_db_name="metastore",
    )
    assert backend_sql.HiveSqlBackend(s).connect() is False
    url = make_url(captured["url"])
    assert url.password == NASTY and url.host == "hms" and url.database == "metastore"


# ----- 3. SyncResult.success -----

def test_sync_result_errors_mean_failure():
    r = SyncResult(datasource="pg")
    assert r.success
    # failed 카운트·aborted 없이 errors 에만 남는 실패(DB 단위 조회 실패 등)도 실패로 본다
    r.errors.append("db1: 테이블 목록 조회 실패")
    assert not r.success
    assert r.to_dict()["success"] is False


def test_sync_result_aborted_means_failure():
    r = SyncResult(datasource="pg", aborted=True)
    assert not r.success


# ----- 4. Hive SQL 백엔드 식별자 quoting -----

def _hms(db_type):
    from sync.datasources.hive.backend_sql import HiveSqlBackend
    return HiveSqlBackend(SimpleNamespace(hive_metastore_db_type=db_type))


def test_hive_sql_quotes_identifiers_for_postgresql():
    sql = str(_hms("postgresql")._sql("SELECT `NAME` FROM `DBS`"))
    assert sql == 'SELECT "NAME" FROM "DBS"'


def test_hive_sql_keeps_backticks_for_mysql():
    assert str(_hms("mysql")._sql("SELECT `NAME` FROM `DBS`")) == "SELECT `NAME` FROM `DBS`"
