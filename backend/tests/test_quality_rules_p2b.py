# SPDX-License-Identifier: Apache-2.0
"""품질 규칙 보강 2차(TODO-091) 테스트.

- 품질 지표(정의)의 날짜 형식 · 여부 허용 값을 비우면 기관 공통 기본값(설정 › 데이터 품질)으로 진단 — 미리보기도 같게
- 데이터 표준(공통표준용어 — 표준 용어 · 분류어)으로 컬럼 도메인 정하기, 없으면 끝 단어 표
- 테이블 간 중복(CROSS_DUPLICATE) — 다른 데이터셋의 컬럼에도 있는 값의 행. Trino · 원천 직접 경로

실행:
    cd backend
    PYTHONPATH=$(pwd) python -m pytest -q tests/test_quality_rules_p2b.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

import app.catalog.models as cm
from app.quality import definitions, indicators, rule_direct, rule_sql, runs, standard_domains
from app.quality.rule_sql import RuleSpec, TableRef
from app.quality.schemas import (
    QualityAssignRequest,
    QualityDefinitionWrite,
    QualityRuleCreate,
    QualitySqlPreviewRequest,
)
from app.settings.models import CatalogConfiguration
from app.standard.models import (
    CodeGroup,
    StandardDictionary,
    StandardDomain,
    StandardTerm,
    StandardWord,
)
from tests.test_quality_trino_runs import (  # noqa: F401 — _no_alerts 는 autouse fixture
    _api,
    _FakeTrino,
    _make_sessionmaker,
    _no_alerts,
    _results,
    _run,
    _seed,
    _start,
    _work,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "extensions" / "argus-catalog-quality-worker" / "src"))
from quality_worker import direct  # noqa: E402

T = TableRef("pg_sales", "public", "orders")
SOURCE = {"host": "pg.local", "port": 5432, "database": "sales", "username": "reader", "password": "s3cret"}


@pytest.fixture(autouse=True)
def _no_standard():
    """데이터 표준 표는 프로세스 전역 — 테스트마다 비운다."""
    indicators.set_standard(None, None)
    yield
    indicators.set_standard(None, None)


def _configure(sm, values: dict[str, str]) -> None:
    async def go(s):
        for k, v in values.items():
            s.add(CatalogConfiguration(category="quality", config_key=k, config_value=v))
    _run(sm, go)


# ---------------------------------------------------------------------------
# 품질 지표의 기관 공통 기본값
# ---------------------------------------------------------------------------

def test_definition_may_leave_date_format_and_yn_values_blank() -> None:
    date = QualityDefinitionWrite(name="날짜 기관 표준", category="DATE", check_type="DATE_FORMAT", expected_value=" ")
    assert date.expected_value is None
    yn = QualityDefinitionWrite(name="여부 기관 값", category="YN", check_type="ACCEPTED_VALUES")
    assert yn.expected_value is None
    for bad in ({"category": "CODE", "check_type": "ACCEPTED_VALUES"},          # 코드는 기관 기본값이 없다
                {"category": "DATE", "check_type": "DATE_RANGE"},               # 범위는 적어야 한다
                {"category": "YN", "check_type": "REGEX"}):
        with pytest.raises(ValidationError):
            QualityDefinitionWrite(name="x", **bad)


def test_preview_fills_org_defaults(tmp_path) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    _configure(sm, {"quality_default_yn_values": '["1","0"]', "quality_default_date_format": "YYYY-MM-DD"})

    yn = _run(sm, lambda s: definitions.preview_sql(s, QualitySqlPreviewRequest(check_type="ACCEPTED_VALUES", domain="YN")))
    assert "IN ('1', '0')" in yn.sql and "기관 공통 여부 값(1 · 0)" in yn.note
    code = _run(sm, lambda s: definitions.preview_sql(s, QualitySqlPreviewRequest(check_type="ACCEPTED_VALUES", domain="CODE")))
    assert code.sql is None, "코드 분류는 채우지 않는다 — 규칙 오류"
    fmt = _run(sm, lambda s: definitions.preview_sql(s, QualitySqlPreviewRequest(check_type="DATE_FORMAT")))
    assert "'%Y-%m-%d'" in fmt.sql and "기관 표준 날짜 형식(YYYY-MM-DD)" in fmt.note
    # 컬럼 이름으로 여부를 알면 도메인 없이도 채운다
    by_name = _run(sm, lambda s: definitions.preview_sql(
        s, QualitySqlPreviewRequest(check_type="ACCEPTED_VALUES", column_name="del_yn")))
    assert "IN ('1', '0')" in by_name.sql


def test_blank_yn_definition_assigned_to_any_column_runs_with_org_values(tmp_path, monkeypatch) -> None:
    """여부 지표를 이름이 여부답지 않은 컬럼(amt)에 할당해도 규칙의 도메인(YN)으로 기관 공통 값을 채운다."""
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, []))
    _configure(sm, {"quality_default_yn_values": '["T","F"]'})
    made = _run(sm, lambda s: definitions.create_definition(
        s, QualityDefinitionWrite(name="여부 기관 값", category="YN", check_type="ACCEPTED_VALUES")))
    _run(sm, lambda s: definitions.assign(
        s, made.id, QualityAssignRequest(columns=[{"dataset_id": ds_id, "column_name": "amt"}])))
    fake = _FakeTrino(lambda _sql: [10, 10, 0])
    _start(sm, monkeypatch, fake, ds_id)
    assert "IN ('T', 'F')" in fake.calls[0]["sql"]


# ---------------------------------------------------------------------------
# 데이터 표준 → 도메인
# ---------------------------------------------------------------------------

def test_domain_of_korean_names() -> None:
    of = standard_domains.domain_of_name
    assert of("금액N15") == "AMOUNT" and of("여부C1") == "YN" and of(" 율 ") == "RATE" and of("번호V20") == "NUMBER"
    assert of("명V100") is None and of("") is None and of(None) is None and of("AMT") is None


def test_standard_takes_precedence_over_suffix_table() -> None:
    assert indicators.suffix_domain("svc_se") == "CODE" and indicators.suffix_domain("pay_mny") is None
    terms, suffixes = standard_domains.build(
        [("MNY", "금액"), ("SE", "수"), ("MNY", "여부"), ("NM", "명")],      # 뒤의 MNY(다른 사전)는 무시
        [("CUST_GRD", "코드C2"), ("ETC_NM", "명V100")])
    assert terms == {"CUST_GRD": "CODE"} and suffixes == {"MNY": "AMOUNT", "SE": "QUANTITY"}
    indicators.set_standard(terms, suffixes)
    assert indicators.suffix_domain("pay_mny") == "AMOUNT", "표준 분류어"
    assert indicators.suffix_domain("svc_se") == "QUANTITY", "표준이 끝 단어 표보다 먼저"
    assert indicators.suffix_domain("cust_grd") == "CODE", "물리명이 같은 표준 용어"
    assert indicators.suffix_domain("use_yn") == "YN", "표준에 없으면 끝 단어 표"
    assert indicators.resolve_domain("MIN_VALUE", None, "payMny") == "AMOUNT"
    assert indicators.indicator_of("ACCEPTED_VALUES", None, "cust_grd").key == "CODE"
    assert "MNY" in indicators.hint_words("AMOUNT") and indicators.suggests("AMOUNT", "pay_mny")
    assert indicators.suggests("CODE", "CUST_GRD") and not indicators.suggests("DIVERSITY", "cust_grd"), \
        "표준 용어로 정해진 컬럼은 끝 단어로 다시 추정하지 않는다"
    indicators.set_standard(None, None)
    assert indicators.suffix_domain("pay_mny") is None, "표준을 비우면 끝 단어 표로 되돌아간다"


def test_load_reads_active_standard(tmp_path) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))

    async def seed(s):
        conn = await s.connection()
        await conn.run_sync(lambda c: [m.__table__.create(c, checkfirst=True) for m in (
            StandardDictionary, StandardWord, CodeGroup, StandardDomain, StandardTerm)])
        live = StandardDictionary(dict_name="공통표준", status="ACTIVE")
        old = StandardDictionary(dict_name="옛 표준", status="INACTIVE")
        s.add_all([live, old])
        await s.flush()
        s.add_all([
            StandardWord(dictionary_id=live.id, word_name="금액", word_english="Money", word_abbr="MNY", word_type="SUFFIX"),
            StandardWord(dictionary_id=live.id, word_name="여부", word_english="Flag", word_abbr="AT", word_type="SUFFIX",
                         is_forbidden="true"),
            StandardWord(dictionary_id=live.id, word_name="수", word_english="Count", word_abbr="CO", word_type="GENERAL"),
            StandardWord(dictionary_id=old.id, word_name="율", word_english="Rate", word_abbr="RAT", word_type="SUFFIX"),
        ])
        dom = StandardDomain(dictionary_id=live.id, domain_name="코드C2", data_type="CHAR", data_length=2)
        s.add(dom)
        await s.flush()
        s.add(StandardTerm(dictionary_id=live.id, term_name="고객등급", term_english="Customer Grade",
                           term_abbr="CUST_GRD", physical_name="cust_grd", domain_id=dom.id))
        await s.commit()

    _run(sm, seed)
    count = _run(sm, standard_domains.refresh)
    assert count == 2
    assert indicators.suffix_domain("pay_mny") == "AMOUNT" and indicators.suffix_domain("cust_grd") == "CODE"
    assert indicators.suffix_domain("del_at") is None and indicators.suffix_domain("x_rat") is None, \
        "금칙어 · 일반 단어 · 쓰지 않는 사전은 보지 않는다"


def test_candidates_include_standard_terms(tmp_path) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    _ds_id, _ = asyncio.run(_seed(sm, [], columns={"cust_grd": "varchar(2)", "pay_mny": "numeric", "memo": "text"}))
    indicators.set_standard({"CUST_GRD": "CODE"}, {"MNY": "AMOUNT"})
    code = _run(sm, lambda s: definitions.create_definition(
        s, QualityDefinitionWrite(name="등급 코드", category="CODE", check_type="ACCEPTED_VALUES", expected_value='["A","B"]')))
    amount = _run(sm, lambda s: definitions.create_definition(
        s, QualityDefinitionWrite(name="금액 0 이상", category="AMOUNT", check_type="MIN_VALUE", expected_value="0")))
    assert [c.column_name for c in _run(sm, lambda s: definitions.list_candidates(s, code.id))] == ["cust_grd"]
    assert [c.column_name for c in _run(sm, lambda s: definitions.list_candidates(s, amount.id))] == ["pay_mny"]


# ---------------------------------------------------------------------------
# 테이블 간 중복
# ---------------------------------------------------------------------------

def test_cross_duplicate_compiles_like_referential() -> None:
    other = TableRef("pg_sales", "archive", "orders_2023")
    spec = RuleSpec(1, "CROSS_DUPLICATE", "order_no", "9#order_no", threshold=100)
    c = rule_sql.compile_rule(spec, T, {"order_no": "varchar(20)"}, (other, "order_no"))
    assert c.own_sql == (
        'SELECT count(*), count_if(p.k IS NOT NULL) FROM "pg_sales"."public"."orders" c '
        'LEFT JOIN (SELECT DISTINCT "order_no" AS k FROM "pg_sales"."archive"."orders_2023" WHERE "order_no" IS NOT NULL) p '
        'ON c."order_no" = p.k WHERE c."order_no" IS NOT NULL')
    assert c.sample_sql.endswith("AND p.k IS NOT NULL LIMIT 5")
    failed = c.judge(0, [100, 3])
    assert not failed.passed and (failed.checked_count, failed.error_count) == (100, 3)
    assert "archive.orders_2023.order_no 에도 있는 값의 행 3건" in failed.detail
    loose = rule_sql.compile_rule(RuleSpec(1, "CROSS_DUPLICATE", "order_no", "9#order_no", threshold=95), T,
                                  {"order_no": "varchar(20)"}, (other, "order_no"))
    assert loose.judge(0, [100, 3]).passed, "겹치지 않는 행 97% ≥ 임계값 95%"
    assert rule_sql.compile_rule(spec, T, None, "참조 데이터셋을 찾을 수 없습니다: 9").detail.startswith("참조 데이터셋")
    # 참조관계는 그대로
    ref = rule_sql.compile_rule(RuleSpec(1, "REFERENTIAL", "order_no", "9#order_no"), T, None, (other, "order_no"))
    assert ref.own_sql.startswith("SELECT count(*), count_if(p.k IS NULL) FROM")


def test_cross_duplicate_rule_shape_and_indicator() -> None:
    QualityRuleCreate(dataset_id=1, rule_name="x", check_type="CROSS_DUPLICATE", column_name="id", expected_value="7#id")
    for bad in (None, "7", "#id"):
        with pytest.raises(ValidationError):
            QualityRuleCreate(dataset_id=1, rule_name="x", check_type="CROSS_DUPLICATE", column_name="id", expected_value=bad)
    assert indicators.indicator_of("CROSS_DUPLICATE", None, "id").key == "DUPLICATE"
    dup = indicators.get("DUPLICATE")
    assert dup in indicators.definable() and indicators.definable_types(dup) == ("UNIQUE",), \
        "테이블마다 다른 비교는 지표로 미리 정하지 않는다"
    assert "CROSS_DUPLICATE" in rule_direct.DIRECT_CHECK_TYPES and "CROSS_DUPLICATE" not in rule_direct.PROBE_TYPES


def test_indicators_api_lists_definable_types(tmp_path) -> None:
    client = _api(_make_sessionmaker(str(tmp_path / "q.db")))
    listed = {i["key"]: i for i in client.get("/api/v1/quality/indicators").json()}
    assert listed["DUPLICATE"]["check_types"] == ["UNIQUE", "CROSS_DUPLICATE"]
    assert listed["DUPLICATE"]["definable"] and listed["DUPLICATE"]["definable_types"] == ["UNIQUE"]
    assert listed["LOGICAL"]["definable_types"] == []


async def _other(sm, *, same_source: bool = True) -> int:
    """비교할 데이터셋 — 같은 원본(pg-1) 또는 다른 원본."""
    from sqlalchemy import select

    async with sm() as s:
        child = (await s.execute(select(cm.Dataset).where(cm.Dataset.name == "orders"))).scalar_one()
        src_id = child.datasource_id
        if not same_source:
            other = cm.Datasource(datasource_id="pg-2", name="crm-pg", type="postgresql")
            s.add(other)
            await s.flush()
            src_id = other.id
        d = cm.Dataset(urn="urn:argus:dataset:pg-1:archive.orders_2023", name="orders_2023", datasource_id=src_id,
                       catalog_id=child.catalog_id, qualified_name="pg-1.archive.orders_2023")
        s.add(d)
        await s.commit()
        return d.id


def _add_cross(sm, ds_id: int, expected: str, threshold: float = 100) -> int:
    from app.quality.models import QualityRule

    async def add(s):
        rule = QualityRule(dataset_id=ds_id, rule_name="지난해 주문과 중복", check_type="CROSS_DUPLICATE",
                           column_name="cust_id", expected_value=expected, threshold=threshold,
                           severity="WARNING", is_active="true")
        s.add(rule)
        await s.flush()
        return rule.id
    return _run(sm, add)


def test_trino_run_counts_overlapping_rows(tmp_path, monkeypatch) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, []))
    other_id = asyncio.run(_other(sm))
    rule_id = _add_cross(sm, ds_id, f"{other_id}#cust_id")
    fake = _FakeTrino(lambda _sql: [40, 4])
    _start(sm, monkeypatch, fake, ds_id)
    assert '"pg_sales"."archive"."orders_2023"' in fake.calls[0]["sql"] and "p.k IS NOT NULL" in fake.calls[0]["sql"]
    assert fake.calls[1]["sql"].endswith("AND p.k IS NOT NULL LIMIT 5"), "겹치는 행을 위반 샘플로"
    result = _results(sm, ds_id)[rule_id]
    assert result.passed == "false" and (result.checked_count, result.error_count) == (40, 4)


def test_direct_run_joins_inside_the_same_source(tmp_path, monkeypatch) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, [], connect=False, source_config=SOURCE))
    other_id = asyncio.run(_other(sm))
    rule_id = _add_cross(sm, ds_id, f"{other_id}#cust_id", threshold=90)
    queries: list[str] = []

    async def fetch_row(source, sql, **_):
        queries.append(sql)
        return [10, 1]

    monkeypatch.setattr(direct, "fetch_row", fetch_row)
    run = _run(sm, lambda s: runs.create_run(s, ds_id, "alice"))
    assert run.engine == "DIRECT"
    assert asyncio.run(_work(sm)) is True
    assert queries == [
        'SELECT count(*), sum(CASE WHEN p.k IS NOT NULL THEN 1 ELSE 0 END) FROM "public"."orders" c '
        'LEFT JOIN (SELECT DISTINCT "cust_id" AS k FROM "archive"."orders_2023" WHERE "cust_id" IS NOT NULL) p '
        'ON c."cust_id" = p.k WHERE c."cust_id" IS NOT NULL']
    result = _results(sm, ds_id)[rule_id]
    assert result.passed == "true" and (result.checked_count, result.error_count) == (10, 1), "겹치지 않는 행 90%"


def test_direct_cross_duplicate_needs_the_same_source(tmp_path, monkeypatch) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, [], connect=False, source_config=SOURCE))
    other_id = asyncio.run(_other(sm, same_source=False))
    rule_id = _add_cross(sm, ds_id, f"{other_id}#cust_id")
    plan_sql = rule_direct.referential_sample_sql("mssql", ("dbo", "a"), "x", ("dbo", "b"), "x", 5, overlap=True)
    assert plan_sql.startswith("SELECT TOP (5) c.*") and plan_sql.endswith("AND p.k IS NOT NULL")

    async def fetch_row(*_a, **_k):
        raise AssertionError("다른 원본이면 쿼리를 내지 않는다")

    monkeypatch.setattr(direct, "fetch_row", fetch_row)
    _run(sm, lambda s: runs.create_run(s, ds_id, "alice"))
    asyncio.run(_work(sm))  # 워커에 낼 쿼리가 없으면 카탈로그가 바로 판정한다
    result = _results(sm, ds_id)[rule_id]
    assert result.passed == "false" and "같은 원본 데이터 소스" in result.detail


def test_preview_shows_cross_duplicate_query(tmp_path) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, []))
    other_id = asyncio.run(_other(sm))
    preview = _run(sm, lambda s: definitions.preview_sql(s, QualitySqlPreviewRequest(
        check_type="CROSS_DUPLICATE", expected_value=f"{other_id}#cust_id", column_name="cust_id", dataset_id=ds_id,
        threshold=99)))
    assert "count_if(p.k IS NOT NULL)" in preview.sql and "orders_2023" in preview.sql
    assert "임계값 99%" in preview.judgement
