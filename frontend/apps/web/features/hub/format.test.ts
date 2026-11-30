import { describe, expect, it } from "vitest"

import { hasHubFilter, hubAgentHref, hubDatasetHref, hubMcpHref, hubListHref, pageWindow, parseHubList, ymd } from "./format"

describe("hubListHref", () => {
  it("기본값은 주소에서 뺀다", () => {
    expect(hubListHref({})).toBe("/portal/datasets")
    expect(hubListHref({ q: "  ", tab: "all", page: 1, cat: [], ai: false })).toBe("/portal/datasets")
  })

  it("검색어 · 탭 · 조건 · 페이지를 남긴다", () => {
    expect(hubListHref({ q: "매출 실적", tab: "api", page: 3 })).toBe("/portal/datasets?q=%EB%A7%A4%EC%B6%9C+%EC%8B%A4%EC%A0%81&tab=api&page=3")
    expect(hubListHref({ cat: ["3", "7"], pf: ["hive"], ai: true, sort: "views" })).toBe("/portal/datasets?cat=3%2C7&pf=hive&ai=1&sort=views")
  })
})

describe("parseHubList", () => {
  const tabs = ["all", "dataset", "api"]
  const sorts = ["relevance", "updated"]

  it("주소를 읽고 되돌리면 같은 주소", () => {
    const href = hubListHref({ q: "고객", tab: "dataset", cat: ["2"], type: ["dataset"], fmt: ["VIEW", "REST"], org: ["1"], ai: true, sort: "updated", page: 2 })
    const state = parseHubList(new URLSearchParams(href.split("?")[1]), tabs, sorts)
    expect(state).toEqual({ q: "고객", tab: "dataset", cat: ["2"], type: ["dataset"], pf: [], fmt: ["VIEW", "REST"], org: ["1"], ai: true, sort: "updated", page: 2 })
    expect(hubListHref(state)).toBe(href)
    expect(hasHubFilter(state)).toBe(true)
  })

  it("알 수 없는 값은 기본값", () => {
    const state = parseHubList(new URLSearchParams("tab=x&sort=y&page=-1&pf=,hive,&ai=yes"), tabs, sorts)
    expect(state).toEqual({ q: "", tab: "all", cat: [], type: [], pf: ["hive"], fmt: [], org: [], ai: false, sort: "relevance", page: 1 })
    expect(hasHubFilter({ q: "x", tab: "api" })).toBe(false)
  })
})

describe("pageWindow", () => {
  it("현재 쪽을 가운데 두고 끝에서는 당긴다", () => {
    expect(pageWindow(1, 10)).toEqual([1, 2, 3, 4, 5])
    expect(pageWindow(6, 10)).toEqual([4, 5, 6, 7, 8])
    expect(pageWindow(10, 10)).toEqual([6, 7, 8, 9, 10])
    expect(pageWindow(2, 3)).toEqual([1, 2, 3])
    expect(pageWindow(1, 0)).toEqual([])
  })
})

describe("ymd · hubDatasetHref", () => {
  it("잘못된 날짜는 빈 문자열", () => {
    expect(ymd("not-a-date")).toBe("")
    expect(ymd(null)).toBe("")
    expect(ymd(new Date(2026, 10, 3))).toBe("2026-11-03")
  })

  it("상세 주소", () => {
    expect(hubDatasetHref(42)).toBe("/portal/datasets/42")
  })
})

describe("hubAgentHref · hubMcpHref", () => {
  it("이름을 주소에 맞게 바꾼다", () => {
    expect(hubAgentHref("sales bot")).toBe("/portal/agents/sales%20bot")
    expect(hubMcpHref("github/mcp")).toBe("/portal/mcp-servers/github%2Fmcp")
  })
})
