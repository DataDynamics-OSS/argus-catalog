"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Fragment, Suspense, useEffect, useMemo, useState, type FormEvent } from "react"
import { ChevronDown, ChevronRight, Search } from "lucide-react"

import { Tip } from "@/components/tip"
import {
  fetchStdCodeGroups, fetchStdDictionaries, fetchStdDomains, fetchStdTermMappings, fetchStdTerms, fetchStdWords,
  type StdCodeGroup, type StdDictionary, type StdDomain, type StdTerm, type StdTermMapping, type StdWord,
} from "@/features/standards/api"
import { BADGE_CLASS, hubDatasetHref } from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HubPager } from "@/features/hub/hub-pager"
import { HUB_STANDARDS_PATH } from "@/features/hub/menu"
import { domainTypeText, matchesQuery, pageSlice } from "@/features/hub/standards-format"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"

const TABS = ["terms", "words", "domains", "codes"] as const
type Tab = (typeof TABS)[number]
const TAB_LABEL: Record<Tab, string> = { terms: "표준 용어", words: "표준 단어", domains: "도메인", codes: "코드" }
const TAB_COUNT: Record<Tab, keyof StdDictionary> = { terms: "term_count", words: "word_count", domains: "domain_count", codes: "code_group_count" }
const PLACEHOLDER: Record<Tab, string> = {
  terms: "용어명 · 영문명 · 물리명 (예: 고객번호, CUST_NO)",
  words: "단어 · 영문명 · 약어",
  domains: "도메인명 · 그룹 · 타입",
  codes: "코드 그룹 · 코드 값 · 코드명",
}
const PAGE_SIZE = 20
const DICT_STATUS_LABEL: Record<string, string> = { ACTIVE: "사용 중", INACTIVE: "비활성", DEPRECATED: "사용 중지" }
const WORD_TYPE_LABEL: Record<string, string> = { GENERAL: "일반", SUFFIX: "분류어", PREFIX: "접두어" }
const MAPPING_LABEL: Record<string, { label: string; cls: string }> = {
  MATCHED: { label: "일치", cls: "bg-[#e8f5e9] text-[#1b5e20]" },
  SIMILAR: { label: "유사", cls: "bg-[#e6eefb] text-[#063a74]" },
  VIOLATION: { label: "타입 불일치", cls: "bg-[#fff3e0] text-[#8a4b00]" },
}

type State = { dict: number | null; tab: Tab; q: string; page: number }

function stateHref(s: State): string {
  const sp = new URLSearchParams()
  if (s.dict != null) sp.set("dict", String(s.dict))
  if (s.tab !== "terms") sp.set("tab", s.tab)
  if (s.q.trim()) sp.set("q", s.q.trim())
  if (s.page > 1) sp.set("page", String(s.page))
  const qs = sp.toString()
  return qs ? `${HUB_STANDARDS_PATH}?${qs}` : HUB_STANDARDS_PATH
}

/** 데이터 표준 — 표준 사전의 용어 · 단어 · 도메인 · 코드를 찾아보는 읽기 화면(TODO-UI-003, 목업 12-standards-*.png). 편집은 관리 콘솔. */
export default function HubStandardsPage() {
  return (
    <Suspense>
      <HubStandardsInner />
    </Suspense>
  )
}

function HubStandardsInner() {
  const router = useRouter()
  const params = useSearchParams()
  const { isMenuAllowed, loaded } = usePermissions()
  const allowed = isMenuAllowed("standards")

  const tabParam = params.get("tab") ?? ""
  const pageParam = Number(params.get("page") ?? "1")
  const dictParam = Number(params.get("dict"))
  const state: State = {
    dict: Number.isInteger(dictParam) && dictParam > 0 ? dictParam : null,
    tab: (TABS as readonly string[]).includes(tabParam) ? (tabParam as Tab) : "terms",
    q: params.get("q") ?? "",
    page: Number.isInteger(pageParam) && pageParam > 0 ? pageParam : 1,
  }

  const [dicts, setDicts] = useState<StdDictionary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [input, setInput] = useState(state.q)

  useEffect(() => setInput(state.q), [state.q])
  useEffect(() => {
    if (!loaded || !allowed) return
    fetchStdDictionaries().then(setDicts).catch((e) => setError(errorMessage(e) ?? "표준 사전 목록을 불러오지 못했습니다."))
  }, [loaded, allowed])

  // 사전을 고르지 않았으면 사용 중인 첫 사전
  const dict = useMemo(() => {
    if (!dicts || dicts.length === 0) return null
    return dicts.find((d) => d.id === state.dict) ?? dicts.find((d) => d.status === "ACTIVE") ?? dicts[0]!
  }, [dicts, state.dict])

  const go = (next: Partial<State>) => router.push(stateHref({ ...state, dict: dict?.id ?? state.dict, page: 1, ...next }))

  function submit(e: FormEvent) {
    e.preventDefault()
    go({ q: input })
  }

  const trail = ["데이터 찾기", "데이터 표준"]

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={trail} title="데이터 표준">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">데이터 표준 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }

  return (
    <HubPageHead trail={trail} title="데이터 표준">
      <p className="mb-6 rounded-xl bg-[#f4f5f6] px-6 py-4 text-[15px] text-[#33363d]">
        전사 표준 사전의 용어 · 단어 · 도메인 · 코드를 확인할 수 있습니다. 표준 용어는 데이터셋 컬럼과 매핑되어, 컬럼이 무엇을 뜻하는지 알려 줍니다.
      </p>

      {error && <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">{error}</p>}
      {!error && dicts === null && <p className="py-10 text-center text-sm text-[#464c53]">불러오는 중…</p>}
      {dicts && dicts.length === 0 && (
        <p className="rounded-xl border border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">등록된 표준 사전이 없습니다.</p>
      )}

      {dict && (
        <>
          <div role="tablist" aria-label="표준 종류" className="flex flex-wrap">
            {TABS.map((t) => {
              const on = t === state.tab
              return (
                <button
                  key={t}
                  type="button"
                  role="tab"
                  aria-selected={on}
                  onClick={() => { setInput(""); go({ tab: t, q: "" }) }}
                  className={`min-h-12 flex-1 cursor-pointer border px-4 text-[15px] font-bold ${on ? "border-[#063a74] bg-[#063a74] text-white" : "border-[#cdd1d5] bg-white text-[#1e2124]"}`}
                >
                  {TAB_LABEL[t]} <span className={on ? "text-white" : "text-[#063a74]"}>{Number(dict[TAB_COUNT[t]]).toLocaleString()}</span>
                </button>
              )
            })}
          </div>

          <form role="search" onSubmit={submit} className="mt-5 flex flex-wrap items-center gap-2 rounded-xl border border-[#cdd1d5] px-5 py-4">
            <label htmlFor="hub-std-dict" className="text-sm font-bold">표준 사전</label>
            <select
              id="hub-std-dict"
              value={dict.id}
              onChange={(e) => { setInput(""); go({ dict: Number(e.target.value), q: "" }) }}
              className="h-11 rounded-md border border-[#cdd1d5] bg-white px-3 text-[15px]"
            >
              {dicts!.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.dict_name}{d.version ? ` ${d.version}` : ""}{d.status !== "ACTIVE" ? ` (${DICT_STATUS_LABEL[d.status] ?? d.status})` : ""}
                </option>
              ))}
            </select>
            <label htmlFor="hub-std-q" className="sr-only">검색어</label>
            <div className="relative min-w-[220px] flex-1">
              <input
                id="hub-std-q"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={PLACEHOLDER[state.tab]}
                className="h-11 w-full rounded-md border border-[#cdd1d5] bg-white px-4 pr-10 text-[15px] outline-none focus:border-[#063a74]"
              />
              <Search className="pointer-events-none absolute right-3 top-3 size-5 text-[#464c53]" aria-hidden />
            </div>
            <button type="submit" className="h-11 cursor-pointer rounded-md bg-[#063a74] px-5 text-[15px] font-bold text-white">검색</button>
          </form>
          {dict.description && <p className="mt-2 text-[13px] text-[#464c53]">{dict.description}</p>}

          <div className="mt-6">
            {state.tab === "terms" && <TermsTab dictId={dict.id} q={state.q} page={state.page} onPage={(p) => router.push(stateHref({ ...state, dict: dict.id, page: p }))} />}
            {state.tab === "words" && <WordsTab dictId={dict.id} q={state.q} page={state.page} onPage={(p) => router.push(stateHref({ ...state, dict: dict.id, page: p }))} />}
            {state.tab === "domains" && <DomainsTab dictId={dict.id} q={state.q} page={state.page} onPage={(p) => router.push(stateHref({ ...state, dict: dict.id, page: p }))} />}
            {state.tab === "codes" && <CodesTab dictId={dict.id} q={state.q} page={state.page} onPage={(p) => router.push(stateHref({ ...state, dict: dict.id, page: p }))} />}
          </div>
        </>
      )}
    </HubPageHead>
  )
}

type TabProps = { dictId: number; q: string; page: number; onPage: (p: number) => void }

/** 목록 불러오기 — 사전 · 검색어가 바뀌면 다시. */
function useList<T>(load: () => Promise<T[]>, deps: unknown[]): { items: T[] | null; error: string | null } {
  const [items, setItems] = useState<T[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    setItems(null)
    setError(null)
    load().then((r) => alive && setItems(r)).catch((e) => alive && setError(errorMessage(e) ?? "불러오지 못했습니다."))
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  return { items, error }
}

function ListFrame<T>({ items, error, q, page, onPage, render, empty }: {
  items: T[] | null; error: string | null; q: string; page: number; onPage: (p: number) => void
  render: (rows: T[]) => React.ReactNode; empty: string
}) {
  if (error) return <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">{error}</p>
  if (items === null) return <p className="py-10 text-center text-sm text-[#464c53]">불러오는 중…</p>
  const slice = pageSlice(items, page, PAGE_SIZE)
  return (
    <>
      <p className="mb-3 text-[15px] font-bold">
        {q ? <>“{q}” </> : null}전체 <span className="text-[#063a74]">{items.length.toLocaleString()}</span>건
      </p>
      {items.length === 0 ? (
        <p className="rounded-xl border border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">{q ? "검색 결과가 없습니다. 낱말을 줄여 보세요." : empty}</p>
      ) : (
        <>
          {render(slice.items)}
          {slice.totalPages > 1 && <div className="mt-8"><HubPager page={slice.page} totalPages={slice.totalPages} onPage={onPage} /></div>}
        </>
      )}
    </>
  )
}

function Table({ head, children, minWidth = 860 }: { head: React.ReactNode; children: React.ReactNode; minWidth?: number }) {
  return (
    <div className="overflow-x-auto border-t-2 border-[#1e2124]">
      <table className="w-full text-sm" style={{ minWidth }}>
        <thead className="bg-[#f4f5f6] text-left">{head}</thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

const TH = "px-4 py-3 font-bold"
const TD = "px-4 py-3 align-top"

function TermsTab({ dictId, q, page, onPage }: TabProps) {
  // 용어는 서버가 용어명 · 물리명 · 영문명으로 찾는다
  const { items, error } = useList<StdTerm>(() => fetchStdTerms(dictId, q), [dictId, q])
  const [open, setOpen] = useState<number | null>(null)
  return (
    <ListFrame items={items} error={error} q={q} page={page} onPage={onPage} empty="등록된 표준 용어가 없습니다." render={(rows) => (
      <Table head={
        <tr>
          <th className={`w-8 ${TH}`}><span className="sr-only">펼치기</span></th>
          <th className={TH}>표준 용어</th>
          <th className={TH}>영문명</th>
          <th className={TH}>물리명</th>
          <th className={TH}>도메인</th>
          <th className={TH}>타입</th>
          <th className={TH}>설명</th>
          <th className={`text-right ${TH}`}>사용 컬럼</th>
        </tr>
      }>
        {rows.map((t) => {
          const isOpen = open === t.id
          return (
            <Fragment key={t.id}>
              <tr className="cursor-pointer border-b border-[#e6e8ea] hover:bg-[#f8f9fa]" onClick={() => setOpen(isOpen ? null : t.id)}>
                <td className={TD}>
                  <Tip label={isOpen ? "접기" : "자세히"}>
                    <button type="button" aria-expanded={isOpen} aria-label={`${t.term_name} 자세히`} className="cursor-pointer">
                      {isOpen ? <ChevronDown className="size-4" aria-hidden /> : <ChevronRight className="size-4" aria-hidden />}
                    </button>
                  </Tip>
                </td>
                <td className={`${TD} font-bold`}>{t.term_name}</td>
                <td className={TD}>{t.term_english}</td>
                <td className={TD}><code className="rounded bg-[#f4f5f6] px-1.5 py-0.5 text-[13px]">{t.physical_name}</code></td>
                <td className={TD}>{t.domain_name && <span className={`rounded px-2 py-0.5 text-xs font-bold ${BADGE_CLASS.api}`}>{t.domain_name}</span>}</td>
                <td className={`${TD} font-mono text-[13px]`}>{t.domain_data_type}</td>
                <td className={TD}>{t.description}</td>
                <td className={`${TD} text-right font-bold text-[#063a74]`}>{t.mapping_count.toLocaleString()}</td>
              </tr>
              {isOpen && (
                <tr className="border-b border-[#e6e8ea] bg-[#f8f9fa]">
                  <td />
                  <td colSpan={7} className="px-4 py-4"><TermDetail term={t} /></td>
                </tr>
              )}
            </Fragment>
          )
        })}
      </Table>
    )} />
  )
}

function TermDetail({ term }: { term: StdTerm }) {
  const [mappings, setMappings] = useState<StdTermMapping[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    if (term.mapping_count === 0) { setMappings([]); return }
    fetchStdTermMappings(term.id).then(setMappings).catch((e) => setError(errorMessage(e) ?? "불러오지 못했습니다."))
  }, [term.id, term.mapping_count])

  // 데이터셋별로 컬럼을 묶는다
  const byDataset = useMemo(() => {
    const m = new Map<number, { name: string; columns: StdTermMapping[] }>()
    for (const x of mappings ?? []) {
      const g = m.get(x.dataset_id) ?? { name: x.dataset_name ?? `#${x.dataset_id}`, columns: [] }
      g.columns.push(x)
      m.set(x.dataset_id, g)
    }
    return [...m.entries()]
  }, [mappings])

  return (
    <div className="flex flex-col gap-4 text-sm">
      {term.words.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="w-24 font-bold">구성 단어</span>
          {[...term.words].sort((a, b) => a.ordinal - b.ordinal).map((w) => (
            <span key={`${w.ordinal}-${w.word_id}`} className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>
              {w.word_name} <span className="font-mono">{w.word_abbr}</span>
            </span>
          ))}
        </div>
      )}
      <div className="flex flex-wrap items-start gap-2">
        <span className="w-24 shrink-0 font-bold">사용 컬럼</span>
        <div className="min-w-0 flex-1">
          {error && <span className="text-[#8f1d1d]">{error}</span>}
          {!error && mappings === null && <span className="text-[#464c53]">불러오는 중…</span>}
          {mappings && mappings.length === 0 && <span className="text-[#464c53]">이 용어로 매핑된 컬럼이 없습니다.</span>}
          {byDataset.length > 0 && (
            <ul className="flex flex-col gap-2">
              {byDataset.map(([id, g]) => (
                <li key={id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <Link href={hubDatasetHref(id)} className="font-bold text-[#063a74] hover:underline">{g.name} ›</Link>
                  {g.columns.map((c) => {
                    const m = MAPPING_LABEL[c.mapping_type]
                    return (
                      <span key={c.id} className="inline-flex items-center gap-1 font-mono text-[13px]">
                        {c.column_name ?? `#${c.schema_id}`}
                        {m && c.mapping_type !== "MATCHED" && <span className={`rounded px-1.5 py-0.5 font-sans text-[11px] ${m.cls}`}>{m.label}</span>}
                      </span>
                    )
                  })}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  )
}

function WordsTab({ dictId, q, page, onPage }: TabProps) {
  const { items, error } = useList<StdWord>(() => fetchStdWords(dictId), [dictId])
  const shown = useMemo(() => items && items.filter((w) => matchesQuery(q, w.word_name, w.word_english, w.word_abbr, w.description)), [items, q])
  return (
    <ListFrame items={shown} error={error} q={q} page={page} onPage={onPage} empty="등록된 표준 단어가 없습니다." render={(rows) => (
      <Table head={
        <tr>
          <th className={TH}>단어</th>
          <th className={TH}>영문명</th>
          <th className={TH}>약어</th>
          <th className={TH}>유형</th>
          <th className={TH}>설명</th>
          <th className={`text-right ${TH}`}>사용 용어</th>
        </tr>
      }>
        {rows.map((w) => (
          <tr key={w.id} className="border-b border-[#e6e8ea]">
            <td className={`${TD} font-bold`}>
              {w.word_name}
              {w.is_forbidden === "true" && <span className="ml-2 rounded bg-[#fde2e2] px-1.5 py-0.5 text-[11px] font-bold text-[#8f1d1d]">금칙어</span>}
            </td>
            <td className={TD}>{w.word_english}</td>
            <td className={TD}><code className="rounded bg-[#f4f5f6] px-1.5 py-0.5 text-[13px]">{w.word_abbr}</code></td>
            <td className={TD}>{WORD_TYPE_LABEL[w.word_type] ?? w.word_type}</td>
            <td className={TD}>{w.description}</td>
            <td className={`${TD} text-right`}>{w.term_count.toLocaleString()}</td>
          </tr>
        ))}
      </Table>
    )} />
  )
}

function DomainsTab({ dictId, q, page, onPage }: TabProps) {
  const { items, error } = useList<StdDomain>(() => fetchStdDomains(dictId), [dictId])
  const shown = useMemo(() => items && items.filter((d) => matchesQuery(q, d.domain_name, d.domain_group, d.data_type, d.description, d.code_group_name)), [items, q])
  return (
    <ListFrame items={shown} error={error} q={q} page={page} onPage={onPage} empty="등록된 도메인이 없습니다." render={(rows) => (
      <Table head={
        <tr>
          <th className={TH}>도메인</th>
          <th className={TH}>그룹</th>
          <th className={TH}>타입 · 길이</th>
          <th className={TH}>코드 그룹</th>
          <th className={TH}>설명</th>
          <th className={`text-right ${TH}`}>사용 용어</th>
        </tr>
      }>
        {rows.map((d) => (
          <tr key={d.id} className="border-b border-[#e6e8ea]">
            <td className={`${TD} font-bold`}>{d.domain_name}</td>
            <td className={TD}>{d.domain_group}</td>
            <td className={`${TD} font-mono text-[13px]`}>{domainTypeText(d)}</td>
            <td className={TD}>{d.code_group_name}</td>
            <td className={TD}>{d.description}</td>
            <td className={`${TD} text-right`}>{d.term_count.toLocaleString()}</td>
          </tr>
        ))}
      </Table>
    )} />
  )
}

function CodesTab({ dictId, q, page, onPage }: TabProps) {
  const { items, error } = useList<StdCodeGroup>(() => fetchStdCodeGroups(dictId), [dictId])
  // 그룹 이름뿐 아니라 코드 값 · 코드명으로도 찾는다
  const shown = useMemo(() => items && items.filter((g) =>
    matchesQuery(q, g.group_name, g.group_english, g.description)
    || g.values.some((v) => matchesQuery(q, v.code_value, v.code_name, v.code_english))), [items, q])
  return (
    <ListFrame items={shown} error={error} q={q} page={page} onPage={onPage} empty="등록된 코드 그룹이 없습니다." render={(rows) => (
      <ul className="flex flex-col gap-3">
        {rows.map((g) => (
          <li key={g.id}>
            <details className="group rounded-xl border border-[#cdd1d5]" open={!!q}>
              <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 px-5 py-4">
                <ChevronRight className="size-4 transition-transform group-open:rotate-90" aria-hidden />
                <span className="text-base font-bold">{g.group_name}</span>
                {g.group_english && <span className="font-mono text-[13px] text-[#464c53]">{g.group_english}</span>}
                <span className="text-[13px] text-[#464c53]">코드 {g.values.length.toLocaleString()}개</span>
                {g.description && <span className="w-full pl-7 text-[13px] text-[#464c53]">{g.description}</span>}
              </summary>
              {g.values.length === 0 ? (
                <p className="border-t border-[#e6e8ea] px-5 py-4 text-sm text-[#464c53]">등록된 코드 값이 없습니다.</p>
              ) : (
                <div className="overflow-x-auto border-t border-[#e6e8ea]">
                  <table className="w-full min-w-[560px] text-sm">
                    <thead className="bg-[#f4f5f6] text-left">
                      <tr><th className={TH}>코드 값</th><th className={TH}>코드명</th><th className={TH}>영문명</th><th className={TH}>설명</th></tr>
                    </thead>
                    <tbody>
                      {[...g.values].sort((a, b) => a.sort_order - b.sort_order).map((v) => (
                        <tr key={v.id} className={`border-t border-[#e6e8ea] ${v.is_active === "false" ? "text-[#8a8f95]" : ""}`}>
                          <td className={`${TD} font-mono text-[13px]`}>{v.code_value}</td>
                          <td className={TD}>{v.code_name}{v.is_active === "false" && <span className="ml-1 text-xs">(사용 안 함)</span>}</td>
                          <td className={TD}>{v.code_english}</td>
                          <td className={TD}>{v.description}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </details>
          </li>
        ))}
      </ul>
    )} />
  )
}
