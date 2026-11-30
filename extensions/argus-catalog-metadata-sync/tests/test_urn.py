# SPDX-License-Identifier: Apache-2.0
"""URN 접두어 회귀 — catalog 서버(service._generate_urn)와 같은 datasource_id 를 써야 한다.

설정 키(기본 ``"hive"``)가 카탈로그의 실제 ``datasource_id``(``hive-1a2b``)와 다르면, 예전에는
설정 키로 URN 을 만들어 재동기화 때 조회 404 → 재생성 → UNIQUE 위반이 반복됐다.
"""

import pytest

from sync.core.base import BaseDatasourceSync, SyncResult
from sync.core.catalog_client import CatalogClient


class _FakeClient:
    def __init__(self, datasources):
        self._datasources = datasources

    def get_datasource_by_name(self, name):
        return CatalogClient.get_datasource_by_name(self, name)

    def get_datasources(self):
        return self._datasources


class _Sync(BaseDatasourceSync):
    datasource_name = "hive"

    def connect(self):
        return True

    def disconnect(self):
        pass

    def discover(self):
        return []

    def sync(self):
        return SyncResult(datasource=self.datasource_name)


HIVE = {"id": 7, "datasource_id": "hive-1a2b", "name": "운영 Hive", "type": "hive"}


def test_urn_uses_catalog_datasource_id_after_type_fallback():
    s = _Sync(_FakeClient([HIVE]))
    assert s._resolve_datasource(SyncResult(datasource=s.datasource_name))["id"] == 7
    assert s._generate_urn("db.t") == "urn:argus:dataset:hive-1a2b:db.t"


def test_urn_uses_catalog_datasource_id_after_name_match():
    s = _Sync(_FakeClient([HIVE]))
    s.datasource_name = "운영 Hive"
    s._resolve_datasource(SyncResult(datasource=s.datasource_name))
    assert s._generate_urn("db.t") == "urn:argus:dataset:hive-1a2b:db.t"


def test_urn_requires_resolution_first():
    # 설정 키로 URN 을 만들면 서버 URN 과 어긋나므로, 해석 전 URN 생성은 오류다
    s = _Sync(_FakeClient([HIVE]))
    with pytest.raises(RuntimeError):
        s._generate_urn("db.t")


def test_ambiguous_type_fallback_is_rejected():
    other = {"id": 8, "datasource_id": "hive-9z9z", "name": "개발 Hive", "type": "hive"}
    s = _Sync(_FakeClient([HIVE, other]))
    result = SyncResult(datasource=s.datasource_name)
    assert s._resolve_datasource(result) is None
    assert result.aborted and not result.success


def test_exact_datasource_id_wins_over_ambiguous_type():
    other = {"id": 8, "datasource_id": "hive-9z9z", "name": "개발 Hive", "type": "hive"}
    s = _Sync(_FakeClient([HIVE, other]))
    s.datasource_name = "hive-9z9z"
    assert s._resolve_datasource(SyncResult(datasource=s.datasource_name))["id"] == 8
    assert s._generate_urn("db.t") == "urn:argus:dataset:hive-9z9z:db.t"
