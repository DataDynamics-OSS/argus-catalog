/**
 * 사용자 포털 데이터 표준 · 용어집 화면의 표시 규칙(TODO-UI-003) — 타입 표기, 화면 안 검색 · 쪽 나누기, 용어집 분류 계층.
 */

import type { GlossaryTerm } from "@/features/datasets/data/schema"

/** 도메인 데이터 타입 — VARCHAR(20), DECIMAL(18,2), DATE. 길이 · 정밀도가 없으면 타입만. */
export function domainTypeText(d: { data_type: string; data_length: number | null; data_precision: number | null; data_scale: number | null }): string {
  const t = d.data_type.toUpperCase()
  if (d.data_precision != null) return d.data_scale != null ? `${t}(${d.data_precision},${d.data_scale})` : `${t}(${d.data_precision})`
  if (d.data_length != null) return `${t}(${d.data_length})`
  return t
}

/** 검색어가 값들 중 하나에 들어 있는가(대소문자 · 앞뒤 공백 무시). 빈 검색어는 모두 통과. */
export function matchesQuery(q: string, ...values: (string | null | undefined)[]): boolean {
  const needle = q.trim().toLowerCase()
  if (!needle) return true
  return values.some((v) => !!v && v.toLowerCase().includes(needle))
}

/** 화면 안 쪽 나누기 — 범위를 벗어난 쪽은 마지막 쪽으로. */
export function pageSlice<T>(items: T[], page: number, size: number): { items: T[]; page: number; totalPages: number } {
  const totalPages = Math.max(1, Math.ceil(items.length / size))
  const p = Math.min(Math.max(1, page), totalPages)
  return { items: items.slice((p - 1) * size, p * size), page: p, totalPages }
}

export type GlossaryIndex = {
  byId: Map<number, GlossaryTerm>
  /** 분류(CATEGORY) — 이름순 */
  categories: GlossaryTerm[]
  /** 부모 id → 자식들(이름순). 최상위는 0 */
  children: Map<number, GlossaryTerm[]>
}

const byName = (a: GlossaryTerm, b: GlossaryTerm) => a.name.localeCompare(b.name, "ko")

export function glossaryIndex(terms: GlossaryTerm[]): GlossaryIndex {
  const byId = new Map(terms.map((t) => [t.id, t]))
  const children = new Map<number, GlossaryTerm[]>()
  for (const t of terms) {
    // 부모가 목록에 없으면 최상위로 본다
    const parent = t.parent_id != null && byId.has(t.parent_id) ? t.parent_id : 0
    const list = children.get(parent) ?? []
    list.push(t)
    children.set(parent, list)
  }
  for (const list of children.values()) list.sort(byName)
  return { byId, categories: terms.filter((t) => t.term_type === "CATEGORY").sort(byName), children }
}

/** 위쪽 분류 이름들(가까운 것이 끝). 순환이 있어도 멈춘다. */
export function glossaryTrail(index: GlossaryIndex, term: GlossaryTerm): GlossaryTerm[] {
  const out: GlossaryTerm[] = []
  const seen = new Set<number>([term.id])
  let cur = term.parent_id != null ? index.byId.get(term.parent_id) : undefined
  while (cur && !seen.has(cur.id)) {
    out.unshift(cur)
    seen.add(cur.id)
    cur = cur.parent_id != null ? index.byId.get(cur.parent_id) : undefined
  }
  return out
}

/** 분류 아래(하위 분류 포함) 용어(TERM)만. categoryId 가 없으면 모든 용어. 이름순. */
export function glossaryTermsUnder(index: GlossaryIndex, categoryId: number | null): GlossaryTerm[] {
  if (categoryId == null) return [...index.byId.values()].filter((t) => t.term_type !== "CATEGORY").sort(byName)
  const out: GlossaryTerm[] = []
  const seen = new Set<number>()
  const walk = (id: number) => {
    if (seen.has(id)) return
    seen.add(id)
    for (const c of index.children.get(id) ?? []) {
      if (c.term_type === "CATEGORY") walk(c.id)
      else out.push(c)
    }
  }
  walk(categoryId)
  return out.sort(byName)
}
