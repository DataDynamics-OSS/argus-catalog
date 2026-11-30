import { describe, expect, it } from "vitest"

import { bestMetrics } from "./model-views"

describe("버전별 최고 지표", () => {
  it("높을수록 · 낮을수록 좋은 지표, 버전 하나면 비교 안 함", () => {
    const m = [{ version: 1, metrics: { accuracy: 0.8, rmse: 1.2 } }, { version: 2, metrics: { accuracy: 0.9, rmse: 1.5 } }]
    expect(bestMetrics(m)).toEqual({ accuracy: 0.9, rmse: 1.2 })
    expect(bestMetrics([m[0]!])).toEqual({})
  })
})
