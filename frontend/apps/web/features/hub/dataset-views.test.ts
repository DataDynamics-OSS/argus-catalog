import { describe, expect, it } from "vitest"

import { changeText } from "./dataset-views"

describe("스키마 변경 한 줄", () => {
  it("추가 · 삭제 · 변경", () => {
    expect(changeText({ type: "ADD", field: "amt", before: null, after: { field_type: "NUMBER" } })).toBe("amt (NUMBER)")
    expect(changeText({ type: "DROP", field: "old", before: { field_type: "STRING" }, after: null })).toBe("old")
    expect(changeText({ type: "MODIFY", field: "qty", before: { field_type: "INT", nullable: "true" }, after: { field_type: "BIGINT", nullable: "true" } }))
      .toBe("qty: 타입 INT → BIGINT")
    expect(changeText({ type: "MODIFY", field: "id", before: { native_type: "INT", is_indexed: "false" }, after: { native_type: "int", is_indexed: "true" } }))
      .toBe("id: 인덱스 아니오 → 예")
    expect(changeText({ type: "MODIFY", field: "x", before: { native_type: "INT" }, after: { native_type: "int" } })).toBe("x: 표기만 바뀜")
  })
})
