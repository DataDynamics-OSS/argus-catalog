import { describe, expect, it } from "vitest"

import {
  closeOpenFence, findSqlValidation, formatAnswerTime, isNumericCell, normalizeSql, numericColumns, sqlBadgeText,
  sqlCheckSummary, turnSources, type HastNode,
} from "./answer-format"
import type { ToolCall } from "./use-assistant-stream"

describe("closeOpenFence (TODO-AST-007)", () => {
  it("닫히지 않은 펜스만 임시로 닫는다", () => {
    expect(closeOpenFence("설명\n```sql\nSELECT 1")).toBe("설명\n```sql\nSELECT 1\n```")
    expect(closeOpenFence("```sql\nSELECT 1\n")).toBe("```sql\nSELECT 1\n```")
    expect(closeOpenFence("```\na\n```\n끝")).toBe("```\na\n```\n끝")
    expect(closeOpenFence("~~~~\n```\n안쪽")).toBe("~~~~\n```\n안쪽\n~~~~")   // 안쪽 ``` 는 닫는 펜스가 아니다
    expect(closeOpenFence("`인라인` 코드")).toBe("`인라인` 코드")
  })
})

describe("표 숫자 열 (TODO-AST-002)", () => {
  it("숫자 칸을 알아본다", () => {
    for (const v of ["1", "-3", "1,234", "12.5", "98%", "+0.1"]) expect(isNumericCell(v)).toBe(true)
    for (const v of ["", "abc", "1,23", "2026-11-21", "v1.2", "1 2"]) expect(isNumericCell(v)).toBe(false)
  })

  const cell = (tag: string, text: string): HastNode => ({ type: "element", tagName: tag, children: [{ type: "text", value: text }] })
  const row = (tag: string, ...texts: string[]): HastNode => ({ type: "element", tagName: "tr", children: texts.map((t) => cell(tag, t)) })

  it("본문이 모두 숫자인 열(빈 칸 제외)만 — 머리글은 보지 않는다", () => {
    const table: HastNode = {
      type: "element", tagName: "table", children: [
        { type: "element", tagName: "thead", children: [row("th", "이름", "건수", "비율", "비고")] },
        { type: "element", tagName: "tbody", children: [row("td", "a", "1,200", "10%", ""), row("td", "b", "3", "", "x")] },
      ],
    }
    expect(numericColumns(table)).toEqual([2, 3])
    expect(numericColumns(undefined)).toEqual([])
  })
})

const call = (name: string, args: Record<string, unknown>, result: unknown): ToolCall => ({ id: name + JSON.stringify(args), name, args, result })

describe("참고한 데이터셋 (TODO-AST-005)", () => {
  it("이 답변의 도구 결과에서 중복 없이 나온 순서대로", () => {
    expect(turnSources([
      call("search_datasets", { query: "x" }, { datasets: [{ id: 2, name: "orders" }, { id: 3, name: "customers" }] }),
      call("get_dataset_detail", { id: 2 }, { id: 2, name: "orders" }),
      call("validate_sql", { sql: "select 1" }, { valid: true }),
    ])).toEqual([{ id: 2, name: "orders" }, { id: 3, name: "customers" }])
  })
})

describe("SQL 검증 결과 (TODO-AST-006)", () => {
  it("공백 · 대소문자 · 끝 세미콜론을 무시하고 같은 SQL 의 마지막 결과", () => {
    expect(normalizeSql("SELECT  *\n FROM t ;")).toBe("select * from t")
    const calls = [
      call("validate_sql", { sql: "SELECT * FROM t; DROP TABLE t" }, { valid: false, reason: "다중 문장(;)은 허용되지 않습니다" }),
      call("validate_sql", { sql: "select *\nfrom t" }, { valid: false, reason: "첫 시도" }),
      call("validate_sql", { sql: "SELECT * FROM t;" }, { valid: true, reason: "통과" }),
    ]
    expect(findSqlValidation(calls, "SELECT *\n  FROM t")).toEqual({ valid: true, reason: "통과", catalogChecked: false, missing: [] })
    expect(findSqlValidation(calls, "SELECT * FROM t; DROP TABLE t"))
      .toEqual({ valid: false, reason: "다중 문장(;)은 허용되지 않습니다", catalogChecked: false, missing: [] })
    expect(findSqlValidation(calls, "SELECT 2")).toBeNull()
    expect(findSqlValidation([call("validate_sql", { sql: "select 1" }, undefined)], "select 1")).toBeNull()   // 아직 실행 중
  })
})

describe("SQL 카탈로그 대조 배지 (TODO-038)", () => {
  const call = (sql: string, result: Record<string, unknown>): ToolCall => ({ id: sql, name: "validate_sql", args: { sql }, result })

  it("없는 테이블 · 컬럼을 이름으로 모은다 — 한정자 없는 컬럼은 컬럼만", () => {
    const r = { valid: false, reason: "카탈로그에 없는 …", catalog_checked: true,
      missing_tables: ["sales.ghost"], missing_columns: [{ table: "sales.orders", column: "memo" }, { table: null, column: "x" }] }
    expect(sqlCheckSummary(r)).toEqual({
      missingTables: ["sales.ghost"], missingColumns: ["sales.orders.memo", "x"], missing: ["sales.ghost", "sales.orders.memo", "x"] })
    const check = findSqlValidation([call("SELECT memo FROM sales.orders", r)], "select memo from sales.orders")!
    expect(check.catalogChecked).toBe(true)
    expect(sqlBadgeText(check)).toBe("카탈로그에 없는 이름 — sales.ghost, sales.orders.memo, x")
  })

  it("통과 문구는 카탈로그 대조 여부에 따라, 안전 거부는 사유", () => {
    expect(sqlBadgeText({ valid: true, reason: "통과", catalogChecked: true, missing: [] })).toBe("조회 전용 · 카탈로그 대조 통과")
    expect(sqlBadgeText({ valid: true, reason: "통과", catalogChecked: false, missing: [] })).toBe("조회 전용 검증 통과")
    expect(sqlBadgeText({ valid: false, reason: "SELECT/WITH 조회 쿼리만 허용됩니다", catalogChecked: false, missing: [] }))
      .toBe("검증 거부 — SELECT/WITH 조회 쿼리만 허용됩니다")
  })
})

describe("답변 시각 (TODO-AST-009)", () => {
  it("오늘은 시:분, 올해는 월/일, 그 밖은 연-월-일", () => {
    const now = new Date(2026, 10, 21, 15, 0).getTime()
    expect(formatAnswerTime(new Date(2026, 10, 21, 9, 5).getTime(), now)).toBe("09:05")
    expect(formatAnswerTime(new Date(2026, 2, 3, 18, 30).getTime(), now)).toBe("3/3 18:30")
    expect(formatAnswerTime(new Date(2025, 11, 31, 23, 59).getTime(), now)).toBe("2025-12-31 23:59")
  })
})
