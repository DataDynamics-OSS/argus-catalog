# SPDX-License-Identifier: Apache-2.0
"""도메인 표준사전 · 용어집 시드 검증 (TODO-053).

``scripts/seed/{common,commerce,finance,logistics}`` 의 JSON 이

- 반도체 시드와 같은 형식이고 백엔드 생성 스키마(``WordCreate`` 등)를 통과하는지
- 용어가 같은 사전의 단어 · 도메인만 쓰는지, 이름 · 약어 · 물리명 · 코드 값이 겹치지 않는지
- 용어집 트리가 분류 아래에만 항목을 두고 (유형, 이름) 이 전 도메인에서 유일한지

를 본다. 끝으로 실제 로더(``domain_seed`` + 반도체 시드 함수)를 in-memory SQLite 위의 실제 서비스 함수에 연결해
두 번 돌려, 처음에는 오류 없이 모두 들어가고 두 번째에는 아무것도 새로 만들지 않는지(멱등) 확인한다.
라이브 서버는 부르지 않는다.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
import app.standard.models as sm
from app.catalog import service as catalog_service
from app.catalog.schemas import GlossaryTermCreate
from app.standard import service
from app.standard.schemas import (
    CodeGroupCreate,
    CodeValueCreate,
    DictionaryCreate,
    DomainCreate,
    TermCreate,
    WordCreate,
)

SEED_ROOT = Path(__file__).resolve().parent.parent / "scripts" / "seed"
DOMAINS = ("common", "commerce", "finance", "logistics")
FILES = ("dictionary", "words", "domains", "terms", "code_groups", "glossary")

sys.path.insert(0, str(SEED_ROOT))
import domain_seed  # noqa: E402
import seed_semiconductor as base  # noqa: E402  (domain_seed 가 경로를 더한다)


def _load(domain: str, name: str):
    return json.loads((SEED_ROOT / domain / f"{name}.json").read_text(encoding="utf-8"))


def _physical(term: dict, words: dict[str, dict]) -> str:
    """로더(``seed_terms``)가 만드는 물리명과 같은 규칙 — 단어 약어를 밑줄로 잇고 소문자."""
    return "_".join(words[w]["word_abbr"] for w in term["words"]).lower()


@pytest.mark.parametrize("domain", DOMAINS)
def test_seed_files_match_semiconductor_format(domain):
    """파일 구성 · 항목 키가 반도체 시드와 같고 생성 스키마를 통과한다."""
    assert {p.stem for p in (SEED_ROOT / domain).glob("*.json")} == set(FILES)
    assert (SEED_ROOT / domain / f"seed_{domain}.py").exists()
    semi = {n: json.loads((SEED_ROOT / "semiconductor" / f"{n}.json").read_text(encoding="utf-8"))
            for n in FILES if n != "glossary"}

    d = _load(domain, "dictionary")
    assert set(d) == set(semi["dictionary"])
    DictionaryCreate(**{k: v for k, v in d.items() if k != "created_by"})
    for name, schema in (("words", WordCreate), ("domains", DomainCreate)):
        rows = _load(domain, name)
        allowed = set().union(*(set(r) for r in semi[name]))
        for r in rows:
            assert set(r) <= allowed, (name, r)
            schema(dictionary_id=1, **r)
    for g in _load(domain, "code_groups"):
        CodeGroupCreate(dictionary_id=1, **{k: v for k, v in g.items() if k != "values"})
        for v in g["values"]:
            CodeValueCreate(**v)
    for t in _load(domain, "terms"):
        assert set(t) == {"term_name", "words", "domain", "description"}


@pytest.mark.parametrize("domain", DOMAINS)
def test_seed_files_are_consistent(domain):
    words = _load(domain, "words")
    domains = _load(domain, "domains")
    terms = _load(domain, "terms")
    groups = _load(domain, "code_groups")
    by_word = {w["word_name"]: w for w in words}

    def _unique(values, what):
        dup = sorted({v for v in values if values.count(v) > 1})
        assert not dup, f"{domain} {what} 중복: {dup}"

    _unique([w["word_name"] for w in words], "단어 이름")
    _unique([w["word_abbr"] for w in words], "단어 약어")
    _unique([d["domain_name"] for d in domains], "도메인 이름")
    _unique([t["term_name"] for t in terms], "용어 이름")
    _unique([g["group_name"] for g in groups], "코드 그룹 이름")

    domain_names = {d["domain_name"] for d in domains}
    for t in terms:
        missing = [w for w in t["words"] if w not in by_word]
        assert not missing, f"{domain} 용어 {t['term_name']}: 사전에 없는 단어 {missing}"
        assert t["domain"] in domain_names, f"{domain} 용어 {t['term_name']}: 없는 도메인 {t['domain']}"
        # 로더가 만드는 물리명이 서버 형식 검사를 통과한다
        TermCreate(dictionary_id=1, term_name=t["term_name"], physical_name=_physical(t, by_word))
    _unique([_physical(t, by_word) for t in terms], "용어 물리명")

    # 분량: 단어 · 용어 수십 개, 코드 그룹 10개 안팎
    assert len(words) >= 30 and len(terms) >= 30 and 8 <= len(groups) <= 12
    for g in groups:
        codes = [v["code_value"] for v in g["values"]]
        _unique(codes, f"코드 그룹 {g['group_name']} 의 코드 값")
        assert len(codes) >= 2
        assert [v["sort_order"] for v in g["values"]] == list(range(1, len(codes) + 1))
    # 코드 그룹을 가리키는 '…코드' 용어가 코드 도메인을 쓴다
    for t in terms:
        if t["term_name"] in {g["group_name"] for g in groups}:
            assert t["domain"] in {"코드", "은행코드"}, t


@pytest.mark.parametrize("domain", DOMAINS)
def test_glossary_tree(domain):
    tree = _load(domain, "glossary")
    items = list(domain_seed.iter_glossary(tree))
    assert len(tree) == 1 and tree[0]["term_type"] == "CATEGORY"  # 도메인 이름의 최상위 분류 하나
    for node, parent in items:
        GlossaryTermCreate(name=node["name"], description=node.get("description"), term_type=node["term_type"])
        assert node.get("description")
        if node["term_type"] == "TERM":
            assert parent is not None and not node.get("children"), node
    assert sum(1 for n, _ in items if n["term_type"] == "TERM") >= 8
    assert sum(1 for n, _ in items if n["term_type"] == "CATEGORY") >= 3


def test_glossary_names_unique_across_domains():
    """용어집 이름은 (유형, 이름) 으로 전역 유일 — 도메인끼리 겹치면 두 번째 시드가 그 항목을 건너뛴다."""
    seen: dict[tuple[str, str], str] = {}
    for domain in DOMAINS:
        for node, _ in domain_seed.iter_glossary(_load(domain, "glossary")):
            key = (node["term_type"], node["name"])
            assert key not in seen, f"{key} 가 {seen.get(key)} · {domain} 에 함께 있습니다"
            seen[key] = domain


# ---------------------------------------------------------------------------
# 실제 로더 → 실제 서비스 (in-memory SQLite)
# ---------------------------------------------------------------------------

def _tables():
    tables = [
        sm.StandardDictionary.__table__, sm.StandardWord.__table__, sm.CodeGroup.__table__,
        sm.CodeValue.__table__, sm.StandardDomain.__table__, sm.StandardTerm.__table__,
        sm.StandardTermWord.__table__, sm.TermColumnMapping.__table__, sm.StandardChangeLog.__table__,
        cm.GlossaryTerm.__table__, cm.DatasetGlossaryTerm.__table__,
    ]
    pending, seen = list(tables), set()
    while pending:
        t = pending.pop()
        if t.name in seen:
            continue
        seen.add(t.name)
        if t not in tables:
            tables.append(t)
        pending.extend(fk.column.table for fk in t.foreign_keys)
    return tables


class _ServiceBackedApi:
    """로더의 ``api_call`` 대신 — 경로를 실제 서비스 함수로 보낸다. 409 는 실제 API 처럼 None."""

    def __init__(self, loop, factory):
        self.loop, self.factory = loop, factory
        self.posts: list[str] = []

    def __call__(self, _base_url, method, path, data=None):
        return self.loop.run_until_complete(self._dispatch(base.API_PREFIX, method, path, data))

    async def _dispatch(self, prefix, method, path, data):
        parts = urlsplit(path)
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        p = parts.path
        if method == "POST":
            self.posts.append(f"{prefix}{p}")
        async with self.factory() as s:
            try:
                out = await self._route(s, prefix, method, p, q, data)
                await s.commit()
            except (service.StandardError, catalog_service.GlossaryError) as e:
                if e.status_code == 409:
                    return None
                raise AssertionError(f"{method} {prefix}{p} → {e.status_code}: {e.message}") from e
        if isinstance(out, list):
            return [o.model_dump(mode="json") for o in out]
        return out.model_dump(mode="json") if out is not None else None

    @staticmethod
    async def _route(s, prefix, method, p, q, data):
        if prefix == "/api/v1/catalog":
            assert p == "/glossary"
            if method == "GET":
                return await catalog_service.list_glossary_terms(s)
            return await catalog_service.create_glossary_term(s, GlossaryTermCreate(**data))
        dict_id = int(q["dictionary_id"]) if "dictionary_id" in q else None
        if method == "GET":
            if p == "/dictionaries":
                return await service.list_dictionaries(s)
            if m := re.fullmatch(r"/code-groups/(\d+)", p):
                return await service.get_code_group_response(s, int(m.group(1)))
            lister = {"/words": service.list_words, "/domains": service.list_domains,
                      "/code-groups": service.list_code_groups, "/terms": service.list_terms}[p]
            return await lister(s, dict_id)
        if p == "/dictionaries":
            return await service.create_dictionary(s, DictionaryCreate(**data))
        if m := re.fullmatch(r"/code-groups/(\d+)/values", p):
            return await service.add_code_value(s, int(m.group(1)), CodeValueCreate(**data))
        create = {"/words": (service.create_word, WordCreate), "/domains": (service.create_domain, DomainCreate),
                  "/code-groups": (service.create_code_group, CodeGroupCreate),
                  "/terms": (service.create_term, TermCreate)}[p]
        return await create[0](s, create[1](**data))


def _run_loader(api, domain):
    base.SEED_DIR = SEED_ROOT / domain
    url = "http://seed.test"
    dict_id = base.seed_dictionary(url, False)
    assert dict_id
    word_map = base.seed_words(url, dict_id, False)
    domain_map = base.seed_domains(url, dict_id, False)
    base.seed_code_groups(url, dict_id, False)
    base.seed_terms(url, dict_id, word_map, domain_map, False)
    domain_seed.seed_glossary(url, False)
    return dict_id


def test_loader_seeds_all_domains_idempotently(monkeypatch, capsys):
    loop = asyncio.new_event_loop()
    try:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")

        @event.listens_for(engine.sync_engine, "connect")
        def _fk_on(dbapi_conn, _rec):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

        async def _init():
            async with engine.begin() as conn:
                await conn.run_sync(lambda sc: cm.Base.metadata.create_all(sc, tables=_tables()))

        loop.run_until_complete(_init())
        factory = async_sessionmaker(engine, expire_on_commit=False)
        api = _ServiceBackedApi(loop, factory)

        def _catalog_call(_base_url, method, path, data=None):
            return loop.run_until_complete(api._dispatch("/api/v1/catalog", method, path, data))

        async def _no_embed(*_a, **_k):
            return None

        import app.embedding.service as emb
        monkeypatch.setattr(emb, "embed_entity_background", _no_embed)
        monkeypatch.setattr(base, "api_call", api)
        monkeypatch.setattr(domain_seed, "catalog_call", _catalog_call)
        monkeypatch.setattr(base, "SEED_DIR", base.SEED_DIR)

        for domain in DOMAINS:
            _run_loader(api, domain)
        first = capsys.readouterr().out
        assert "ERROR" not in first and "SKIP" not in first
        assert not re.search(r"Errors: [1-9]", first), first

        async def _counts():
            async with factory() as s:
                out = {}
                for domain in DOMAINS:
                    d = _load(domain, "dictionary")["dict_name"]
                    did = (await s.execute(select(sm.StandardDictionary.id)
                                           .where(sm.StandardDictionary.dict_name == d))).scalar_one()
                    terms = (await s.execute(select(sm.StandardTerm)
                                             .where(sm.StandardTerm.dictionary_id == did))).scalars().all()
                    words = (await s.execute(select(sm.StandardWord.id)
                                             .where(sm.StandardWord.dictionary_id == did))).all()
                    out[domain] = (len(words), len(terms), {t.term_name: t.domain_id for t in terms})
                glossary = (await s.execute(select(cm.GlossaryTerm))).scalars().all()
                return out, glossary

        counts, glossary = loop.run_until_complete(_counts())
        for domain in DOMAINS:
            n_words, n_terms, term_domains = counts[domain]
            assert n_words == len(_load(domain, "words"))
            assert n_terms == len(_load(domain, "terms"))
            assert all(term_domains.values()), f"{domain}: 도메인이 연결되지 않은 용어"
        expected = sum(len(list(domain_seed.iter_glossary(_load(d, "glossary")))) for d in DOMAINS)
        assert len(glossary) == expected
        by_id = {g.id: g for g in glossary}
        assert all(by_id[g.parent_id].term_type == "CATEGORY" for g in glossary if g.parent_id)

        # 두 번째 실행 — 새로 만드는 것이 없다
        api.posts.clear()
        for domain in DOMAINS:
            _run_loader(api, domain)
        assert api.posts == []
        loop.run_until_complete(engine.dispose())
    finally:
        loop.close()
