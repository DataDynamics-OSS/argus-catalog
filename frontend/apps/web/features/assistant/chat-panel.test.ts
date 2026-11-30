// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import { TooltipProvider } from "@workspace/ui/components/tooltip"

import type { ChatTurn } from "./use-assistant-stream"

const state: { turns: ChatTurn[]; streaming: boolean } = { turns: [], streaming: false }
vi.mock("./use-assistant-stream", () => ({
  useAssistantStream: () => ({
    ...state, send: vi.fn(), regenerate: vi.fn(), rate: vi.fn(async () => true), abort: vi.fn(), reset: vi.fn(),
  }),
}))

import { ChatPanel } from "./chat-panel"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
// jsdom 에 없는 스크롤 API
Element.prototype.scrollTo = function () {} as typeof Element.prototype.scrollTo
let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ""
})

function render(turns: ChatTurn[], streaming = false) {
  state.turns = turns
  state.streaming = streaming
  const el = document.createElement("div")
  document.body.appendChild(el)
  root = createRoot(el)
  act(() => root!.render(createElement(TooltipProvider, null, createElement(ChatPanel))))
  return el
}

const SQL = "SELECT store_id, count(*)\nFROM rental\nGROUP BY store_id"
const tools = [
  { id: "c1", name: "search_datasets", args: { query: "rental" }, result: { datasets: [{ id: 7, name: "rental" }, { id: 8, name: "store" }] } },
  { id: "c2", name: "validate_sql", args: { sql: SQL + ";" }, result: { valid: true, reason: "통과" } },
]
const answerText = [
  "| 테이블 | 건수 |", "|---|---|", "| rental | 1,200 |", "| store | 2 |", "",
  "```sql", SQL, "```",
].join("\n")
const turns: ChatTurn[] = [
  { kind: "user", text: "**점포별** 대여 건수\n`rental` 기준" },
  { kind: "assistant", id: "a1", question: "q", text: answerText, tool_calls: tools, startedAt: Date.now(), elapsedMs: 1200, done: true },
]

describe("답변 표시 (TODO-AST-001 ~ 010)", () => {
  it("끝난 답변 — 도구 한 줄 접기 · 표 · 링크 · SQL 검증 · 참고 · 복사 · 시각 · 질문 마크다운", () => {
    const el = render(turns)
    // 003: 도구 카드는 접히고 한 줄 요약
    const summary = [...el.querySelectorAll("button")].find((b) => b.textContent?.includes("도구 2개 사용"))!
    expect(summary.getAttribute("aria-expanded")).toBe("false")
    expect(summary.textContent).toContain("카탈로그 검색 · SQL 검증")
    act(() => summary.click())
    expect(summary.getAttribute("aria-expanded")).toBe("true")
    // 002 · 004: 표 상자, 숫자 열 정렬 스타일, 칸의 데이터셋 이름 링크
    const box = el.querySelector("[data-tbl]")!
    expect(box.querySelector("style")?.textContent).toContain("nth-child(2){text-align:right")
    expect(box.querySelector('td a[href="/console/datasets/7"]')?.textContent).toBe("rental")
    // 006: SQL 검증 결과
    expect(el.textContent).toContain("조회 전용 검증 통과")
    // 005: 참고 칩
    const sources = el.querySelector('[aria-label="참고한 데이터셋"]')!
    expect([...sources.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual(["/console/datasets/7", "/console/datasets/8"])
    // 001 · 009: 답변 복사 단추, 시각
    expect(el.querySelector('button[aria-label="답변 복사"]')).not.toBeNull()
    expect(el.querySelector("time")?.textContent).toMatch(/^\d{2}:\d{2}$/)
    // 010: 질문 마크다운 — 굵게 · 인라인 코드, 원문 기호 없음
    expect(el.querySelector(".bg-primary strong")?.textContent).toBe("점포별")
    expect(el.querySelector(".bg-primary code")?.textContent).toBe("rental")
  })

  it("답변 중 — 도구는 카드로, 닫히지 않은 펜스도 코드 블록, 참고 · 복사 없음", () => {
    const streamingTurn: ChatTurn = { ...turns[1]!, text: "설명\n```sql\nSELECT 1", done: false, elapsedMs: undefined } as ChatTurn
    const el = render([turns[0]!, streamingTurn], true)
    expect([...el.querySelectorAll("button")].some((b) => b.textContent?.includes("도구 2개 사용"))).toBe(false)
    expect(el.querySelectorAll('button[aria-label$="결과 펼치기"]').length).toBe(2)
    expect(el.textContent).not.toContain("```")
    expect(el.querySelector('button[aria-label="코드 복사"]')).not.toBeNull()
    expect(el.querySelector('[aria-label="참고한 데이터셋"]')).toBeNull()
    expect(el.querySelector('button[aria-label="답변 복사"]')).toBeNull()
  })
})
