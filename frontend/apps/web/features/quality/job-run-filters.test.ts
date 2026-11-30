import { describe, expect, it } from "vitest"

import { dayRange, JOB_RUN_STATUS_FILTERS, reportFileName, startedFromOf, statusesOf } from "./job-run-filters"
import { QUALITY_JOB_RUN_STATUS_LABEL } from "./format"

describe("작업 이력 거르기", () => {
  it("상태 거르기는 서버 상태로 바뀐다", () => {
    expect(statusesOf("all")).toEqual([])
    expect(statusesOf("problem")).toEqual(["PARTIAL", "FAILED"])
    expect(statusesOf("FAILED")).toEqual(["FAILED"])
    expect(statusesOf("nope")).toEqual([])
  })

  it("상태 하나짜리 거르기는 모든 상태를 덮고 라벨이 화면과 같다", () => {
    const single = JOB_RUN_STATUS_FILTERS.filter((f) => f.statuses.length === 1)
    expect(single.map((f) => f.value).sort()).toEqual(Object.keys(QUALITY_JOB_RUN_STATUS_LABEL).sort())
    for (const f of single) expect(f.label).toBe(QUALITY_JOB_RUN_STATUS_LABEL[f.statuses[0]!])
  })

  it("기간은 지금부터 거슬러 올라간 시작 시각", () => {
    const now = new Date("2026-11-21T12:00:00Z")
    expect(startedFromOf("24h", now)).toBe("2026-11-20T12:00:00.000Z")
    expect(startedFromOf("7d", now)).toBe("2026-11-14T12:00:00.000Z")
    expect(startedFromOf("all", now)).toBeUndefined()
    expect(startedFromOf("x", now)).toBeUndefined()
  })

  it("건너뜀 가리기 — 전체면 건너뜀만 빼고, 건너뜀만 고르면 고른 대로(TODO-094)", () => {
    expect(statusesOf("all", true)).toEqual(["RUNNING", "SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"])
    expect(statusesOf("problem", true)).toEqual(["PARTIAL", "FAILED"])
    expect(statusesOf("SKIPPED", true)).toEqual(["SKIPPED"])
    expect(statusesOf("all", false)).toEqual([])
  })

  it("날짜 하나는 그날 0시부터 다음 날 0시까지(브라우저 시간대, TODO-093)", () => {
    const r = dayRange("2026-11-21")!
    expect(new Date(r.from).getTime()).toBe(new Date(2026, 10, 21).getTime())
    expect(new Date(r.to).getTime() - new Date(r.from).getTime()).toBeGreaterThanOrEqual(23 * 3600_000)
    expect(new Date(r.to).getDate()).toBe(22)
    expect(dayRange("2026-02-30")).toBeNull()
    expect(dayRange("")).toBeNull()
    expect(dayRange("21/11/2026")).toBeNull()
  })

  it("리포트 파일 이름", () => {
    expect(reportFileName(7, "pdf")).toBe("quality-report-7.pdf")
  })
})
