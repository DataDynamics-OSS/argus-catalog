/**
 * 데이터 허브 홈이 쓰는 조회 — 관리 콘솔 대시보드와 같은 카탈로그 통계(GET /catalog/stats)의 일부.
 */

import { authFetch, throwOnError } from "@/features/auth/auth-fetch"

export type HubRecentDataset = {
  id: number
  name: string
  datasource_name: string
  datasource_type: string
  summary: string | null
  description: string | null
  status: string
  updated_at: string
}

export type HubCatalogStats = {
  total_datasets: number
  total_datasources: number
  total_tags: number
  total_glossary_terms: number
  total_owners: number
  recent_datasets: HubRecentDataset[]
}

export async function fetchHubStats(): Promise<HubCatalogStats> {
  const res = await authFetch("/api/v1/catalog/stats")
  if (!res.ok) await throwOnError(res, "카탈로그 통계를 불러오지 못했습니다.")
  return res.json()
}

// ---------------------------------------------------------------------------
// 데이터 목록 검색(GET /hub/search) — 목업 01 의 검색 조건 · 탭 건수 · 정렬 · 카드(TODO-UI-003)
// ---------------------------------------------------------------------------

export type HubTab = "all" | "dataset" | "api" | "model" | "agent"
export type HubSort = "relevance" | "views" | "updated" | "rating"

export type HubDatasetItem = {
  id: number
  name: string
  display_name: string | null
  summary: string | null
  description: string | null
  datasource_name: string
  datasource_type: string
  catalog_name: string | null
  format: string | null
  categories: string[]
  /** 분류 — 체계 이름과 최상위부터 이 분류까지의 경로 */
  category_refs: HubCategoryRef[]
  org_name: string | null
  tags: string[]
  view_count: number
  request_count: number
  rating_avg: number | null
  rating_count: number
  ai_ready: boolean
  schema_field_count: number
  updated_at: string
  score: number | null
}

export type HubAssetKind = "api" | "mlflow" | "oci" | "agent" | "mcp"

export type HubAssetItem = {
  kind: HubAssetKind
  id: number
  name: string
  display_name: string | null
  description: string | null
  format: string | null
  category: string | null
  org_name: string | null
  owner: string | null
  status: string
  tags: string[]
  updated_at: string | null
}

export type HubSection<T> = { total: number; items: T[] }

export type HubSearchResponse = {
  query: string
  tab: HubTab
  sort: HubSort
  page: number
  page_size: number
  counts: Record<HubTab, number>
  datasets: HubSection<HubDatasetItem>
  apis: HubSection<HubAssetItem>
  models: HubSection<HubAssetItem>
  agents: HubSection<HubAssetItem>
  provider: string | null
}

export type HubSearchParams = {
  q?: string
  tab: HubTab
  sort: HubSort
  page: number
  pageSize: number
  types?: string[]
  categories?: string[]
  platforms?: string[]
  formats?: string[]
  orgs?: string[]
  aiReady?: boolean
}

export async function fetchHubSearch(p: HubSearchParams): Promise<HubSearchResponse> {
  const sp = new URLSearchParams({ tab: p.tab, sort: p.sort, page: String(p.page), page_size: String(p.pageSize) })
  if (p.q?.trim()) sp.set("q", p.q.trim())
  const multi: [string, string[] | undefined][] = [
    ["types", p.types], ["category", p.categories], ["platform", p.platforms], ["format", p.formats], ["org", p.orgs],
  ]
  for (const [k, v] of multi) if (v?.length) sp.set(k, v.join(","))
  if (p.aiReady) sp.set("ai_ready", "true")
  const res = await authFetch(`/api/v1/hub/search?${sp}`)
  if (!res.ok) await throwOnError(res, "검색하지 못했습니다.")
  return res.json()
}

export type HubFacetValue = { value: string; label: string; count: number }
export type HubCategoryRef = { id: number; taxonomy_id: number; taxonomy: string; path: string[]; path_ids: number[] }
/** count 는 하위 분류까지 합친 데이터셋 수 */
export type HubFacetCategory = { id: number; name: string; parent_id: number | null; count: number; description?: string | null }
export type HubFacetTaxonomy = { id: number; name: string; categories: HubFacetCategory[] }
export type HubFacets = {
  taxonomies: HubFacetTaxonomy[]
  platforms: HubFacetValue[]
  formats: HubFacetValue[]
  orgs: { id: number; name: string; parent_id: number | null }[]
  /** 분류가 하나도 없는 데이터셋 수 · 데이터셋 전체 수 */
  uncategorized: number
  dataset_total: number
}

export async function fetchHubFacets(): Promise<HubFacets> {
  const res = await authFetch("/api/v1/hub/search/facets")
  if (!res.ok) await throwOnError(res, "검색 조건을 불러오지 못했습니다.")
  return res.json()
}

/** 데이터셋 상세를 열었음을 알린다(조회수). 실패해도 화면에는 영향이 없다. */
export function recordDatasetView(id: number): void {
  authFetch(`/api/v1/hub/datasets/${id}/view`, { method: "POST" }).catch(() => undefined)
}
