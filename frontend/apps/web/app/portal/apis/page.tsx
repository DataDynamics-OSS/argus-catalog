"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useMemo, useState, type FormEvent } from "react"
import { RotateCcw, Search } from "lucide-react"

import { fetchApis, fetchApiStats, type ApiStats, type ApiSummary } from "@/features/apis/api"
import { API_STATUS_LABEL, protocolLabel } from "@/features/apis/components/apis-constants"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HubPager } from "@/features/hub/hub-pager"
import {
  BADGE_CLASS, HUB_API_SORTS, HUB_API_STATUSES, hubApiHref, hubApiListHref, parseHubApiList, ymd,
  type HubApiListState,
} from "@/features/hub/format"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"

const PAGE_SIZE = 20
const SORT_LABEL: Record<(typeof HUB_API_SORTS)[number], string> = { updated: "최신순", name: "이름순" }
const STATUS_LABEL: Record<(typeof HUB_API_STATUSES)[number], string> = { published: "이용 가능", deprecated: "사용 중단 예정" }

/** 설명 첫 부분 — 마크다운 기호를 걷어 두 줄로 보인다. */
function excerpt(text: string | null): string {
  if (!text) return ""
  return text.replace(/```[\s\S]*?```/g, " ").replace(/[#>*_`|[\]]/g, "").replace(/\s+/g, " ").trim()
}

/** 오픈 API 목록 — 공공데이터포털 "오픈API 목록"을 본뜬 포털 화면(TODO-UI-003). 포털에는 게시 · 사용 중단 API 만 보인다. */
export default function HubApisPage() {
  return (
    <Suspense>
      <HubApisInner />
    </Suspense>
  )
}

function HubApisInner() {
  const router = useRouter()
  const params = useSearchParams()
  const state = useMemo(() => parseHubApiList(params), [params])
  const { q, status, protocol, category, sort, page } = state
  const { isMenuAllowed, loaded } = usePermissions()
  const allowed = isMenuAllowed("apis")

  const [input, setInput] = useState(q)
  const [stats, setStats] = useState<ApiStats | null>(null)
  const [list, setList] = useState<{ items: ApiSummary[]; total: number } | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => setInput(q), [q])
  useEffect(() => {
    if (!loaded || !allowed) return
    fetchApiStats().then(setStats).catch(() => setStats(null))
  }, [loaded, allowed])

  useEffect(() => {
    if (!loaded || !allowed) return
    let alive = true
    setList(null)
    setError(null)
    fetchApis({ search: q, status, protocol, category, sort: sort as "updated" | "name", page, pageSize: PAGE_SIZE })
      .then((r) => alive && setList({ items: r.items, total: r.total }))
      .catch((e) => alive && setError(errorMessage(e) ?? "API 목록을 불러오지 못했습니다."))
    return () => { alive = false }
  }, [loaded, allowed, q, status, protocol, category, sort, page])

  function go(next: Partial<HubApiListState>) {
    router.push(hubApiListHref({ ...state, page: 1, ...next }))
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    go({ q: input })
  }

  const trail = ["데이터 찾기", "API 목록"]

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={trail} title="오픈 API 목록">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">API 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }

  const protocols = (stats?.by_protocol ?? []).filter((p) => p.name)
  const categories = (stats?.by_category ?? []).filter((c) => c.name)
  const filtered = !!(q || protocol || category || status !== "published")

  return (
    <HubPageHead trail={trail} title="오픈 API 목록">
      {/* 검색 상자 */}
      <div className="rounded-xl bg-[#f4f5f6] px-6 py-7">
        <p className="mb-4 text-center text-lg font-bold">
          {q ? <>“{q}” 검색 결과</> : <>현재 <span className="text-[#063a74]">{list ? list.total.toLocaleString() : "…"}</span>건의 {STATUS_LABEL[status as keyof typeof STATUS_LABEL]} API가 있습니다</>}
        </p>
        <form role="search" onSubmit={submit} className="mx-auto flex max-w-[640px] gap-2">
          <label htmlFor="hub-api-q" className="sr-only">검색어</label>
          <div className="relative min-w-0 flex-1">
            <input
              id="hub-api-q"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="API 이름 · 설명에 들어 있는 낱말로 찾아 보세요"
              className="h-11 w-full rounded-md border border-[#cdd1d5] bg-white px-4 pr-10 text-[15px] outline-none focus:border-[#063a74]"
            />
            <Search className="pointer-events-none absolute right-3 top-3 size-5 text-[#464c53]" aria-hidden />
          </div>
          <button type="submit" className="h-11 cursor-pointer rounded-md bg-[#063a74] px-5 text-[15px] font-bold text-white">검색</button>
        </form>

        <div className="mx-auto mt-5 flex max-w-[1100px] flex-col gap-3 border-t border-[#cdd1d5] pt-4 text-sm">
          <FilterRow label="상태">
            {HUB_API_STATUSES.map((s) => (
              <Choice key={s} on={status === s} onClick={() => go({ status: s })}>{STATUS_LABEL[s]}</Choice>
            ))}
          </FilterRow>
          {protocols.length > 0 && (
            <FilterRow label="API 유형">
              <Choice on={!protocol} onClick={() => go({ protocol: "" })}>전체</Choice>
              {protocols.map((p) => (
                <Choice key={p.name} on={protocol === p.name} onClick={() => go({ protocol: p.name })}>{protocolLabel(p.name)}</Choice>
              ))}
            </FilterRow>
          )}
          {categories.length > 0 && (
            <FilterRow label="분류">
              <Choice on={!category} onClick={() => go({ category: "" })}>전체</Choice>
              {categories.map((c) => (
                <Choice key={c.name} on={category === c.name} onClick={() => go({ category: c.name })}>{c.name}</Choice>
              ))}
            </FilterRow>
          )}
          {filtered && (
            <button type="button" onClick={() => router.push(hubApiListHref({}))} className="flex w-fit cursor-pointer items-center gap-1 text-[#464c53] hover:underline">
              <RotateCcw className="size-3.5" aria-hidden /> 검색조건 초기화
            </button>
          )}
        </div>
      </div>

      <div className="mt-8 flex items-center justify-between">
        <h2 className="text-2xl font-extrabold">
          오픈 API <span className="text-lg font-medium">({list ? list.total.toLocaleString() : "…"}건)</span>
        </h2>
        <div className="flex gap-3 text-[13px]">
          {HUB_API_SORTS.map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => go({ sort: s })}
              className={`cursor-pointer ${s === sort ? "font-bold text-[#1e2124] underline underline-offset-4" : "text-[#464c53]"}`}
            >
              {SORT_LABEL[s]}
            </button>
          ))}
        </div>
      </div>

      {error && <p className="mt-6 rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">{error}</p>}
      {!error && list === null && <p className="mt-10 text-center text-sm text-[#464c53]">불러오는 중…</p>}
      {list && list.items.length === 0 && (
        <p className="mt-4 rounded-xl border border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">
          {filtered ? "조건에 맞는 API가 없습니다. 검색어를 줄이거나 조건을 풀어 보세요." : "등록된 API가 없습니다."}
        </p>
      )}
      {list && list.items.length > 0 && (
        <div className="mt-4 flex flex-col gap-10">
          <ul className="flex flex-col gap-3">
            {list.items.map((a) => <ApiRow key={a.id} a={a} />)}
          </ul>
          {list.total > PAGE_SIZE && (
            <HubPager page={page} totalPages={Math.ceil(list.total / PAGE_SIZE)} onPage={(p) => router.push(hubApiListHref({ ...state, page: p }))} />
          )}
        </div>
      )}
    </HubPageHead>
  )
}

function FilterRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-2">
      <span className="w-20 shrink-0 font-bold">{label}</span>
      {children}
    </div>
  )
}

function Choice({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={`min-h-8 cursor-pointer rounded-full border px-3 text-[13px] ${on ? "border-[#063a74] bg-[#063a74] font-bold text-white" : "border-[#cdd1d5] bg-white text-[#1e2124] hover:border-[#063a74]"}`}
    >
      {children}
    </button>
  )
}

function ApiRow({ a }: { a: ApiSummary }) {
  const text = excerpt(a.description)
  const provider = a.department || a.owner?.department || a.owner_email || ""
  return (
    <li className="flex flex-wrap items-start gap-4 rounded-xl border border-[#cdd1d5] px-6 py-5 hover:border-[#063a74]">
      <div className="flex min-w-0 flex-[1_1_480px] flex-col gap-2">
        <div className="flex flex-wrap gap-1.5">
          <span className={`rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.api}`}>{protocolLabel(a.protocol) ?? "API"}</span>
          {a.category && <span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{a.category}</span>}
          {a.status === "deprecated" && <span className="rounded bg-[#fff3e0] px-2 py-0.5 text-xs font-bold text-[#8a4b00]">{API_STATUS_LABEL.deprecated}</span>}
        </div>
        <Link href={hubApiHref(a.name)} className="text-[17px] font-bold hover:underline">
          {a.display_name || a.name} ›
        </Link>
        {a.display_name && <span className="-mt-1 text-[13px] text-[#464c53]">{a.name}</span>}
        {text && <p className="line-clamp-2 text-sm leading-relaxed text-[#464c53]">{text}</p>}
        <p className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-[#464c53]">
          {provider && <span><b className="text-[#1e2124]">제공</b> {provider}</span>}
          <span><b className="text-[#1e2124]">버전</b> {a.version}</span>
          <span><b className="text-[#1e2124]">기능</b> {a.endpoint_count.toLocaleString()}개</span>
          <span><b className="text-[#1e2124]">수정일</b> {ymd(a.updated_at)}</span>
        </p>
      </div>
      <Link href={hubApiHref(a.name)} className="ml-auto shrink-0 rounded-md border border-[#063a74] px-4 py-2 text-center text-sm font-bold text-[#063a74]">
        상세 보기
      </Link>
    </li>
  )
}
