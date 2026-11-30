import { describe, expect, it } from "vitest"

import type { HubFacetTaxonomy } from "./api"
import { categoryIndex, categoryLabel, descendantIds, expandedParents, toggleCategory } from "./taxonomy"

const TAX: HubFacetTaxonomy[] = [
  {
    id: 1, name: "업무 도메인", categories: [
      { id: 10, name: "고객", parent_id: null, count: 3 },
      { id: 11, name: "회원", parent_id: 10, count: 2 },
      { id: 12, name: "탈퇴", parent_id: 11, count: 1 },
      { id: 20, name: "영업", parent_id: null, count: 1 },
    ],
  },
  { id: 2, name: "데이터 유형", categories: [{ id: 30, name: "마스터", parent_id: null, count: 4 }] },
]
const index = categoryIndex(TAX)
const cats = TAX[0]!.categories

describe("분류 경로", () => {
  it("체계 › 상위 › 하위", () => {
    expect(categoryLabel(index, 12)).toBe("업무 도메인 › 고객 › 회원 › 탈퇴")
    expect(categoryLabel(index, 11, false)).toBe("고객 › 회원")
    expect(categoryLabel(index, 999)).toBeNull()
  })

  it("하위 분류 전부", () => {
    expect([...descendantIds(cats, 10)].sort()).toEqual([11, 12])
  })
})

describe("toggleCategory", () => {
  it("하위를 고르면 상위 선택을 지운다(좁히기)", () => {
    expect(toggleCategory(["10", "30"], index, cats, 11)).toEqual(["30", "11"])
  })
  it("상위를 고르면 하위 선택을 지운다", () => {
    expect(toggleCategory(["12", "none"], index, cats, 10)).toEqual(["none", "10"])
  })
  it("이미 고른 것은 푼다", () => {
    expect(toggleCategory(["11"], index, cats, 11)).toEqual([])
  })
})

describe("expandedParents", () => {
  it("고른 분류와 조상 가운데 하위가 있는 것을 얕은 순으로", () => {
    expect(expandedParents(index, cats, ["12"])).toEqual([10, 11])
    expect(expandedParents(index, cats, ["10"])).toEqual([10])
    expect(expandedParents(index, cats, ["20", "none"])).toEqual([])
  })
})
