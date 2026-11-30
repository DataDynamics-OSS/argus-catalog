# SPDX-License-Identifier: Apache-2.0
"""enrich 작업별 결과 처리 (TODO-042) — suggest/apply 모드, PII 는 apply 여도 제안만.

카탈로그 · LLM 은 가짜로 두고, 작업이 카탈로그에 무엇을 보내는지(제안 반입 · 직접 수정)를 본다.
반입 항목의 모양(entity_type · generation_type · generated_text)은 백엔드 ``app/ai/service.py`` 의
``import_suggestions`` · ``_apply_log`` 가 받는 형식이다 — ``backend/tests/test_ai_service_tool_contract.py`` 가
이 작업들이 만든 항목을 실제 반입 · 적용 함수에 넣어 확인한다.

실행:
    cd ai-service
    PYTHONPATH=$(pwd) python -m pytest -q tests/test_enrich_tasks.py
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from argus_catalog_ai import tasks

DATASET = {
    "id": 11, "name": "sales.orders", "description": "",
    "schema_fields": [
        {"id": 101, "field_path": "order_id", "field_type": "NUMBER"},
        {"id": 102, "field_path": "Buyer_Phone", "field_type": "STRING"},
    ],
}


class FakeCatalog:
    def __init__(self):
        self.imported: list[tuple[int, list[dict], str, str]] = []
        self.updated: list[tuple[int, dict]] = []

    def get_sample_rows(self, _dataset_id):
        return {"columns": ["order_id"], "rows": [[1]]}

    def get_glossary_terms(self):
        return [{"name": "주문", "description": "주문 요청"}]

    def import_suggestions(self, dataset_id, items, provider, model):
        self.imported.append((dataset_id, items, provider, model))
        return {"dataset_id": dataset_id, "created": len(items)}

    def update_dataset(self, dataset_id, fields):
        self.updated.append((dataset_id, fields))
        return {"id": dataset_id}


class FakeLLM:
    """generate 는 text 를, generate_json 은 (parsed, result) 를 돌려준다."""

    def __init__(self, text: str = "생성된 설명", parsed=None):
        self.text = text
        self.parsed = parsed
        self.prompts: list[str] = []

    def generate(self, prompt, _system=None):
        self.prompts.append(prompt)
        return {"text": self.text, "prompt_tokens": 10, "completion_tokens": 5}

    def generate_json(self, prompt, _system=None):
        self.prompts.append(prompt)
        return self.parsed, {"text": json.dumps(self.parsed), "prompt_tokens": 10, "completion_tokens": 5}


def _cfg(mode: str):
    return SimpleNamespace(mode=mode, model="qwen")


def test_describe_suggest_imports_without_internal_keys():
    cat = FakeCatalog()
    out = tasks.run_describe(cat, FakeLLM("주문 원장입니다."), _cfg("suggest"), DATASET)
    assert out == "제안 1건" and cat.updated == []
    (ds_id, items, provider, model), = cat.imported
    assert (ds_id, provider, model) == (11, "agent", "qwen")
    assert items == [{"entity_type": "dataset", "generation_type": "description", "generated_text": "주문 원장입니다.",
                      "prompt_tokens": 10, "completion_tokens": 5}]


def test_describe_apply_updates_dataset_and_does_not_duplicate():
    cat = FakeCatalog()
    out = tasks.run_describe(cat, FakeLLM("주문 원장입니다."), _cfg("apply"), DATASET)
    assert out == "직접 적용" and cat.updated == [(11, {"description": "주문 원장입니다."})]
    assert cat.imported == []  # 직접 적용한 항목은 제안으로 다시 반입하지 않는다


def test_summarize_is_always_a_suggestion():
    for mode in ("suggest", "apply"):
        cat = FakeCatalog()
        assert tasks.run_summarize(cat, FakeLLM("한 줄 요약"), _cfg(mode), DATASET) == "제안 1건"
        assert cat.updated == [] and cat.imported[0][1][0]["generation_type"] == "summary"


def test_columns_map_names_to_field_ids():
    parsed = [{"name": "ORDER_ID", "description": "주문 번호"},
              {"name": "ghost", "description": "없는 컬럼"},
              {"name": "buyer_phone", "description": "  "}]
    cat = FakeCatalog()
    out = tasks.run_columns(cat, FakeLLM(parsed=parsed), _cfg("apply"), DATASET)
    # 없는 컬럼 · 빈 설명은 버리고, apply 모드여도 컬럼 설명은 제안으로
    assert out == "제안 1건" and cat.updated == []
    assert cat.imported[0][1] == [{"entity_type": "column", "entity_id": 101, "field_name": "ORDER_ID",
                                   "generation_type": "description", "generated_text": "주문 번호"}]


def test_columns_json_failure_is_skipped():
    cat = FakeCatalog()
    assert "파싱 실패" in tasks.run_columns(cat, FakeLLM(parsed=None), _cfg("suggest"), DATASET)
    assert cat.imported == []


def test_tags_suggest_at_most_six_names():
    cat = FakeCatalog()
    parsed = ["매출", " ", "주문", "a", "b", "c", "d", "e"]
    assert tasks.run_tags(cat, FakeLLM(parsed=parsed), _cfg("apply"), DATASET) == "제안 1건"
    item = cat.imported[0][1][0]
    assert item["entity_type"] == "tag" and item["generation_type"] == "tag_suggestion"
    assert json.loads(item["generated_text"]) == ["매출", "주문", "a", "b", "c", "d"]
    assert tasks.run_tags(FakeCatalog(), FakeLLM(parsed=[" "]), _cfg("suggest"), DATASET) == "추천 태그 없음"


@pytest.mark.parametrize("mode", ["suggest", "apply"])
def test_pii_is_forced_to_suggestion(mode):
    """PII 는 민감 정보라 apply 모드에서도 데이터셋을 직접 고치지 않고 제안으로만 남긴다."""
    parsed = [{"name": "buyer_phone", "pii_type": "PHONE", "confidence": 0.9, "reason": "전화번호 형식"},
              {"name": "made_up", "pii_type": "EMAIL"},           # 없는 컬럼(환각) — 버림
              "not a dict"]
    cat = FakeCatalog()
    out = tasks.run_pii(cat, FakeLLM(parsed=parsed), _cfg(mode), DATASET)
    assert out == "PII 제안 1건 (사람 승인 필요)"
    assert cat.updated == []
    (_ds, items, _p, _m), = cat.imported
    assert items[0]["entity_type"] == "pii" and items[0]["generation_type"] == "pii_detection"
    assert json.loads(items[0]["generated_text"]) == [parsed[0]]


def test_pii_without_findings_imports_nothing():
    cat = FakeCatalog()
    assert tasks.run_pii(cat, FakeLLM(parsed=[{"name": "ghost", "pii_type": "NAME"}]), _cfg("suggest"), DATASET) \
        == "PII 후보 없음"
    assert cat.imported == []


def test_run_for_dataset_isolates_failures():
    class Broken(FakeCatalog):
        def import_suggestions(self, *_a, **_k):
            raise RuntimeError("API 오류 500")

    out = tasks.run_for_dataset(Broken(), FakeLLM(parsed=[]), _cfg("apply"), DATASET, ["describe", "summarize", "tags"])
    # describe 는 apply 라 반입 없이 성공, summarize 는 반입 실패, tags 는 후보 없음
    assert out == {"describe": "직접 적용", "summarize": "실패: API 오류 500", "tags": "추천 태그 없음"}
