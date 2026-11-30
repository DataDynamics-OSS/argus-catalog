// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"

const api = vi.hoisted(() => ({ fetchVersionSuggestion: vi.fn() }))
vi.mock("../api", () => api)

import { VersionSuggestionNotice } from "./version-suggestion-notice"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ""
})

async function render(onApply = vi.fn()) {
  const el = document.createElement("div")
  document.body.appendChild(el)
  root = createRoot(el)
  await act(async () => { root!.render(createElement(VersionSuggestionNotice, { datasetId: 1, onApply })) })
  return el
}

const base = {
  criteria: "컬럼 삭제 · 컬럼 타입 변경 · 기본키 변경", current_version: "1.2", since: "2026-11-01T00:00:00Z",
  suggested_version: "2.0", suggested_notes: "스키마 주요 변경 — 컬럼 삭제: old",
}

describe("버전 올림 제안 (TODO-096)", () => {
  it("주요 변경이 있으면 알리고 '버전 올리기' 로 제안을 넘긴다", async () => {
    const sug = { ...base, suggest: true, changes: [
      { kind: "DROP", field: "old", before: "INT", after: null, synced_at: null },
      { kind: "TYPE", field: "amt", before: "INT", after: "BIGINT", synced_at: null },
    ] }
    api.fetchVersionSuggestion.mockResolvedValue(sug)
    const onApply = vi.fn()
    const el = await render(onApply)
    expect(el.textContent).toContain("버전 1.2 이후 컬럼 삭제 1 · 타입 변경 1")
    expect(el.textContent).toContain("amt (INT → BIGINT)")
    const btn = [...el.querySelectorAll("button")].find((b) => b.textContent?.startsWith("버전 올리기"))!
    expect(btn.textContent).toBe("버전 올리기 (2.0)")
    act(() => btn.click())
    expect(onApply).toHaveBeenCalledWith(sug)
  })

  it("제안이 없거나 불러오지 못하면 아무것도 그리지 않는다", async () => {
    api.fetchVersionSuggestion.mockResolvedValue({ ...base, suggest: false, changes: [] })
    expect((await render()).querySelector('[data-testid="version-suggestion"]')).toBeNull()
    act(() => root?.unmount())
    api.fetchVersionSuggestion.mockRejectedValue(new Error("x"))
    expect((await render()).querySelector('[data-testid="version-suggestion"]')).toBeNull()
  })
})
