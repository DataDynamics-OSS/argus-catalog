/**
 * 포털의 분류 체계 표시 규칙 — 경로 이름, 고르기(상위 ↔ 하위), 펼칠 단계(TODO-UI-003).
 */

import type { HubFacetCategory, HubFacetTaxonomy } from "./api"

/** "미분류" 조건 값 — 분류가 하나도 없는 데이터셋 */
export const UNCATEGORIZED = "none"
export const PATH_SEP = " › "

export type CategoryNode = HubFacetCategory & { taxonomyId: number; taxonomy: string }

/** id → 분류(체계 이름 포함) */
export function categoryIndex(taxonomies: HubFacetTaxonomy[]): Map<number, CategoryNode> {
  const out = new Map<number, CategoryNode>()
  for (const t of taxonomies) for (const c of t.categories) out.set(c.id, { ...c, taxonomyId: t.id, taxonomy: t.name })
  return out
}

/** 최상위부터 이 분류까지(순환이 있어도 멈춤). 없는 id 면 빈 목록. */
export function ancestry(index: Map<number, CategoryNode>, id: number): CategoryNode[] {
  const chain: CategoryNode[] = []
  const seen = new Set<number>()
  let cur = index.get(id)
  while (cur && !seen.has(cur.id)) {
    seen.add(cur.id)
    chain.unshift(cur)
    cur = cur.parent_id != null ? index.get(cur.parent_id) : undefined
  }
  return chain
}

/** "업무 도메인 › 고객 › 회원" — 체계 이름을 빼려면 withTaxonomy=false */
export function categoryLabel(index: Map<number, CategoryNode>, id: number, withTaxonomy = true): string | null {
  const chain = ancestry(index, id)
  if (chain.length === 0) return null
  const names = chain.map((c) => c.name)
  return (withTaxonomy ? [chain[0]!.taxonomy, ...names] : names).join(PATH_SEP)
}

export function childrenOf(categories: HubFacetCategory[], parentId: number | null): HubFacetCategory[] {
  return categories.filter((c) => (c.parent_id ?? null) === parentId)
}

/** 이 분류의 모든 하위 분류 id */
export function descendantIds(categories: HubFacetCategory[], id: number): Set<number> {
  const out = new Set<number>()
  const stack = [id]
  while (stack.length) {
    const cur = stack.pop()!
    for (const c of categories) {
      if (c.parent_id === cur && !out.has(c.id)) {
        out.add(c.id)
        stack.push(c.id)
      }
    }
  }
  return out
}

/**
 * 분류 하나를 고르거나 푼다. 상위를 고르면 하위 선택은 지우고(상위가 하위를 포함), 하위를 고르면 상위 선택을 지운다(좁히기).
 * 다른 체계 · 미분류 선택은 그대로 둔다.
 */
export function toggleCategory(selected: string[], index: Map<number, CategoryNode>, categories: HubFacetCategory[], id: number): string[] {
  const key = String(id)
  if (selected.includes(key)) return selected.filter((v) => v !== key)
  const drop = new Set<string>([...descendantIds(categories, id)].map(String))
  for (const a of ancestry(index, id)) if (a.id !== id) drop.add(String(a.id))
  return [...selected.filter((v) => !drop.has(v)), key]
}

/**
 * 검색조건에서 펼쳐 보일 단계 — 고른 분류(또는 고른 분류의 조상)마다 그 아래 하위 분류 줄.
 * 반환: 펼칠 부모 id 목록(최상위 → 깊은 순).
 */
export function expandedParents(index: Map<number, CategoryNode>, categories: HubFacetCategory[], selected: string[]): number[] {
  const out: number[] = []
  const ids = new Set(categories.map((c) => c.id))
  for (const v of selected) {
    const id = Number(v)
    if (!ids.has(id)) continue
    for (const a of ancestry(index, id)) {
      if (!out.includes(a.id) && childrenOf(categories, a.id).length > 0) out.push(a.id)
    }
  }
  const depth = (id: number) => ancestry(index, id).length
  return out.sort((a, b) => depth(a) - depth(b))
}
