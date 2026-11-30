"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useMemo, useState } from "react"
import { Bot, Box, ChevronDown, ChevronUp, Cpu, Plug, RotateCcw } from "lucide-react"

import { Tip } from "@/components/tip"
import { fetchHubAi, type AiKind, type HubAiCard, type HubAiSearch } from "@/features/hub/ai-api"
import {
  AI_FACET_HELP, AI_FACET_LABEL, AI_FACETS, AI_SORT_LABEL, AI_SORTS, AI_TAB_LABEL, AI_TABS, aiCardHref, aiCardStats, aiListHref,
  aiStatusBadge, type AiListState, facetValueLabel, KIND_LABEL, KIND_TONE, parseAiList, switchAiTab, toggleAiFilter,
} from "@/features/hub/ai-format"
import { EmptyBox, ErrorBox, IntroBox, LoadingBox, SearchRow } from "@/features/hub/board-ui"
import { BADGE_CLASS } from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HubPager } from "@/features/hub/hub-pager"
import { errorMessage } from "@/lib/notify"

const PAGE_SIZE = 12
const KIND_ICON: Record<AiKind, React.ElementType> = { mlflow: Cpu, oci: Box, agent: Bot, mcp: Plug }
const TAB_COLS: Record<number, string> = { 1: "md:grid-cols-1", 2: "md:grid-cols-2", 3: "md:grid-cols-3", 4: "md:grid-cols-4", 5: "md:grid-cols-5" }
const STATUS_TONE = {
  good: "bg-[#e8f5e9] text-[#1b5e20]",
  warn: "bg-[#fff3e0] text-[#8a4b00]",
  muted: "bg-[#eef0f2] text-[#464c53]",
} as const

/** AI 모델·에이전트 목록(목업 05) — 종류 탭, 종류별 검색 필터, 카드(TODO-UI-006). */
export default function HubAiPage() {
  return (
    <Suspense fallback={<HubPageHead trail={["AI 모델·에이전트"]} title="AI 모델 · 에이전트"><LoadingBox /></HubPageHead>}>
      <AiView />
    </Suspense>
  )
}

function AiView() {
  const router = useRouter()
  const sp = useSearchParams()
  const state = useMemo(() => parseAiList(sp), [sp])
  const key = aiListHref(state)
  const [data, setData] = useState<HubAiSearch | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [folded, setFolded] = useState(false)

  useEffect(() => {
    let alive = true
    setError(null)
    fetchHubAi(state, PAGE_SIZE)
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(errorMessage(e) ?? "AI 모델 · 에이전트 목록을 불러오지 못했습니다."))
    return () => { alive = false }
    // key 가 state 를 그대로 나타낸다
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  const go = (next: AiListState) => router.push(aiListHref(next))
  const tabs = AI_TABS.filter((t) => t === "all" || !data || data.kinds.includes(t))
  const tab = data?.tab ?? state.tab
  const filtered = !!(state.q || Object.keys(state.filters).length)
  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1
  const facetKeys = data ? AI_FACETS.filter((k) => data.facets[k]?.length) : []

  return (
    <HubPageHead trail={["AI 모델·에이전트", AI_TAB_LABEL[tab]]} title="AI 모델 · 에이전트">
      <IntroBox>
        사내에서 학습 · 등록한 MLflow 모델과 OCI 모델, 업무에 쓰는 AI Agent와 MCP Server를 한 곳에서 찾습니다.
        모델 카드, 평가 지표, 학습에 쓴 데이터(리니지)와 에이전트가 쓰는 도구 · 데이터 범위를 상세에서 확인하세요.
      </IntroBox>

      <div role="tablist" aria-label="종류" className={`mb-6 grid grid-cols-2 sm:grid-cols-3 ${TAB_COLS[tabs.length] ?? "md:grid-cols-5"}`}>
        {tabs.map((t) => {
          const on = t === tab
          const n = data?.counts[t]
          return (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={on}
              onClick={() => go(switchAiTab(state, t))}
              className={`h-[52px] cursor-pointer border text-[15px] md:text-[17px] ${on ? "border-[#063a74] bg-[#063a74] font-bold text-white" : "border-[#cdd1d5] bg-white hover:border-[#063a74]"}`}
            >
              {AI_TAB_LABEL[t]}{n != null && <span className={`ml-1 text-sm ${on ? "text-white/90" : "text-[#464c53]"}`}>({n.toLocaleString()})</span>}
            </button>
          )
        })}
      </div>

      <section aria-label="검색 필터" className="mb-10 rounded-xl border border-[#cdd1d5] px-6 py-5">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="text-[19px] font-bold">검색 필터</h2>
          {facetKeys.length > 0 && (
            <button type="button" onClick={() => setFolded((f) => !f)} aria-expanded={!folded} className="flex cursor-pointer items-center gap-1 text-sm text-[#464c53]">
              {folded ? <>필터 펼치기 <ChevronDown className="size-4" aria-hidden /></> : <>필터 접기 <ChevronUp className="size-4" aria-hidden /></>}
            </button>
          )}
        </div>
        {!folded && data && facetKeys.map((k) => (
          <fieldset key={k} className="grid gap-2 border-b border-[#e6e8ea] py-3.5 md:grid-cols-[140px_1fr]">
            <legend className="sr-only">{AI_FACET_LABEL[k]}</legend>
            <Tip label={AI_FACET_HELP[k]}>
              <span className="cursor-help pt-0.5 text-[15px] font-bold" aria-hidden>{AI_FACET_LABEL[k]}</span>
            </Tip>
            <div className="flex flex-wrap gap-x-5 gap-y-2">
              {data.facets[k]!.map((v) => {
                const on = state.filters[k]?.includes(v.value) ?? false
                return (
                  <label key={v.value} className={`flex cursor-pointer items-center gap-1.5 text-[15px] ${v.count === 0 && !on ? "text-[#8a949e]" : ""}`}>
                    <input type="checkbox" checked={on} onChange={() => go(toggleAiFilter(state, k, v.value))} className="size-4 accent-[#063a74]" />
                    {facetValueLabel(k, v.value)} <span className="text-[13px] text-[#464c53]">({v.count})</span>
                  </label>
                )
              })}
            </div>
          </fieldset>
        ))}
        <div className="flex flex-wrap items-center gap-3 pt-4">
          <SearchRow initial={state.q} placeholder="이름 · 설명 · 부서 · 태그 검색…" onSearch={(q) => go({ ...state, q, page: 1 })} />
          {filtered && (
            <button type="button" onClick={() => go({ tab: state.tab, q: "", sort: state.sort, page: 1, filters: {} })} className="flex cursor-pointer items-center gap-1 text-sm text-[#464c53] hover:text-[#063a74]">
              <RotateCcw className="size-3.5" aria-hidden /> 검색 조건 초기화
            </button>
          )}
        </div>
      </section>

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-[17px] font-bold">{filtered ? "검색 결과" : AI_TAB_LABEL[tab]} <span className="text-[#063a74]">{(data?.total ?? 0).toLocaleString()}</span>건</p>
        <nav aria-label="정렬" className="flex gap-4 text-[15px]">
          {AI_SORTS.map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={state.sort === s}
              onClick={() => go({ ...state, sort: s, page: 1 })}
              className={`cursor-pointer ${state.sort === s ? "font-bold text-[#1e2124] underline underline-offset-4" : "text-[#464c53]"}`}
            >
              {AI_SORT_LABEL[s]}
            </button>
          ))}
        </nav>
      </div>

      {error ? <ErrorBox message={error} /> : !data ? <LoadingBox /> : data.kinds.length === 0 ? (
        <EmptyBox>AI 모델 · 에이전트 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</EmptyBox>
      ) : data.items.length === 0 ? (
        <EmptyBox>{filtered ? "조건에 맞는 항목이 없습니다. 필터를 줄이거나 검색어를 바꿔 보세요." : "등록된 항목이 없습니다."}</EmptyBox>
      ) : (
        <>
          <ul className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
            {data.items.map((c) => <AiCard key={`${c.kind}-${c.id}`} c={c} />)}
          </ul>
          {totalPages > 1 && <div className="mt-10"><HubPager page={state.page} totalPages={totalPages} onPage={(p) => go({ ...state, page: p })} /></div>}
        </>
      )}
    </HubPageHead>
  )
}

/**
 * AI 자산 카드 — 위쪽 큰 색 띠 대신 배지 줄 왼쪽에 종류 색 아이콘 칸(40px)을 둬 카드 높이를 줄였다(TODO-UI-014).
 * 카드 전체가 상세로 가는 링크 하나이고, 운영 · 스테이징 같은 상태 배지는 오른쪽 위, 소유 부서는 아래 정보 줄 앞에 둔다.
 */
function AiCard({ c }: { c: HubAiCard }) {
  const tone = KIND_TONE[c.kind]
  const Icon = KIND_ICON[c.kind]
  const href = aiCardHref(c)
  const badge = aiStatusBadge(c)
  const stats = aiCardStats(c)
  const label = c.display_name || c.name
  return (
    <li className="flex">
      <Link href={href} className="group flex w-full flex-col rounded-xl border border-[#cdd1d5] px-5 pb-4 pt-4 hover:border-[#063a74]">
        <div className="mb-3 flex items-center gap-2">
          <span className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${tone.head}`} aria-hidden>
            <Icon className={`size-5 ${tone.text}`} strokeWidth={1.75} />
          </span>
          <span className={`whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-bold ${BADGE_CLASS[tone.badge]}`}>{KIND_LABEL[c.kind]}</span>
          <span className="flex-1" />
          {badge && <span className={`shrink-0 whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-bold ${STATUS_TONE[badge.tone]}`}>{badge.label}</span>}
        </div>
        <span className="text-[17px] font-bold leading-snug group-hover:underline">
          {label}
          {c.display_name && c.display_name !== c.name && <span className="block truncate text-[13px] font-normal text-[#464c53]">{c.name}</span>}
        </span>
        {c.description && <p className="mt-1.5 line-clamp-3 text-sm text-[#464c53]">{c.description}</p>}
        <div className="mt-auto border-t border-[#e6e8ea] pt-3 text-[13px] text-[#464c53]">
          {/* 소유 부서는 머리 줄이 좁아 잘리므로 아래 정보 줄 앞에 */}
          <p className="mt-1 truncate">{c.department && <b className="font-bold text-[#33363d]">{c.department} · </b>}{stats.line1}</p>
          {stats.line2 && <p className="mt-1 truncate">{stats.line2}</p>}
        </div>
      </Link>
    </li>
  )
}
