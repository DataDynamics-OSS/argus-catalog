# SPDX-License-Identifier: Apache-2.0
"""카탈로그 API 키 (TODO-056) — 키가 있으면 로그인하지 않고 Bearer 로 보낸다."""

from __future__ import annotations

from ldap_user_sync.catalog_client import CatalogClient, CatalogError
from ldap_user_sync.config import CatalogConfig, load_config


class _Resp:
    def __init__(self, code, payload=None):
        self.status_code, self._payload = code, payload or {}
        self.ok = code < 400
        self.text = ""

    def json(self):
        return self._payload


def test_api_key_used_without_login(monkeypatch):
    client = CatalogClient(CatalogConfig(api_key="argus_sk_k"))
    calls = []

    def request(method, url, headers=None, **kw):
        calls.append((method, url, headers["Authorization"]))
        return _Resp(200, {"items": []})

    def post(*a, **k):
        raise AssertionError("API 키가 있으면 로그인하지 않는다")
    monkeypatch.setattr(client._session, "request", request)
    monkeypatch.setattr(client._session, "post", post)
    assert client.list_local_users() == []
    assert calls == [("GET", "http://localhost:4600/api/v1/usermgr/users", "Bearer argus_sk_k")]


def test_api_key_401_not_retried(monkeypatch):
    client = CatalogClient(CatalogConfig(api_key="argus_sk_k"))
    calls = []

    def request(method, url, headers=None, **kw):
        calls.append(url)
        return _Resp(401)
    monkeypatch.setattr(client._session, "request", request)
    try:
        client.list_local_users()
    except CatalogError:
        pass
    assert len(calls) == 1


def test_config_reads_api_key_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ARGUS_CATALOG_API_KEY", "argus_sk_env")
    f = tmp_path / "c.yml"
    f.write_text("ldap: {}\ncatalog:\n  base_url: http://c/api/v1\n", encoding="utf-8")
    assert load_config(f).catalog.api_key == "argus_sk_env"
    f.write_text("ldap: {}\ncatalog:\n  api_key: argus_sk_file\n", encoding="utf-8")
    assert load_config(f).catalog.api_key == "argus_sk_file"
