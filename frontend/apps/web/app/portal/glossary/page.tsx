"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useMemo, useState, type FormEvent } from "react"
import { Search } from "lucide-react"

import type { GlossaryTerm } from "@/features/datasets/data/schema"
import { fetchGlossaryTerms } from "@/features/glossary/api"
import { hubGlossaryHref } from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HubPager } from "@/features/hub/hub-pager"
import { HUB_GLOSSARY_PATH } from "@/features/hub/menu"
import { glossaryIndex, glossaryTermsUnder, glossaryTrail, matchesQuery, pageSlice } from "@/features/hub/standards-format"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"

const PAGE_SIZE = 20

/** 설명 첫 부분 — 마크다운 · HTML 기호를 걷어 두 줄로. */
function excerpt(text: string | null | undefined): string {
  if (!text) return ""
  return text.replace(/<[^>]+>/g, " ").replace(/[#>*_`|[\]]/g, "").replace(/\s+/g, " ").trim()
}

type State = { q: string; cat: number | null; page: number }

function stateHref(s: State): string {
  const sp = new URLSearchParams()
  if (s.q.trim()) sp.set("q", s.q.trim())
  if (s.cat != null) sp.set("cat", String(s.cat))
  if (s.page > 1) sp.set("page", String(s.page))
  const qs = sp.toString()
  return qs ? `${HUB_GLOSSARY_PATH}?${qs}` : HUB_GLOSSARY_PATH
}

/** 용어집 — 비즈니스 용어를 분류별로 찾아보는 읽기 화면(TODO-UI-003). 편집은 관리 콘솔. */
export default function HubGlossaryPage() {
  return (
    <Suspense>
      <HubGlossaryInner />
    </Suspense>
  )
}

function HubGlossaryInner() {
  const router = useRouter()
  const params = useSearchParams()
  const { isMenuAllowed, loaded } = usePermissions()
  const allowed = isMenuAllowed("glossary")

  const catParam = Number(params.get("cat"))
  const pageParam = Number(params.get("page") ?? "1")
  const state: State = {
    q: params.get("q") ?? "",
    cat: Number.isInteger(catParam) && catParam > 0 ? catParam : null,
    page: Number.isInteger(pageParam) && pageParam > 0 ? pageParam : 1,
  }

  const [terms, setTerms] = useState<GlossaryTerm[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [input, setInput] = useState(state.q)

  useEffect(() => setInput(state.q), [state.q])
  useEffect(() => {
    if (!loaded || !allowed) return
    fetchGlossaryTerms().then(setTerms).catch((e) => setError(errorMessage(e) ?? "용어집을 불러오지 못했습니다."))
  }, [loaded, allowed])

  const index = useMemo(() => glossaryIndex(terms ?? []), [terms])
  const cat = state.cat != null ? index.byId.get(state.cat) ?? null : null
  // 용어집은 수백 개 안쪽이라 렌더마다 걸러도 된다(React 컴파일러가 메모한다)
  const shown = glossaryTermsUnder(index, cat?.id ?? null).filter((t) => matchesQuery(state.q, t.name, t.description))
  const slice = pageSlice(shown, state.page, PAGE_SIZE)
  // 왼쪽 분류 목록 — 최상위 분류부터, 하위 분류는 들여 쓴다
  const tree = (() => {
    const out: { term: GlossaryTerm; depth: number; count: number }[] = []
    const seen = new Set<number>()
    const walk = (parent: number, depth: number) => {
      for (const c of index.children.get(parent) ?? []) {
        if (c.term_type !== "CATEGORY" || seen.has(c.id)) continue
        seen.add(c.id)
        out.push({ term: c, depth, count: glossaryTermsUnder(index, c.id).length })
        walk(c.id, depth + 1)
      }
    }
    walk(0, 0)
    // 순환 등으로 최상위에서 닿지 않는 분류도 빠뜨리지 않는다
    for (const c of index.categories) if (!seen.has(c.id)) out.push({ term: c, depth: 0, count: glossaryTermsUnder(index, c.id).length })
    return out
  })()

  const go = (next: Partial<State>) => router.push(stateHref({ ...state, page: 1, ...next }))

  function submit(e: FormEvent) {
    e.preventDefault()
    go({ q: input })
  }

  const trail = ["데이터 찾기", "용어집"]

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={trail} title="용어집">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">용어집 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }

  return (
    <HubPageHead trail={trail} title="용어집">
      <p className="mb-6 rounded-xl bg-[#f4f5f6] px-6 py-4 text-[15px] text-[#33363d]">
        회사에서 쓰는 업무 용어의 뜻과, 그 용어가 붙은 데이터셋을 확인할 수 있습니다.
      </p>

      <form role="search" onSubmit={submit} className="mx-auto mb-8 flex max-w-[640px] gap-2">
        <label htmlFor="hub-glossary-q" className="sr-only">검색어</label>
        <div className="relative min-w-0 flex-1">
          <input
            id="hub-glossary-q"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="용어 · 설명에 들어 있는 낱말로 찾아 보세요"
            className="h-11 w-full rounded-md border border-[#cdd1d5] bg-white px-4 pr-10 text-[15px] outline-none focus:border-[#063a74]"
          />
          <Search className="pointer-events-none absolute right-3 top-3 size-5 text-[#464c53]" aria-hidden />
        </div>
        <button type="submit" className="h-11 cursor-pointer rounded-md bg-[#063a74] px-5 text-[15px] font-bold text-white">검색</button>
      </form>

      {error && <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">{error}</p>}
      {!error && terms === null && <p className="py-10 text-center text-sm text-[#464c53]">불러오는 중…</p>}

      {terms && (
        <div className="flex flex-col gap-8 md:flex-row">
          {tree.length > 0 && (
            <nav aria-label="분류" className="md:w-64 md:shrink-0">
              <div className="rounded-xl border border-[#cdd1d5]">
                <p className="border-b border-[#e6e8ea] bg-[#ecf2fe] px-4 py-3 text-base font-bold">분류</p>
                <ul className="flex flex-col py-2 text-[15px]">
                  <CatItem on={!cat} depth={0} onClick={() => go({ cat: null })} label="전체" count={glossaryTermsUnder(index, null).length} />
                  {tree.map(({ term, depth, count }) => (
                    <CatItem key={term.id} on={cat?.id === term.id} depth={depth} onClick={() => go({ cat: term.id })} label={term.name} count={count} />
                  ))}
                </ul>
              </div>
            </nav>
          )}

          <div className="min-w-0 flex-1">
            <p className="mb-3 text-[15px] font-bold">
              {cat ? <>{cat.name} · </> : null}{state.q ? <>“{state.q}” </> : null}
              전체 <span className="text-[#063a74]">{shown.length.toLocaleString()}</span>건
            </p>
            {cat?.description && <p className="mb-4 text-sm text-[#464c53]">{excerpt(cat.description)}</p>}
            {shown.length === 0 ? (
              <p className="rounded-xl border border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">
                {state.q ? "검색 결과가 없습니다. 낱말을 줄여 보세요." : "등록된 용어가 없습니다."}
              </p>
            ) : (
              <>
                <ul className="flex flex-col gap-3">
                  {slice.items.map((t) => {
                    const path = glossaryTrail(index, t)
                    const text = excerpt(t.description)
                    return (
                      <li key={t.id} className="rounded-xl border border-[#cdd1d5] px-6 py-4 hover:border-[#063a74]">
                        {path.length > 0 && <p className="mb-1 text-[13px] text-[#464c53]">{path.map((p) => p.name).join(" › ")}</p>}
                        <Link href={hubGlossaryHref(t.id)} className="text-[17px] font-bold hover:underline">{t.name} ›</Link>
                        {text && <p className="mt-1 line-clamp-2 text-sm leading-relaxed text-[#464c53]">{text}</p>}
                        <p className="mt-2 text-[13px] text-[#464c53]"><b className="text-[#1e2124]">연결된 데이터셋</b> {(t.dataset_count ?? 0).toLocaleString()}개</p>
                      </li>
                    )
                  })}
                </ul>
                {slice.totalPages > 1 && (
                  <div className="mt-8"><HubPager page={slice.page} totalPages={slice.totalPages} onPage={(p) => router.push(stateHref({ ...state, page: p }))} /></div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </HubPageHead>
  )
}

function CatItem({ on, depth, onClick, label, count }: { on: boolean; depth: number; onClick: () => void; label: string; count: number }) {
  return (
    <li>
      <button
        type="button"
        aria-current={on ? "true" : undefined}
        onClick={onClick}
        style={{ paddingLeft: 16 + depth * 16 }}
        className={`flex w-full cursor-pointer items-center justify-between gap-2 py-2 pr-4 text-left hover:bg-[#f4f5f6] ${on ? "font-bold text-[#063a74]" : ""}`}
      >
        <span className="min-w-0 truncate">{label}</span>
        <span className="shrink-0 text-[13px] text-[#464c53]">{count}</span>
      </button>
    </li>
  )
}
