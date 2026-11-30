// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import { TooltipProvider } from "@workspace/ui/components/tooltip"

import type { DatasetRatingList } from "../api"

const api = vi.hoisted(() => ({
  fetchDatasetRatings: vi.fn(),
  saveMyDatasetRating: vi.fn(async () => ({})),
  deleteDatasetRating: vi.fn(async () => {}),
  fetchVersionSuggestion: vi.fn(),
}))
vi.mock("../api", () => api)
const auth = vi.hoisted(() => ({ user: { username: "alice", is_admin: false } as { username: string; is_admin: boolean } | null }))
vi.mock("@/features/auth", () => ({ useAuth: () => ({ user: auth.user }) }))
const perms = vi.hoisted(() => ({ write: true }))
vi.mock("@/features/permissions/use-permissions", () => ({
  usePermissions: () => ({ canUseFeature: (k: string) => (k === "comments.write" ? perms.write : true) }),
}))
vi.mock("@/lib/notify", () => ({
  toast: { success: vi.fn(), info: vi.fn() }, notifyError: vi.fn(), errorMessage: (e: unknown) => String(e),
}))

import { DatasetRatingBadge, DatasetRatingsSection } from "./dataset-ratings"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ""
  vi.clearAllMocks()
})

const row = (id: number, username: string, rating: number, usage_case: string | null = null) => ({
  id, dataset_id: 1, username, author_name: `${username}님(${username})`, rating, usage_case,
  created_at: "2026-11-20T00:00:00Z", updated_at: "2026-11-20T00:00:00Z",
})
const list = (over: Partial<DatasetRatingList> = {}): DatasetRatingList => ({
  average: 3.5, count: 2, histogram: { "1": 0, "2": 1, "3": 0, "4": 0, "5": 1 }, mine: null,
  items: [row(2, "bob", 2, "월간 보고서"), row(1, "carol", 5)], page: 1, page_size: 20, ...over,
})

async function render(node: ReturnType<typeof createElement>) {
  const el = document.createElement("div")
  document.body.appendChild(el)
  root = createRoot(el)
  await act(async () => { root!.render(createElement(TooltipProvider, null, node)) })
  return el
}

describe("이용자 평가 (TODO-096)", () => {
  it("요약 · 목록 · 평가 남기기", async () => {
    api.fetchDatasetRatings.mockResolvedValue(list())
    const el = await render(createElement(DatasetRatingsSection, { datasetId: 1 }))
    expect(el.textContent).toContain("3.5")
    expect(el.textContent).toContain("2명")
    expect(el.textContent).toContain("월간 보고서")
    // 남의 평가에는 지우기 단추가 없음(관리자 아님)
    expect(el.querySelector('[aria-label="평가 지우기"]')).toBeNull()

    const star4 = el.querySelector('[aria-label="4점"]') as HTMLButtonElement
    await act(async () => { star4.click() })
    const ta = el.querySelector('textarea[aria-label="사용 사례"]') as HTMLTextAreaElement
    expect(ta).not.toBeNull()
    const save = [...el.querySelectorAll("button")].find((b) => b.textContent === "평가 남기기")!
    await act(async () => { save.click() })
    expect(api.saveMyDatasetRating).toHaveBeenCalledWith(1, { rating: 4, usage_case: null })
  })

  it("내 평가는 '내 평가' 표시 · 고치기 · 지우기, 관리자는 남의 평가도 지움", async () => {
    auth.user = { username: "bob", is_admin: true }
    api.fetchDatasetRatings.mockResolvedValue(list({ mine: row(2, "bob", 2, "월간 보고서") }))
    const el = await render(createElement(DatasetRatingsSection, { datasetId: 1 }))
    expect(el.textContent).toContain("내 평가")
    expect(el.querySelector('textarea[aria-label="사용 사례"]')).toBeNull()   // 이미 남겼으면 양식은 '고치기'로
    expect(el.querySelectorAll('[aria-label="평가 지우기"]').length).toBe(2)
    auth.user = { username: "alice", is_admin: false }
  })

  it("쓰기 권한이 없으면 양식이 없음", async () => {
    perms.write = false
    api.fetchDatasetRatings.mockResolvedValue(list())
    const el = await render(createElement(DatasetRatingsSection, { datasetId: 1 }))
    expect(el.querySelector('[aria-label="4점"]')).toBeNull()
    perms.write = true
  })

  it("머리글 배지 — 평가가 있을 때만", async () => {
    api.fetchDatasetRatings.mockResolvedValue(list({ average: 4.25, count: 12 }))
    let el = await render(createElement(DatasetRatingBadge, { datasetId: 1 }))
    expect(el.querySelector('[data-testid="rating-badge"]')?.textContent).toContain("4.3 (12)")
    act(() => root?.unmount())
    api.fetchDatasetRatings.mockResolvedValue(list({ average: null, count: 0, items: [] }))
    el = await render(createElement(DatasetRatingBadge, { datasetId: 1 }))
    expect(el.querySelector('[data-testid="rating-badge"]')).toBeNull()
  })
})
