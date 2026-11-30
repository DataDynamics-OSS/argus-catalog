# SPDX-License-Identifier: Apache-2.0
"""수동 데이터셋에 원천 매핑된 테이블 건너뛰기 (카탈로그 TODO-CAT-001).

카탈로그는 수동 데이터셋에 매핑된 테이블의 수집 데이터셋 생성을 409 ``{"code": "MANUAL_MAPPED"}`` 로 거절한다.
metadata-sync 는 이를 실패가 아닌 건너뜀(``SyncResult.skipped``)으로 센다.
"""
import os
import pathlib
import re
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sync.core.base import SyncResult  # noqa: E402
from sync.core.catalog_client import CatalogClient, ManualMappedSkipError  # noqa: E402
from tests.test_sync_core import DS, DummySync, FakeClient  # noqa: E402


class _Res:
    def __init__(self, status: int, body):
        self.status_code, self._body = status, body
        self.ok = status < 400
        self.reason = "Conflict" if status == 409 else "OK"
        self.text = str(body)

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class _Session:
    def __init__(self, res):
        self.res = res

    def post(self, *_a, **_k):
        return self.res


def _client(res) -> CatalogClient:
    c = object.__new__(CatalogClient)
    c.base_url, c.timeout, c.session = "http://catalog/api/v1/catalog", 5, _Session(res)
    return c


def test_create_dataset_raises_skip_on_manual_mapped():
    c = _client(_Res(409, {"detail": {"code": "MANUAL_MAPPED", "message": "sales.orders 는 수동 데이터셋에 매핑"}}))
    with pytest.raises(ManualMappedSkipError, match="수동 데이터셋"):
        c.create_dataset({"name": "orders", "datasource_id": 1})


@pytest.mark.parametrize("res", [
    _Res(409, {"detail": "엔진 데이터 소스는 SYNC 연결이 필요"}),
    _Res(409, ValueError("not json")),
    _Res(400, {"detail": {"code": "MANUAL_MAPPED"}}),
])
def test_other_errors_stay_http_errors(res):
    with pytest.raises(requests.HTTPError):
        _client(res).create_dataset({"name": "t", "datasource_id": 1})


def test_skip_counts_as_skipped_not_failed():
    s = DummySync(FakeClient(datasource=DS))
    result = SyncResult(datasource="mysql")
    assert s._skip_manual_mapped(result, "sales.orders", ManualMappedSkipError("x")) is True
    assert s._skip_manual_mapped(result, "sales.items", RuntimeError("boom")) is False
    assert (result.skipped, result.failed, result.errors) == (1, 0, [])


def test_every_adapter_table_loop_checks_manual_mapped():
    """어댑터의 테이블 실패 집계(``result.failed += 1``)마다 바로 앞에서 건너뜀을 먼저 확인한다."""
    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "sync" / "datasources"
    missing = []
    for path in sorted(root.glob("*/sync.py")):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"except Exception as e:\n(?P<body>(?:[ \t]+.*\n){1,4}?)[ \t]+result\.failed \+= 1", text):
            if "_skip_manual_mapped(" not in m.group("body"):
                missing.append(f"{path.parent.name}:{text[:m.start()].count(chr(10)) + 1}")
    assert not missing, missing
