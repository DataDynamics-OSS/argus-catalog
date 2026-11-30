/**
 * AI 모델·에이전트 목록 API — GET /api/v1/hub/ai/search(TODO-UI-006).
 */

import { authFetch, throwOnError } from "@/features/auth/auth-fetch"

import type { AiFacetKey, AiListState } from "./ai-format"

export type AiKind = "mlflow" | "oci" | "agent" | "mcp"

export type HubAiCard = {
  kind: AiKind
  id: number
  name: string
  display_name: string | null
  description: string | null
  owner: string | null
  department: string | null
  category: string | null
  status: string
  stage: string | null
  framework: string | null
  license: string | null
  latest_version: string | null
  versions: number
  downloads: number
  tools: number
  resources: number
  data_access: number
  risk_tier: string | null
  autonomy_level: string | null
  transports: string[]
  tags: string[]
  updated_at: string | null
}

export type HubAiSearch = {
  tab: "all" | AiKind
  sort: string
  page: number
  page_size: number
  kinds: AiKind[]
  counts: Record<string, number>
  total: number
  items: HubAiCard[]
  facets: Partial<Record<AiFacetKey, { value: string; count: number }[]>>
}

export async function fetchHubAi(s: AiListState, pageSize: number): Promise<HubAiSearch> {
  const sp = new URLSearchParams({ tab: s.tab, sort: s.sort, page: String(s.page), page_size: String(pageSize) })
  if (s.q) sp.set("q", s.q)
  for (const [k, v] of Object.entries(s.filters)) if (v.length) sp.set(k, v.join(","))
  const res = await authFetch(`/api/v1/hub/ai/search?${sp}`)
  if (!res.ok) await throwOnError(res, "AI 모델 · 에이전트 목록을 불러오지 못했습니다.")
  return res.json()
}
