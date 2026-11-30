/**
 * 데이터 표준(표준 사전) 읽기 전용 조회 — 백엔드 /api/v1/standards.
 *
 * 사용자 포털(`/portal/standards`, TODO-UI-003)이 쓴다. 편집은 관리 콘솔 화면(`app/console/standards`)이 직접 부른다.
 */

import { authFetch, throwOnError } from "@/features/auth/auth-fetch"

const BASE = "/api/v1/standards"

export type StdDictionary = {
  id: number
  dict_name: string
  description: string | null
  version: string | null
  status: string
  word_count: number
  domain_count: number
  term_count: number
  code_group_count: number
  mapping_count: number
}

export type StdWord = {
  id: number
  word_name: string
  word_english: string
  word_abbr: string
  description: string | null
  /** GENERAL · SUFFIX(접미 — 분류어) · PREFIX */
  word_type: string
  /** "true" 면 금칙어 */
  is_forbidden: string
  status: string
  term_count: number
}

export type StdDomain = {
  id: number
  domain_name: string
  domain_group: string | null
  data_type: string
  data_length: number | null
  data_precision: number | null
  data_scale: number | null
  description: string | null
  code_group_id: number | null
  code_group_name: string | null
  status: string
  term_count: number
}

export type StdTermWord = { word_id: number; word_name: string; word_abbr: string; word_type: string; ordinal: number }

export type StdTerm = {
  id: number
  term_name: string
  term_english: string
  term_abbr: string
  physical_name: string
  domain_id: number | null
  domain_name: string | null
  domain_data_type: string | null
  description: string | null
  status: string
  words: StdTermWord[]
  /** 이 용어로 매핑된 컬럼 수 */
  mapping_count: number
}

export type StdCodeValue = { id: number; code_value: string; code_name: string; code_english: string | null; description: string | null; sort_order: number; is_active: string }

export type StdCodeGroup = {
  id: number
  group_name: string
  group_english: string | null
  description: string | null
  status: string
  values: StdCodeValue[]
  domain_count: number
}

export type StdTermMapping = {
  id: number
  term_id: number
  dataset_id: number
  dataset_name: string | null
  schema_id: number
  column_name: string | null
  /** MATCHED · SIMILAR · VIOLATION */
  mapping_type: string
}

async function getJson<T>(path: string, fallback: string): Promise<T> {
  const res = await authFetch(`${BASE}${path}`)
  if (!res.ok) await throwOnError(res, fallback)
  return res.json()
}

export const fetchStdDictionaries = () =>
  getJson<StdDictionary[]>("/dictionaries", "표준 사전 목록을 불러오지 못했습니다.")

export const fetchStdTerms = (dictionaryId: number, search?: string) => {
  const q = new URLSearchParams({ dictionary_id: String(dictionaryId) })
  if (search?.trim()) q.set("search", search.trim())
  return getJson<StdTerm[]>(`/terms?${q}`, "표준 용어를 불러오지 못했습니다.")
}

export const fetchStdWords = (dictionaryId: number) =>
  getJson<StdWord[]>(`/words?dictionary_id=${dictionaryId}`, "표준 단어를 불러오지 못했습니다.")

export const fetchStdDomains = (dictionaryId: number) =>
  getJson<StdDomain[]>(`/domains?dictionary_id=${dictionaryId}`, "도메인을 불러오지 못했습니다.")

export const fetchStdCodeGroups = (dictionaryId: number) =>
  getJson<StdCodeGroup[]>(`/code-groups?dictionary_id=${dictionaryId}`, "코드 그룹을 불러오지 못했습니다.")

export const fetchStdTermMappings = (termId: number) =>
  getJson<StdTermMapping[]>(`/mappings?term_id=${termId}`, "용어를 쓰는 컬럼을 불러오지 못했습니다.")
