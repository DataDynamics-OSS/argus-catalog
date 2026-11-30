import { describe, expect, it } from "vitest"

import { qualityJobsHref, qualityTabOf, switchTabQuery } from "@/features/quality/links"

describe("데이터 품질 탭 이동", () => {
  const q = (s: string) => new URLSearchParams(s)

  it("탭 — 모르는 값은 실행 현황", () => {
    expect(qualityTabOf(q("tab=report"))).toBe("report")
    expect(qualityTabOf(q("tab=nope"))).toBe("runs")
    expect(qualityTabOf(q("status=ACTIVE"))).toBe("runs")
  })

  it("떠난 탭의 조건을 기억했다가 돌아오면 되살린다", () => {
    const first = switchTabQuery(q("status=ACTIVE&period=7d"), "jobs", {})
    expect(first.query).toBe("tab=jobs")
    const back = switchTabQuery(q(first.query), "runs", first.saved)
    expect(back.query).toBe("status=ACTIVE&period=7d")
  })

  it("작업 이력 ↔ 리포트는 고른 작업을 이어 가고, 다른 작업이면 회차는 버린다", () => {
    const toReport = switchTabQuery(q("tab=history&job=3"), "report", {})
    expect(toReport.query).toBe("tab=report&job=3")
    // 리포트에서 회차를 보다가 작업 이력으로 — 작업은 그대로
    const toHistory = switchTabQuery(q("tab=report&job=3&run=9"), "history", toReport.saved)
    expect(toHistory.query).toBe("tab=history&job=3")
    // 작업 이력에서 다른 작업을 골라 리포트로 — 예전 회차(run=9)는 다른 작업의 것이라 뺀다
    const again = switchTabQuery(q("tab=history&job=5"), "report", toHistory.saved)
    expect(again.query).toBe("tab=report&job=5")
    // 같은 작업이면 회차를 되살린다
    const same = switchTabQuery(q("tab=history&job=3"), "report", toHistory.saved)
    expect(same.query).toBe("tab=report&job=3&run=9")
  })

  it("작업 수정 창 주소는 한 번만 — 되살리지 않는다", () => {
    expect(qualityJobsHref(4)).toBe("/console/quality-runs?tab=jobs&edit=4")
    expect(qualityJobsHref()).toBe("/console/quality-runs?tab=jobs")
    const out = switchTabQuery(q("tab=jobs&edit=4"), "definitions", {})
    expect(out.saved.jobs).toBe("")
  })
})
