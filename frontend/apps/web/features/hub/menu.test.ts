import { describe, expect, it } from "vitest"

import { activeHubMenu, HUB_DATASETS_PATH, visibleHubMenus } from "./menu"

describe("visibleHubMenus", () => {
  it("모두 열려 있으면 메뉴 5개", () => {
    expect(visibleHubMenus(() => true).map((m) => m.key)).toEqual(["find", "ai", "req", "share", "guide"])
  })

  it("막힌 하위 메뉴는 빼고, 대표 링크는 열린 하위 메뉴로 바꾼다", () => {
    const menus = visibleHubMenus((k) => k !== "models")
    const ai = menus.find((m) => m.key === "ai")!
    expect(ai.items.map((i) => i.label)).not.toContain("MLflow 모델")
    expect(ai.href).toBe("/portal/ai")
  })

  it("하위 메뉴가 모두 막히면 메뉴도 뺀다", () => {
    const blocked = new Set(["models", "oci-hub", "ai-agents", "mcp-servers"])
    const menus = visibleHubMenus((k) => !k || !blocked.has(k))
    expect(menus.map((m) => m.key)).not.toContain("ai")
  })

  it("이용안내는 이용가이드 · 개발자 가이드 · 자주 묻는 질문(TODO-UI-005)", () => {
    const guide = visibleHubMenus(() => false).find((m) => m.key === "guide")!
    expect(guide.items.map((i) => [i.label, i.href])).toEqual([
      ["이용가이드", "/portal/guide"], ["개발자 가이드", "/portal/guide/developer"], ["자주 묻는 질문", "/portal/faq"]])
    expect(guide.href).toBe("/portal/guide")
  })

  it("정보공유는 권한과 상관없이 포털 화면 3개(TODO-UI-004)", () => {
    const share = visibleHubMenus(() => false).find((m) => m.key === "share")!
    expect(share.items.map((i) => [i.label, i.href])).toEqual([
      ["공지사항", "/portal/notices"], ["활용 사례", "/portal/use-cases"], ["자주 묻는 질문", "/portal/faq"]])
    expect(share.href).toBe("/portal/notices")
  })

  it("데이터셋 메뉴가 막혀도 제공 요청 · 오류 신고는 남고 이용 신청 안내만 빠진다", () => {
    const req = visibleHubMenus((k) => k !== "datasets").find((m) => m.key === "req")!
    expect(req.items.map((i) => i.label)).not.toContain("이용(접근 권한) 신청")
    expect(req.href).toBe("/portal/requests?tab=provide")
  })

  it("요청 지원센터 메뉴 — 탭마다 주소, 내 신청 현황 · 내 요청 · 신고(TODO-UI-007)", () => {
    const req = visibleHubMenus(() => true).find((m) => m.key === "req")!
    expect(req.items.map((i) => i.href)).toEqual([
      "/portal/requests?tab=provide", "/portal/requests?tab=access", "/portal/requests?tab=issue", "/portal/my/requests", "/portal/my/tickets"])
  })
})

describe("데이터 찾기 메뉴", () => {
  const find = () => visibleHubMenus(() => true).find((m) => m.key === "find")!

  it("데이터 표준 · 용어집은 데이터 찾기에 있고 이용안내에는 없다", () => {
    expect(find().items.map((i) => i.label)).toEqual(["데이터 목록", "분류별 둘러보기", "API 목록", "데이터 표준", "용어집"])
    const guide = visibleHubMenus(() => true).find((m) => m.key === "guide")!
    expect(guide.items.map((i) => i.label)).not.toContain("데이터 표준")
  })

  it("데이터 찾기 하위 메뉴는 모두 포털 화면(준비 중 제외)", () => {
    expect(find().items.filter((i) => i.href).every((i) => i.href!.startsWith("/portal"))).toBe(true)
  })

  it("AI 검색은 없다 — 검색어 없는 콘솔 검색 화면으로 보내면 이전 화면으로 되돌아갔다(DEF-UI-002)", () => {
    const all = visibleHubMenus(() => true).flatMap((m) => m.items)
    expect(all.map((i) => i.label)).not.toContain("AI 검색")
    expect(all.map((i) => i.href)).not.toContain("/console/search")
  })
})

describe("activeHubMenu", () => {
  it("데이터 목록 · 상세는 데이터 찾기", () => {
    expect(activeHubMenu(HUB_DATASETS_PATH)).toBe("find")
    expect(activeHubMenu(`${HUB_DATASETS_PATH}/3`)).toBe("find")
    expect(activeHubMenu("/portal")).toBeNull()
    expect(activeHubMenu("/portal/notices/3")).toBe("share")
    expect(activeHubMenu("/portal/faq")).toBe("share")
    expect(activeHubMenu("/portal/guide/developer")).toBe("guide")
    expect(activeHubMenu("/portal/requests/new")).toBe("req")
    expect(activeHubMenu("/portal/apis/x")).toBe("find")
    expect(activeHubMenu("/portal/standards")).toBe("find")
    expect(activeHubMenu("/portal/glossary/3")).toBe("find")
  })

  it("AI Agent · MCP 서버 상세는 AI 모델·에이전트", () => {
    expect(activeHubMenu("/portal/agents/helper")).toBe("ai")
    expect(activeHubMenu("/portal/ai")).toBe("ai")
    expect(activeHubMenu("/portal/mcp-servers/tools")).toBe("ai")
  })
})

describe("AI 모델·에이전트 메뉴(TODO-UI-006)", () => {
  const ai = (allowed: (k: string | null) => boolean) => visibleHubMenus(allowed).find((m) => m.key === "ai")
  it("전체 · 종류 네 개가 모두 포털 목록 /portal/ai", () => {
    expect(ai(() => true)!.items.map((i) => i.href)).toEqual([
      "/portal/ai", "/portal/ai?tab=mlflow", "/portal/ai?tab=oci", "/portal/ai?tab=agent", "/portal/ai?tab=mcp"])
    expect(ai(() => true)!.href).toBe("/portal/ai")
  })
  it("한 종류만 열려도 전체는 보이고, 모두 막히면 메뉴가 없다", () => {
    expect(ai((k) => k === "mcp-servers")!.items.map((i) => i.label)).toEqual(["전체", "MCP Server"])
    expect(ai((k) => !["models", "oci-hub", "ai-agents", "mcp-servers"].includes(k ?? ""))).toBeUndefined()
  })
})
