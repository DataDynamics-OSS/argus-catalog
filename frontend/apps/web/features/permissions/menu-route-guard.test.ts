import { describe, expect, it, vi } from "vitest"

// 가드 컴포넌트가 끌어오는 클라이언트 모듈은 key 계산 테스트와 무관 — 가볍게 대체
vi.mock("@/components/dashboard-header", () => ({ DashboardHeader: () => null }))
vi.mock("@/features/auth", () => ({ useAuth: () => ({}) }))
vi.mock("@/features/permissions/use-permissions", () => ({ usePermissions: () => ({}) }))

import { alternateMenuKeys, guardedMenuKey } from "./menu-route-guard"

describe("guardedMenuKey", () => {
  it("메뉴 페이지와 그 하위 경로는 메뉴 key", () => {
    expect(guardedMenuKey("/console/datasets")).toBe("datasets")
    expect(guardedMenuKey("/console/datasets/12")).toBe("datasets")
    expect(guardedMenuKey("/console/settings")).toBe("settings")
  })

  it("대시보드 key 는 /console 정확히만", () => {
    expect(guardedMenuKey("/console")).toBe("dashboard")
    expect(guardedMenuKey("/console/profile")).toBeNull()
  })

  it("플러그인 화면은 호스트 라우트가 검사", () => {
    expect(guardedMenuKey("/console/x/acme/report")).toBeNull()
  })
})

describe("alternateMenuKeys", () => {
  it("변경 요청 상세는 내 결재함 메뉴로도 열린다(DEF-064)", () => {
    expect(guardedMenuKey("/console/changes/42")).toBe("changes")
    expect(alternateMenuKeys("/console/changes/42")).toEqual(["my-approvals"])
  })

  it("새 요청·목록은 변경 관리 메뉴만", () => {
    expect(alternateMenuKeys("/console/changes/new")).toEqual([])
    expect(alternateMenuKeys("/console/changes")).toEqual([])
    expect(alternateMenuKeys("/console/datasets/12")).toEqual([])
  })
})
