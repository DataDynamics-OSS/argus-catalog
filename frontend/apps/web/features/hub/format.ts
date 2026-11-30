/**
 * 데이터 허브 화면의 작은 표시 규칙 — 형식 배지 색, 날짜, 링크.
 */

import { HUB_AGENTS_PATH, HUB_APIS_PATH, HUB_DATASETS_PATH, HUB_GLOSSARY_PATH, HUB_MCP_PATH, HUB_MODELS_PATH, HUB_OCI_MODELS_PATH } from "./menu"

export type BadgeTone = "data" | "api" | "model" | "plain"

/** 공공데이터포털처럼 형식 배지 색을 나눈다 — 데이터(초록) · API(파랑) · 모델(보라). */
export const BADGE_CLASS: Record<BadgeTone, string> = {
  data: "bg-[#e8f5e9] text-[#1b5e20]",
  api: "bg-[#e6eefb] text-[#063a74]",
  model: "bg-[#f3e8fb] text-[#5b1f84]",
  plain: "bg-[#eef0f2] text-[#33363d]",
}

/** 날짜만(YYYY-MM-DD, 브라우저 시간대). 잘못된 값은 빈 문자열. */
export function ymd(value: string | Date | null | undefined): string {
  if (!value) return ""
  const d = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(d.getTime())) return ""
  const p = (n: number) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

export function hubDatasetHref(id: number): string {
  return `${HUB_DATASETS_PATH}/${id}`
}

export function hubAgentHref(name: string): string {
  return `${HUB_AGENTS_PATH}/${encodeURIComponent(name)}`
}

export function hubMcpHref(name: string): string {
  return `${HUB_MCP_PATH}/${encodeURIComponent(name)}`
}

export function hubModelHref(name: string): string {
  return `${HUB_MODELS_PATH}/${encodeURIComponent(name)}`
}

export function hubOciModelHref(name: string): string {
  return `${HUB_OCI_MODELS_PATH}/${encodeURIComponent(name)}`
}

/** 데이터 목록 조건 — 검색어 · 탭 · 검색 조건 · 정렬 · 쪽(목업 01). 조건은 여러 값을 쉼표로. */
export type HubListState = {
  q?: string
  /** all · dataset · api · model · agent */
  tab?: string
  page?: number
  sort?: string
  /** 분류 id(하위 분류 포함) */
  cat?: string[]
  /** 자산 유형(dataset · api · model · agent) */
  type?: string[]
  /** 데이터 소스 유형(mysql · hive …) */
  pf?: string[]
  /** 형식(TABLE · VIEW · CSV · REST …) */
  fmt?: string[]
  /** 소유 부서(조직 id) */
  org?: string[]
  /** AI-Ready 충족만 */
  ai?: boolean
}

const LIST_KEYS = ["cat", "type", "pf", "fmt", "org"] as const
export type HubListFilterKey = (typeof LIST_KEYS)[number]

/** 데이터 목록 주소 — 조건을 주소에 남긴다. 기본값은 빼서 짧게. */
export function hubListHref(state: HubListState): string {
  const sp = new URLSearchParams()
  if (state.q?.trim()) sp.set("q", state.q.trim())
  if (state.tab && state.tab !== "all") sp.set("tab", state.tab)
  for (const k of LIST_KEYS) if (state[k]?.length) sp.set(k, state[k]!.join(","))
  if (state.ai) sp.set("ai", "1")
  if (state.sort && state.sort !== "relevance") sp.set("sort", state.sort)
  if (state.page && state.page > 1) sp.set("page", String(state.page))
  const qs = sp.toString()
  return qs ? `${HUB_DATASETS_PATH}?${qs}` : HUB_DATASETS_PATH
}

type ParamReader = { get(name: string): string | null }

const csv = (v: string | null): string[] => (v ?? "").split(",").map((x) => x.trim()).filter(Boolean)

/** 주소 → 목록 조건. 알 수 없는 탭 · 정렬 · 쪽은 기본값으로. */
export function parseHubList(params: ParamReader, tabs: readonly string[], sorts: readonly string[]): Required<HubListState> {
  const tab = params.get("tab") ?? "all"
  const sort = params.get("sort") ?? "relevance"
  const page = Number(params.get("page") ?? "1")
  return {
    q: params.get("q") ?? "",
    tab: tabs.includes(tab) ? tab : "all",
    page: Number.isInteger(page) && page > 0 ? page : 1,
    sort: sorts.includes(sort) ? sort : "relevance",
    cat: csv(params.get("cat")),
    type: csv(params.get("type")),
    pf: csv(params.get("pf")),
    fmt: csv(params.get("fmt")),
    org: csv(params.get("org")),
    ai: params.get("ai") === "1",
  }
}

/** 검색 조건이 하나라도 있나(검색어 · 탭 · 정렬은 빼고). */
export function hasHubFilter(s: HubListState): boolean {
  return LIST_KEYS.some((k) => (s[k]?.length ?? 0) > 0) || !!s.ai
}

/** 페이지 번호 묶음 — 현재 쪽을 가운데 두고 최대 5개. */
export function pageWindow(page: number, totalPages: number, size = 5): number[] {
  if (totalPages <= 0) return []
  const half = Math.floor(size / 2)
  let start = Math.max(1, page - half)
  const end = Math.min(totalPages, start + size - 1)
  start = Math.max(1, end - size + 1)
  return Array.from({ length: end - start + 1 }, (_, i) => start + i)
}

/** 사용자 포털 용어 상세(TODO-UI-003). */
export function hubGlossaryHref(id: number): string {
  return `${HUB_GLOSSARY_PATH}/${id}`
}

/** 사용자 포털 오픈 API 상세(TODO-UI-003). */
export function hubApiHref(name: string): string {
  return `${HUB_APIS_PATH}/${encodeURIComponent(name)}`
}

export type HubApiListState = {
  q?: string
  /** 게시(published, 기본) · 사용 중단(deprecated) */
  status?: string
  protocol?: string
  category?: string
  sort?: string
  page?: number
}

export const HUB_API_STATUSES = ["published", "deprecated"] as const
export const HUB_API_SORTS = ["updated", "name"] as const

/** 오픈 API 목록 주소 — 기본값(게시 · 최신순 · 1쪽)은 빼서 짧게. */
export function hubApiListHref(state: HubApiListState): string {
  const sp = new URLSearchParams()
  if (state.q?.trim()) sp.set("q", state.q.trim())
  if (state.status && state.status !== "published") sp.set("status", state.status)
  if (state.protocol) sp.set("protocol", state.protocol)
  if (state.category) sp.set("category", state.category)
  if (state.sort && state.sort !== "updated") sp.set("sort", state.sort)
  if (state.page && state.page > 1) sp.set("page", String(state.page))
  const qs = sp.toString()
  return qs ? `${HUB_APIS_PATH}?${qs}` : HUB_APIS_PATH
}

/** 주소 → 오픈 API 목록 조건. 포털에는 초안 · 폐기 API 를 보이지 않으므로 알 수 없는 상태는 게시로. */
export function parseHubApiList(params: ParamReader): Required<HubApiListState> {
  const status = params.get("status") ?? ""
  const sort = params.get("sort") ?? ""
  const page = Number(params.get("page") ?? "1")
  return {
    q: params.get("q") ?? "",
    status: (HUB_API_STATUSES as readonly string[]).includes(status) ? status : "published",
    protocol: params.get("protocol") ?? "",
    category: params.get("category") ?? "",
    sort: (HUB_API_SORTS as readonly string[]).includes(sort) ? sort : "updated",
    page: Number.isInteger(page) && page > 0 ? page : 1,
  }
}
