"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"
import { Plus, RotateCcw } from "lucide-react"

import { Tip } from "@/components/tip"
import { fetchUseCases, type UseCaseItem, type UseCasePage } from "@/features/hub/board-api"
import { assetHref, USE_CASE_LABEL, USE_CASE_TONE, USE_CASE_TYPES } from "@/features/hub/board-format"
import { EmptyBox, ErrorBox, IntroBox, LoadingBox, PRIMARY_BTN, SearchRow, useBoardAbilities, CaseTypeIcon } from "@/features/hub/board-ui"
import { BADGE_CLASS, ymd } from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HubPager } from "@/features/hub/hub-pager"
import { HUB_USE_CASES_PATH } from "@/features/hub/menu"
import { errorMessage } from "@/lib/notify"

const TRAIL = ["정보공유", "활용 사례"]
const PAGE_SIZES = [8, 16, 32]

/** 활용 사례 목록(목업 08) — 유형, 업무 분야(분류 체계), 검색, 카드. */
export default function HubUseCasesPage() {
  return (
    <Suspense fallback={<HubPageHead trail={TRAIL} title="활용 사례"><LoadingBox /></HubPageHead>}>
      <UseCasesView />
    </Suspense>
  )
}

function UseCasesView() {
  const router = useRouter()
  const sp = useSearchParams()
  const type = sp.get("type") || ""
  const cats = (sp.get("cat") || "").split(",").map(Number).filter((n) => n > 0)
  const catKey = cats.join(",")
  const q = sp.get("q") || ""
  const mine = sp.get("mine") === "1"
  const page = Math.max(1, Number(sp.get("page")) || 1)
  const size = PAGE_SIZES.includes(Number(sp.get("size"))) ? Number(sp.get("size")) : 8
  const ab = useBoardAbilities()
  const [data, setData] = useState<UseCasePage | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    setError(null)
    fetchUseCases({ type: type || null, category: catKey ? catKey.split(",").map(Number) : [], q, mine, page, page_size: size })
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(errorMessage(e) ?? "활용 사례를 불러오지 못했습니다."))
    return () => { alive = false }
  }, [type, catKey, q, mine, page, size])

  const go = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(sp.toString())
    for (const [k, v] of Object.entries(patch)) {
      if (!v) next.delete(k)
      else next.set(k, v)
    }
    if (!("page" in patch)) next.delete("page")
    const s = next.toString()
    router.push(s ? `${HUB_USE_CASES_PATH}?${s}` : HUB_USE_CASES_PATH)
  }
  const toggleCat = (id: number) => {
    const next = cats.includes(id) ? cats.filter((c) => c !== id) : [...cats, id]
    go({ cat: next.join(",") || null })
  }

  const all = data ? Object.values(data.type_counts).reduce((a, b) => a + b, 0) : 0
  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1
  const filtered = !!(type || cats.length || q || mine)

  return (
    <HubPageHead trail={TRAIL} title="활용 사례">
      <IntroBox>포털의 데이터 · API · AI 모델을 활용해 만든 사내 서비스, 대시보드, 리포트, 모델 사례를 나누는 곳입니다. 사례에 쓰인 데이터를 바로 찾아 이용 신청할 수 있습니다.</IntroBox>

      <div className="mb-10 rounded-xl border border-[#cdd1d5] px-6 py-5">
        <div role="radiogroup" aria-label="유형" className="flex flex-wrap gap-x-6 gap-y-2 border-b border-[#e6e8ea] pb-4">
          {[{ key: "", label: "전체", help: "모든 유형" }, ...USE_CASE_TYPES].map((t) => (
            <Tip key={t.key || "all"} label={t.help}>
              <label className="flex cursor-pointer items-center gap-1.5 text-[15px]">
                <input type="radio" name="type" checked={type === t.key} onChange={() => go({ type: t.key || null })} className="size-4 accent-[#063a74]" />
                {t.label}
                {data && <span className="text-[13px] text-[#464c53]">({(t.key ? data.type_counts[t.key] ?? 0 : all).toLocaleString()})</span>}
              </label>
            </Tip>
          ))}
        </div>
        {data && data.categories.length > 0 && (
          <fieldset className="border-b border-[#e6e8ea] py-4">
            <legend className="sr-only">업무 분야</legend>
            <div className="flex flex-wrap gap-x-5 gap-y-2">
              <Tip label={`업무 분야는 분류 체계 '${data.taxonomy}'의 상위 분류입니다 — 하위 분류로 등록한 사례도 함께 셉니다`}>
                <span className="cursor-help text-[15px] font-bold">업무 분야</span>
              </Tip>
              {data.categories.map((c) => (
                <label key={c.id} className={`flex cursor-pointer items-center gap-1.5 text-[15px] ${c.count === 0 ? "text-[#8a949e]" : ""}`}>
                  <input type="checkbox" checked={cats.includes(c.id)} onChange={() => toggleCat(c.id)} className="size-4 accent-[#063a74]" />
                  {c.name} <span className="text-[13px]">({c.count.toLocaleString()})</span>
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <div className="flex flex-wrap items-center gap-3 pt-4">
          <SearchRow initial={q} placeholder="제목 · 요약 · 내용 · 팀 검색…" onSearch={(v) => go({ q: v || null })} />
          <label className="flex cursor-pointer items-center gap-1.5 text-sm">
            <input type="checkbox" checked={mine} onChange={(e) => go({ mine: e.target.checked ? "1" : null })} className="size-4 accent-[#063a74]" />
            내가 올린 사례
          </label>
          {filtered && (
            <button type="button" onClick={() => router.push(HUB_USE_CASES_PATH)} className="flex cursor-pointer items-center gap-1 text-sm text-[#464c53] hover:text-[#063a74]">
              <RotateCcw className="size-3.5" aria-hidden /> 검색 조건 초기화
            </button>
          )}
        </div>
      </div>

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-[17px] font-bold">{filtered ? "검색 결과" : "전체"} <span className="text-[#063a74]">{(data?.total ?? 0).toLocaleString()}</span>건</p>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-2 text-sm text-[#464c53]">
            목록 표시 개수
            <select value={size} onChange={(e) => go({ size: Number(e.target.value) === 8 ? null : e.target.value })} className="h-9 rounded-md border border-[#cdd1d5] bg-white px-2 text-[#1e2124]">
              {PAGE_SIZES.map((s) => <option key={s} value={s}>{s}개</option>)}
            </select>
          </label>
          {ab.usecases_write && (
            <Link href={`${HUB_USE_CASES_PATH}/new`} className={PRIMARY_BTN}><Plus className="size-4" aria-hidden /> 사례 등록하기</Link>
          )}
        </div>
      </div>

      {error ? <ErrorBox message={error} /> : !data ? <LoadingBox /> : data.items.length === 0 ? (
        <EmptyBox>
          {filtered ? "조건에 맞는 사례가 없습니다." : "아직 등록된 활용 사례가 없습니다."}
          {ab.usecases_write && !filtered && <> 데이터를 활용한 경험을 처음으로 <Link href={`${HUB_USE_CASES_PATH}/new`} className="font-bold text-[#063a74] underline">나눠 주세요</Link>.</>}
        </EmptyBox>
      ) : (
        <>
          <ul className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
            {data.items.map((c) => <UseCaseCard key={c.id} c={c} />)}
          </ul>
          {totalPages > 1 && <div className="mt-10"><HubPager page={data.page} totalPages={totalPages} onPage={(p) => go({ page: String(p) })} /></div>}
        </>
      )}
      <div className="pb-6" />
    </HubPageHead>
  )
}

function UseCaseCard({ c }: { c: UseCaseItem }) {
  const tone = USE_CASE_TONE[c.case_type] ?? USE_CASE_TONE.ETC!
  const href = `${HUB_USE_CASES_PATH}/${c.id}`
  return (
    <li className="flex flex-col overflow-hidden rounded-xl border border-[#cdd1d5] hover:border-[#063a74]">
      <Link href={href} className={`flex h-[130px] flex-col items-center justify-center gap-3 ${tone.head}`} aria-label={`${c.title} 자세히 보기`}>
        <CaseTypeIcon type={c.case_type} className={`size-10 ${tone.text}`} />
        <span className={`text-[15px] font-bold ${tone.text}`}>{c.team || c.author_name || c.author}</span>
      </Link>
      <div className="flex flex-1 flex-col px-5 pb-4 pt-4">
        <div className="mb-2 flex flex-wrap gap-1.5">
          {c.category && (
            <Tip label={c.category.path}>
              <span className={`cursor-help rounded px-1.5 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{c.category.name}</span>
            </Tip>
          )}
          <span className={`rounded px-1.5 py-0.5 text-xs font-bold ${BADGE_CLASS[tone.badge]}`}>{USE_CASE_LABEL[c.case_type] ?? c.case_type}</span>
          {c.status === "HIDDEN" && <span className="text-xs font-bold text-[#8a4b00]">숨김</span>}
        </div>
        <Link href={href} className="text-[17px] font-bold leading-snug hover:underline">{c.title} ›</Link>
        {c.summary && <p className="mt-1.5 line-clamp-2 text-sm text-[#464c53]">{c.summary}</p>}
        {c.assets.length > 0 && (
          <p className="mt-3 text-sm">
            <b className="mr-1.5">사용 데이터</b>
            {c.assets.slice(0, 3).map((a, i) => {
              const to = a.exists === false ? null : assetHref(a.kind, a.ref)
              const label = a.label || a.ref
              return (
                <span key={`${a.kind}-${a.ref}`}>
                  {i > 0 && " "}
                  {to ? <Link href={to} className="text-[#063a74] underline">{label}</Link> : <span className="text-[#8a949e] line-through" title="지금은 없는 데이터">{label}</span>}
                </span>
              )
            })}
            {c.assets.length > 3 && <span className="text-[#464c53]"> 외 {c.assets.length - 3}</span>}
          </p>
        )}
        <p className="mt-auto pt-4 text-[13px] text-[#464c53]">{ymd(c.created_at)}</p>
      </div>
    </li>
  )
}
