"use client"

import Link from "next/link"
import { useEffect, useState } from "react"

import { Tip } from "@/components/tip"
import { fetchHubFacets, type HubFacetCategory, type HubFacets } from "@/features/hub/api"
import { hubListHref } from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { childrenOf, UNCATEGORIZED } from "@/features/hub/taxonomy"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"

const TRAIL = ["데이터 찾기", "분류별 둘러보기"]

/** 분류별 둘러보기 — 분류 체계마다 분류 트리와 데이터 수, 누르면 그 분류의 데이터 목록(TODO-UI-003). */
export default function HubCategoriesPage() {
  const { isMenuAllowed, loaded } = usePermissions()
  const allowed = isMenuAllowed("datasets")
  const [facets, setFacets] = useState<HubFacets | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!loaded || !allowed) return
    let alive = true
    fetchHubFacets().then((f) => alive && setFacets(f)).catch((e) => alive && setError(errorMessage(e) ?? "분류를 불러오지 못했습니다."))
    return () => { alive = false }
  }, [loaded, allowed])

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={TRAIL} title="분류별 둘러보기">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">데이터셋 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }
  if (error) {
    return (
      <HubPageHead trail={TRAIL} title="분류별 둘러보기">
        <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-6 py-5 text-[15px] text-[#8f1d1d]">{error}</p>
      </HubPageHead>
    )
  }
  if (!facets) {
    return (
      <HubPageHead trail={TRAIL} title="분류별 둘러보기">
        <p className="py-16 text-center text-sm text-[#464c53]">불러오는 중…</p>
      </HubPageHead>
    )
  }

  const taxonomies = facets.taxonomies.filter((t) => t.categories.length > 0)
  const classified = facets.dataset_total - facets.uncategorized

  return (
    <HubPageHead trail={TRAIL} title="분류별 둘러보기">
      <div className="mb-8 flex flex-col gap-3 rounded-xl bg-[#ecf2fe] px-6 py-5 md:flex-row md:items-center md:justify-between">
        <p className="text-[15px] leading-relaxed">
          데이터셋 <b>{facets.dataset_total.toLocaleString()}</b>건 가운데 <b>{classified.toLocaleString()}</b>건이 분류되어 있습니다.
          분류를 누르면 그 분류(하위 분류 포함)의 데이터 목록으로 갑니다.
        </p>
        {taxonomies.length > 1 && (
          <nav aria-label="분류 체계" className="flex flex-wrap gap-2">
            {taxonomies.map((t) => (
              <a key={t.id} href={`#tax-${t.id}`} className="rounded-full border border-[#063a74] bg-white px-3 py-1 text-sm font-bold text-[#063a74]">{t.name}</a>
            ))}
          </nav>
        )}
      </div>

      {taxonomies.length === 0 && (
        <p className="rounded-xl border border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">등록된 분류 체계가 없습니다.</p>
      )}

      {taxonomies.map((t) => {
        const top = childrenOf(t.categories, null)
        const total = top.reduce((n, c) => n + c.count, 0)
        return (
          <section key={t.id} id={`tax-${t.id}`} className="mb-12 scroll-mt-24">
            <h2 className="mb-4 text-[22px] font-extrabold">
              {t.name} <span className="text-base font-medium text-[#464c53]">(분류 {t.categories.length.toLocaleString()}개)</span>
            </h2>
            <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {top.map((c) => (
                <li key={c.id} className="flex flex-col rounded-xl border border-[#cdd1d5] px-5 py-4 hover:border-[#063a74]">
                  <div className="flex items-baseline justify-between gap-3">
                    <Link href={hubListHref({ cat: [String(c.id)] })} className="text-lg font-bold hover:underline">{c.name} ›</Link>
                    <Count n={c.count} />
                  </div>
                  {c.description && <p className="mt-1 line-clamp-2 text-sm text-[#464c53]">{c.description}</p>}
                  <SubTree categories={t.categories} parentId={c.id} depth={0} />
                </li>
              ))}
            </ul>
            {total === 0 && <p className="mt-3 text-sm text-[#464c53]">아직 이 체계로 분류된 데이터가 없습니다.</p>}
          </section>
        )
      })}

      {facets.uncategorized > 0 && (
        <section className="mb-12">
          <h2 className="mb-4 text-[22px] font-extrabold">미분류</h2>
          <Link
            href={hubListHref({ cat: [UNCATEGORIZED] })}
            className="flex items-center justify-between rounded-xl border border-dashed border-[#cdd1d5] px-5 py-4 hover:border-[#063a74]"
          >
            <span className="font-bold">어느 분류에도 들지 않은 데이터 ›</span>
            <Count n={facets.uncategorized} />
          </Link>
        </section>
      )}
    </HubPageHead>
  )
}

/** 하위 분류 — 들여 쓴 목록(깊이 제한 없음). */
function SubTree({ categories, parentId, depth }: { categories: HubFacetCategory[]; parentId: number; depth: number }) {
  const kids = childrenOf(categories, parentId)
  if (kids.length === 0) return null
  return (
    <ul className={`flex flex-col gap-1 ${depth === 0 ? "mt-3 border-t border-[#e6e8ea] pt-3" : "ml-4 mt-1 border-l border-[#e6e8ea] pl-3"}`}>
      {kids.map((k) => (
        <li key={k.id}>
          <div className="flex items-baseline justify-between gap-3 text-[15px]">
            <Tip label={k.description || null}>
              <Link href={hubListHref({ cat: [String(k.id)] })} className={`hover:underline ${k.count === 0 ? "text-[#8a949e]" : "text-[#33363d]"}`}>{k.name}</Link>
            </Tip>
            <Count n={k.count} small />
          </div>
          <SubTree categories={categories} parentId={k.id} depth={depth + 1} />
        </li>
      ))}
    </ul>
  )
}

function Count({ n, small }: { n: number; small?: boolean }) {
  return (
    <Tip label="이 분류와 하위 분류에 든 데이터셋 수">
      <span className={`shrink-0 cursor-help ${small ? "text-[13px]" : "text-sm font-bold"} ${n === 0 ? "text-[#8a949e]" : "text-[#063a74]"}`}>
        {n.toLocaleString()}건
      </span>
    </Tip>
  )
}
