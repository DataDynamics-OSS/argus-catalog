import { describe, expect, it } from "vitest"

import { parseSampleCsv, unescapeDelimiter } from "./sample-csv"

describe("포털 샘플 CSV 읽기", () => {
  it("기본값 — 쉼표 · 머리글", () => {
    expect(parseSampleCsv("a,b\r\n1,2\n3,4\n", null)).toEqual({ columns: ["a", "b"], rows: [["1", "2"], ["3", "4"]] })
  })
  it("이스케이프 구분자 · 머리글 없음", () => {
    expect(unescapeDelimiter("\\x1f")).toBe("\x1f")
    expect(parseSampleCsv("1\x1f2\n", { delimiter_mode: "escape", delimiter_input: "\\x1f", has_header: false }))
      .toEqual({ columns: ["컬럼 1", "컬럼 2"], rows: [["1", "2"]] })
  })
  it("직접 입력 구분자와 인용 부호", () => {
    expect(parseSampleCsv('n|v\n"a|b"|1\n', { delimiter_mode: "custom", delimiter_input: "|", quote_char: '"' }).rows)
      .toEqual([["a|b", "1"]])
  })
})
