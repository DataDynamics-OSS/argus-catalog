import { describe, expect, it } from "vitest"

import { countLabel, hasDatasetFilter, parseSearchState, searchHref } from "./search-params"

const parse = (qs: string) => parseSearchState(new URLSearchParams(qs))

describe("parseSearchState", () => {
  it("검색어만 있으면 전체 탭 · 연관도순 · 필터 없음", () => {
    expect(parse("q=orders")).toEqual({
      q: "orders", tab: "all", datasource: "", origin: "", tag: "", sort: "relevance",
    })
  })

  it("탭 · 필터 · 정렬을 읽는다", () => {
    expect(parse("q=a&tab=datasets&ds=ds-1&origin=PROD&tag=pii&sort=updated")).toEqual({
      q: "a", tab: "datasets", datasource: "ds-1", origin: "PROD", tag: "pii", sort: "updated",
    })
  })

  it("모르는 탭 · 정렬 값은 기본값", () => {
    const s = parse("q=a&tab=xyz&sort=random")
    expect(s.tab).toBe("all")
    expect(s.sort).toBe("relevance")
  })
})

describe("searchHref", () => {
  it("기본값은 주소에 쓰지 않는다", () => {
    expect(searchHref(parse("q=orders"))).toBe("/console/search?q=orders")
  })

  it("조건을 담고, 다시 읽으면 같은 조건 — 뒤로 가기 복원", () => {
    const state = parse("q=영화 목록&tab=datasets&ds=ds-1&origin=DEV&tag=a b&sort=name")
    const href = searchHref(state)
    expect(href).toContain("tab=datasets")
    expect(href).toContain("sort=name")
    expect(parseSearchState(new URLSearchParams(href.split("?")[1]))).toEqual(state)
  })
})

describe("hasDatasetFilter · countLabel", () => {
  it("필터가 하나라도 있으면 참", () => {
    expect(hasDatasetFilter(parse("q=a"))).toBe(false)
    expect(hasDatasetFilter(parse("q=a&tag=pii"))).toBe(true)
    expect(hasDatasetFilter(parse("q=a&sort=name"))).toBe(false)
  })

  it("상한만큼 받으면 N+", () => {
    expect(countLabel(3, 20)).toBe("3")
    expect(countLabel(20, 20)).toBe("20+")
  })
})
