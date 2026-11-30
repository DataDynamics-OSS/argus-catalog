"use client"

import { datasourceTypeLabel } from "@/features/datasources/datasource-configs"
import { useCallback, useEffect, useMemo, useState } from "react"
import { useRouter, useSearchParams } from "next/navigation"
import { BookOpen, Bot, Database, Loader2, Plug, Search, Webhook, X } from "lucide-react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"
import { StatusBadge, statusMeta, type StatusMeta } from "@workspace/ui/components/status-badge"
import { DashboardHeader } from "@/components/dashboard-header"
import {
  fetchDatasources,
  unifiedSearch,
  type EntitySearchResult,
  type SemanticSearchResult,
} from "@/features/datasets/api"
import type { Datasource, Tag } from "@/features/datasets/data/schema"
import { ORIGINS, originLabel } from "@/features/datasets/origin"
import { fetchTags } from "@/features/tags/api"
import { datasetExcerpt } from "@/features/search/excerpt"
import {
  countLabel,
  hasDatasetFilter,
  parseSearchState,
  searchHref,
  SEARCH_SORTS,
  SEARCH_SORT_LABEL,
  type SearchState,
  type SearchTab,
} from "@/features/search/search-params"
import { hasInAppHistory } from "@/lib/navigation"
import { errorMessage } from "@/lib/notify"
import { MatchTypeBadge } from "@/components/match-type-badge"
import { OriginText } from "@/features/datasets/components/origin-text"
import { apiStatus, protocolLabel } from "@/features/apis/components/apis-constants"
import { LIFECYCLE_STATUS } from "@/lib/lifecycle"

/** 검색 결과의 상태 — API 는 API 상태, 에이전트 · MCP 서버는 수명 주기 상태(DEF-116, 예전엔 코드 그대로 무채색) */
function entityStatus(entityType: string, status: string): StatusMeta {
  return entityType === "api" ? apiStatus(status) : statusMeta(LIFECYCLE_STATUS, status)
}

function scoreColor(score: number): string {
  if (score >= 0.8) return "text-emerald-600"
  if (score >= 0.6) return "text-blue-600"
  if (score >= 0.4) return "text-amber-600"
  return "text-muted-foreground"
}

function scoreBg(score: number): string {
  if (score >= 0.8) return "bg-emerald-50 border-emerald-200"
  if (score >= 0.6) return "bg-blue-50 border-blue-200"
  if (score >= 0.4) return "bg-amber-50 border-amber-200"
  return "bg-muted/50 border-muted"
}

// 검색 일치 방식 — 데이터셋 의미 검색과 공용(TODO-107)
const MatchBadge = MatchTypeBadge

function ScorePill({ score }: { score: number }) {
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-semibold ${scoreBg(score)} ${scoreColor(score)}`}>
      {(score * 100).toFixed(0)}%
    </span>
  )
}

/** 비-데이터셋 엔티티(용어집/AI Agent/API) 결과 섹션. */
function EntitySection({
  title,
  icon: Icon,
  items,
  countText,
  preview,
  onShowAll,
  onClickItem,
}: {
  title: string
  icon: typeof Database
  items: EntitySearchResult[]
  /** 머리글의 개수 표시 */
  countText: string
  /** 앞의 몇 건만 보이고 "모두 보기"를 둔다(전체 탭) — 없으면 모두 */
  preview?: number
  onShowAll?: () => void
  onClickItem: (item: EntitySearchResult) => void
}) {
  if (items.length === 0) return null
  const shown = preview ? items.slice(0, preview) : items
  return (
    <div className="space-y-2">
      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-muted-foreground">
        <Icon className="h-4 w-4" />
        {title}
        <span className="text-xs font-normal">({countText})</span>
        {onShowAll && shown.length < items.length && (
          <button type="button" className="ml-auto text-xs font-normal text-primary hover:underline" onClick={onShowAll}>
            모두 보기
          </button>
        )}
      </h3>
      <div className="overflow-hidden rounded-md border">
        <table className="w-full text-sm">
          <tbody className="divide-y">
            {shown.map((item) => (
              <tr
                key={`${item.entity_type}-${item.id}`}
                className="hover:bg-muted/30 cursor-pointer"
                onClick={() => onClickItem(item)}
              >
                <td className="px-3 py-2.5">
                  <div className="font-medium">{item.display_name || item.name}</div>
                  {item.description && (
                    <p className="text-xs truncate max-w-[500px]">
                      {item.description}
                    </p>
                  )}
                </td>
                <td className="px-3 py-2.5 w-44">
                  <div className="flex items-center justify-end gap-1.5">
                    {item.extra.category && (
                      <Badge variant="outline">{item.extra.category}</Badge>
                    )}
                    {item.extra.protocol && (
                      <Badge variant="outline">{protocolLabel(item.extra.protocol)}</Badge>
                    )}
                    {item.extra.platform && (
                      <Badge variant="outline">{datasourceTypeLabel(item.extra.platform)}</Badge>
                    )}
                    {item.extra.status && (
                      <StatusBadge {...entityStatus(item.entity_type, item.extra.status)} />
                    )}
                  </div>
                </td>
                <td className="px-3 py-2.5 text-center w-20"><MatchBadge type={item.match_type} /></td>
                <td className="px-3 py-2.5 text-center w-20"><ScorePill score={item.score} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// 한 번에 받는 결과 수 — 데이터셋 50건, 다른 종류는 종류마다 20건. 전체 탭에서는 종류마다 앞 5건만 보인다.
const DATASET_LIMIT = 50
const ENTITY_LIMIT = 20
const ENTITY_PREVIEW = 5
// Select 는 빈 문자열 값을 못 쓴다 — "전체"를 나타내는 값
const ANY = "__any__"

type EntityTab = Exclude<SearchTab, "all" | "datasets">

const ENTITY_SECTIONS: {
  tab: EntityTab
  title: string
  icon: typeof Database
  href: (item: EntitySearchResult) => string
}[] = [
  { tab: "glossary", title: "용어집", icon: BookOpen, href: (item) => `/console/glossary?term=${item.id}` },
  { tab: "agents", title: "AI Agent", icon: Bot, href: (item) => `/console/ai-agents?agent=${encodeURIComponent(item.name)}` },
  { tab: "apis", title: "API", icon: Webhook, href: (item) => `/console/apis?api=${encodeURIComponent(item.name)}` },
  { tab: "mcp", title: "MCP 서버", icon: Plug, href: (item) => `/console/mcp-servers?server=${encodeURIComponent(item.name)}` },
]

type Results = {
  datasets: SemanticSearchResult[]
  entities: Record<EntityTab, EntitySearchResult[]>
}

const EMPTY_RESULTS: Results = {
  datasets: [],
  entities: { glossary: [], agents: [], apis: [], mcp: [] },
}

/** 데이터셋 결과 표 */
function DatasetSection({
  datasets,
  countText,
  onOpen,
}: {
  datasets: SemanticSearchResult[]
  countText: string
  onOpen: (id: number) => void
}) {
  return (
    <div className="space-y-2">
      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-muted-foreground">
        <Database className="h-4 w-4" />
        데이터셋
        <span className="text-xs font-normal">({countText})</span>
      </h3>
      <div className="overflow-hidden rounded-md border">
        <table className="w-full text-sm">
          <thead className="bg-muted/60">
            <tr>
              <th className="px-3 py-2 text-left font-medium">데이터셋</th>
              <th className="px-3 py-2 text-left font-medium w-36">데이터 소스</th>
              <th className="px-3 py-2 text-center font-medium w-20">환경</th>
              <th className="px-3 py-2 text-center font-medium w-16">필드</th>
              <th className="px-3 py-2 text-center font-medium w-16">태그</th>
              <th className="px-3 py-2 text-center font-medium w-20">매칭</th>
              <th className="px-3 py-2 text-center font-medium w-20">점수</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {datasets.map((r) => (
              <tr
                key={r.dataset.id}
                className="hover:bg-muted/30 cursor-pointer"
                onClick={() => onOpen(r.dataset.id)}
              >
                <td className="px-3 py-2.5">
                  {/* 물리명 + 논리명(display_name). 둘째 줄은 목록 화면처럼 요약 → 없으면 설명 평문 */}
                  <div className="flex items-baseline gap-2">
                    <span className="font-medium">{r.dataset.name}</span>
                    {r.dataset.display_name && (
                      <span className="text-xs">{r.dataset.display_name}</span>
                    )}
                  </div>
                  {datasetExcerpt(r.dataset) && (
                    <p className="text-xs truncate max-w-[500px]">
                      {datasetExcerpt(r.dataset)}
                    </p>
                  )}
                </td>
                <td className="px-3 py-2.5">
                  <span className="flex items-center gap-1">
                    <Database className="h-3 w-3" />
                    {r.dataset.datasource_name}
                  </span>
                </td>
                <td className="px-3 py-2.5 text-center">
                  <OriginText origin={r.dataset.origin} />
                </td>
                <td className="px-3 py-2.5 text-center">{r.dataset.schema_field_count}</td>
                <td className="px-3 py-2.5 text-center">{r.dataset.tag_count}</td>
                <td className="px-3 py-2.5 text-center"><MatchBadge type={r.match_type} /></td>
                <td className="px-3 py-2.5 text-center"><ScorePill score={r.score} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/** 고르기 상자 하나 — "전체"는 빈 값. 목록에 없는 현재 값(예: 지운 태그)도 그대로 보인다 */
function FilterSelect({
  label,
  value,
  options,
  onChange,
  width = "w-44",
}: {
  label: string
  value: string
  options: { value: string; label: string }[]
  onChange: (v: string) => void
  width?: string
}) {
  const all = value && !options.some((o) => o.value === value) ? [...options, { value, label: value }] : options
  return (
    <Select value={value || ANY} onValueChange={(v) => onChange(v === ANY ? "" : v)}>
      <SelectTrigger size="sm" className={width} aria-label={label}>
        <SelectValue placeholder={label} />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ANY}>{label}: 전체</SelectItem>
        {all.map((o) => (
          <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

export default function SearchPage() {
  const searchParams = useSearchParams()
  const router = useRouter()
  // 탭 · 필터 · 정렬은 모두 URL 에서 읽는다 — 결과를 열었다가 뒤로 오면 같은 조건(TODO-078)
  const state = useMemo(() => parseSearchState(searchParams), [searchParams])
  const { q, tab, datasource, origin, tag, sort } = state

  const [results, setResults] = useState<Results>(EMPTY_RESULTS)
  const [isLoading, setIsLoading] = useState(false)
  const [provider, setProvider] = useState<string | null>(null)
  const [model, setModel] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [datasources, setDatasources] = useState<Datasource[]>([])
  const [tags, setTags] = useState<Tag[]>([])

  // 필터 고르기 목록 — 못 받아도 검색은 되므로 빈 목록으로 둔다
  useEffect(() => {
    fetchDatasources().then(setDatasources).catch(() => setDatasources([]))
    fetchTags().then(setTags).catch(() => setTags([]))
  }, [])

  const doSearch = useCallback(async (s: Pick<SearchState, "q" | "datasource" | "origin" | "tag" | "sort">) => {
    if (!s.q.trim()) {
      setResults(EMPTY_RESULTS)
      return
    }
    setIsLoading(true)
    setError(null)
    try {
      const resp = await unifiedSearch(s.q.trim(), DATASET_LIMIT, ENTITY_LIMIT, 0.3, {
        datasource: s.datasource, origin: s.origin, tag: s.tag, sort: s.sort,
      })
      setResults({
        datasets: resp.datasets,
        entities: {
          glossary: resp.glossary_terms,
          agents: resp.ai_agents,
          apis: resp.apis,
          mcp: resp.mcp_servers ?? [],
        },
      })
      setProvider(resp.provider)
      setModel(resp.model)
    } catch (e) {
      // 실패를 "결과 없음"으로 보이지 않게 오류 안내를 따로 띄운다.
      setError(errorMessage(e) ?? "검색하지 못했습니다.")
      setResults(EMPTY_RESULTS)
    } finally {
      setIsLoading(false)
    }
  }, [])

  // 탭을 바꿀 때는 다시 검색하지 않는다 — 검색어 · 필터 · 정렬이 바뀔 때만
  useEffect(() => {
    if (q) {
      doSearch({ q, datasource, origin, tag, sort })
    } else {
      // 검색어가 없으면(예: 브라우저 뒤로) 앱 안 이전 화면으로, 기록이 없으면 대시보드로(DEF-066)
      if (hasInAppHistory()) router.back()
      else router.replace("/console")
    }
  }, [q, datasource, origin, tag, sort, doSearch, router])

  /** 조건 바꾸기 — 주소만 바꾸고(기록을 쌓지 않음) 검색은 위 effect 가 한다 */
  const update = (patch: Partial<SearchState>) => {
    router.replace(searchHref({ ...state, ...patch }), { scroll: false })
  }

  const datasetFiltered = hasDatasetFilter(state)
  const entityTotal = ENTITY_SECTIONS.reduce((n, sec) => n + results.entities[sec.tab].length, 0)
  const total = results.datasets.length + entityTotal
  const showDatasets = tab === "all" || tab === "datasets"
  const visibleEntitySections = ENTITY_SECTIONS.filter((sec) => tab === "all" || tab === sec.tab)
  const visibleCount = (showDatasets ? results.datasets.length : 0)
    + visibleEntitySections.reduce((n, sec) => n + results.entities[sec.tab].length, 0)

  const datasourceOptions = datasources.map((d) => ({ value: d.datasource_id, label: d.name }))
  const originOptions = ORIGINS.map((o) => ({ value: o, label: originLabel(o) }))
  const tagOptions = tags.map((t) => ({ value: t.name, label: t.name }))

  const tabCount = (t: SearchTab): string => {
    if (t === "all") return String(total)
    if (t === "datasets") return countLabel(results.datasets.length, DATASET_LIMIT)
    return countLabel(results.entities[t].length, ENTITY_LIMIT)
  }

  return (
    <>
      <DashboardHeader title="검색 결과" searchQuery={q} />
      <div className="flex flex-1 flex-col gap-4 p-4">
        {/* Search meta */}
        {!isLoading && q && !error && (
          <div className="flex items-center gap-2 text-sm">
            <span>&ldquo;{q}&rdquo; 검색 결과 {total}건</span>
            {provider ? (
              <Badge size="sm" variant="outline">{provider}/{model}</Badge>
            ) : (
              <Badge size="sm" variant="outline">키워드 검색만 (임베딩 비활성)</Badge>
            )}
          </div>
        )}

        {/* 결과 종류 탭 */}
        {q && (
          <Tabs value={tab} onValueChange={(v) => update({ tab: v as SearchTab })}>
            <TabsList>
              <TabsTrigger value="all">전체 {!isLoading && `(${tabCount("all")})`}</TabsTrigger>
              <TabsTrigger value="datasets">데이터셋 {!isLoading && `(${tabCount("datasets")})`}</TabsTrigger>
              {ENTITY_SECTIONS.map((sec) => (
                <TabsTrigger key={sec.tab} value={sec.tab}>
                  {sec.title} {!isLoading && `(${tabCount(sec.tab)})`}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
        )}

        {/* 데이터셋 필터 · 정렬 — 데이터셋 결과가 보이는 탭에서만 */}
        {q && showDatasets && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">데이터셋</span>
            <FilterSelect
              label="데이터 소스"
              value={datasource}
              options={datasourceOptions}
              onChange={(v) => update({ datasource: v })}
            />
            <FilterSelect
              label="환경"
              value={origin}
              options={originOptions}
              onChange={(v) => update({ origin: v })}
              width="w-36"
            />
            <FilterSelect
              label="태그"
              value={tag}
              options={tagOptions}
              onChange={(v) => update({ tag: v })}
              width="w-36"
            />
            <Select value={sort} onValueChange={(v) => update({ sort: v as SearchState["sort"] })}>
              <SelectTrigger size="sm" className="w-32" aria-label="정렬">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {SEARCH_SORTS.map((s) => (
                  <SelectItem key={s} value={s}>{SEARCH_SORT_LABEL[s]}</SelectItem>
                ))}
              </SelectContent>
            </Select>
            {datasetFiltered && (
              <Button
                variant="ghost"
                size="sm"
                className="h-8 gap-1"
                onClick={() => update({ datasource: "", origin: "", tag: "" })}
              >
                <X className="h-3.5 w-3.5" />
                필터 해제
              </Button>
            )}
          </div>
        )}

        {/* Loading */}
        {isLoading && (
          <div className="flex items-center justify-center py-16 gap-2 text-muted-foreground">
            <Loader2 className="h-5 w-5 animate-spin" />
            <span className="text-sm">검색 중…</span>
          </div>
        )}

        {/* Error */}
        {!isLoading && error && (
          <div className="rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {error}
          </div>
        )}

        {/* No results — 지금 탭에 보일 결과가 없을 때 */}
        {!isLoading && q && !error && visibleCount === 0 && (
          <div className="flex flex-col items-center justify-center py-16 gap-2">
            <Search className="h-10 w-10 text-muted-foreground" />
            <p className="text-sm text-muted-foreground">
              &ldquo;{q}&rdquo; 와 일치하는 결과가 없습니다.
              {showDatasets && datasetFiltered && " 데이터셋 필터를 풀어 보세요."}
            </p>
          </div>
        )}

        {/* Dataset results */}
        {!isLoading && showDatasets && results.datasets.length > 0 && (
          <DatasetSection
            datasets={results.datasets}
            countText={countLabel(results.datasets.length, DATASET_LIMIT)}
            onOpen={(id) => router.push(`/console/datasets/${id}`)}
          />
        )}

        {/* Entity results — 용어집 / AI Agent / API / MCP 서버. 전체 탭은 종류마다 앞 몇 건만 */}
        {!isLoading && visibleEntitySections.map((sec) => (
          <EntitySection
            key={sec.tab}
            title={sec.title}
            icon={sec.icon}
            items={results.entities[sec.tab]}
            countText={countLabel(results.entities[sec.tab].length, ENTITY_LIMIT)}
            preview={tab === "all" ? ENTITY_PREVIEW : undefined}
            onShowAll={() => update({ tab: sec.tab })}
            onClickItem={(item) => router.push(sec.href(item))}
          />
        ))}
      </div>
    </>
  )
}
