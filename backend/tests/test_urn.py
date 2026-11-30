# SPDX-License-Identifier: Apache-2.0
"""app.core.urn — 공용 테스트 벡터(design/urn-vectors.json)로 만들기 · 해석 확인."""

import json
from pathlib import Path

import pytest

from app.core import urn as U

VEC = json.loads((Path(__file__).resolve().parents[2] / "design" / "urn-vectors.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("v", VEC["datasets"])
def test_dataset_roundtrip(v):
    s = U.dataset_urn(v["catalog_key"], v["segments"])
    assert s == v["urn"]
    p = U.parse(s)
    assert (p.kind, p.catalog_key, list(p.segments), p.name) == ("dataset", v["catalog_key"], v["segments"], v["qualified_name"])
    assert str(p) == s


@pytest.mark.parametrize("v", VEC["entities"])
def test_entity_roundtrip(v):
    s = U.entity_urn(v["kind"], v["name"])
    assert s == v["urn"]
    p = U.parse(s)
    assert (p.kind, p.scope, p.name) == (v["kind"], None, v["name"])


@pytest.mark.parametrize("v", VEC["mcp_deployments"])
def test_mcp_deployment(v):
    s = U.mcp_deployment_urn(v["server"], v["environment"])
    assert s == v["urn"]
    p = U.parse(s)
    assert (p.kind, p.scope, p.name) == ("mcp-deployment", v["server"], v["environment"])


@pytest.mark.parametrize("s", VEC["invalid"])
def test_invalid(s):
    with pytest.raises(U.UrnError):
        U.parse(s)
    assert U.try_parse(s) is None


def test_keys():
    for k in VEC["keys"]["valid"]:
        assert U.validate_key(k) == k
    for k in VEC["keys"]["invalid"]:
        with pytest.raises(U.UrnError):
            U.validate_key(k)


@pytest.mark.parametrize("v", VEC["slugs"])
def test_slug(v):
    assert U.slugify_key(v["name"]) == v["key"]


def test_unique_key():
    assert U.unique_key("pg", set()) == "pg"
    assert U.unique_key("pg", {"pg", "pg-2"}) == "pg-3"
    long = "a" * 36
    assert U.unique_key(long, {long}) == "a" * 34 + "-2"
