# SPDX-License-Identifier: Apache-2.0
"""품질 규칙 보강(TODO-091)과 배치 이력 · PDF 리포트 보강(TODO-089) 테스트.

- 날짜: 두 자리 연도 · 영문 월 이름 형식, 날짜 범위(DATE_RANGE — 너무 이른 · 미래 날짜), 기관 표준 형식
- 금액 · 수량 · 율: 문자 컬럼의 숫자 값(NUMERIC)
- 논리관계 조건의 괄호, 계산식의 함수(ROUND · TRUNC · FLOOR · CEIL · ABS)
- 기관 공통 기본값(여부 허용 값 · 날짜 표준 형식) — 설정, 진단 요청 때 채움
- 규칙 추천 — 컬럼 이름의 끝 단어로 날짜 형식 · 범위 · 시간순서 · 여부 · 숫자 값 …, 후보마다 도메인
- 배치 이력의 상태 · 기간 필터, 보존 기간 정리, PDF 의 추이 차트 · 대체 글꼴

각 규칙은 Trino 경로(rule_sql)와 원천 직접 경로(rule_direct → 품질 워커 quality_worker.direct)를 함께 본다.

실행:
    cd backend
    PYTHONPATH=$(pwd) python -m pytest -q tests/test_quality_rules_p2.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.quality import execution, jobs, report_pdf, rule_direct, rule_sql, service
from app.quality import indicators as quality_indicators
from app.quality.models import DataProfile, QualityJob, QualityJobRun, QualityRun
from app.quality.rule_sql import Outcome, RuleSpec, TableRef
from app.settings.models import CatalogConfiguration
from tests.test_quality_trino_runs import (  # noqa: F401 — _no_alerts 는 autouse fixture
    _app,
    _FakeTrino,
    _make_sessionmaker,
    _no_alerts,
    _run,
    _seed,
    _start,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "extensions" / "argus-catalog-quality-worker" / "src"))
from quality_worker import direct  # noqa: E402

T = TableRef("pg_sales", "public", "orders")
TODAY = date(2026, 11, 21)
TYPES = {"reg_ymd": "varchar(8)", "reg_dt": "varchar(20)", "paid_at": "timestamp", "amt": "varchar(20)",
         "qty": "integer", "supply": "decimal(12,2)", "vat": "decimal(12,2)", "cnt": "integer",
         "use_yn": "char(1)", "stts_cd": "varchar(4)", "end_ymd": "varchar(8)"}


def _spec(check: str, column: str | None = None, expected: str | None = None) -> RuleSpec:
    return RuleSpec(1, check, column, expected)


def _values(spec: dict, rows: list[dict]) -> list:
    """명세 하나를 워커 코드로 계산한 값(행 수 빼고)."""
    columns = list(rows[0]) if rows else []
    step = {"columns": columns, "char_columns": [], "probes": [{"key": "k", **spec}]}
    results, _ = direct.evaluate(step, [tuple(r.values()) for r in rows])
    (result,) = results
    assert "error" not in result, result
    return result["row"][1:]


# ---------------------------------------------------------------------------
# 날짜 — 두 자리 연도 · 영문 월 이름
# ---------------------------------------------------------------------------

def test_date_format_two_digit_year_and_month_names() -> None:
    spec = rule_sql.date_format_spec
    assert spec("yymmdd").parse_format == "%y%m%d"
    assert spec("DD-MON-YYYY") == rule_sql.DateFormat("DD-MON-YYYY", r"^\d{2}\-[A-Za-z]{3}\-\d{4}$", "%d-%b-%Y")
    assert spec("MONTH DD, YYYY").parse_format == "%M %d, %Y", "MONTH 가 MON 보다 먼저, 쉼표는 구분자"
    assert spec("MON-YYYY").suffix == " 01" and spec("YY").parse_format is None, "일이 없으면 1일, 연도만이면 모양만"
    for bad in ("YYYY-MON-MM", "YY-YYYY"):
        with pytest.raises(rule_sql.ExpressionError, match="두 번"):
            spec(bad)
    # 원천 직접 — date_parse 형식을 낱말마다 strptime 으로(분 %i → %M, 월 이름 %M → %B 이 엉키지 않게)
    assert rule_direct.strptime_format("%d-%b-%y %H:%i") == "%d-%b-%y %H:%M"
    assert rule_direct.strptime_format("%M %d, %Y") == "%B %d, %Y"

    c = rule_sql.compile_rule(_spec("DATE_FORMAT", "reg_dt", "DD-MON-YYYY"), T, TYPES)
    assert "'%d-%b-%Y'" in c.exprs[1] and "[A-Za-z]{3}" in c.exprs[1]
    probe = rule_direct.probe(_spec("DATE_FORMAT", "reg_dt", "DD-MON-YYYY"), TYPES)
    rows = [{"reg_dt": v} for v in ("05-Jan-2024", "05-JAN-2024", "31-Feb-2024", "5-Jan-2024", "05-Jnu-2024", None)]
    assert _values(probe, rows) == [5, 3], "대소문자는 가리지 않고, 달력 · 자릿수 · 월 이름이 틀리면 오류"
    yy = rule_direct.probe(_spec("DATE_FORMAT", "reg_ymd", "YYMMDD"), TYPES)
    assert _values(yy, [{"reg_ymd": v} for v in ("240105", "241305", "20240105")]) == [3, 2]


def test_continuity_rejects_name_formats_without_crashing() -> None:
    with pytest.raises(rule_sql.ExpressionError):
        rule_sql.continuity_spec("MONTH MON-YYYY")
    assert rule_sql.continuity_spec("YEAR YYYY MONTH").like == "____ %", "길이가 정해지지 않은 낱말은 %"


# ---------------------------------------------------------------------------
# 날짜 범위 (DATE_RANGE)
# ---------------------------------------------------------------------------

def test_date_range_spec_shapes() -> None:
    r = rule_sql.date_range_spec("1900-01-01 ~ today YYYYMMDD")
    assert (r.lower, r.upper, r.date_format.name) == ("1900-01-01", "TODAY", "YYYYMMDD")
    assert r.bounds(TODAY) == (date(1900, 1, 1), TODAY)
    assert rule_sql.date_range_spec("~ TODAY-30").bounds(TODAY) == (None, TODAY - timedelta(days=30))
    assert rule_sql.date_range_spec("2000-01-01 ~").date_format is None
    assert rule_sql.date_range_spec("2000-01-01 ~ YYYY-MM-DD").date_format.name == "YYYY-MM-DD", "상한 없이 형식만"
    for bad, why in (("", "하한"), ("~", "하나는"), ("abc ~ TODAY", "하한을 읽을 수 없습니다"),
                     ("2024-02-30 ~", "달력에 없는"), ("2024-01-01 ~ 2023-01-01", "늦습니다"),
                     ("~ TODAY HH24:MI", "연도"), ("~ TODAY QQ", "읽을 수 없습니다")):
        with pytest.raises(rule_sql.ExpressionError, match=why):
            rule_sql.date_range_spec(bad)
    rule_sql.check_expression("DATE_RANGE", "~ TODAY")
    with pytest.raises(rule_sql.ExpressionError):
        rule_sql.check_expression("DATE_RANGE", "TODAY")


def test_date_range_on_both_paths() -> None:
    rule = _spec("DATE_RANGE", "reg_ymd", "1900-01-01 ~ TODAY YYYYMMDD")
    c = rule_sql.compile_rule(rule, T, TYPES, today=TODAY)
    assert "date_parse" in c.exprs[0] and "'%Y%m%d'" in c.exprs[0]
    assert "< DATE '1900-01-01'" in c.exprs[1] and "> DATE '2026-11-21'" in c.exprs[1]
    out = c.judge(10, [8, 2])
    assert not out.passed and (out.checked_count, out.error_count) == (8, 2) and "1900-01-01 ~ 2026-11-21" in out.detail

    temporal = rule_sql.compile_rule(_spec("DATE_RANGE", "paid_at", "~ TODAY"), T, TYPES, today=TODAY)
    assert temporal.exprs == ('count_if(CAST("paid_at" AS date) IS NOT NULL)',
                              "count_if(CAST(\"paid_at\" AS date) > DATE '2026-11-21')")
    no_format = rule_sql.compile_rule(_spec("DATE_RANGE", "reg_ymd", "~ TODAY"), T, TYPES, today=TODAY)
    assert isinstance(no_format, Outcome) and "날짜 형식" in no_format.detail

    probe = rule_direct.probe(rule, TYPES, TODAY)
    assert probe["kind"] == "daterange" and (probe["lower"], probe["upper"]) == ("1900-01-01", "2026-11-21")
    rows = [{"reg_ymd": v} for v in ("20240105", "18991231", "20261122", "2024013x", "20240230", None)]
    assert _values(probe, rows) == [3, 2], "형식에 맞지 않거나 달력에 없는 값은 세지 않는다(날짜 형식 규칙의 몫)"
    dated = rule_direct.probe(_spec("DATE_RANGE", "paid_at", "2000-01-01 ~ TODAY"), TYPES, TODAY)
    assert dated["date"] is None
    assert _values(dated, [{"paid_at": datetime(1999, 12, 31, 23)}, {"paid_at": datetime(2026, 11, 21, 23)},
                           {"paid_at": date(2027, 1, 1)}]) == [3, 2]
    # 워커가 모르는 명세는 규칙 하나의 실패(예전 워커) — 다른 규칙은 계속 된다
    assert direct.Probe({"key": "k", **probe}).kind == "daterange"
    assert quality_indicators.indicator_of("DATE_RANGE").key == "DATE"


# ---------------------------------------------------------------------------
# 숫자 값 (NUMERIC)
# ---------------------------------------------------------------------------

def test_numeric_text_on_both_paths() -> None:
    c = rule_sql.compile_rule(_spec("NUMERIC", "amt"), T, TYPES)
    assert "regexp_like" in c.exprs[1] and rule_sql.string_literal(rule_sql.NUMERIC_PATTERN) in c.exprs[1]
    assert rule_sql.compile_rule(_spec("NUMERIC", "qty"), T, TYPES).exprs == ('count("qty")', "0"), "숫자 타입은 언제나 숫자"
    probe = rule_direct.probe(_spec("NUMERIC", "amt"), TYPES)
    rows = [{"amt": v} for v in ("1000", "12.5", "-3", "+.5", "7.", "1,000", "abc", "1e5", " 1", "", None)]
    assert _values(probe, rows) == [10, 5]
    assert rule_direct.probe(_spec("NUMERIC", "qty"), TYPES)["valid"] is True
    # 원천 집계(PostgreSQL) — 숫자 타입만 원천에서, 문자 컬럼은 행을 읽어 워커가
    assert rule_direct.aggregate(_spec("NUMERIC", "qty"), TYPES, "postgresql", (None, "t"), 5).exprs == ('count("qty")', "0")
    assert rule_direct.aggregate(_spec("NUMERIC", "amt"), TYPES, "postgresql", (None, "t"), 5) is None
    # 금액 · 수량 · 율 — 이름 끝 단어로 도메인
    assert quality_indicators.indicator_of("NUMERIC", None, "sale_amt").key == "AMOUNT"
    assert quality_indicators.indicator_of("NUMERIC", "RATE", "x").key == "RATE"
    assert quality_indicators.wants(["QUANTITY"], "NUMERIC", None, "ord_cnt")


# ---------------------------------------------------------------------------
# 논리관계 — 괄호
# ---------------------------------------------------------------------------

def test_logical_parentheses_on_both_paths() -> None:
    types = {"a": "integer", "b": "integer", "c": "varchar"}
    assert rule_sql.condition_sql("(a = 1 OR b = 2) AND c IS NULL", types) == '("a" = 1 OR "b" = 2) AND "c" IS NULL'
    assert rule_sql.condition_sql("((a = 1)) AND (b = 2 AND c = 'x') OR c IN ('y')", types) == \
        '"a" = 1 AND "b" = 2 AND "c" = \'x\' OR "c" IN (\'y\')', "AND 만 묶은 괄호는 풀어 예전 모양 그대로"
    assert rule_sql.condition_sql("a = 1 AND (b = 2 OR (c = 'x' AND a > 0))", types) == \
        '"a" = 1 AND ("b" = 2 OR "c" = \'x\' AND "a" > 0)'
    for bad, why in (("(a = 1", "괄호의 짝"), ("a = 1)", "괄호의 짝"), ("()", "컬럼 이름으로 시작"),
                     ("(a = 1) b = 2", "AND 또는 OR")):
        with pytest.raises(rule_sql.ExpressionError, match=why):
            rule_sql.condition_sql(bad, types)

    flat = rule_direct.condition_tree("a = 1 AND b = 2 OR c IS NULL", types)
    assert flat == {"or": [{"and": [{"col": "a", "op": "=", "right": {"num": "1"}},
                                    {"col": "b", "op": "=", "right": {"num": "2"}}]},
                           {"and": [{"col": "c", "op": "IS NULL"}]}]}, "괄호가 없으면 예전 워커도 읽는 모양"
    tree = rule_direct.condition_tree("(a = 1 OR b = 2) AND c IS NULL", {"A": "integer", "b": "integer", "c": "varchar"})
    assert tree["or"][0]["and"][0]["or"][0]["and"][0]["col"] == "A", "컬럼 이름은 스키마에 적힌 대로"

    spec = rule_direct.probe(_spec("LOGICAL", None, "IF (a = 1 OR b = 2) AND c IS NOT NULL THEN a > 0 OR b > 0"), types)
    rows = [
        {"a": 1, "b": 0, "c": "x"},     # 전제 참, 결론 참
        {"a": 0, "b": 2, "c": "x"},     # 전제 참, 결론 참(b > 0)
        {"a": 1, "b": 0, "c": None},    # 전제 거짓
        {"a": 0, "b": 0, "c": "x"},     # 괄호 안이 거짓 → 전제 거짓 (괄호가 없으면 a = 1 OR (b = 2 AND …) 로 묶여 달라진다)
        {"a": None, "b": 2, "c": "y"},  # 전제 참(NULL OR 참), 결론 참(b > 0)
        {"a": 1, "b": -1, "c": "x"},    # 전제 참, 결론 참(a > 0)
    ]
    assert _values(spec, rows) == [4, 0]
    bad_rows = [{"a": 1, "b": None, "c": "x"}, {"a": -5, "b": 2, "c": "x"}]
    spec2 = rule_direct.probe(_spec("LOGICAL", None, "IF (a = 1 OR b = 2) AND c = 'x' THEN a > 0 AND b > 0"), types)
    assert _values(spec2, bad_rows) == [2, 1], "결론이 NULL(모름)이면 오류로 세지 않는다"


# ---------------------------------------------------------------------------
# 계산식 — 함수
# ---------------------------------------------------------------------------

def test_formula_functions_sql_and_errors() -> None:
    types = {"total": "decimal(12,2)", "supply": "decimal(12,2)", "vat": "decimal(12,2)", "qty": "integer"}
    assert rule_sql.parse_formula("ROUND(supply * 0.1)", types) == ('round( "supply" * 0.1 )', 0.0)
    assert rule_sql.parse_formula("trunc(supply * 0.1, -1) + abs(qty) ~ 1", types) == (
        'truncate( "supply" * 0.1 , - 1 ) + abs( "qty" )', 1.0)
    assert rule_sql.parse_formula("supply + ROUND((vat + 1) / 2, 2) * CEIL(qty) - FLOOR(qty)", types)[0] == \
        '"supply" + round( ( "vat" + 1 ) / 2 , 2 ) * ceiling( "qty" ) - floor( "qty" )'
    # 함수가 없던 식은 예전과 같은 SQL
    assert rule_sql.parse_formula("(supply + vat) * -1.5 / qty", types)[0] == '( "supply" + "vat" ) * - 1.5 / "qty"'
    for bad, why in (("ROUND(supply, 1.5)", "자릿수"), ("ROUND(supply, qty)", "자릿수"), ("FOO(supply)", "쓸 수 없는 함수"),
                     ("ABS(supply, 2)", "쉼표"), ("ROUND(supply", "끝나지 않았습니다"), ("supply , 1", "쉼표"),
                     ("ROUND(supply, 1, 2)", "쉼표"), ("ROUND()", "컬럼 이름이나 숫자")):
        with pytest.raises(rule_sql.ExpressionError, match=why):
            rule_sql.parse_formula(bad, types)
    c = rule_sql.compile_rule(_spec("FORMULA", "vat", "ROUND(supply * 0.1)"), T, types)
    assert c.exprs[1] == 'count_if("vat" <> try(round( "supply" * 0.1 )))'


def test_formula_functions_on_worker() -> None:
    types = {"supply": "decimal(12,2)", "vat": "decimal(12,2)", "qty": "integer", "rate": "double"}
    tree, _ = rule_direct.formula_tree("ROUND(supply * 0.1) + TRUNC(qty, -1)", types)
    assert tree == {"op": "+", "l": {"fn": "round", "args": [{"op": "*", "l": {"col": "supply"}, "r": {"num": "0.1"}}]},
                    "r": {"fn": "trunc", "args": [{"col": "qty"}, {"neg": {"num": "1"}}]}}
    f = direct._function
    assert f("round", [Decimal("100.5")]) == Decimal("101") and f("round", [Decimal("-100.5")]) == Decimal("-101")
    assert f("trunc", [Decimal("100.59"), 1]) == Decimal("100.5") and f("trunc", [Decimal("-1.9")]) == Decimal("-1")
    assert f("round", [15, -1]) == 20 and f("round", [14, 1]) == 14 and f("trunc", [19, -1]) == 10
    assert f("floor", [Decimal("-1.5")]) == Decimal("-2") and f("ceil", [1.2]) == 2.0 and f("abs", [-3]) == 3
    assert f("round", [2.675, 2]) == 2.68 and f("round", [None]) is None
    with pytest.raises(direct.ProbeError):
        f("round", ["x"])
    with pytest.raises(direct.ProbeError, match="모르는"):
        f("sqrt", [4])

    spec = rule_direct.probe(_spec("FORMULA", "vat", "ROUND(supply * 0.1)"), types)
    rows = [{"supply": Decimal("1005.00"), "vat": Decimal("101.00")},   # 100.5 → 101
            {"supply": Decimal("1004.00"), "vat": Decimal("100.00")},   # 100.4 → 100
            {"supply": Decimal("1004.00"), "vat": Decimal("100.40")},   # 다름
            {"supply": None, "vat": Decimal("1")}]
    assert _values(spec, rows) == [3, 1]


# ---------------------------------------------------------------------------
# 기관 공통 기본값
# ---------------------------------------------------------------------------

def test_with_defaults_fills_only_blank_values() -> None:
    w = rule_sql.with_defaults
    assert json.loads(w("ACCEPTED_VALUES", None, "YN", ["1", "0"], "YYYYMMDD")) == ["1", "0"]
    assert w("ACCEPTED_VALUES", None, "CODE", ["1", "0"], "YYYYMMDD") is None, "코드 컬럼은 채우지 않는다"
    assert w("ACCEPTED_VALUES", '["Y"]', "YN", ["1", "0"], "YYYYMMDD") == '["Y"]'
    assert w("DATE_FORMAT", " ", None, [], "YYYY-MM-DD") == "YYYY-MM-DD"
    assert w("DATE_FORMAT", "YYYYMM", None, [], "YYYY-MM-DD") == "YYYYMM"
    assert w("DATE_RANGE", "~ TODAY", None, [], "YYYY-MM-DD") == "~ TODAY YYYY-MM-DD"
    assert w("DATE_RANGE", "~ TODAY YYMMDD", None, [], "YYYY-MM-DD") == "~ TODAY YYMMDD"
    assert w("DATE_RANGE", "nope", None, [], "YYYY-MM-DD") == "nope", "틀린 기대값은 진단이 규칙 오류로"
    assert service.parse_rule_defaults({}) == service.RuleDefaults(["Y", "N"], "YYYYMMDD")
    assert service.parse_rule_defaults({"quality_default_yn_values": '["1","0"]',
                                        "quality_default_date_format": "QQ"}) == service.RuleDefaults(["1", "0"], "YYYYMMDD")
    assert service.parse_retention_days("0") == 0 and service.parse_retention_days("x") == 365
    assert service.parse_retention_days(None) == 365


def _configure(sm, values: dict[str, str]) -> None:
    async def go(s):
        for k, v in values.items():
            s.add(CatalogConfiguration(category="quality", config_key=k, config_value=v))
    _run(sm, go)


def test_run_fills_org_defaults_and_today(tmp_path, monkeypatch) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, (yn, fmt, rng, code) = asyncio.run(_seed(sm, [
        {"check_type": "ACCEPTED_VALUES", "column": "use_yn"},           # 여부 — 기관 공통 여부 값
        {"check_type": "DATE_FORMAT", "column": "reg_ymd"},              # 기관 표준 날짜 형식
        {"check_type": "DATE_RANGE", "column": "bgn_ymd", "expected": "1900-01-01 ~ TODAY"},
        {"check_type": "ACCEPTED_VALUES", "column": "cust_id"},          # 여부가 아님 — 채우지 않아 규칙 오류
    ]))
    _configure(sm, {"quality_default_yn_values": '["1","0"]', "quality_default_date_format": "YYYY-MM-DD",
                    "quality_source_timezone": "UTC"})
    fake = _FakeTrino(lambda _sql: [10, 10, 0, 10, 0, 10, 0])
    run_id = _start(sm, monkeypatch, fake, ds_id)
    sql = fake.calls[0]["sql"]
    assert "IN ('1', '0')" in sql and "'%Y-%m-%d'" in sql and "'^\\d{4}\\-\\d{2}\\-\\d{2}$'" in sql
    today = datetime.now(timezone.utc).date().isoformat()
    assert f"DATE '{today}'" in sql

    async def snap(s):
        run = await s.get(QualityRun, run_id)
        return json.loads(run.plan_json) if getattr(run, "plan_json", None) else None
    stored = _run(sm, snap)
    if stored is not None:  # 계획의 바탕을 남기는 컬럼 — 같은 바탕은 언제나 같은 SQL
        assert stored.get("today") == today
        items = {i["id"]: i for i in stored["rules"]}
        assert json.loads(items[yn]["expected_value"]) == ["1", "0"] and items[fmt]["expected_value"] == "YYYY-MM-DD"
        assert items[rng]["expected_value"] == "1900-01-01 ~ TODAY YYYY-MM-DD" and items[code]["expected_value"] is None


def test_snapshot_compiles_same_today_later() -> None:
    snapshot = {"engine": "TRINO", "table": ["pg_sales", "public", "orders"], "types": {"d": "date"},
                "today": "2020-01-01", "rules": [{"id": 1, "check_type": "DATE_RANGE", "column_name": "d",
                                                  "expected_value": "~ TODAY", "threshold": 100}]}
    plan = execution.compile_snapshot(snapshot)
    assert "DATE '2020-01-01'" in plan.scan[0].exprs[1], "진단을 요청한 날 — 나중에 다시 계획해도 같다"
    direct_plan = execution.compile_snapshot({**snapshot, "engine": "DIRECT", "source_type": "postgresql"})
    assert direct_plan.probes[1]["upper"] == "2020-01-01"


def test_settings_api_saves_defaults_and_retention(tmp_path) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    from app.audit.models import AdminAuditLog

    async def init(s):
        await s.run_sync(lambda ss: AdminAuditLog.__table__.create(ss.connection(), checkfirst=True))
    _run(sm, init)
    client = TestClient(_app(sm))
    base = "/api/v1/quality/settings"
    r = client.put(base, json={"default_yn_values": [" 1", "0", "1", ""], "default_date_format": "yyyy-mm-dd",
                               "job_run_retention_days": 30})
    assert r.status_code == 200, r.text
    assert r.json() == {"source_timezone": "Asia/Seoul", "default_yn_values": ["1", "0"],
                        "default_date_format": "YYYY-MM-DD", "job_run_retention_days": 30}
    assert client.put(base, json={"source_timezone": "UTC"}).json()["default_yn_values"] == ["1", "0"], "보낸 항목만"
    assert client.put(base, json={"default_yn_values": [" "]}).status_code == 422
    assert client.put(base, json={"default_date_format": "QQ"}).status_code == 422
    assert client.put(base, json={"job_run_retention_days": -1}).status_code == 422
    assert _run(sm, service.get_rule_defaults) == service.RuleDefaults(["1", "0"], "YYYY-MM-DD")


# ---------------------------------------------------------------------------
# 규칙 추천 — 이름 끝 단어, 도메인
# ---------------------------------------------------------------------------

def _profile(sm, ds_id: int, columns: list[dict]) -> None:
    async def go(s):
        s.add(DataProfile(dataset_id=ds_id, row_count=100, profile_json=json.dumps(columns)))
    _run(sm, go)


def _col(name: str, typ: str, **kw) -> dict:
    return {"column_name": name, "column_type": typ, "total_count": 100, "null_count": 1, "null_percent": 1.0, **kw}


def test_guess_date_format() -> None:
    assert service.guess_date_format(["20240105", "20231231"]) == "YYYYMMDD"
    assert service.guess_date_format(["2024-01-05", " 2023-12-31 "]) == "YYYY-MM-DD"
    assert service.guess_date_format(["202401"]) == "YYYYMM"
    assert service.guess_date_format(["05-Jan-2024"]) == "DD-MON-YYYY"
    assert service.guess_date_format(["20241305"]) is None and service.guess_date_format([]) is None


def test_recommendations_by_column_name(tmp_path) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, [{"check_type": "NOT_NULL", "column": "stts_cd"}]))
    _profile(sm, ds_id, [
        _col("reg_ymd", "varchar(8)", min_value="20200101", max_value="20240105", unique_count=50, unique_percent=50),
        _col("open_dt", "varchar(10)", min_value="2020-01-01", max_value="2024-01-05"),
        _col("rsv_ymd", "varchar(8)", min_value="20200101", max_value="29991231"),   # 미래 날짜가 있다 — 범위 추천 없음
        _col("bgng_ymd", "varchar(8)", max_value="20240101"), _col("end_ymd", "varchar(8)", max_value="20240131"),
        _col("paid_at", "timestamp(3)", max_value="2024-01-01 00:00:00.000"),
        _col("use_yn", "char(1)", unique_count=2, top_values=[{"value": "Y", "count": 90}, {"value": "N", "count": 9}]),
        _col("del_yn", "char(1)", unique_count=2, top_values=[{"value": "1", "count": 90}, {"value": "0", "count": 9}]),
        _col("sale_amt", "varchar(20)", max_value="900"),
        _col("dc_rt", "decimal(5,2)", min_value="0", max_value="50", mean_value=12.0),
        _col("stts_cd", "varchar(4)"), _col("cust_nm", "varchar(50)"),
    ])
    recs = _run(sm, lambda s: service.recommend_rules(s, ds_id))
    by = {(r["check_type"], r["column_name"]): r for r in recs}
    assert by[("DATE_FORMAT", "reg_ymd")]["expected_value"] is None, "기관 표준 형식(YYYYMMDD)과 같으면 비워 따른다"
    assert by[("DATE_FORMAT", "open_dt")]["expected_value"] == "YYYY-MM-DD", "값으로 형식을 추정"
    assert by[("DATE_RANGE", "reg_ymd")]["expected_value"] == "1900-01-01 ~ TODAY"
    assert by[("DATE_RANGE", "open_dt")]["expected_value"] == "1900-01-01 ~ TODAY YYYY-MM-DD"
    assert ("DATE_RANGE", "rsv_ymd") not in by and ("DATE_FORMAT", "paid_at") not in by
    assert by[("DATE_RANGE", "paid_at")]["indicator"] == "DATE"
    cmp_ = by[("COLUMN_COMPARE", "bgng_ymd")]
    assert (cmp_["expected_value"], cmp_["domain"], cmp_["indicator"]) == ("<= end_ymd", "TIME_ORDER", "TIME_ORDER")
    yn = by[("ACCEPTED_VALUES", "use_yn")]
    assert (yn["expected_value"], yn["domain"], yn["indicator_name"]) == (None, "YN", "여부")
    assert json.loads(by[("ACCEPTED_VALUES", "del_yn")]["expected_value"]) == ["1", "0"], "기관 값 밖이면 지금 값 목록"
    assert by[("NUMERIC", "sale_amt")]["domain"] == "AMOUNT"
    assert by[("MAX_VALUE", "dc_rt")]["expected_value"] == "100" and by[("MIN_VALUE", "dc_rt")]["indicator"] == "RATE"
    assert ("WHITESPACE", "stts_cd") in by and ("BROKEN_TEXT", "cust_nm") in by
    assert ("NOT_NULL", "stts_cd") not in by, "이미 있는 규칙은 빼고"
    # 추천 그대로 만들 수 있다 — 저장 검증을 통과한다
    from app.quality.schemas import QualityRuleCreate
    for r in recs:
        QualityRuleCreate(dataset_id=ds_id, **{k: r[k] for k in (
            "rule_name", "check_type", "column_name", "expected_value", "threshold", "severity", "domain")})


# ---------------------------------------------------------------------------
# 배치 이력 — 상태 · 기간 필터, 보존 기간
# ---------------------------------------------------------------------------

def _job_runs(sm, ds_id: int) -> list[int]:
    now = datetime.now(timezone.utc)

    async def go(s):
        job = QualityJob(name="야간", schedule_type="NONE", targets_json="[]", enabled=True)
        s.add(job)
        await s.flush()
        ids = []
        for days, status in ((400, "SUCCEEDED"), (40, "FAILED"), (10, "PARTIAL"), (1, "SUCCEEDED"), (500, "RUNNING")):
            jr = QualityJobRun(job_id=job.id, trigger_type="MANUAL", status=status, started_at=now - timedelta(days=days))
            s.add(jr)
            await s.flush()
            ids.append(jr.id)
        s.add(QualityRun(dataset_id=ds_id, job_run_id=ids[0], status="SUCCEEDED", requested_by="x"))
        # 실행 중인 작업 실행 — 아직 대기 중인 데이터셋 실행이 있어 마감되지 않는다
        s.add(QualityRun(dataset_id=ds_id, job_run_id=ids[4], status="QUEUED", requested_by="x"))
        return ids
    return _run(sm, go)


def test_job_run_filters_and_retention(tmp_path) -> None:
    sm = _make_sessionmaker(str(tmp_path / "q.db"))
    ds_id, _ = asyncio.run(_seed(sm, []))
    old, failed, partial, recent, running = _job_runs(sm, ds_id)
    client = TestClient(_app(sm))
    url = "/api/v1/quality/job-runs"

    def ids(**params) -> list[int]:
        r = client.get(url, params=params)
        assert r.status_code == 200, r.text
        return [x["id"] for x in r.json()]

    assert ids() == [running, recent, partial, failed, old]
    assert ids(status=["FAILED", "partial"]) == [partial, failed]
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    assert ids(started_from=since) == [recent, partial]
    assert ids(started_to=since, status="SUCCEEDED") == [old]
    assert client.get(url, params={"status": "NOPE"}).status_code == 422

    assert _run(sm, lambda s: jobs.purge_job_runs(s, 0)) == 0, "0 이면 지우지 않는다"
    assert _run(sm, lambda s: jobs.purge_job_runs(s, 30)) == 2, "30일 지난 끝난 실행만 — 실행 중은 남긴다"
    assert ids() == [running, recent, partial]

    async def links(s):
        return (await s.execute(select(QualityRun.job_run_id).order_by(QualityRun.id))).scalars().all()
    assert _run(sm, links) == [None, running], "데이터셋 실행과 결과는 남고 연결만 끊긴다"

    _configure(sm, {"quality_job_run_retention_days": "5"})
    assert asyncio.run(jobs.purge_expired(sm)) == 1
    assert ids() == [running, recent]


# ---------------------------------------------------------------------------
# PDF — 추이 차트, 대체 글꼴
# ---------------------------------------------------------------------------

def test_pdf_trend_chart_up_to_this_run(monkeypatch) -> None:
    from app.quality.schemas import QualityJobTrend, QualityJobTrendPoint
    from tests.test_quality_low_fixes import _report

    report = _report()   # 작업 실행 #7
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    points = [QualityJobTrendPoint(job_run_id=i, started_at=start + timedelta(days=i), status="SUCCEEDED",
                                   error_rate=float(i) if i != 3 else None) for i in range(1, 10)]
    trend = QualityJobTrend(job_id=1, job_name="야간 진단", points=points)
    assert [pt.job_run_id for pt in report_pdf.trend_until(trend, 7)] == [1, 2, 4, 5, 6, 7], "이 실행까지, 오류율 있는 것만"
    assert report_pdf.trend_until(trend, 7, limit=2)[0].job_run_id == 6 and report_pdf.trend_until(None, 7) == []

    drawn: list[list[int]] = []
    original = report_pdf._trend_chart

    def record(pts, current, width, tzi):
        drawn.append([pt.job_run_id for pt in pts])
        return original(pts, current, width, tzi)

    monkeypatch.setattr(report_pdf, "_trend_chart", record)
    assert report_pdf.report_pdf(report, None, trend).startswith(b"%PDF-")
    assert drawn == [[1, 2, 4, 5, 6, 7]]
    one = QualityJobTrend(job_id=1, job_name="x", points=points[:1])
    report_pdf.report_pdf(report, None, one)
    assert len(drawn) == 1, "한 회차뿐이면 차트를 싣지 않는다"


def test_pdf_fallback_font_wraps_only_missing_glyphs(monkeypatch) -> None:
    report_pdf._register_fonts()
    monkeypatch.setattr(report_pdf, "_fallback_state", {})
    monkeypatch.setattr(report_pdf, "FALLBACK_FONTS", ("/nonexistent/font.ttf",))
    assert report_pdf.fallback_font() is None
    assert report_pdf._markup("漢 <a>") == "漢 &lt;a&gt;", "대체 글꼴이 없으면 그대로(빈 네모)"

    found = next((p for p in ("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
                              "/usr/share/fonts/truetype/droid/DroidSansFallback.ttf") if Path(p).is_file()), None)
    if found is None:
        pytest.skip("이 서버에 대체 글꼴(Droid Sans Fallback)이 없다")
    monkeypatch.setattr(report_pdf, "_fallback_state", {})
    monkeypatch.setattr(report_pdf, "FALLBACK_FONTS", ("/nonexistent/font.ttf", found))
    name = report_pdf.fallback_font()
    assert name == "ArgusFallback1"
    assert report_pdf._markup("서울 漢字 & 시") == f'서울 <font name="{name}">漢字</font> &amp; 시'
    from tests.test_quality_low_fixes import _report
    report = _report()
    report = report.model_copy(update={"job_run": report.job_run.model_copy(update={"job_name": "漢字 작업"})})
    assert report_pdf.report_pdf(report).startswith(b"%PDF-")


def test_pyproject_ships_pdf_fonts() -> None:
    import tomllib

    root = Path(__file__).resolve().parents[1]
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert "fonts/*.ttf" in data["tool"]["setuptools"]["package-data"]["app.quality"]
    # 릴리스 묶음은 backend/app 을 통째로 복사하고(글꼴 포함) requirements.txt 의 wheel 을 모은다
    assert any(line.strip().startswith("reportlab") for line in (root / "requirements.txt").read_text().splitlines())
    build = (root.parent / "release" / "scripts" / "build-in-container.sh").read_text(encoding="utf-8")
    assert '"$SRC/backend/app/" "$st/opt/app/"' in build and "backend/requirements.txt" in build
    assert sorted(p.name for p in (root / "app" / "quality" / "fonts").glob("*.ttf")) == [
        "NotoSansKR-Bold.ttf", "NotoSansKR-Regular.ttf"]
