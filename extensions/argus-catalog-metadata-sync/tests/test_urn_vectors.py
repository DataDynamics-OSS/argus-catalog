# SPDX-License-Identifier: Apache-2.0
"""sync.core.urn 가 backend app.core.urn 과 같은 결과를 내는지 — 공용 벡터(design/urn-vectors.json)."""

import json
from pathlib import Path

import pytest

from sync.core import urn as U

_VEC_PATH = Path(__file__).resolve().parents[3] / "design" / "urn-vectors.json"
VEC = json.loads(_VEC_PATH.read_text(encoding="utf-8")) if _VEC_PATH.exists() else None
pytestmark = pytest.mark.skipif(VEC is None, reason="저장소 밖 실행 — design/urn-vectors.json 없음")


def test_datasets():
    for v in VEC["datasets"]:
        assert U.dataset_urn(v["catalog_key"], v["segments"]) == v["urn"]
        p = U.parse(v["urn"])
        assert (p.catalog_key, list(p.segments), p.name) == (v["catalog_key"], v["segments"], v["qualified_name"])


def test_invalid():
    for s in VEC["invalid"]:
        assert U.try_parse(s) is None


def test_backend_copy_is_identical():
    backend = Path(__file__).resolve().parents[3] / "backend" / "app" / "core" / "urn.py"
    mine = Path(U.__file__).read_text(encoding="utf-8").split("\n", 2)[2]
    assert backend.read_text(encoding="utf-8").split("\n", 2)[2] == mine, "backend app/core/urn.py 와 사본이 다릅니다"


def test_catalog_key_from_datasource_response():
    """URN 범위는 데이터 소스 응답의 catalog_key(SYNC 카탈로그 키) — 없으면 datasource_id."""
    from sync.core.base import BaseDatasourceSync, SyncResult

    class _C:
        def __init__(self, ds):
            self.ds = ds

        def get_datasource_by_name(self, name):
            return self.ds

    class _S(BaseDatasourceSync):
        datasource_name = "hive"

        def connect(self):
            return True

        def disconnect(self):
            pass

        def sync(self):
            pass

        def test_connection(self):
            return True

        def discover(self):
            return []

    s = _S(_C({"datasource_id": "hive-a", "catalog_key": "lake", "type": "hive", "name": "hive"}))
    s._resolve_datasource(SyncResult(datasource="hive"))
    assert s._generate_urn("db.t") == "urn:argus:dataset:lake:db.t"
    s = _S(_C({"datasource_id": "hive-a", "type": "hive", "name": "hive"}))
    s._resolve_datasource(SyncResult(datasource="hive"))
    assert s._generate_urn("db.t") == "urn:argus:dataset:hive-a:db.t"
