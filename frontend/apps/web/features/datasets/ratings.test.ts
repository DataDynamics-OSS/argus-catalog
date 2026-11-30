import { describe, expect, it } from "vitest"

import { formatRatingAverage, histogramPercents, starFills } from "./ratings"

describe("formatRatingAverage", () => {
  it("평균 소수 한 자리와 건수", () => {
    expect(formatRatingAverage(4.25, 12)).toBe("4.3 (12)")
    expect(formatRatingAverage(3, 1)).toBe("3.0 (1)")
  })
  it("평가가 없으면 null", () => {
    expect(formatRatingAverage(null, 0)).toBeNull()
    expect(formatRatingAverage(4, 0)).toBeNull()
  })
})

describe("starFills", () => {
  it("0.5 단위 반올림", () => {
    expect(starFills(3.7)).toEqual(["full", "full", "full", "half", "empty"])
    expect(starFills(4.8)).toEqual(["full", "full", "full", "full", "full"])
    expect(starFills(0)).toEqual(["empty", "empty", "empty", "empty", "empty"])
    expect(starFills(9)).toEqual(["full", "full", "full", "full", "full"])
  })
})

describe("histogramPercents", () => {
  it("5점부터 비율", () => {
    expect(histogramPercents({ "5": 3, "4": 1, "1": 0 }, 4)).toEqual([
      { score: 5, n: 3, pct: 75 }, { score: 4, n: 1, pct: 25 }, { score: 3, n: 0, pct: 0 },
      { score: 2, n: 0, pct: 0 }, { score: 1, n: 0, pct: 0 },
    ])
    expect(histogramPercents({}, 0).every((r) => r.pct === 0)).toBe(true)
  })
})
