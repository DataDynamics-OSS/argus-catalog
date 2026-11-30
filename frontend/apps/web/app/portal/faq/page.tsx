"use client"

import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useCallback, useEffect, useMemo, useState } from "react"
import { ChevronDown, ChevronUp, Pencil, Plus, Trash2 } from "lucide-react"

import { useConfirm } from "@/components/confirm-provider"
import { Tip } from "@/components/tip"
import { deleteFaq, type FaqItem, fetchFaq } from "@/features/hub/board-api"
import { BoardContent, EmptyBox, ErrorBox, IntroBox, LoadingBox, PRIMARY_BTN, SearchRow, SECONDARY_BTN, useBoardAbilities } from "@/features/hub/board-ui"
import { FaqEditor } from "@/features/hub/faq-editor"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HubPager } from "@/features/hub/hub-pager"
import { HUB_FAQ_PATH } from "@/features/hub/menu"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

const TRAIL = ["정보공유", "자주 묻는 질문"]

/** 새 질문은 맨 뒤로 — 지금 가장 큰 순서 + 1. */
function nextOrder(items: FaqItem[] | null): number {
  return (items ?? []).reduce((m, f) => Math.max(m, f.sort_order), 0) + 1
}
const PAGE_SIZE = 10

/** 자주 묻는 질문(목업 10의 FAQ) — 분야 고르기, 검색, 펼쳐 보는 질문 목록. 쓰기 권한이 있으면 바로 추가 · 수정 · 삭제. */
export default function HubFaqPage() {
  return (
    <Suspense fallback={<HubPageHead trail={TRAIL} title="자주 묻는 질문"><LoadingBox /></HubPageHead>}>
      <FaqView />
    </Suspense>
  )
}

function FaqView() {
  const router = useRouter()
  const sp = useSearchParams()
  const q = sp.get("q") || ""
  const picked = useMemo(() => (sp.get("cat") ? sp.get("cat")!.split("|").filter(Boolean) : []), [sp])
  const pickedKey = picked.join("|")
  const ab = useBoardAbilities()
  const askConfirm = useConfirm()
  const [items, setItems] = useState<FaqItem[] | null>(null)
  const [counts, setCounts] = useState<Record<string, number>>({})
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<Set<number>>(new Set())
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState<FaqItem | "new" | null>(null)
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let alive = true
    setError(null)
    fetchFaq({ category: pickedKey ? pickedKey.split("|") : [], q })
      .then((d) => {
        if (!alive) return
        setItems(d.items)
        setCounts(d.counts)
        setPage(1)
        // 검색했으면 찾은 질문을 펼쳐 둔다
        setOpen(q ? new Set(d.items.map((i) => i.id)) : new Set())
      })
      .catch((e) => alive && setError(errorMessage(e) ?? "자주 묻는 질문을 불러오지 못했습니다."))
    return () => { alive = false }
  }, [pickedKey, q, reload])

  const go = useCallback((patch: Record<string, string | null>) => {
    const next = new URLSearchParams(sp.toString())
    for (const [k, v] of Object.entries(patch)) {
      if (!v) next.delete(k)
      else next.set(k, v)
    }
    const s = next.toString()
    router.push(s ? `${HUB_FAQ_PATH}?${s}` : HUB_FAQ_PATH)
  }, [router, sp])

  const categories = Object.keys(counts).sort((a, b) => a.localeCompare(b, "ko"))
  const total = Object.values(counts).reduce((a, b) => a + b, 0)
  const allPicked = picked.length === 0
  const toggleCat = (c: string) => {
    const next = picked.includes(c) ? picked.filter((x) => x !== c) : [...picked, c]
    go({ cat: next.length === 0 || next.length === categories.length ? null : next.join("|") })
  }
  const toggleOpen = (id: number) => setOpen((s) => {
    const n = new Set(s)
    if (n.has(id)) n.delete(id)
    else n.add(id)
    return n
  })

  const remove = async (f: FaqItem) => {
    if (!(await askConfirm({ title: "질문 삭제", description: `"${f.question}" 질문을 지웁니다.`, confirmText: "삭제", destructive: true }))) return
    try {
      await deleteFaq(f.id)
      notifySuccess("질문을 지웠습니다.")
      setReload((r) => r + 1)
    } catch (e) {
      notifyError(e, "질문을 지우지 못했습니다.")
    }
  }

  const totalPages = items ? Math.max(1, Math.ceil(items.length / PAGE_SIZE)) : 1
  const shown = items ? items.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE) : []

  return (
    <HubPageHead trail={TRAIL} title="자주 묻는 질문">
      <div className="mx-auto max-w-[1060px]">
        <IntroBox>포털을 쓰면서 자주 묻는 질문과 답입니다. 찾는 답이 없으면 데이터셋 상세의 &lsquo;오류 신고 · 개선 요청&rsquo;이나 담당자에게 문의해 주세요.</IntroBox>

        <div className="mb-8 rounded-xl bg-[#f4f5f6] px-6 py-5">
          {categories.length > 0 && (
            <fieldset className="mb-4 flex flex-wrap gap-x-6 gap-y-2">
              <legend className="sr-only">분야</legend>
              <label className="flex cursor-pointer items-center gap-1.5 text-[15px]">
                <input type="checkbox" checked={allPicked} onChange={() => go({ cat: null })} className="size-4 accent-[#063a74]" />
                전체 <span className="text-[#464c53]">({total})</span>
              </label>
              {categories.map((c) => (
                <label key={c} className="flex cursor-pointer items-center gap-1.5 text-[15px]">
                  <input type="checkbox" checked={allPicked || picked.includes(c)} onChange={() => (allPicked ? go({ cat: c }) : toggleCat(c))} className="size-4 accent-[#063a74]" />
                  {c} <span className="text-[#464c53]">({counts[c]})</span>
                </label>
              ))}
            </fieldset>
          )}
          <SearchRow initial={q} placeholder="질문 · 답 검색…" onSearch={(v) => go({ q: v || null })} />
        </div>

        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <p className="text-[17px] font-bold">{q || !allPicked ? "검색 결과" : "전체"} <span className="text-[#063a74]">{(items?.length ?? 0).toLocaleString()}</span>건</p>
          {ab.faq_write && editing !== "new" && (
            <button type="button" onClick={() => setEditing("new")} className={PRIMARY_BTN}><Plus className="size-4" aria-hidden /> 질문 추가</button>
          )}
        </div>

        {editing === "new" && (
          <FaqEditor categories={categories} nextOrder={nextOrder(items)} onDone={(saved) => { setEditing(null); if (saved) setReload((r) => r + 1) }} />
        )}

        {error ? <ErrorBox message={error} /> : !items ? <LoadingBox /> : items.length === 0 ? (
          <EmptyBox>{q || !allPicked ? "조건에 맞는 질문이 없습니다." : "등록된 질문이 없습니다."}</EmptyBox>
        ) : (
          <>
            <ul className="border-t-2 border-[#1e2124]">
              {shown.map((f) => {
                const isOpen = open.has(f.id)
                if (editing !== null && editing !== "new" && editing.id === f.id) {
                  return <li key={f.id} className="border-b border-[#cdd1d5]"><FaqEditor categories={categories} item={f} onDone={(saved) => { setEditing(null); if (saved) setReload((r) => r + 1) }} /></li>
                }
                return (
                  <li key={f.id} className="border-b border-[#cdd1d5]">
                    <button
                      type="button"
                      aria-expanded={isOpen}
                      onClick={() => toggleOpen(f.id)}
                      className="grid w-full cursor-pointer grid-cols-[120px_1fr_24px] items-center gap-4 px-2 py-4 text-left max-sm:grid-cols-[1fr_24px]"
                    >
                      <span className="text-[13px] font-bold text-[#063a74] max-sm:hidden">{f.category}</span>
                      <span className="text-[17px] font-bold">
                        <span className="mr-2 text-[#063a74]" aria-hidden>Q</span>{f.question}
                        {!f.published && <span className="ml-2 text-[13px] font-bold text-[#8a4b00]">내림</span>}
                      </span>
                      {isOpen ? <ChevronUp className="size-5 text-[#464c53]" aria-hidden /> : <ChevronDown className="size-5 text-[#464c53]" aria-hidden />}
                    </button>
                    {isOpen && (
                      <div className="flex gap-3 bg-[#f4f5f6] px-6 py-5 sm:pl-[152px]">
                        <span className="text-[17px] font-bold text-[#063a74]" aria-hidden>A</span>
                        <div className="min-w-0 flex-1">
                          <BoardContent html={f.answer} />
                          {ab.faq_write && (
                            <div className="mt-4 flex gap-2">
                              <Tip label="이 질문 고치기">
                                <button type="button" aria-label="수정" onClick={() => setEditing(f)} className={SECONDARY_BTN}><Pencil className="size-4" aria-hidden /></button>
                              </Tip>
                              <Tip label="이 질문 지우기">
                                <button type="button" aria-label="삭제" onClick={() => void remove(f)} className={SECONDARY_BTN}><Trash2 className="size-4" aria-hidden /></button>
                              </Tip>
                            </div>
                          )}
                        </div>
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
            {totalPages > 1 && <div className="mt-8"><HubPager page={page} totalPages={totalPages} onPage={setPage} /></div>}
          </>
        )}
      </div>
    </HubPageHead>
  )
}
