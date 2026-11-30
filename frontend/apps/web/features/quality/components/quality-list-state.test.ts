// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"

import { FullText, MaxRowsNote, rowOpenProps } from "./quality-list-state"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ""
})

function render(node: ReturnType<typeof createElement>) {
  const el = document.createElement("div")
  document.body.appendChild(el)
  root = createRoot(el)
  act(() => root!.render(node))
  return el
}

describe("목록 공통 — 키보드 · 긴 글 · 최대 줄 수", () => {
  it("줄은 Tab 으로 오고 Enter · Space 로 연다. 줄 안 단추의 키는 건드리지 않는다", () => {
    const open = vi.fn()
    const el = render(createElement("table", null, createElement("tbody", null,
      createElement("tr", rowOpenProps(open, "실행 #1 상세 열기"),
        createElement("td", null, createElement("button", { type: "button" }, "중지"))))))
    const row = el.querySelector("tr")!
    expect(row.getAttribute("tabindex")).toBe("0")
    expect(row.getAttribute("aria-label")).toBe("실행 #1 상세 열기")
    act(() => row.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })))
    act(() => row.dispatchEvent(new KeyboardEvent("keydown", { key: " ", bubbles: true })))
    act(() => el.querySelector("button")!.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })))
    act(() => row.dispatchEvent(new KeyboardEvent("keydown", { key: "a", bubbles: true })))
    expect(open).toHaveBeenCalledTimes(2)
  })

  it("긴 실패 사유는 잘라 보이고 '전체 보기' 로 펼친다 — 줄은 열지 않는다", () => {
    const open = vi.fn()
    const text = "가".repeat(60)
    const el = render(createElement("div", { onClick: open }, createElement(FullText, { text, max: 40 })))
    expect(el.textContent).toContain(`${"가".repeat(40)}…`)
    const btn = el.querySelector("button")!
    expect(btn.getAttribute("aria-expanded")).toBe("false")
    act(() => btn.click())
    expect(el.textContent).toContain(text)
    expect(btn.textContent).toBe("접기")
    expect(open).not.toHaveBeenCalled()
  })

  it("짧은 글은 단추 없이 그대로", () => {
    const el = render(createElement(FullText, { text: "짧음" }))
    expect(el.querySelector("button")).toBeNull()
  })

  it("최대 줄 수에 닿았을 때만 알린다", () => {
    expect(render(createElement(MaxRowsNote, { shown: 199, max: 200 })).textContent).toBe("")
    act(() => root?.unmount())
    expect(render(createElement(MaxRowsNote, { shown: 200, max: 200 })).textContent).toContain("최근 200줄")
  })
})
