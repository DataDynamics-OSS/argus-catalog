// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest"
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"

import { ToolCard, TOOL_LABELS, glossaryTermHref } from "./tool-cards"
import type { ToolCall } from "./use-assistant-stream"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ""
})

function render(call: ToolCall) {
  const el = document.createElement("div")
  document.body.appendChild(el)
  root = createRoot(el)
  act(() => root!.render(createElement(ToolCard, { call })))
  return el
}

const hrefs = (el: HTMLElement) => [...el.querySelectorAll("a")].map((a) => [a.textContent, a.getAttribute("href")])

describe("용어집 · 표준 조회 카드 (TODO-080)", () => {
  it("용어집 조회 — 용어 이름은 용어집 화면 링크, 정의 없으면 '정의 없음'", () => {
    const el = render({
      id: "g1", name: "get_glossary_term", args: { term_name: "매출" },
      result: { terms: [{ id: 2, name: "순매출", description: "총매출에서 반품을 뺀 금액" }, { id: 3, name: "총매출", description: "" }] },
    })
    expect(el.textContent).toContain(TOOL_LABELS.get_glossary_term)
    expect(hrefs(el)).toEqual([["순매출", "/console/glossary?term=2"], ["총매출", "/console/glossary?term=3"]])
    expect(glossaryTermHref(9)).toBe("/console/glossary?term=9")
    expect(el.textContent).toContain("총매출에서 반품을 뺀 금액")
    expect(el.textContent).toContain("정의 없음")
  })

  it("용어집 조회 — 못 찾으면 도구의 안내 문구, id 없는 옛 결과는 링크 없이 이름만", () => {
    const miss = render({ id: "g2", name: "get_glossary_term", args: { term_name: "재고" },
      result: { terms: [], note: "'재고' 에 해당하는 용어가 글로서리에 없습니다." } })
    expect(miss.textContent).toContain("'재고' 에 해당하는 용어가 글로서리에 없습니다.")
    act(() => root?.unmount())
    const old = render({ id: "g3", name: "get_glossary_term", args: { term_name: "매출" },
      result: { terms: [{ name: "순매출", description: "x" }] } })
    expect(old.querySelectorAll("a")).toHaveLength(0)
    expect(old.textContent).toContain("순매출")
  })

  it("표준 준수 조회 — 준수율 · 건수 · 어긋난 컬럼 · 표준 용어 탭 링크", () => {
    const issues: Record<string, string | null>[] = Array.from({ length: 6 }, (_, i) => (
      { column: `c${i}`, status: "UNMAPPED", mapped_term: null, standard_physical_name: null }))
    issues[0] = { column: "buyer_phone", status: "VIOLATION", mapped_term: "전화번호", standard_physical_name: "TEL_NO" }
    const el = render({
      id: "s1", name: "get_standard_compliance", args: { dataset_id: 11 },
      result: { dictionary_id: 4, compliance_rate: 33.3, matched: 1, violation: 1, unmapped: 5, total_columns: 7, non_compliant_columns: issues },
    })
    const text = el.textContent!
    expect(text).toContain("준수율 33.3%")
    expect(text).toContain("준수 1")
    expect(text).toContain("위반 1")
    expect(text).toContain("미매핑 5")
    expect(text).toContain("컬럼 7")
    expect(text).toContain("buyer_phone · 위반 · 전화번호 (TEL_NO)")
    expect(text).toContain("c1 · 미매핑")
    // 다섯 개까지만, 나머지는 수로
    expect(text).not.toContain("c5")
    expect(text).toContain("외 1개")
    expect(hrefs(el)).toEqual([["표준 용어 탭", "/console/datasets/11?tab=terms"]])
  })

  it("표준 준수 조회 — 사전이 없으면 오류 줄만", () => {
    const el = render({ id: "s2", name: "get_standard_compliance", args: { dataset_id: 11 },
      result: { error: "등록된 표준 사전이 없습니다 — 표준 용어 관리에서 사전을 먼저 생성하세요." } })
    expect(el.textContent).toContain("등록된 표준 사전이 없습니다")
    expect(el.textContent).not.toContain("준수율")
  })
})

describe("SQL 검증 카드 — 카탈로그 대조 (TODO-038)", () => {
  it("없는 테이블 · 컬럼을 보이고, 찾은 테이블은 데이터셋 링크", () => {
    const el = render({
      id: "v1", name: "validate_sql", args: { sql: "SELECT memo FROM sales.orders JOIN sales.ghost ON 1 = 1" },
      result: { valid: false, reason: "카탈로그에 없는 테이블: sales.ghost — search_datasets …", catalog_checked: true,
        columns_checked: true, missing_tables: ["sales.ghost"], missing_columns: [{ table: "sales.orders", column: "memo" }],
        tables: [{ name: "sales.orders", dataset_id: 11 }] },
    })
    const text = el.textContent!
    expect(text).toContain("거부")
    expect(text).toContain("카탈로그에 없는 테이블: sales.ghost")
    expect(text).toContain("스키마에 없는 컬럼: sales.orders.memo")
    // 모델에게 주는 안내(search_datasets …)는 이름 목록이 있으면 되풀이하지 않는다
    expect(text).not.toContain("search_datasets")
    expect(hrefs(el)).toEqual([["sales.orders", "/console/datasets/11"]])
  })

  it("통과 — 카탈로그 대조 완료, 대조 못 한 안내", () => {
    const ok = render({ id: "v2", name: "validate_sql", args: { sql: "SELECT 1" },
      result: { valid: true, reason: "통과", catalog_checked: true, tables: [] } })
    expect(ok.textContent).toContain("통과— 카탈로그 대조 완료")
    act(() => root?.unmount())
    const old = render({ id: "v3", name: "validate_sql", args: { sql: "SELECT 1" },
      result: { valid: true, reason: "통과", catalog_checked: false, note: "카탈로그 대조를 하지 못했습니다(HTTP 404)" } })
    expect(old.textContent).not.toContain("카탈로그 대조 완료")
    expect(old.textContent).toContain("카탈로그 대조를 하지 못했습니다(HTTP 404)")
  })
})

describe("소유자 · 변경 요청 · 알림 카드 (TODO-039)", () => {
  it("소유자 조회 — 소유자 유형 이름 · 스튜어드 · 연락처, 데이터셋 링크", () => {
    const el = render({ id: "o1", name: "get_dataset_owners", args: { dataset_id: 11 },
      result: { id: 11, name: "sales.orders", owners: [{ name: "kim", type: "TECHNICAL_OWNER" }],
        steward: "lee", contact_email: "a@example.com", created_by: "admin" } })
    const text = el.textContent!
    expect(text).toContain(TOOL_LABELS.get_dataset_owners)
    expect(text).toContain("kim· 기술 담당")
    expect(text).toContain("스튜어드 lee")
    expect(text).toContain("연락처 a@example.com")
    expect(hrefs(el)).toEqual([["sales.orders", "/console/datasets/11"]])
  })

  it("변경 요청 조회 — 상세 링크 · 상태 이름, 일부만 보이면 건수", () => {
    const el = render({ id: "c1", name: "get_change_requests", args: { dataset_id: 11 },
      result: { open_count: 3, change_requests: [{ id: 7, code: "CR-7", title: "메모 컬럼 추가", status: "APPROVING",
        dataset_name: "sales.orders", requested_by: "kim", created_at: "2026-11-20T01:00:00Z" }] } })
    const text = el.textContent!
    expect(text).toContain("열린 요청 3건 중 최근 1건")
    expect(text).toContain("결재중")
    expect(text).toContain("요청 kim")
    expect(text).toContain("2026-11-20")
    expect(hrefs(el)).toEqual([["CR-7 메모 컬럼 추가", "/console/changes/7"]])
    act(() => root?.unmount())
    const none = render({ id: "c2", name: "get_change_requests", args: {},
      result: { open_count: 0, change_requests: [], note: "열린 변경 요청이 없습니다." } })
    expect(none.textContent).toContain("열린 변경 요청이 없습니다.")
  })

  it("알림 조회 — 알림 상세 링크 · 심각도 · 상태 이름", () => {
    const el = render({ id: "a1", name: "get_recent_alerts", args: { dataset_id: 11 },
      result: { total: 1, alerts: [{ id: 31, type: "SCHEMA_CHANGE", severity: "WARNING", status: "OPEN",
        summary: "컬럼 memo 추가", dataset_name: "sales.orders", affected_dataset_name: "mart.daily",
        created_at: "2026-11-21T02:00:00Z" }] } })
    const text = el.textContent!
    expect(text).toContain("경고")
    expect(text).toContain("미확인")
    expect(text).toContain("→ mart.daily")
    expect(text).not.toContain("중 최근")
    expect(hrefs(el)).toEqual([["컬럼 memo 추가", "/console/alerts?alert=31"]])
  })
})
