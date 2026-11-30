import { describe, expect, it } from "vitest"

import type { GlossaryTerm } from "@/features/datasets/data/schema"
import { domainTypeText, glossaryIndex, glossaryTermsUnder, glossaryTrail, matchesQuery, pageSlice } from "./standards-format"

describe("domainTypeText", () => {
  const d = (data_type: string, data_length: number | null, data_precision: number | null, data_scale: number | null) =>
    ({ data_type, data_length, data_precision, data_scale })
  it("길이 · 정밀도 · 소수 자리", () => {
    expect(domainTypeText(d("varchar", 20, null, null))).toBe("VARCHAR(20)")
    expect(domainTypeText(d("DECIMAL", null, 18, 2))).toBe("DECIMAL(18,2)")
    expect(domainTypeText(d("NUMBER", null, 10, null))).toBe("NUMBER(10)")
    expect(domainTypeText(d("DATE", null, null, null))).toBe("DATE")
  })
})

describe("matchesQuery", () => {
  it("대소문자 무시, 빈 검색어는 통과, null 값은 건너뜀", () => {
    expect(matchesQuery(" cust ", "고객번호", "CUST_NO")).toBe(true)
    expect(matchesQuery("", null)).toBe(true)
    expect(matchesQuery("x", null, undefined, "abc")).toBe(false)
  })
})

describe("pageSlice", () => {
  it("쪽을 자르고 범위를 벗어나면 마지막 쪽", () => {
    const items = Array.from({ length: 45 }, (_, i) => i)
    expect(pageSlice(items, 2, 20)).toMatchObject({ page: 2, totalPages: 3 })
    expect(pageSlice(items, 2, 20).items[0]).toBe(20)
    expect(pageSlice(items, 9, 20)).toMatchObject({ page: 3, items: [40, 41, 42, 43, 44] })
    expect(pageSlice([], 1, 20)).toMatchObject({ page: 1, totalPages: 1, items: [] })
  })
})

const t = (id: number, name: string, parent_id: number | null, term_type = "TERM"): GlossaryTerm =>
  ({ id, name, parent_id, term_type, description: null, created_at: "", updated_at: "" })

describe("glossary", () => {
  const terms = [
    t(1, "영업", null, "CATEGORY"),
    t(2, "매출", 1, "CATEGORY"),
    t(3, "순매출", 2),
    t(4, "고객", 1),
    t(5, "독립 용어", null),
    t(6, "고아", 99),
    t(7, "순환A", 8, "CATEGORY"),
    t(8, "순환B", 7, "CATEGORY"),
  ]
  const index = glossaryIndex(terms)

  it("분류는 CATEGORY 만, 이름순", () => {
    expect(index.categories.map((c) => c.name)).toEqual(["매출", "순환A", "순환B", "영업"])
  })

  it("하위 분류까지 내려가 용어만 모은다", () => {
    expect(glossaryTermsUnder(index, 1).map((x) => x.name)).toEqual(["고객", "순매출"])
    expect(glossaryTermsUnder(index, null).map((x) => x.name)).toEqual(["고객", "고아", "독립 용어", "순매출"])
    expect(glossaryTermsUnder(index, 7)).toEqual([])
  })

  it("위쪽 분류 경로, 부모가 없거나 순환이어도 멈춘다", () => {
    expect(glossaryTrail(index, terms[2]!).map((x) => x.name)).toEqual(["영업", "매출"])
    expect(glossaryTrail(index, terms[5]!)).toEqual([])
    expect(glossaryTrail(index, terms[6]!).map((x) => x.name)).toEqual(["순환B"])
  })
})
