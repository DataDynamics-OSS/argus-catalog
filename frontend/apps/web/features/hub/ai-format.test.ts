import { describe, expect, it } from "vitest"

import type { HubAiCard } from "./ai-api"
import { aiCardHref, aiCardStats, aiListHref, aiStatusBadge, parseAiList, switchAiTab, toggleAiFilter } from "./ai-format"

const card = (over: Partial<HubAiCard>): HubAiCard => ({
  kind: "mlflow", id: 1, name: "demand", display_name: null, description: null, owner: null, department: null, category: null,
  status: "active", stage: null, framework: null, license: null, latest_version: null, versions: 0, downloads: 0, tools: 0,
  resources: 0, data_access: 0, risk_tier: null, autonomy_level: null, transports: [], tags: [], updated_at: null, ...over,
})

describe("주소 상태", () => {
  it("읽고 다시 만들면 같다 — 기본값은 주소에서 빠진다", () => {
    const s = parseAiList(new URLSearchParams("tab=mlflow&q=수요&stage=PRODUCTION,STAGING&sort=name&page=2&bogus=1"))
    expect(s).toEqual({ tab: "mlflow", q: "수요", sort: "name", page: 2, filters: { stage: ["PRODUCTION", "STAGING"] } })
    expect(parseAiList(new URLSearchParams(aiListHref(s).split("?")[1]))).toEqual(s)
    expect(aiListHref({ tab: "all", sort: "updated", page: 1 })).toBe("/portal/ai")
    expect(parseAiList(new URLSearchParams("tab=x&sort=y")).tab).toBe("all")
  })

  it("탭을 바꾸면 그 탭에 뜻 없는 필터는 지운다", () => {
    const s = parseAiList(new URLSearchParams("stage=PRODUCTION&dept=AI랩&risk=high&page=3"))
    expect(switchAiTab(s, "agent").filters).toEqual({ dept: ["AI랩"], risk: ["high"] })
    expect(switchAiTab(s, "agent").page).toBe(1)
    expect(switchAiTab(s, "all").filters).toEqual(s.filters)
  })

  it("필터 고르기 · 풀기", () => {
    const s = parseAiList(new URLSearchParams("dept=A"))
    expect(toggleAiFilter(s, "dept", "B").filters.dept).toEqual(["A", "B"])
    expect(toggleAiFilter(s, "dept", "A").filters).toEqual({})
  })
})

describe("카드", () => {
  it("종류별 상세 주소", () => {
    expect(aiCardHref({ kind: "oci", name: "a/b" })).toBe("/portal/oci-models/a%2Fb")
    expect(aiCardHref({ kind: "mcp", name: "x" })).toBe("/portal/mcp-servers/x")
  })
  it("상태 배지 — MLflow 는 단계", () => {
    expect(aiStatusBadge(card({ stage: "PRODUCTION" }))).toEqual({ label: "Production", tone: "good" })
    expect(aiStatusBadge(card({}))).toBeNull()
    expect(aiStatusBadge(card({ kind: "agent", status: "deprecated" }))).toEqual({ label: "지원 종료 예정", tone: "warn" })
  })
  it("숫자 줄", () => {
    expect(aiCardStats(card({ versions: 12, downloads: 214, latest_version: "12", framework: "XGBoost" })))
      .toEqual({ line1: "버전 12 · 내려받기 214", line2: "최신 v12 · XGBoost" })
    expect(aiCardStats(card({ kind: "mcp", tools: 8, resources: 4, latest_version: "v0.1.0", transports: ["stdio"] })))
      .toEqual({ line1: "도구 8개 · 리소스 4종", line2: "최신 v0.1.0 · stdio" })
  })
})
