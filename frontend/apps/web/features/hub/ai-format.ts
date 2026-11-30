/**
 * AI 모델·에이전트 목록의 표시 규칙과 주소 상태(TODO-UI-006, 목업 05).
 */

import type { AiKind, HubAiCard } from "./ai-api"
import { type BadgeTone, hubAgentHref, hubMcpHref, hubModelHref, hubOciModelHref } from "./format"
import { HUB_AI_PATH } from "./menu"

export const AI_TABS = ["all", "mlflow", "oci", "agent", "mcp"] as const
export type AiTab = (typeof AI_TABS)[number]
export const AI_SORTS = ["updated", "name", "downloads"] as const
export type AiSort = (typeof AI_SORTS)[number]

export const AI_FACETS = ["dept", "category", "stage", "status", "framework", "license", "risk", "autonomy"] as const
export type AiFacetKey = (typeof AI_FACETS)[number]

export const AI_TAB_LABEL: Record<AiTab, string> = {
  all: "전체", mlflow: "MLflow 모델", oci: "OCI 모델", agent: "AI Agent", mcp: "MCP Server",
}

export const AI_SORT_LABEL: Record<AiSort, string> = { updated: "최신순", name: "이름순", downloads: "내려받기순" }

export const AI_FACET_LABEL: Record<AiFacetKey, string> = {
  dept: "소유 부서", category: "분류", stage: "단계", status: "상태", framework: "프레임워크", license: "라이선스",
  risk: "위험 등급", autonomy: "자율 수준",
}

export const AI_FACET_HELP: Record<AiFacetKey, string> = {
  dept: "AI Agent · MCP 는 적힌 소유 부서, 모델은 소유자의 사용자 부서",
  category: "AI Agent · MCP 의 분류, OCI 모델의 작업(task)",
  stage: "MLflow 모델 최신 버전의 단계",
  status: "OCI 모델 · AI Agent · MCP 서버의 상태",
  framework: "모델 카드 · 등록 정보의 프레임워크",
  license: "모델 카드 · 등록 정보의 라이선스",
  risk: "AI Agent 위험 등급 — 업무에 미치는 영향의 크기",
  autonomy: "AI Agent 자율 수준 — 사람 승인 없이 실행하는 정도",
}

const VALUE_LABEL: Partial<Record<AiFacetKey, Record<string, string>>> = {
  stage: { PRODUCTION: "Production", STAGING: "Staging", NONE: "None", ARCHIVED: "Archived" },
  status: {
    active: "운영 중", deprecated: "지원 종료 예정", draft: "초안", review: "검토 중", approved: "승인", production: "운영",
  },
  risk: { minimal: "최소", limited: "제한", high: "고위험", prohibited: "금지" },
  autonomy: { advisory: "제안만", supervised: "사람 승인 후 실행", autonomous: "자율 실행" },
}

export function facetValueLabel(key: AiFacetKey, value: string): string {
  return VALUE_LABEL[key]?.[value] ?? value
}

export const KIND_LABEL: Record<AiKind, string> = { mlflow: "MLflow 모델", oci: "OCI 모델", agent: "AI Agent", mcp: "MCP Server" }

/** 카드 머리 색 · 배지 — 목업 05: 모델 보라, OCI 파랑, Agent 초록, MCP 노랑. */
export const KIND_TONE: Record<AiKind, { head: string; text: string; badge: BadgeTone }> = {
  mlflow: { head: "bg-[#f3e8fb]", text: "text-[#5b1f84]", badge: "model" },
  oci: { head: "bg-[#e9f0fb]", text: "text-[#063a74]", badge: "model" },
  agent: { head: "bg-[#e9f7ec]", text: "text-[#1b5e20]", badge: "data" },
  mcp: { head: "bg-[#fff6dc]", text: "text-[#7a5400]", badge: "api" },
}

export function aiCardHref(c: Pick<HubAiCard, "kind" | "name">): string {
  switch (c.kind) {
    case "mlflow": return hubModelHref(c.name)
    case "oci": return hubOciModelHref(c.name)
    case "agent": return hubAgentHref(c.name)
    case "mcp": return hubMcpHref(c.name)
  }
}

/** 상태 배지 — 단계(MLflow)나 상태. 색은 운영 초록 · 준비 주황 · 그 밖 회색. */
export function aiStatusBadge(c: HubAiCard): { label: string; tone: "good" | "warn" | "muted" } | null {
  if (c.kind === "mlflow") {
    if (!c.stage) return null
    return { label: facetValueLabel("stage", c.stage), tone: c.stage === "PRODUCTION" ? "good" : c.stage === "STAGING" ? "warn" : "muted" }
  }
  const label = facetValueLabel("status", c.status)
  const tone = c.status === "active" || c.status === "production" ? "good" : c.status === "deprecated" || c.status === "review" ? "warn" : "muted"
  return { label, tone }
}

/** 카드 숫자 줄 · 버전 줄. */
export function aiCardStats(c: HubAiCard): { line1: string; line2: string } {
  const ver = c.latest_version ? `최신 v${c.latest_version.replace(/^v/i, "")}` : "버전 없음"
  switch (c.kind) {
    case "mlflow":
    case "oci":
      return { line1: `버전 ${c.versions.toLocaleString()} · 내려받기 ${c.downloads.toLocaleString()}`, line2: [ver, c.framework].filter(Boolean).join(" · ") }
    case "agent":
      return { line1: `도구 ${c.tools}개 · 연결 데이터 ${c.data_access}건`, line2: [ver, c.framework].filter(Boolean).join(" · ") }
    case "mcp":
      return { line1: `도구 ${c.tools}개 · 리소스 ${c.resources}종`, line2: [ver, c.transports.join(", ") || null].filter(Boolean).join(" · ") }
  }
}

// ---------------------------------------------------------------------------- 주소 상태

export type AiListState = {
  tab: AiTab
  q: string
  sort: AiSort
  page: number
  filters: Partial<Record<AiFacetKey, string[]>>
}

type ParamReader = { get(name: string): string | null }

export function parseAiList(p: ParamReader): AiListState {
  const tab = (AI_TABS as readonly string[]).includes(p.get("tab") ?? "") ? (p.get("tab") as AiTab) : "all"
  const sort = (AI_SORTS as readonly string[]).includes(p.get("sort") ?? "") ? (p.get("sort") as AiSort) : "updated"
  const filters: AiListState["filters"] = {}
  for (const k of AI_FACETS) {
    const v = (p.get(k) ?? "").split(",").map((x) => x.trim()).filter(Boolean)
    if (v.length) filters[k] = v
  }
  return { tab, q: (p.get("q") ?? "").trim(), sort, page: Math.max(1, Number(p.get("page")) || 1), filters }
}

export function aiListHref(s: Partial<AiListState>): string {
  const sp = new URLSearchParams()
  if (s.tab && s.tab !== "all") sp.set("tab", s.tab)
  if (s.q) sp.set("q", s.q)
  for (const k of AI_FACETS) {
    const v = s.filters?.[k]
    if (v?.length) sp.set(k, v.join(","))
  }
  if (s.sort && s.sort !== "updated") sp.set("sort", s.sort)
  if (s.page && s.page > 1) sp.set("page", String(s.page))
  const q = sp.toString()
  return q ? `${HUB_AI_PATH}?${q}` : HUB_AI_PATH
}

/** 탭을 바꿀 때 — 새 탭에서 뜻 없는 필터는 지운다(쪽은 처음으로). */
export const FACET_KINDS: Record<AiFacetKey, readonly AiKind[]> = {
  dept: ["mlflow", "oci", "agent", "mcp"], category: ["mlflow", "oci", "agent", "mcp"], stage: ["mlflow"],
  status: ["oci", "agent", "mcp"], framework: ["mlflow", "oci", "agent", "mcp"], license: ["mlflow", "oci", "mcp"],
  risk: ["agent"], autonomy: ["agent"],
}

export function switchAiTab(s: AiListState, tab: AiTab): AiListState {
  const filters: AiListState["filters"] = {}
  for (const [k, v] of Object.entries(s.filters) as [AiFacetKey, string[]][]) {
    if (tab === "all" || FACET_KINDS[k].includes(tab)) filters[k] = v
  }
  return { ...s, tab, filters, page: 1 }
}

export function toggleAiFilter(s: AiListState, key: AiFacetKey, value: string): AiListState {
  const cur = s.filters[key] ?? []
  const next = cur.includes(value) ? cur.filter((v) => v !== value) : [...cur, value]
  const filters = { ...s.filters }
  if (next.length) filters[key] = next
  else delete filters[key]
  return { ...s, filters, page: 1 }
}
