// 검색 결과 화면(/console/search)의 조건 ↔ URL (TODO-078).
// 결과 종류 탭 · 데이터셋 필터(데이터 소스 · 환경 · 태그) · 정렬을 모두 URL 에 담아,
// 결과를 열었다가 뒤로 가면 같은 조건으로 돌아온다. 기본값은 URL 에 쓰지 않는다.

export const SEARCH_TABS = ["all", "datasets", "glossary", "agents", "apis", "mcp"] as const
export type SearchTab = (typeof SEARCH_TABS)[number]

export const SEARCH_SORTS = ["relevance", "name", "updated"] as const
export type SearchSort = (typeof SEARCH_SORTS)[number]

export const SEARCH_SORT_LABEL: Record<SearchSort, string> = {
  relevance: "연관도순",
  name: "이름순",
  updated: "최근 수정순",
}

export type SearchState = {
  q: string
  tab: SearchTab
  /** 데이터 소스 식별자(datasource_id) */
  datasource: string
  /** 환경 코드(PROD · STAGING · DEV) */
  origin: string
  /** 태그 이름 */
  tag: string
  sort: SearchSort
}

type ParamReader = { get(name: string): string | null }

function oneOf<T extends string>(values: readonly T[], v: string | null, fallback: T): T {
  return v !== null && (values as readonly string[]).includes(v) ? (v as T) : fallback
}

/** URL 쿼리 → 조건. 모르는 탭 · 정렬 값은 기본값으로 */
export function parseSearchState(params: ParamReader): SearchState {
  return {
    q: params.get("q") ?? "",
    tab: oneOf(SEARCH_TABS, params.get("tab"), "all"),
    datasource: (params.get("ds") ?? "").trim(),
    origin: (params.get("origin") ?? "").trim(),
    tag: (params.get("tag") ?? "").trim(),
    sort: oneOf(SEARCH_SORTS, params.get("sort"), "relevance"),
  }
}

/** 조건 → `/console/search?...` — 비었거나 기본값인 조건은 빼서 주소를 짧게 둔다 */
export function searchHref(state: SearchState): string {
  const p = new URLSearchParams()
  p.set("q", state.q)
  if (state.tab !== "all") p.set("tab", state.tab)
  if (state.datasource) p.set("ds", state.datasource)
  if (state.origin) p.set("origin", state.origin)
  if (state.tag) p.set("tag", state.tag)
  if (state.sort !== "relevance") p.set("sort", state.sort)
  return `/console/search?${p.toString()}`
}

/** 데이터셋 결과를 좁히는 조건이 하나라도 있는지 */
export function hasDatasetFilter(state: SearchState): boolean {
  return Boolean(state.datasource || state.origin || state.tag)
}

/** 결과 개수 표시 — 서버 상한만큼 받았으면 더 있을 수 있어 "N+" */
export function countLabel(count: number, limit: number): string {
  return count >= limit ? `${count}+` : String(count)
}
