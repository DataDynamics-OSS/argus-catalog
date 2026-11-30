// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest"
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"

import { SummaryCard } from "./summary-card"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ""
})

function render(props: Parameters<typeof SummaryCard>[0]) {
  const el = document.createElement("div")
  document.body.appendChild(el)
  root = createRoot(el)
  act(() => root!.render(createElement(SummaryCard, props)))
  return el
}

describe("SummaryCard (TODO-079)", () => {
  it("href 가 있으면 카드 전체가 그 목록 링크", () => {
    const el = render({ title: "태그", value: 12, icon: null, href: "/console/tags" })
    const a = el.querySelector("a")
    expect(a?.getAttribute("href")).toBe("/console/tags")
    expect(a?.textContent).toContain("12")
  })
  it("href 가 없으면(메뉴가 닫혔거나 맞는 목록이 없음) 링크 없이 글자만", () => {
    const el = render({ title: "소유자", value: 3, icon: null, note: "메모" })
    expect(el.querySelector("a")).toBeNull()
    expect(el.textContent).toContain("소유자")
    expect(el.textContent).toContain("메모")
  })
})
