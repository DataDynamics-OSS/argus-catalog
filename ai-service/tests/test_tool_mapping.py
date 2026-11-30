# SPDX-License-Identifier: Apache-2.0
"""어시스턴트 도구의 응답 매핑 (TODO-042) — 카탈로그 백엔드 응답 견본을 도구가 어떻게 추리는지.

견본은 ``tests/fixtures/backend_responses.json`` 이다. 백엔드 쪽 ``backend/tests/test_ai_service_tool_contract.py`` 가
같은 견본을 실제 응답 모델 · 라우터와 대조하므로, 백엔드 응답이 바뀌면 그쪽이, 도구 매핑이 바뀌면 이쪽이 깨진다.

실행:
    cd ai-service
    PYTHONPATH=$(pwd) python -m pytest -q tests/test_tool_mapping.py
"""

from __future__ import annotations

import io
import json
import re
import urllib.error
from pathlib import Path

import pytest

from argus_catalog_ai import tools
from argus_catalog_ai.tools import ToolContext, run_tool

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "backend_responses.json").read_text(encoding="utf-8"))


class FakeContext(ToolContext):
    """경로를 견본 키('GET /경로', 숫자 id → {id})로 바꿔 견본을 돌려준다. 호출한 경로를 기록한다."""

    def __init__(self, overrides: dict | None = None):
        super().__init__("http://catalog.test", "tok")
        self.calls: list[str] = []
        self.payloads: list[dict] = []
        self.overrides = overrides or {}

    def get(self, path: str):
        self.calls.append(path)
        key = "GET " + re.sub(r"/\d+(?=/|$)", "/{id}", path.split("?", 1)[0])
        if key in self.overrides:
            v = self.overrides[key]
            if isinstance(v, Exception):
                raise v
            return v
        return json.loads(json.dumps(FIXTURES[key]))  # 깊은 복사

    def post(self, path: str, payload: dict):
        self.calls.append("POST " + path)
        self.payloads.append(payload)
        key = "POST " + path
        v = self.overrides.get(key, FIXTURES.get(key))
        if isinstance(v, Exception):
            raise v
        return json.loads(json.dumps(v))


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://catalog.test", code, "x", {}, io.BytesIO(b""))


def test_every_tool_has_fixture_coverage():
    """도구가 부르는 백엔드 경로마다 견본이 있다 — 새 도구를 더하면 견본도 더한다."""
    called: set[str] = set()
    special = {"search_datasets": {"query": "주문"}, "get_glossary_term": {"term_name": "매출"},
               "validate_sql": {"sql": "SELECT 1 FROM sales.orders"}}
    for name in tools.TOOLS:
        ctx = FakeContext()
        result = run_tool(ctx, name, special.get(name, {"dataset_id": 11}))
        assert "error" not in result, (name, result)
        called |= {c if c.startswith("POST ") else "GET " + re.sub(r"/\d+(?=/|$)", "/{id}", c.split("?", 1)[0])
                   for c in ctx.calls}
    # get_standard_compliance 는 기본 사전이 있으면 사전 목록을, get_glossary_term 은 검색이 실패할 때만 전체 목록을
    # 부른다 — 그 경로는 따로 확인
    assert called | {"GET /standards/dictionaries", "GET /catalog/glossary"} == \
        {k for k in FIXTURES if not k.startswith("_")}


def test_search_datasets_unwraps_hits_and_trims():
    ctx = FakeContext()
    out = tools.search_datasets(ctx, "주문 내역", limit=1)
    assert ctx.calls == ["/catalog/search/unified?q=%EC%A3%BC%EB%AC%B8%20%EB%82%B4%EC%97%AD&limit=1"]
    # 요약이 있으면 요약, 없으면 설명 — limit 만큼
    assert out["datasets"] == [{"id": 11, "name": "sales.orders", "urn": "mysql-1.sales.orders.PROD",
                                "description": "주문 한 건이 한 행"}]
    assert out["glossary_terms"] == [{"name": "주문", "description": "고객이 상품을 사겠다고 확정한 요청"}]
    out = tools.search_datasets(FakeContext(), "주문")
    assert out["datasets"][1]["description"] == "고객 마스터"


def test_search_datasets_accepts_unwrapped_hits():
    hit = FIXTURES["GET /catalog/search/unified"]["datasets"][0]["dataset"]
    ctx = FakeContext({"GET /catalog/search/unified": {"datasets": [hit], "glossary_terms": None}})
    out = tools.search_datasets(ctx, "x")
    assert out["datasets"][0]["id"] == 11 and out["glossary_terms"] == []


def test_dataset_detail_columns():
    out = tools.get_dataset_detail(FakeContext(), 11)
    assert out["tags"] == ["매출"] and out["row_count"] == 1200 and out["quality_status"] == "WARN"
    assert out["columns"] == [
        {"name": "order_id", "type": "bigint", "nullable": False, "pk": True, "pii": None, "description": "주문 번호"},
        {"name": "buyer_phone", "type": "varchar(20)", "nullable": True, "pk": False, "pii": "PHONE", "description": ""},
    ]


def test_dataset_detail_truncates_long_text():
    d = json.loads(json.dumps(FIXTURES["GET /catalog/datasets/{id}"]))
    d["description"] = "가" * 1000
    d["schema_fields"][0]["description"] = "나" * 200
    d["schema_fields"][0]["native_type"] = None  # 네이티브 타입이 없으면 공통 타입
    out = tools.get_dataset_detail(FakeContext({"GET /catalog/datasets/{id}": d}), 11)
    assert len(out["description"]) == 600 and len(out["columns"][0]["description"]) == 80
    assert out["columns"][0]["type"] == "NUMBER"


def test_erd_relations_use_table_names():
    out = tools.get_erd(FakeContext(), 11)
    assert out["tables"] == [{"dataset_id": 11, "name": "orders"}, {"dataset_id": 12, "name": "customers"}]
    assert out["relations"] == [{"from_table": "orders", "from_columns": ["customer_id"], "to_table": "customers",
                                 "to_columns": ["id"], "cardinality": "N:1"}]


def test_quality_failed_rules_only_with_two_samples():
    out = tools.get_quality(FakeContext(), 11)
    assert (out["score"], out["passed"], out["total"]) == (66.7, 2, 3)
    assert out["failed_rules"] == [{"rule": "전화번호 형식", "type": "REGEX", "column": "buyer_phone",
                                    "severity": "WARNING", "detail": "3건 불일치",
                                    "samples": [{"buyer_phone": "010-12"}, {"buyer_phone": "x"}]}]


def test_quality_without_score():
    """점수가 아직 없으면(404) 점수 칸만 비우고 결과는 그대로."""
    out = tools.get_quality(FakeContext({"GET /quality/datasets/{id}/score": _http_error(404)}), 11)
    assert out["score"] is None and out["total"] is None and len(out["failed_rules"]) == 1


def test_lineage_directions_and_warnings():
    out = tools.get_lineage(FakeContext(), 11)
    assert out["dataset"] == {"id": 11, "name": "sales.orders"}
    assert (out["depth"], out["direction"]) == (1, "both")
    assert out["upstream"] == [{"id": 10, "name": "raw.orders", "relation": "ETL", "hop": 1, "via": 11}]
    # 쿼리 집계 엣지에는 relationType 이 없다 — 빈 문자열
    assert out["downstream"] == [{"id": 13, "name": "mart.daily_sales", "relation": "", "hop": 1, "via": 11}]
    assert out["quality_warnings"] == [{"name": "sales.orders", "status": "WARN"},
                                       {"name": "raw.orders", "status": "BAD"}]
    assert "truncated" not in out


def _chain_ctx(chain: dict[int, list[int]]):
    """리니지 그래프(데이터셋 → 하류 목록)로 한 단계 리니지 응답을 만드는 컨텍스트."""
    class Ctx:
        def __init__(self):
            self.calls: list[str] = []

        def get(self, path):
            self.calls.append(path)
            me = int(path.split("/")[3])
            ups = [s for s, ds in chain.items() if me in ds]
            downs = chain.get(me, [])
            ids = {me, *ups, *downs}
            return {"nodes": [{"id": i, "name": f"t{i}", "qualityStatus": "BAD" if i == 4 else "OK"} for i in ids],
                    "edges": [{"source": s, "target": me, "relationType": "ETL"} for s in ups]
                    + [{"source": me, "target": t} for t in downs]}
    return Ctx()


def test_lineage_depth_and_direction():
    """여러 단계 · 한 방향 (TODO-039) — 단계마다 이웃의 리니지를 다시 읽고, hop · via 로 경로를 알려 준다."""
    chain = {1: [2], 2: [3], 3: [4], 4: [5]}  # 1 → 2 → 3 → 4 → 5
    ctx = _chain_ctx(chain)
    out = tools.get_lineage(ctx, 3, depth=2, direction="downstream")
    assert out["upstream"] == []
    assert out["downstream"] == [{"id": 4, "name": "t4", "relation": "", "hop": 1, "via": 3},
                                 {"id": 5, "name": "t5", "relation": "", "hop": 2, "via": 4}]
    assert out["quality_warnings"] == [{"name": "t4", "status": "BAD"}]
    assert ctx.calls == ["/catalog/datasets/3/lineage?depth=1", "/catalog/datasets/4/lineage?depth=1"]
    up = tools.get_lineage(_chain_ctx(chain), 3, depth=9, direction="upstream")  # 상한 3
    assert up["depth"] == 3 and [(d["id"], d["hop"]) for d in up["upstream"]] == [(2, 1), (1, 2)]
    assert "direction" in tools.get_lineage(_chain_ctx(chain), 3, direction="sideways")["error"]


def test_lineage_caps_calls():
    """넓게 퍼진 리니지는 호출 상한에서 멈추고 truncated 로 알린다."""
    fan = {0: list(range(1, 40))} | {i: [100 + i] for i in range(1, 40)}
    ctx = _chain_ctx(fan)
    out = tools.get_lineage(ctx, 0, depth=3, direction="downstream")
    assert out["truncated"] is True
    assert len(ctx.calls) == tools.LINEAGE_MAX_CALLS
    assert len(out["downstream"]) <= tools.LINEAGE_MAX_NODES


def test_glossary_term_uses_search_api():
    """용어 조회는 통합 검색 API 로 — 분류는 빼고, 이름이 같은 것 → 이름에 들어간 것 순 (TODO-039)."""
    hits = [
        {"entity_type": "glossary_term", "id": 9, "name": "매출 원가", "description": "x", "extra": {"term_type": "TERM"},
         "score": 0.9, "match_type": "semantic"},
        {"entity_type": "glossary_term", "id": 1, "name": "매출", "description": None, "extra": {"term_type": "CATEGORY"},
         "score": 0.8, "match_type": "keyword"},
        {"entity_type": "glossary_term", "id": 5, "name": "판매액", "description": "판매 금액", "extra": {"term_type": "TERM"},
         "score": 0.7, "match_type": "semantic"},
        {"entity_type": "glossary_term", "id": 2, "name": "매출", "description": "판매 금액 합계", "extra": {},
         "score": 0.6, "match_type": "keyword"},
    ]
    ctx = FakeContext({"GET /catalog/search/unified": {"datasets": [], "glossary_terms": hits}})
    out = tools.get_glossary_term(ctx, "매출")
    assert ctx.calls == ["/catalog/search/unified?q=%EB%A7%A4%EC%B6%9C&limit=1&entity_limit=10"]
    assert [t["id"] for t in out["terms"]] == [2, 9, 5]
    assert out["terms"][0] == {"id": 2, "name": "매출", "description": "판매 금액 합계"}
    miss = tools.get_glossary_term(FakeContext({"GET /catalog/search/unified": {"glossary_terms": []}}), "재고")
    assert miss["terms"] == [] and "재고" in miss["note"]


def test_glossary_term_falls_back_to_list_when_search_fails():
    ctx = FakeContext({"GET /catalog/search/unified": _http_error(500)})
    out = tools.get_glossary_term(ctx, "매출")
    # CATEGORY(매출) 는 빼고 TERM 만, 이름 부분 일치
    assert [t["name"] for t in out["terms"]] == ["순매출", "총매출"]
    # 용어 id — 어시스턴트 카드가 용어집 화면으로 잇는다(TODO-080)
    assert [t["id"] for t in out["terms"]] == [2, 3]
    assert out["terms"][1]["description"] == "판매 금액 합계"
    assert ctx.calls[-1] == "/catalog/glossary"
    # 권한 거부는 목록으로 우회하지 않는다
    with pytest.raises(urllib.error.HTTPError):
        tools.get_glossary_term(FakeContext({"GET /catalog/search/unified": _http_error(403)}), "매출")


def test_dataset_owners():
    out = tools.get_dataset_owners(FakeContext(), 11)
    assert out == {"id": 11, "name": "sales.orders",
                   "owners": [{"name": "kim", "type": "TECHNICAL_OWNER"}, {"name": "영업팀", "type": "BUSINESS_OWNER"}],
                   "steward": "lee", "contact_email": "sales-data@example.com", "created_by": "admin"}
    d = json.loads(json.dumps(FIXTURES["GET /catalog/datasets/{id}"]))
    d["owners"], d["steward"] = [], None
    none = tools.get_dataset_owners(FakeContext({"GET /catalog/datasets/{id}": d}), 11)
    assert none["owners"] == [] and "created_by" in none["note"]


def test_change_requests_open_only_recent_first():
    ctx = FakeContext()
    out = tools.get_change_requests(ctx, 11)
    assert ctx.calls == ["/changes?dataset_id=11"]
    assert out["open_count"] == 2
    assert [c["code"] for c in out["change_requests"]] == ["CR-2026-0008", "CR-2026-0007"]  # APPLIED 는 닫힌 것
    assert out["change_requests"][1] == {
        "id": 7, "code": "CR-2026-0007", "title": "주문 테이블 메모 컬럼 추가", "status": "APPROVING",
        "change_type": "ADDITIVE", "priority": "NORMAL", "dataset_id": 11, "dataset_name": "sales.orders",
        "requested_by": "kim", "created_at": "2026-11-20T01:00:00Z", "scheduled_at": None}
    all_ctx = FakeContext({"GET /changes": []})
    empty = tools.get_change_requests(all_ctx, limit=1)
    assert all_ctx.calls == ["/changes"] and empty["change_requests"] == [] and empty["note"]
    assert len(tools.get_change_requests(FakeContext(), 11, limit=1)["change_requests"]) == 1


def test_recent_alerts():
    ctx = FakeContext()
    out = tools.get_recent_alerts(ctx, 11, status="open", limit=5)
    assert ctx.calls == ["/alerts?page=1&page_size=5&dataset_id=11&status=OPEN"]
    assert out["total"] == 4
    assert out["alerts"] == [{"id": 31, "type": "SCHEMA_CHANGE", "severity": "WARNING", "status": "OPEN",
                              "summary": "컬럼 memo 추가", "dataset_id": 11, "dataset_name": "sales.orders",
                              "affected_dataset_name": "mart.daily_sales", "rule_name": "주문 스키마 감시",
                              "created_at": "2026-11-21T02:00:00Z"}]
    assert "status" in tools.get_recent_alerts(FakeContext(), status="weird")["error"]
    empty = tools.get_recent_alerts(FakeContext({"GET /alerts": {"items": [], "total": 0}}))
    assert empty["alerts"] == [] and empty["note"]


def test_validate_sql_reports_missing_catalog_names():
    """조회 전용이어도 카탈로그에 없는 테이블 · 컬럼이 있으면 거부하고 이름을 알려 준다 (TODO-038)."""
    ctx = FakeContext()
    out = tools.validate_sql(ctx, "SELECT memo FROM sales.orders JOIN sales.ghost ON 1 = 1")
    assert ctx.calls == ["POST /ai/sql/references"]
    assert ctx.payloads == [{"sql": "SELECT memo FROM sales.orders JOIN sales.ghost ON 1 = 1"}]
    assert out["valid"] is False and out["catalog_checked"] is True and out["columns_checked"] is True
    assert out["missing_tables"] == ["sales.ghost"]
    assert out["missing_columns"] == [{"table": "sales.orders", "column": "memo"}]
    assert "sales.ghost" in out["reason"] and "sales.orders.memo" in out["reason"]
    assert out["tables"] == [{"name": "sales.orders", "dataset_id": 11}]


def test_validate_sql_passes_when_all_names_exist():
    ok = {"parser": "basic", "columns_checked": False, "missing_tables": [], "missing_columns": [],
          "tables": [{"name": "sales.orders", "found": True, "datasets": [{"id": 11, "name": "sales.orders"}]}],
          "note": "SQL 파서(sqlglot)가 설치되지 않아 테이블만 확인했습니다."}
    out = tools.validate_sql(FakeContext({"POST /ai/sql/references": ok}), "SELECT * FROM sales.orders")
    assert out == {"valid": True, "reason": "통과", "catalog_checked": True, "columns_checked": False,
                   "tables": [{"name": "sales.orders", "dataset_id": 11}], "note": ok["note"]}


def test_validate_sql_without_catalog_check():
    """안전 검사에서 걸리면 백엔드를 부르지 않고, 백엔드가 대조 API 를 모르면(옛 버전) 안전 검사 결과만."""
    ctx = FakeContext()
    assert tools.validate_sql(ctx, "DELETE FROM t")["valid"] is False and ctx.calls == []
    old = tools.validate_sql(FakeContext({"POST /ai/sql/references": _http_error(404)}), "SELECT 1")
    assert old["valid"] is True and old["catalog_checked"] is False and "404" in old["note"]


def test_standard_compliance_lists_non_matched_columns():
    ctx = FakeContext()
    out = tools.get_standard_compliance(ctx, 11)
    assert ctx.calls == ["/standards/datasets/11/dictionary", "/standards/mappings/dataset?dictionary_id=4&dataset_id=11"]
    assert out["dictionary_id"] == 4 and out["compliance_rate"] == 33.3
    assert (out["matched"], out["violation"], out["unmapped"], out["total_columns"]) == (1, 1, 1, 3)
    assert out["non_compliant_columns"] == [
        {"column": "buyer_phone", "status": "VIOLATION", "mapped_term": "전화번호", "standard_physical_name": "TEL_NO"},
        {"column": "memo", "status": "UNMAPPED", "mapped_term": None, "standard_physical_name": None},
    ]


def test_standard_compliance_falls_back_to_first_dictionary():
    ctx = FakeContext({"GET /standards/datasets/{id}/dictionary": {"dictionary_id": None}})
    assert tools.get_standard_compliance(ctx, 11)["dictionary_id"] == 4
    assert "/standards/dictionaries" in ctx.calls
    none = FakeContext({"GET /standards/datasets/{id}/dictionary": {"dictionary_id": None},
                        "GET /standards/dictionaries": []})
    assert "표준 사전이 없습니다" in tools.get_standard_compliance(none, 11)["error"]


def test_rule_recommendations():
    out = tools.get_quality_rule_recommendations(FakeContext(), 11)
    assert out == {"recommendations": [{"rule_name": "order_id NOT NULL", "check_type": "NOT_NULL", "column": "order_id",
                                        "severity": "ERROR", "reason": "NULL 비율 0% — 필수 값으로 보입니다"}]}
    empty = tools.get_quality_rule_recommendations(
        FakeContext({"GET /quality/datasets/{id}/rules/recommendations": []}), 11)
    assert empty["recommendations"] == [] and "프로파일링" in empty["note"]


@pytest.mark.parametrize(("code", "needle"), [(404, "search_datasets"), (403, "권한"), (500, "API 오류(500)")])
def test_run_tool_turns_http_errors_into_messages(code, needle):
    ctx = FakeContext({"GET /catalog/datasets/{id}": _http_error(code)})
    out = run_tool(ctx, "get_dataset_detail", {"dataset_id": 99})
    assert needle in out["error"]


def test_run_tool_bad_args_and_unknown_tool():
    assert "잘못된 인자" in run_tool(FakeContext(), "get_erd", {"id": 1})["error"]
    assert "알 수 없는 도구" in run_tool(FakeContext(), "drop_table", {})["error"]
