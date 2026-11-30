import { describe, expect, it } from "vitest"

import { changedSettings, formError, toForm, type QualitySettings } from "./quality-settings-form"

const saved: QualitySettings = {
  source_timezone: "Asia/Seoul", default_yn_values: ["Y", "N"], default_date_format: "YYYYMMDD", job_run_retention_days: 365,
}

describe("설정 › 데이터 품질", () => {
  it("바뀐 항목만 보낸다", () => {
    expect(changedSettings(saved, toForm(saved))).toEqual({})
    const form = { ...toForm(saved), ynValues: [" Y", "N", "Y", ""], dateFormat: "yyyy-mm-dd ", retentionDays: "0" }
    expect(changedSettings(saved, form)).toEqual({ default_date_format: "YYYY-MM-DD", job_run_retention_days: 0 })
    expect(changedSettings(saved, { ...toForm(saved), ynValues: ["1", "0"] })).toEqual({ default_yn_values: ["1", "0"] })
  })

  it("저장할 수 없는 이유", () => {
    expect(formError(toForm(saved))).toBeNull()
    expect(formError({ ...toForm(saved), ynValues: [" "] })).toMatch(/여부 값/)
    expect(formError({ ...toForm(saved), timezone: "" })).toMatch(/시간대/)
    expect(formError({ ...toForm(saved), dateFormat: " " })).toMatch(/날짜 형식/)
    for (const bad of ["-1", "1.5", "abc", "3651", ""]) {
      expect(formError({ ...toForm(saved), retentionDays: bad })).toMatch(/보존 기간/)
    }
    expect(formError({ ...toForm(saved), retentionDays: "3650" })).toBeNull()
  })
})
