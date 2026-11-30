import { describe, expect, it } from "vitest"

import type { BulkImportResponse } from "./api"
import { issueWhere, resultCsv } from "./bulk-import"

const resp: BulkImportResponse = {
  dry_run: false,
  catalog_id: 1,
  mode: "skip",
  summary: { created: 1, updated: 0, unchanged: 0, skipped: 0, failed: 1, warnings: 1 },
  file_warnings: [],
  results: [
    { path: "sales.orders", action: "created", dataset_id: 7, name: "orders", columns: 2, is_synced: false,
      changes: [], errors: [], warnings: [{ sheet: "데이터셋", row: 2, column: "태그", message: "없는 태그 '매출'" }] },
    { path: "bad", action: "failed", dataset_id: null, name: null, columns: 0, is_synced: false, changes: [],
      errors: [{ sheet: "컬럼", row: 5, column: "타입", message: "=HYPERLINK(\"x\")" }], warnings: [] },
  ],
}

describe("bulk-import helpers", () => {
  it("issueWhere — 시트 · 행 · 열", () => {
    expect(issueWhere({ sheet: "컬럼", row: 12, column: "타입", message: "" })).toBe("컬럼 12행 · 타입")
    expect(issueWhere({ sheet: "데이터셋", row: null, column: null, message: "" })).toBe("데이터셋")
  })

  it("resultCsv — BOM, 데이터셋별 줄, 수식 주입 방지 · 따옴표", () => {
    const csv = resultCsv(resp)
    expect(csv.startsWith("﻿경로,동작")).toBe(true)
    expect(csv).toContain("sales.orders,새로 만듦,7,경고,데이터셋,2,태그,없는 태그 '매출'")
    expect(csv).toContain(`bad,실패,,오류,컬럼,5,타입,"'=HYPERLINK(""x"")"`)
  })
})
