"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect, useState, type FormEvent } from "react"
import { ArrowRight, BookOpen, Bot, ChevronDown, ClipboardList, Database, Lightbulb, Plus, Search, Server, Webhook } from "lucide-react"

import { fetchApis, fetchApiStats, type ApiStats, type ApiSummary } from "@/features/apis/api"
import { datasourceTypeLabel } from "@/features/datasources/datasource-configs"
import { fetchHubAi, type HubAiCard } from "@/features/hub/ai-api"
import { aiCardHref, aiListHref, KIND_LABEL, type AiTab } from "@/features/hub/ai-format"
import { fetchHubStats, type HubCatalogStats } from "@/features/hub/api"
import { BADGE_CLASS, hubApiHref, hubDatasetHref, hubListHref, ymd } from "@/features/hub/format"
import { HomeBoard } from "@/features/hub/home-board"
import { HUB_APIS_PATH, HUB_DATASETS_PATH } from "@/features/hub/menu"
import { usePermissions } from "@/features/permissions/use-permissions"

/** 포털에서 볼 수 있는 API 수 — 공개 · 사용 중단 예정만(초안 · 보관은 포털 목록에 없다, DEF-UI-005). */
function portalApiCount(stats: ApiStats): number {
  return stats.by_status.filter((x) => x.name === "published" || x.name === "deprecated").reduce((n, x) => n + x.count, 0)
}

/**
 * 추천 검색어 — 누르면 바로 찾는다. 키워드 검색은 입력을 한 덩어리로 찾으므로(데이터명 · 설명에 그대로 들어 있어야 함)
 * 문장이 아닌 짧은 낱말을 보인다. 문장으로 묻는 AI 검색은 TODO-AST-011.
 */
const EXAMPLES = ["매출", "고객", "주문", "재고"]

type Panel = "datasets" | "apis" | "model" | "agent" | "mcp"
type AiPanel = "model" | "agent" | "mcp"

/** 최신 목록 탭(TODO-UI-017) — 권한이 있는 탭만 보인다. AI 모델은 MLflow · OCI 모델을 합친 탭(TODO-UI-021). */
const PANEL_LABEL: Record<Panel, string> = { datasets: "데이터셋", apis: "오픈 API", model: "AI 모델", agent: "AI Agent", mcp: "MCP Server" }
const PANELS: Panel[] = ["datasets", "apis", "model", "agent", "mcp"]

/** 최신 목록을 접어 두었는지 — 브라우저에 기억한다(저장소를 못 쓰면 늘 펼침). */
const LATEST_COLLAPSED_KEY = "argus.hub.latest-collapsed"

function readLatestCollapsed(): boolean {
  try {
    return window.localStorage.getItem(LATEST_COLLAPSED_KEY) === "1"
  } catch {
    return false
  }
}

function saveLatestCollapsed(collapsed: boolean): void {
  try {
    if (collapsed) window.localStorage.setItem(LATEST_COLLAPSED_KEY, "1")
    else window.localStorage.removeItem(LATEST_COLLAPSED_KEY)
  } catch {
    // 저장소를 못 쓰면 이번 화면에서만 접힌다
  }
}

const isAiPanel = (p: Panel): p is AiPanel => p === "model" || p === "agent" || p === "mcp"

/** 통계 칸 수 — 권한에 따라 1~5개, 넓은 화면에서 한 줄로 */
const STAT_COLS: Record<number, string> = {
  1: "md:grid-cols-1",
  2: "md:grid-cols-2",
  3: "md:grid-cols-3",
  4: "md:grid-cols-4",
  5: "md:grid-cols-3 lg:grid-cols-5",
}

/** 데이터 허브 홈 — 검색 중심 첫 화면(TODO-UI-002, 목업 design/user-portal/screens/00-home-*.png). */
export default function HubHomePage() {
  const router = useRouter()
  const { isMenuAllowed, loaded } = usePermissions()
  const datasetsOpen = isMenuAllowed("datasets")
  const apisOpen = isMenuAllowed("apis")
  const agentsOpen = isMenuAllowed("ai-agents")
  const mcpOpen = isMenuAllowed("mcp-servers")
  // 통계의 AI 칸 — MLflow · OCI 모델 · AI Agent · MCP Server 중 하나라도 권한이 있으면
  const mlflowOpen = isMenuAllowed("models")
  const ociOpen = isMenuAllowed("oci-hub")
  const modelsOpen = mlflowOpen || ociOpen
  const aiOpen = agentsOpen || mcpOpen || modelsOpen
  const panelOpen: Record<Panel, boolean> = { datasets: datasetsOpen, apis: apisOpen, model: modelsOpen, agent: agentsOpen, mcp: mcpOpen }
  const openPanels = PANELS.filter((p) => panelOpen[p])
  const [q, setQ] = useState("")
  const [stats, setStats] = useState<HubCatalogStats | null>(null)
  const [apiStats, setApiStats] = useState<ApiStats | null>(null)
  const [apis, setApis] = useState<ApiSummary[] | null>(null)
  const [panel, setPanel] = useState<Panel>("datasets")
  const [latestCollapsed, setLatestCollapsed] = useState(false)
  const [ai, setAi] = useState<Partial<Record<AiPanel, HubAiCard[]>>>({})
  const [aiTotal, setAiTotal] = useState<number | null>(null)

  // 서버 렌더와 어긋나지 않게 첫 그리기 뒤에 읽는다
  useEffect(() => { setLatestCollapsed(readLatestCollapsed()) }, [])
  const toggleLatest = () => {
    const next = !latestCollapsed
    setLatestCollapsed(next)
    saveLatestCollapsed(next)
  }

  useEffect(() => {
    if (!loaded) return
    if (datasetsOpen) fetchHubStats().then(setStats).catch(() => setStats(null))
    if (apisOpen) {
      fetchApis({ status: "published", sort: "updated", pageSize: 5 }).then((r) => setApis(r.items)).catch(() => setApis([]))
      fetchApiStats().then(setApiStats).catch(() => setApiStats(null))
    }
  }, [loaded, datasetsOpen, apisOpen])

  // AI 모델 · Agent · MCP Server 합계(TODO-UI-019) — 포털 AI 목록 "전체" 탭 건수와 같다. 서버가 권한 있는 종류만 센다
  useEffect(() => {
    if (!loaded || !aiOpen) return
    fetchHubAi({ tab: "all", q: "", sort: "updated", page: 1, filters: {} }, 1)
      .then((r) => setAiTotal(r.counts.all ?? 0))
      .catch(() => setAiTotal(null))
  }, [loaded, aiOpen])

  // AI 모델 · AI Agent · MCP Server 최신 5개 — 그 탭을 처음 열 때 불러온다.
  // AI 모델은 권한 있는 MLflow · OCI 를 각각 5개 받아 수정일 순으로 합친다(권한 없는 탭을 부르면 서버가 "전체"로 바꾸므로 부르지 않는다)
  useEffect(() => {
    if (!isAiPanel(panel) || ai[panel]) return
    const kind = panel
    const tabs = kind === "model" ? [...(mlflowOpen ? ["mlflow" as const] : []), ...(ociOpen ? ["oci" as const] : [])] : [kind]
    let alive = true
    Promise.all(tabs.map((tab) => fetchHubAi({ tab, q: "", sort: "updated", page: 1, filters: {} }, 5)))
      .then((rs) => {
        const items = rs.flatMap((r) => r.items)
          .sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? ""))
          .slice(0, 5)
        if (alive) setAi((m) => ({ ...m, [kind]: items }))
      })
      .catch(() => alive && setAi((m) => ({ ...m, [kind]: [] })))
    return () => { alive = false }
  }, [panel, ai, mlflowOpen, ociOpen])

  // 고른 탭에 권한이 없으면 권한 있는 첫 탭으로
  const firstOpen = openPanels[0]
  useEffect(() => {
    if (loaded && firstOpen && !panelOpen[panel]) setPanel(firstOpen)
  }, [loaded, firstOpen, panel]) // eslint-disable-line react-hooks/exhaustive-deps

  // AI 모델 더보기는 권한 있는 모델 탭으로(MLflow 우선)
  const aiMoreTab: AiTab = panel === "model" ? (mlflowOpen ? "mlflow" : "oci") : panel === "agent" || panel === "mcp" ? panel : "all"
  const moreHref = panel === "apis" ? HUB_APIS_PATH : isAiPanel(panel) ? aiListHref({ tab: aiMoreTab }) : HUB_DATASETS_PATH
  const aiItems = isAiPanel(panel) ? ai[panel] : undefined

  function submit(e: FormEvent) {
    e.preventDefault()
    router.push(hubListHref({ q: q.trim() }))
  }

  const statItems = [
    { label: "연결된 데이터 소스", value: stats?.total_datasources, icon: Server, show: datasetsOpen },
    { label: "데이터셋", value: stats?.total_datasets, icon: Database, show: datasetsOpen },
    { label: "오픈 API", value: apiStats ? portalApiCount(apiStats) : undefined, icon: Webhook, show: apisOpen },
    { label: "표준 · 비즈니스 용어", value: stats?.total_glossary_terms, icon: BookOpen, show: datasetsOpen },
    { label: "AI 모델 · Agent · MCP Server", value: aiTotal, icon: Bot, show: aiOpen },
  ].filter((s) => s.show)

  return (
    <>
      {/* 검색 히어로 */}
      <section
        className="text-white"
        style={{
          background:
            "radial-gradient(ellipse 60% 90% at 0% 100%, #991b59 0%, rgba(153,27,89,0) 70%), radial-gradient(ellipse 50% 60% at 100% 100%, #3a2f6e 0%, rgba(58,47,110,0) 70%), #0d3663",
        }}
      >
        <div className="mx-auto flex max-w-[1440px] flex-col items-center gap-5 px-6 pb-14 pt-12">
          <h1 className="text-center text-[34px] font-extrabold tracking-tight md:text-[38px]">사내 데이터, 검색으로 찾으세요.</h1>
          <form role="search" onSubmit={submit} className="flex w-full max-w-[760px] flex-col gap-4">
            <div className="flex gap-2 rounded-xl bg-white p-2 shadow-[0_8px_24px_rgba(0,0,0,0.2)]">
              <label htmlFor="hub-q" className="sr-only">검색어</label>
              <input
                id="hub-q"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="데이터명이나 설명에 들어 있는 낱말로 찾아 보세요"
                className="h-12 min-w-0 flex-1 rounded-lg border-0 px-4 text-[17px] text-[#1e2124] outline-none"
              />
              <button
                type="submit"
                className="flex h-12 shrink-0 cursor-pointer items-center gap-1.5 rounded-lg bg-[#15467c] px-5 text-[15px] font-bold text-white"
              >
                <Search className="size-5" aria-hidden /> 검색
              </button>
            </div>
            <div className="flex flex-wrap items-center justify-center gap-2 text-sm">
              <span className="text-white/80">추천 검색어</span>
              {EXAMPLES.map((ex) => (
                <button
                  key={ex}
                  type="button"
                  onClick={() => router.push(hubListHref({ q: ex }))}
                  className="min-h-9 cursor-pointer rounded-full border border-white/45 bg-white/5 px-4 hover:bg-white/15"
                >
                  #{ex}
                </button>
              ))}
            </div>
          </form>
        </div>
      </section>

      {/* 최신 데이터 & API & AI — 데이터셋 · 오픈 API · AI 모델 · AI Agent · MCP Server 탭(TODO-UI-017 · TODO-UI-021) */}
      {openPanels.length > 0 && (
        <section className="mx-auto max-w-[1440px] px-6 pt-14">
          <h2 className="mb-4 text-[28px] font-extrabold">
            <button
              type="button"
              onClick={toggleLatest}
              aria-expanded={!latestCollapsed}
              aria-controls="hub-latest"
              className="flex cursor-pointer items-baseline gap-3.5 text-left"
            >
              최신 데이터 &amp; API &amp; AI<span className="text-[15px] font-medium text-[#464c53]">수정일자 순</span>
              <ChevronDown
                className={`size-6 self-center text-[#464c53] transition-transform ${latestCollapsed ? "-rotate-90" : ""}`}
                aria-hidden
              />
              <span className="sr-only">{latestCollapsed ? "펼치기" : "접기"}</span>
            </button>
          </h2>
          <div id="hub-latest" hidden={latestCollapsed} className="rounded-xl border border-[#cdd1d5] px-6 pb-5 pt-3 md:px-8">
            <div className="mb-2 flex items-center justify-between">
              <div role="tablist" aria-label="자산 유형">
                {openPanels.map((p) => <PanelTab key={p} on={panel === p} onClick={() => setPanel(p)}>{PANEL_LABEL[p]}</PanelTab>)}
              </div>
              <Link href={moreHref} className="flex items-center gap-1 text-[15px] text-[#464c53]">
                더보기 <Plus className="size-3.5" aria-hidden />
              </Link>
            </div>
            <ol className="divide-y divide-[#eef0f2]">
              {panel === "datasets" ? (
                stats === null ? <Loading /> : stats.recent_datasets.length === 0 ? <Empty>등록된 데이터셋이 없습니다.</Empty> :
                stats.recent_datasets.slice(0, 5).map((d) => (
                  <li key={d.id}>
                    <Link href={hubDatasetHref(d.id)} className="group flex items-center gap-3 py-3">
                      <span className="min-w-0 truncate text-base font-bold group-hover:underline">{d.name}</span>
                      <span className={`shrink-0 rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.data}`}>{datasourceTypeLabel(d.datasource_type)}</span>
                      <span className="ml-auto hidden shrink-0 text-[13px] text-[#464c53] sm:inline">{d.datasource_name} · {ymd(d.updated_at)}</span>
                    </Link>
                  </li>
                ))
              ) : isAiPanel(panel) ? (
                aiItems === undefined ? <Loading /> : aiItems.length === 0 ? <Empty>등록된 {PANEL_LABEL[panel]}{panel === "model" ? "이" : "가"} 없습니다.</Empty> :
                aiItems.map((c) => <AiRow key={c.id} c={c} />)
              ) : (
                apis === null ? <Loading /> : apis.length === 0 ? <Empty>등록된 API가 없습니다.</Empty> :
                apis.map((a) => (
                  <li key={a.id}>
                    <Link href={hubApiHref(a.name)} className="group flex items-center gap-3 py-3">
                      <span className="min-w-0 truncate text-base font-bold group-hover:underline">{a.display_name || a.name}</span>
                      <span className={`shrink-0 rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.api}`}>{a.protocol || "API"}</span>
                      <span className="ml-auto hidden shrink-0 text-[13px] text-[#464c53] sm:inline">{a.department || a.owner_email || ""} · {ymd(a.updated_at)}</span>
                    </Link>
                  </li>
                ))
              )}
            </ol>
          </div>
        </section>
      )}

      {/* 공지사항 · 활용 사례(TODO-UI-004) */}
      <HomeBoard />

      {/* 안내 */}
      <section className="mx-auto max-w-[1440px] px-6 pb-16 pt-14">
        <h2 className="mb-4 text-[28px] font-extrabold">찾기 · 오류 신고 안내</h2>
        <div className="flex flex-wrap gap-7 rounded-xl border border-[#cdd1d5] px-6 py-7 md:px-8">
          <GuideBox
            kicker="찾는 데이터가 없다면?"
            title="통합 검색으로 다시 찾아보세요!"
            body="데이터셋뿐 아니라 API · 용어 · AI 에이전트까지 한 번에 찾습니다. 낱말을 바꾸거나 짧게 줄여 보세요."
            href={datasetsOpen ? hubListHref({ tab: "all" }) : undefined}
            icon={<Lightbulb className="size-9 text-[#c88a00]" aria-hidden />}
            iconBg="bg-[#fff6dc]"
          />
          <div className="hidden w-0 border-l border-dashed border-[#cdd1d5] md:block" aria-hidden />
          <GuideBox
            kicker="데이터가 이상하다면?"
            title="데이터 상세에서 오류를 신고해 보세요!"
            body="값 누락 · 설명 오류 · 적재 지연을 댓글의 '오류 신고'로 남기면 데이터 소유자가 확인하고 처리 결과를 알려 드립니다."
            icon={<ClipboardList className="size-9 text-[#15467c]" aria-hidden />}
            iconBg="bg-[#e6eefb]"
          />
        </div>
      </section>

      {/* 통계 */}
      {statItems.length > 0 && (
        <section className="bg-[#ecf2fe]">
          <div className="mx-auto flex max-w-[1440px] flex-col items-center gap-3 px-6 pb-16 pt-14 text-center">
            <h2 className="text-[32px] font-extrabold">한눈에 보는 사내 데이터·AI 자산</h2>
            <p className="mb-6 text-base text-[#464c53]">흩어진 데이터 · API · AI 자산을 한 곳에 모아 누구나 찾고 이해하고 신청해서 쓸 수 있게 합니다.</p>
            <div className={`grid w-full max-w-[1200px] grid-cols-2 gap-6 ${STAT_COLS[statItems.length] ?? "md:grid-cols-5"}`}>
              {statItems.map((s) => (
                <div key={s.label} className="flex flex-col items-center gap-2">
                  <s.icon className="size-12 text-[#15467c]" strokeWidth={1.3} aria-hidden />
                  <span className="text-base text-[#464c53]">{s.label}</span>
                  <span className="text-[38px] font-extrabold">{s.value == null ? "—" : s.value.toLocaleString()}</span>
                </div>
              ))}
            </div>
          </div>
        </section>
      )}
    </>
  )
}

function PanelTab({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={on}
      onClick={onClick}
      className={`mr-3.5 min-h-10 cursor-pointer px-0.5 text-[15px] font-bold ${on ? "text-[#1e2124] shadow-[inset_0_-3px_0_#063a74]" : "text-[#464c53]"}`}
    >
      {children}
    </button>
  )
}

/** AI 모델 · AI Agent · MCP Server 한 줄 — 이름 · 종류(모델) · 프레임워크(에이전트) 또는 전송 방식(MCP) · 부서 · 도구 수(MCP) · 수정일 */
function AiRow({ c }: { c: HubAiCard }) {
  const badge = c.kind === "mlflow" || c.kind === "oci" ? KIND_LABEL[c.kind]
    : c.kind === "agent" ? (c.framework || "AI Agent")
    : (c.transports[0] ? `MCP · ${c.transports[0]}` : "MCP")
  return (
    <li>
      <Link href={aiCardHref(c)} className="group flex items-center gap-3 py-3">
        <span className="min-w-0 truncate text-base font-bold group-hover:underline">{c.display_name || c.name}</span>
        <span className={`shrink-0 rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.model}`}>{badge}</span>
        <span className="ml-auto hidden shrink-0 text-[13px] text-[#464c53] sm:inline">{[c.department || c.owner, c.kind === "mcp" ? `도구 ${c.tools.toLocaleString()}개` : null, ymd(c.updated_at)].filter(Boolean).join(" · ")}</span>
      </Link>
    </li>
  )
}

function Loading() {
  return <li className="py-6 text-center text-sm text-[#464c53]">불러오는 중…</li>
}

function Empty({ children }: { children: React.ReactNode }) {
  return <li className="py-6 text-center text-sm text-[#464c53]">{children}</li>
}

function GuideBox({ kicker, title, body, href, icon, iconBg }: {
  kicker: string; title: string; body: string; href?: string; icon: React.ReactNode; iconBg: string
}) {
  return (
    <div className="relative flex min-h-[200px] flex-[1_1_260px] flex-col gap-2.5 pr-24">
      <span className="text-[15px] font-bold text-[#464c53]">{kicker}</span>
      <strong className="text-[22px]">{title}</strong>
      <span className="text-[15px] leading-relaxed text-[#464c53]">{body}</span>
      {href && (
        <Link href={href} className="mt-auto flex items-center gap-1.5 text-[15px] hover:underline">
          자세히보기 <ArrowRight className="size-4" aria-hidden />
        </Link>
      )}
      <span className={`absolute bottom-0 right-0 flex size-[76px] items-center justify-center rounded-full ${iconBg}`}>{icon}</span>
    </div>
  )
}
