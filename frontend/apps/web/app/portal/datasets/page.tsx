"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState, type FormEvent } from "react"
import { ChevronUp, Eye, Plus, RotateCcw, Search, Star } from "lucide-react"

import { Tip } from "@/components/tip"
import { fetchMyAccessStatuses, type MyAccessStatus } from "@/features/access/api"
import { MY_STATUS_BADGE, requestFormHref } from "@/features/access/labels"
import { fetchDataset } from "@/features/datasets/api"
import type { DatasetDetail } from "@/features/datasets/data/schema"
import { datasourceTypeLabel } from "@/features/datasources/datasource-configs"
import {
  fetchHubFacets,
  fetchHubSearch,
  type HubAssetItem,
  type HubAssetKind,
  type HubDatasetItem,
  type HubFacetCategory,
  type HubFacetTaxonomy,
  type HubFacets,
  type HubSearchResponse,
  type HubSort,
  type HubTab,
} from "@/features/hub/api"
import {
  BADGE_CLASS,
  hasHubFilter,
  hubAgentHref,
  hubApiHref,
  hubDatasetHref,
  hubListHref,
  hubMcpHref,
  hubModelHref,
  hubOciModelHref,
  parseHubList,
  ymd,
  type BadgeTone,
  type HubListFilterKey,
  type HubListState,
} from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import {
  categoryIndex,
  categoryLabel,
  childrenOf,
  expandedParents,
  PATH_SEP,
  toggleCategory,
  UNCATEGORIZED,
  type CategoryNode,
} from "@/features/hub/taxonomy"
import { aiListHref } from "@/features/hub/ai-format"
import { HubPager } from "@/features/hub/hub-pager"
import { usePermissions } from "@/features/permissions/use-permissions"
import { datasetExcerpt } from "@/features/search/excerpt"
import { errorMessage } from "@/lib/notify"

const TABS: readonly HubTab[] = ["all", "dataset", "api", "model", "agent"]
const TAB_LABEL: Record<HubTab, string> = {
  all: "전체", dataset: "데이터셋", api: "오픈 API", model: "AI 모델", agent: "AI Agent · MCP",
}
const SORTS: readonly HubSort[] = ["relevance", "views", "updated", "rating"]
const SORT_LABEL: Record<HubSort, string> = { relevance: "정확도순", views: "조회순", updated: "최신순", rating: "평점순" }
const PAGE_SIZE = 10
/** 자산 유형마다 볼 수 있는 메뉴(하나라도 열려 있으면 그 유형을 보인다) */
const TYPE_MENUS: Record<Exclude<HubTab, "all">, string[]> = {
  dataset: ["datasets"], api: ["apis"], model: ["models", "oci-hub"], agent: ["ai-agents", "mcp-servers"],
}
const SECTION_KEY = { dataset: "datasets", api: "apis", model: "models", agent: "agents" } as const

/** 데이터 목록 — 공공데이터포털 "데이터목록"을 본뜬 검색 · 목록(TODO-UI-003, 목업 01-list-*.png). */
export default function HubDatasetsPage() {
  return (
    <Suspense>
      <HubDatasetsInner />
    </Suspense>
  )
}

function HubDatasetsInner() {
  const router = useRouter()
  const params = useSearchParams()
  const state = parseHubList(params, TABS, SORTS)
  const tab = state.tab as HubTab
  const sort = state.sort as HubSort
  const { isMenuAllowed, canUseFeature, loaded } = usePermissions()
  const types = (Object.keys(TYPE_MENUS) as Exclude<HubTab, "all">[]).filter((t) => TYPE_MENUS[t].some((m) => isMenuAllowed(m)))
  const canRequest = canUseFeature("access.request")

  const [input, setInput] = useState(state.q)
  const [filterOpen, setFilterOpen] = useState(hasHubFilter(state))
  const [facets, setFacets] = useState<HubFacets | null>(null)
  const [result, setResult] = useState<HubSearchResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [access, setAccess] = useState<Record<number, MyAccessStatus>>({})

  // 주소가 바뀔 때마다 다시 찾는다 — 조건을 문자열 하나로 묶어 의존성으로
  const key = hubListHref(state)

  useEffect(() => setInput(state.q), [state.q])
  useEffect(() => {
    fetchHubFacets().then(setFacets).catch(() => setFacets(null))
  }, [])

  useEffect(() => {
    if (!loaded) return
    let alive = true
    setError(null)
    setResult(null)
    const s = parseHubList(new URLSearchParams(key.split("?")[1] ?? ""), TABS, SORTS)
    fetchHubSearch({
      q: s.q, tab: s.tab as HubTab, sort: s.sort as HubSort, page: s.page, pageSize: PAGE_SIZE,
      types: s.type, categories: s.cat, platforms: s.pf, formats: s.fmt, orgs: s.org, aiReady: s.ai,
    })
      .then((r) => {
        if (!alive) return
        setResult(r)
        // 보이는 데이터셋의 내 이용 상태(배지 · 신청 버튼) — 한 번에 조회
        const ids = r.datasets.items.map((d) => d.id)
        if (ids.length) fetchMyAccessStatuses(ids).then((m) => alive && setAccess(m))
      })
      .catch((e) => alive && setError(errorMessage(e) ?? "검색하지 못했습니다."))
    return () => { alive = false }
  }, [loaded, key])

  const go = (next: Partial<HubListState>) => router.push(hubListHref({ ...state, page: 1, ...next }))

  function submit(e: FormEvent) {
    e.preventDefault()
    go({ q: input })
  }

  function toggle(k: HubListFilterKey, v: string) {
    const cur = state[k]
    go({ [k]: cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v] })
  }

  // 적용된 조건 칩 — 선택지 이름으로
  const chips: { label: string; remove: () => void }[] = []
  const catIndex = categoryIndex(facets?.taxonomies ?? [])
  const fmtName = new Map(facets?.formats.map((f) => [f.value, f.label] as const) ?? [])
  const pfName = new Map(facets?.platforms.map((p) => [p.value, p.label] as const) ?? [])
  const orgName = new Map(facets?.orgs.map((o) => [String(o.id), o.name] as const) ?? [])
  const names: Record<HubListFilterKey, (v: string) => string> = {
    cat: (v) => (v === UNCATEGORIZED ? "미분류" : categoryLabel(catIndex, Number(v)) ?? v),
    type: (v) => TAB_LABEL[v as HubTab] ?? v,
    pf: (v) => pfName.get(v) ?? datasourceTypeLabel(v),
    fmt: (v) => fmtName.get(v) ?? v,
    org: (v) => orgName.get(v) ?? v,
  }
  for (const k of ["cat", "type", "pf", "fmt", "org"] as const) {
    for (const v of state[k]) chips.push({ label: names[k](v), remove: () => toggle(k, v) })
  }
  if (state.ai) chips.push({ label: "AI-Ready 충족", remove: () => go({ ai: false }) })

  const filtered = hasHubFilter(state)
  const counts = result?.counts
  const visibleTabs: HubTab[] = ["all", ...types]
  const activeTab: HubTab = visibleTabs.includes(tab) ? tab : "all"
  const loading = !result && !error
  const trail = ["데이터 찾기", "데이터 목록"]

  if (loaded && types.length === 0) {
    return (
      <HubPageHead trail={trail} title="데이터 목록">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">데이터를 볼 수 있는 메뉴 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }

  return (
    <HubPageHead trail={trail} title="데이터 목록">
      {/* 검색 상자 · 검색 조건 */}
      <div className="rounded-xl bg-[#f4f5f6] px-4 py-7 md:px-8">
        <p className="mb-4 text-center text-xl font-bold">
          {state.q || filtered ? (
            <>조건에 맞는 데이터 <span className="text-[#063a74]">{counts ? counts.all.toLocaleString() : "…"}</span>건</>
          ) : (
            <>현재 <span className="text-[#063a74]">{counts ? counts.all.toLocaleString() : "…"}</span>건의 데이터가 있습니다.</>
          )}
        </p>
        <form role="search" onSubmit={submit} className="mx-auto flex max-w-[680px] flex-wrap gap-2">
          <label htmlFor="hub-list-q" className="sr-only">검색어</label>
          <div className="relative min-w-0 flex-[1_1_280px]">
            <input
              id="hub-list-q"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="데이터명을 입력해 주세요"
              className="h-12 w-full rounded-md border border-[#cdd1d5] bg-white px-4 pr-11 text-[15px] outline-none focus:border-[#063a74]"
            />
            <Tip label="검색">
              <button type="submit" aria-label="검색" className="absolute right-1 top-1 flex size-10 cursor-pointer items-center justify-center text-[#464c53]">
                <Search className="size-5" aria-hidden />
              </button>
            </Tip>
          </div>
          <button
            type="button"
            aria-expanded={filterOpen}
            aria-controls="hub-list-filter"
            onClick={() => setFilterOpen((v) => !v)}
            className="flex h-12 cursor-pointer items-center gap-1.5 rounded-md bg-[#063a74] px-5 text-[15px] font-bold text-white"
          >
            <Search className="size-4" aria-hidden /> {filterOpen ? "검색조건 닫기" : "검색조건 열기"}
          </button>
        </form>

        {filterOpen && (
          <div id="hub-list-filter" className="mt-6 rounded-xl border border-[#cdd1d5] bg-white px-5 py-5 md:px-6">
            {!facets && <p className="text-sm text-[#464c53]">검색 조건을 불러오는 중…</p>}
            {facets && (
              <dl className="flex flex-col gap-3 text-[15px]">
                {facets.taxonomies.map((t) => (
                  <TaxonomyFilter
                    key={t.id}
                    taxonomy={t}
                    index={catIndex}
                    selected={state.cat}
                    onToggle={(id) => go({ cat: toggleCategory(state.cat, catIndex, t.categories, id) })}
                  />
                ))}
                {facets.taxonomies.length > 0 && facets.uncategorized > 0 && (
                  <FilterRow label="미분류">
                    <Check on={state.cat.includes(UNCATEGORIZED)} onChange={() => toggle("cat", UNCATEGORIZED)}>
                      분류가 없는 데이터 <span className="text-[13px] text-[#464c53]">({facets.uncategorized.toLocaleString()})</span>
                    </Check>
                  </FilterRow>
                )}
                <FilterRow label="자산 유형">
                  {types.map((t) => <Check key={t} on={state.type.includes(t)} onChange={() => toggle("type", t)}>{TAB_LABEL[t]}</Check>)}
                </FilterRow>
                {facets.platforms.length > 0 && (
                  <FilterRow label="데이터 소스 유형">
                    {facets.platforms.map((p) => <Check key={p.value} on={state.pf.includes(p.value)} onChange={() => toggle("pf", p.value)}>{p.label}</Check>)}
                  </FilterRow>
                )}
                {facets.formats.length > 0 && (
                  <FilterRow label="형식">
                    {facets.formats.map((f) => <Check key={f.value} on={state.fmt.includes(f.value)} onChange={() => toggle("fmt", f.value)}>{f.label}</Check>)}
                  </FilterRow>
                )}
                <FilterRow label="AI-Ready">
                  <Check on={state.ai} onChange={() => go({ ai: !state.ai })}>AI-Ready 충족만</Check>
                </FilterRow>
                {facets.orgs.length > 0 && (
                  <FilterRow label="소유 부서">
                    {facets.orgs.map((o) => <Check key={o.id} on={state.org.includes(String(o.id))} onChange={() => toggle("org", String(o.id))}>{o.name}</Check>)}
                  </FilterRow>
                )}
              </dl>
            )}
            <p className="mt-4 text-[13px] text-[#464c53]">
              분류 · 데이터 소스 유형 · AI-Ready 는 데이터셋에만 있는 조건이라, 고르면 다른 자산은 빠집니다. 상위 분류를 고르면 하위 분류도 함께 찾고,
              아래에 펼쳐지는 하위 분류를 고르면 그 분류로 좁힙니다. 괄호 안은 데이터셋 수입니다.
            </p>
          </div>
        )}

        {(chips.length > 0 || state.q) && (
          <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-[#cdd1d5] pt-4 text-sm">
            <span className="mr-1 font-bold">적용된 검색 조건</span>
            {state.q && <Chip onRemove={() => go({ q: "" })}>검색어: {state.q}</Chip>}
            {chips.map((c) => <Chip key={c.label} onRemove={c.remove}>{c.label}</Chip>)}
            <button
              type="button"
              onClick={() => router.push(hubListHref({ q: state.q, tab: state.tab, sort: state.sort }))}
              className="ml-1 flex cursor-pointer items-center gap-1 text-[#464c53] hover:underline"
            >
              <RotateCcw className="size-3.5" aria-hidden /> 검색조건 초기화
            </button>
          </div>
        )}
      </div>

      {/* 자산 유형 탭 */}
      <div role="tablist" aria-label="자산 유형" className="mt-8 grid grid-cols-2 sm:grid-cols-3 lg:flex">
        {visibleTabs.map((t) => {
          const on = t === activeTab
          return (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={on}
              onClick={() => go({ tab: t })}
              className={`min-h-13 flex-1 cursor-pointer border px-3 text-[15px] ${on ? "border-[#063a74] bg-[#063a74] font-bold text-white" : "border-[#cdd1d5] bg-white text-[#1e2124]"}`}
            >
              {TAB_LABEL[t]} <b>{counts ? counts[t].toLocaleString() : ""}</b>건
            </button>
          )
        })}
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-[13px] text-[#464c53]">
        <p>
          {state.q && result && !result.provider
            ? "키워드 검색입니다 — 입력한 글자가 이름 · 설명에 그대로 들어 있는 것만 찾습니다."
            : "조회순 · 평점순은 데이터셋에 적용되고, 다른 자산은 최신순으로 보입니다."}
        </p>
        <div className="flex gap-4">
          {SORTS.map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={s === sort}
              onClick={() => go({ sort: s, tab: activeTab })}
              className={`cursor-pointer text-sm ${s === sort ? "font-bold text-[#1e2124] underline underline-offset-4" : "text-[#464c53]"}`}
            >
              {SORT_LABEL[s]}
            </button>
          ))}
        </div>
      </div>

      {error && <p className="mt-8 rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">{error}</p>}
      {loading && <p className="mt-10 text-center text-sm text-[#464c53]">불러오는 중…</p>}

      {result && (
        <div className="mt-8 flex flex-col gap-12">
          {activeTab === "all" && result.counts.all === 0 && (
            <p className="rounded-xl border border-[#cdd1d5] px-6 py-12 text-center text-[15px] text-[#464c53]">
              조건에 맞는 데이터가 없습니다. 검색어를 줄이거나 검색 조건을 풀어 보세요.
            </p>
          )}
          {types
            .filter((t) => (activeTab === "all" ? result.counts[t] > 0 : activeTab === t))
            .map((t) => {
              const section = result[SECTION_KEY[t]]
              return (
                <Section
                  key={t}
                  title={TAB_LABEL[t]}
                  count={section.total}
                  more={activeTab === "all" && section.total > section.items.length ? () => go({ tab: t }) : undefined}
                >
                  {t === "dataset"
                    ? result.datasets.items.map((d) => <DatasetCard key={d.id} d={d} status={access[d.id]} canRequest={canRequest} />)
                    : (section.items as HubAssetItem[]).map((a) => <AssetCard key={`${a.kind}-${a.id}`} a={a} />)}
                </Section>
              )
            })}
          {(activeTab === "model" || activeTab === "agent") && (
            <p className="text-[15px] text-[#464c53]">
              단계 · 프레임워크 · 라이선스 · 위험 등급으로 더 좁혀 찾으려면{" "}
              <Link href={aiListHref({ q: state.q })} className="font-bold text-[#063a74] underline underline-offset-4">AI 모델 · 에이전트 목록</Link>
              을 이용하세요.
            </p>
          )}
          {activeTab !== "all" && result.counts[activeTab] > PAGE_SIZE && (
            <HubPager
              page={state.page}
              totalPages={Math.ceil(result.counts[activeTab] / PAGE_SIZE)}
              onPage={(p) => router.push(hubListHref({ ...state, page: p }))}
            />
          )}
        </div>
      )}
    </HubPageHead>
  )
}

/** 분류 체계 한 줄 — 상위 분류 칩(건수). 고른 분류 아래로 하위 분류 줄이 펼쳐진다. */
function TaxonomyFilter({ taxonomy, index, selected, onToggle }: {
  taxonomy: HubFacetTaxonomy
  index: Map<number, CategoryNode>
  selected: string[]
  onToggle: (id: number) => void
}) {
  const top = childrenOf(taxonomy.categories, null)
  if (top.length === 0) return null
  const open = expandedParents(index, taxonomy.categories, selected)
  const chip = (c: HubFacetCategory) => {
    const on = selected.includes(String(c.id))
    return (
      <Tip key={c.id} label={c.description || null}>
        <button
          type="button"
          aria-pressed={on}
          onClick={() => onToggle(c.id)}
          className={`cursor-pointer rounded-full border px-3 py-1 text-sm ${on ? "border-[#063a74] bg-[#063a74] font-bold text-white" : "border-[#cdd1d5] bg-white text-[#33363d] hover:border-[#063a74]"} ${c.count === 0 && !on ? "opacity-60" : ""}`}
        >
          {c.name} <span className={on ? "text-white/80" : "text-[#6d7882]"}>({c.count.toLocaleString()})</span>
        </button>
      </Tip>
    )
  }
  return (
    <FilterRow label={taxonomy.name}>
      <div className="flex w-full flex-col gap-2">
        <div className="flex flex-wrap gap-2">{top.map(chip)}</div>
        {open.map((pid) => (
          <div key={pid} className="flex flex-wrap items-center gap-2 rounded-lg bg-[#f4f5f6] px-3 py-2">
            <span className="text-[13px] font-bold text-[#464c53]">{categoryLabel(index, pid, false)}{PATH_SEP}</span>
            {childrenOf(taxonomy.categories, pid).map(chip)}
          </div>
        ))}
      </div>
    </FilterRow>
  )
}

function FilterRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-2 md:flex-row md:gap-6">
      <dt className="shrink-0 font-bold md:w-40">{label}</dt>
      <dd className="flex flex-wrap gap-x-6 gap-y-2">{children}</dd>
    </div>
  )
}

function Check({ on, onChange, children }: { on: boolean; onChange: () => void; children: React.ReactNode }) {
  return (
    <label className="flex cursor-pointer items-center gap-2 text-[#33363d]">
      <input type="checkbox" checked={on} onChange={onChange} className="size-4 accent-[#063a74]" />
      {children}
    </label>
  )
}

function Chip({ children, onRemove }: { children: React.ReactNode; onRemove: () => void }) {
  return (
    <span className="flex items-center gap-1 rounded-full bg-[#e6eefb] px-3 py-1 text-[13px] font-medium text-[#063a74]">
      {children}
      <button type="button" aria-label="조건 지우기" onClick={onRemove} className="cursor-pointer px-0.5">×</button>
    </span>
  )
}

function Section({ title, count, more, children }: { title: string; count: number; more?: () => void; children: React.ReactNode }) {
  return (
    <section>
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-[26px] font-extrabold">{title} <span className="text-xl font-medium">({count.toLocaleString()}건)</span></h2>
        {more && (
          <button type="button" onClick={more} className="flex cursor-pointer items-center gap-1 text-[15px] text-[#464c53]">
            더보기 <Plus className="size-3.5" aria-hidden />
          </button>
        )}
      </div>
      {count === 0 ? (
        <p className="rounded-xl border border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">결과가 없습니다.</p>
      ) : (
        <ul className="flex flex-col gap-4">{children}</ul>
      )}
    </section>
  )
}

function Badge({ tone, strong, children }: { tone: BadgeTone | "ready"; strong?: boolean; children: React.ReactNode }) {
  const cls = tone === "ready" ? "bg-[#e8f5e9] text-[#1b5e20] font-bold" : BADGE_CLASS[tone]
  return <span className={`rounded px-2 py-0.5 text-xs ${strong ? "font-medium" : ""} ${cls}`}>{children}</span>
}

function Meta({ label, children }: { label: string; children: React.ReactNode }) {
  return <span><b className="text-[#1e2124]">{label}</b> {children}</span>
}

function DatasetCard({ d, status, canRequest }: { d: HubDatasetItem; status?: MyAccessStatus; canRequest: boolean }) {
  const [open, setOpen] = useState(false)
  const [detail, setDetail] = useState<DatasetDetail | null>(null)
  const [detailError, setDetailError] = useState<string | null>(null)
  const excerpt = datasetExcerpt(d)
  const badge = status ? MY_STATUS_BADGE[status] : null
  const platform = datasourceTypeLabel(d.datasource_type)

  function togglePreview() {
    setOpen((v) => !v)
    if (!detail && !detailError) {
      fetchDataset(d.id).then(setDetail).catch((e) => setDetailError(errorMessage(e) ?? "미리보기를 불러오지 못했습니다."))
    }
  }

  return (
    <li className="rounded-xl border border-[#cdd1d5] px-6 py-5 hover:border-[#063a74]">
      <div className="flex flex-wrap items-start gap-4">
        <div className="flex min-w-0 flex-[1_1_520px] flex-col gap-2">
          <div className="flex flex-wrap gap-1.5">
            {d.category_refs.slice(0, 2).map((c) => (
              <Tip key={c.id} label={`${[c.taxonomy, ...c.path].join(PATH_SEP)} — 눌러서 이 분류의 데이터 보기`}>
                <Link href={hubListHref({ cat: [String(c.id)] })} className={`rounded px-2 py-0.5 text-xs hover:underline ${BADGE_CLASS.plain}`}>
                  <span className="text-[#6d7882]">{c.taxonomy}{PATH_SEP}</span>{c.path.join(PATH_SEP)}
                </Link>
              </Tip>
            ))}
            <Badge tone="plain">{platform} · {d.catalog_name || d.datasource_name}</Badge>
            {d.ai_ready && <Badge tone="ready">AI-Ready</Badge>}
            {badge && <span className={`rounded px-2 py-0.5 text-xs font-bold ${badge.className}`}>{badge.label}</span>}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="data" strong>{d.format || platform}</Badge>
            <Link href={hubDatasetHref(d.id)} className="text-lg font-bold hover:underline">{d.display_name || d.name} ›</Link>
            {d.display_name && <span className="text-[13px] text-[#464c53]">{d.name}</span>}
          </div>
          {excerpt && <p className="line-clamp-1 text-[15px] text-[#33363d]">{excerpt}</p>}
          <p className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-[#464c53]">
            <Meta label="소유 부서">{d.org_name || "—"}</Meta>
            <Meta label="수정일">{ymd(d.updated_at)}</Meta>
            <Meta label="조회수">{d.view_count.toLocaleString()}</Meta>
            <Meta label="이용 신청">{d.request_count.toLocaleString()}</Meta>
            {d.rating_avg != null && (
              <span className="flex items-center gap-0.5">
                <Star className="size-3.5 fill-[#f5a623] text-[#f5a623]" aria-hidden />
                <b className="text-[#1e2124]">{d.rating_avg.toFixed(1)}</b> ({d.rating_count})
              </span>
            )}
            {d.tags.length > 0 && <Meta label="키워드">{d.tags.join(", ")}</Meta>}
          </p>
        </div>
        <div className="ml-auto flex shrink-0 flex-col items-end gap-3 self-stretch">
          <button type="button" aria-expanded={open} onClick={togglePreview} className="flex cursor-pointer items-center gap-1 text-[13px] text-[#464c53] hover:underline">
            {open ? <ChevronUp className="size-4" aria-hidden /> : <Eye className="size-4" aria-hidden />} 미리보기
          </button>
          {canRequest && status === "NONE" && (
            <Link href={requestFormHref(d.id)} className="mt-auto rounded-md border border-[#063a74] px-4 py-2.5 text-sm font-bold text-[#063a74] hover:bg-[#ecf2fe]">
              이용 신청
            </Link>
          )}
        </div>
      </div>
      {open && (
        <div className="mt-4 border-t border-[#e6e8ea] pt-4 text-sm">
          {detailError && <p className="text-[#8f1d1d]">{detailError}</p>}
          {!detail && !detailError && <p className="text-[#464c53]">불러오는 중…</p>}
          {detail && <Preview detail={detail} />}
        </div>
      )}
    </li>
  )
}

const PREVIEW_COLUMNS = 8

/** 미리보기 — 설명 전체와 주요 컬럼(앞 몇 개, 키 먼저). 표본 데이터는 상세 화면에서. */
function Preview({ detail }: { detail: DatasetDetail }) {
  const text = datasetExcerpt(detail)
  const fields = [...(detail.schema_fields ?? [])].sort(
    (a, b) => Number(b.is_primary_key === "true") - Number(a.is_primary_key === "true") || a.ordinal - b.ordinal,
  )
  return (
    <div className="flex flex-col gap-3">
      {text && <p className="whitespace-pre-line leading-relaxed text-[#33363d]">{text}</p>}
      {fields.length > 0 && (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[480px] border-t-2 border-[#1e2124] text-left text-[13px]">
            <caption className="mb-2 text-left font-bold">주요 컬럼 ({Math.min(fields.length, PREVIEW_COLUMNS)} / {fields.length}개)</caption>
            <thead className="bg-[#f4f5f6]">
              <tr>
                <th scope="col" className="px-3 py-2">컬럼</th>
                <th scope="col" className="px-3 py-2">형식</th>
                <th scope="col" className="px-3 py-2">설명</th>
              </tr>
            </thead>
            <tbody>
              {fields.slice(0, PREVIEW_COLUMNS).map((f) => (
                <tr key={f.field_path} className="border-b border-[#e6e8ea]">
                  <td className="px-3 py-2 font-medium">
                    {f.field_path}
                    {f.is_primary_key === "true" && <span className="ml-1 rounded bg-[#eef0f2] px-1 text-[11px]">키</span>}
                  </td>
                  <td className="px-3 py-2 text-[#464c53]">{f.field_type}</td>
                  <td className="px-3 py-2 text-[#464c53]">{f.description || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Link href={hubDatasetHref(detail.id)} className="w-fit text-[13px] font-bold text-[#063a74] hover:underline">상세 보기 ›</Link>
    </div>
  )
}

/** 데이터셋 밖 자산 — 모두 포털 상세로(TODO-UI-003). */
const ASSET: Record<HubAssetKind, { source: string; tone: BadgeTone; href: (a: HubAssetItem) => string }> = {
  api: { source: "오픈 API", tone: "api", href: (a) => hubApiHref(a.name) },
  mlflow: { source: "MLflow 모델", tone: "model", href: (a) => hubModelHref(a.name) },
  oci: { source: "OCI 모델 허브", tone: "model", href: (a) => hubOciModelHref(a.name) },
  agent: { source: "AI Agent", tone: "model", href: (a) => hubAgentHref(a.name) },
  mcp: { source: "MCP 서버", tone: "model", href: (a) => hubMcpHref(a.name) },
}

function AssetCard({ a }: { a: HubAssetItem }) {
  const meta = ASSET[a.kind]
  const href = meta.href(a)
  return (
    <li className="flex flex-wrap items-start gap-4 rounded-xl border border-[#cdd1d5] px-6 py-5 hover:border-[#063a74]">
      <div className="flex min-w-0 flex-[1_1_520px] flex-col gap-2">
        <div className="flex flex-wrap gap-1.5">
          {a.category && <Badge tone="plain">{a.category}</Badge>}
          <Badge tone="plain">{meta.source}</Badge>
          {a.status && <span className="self-center text-[13px] text-[#464c53]">상태 {a.status}</span>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={meta.tone} strong>{a.format || meta.source}</Badge>
          <Link href={href} className="text-lg font-bold hover:underline">{a.display_name || a.name} ›</Link>
          {a.display_name && <span className="text-[13px] text-[#464c53]">{a.name}</span>}
        </div>
        {a.description && <p className="line-clamp-2 text-[15px] text-[#33363d]">{a.description}</p>}
        <p className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-[#464c53]">
          {a.org_name && <Meta label="소유 부서">{a.org_name}</Meta>}
          {a.owner && <Meta label="담당">{a.owner}</Meta>}
          {a.updated_at && <Meta label="수정일">{ymd(a.updated_at)}</Meta>}
          {a.tags.length > 0 && <Meta label="키워드">{a.tags.join(", ")}</Meta>}
        </p>
      </div>
      <Link href={href} className="ml-auto shrink-0 self-end rounded-md border border-[#cdd1d5] px-4 py-2.5 text-sm font-bold hover:border-[#063a74]">
        상세 보기
      </Link>
    </li>
  )
}
