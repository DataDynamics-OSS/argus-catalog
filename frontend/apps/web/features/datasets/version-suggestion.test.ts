import { describe, expect, it } from "vitest"

import { bumpFormValues, summarizeChanges } from "./version-suggestion"

describe("summarizeChanges", () => {
  it("종류별 컬럼 수를 순서대로 — 같은 컬럼은 한 번", () => {
    expect(summarizeChanges([
      { kind: "TYPE", field: "amt", before: "INT", after: "BIGINT", synced_at: null },
      { kind: "DROP", field: "a", before: null, after: null, synced_at: null },
      { kind: "DROP", field: "b", before: null, after: null, synced_at: null },
      { kind: "TYPE", field: "amt", before: "BIGINT", after: "DECIMAL", synced_at: null },
    ])).toBe("컬럼 삭제 2 · 타입 변경 1")
    expect(summarizeChanges([])).toBe("")
  })
})

describe("bumpFormValues", () => {
  it("제안 라벨 · 노트 초안을 채운다", () => {
    expect(bumpFormValues({ suggested_version: "2.0", suggested_notes: "스키마 주요 변경 — 컬럼 삭제: a", current_version: "1.3" }))
      .toEqual({ data_version: "2.0", version_notes: "스키마 주요 변경 — 컬럼 삭제: a" })
  })
  it("라벨을 모르면 지금 버전을 그대로 둔다", () => {
    expect(bumpFormValues({ suggested_version: null, suggested_notes: null, current_version: "최신판" }))
      .toEqual({ data_version: "최신판", version_notes: "" })
  })
})
