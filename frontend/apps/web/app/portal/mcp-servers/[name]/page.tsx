"use client"

import Link from "next/link"
import { useParams, useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState, type ReactNode } from "react"
import { Download, ExternalLink, FileJson, LayoutDashboard } from "lucide-react"

import { RichTextViewer } from "@/components/comments/rich-text-viewer"
import { InfoTip, Tip } from "@/components/tip"
import { descriptionToHtml } from "@/features/datasets/description"
import { HubNote, Metric, Pill, type Tone } from "@/features/hub/dataset-views"
import { HUB_AI_PATH, HUB_MCP_PATH } from "@/features/hub/menu"
import { BADGE_CLASS, ymd } from "@/features/hub/format"
import { InfoTable, JsonBlock, LifecycleNotice, ListTable, OwnerName, RiskPill, SectionTitle, StatusPill } from "@/features/hub/hub-detail"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { fetchMcpServer, fetchMcpServerJson, fetchMcpServerStatusHistory, fetchMcpServerVersions } from "@/features/mcp-servers/api"
import {
  DEPLOYMENT_FIELD_HELP,
  FRAMEWORK_LABEL,
  HEALTH_LABEL,
  POLICY_MODE_LABEL,
  PROVIDER_LABEL,
  ROW_SOURCE_LABELS,
  SERVER_FIELD_HELP as H,
  authMethodLabel,
  type McpServerDetail,
  type McpServerVersion,
  type McpStatusHistory,
  type McpTool,
} from "@/features/mcp-servers/data/schema"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"
import { RISK_LABEL } from "@/lib/risk"

const TRAIL = ["AI 모델·에이전트", "MCP Server", "MCP 서버 상세"]

type Tab = "overview" | "tools" | "resources" | "deployments" | "history" | "json"
const TAB_HELP: Record<Tab, string> = {
  overview: "서버 정보 · Registry 메타데이터 · 서버가 보고한 값 · 사용 안내",
  tools: "AI 에이전트가 부를 수 있는 도구 — 도구 묶음 · 위험도 · 입력 스키마",
  resources: "서버가 내주는 리소스(읽을 수 있는 데이터)와 프롬프트(미리 만든 요청 틀)",
  deployments: "이 서버 정의로 실제로 떠 있는 서버(환경별) — 상태 · 노출 도구 · 정책",
  history: "서버 기능(도구 정의)이 바뀐 버전 이력과 상태 변경 이력",
  json: "MCP Registry 표준(server.json) 형식으로 내보낸 서버 정의",
}

const COL_HELP = {
  동작: "조회: 읽기만 하는 도구 · 변경(쓰기): 데이터나 설정을 바꾸는 도구",
  위험도: "도구를 잘못 썼을 때 영향의 크기 — 낮음 · 보통 · 높음 · 치명. '추정'은 아직 관리자가 확인하지 않은 값",
  "사람 승인": "이 도구를 쓰기 전에 사람이 승인해야 하는지",
  출처: "도구 정의를 어디서 가져왔는지(MCP 수집 · Forge REST · 매니페스트 · 수동 등록 등)",
}

/** 탭마다 위에 두는 안내(TODO-UI-016 — 데이터셋 · API · 모델 · 에이전트 상세와 같은 문법) */
const TAB_NOTE: Record<Tab, ReactNode> = {
  overview: null,
  tools: <>AI 에이전트가 이 서버로 부를 수 있는 <b>도구</b>입니다. <b>변경(쓰기)</b> 도구와 위험도가 높은 도구는 데이터나 설정을 바꿀 수 있으니 먼저 확인하세요.</>,
  resources: <>서버가 읽기용으로 내주는 <b>리소스</b>(데이터)와 미리 만들어 둔 요청 틀인 <b>프롬프트</b>입니다.</>,
  deployments: <>이 서버 정의로 실제로 떠 있는 서버입니다. 환경(DEV · STG · PROD)마다 <b>상태 · 헬스</b>, 에이전트에 열어 준 <b>도구 수</b>와 정책을 봅니다.</>,
  history: <>서버 기능(도구 정의)이 바뀔 때마다 남는 <b>기능 버전</b>과 상태(초안 · 활성 · 사용 중단 등) <b>변경 이력</b>입니다.</>,
  json: <>MCP Registry 에 올리거나 다른 카탈로그로 옮길 때 쓰는 표준 형식(server.json)입니다. 등록 정보로 자동으로 만듭니다.</>,
}

const HEALTH_TONE: Record<string, Tone> = { healthy: "good", degraded: "warn", down: "bad" }

/** 바깥 링크는 http(s) 만 — 다른 스킴은 글자로만 보인다. */
function SafeLink({ href }: { href: string }) {
  if (!/^https?:\/\//i.test(href)) return <span>{href}</span>
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[#063a74] hover:underline">
      {href} <ExternalLink className="size-3.5" aria-hidden />
    </a>
  )
}

export default function HubMcpServerDetailPage() {
  return (
    <Suspense>
      <HubMcpServerDetailInner />
    </Suspense>
  )
}

/**
 * MCP 서버 상세 — 관리 콘솔과 같은 정보를 읽기 전용으로(TODO-UI-003). 편집 · 배포 · 정책 · 자격 증명은 관리 콘솔.
 * 다른 포털 상세와 같은 문법(TODO-UI-016): 할 일 줄, 탭은 주소(?tab=)에, 탭마다 안내 상자, 개요 위에 숫자 카드, 상태 · 위험도 Pill.
 */
function HubMcpServerDetailInner() {
  const params = useParams<{ name: string }>()
  const router = useRouter()
  const search = useSearchParams()
  const name = decodeURIComponent(params?.name ?? "")
  const { isMenuAllowed, canUseFeature, loaded } = usePermissions()
  const allowed = isMenuAllowed("mcp-servers")
  const [server, setServer] = useState<McpServerDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [history, setHistory] = useState<McpStatusHistory[]>([])
  const [versions, setVersions] = useState<McpServerVersion[]>([])

  useEffect(() => {
    if (!loaded || !allowed || !name) return
    let alive = true
    setServer(null)
    setError(null)
    fetchMcpServer(name)
      .then((d) => alive && setServer(d))
      .catch((e) => alive && setError(errorMessage(e) ?? "MCP 서버 정보를 불러오지 못했습니다."))
    fetchMcpServerStatusHistory(name).then((h) => alive && setHistory(h)).catch(() => alive && setHistory([]))
    fetchMcpServerVersions(name).then((v) => alive && setVersions(v)).catch(() => alive && setVersions([]))
    return () => { alive = false }
  }, [loaded, allowed, name])

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={TRAIL} title="MCP 서버 상세">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">MCP Server 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }
  if (error) {
    return (
      <HubPageHead trail={TRAIL} title="MCP 서버 상세">
        <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-6 py-5 text-[15px] text-[#8f1d1d]">{error}</p>
        <BackToList />
      </HubPageHead>
    )
  }
  if (!server) {
    return (
      <HubPageHead trail={TRAIL} title="MCP 서버 상세">
        <p className="py-16 text-center text-sm text-[#464c53]">불러오는 중…</p>
      </HubPageHead>
    )
  }

  const html = descriptionToHtml(server.description)
  // 원천에서 사라진 항목(removed_at)은 빼고 보인다
  const tools = (server.tools ?? []).filter((t) => !t.removed_at)
  const resources = (server.resources ?? []).filter((r) => !r.removed_at)
  const prompts = (server.prompts ?? []).filter((p) => !p.removed_at)
  const deployments = server.deployments ?? []
  const statusNote = history.find((h) => h.to_status === server.status)?.note ?? null
  const tabs: { key: Tab; label: string }[] = [
    { key: "overview", label: "개요" },
    { key: "tools", label: `도구 (${tools.length})` },
    { key: "resources", label: `리소스 · 프롬프트 (${resources.length + prompts.length})` },
    { key: "deployments", label: `배포 (${deployments.length})` },
    { key: "history", label: `버전 · 이력 (${versions.length})` },
    { key: "json", label: "server.json" },
  ]
  const asked = search.get("tab") as Tab | null
  const tab: Tab = asked && tabs.some((t) => t.key === asked) ? asked : "overview"
  const setTab = (t: Tab) => router.replace(`${HUB_MCP_PATH}/${encodeURIComponent(server.name)}${t === "overview" ? "" : `?tab=${t}`}`, { scroll: false })
  const liveDeployments = deployments.filter((d) => d.status === "active").length

  return (
    <HubPageHead trail={TRAIL} title={server.display_name || server.title || server.name}>
      <div className="-mt-2 mb-4 flex flex-wrap items-center gap-1.5">
        <span className={`rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.model}`}>MCP</span>
        <Tip label={H["상태"]}><span><StatusPill status={server.status} /></span></Tip>
        <Tip label={H["프레임워크"]}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.model}`}>{FRAMEWORK_LABEL[server.framework] ?? server.framework}</span></Tip>
        {server.target_platform && <Tip label={H["대상 플랫폼"]}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.data}`}>{server.target_platform}</span></Tip>}
        {server.category && <Tip label={H["카테고리"]}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{server.category}</span></Tip>}
        <Tip label={H["제공자 유형"]}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{PROVIDER_LABEL[server.provider_type] ?? server.provider_type}</span></Tip>
        {server.mutating_tool_count > 0 && (
          <Tip label="데이터나 설정을 바꿀 수 있는 도구 수 — 도구 탭의 '변경(쓰기)'">
            <span className="rounded bg-[#fff8e6] px-2 py-0.5 text-xs text-[#6b4500]">변경 도구 {server.mutating_tool_count}</span>
          </Tip>
        )}
        {(server.display_name || server.title) && <span className="ml-1 font-mono text-[13px] text-[#464c53]">{server.name}</span>}
      </div>

      <LifecycleNotice status={server.status} />
      {statusNote && server.status !== "active" && <p className="-mt-3 mb-5 px-1 text-sm text-[#6b4500]">사유: {statusNote}</p>}

      {html && (
        <div className="mb-5 flex flex-col gap-3 rounded-xl bg-[#ecf2fe] px-6 py-5 md:flex-row md:gap-5">
          <span className="shrink-0 text-lg font-extrabold leading-tight text-[#063a74]">소개</span>
          <div className="min-w-0 text-[15px] leading-relaxed"><RichTextViewer html={html} /></div>
        </div>
      )}

      {/* 할 수 있는 일 — 다른 포털 상세와 같은 줄. MCP 서버는 관심 데이터 종류가 아니라 [관심 데이터 담기]가 없다 */}
      <div className="mb-8 flex flex-wrap items-center gap-2">
        {canUseFeature("mcp.edit") && (
          <Link href={`/console/mcp-servers?server=${encodeURIComponent(server.name)}`} className="flex items-center gap-1.5 rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">
            <LayoutDashboard className="size-4" aria-hidden /> 관리 콘솔에서 열기
          </Link>
        )}
        <button type="button" onClick={() => setTab("json")} className="flex cursor-pointer items-center gap-1.5 rounded-md border border-[#cdd1d5] px-4 py-2.5 text-sm font-bold hover:bg-[#f4f5f6]">
          <FileJson className="size-4" aria-hidden /> server.json 보기
        </button>
        <span className="ml-auto text-sm text-[#464c53]">
          버전 <b className="text-[#1e2124]">{server.version || "–"}</b> · 도구 <b className="text-[#1e2124]">{tools.length.toLocaleString()}</b>개 · 운영 배포 <b className="text-[#1e2124]">{liveDeployments}</b>곳
        </span>
      </div>

      <div role="tablist" aria-label="MCP 서버 상세" className="mb-6 flex flex-wrap border-b border-[#cdd1d5]">
        {tabs.map((t) => (
          <Tip key={t.key} label={TAB_HELP[t.key]}>
            <button
              type="button"
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => setTab(t.key)}
              className={`min-h-12 cursor-pointer px-4 text-[15px] font-bold ${tab === t.key ? "text-[#063a74] shadow-[inset_0_-3px_0_#063a74]" : "text-[#464c53]"}`}
            >
              {t.label}
            </button>
          </Tip>
        ))}
      </div>

      {TAB_NOTE[tab] && <HubNote>{TAB_NOTE[tab]}</HubNote>}
      {tab === "overview" && <OverviewTab server={server} tools={tools} resources={resources.length} prompts={prompts.length} />}
      {tab === "tools" && <ToolsTab server={server} tools={tools} />}
      {tab === "resources" && (
        <>
          <SectionTitle count={resources.length}>리소스</SectionTitle>
          <ListTable
            head={["리소스", "설명", "형식", "출처"]}
            help={{ "리소스": "서버가 읽기용으로 내주는 데이터(URI). '템플릿'은 URI 안의 {변수}를 채워 쓰는 리소스", "형식": "MIME 형식", "출처": COL_HELP.출처 }}
            empty="수집된 리소스가 없습니다."
            rows={resources.map((r) => [
              <span key="n"><span className="block">{r.title || r.name || r.uri}</span><span className="break-all font-mono text-xs text-[#464c53]">{r.uri}{r.is_template ? " (템플릿)" : ""}</span></span>,
              r.description || "—",
              r.mime_type || "—",
              ROW_SOURCE_LABELS[r.source] ?? r.source,
            ])}
          />
          <SectionTitle count={prompts.length}>프롬프트</SectionTitle>
          <ListTable
            head={["프롬프트", "설명", "인자", "출처"]}
            help={{ "프롬프트": "서버가 미리 만들어 둔 요청 틀 — 인자를 채워 쓴다", "인자": "* 표시는 꼭 넣어야 하는 인자", "출처": COL_HELP.출처 }}
            empty="수집된 프롬프트가 없습니다."
            rows={prompts.map((p) => [
              <span key="n"><span className="block">{p.title || p.name}</span>{p.title && <span className="font-mono text-xs text-[#464c53]">{p.name}</span>}</span>,
              p.description || "—",
              p.arguments?.length ? (
                <ul key="a" className="flex flex-col gap-0.5">
                  {p.arguments.map((a, i) => (
                    <li key={i}>
                      <span className="font-mono text-[13px]">{String(a.name ?? "")}{a.required ? "*" : ""}</span>
                      {a.description ? <span className="text-xs text-[#464c53]"> — {String(a.description)}</span> : null}
                    </li>
                  ))}
                </ul>
              ) : "—",
              ROW_SOURCE_LABELS[p.source] ?? p.source,
            ])}
          />
        </>
      )}
      {tab === "deployments" && <DeploymentsTab server={server} />}
      {tab === "history" && <HistoryTab versions={versions} history={history} />}
      {tab === "json" && <ServerJson name={server.name} />}

      <BackToList />
    </HubPageHead>
  )
}

function OverviewTab({ server, tools, resources, prompts }: { server: McpServerDetail; tools: McpTool[]; resources: number; prompts: number }) {
  const source = [server.source_repo, server.source_path].filter(Boolean).join(" · ")
  const deployments = server.deployments ?? []
  const healthy = deployments.filter((d) => d.health_status === "healthy").length
  const mutating = tools.filter((t) => t.mutating).length
  const approval = tools.filter((t) => t.requires_approval).length
  const agents = deployments.reduce((n, d) => n + d.agent_count, 0)
  return (
    <>
      <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Metric label="도구" value={tools.length.toLocaleString()} unit="개" note={mutating ? `변경(쓰기) ${mutating}개${approval ? ` · 사람 승인 ${approval}개` : ""}` : "모두 조회 도구"} />
        <Metric label="리소스 · 프롬프트" value={(resources + prompts).toLocaleString()} unit="개" note={`리소스 ${resources} · 프롬프트 ${prompts}`} />
        <Metric label="배포" value={deployments.length.toLocaleString()} unit="곳" note={deployments.length ? `정상 ${healthy}곳` : "배포된 곳 없음"} />
        <Metric label="쓰는 에이전트" value={agents.toLocaleString()} unit="개" note={server.last_synced_at ? `최근 수집 ${ymd(server.last_synced_at)}` : undefined} />
      </div>
      <SectionTitle>카탈로그 정보</SectionTitle>
      <InfoTable rows={[
        ["이름", <span key="n" className="font-mono text-[13px]">{server.name}</span>, H["이름"]],
        ["표시 이름", server.display_name, H["표시명"]],
        ["URN", <span key="u" className="font-mono text-[13px]">{server.urn}</span>, "MCP 서버의 고유 식별자(Uniform Resource Name)"],
        ["상태", <StatusPill key="s" status={server.status} />, H["상태"]],
        ["버전", server.version, H["버전"]],
        ["제공자 유형", PROVIDER_LABEL[server.provider_type] ?? server.provider_type, H["제공자 유형"]],
        ["벤더", server.vendor, H["벤더"]],
        ["프레임워크", FRAMEWORK_LABEL[server.framework] ?? server.framework, H["프레임워크"]],
        ["대상 플랫폼", server.target_platform, H["대상 플랫폼"]],
        ["담당자", server.owner_email ? <OwnerName key="o" email={server.owner_email} /> : null, H["소유자"]],
        ["부서", server.department, H["부서"]],
        ["카테고리", server.category, H["카테고리"]],
        ["태그", server.tags?.length ? <Chips key="t" items={server.tags} /> : null, H["태그"]],
        ["지원 전송", server.supported_transports?.join(", "), H["지원 전송"]],
        ["도구 수", `${server.tool_count.toLocaleString()}개 (변경 ${server.mutating_tool_count.toLocaleString()}개)`, "수집된 도구 수와 그 가운데 데이터 · 설정을 바꾸는 도구 수"],
        ["소스 저장소", source || null, H["소스 저장소"]],
        ["패키지 체크섬", server.package_checksum ? <span key="c" className="font-mono text-xs">{server.package_checksum}</span> : null, H["패키지 체크섬"]],
        ["OCI 아티팩트", server.oci_artifact_ref ? <span key="o" className="font-mono text-xs">{server.oci_artifact_ref}</span> : null, H["OCI 아티팩트"]],
        ["최근 수집", server.last_synced_at ? ymd(server.last_synced_at) : null, H["최근 수집"]],
        ["등록", [server.created_at ? ymd(server.created_at) : null, server.created_by].filter(Boolean).join(" · "), H["등록"]],
        ["수정", [server.updated_at ? ymd(server.updated_at) : null, server.updated_by].filter(Boolean).join(" · "), H["수정"]],
      ]} />

      <SectionTitle>MCP Registry 정보</SectionTitle>
      <InfoTable empty={server.packages?.length || server.remotes?.length ? undefined : "MCP Registry 에 올린 정보가 없습니다."} rows={[
        ["Registry 이름", server.registry_name ? <span key="r" className="font-mono text-[13px]">{server.registry_name}</span> : null, H["Registry 이름"]],
        ["제목", server.title, H["제목"]],
        ["웹사이트", server.website_url ? <SafeLink key="w" href={server.website_url} /> : null, H["웹사이트"]],
        ["저장소", server.repository_url ? <SafeLink key="s" href={server.repository_url} /> : null, H["저장소"]],
        ["라이선스", server.license, H["라이선스"]],
      ]} />
      <div className="mt-4 grid gap-6 md:grid-cols-2">
        {server.packages?.length ? <LabeledJson title="packages" tip={H["packages"]!} value={server.packages} /> : null}
        {server.remotes?.length ? <LabeledJson title="remotes" tip={H["remotes"]!} value={server.remotes} /> : null}
      </div>

      {(server.server_info || server.protocol_version || server.capabilities || server.capability_hash) && (
        <>
          <SectionTitle>서버가 보고한 값</SectionTitle>
          <InfoTable rows={[
            ["프로토콜 버전", server.protocol_version, H["프로토콜 버전"]],
            ["capability 해시", server.capability_hash ? <span key="h" className="font-mono text-xs">{server.capability_hash}</span> : null, H["capability 해시"]],
          ]} />
          <div className="mt-4 grid gap-6 md:grid-cols-2">
            {server.server_info && <LabeledJson title="serverInfo" tip={H["serverInfo"]!} value={server.server_info} />}
            {server.capabilities && <LabeledJson title="capabilities" tip={H["capabilities"]!} value={server.capabilities} />}
          </div>
        </>
      )}

      {server.instructions && (
        <>
          <SectionTitle><InfoTip tip={H["instructions"]}>사용 안내</InfoTip></SectionTitle>
          <p className="whitespace-pre-line rounded-xl bg-[#f4f5f6] px-6 py-4 text-[15px] leading-relaxed">{server.instructions}</p>
        </>
      )}
    </>
  )
}

function ToolsTab({ server, tools }: { server: McpServerDetail; tools: McpTool[] }) {
  const groups = [...(server.groups ?? [])].sort((a, b) => a.sort_order - b.sort_order)
  const groupLabel = new Map(groups.map((g) => [g.key, g.label || g.key]))
  return (
    <>
      {groups.length > 0 && (
        <>
          <SectionTitle count={groups.length}>도구 묶음</SectionTitle>
          <ListTable
            head={["묶음", "설명", "기본 사용", "동작", "기본 위험도", "도구 수"]}
            help={{
              "묶음": "Argus Forge 서버가 설정으로 켜고 끄는 도구 단위",
              "기본 사용": "설정을 따로 하지 않았을 때 켜져 있는지",
              "동작": COL_HELP.동작,
              "기본 위험도": "묶음 안 도구에 기본으로 매기는 위험도",
            }}
            empty=""
            rows={groups.map((g) => [
              <span key="n"><span className="block">{g.label || g.key}</span><span className="font-mono text-xs text-[#464c53]">{g.config_key || g.key}</span></span>,
              g.description || "—",
              g.default_enabled ? "켜짐" : "꺼짐",
              g.mutating ? <Pill key="m" tone="warn">변경(쓰기)</Pill> : "조회",
              <RiskPill key="r" risk={g.default_risk} />,
              `${g.tool_count.toLocaleString()}개`,
            ])}
          />
        </>
      )}

      <SectionTitle count={tools.length}>도구</SectionTitle>
      <ListTable
        head={["도구", "설명", "동작", "위험도", "사람 승인", "출처"]}
        help={COL_HELP}
        empty="수집된 도구가 없습니다."
        rows={tools.map((t) => [
          <span key="n">
            <span className="font-mono text-[13px]">{t.name}</span>
            {t.title && <span className="block text-xs text-[#464c53]">{t.title}</span>}
            {t.group_key && <span className="block text-xs text-[#464c53]">묶음: {groupLabel.get(t.group_key) ?? t.group_key}</span>}
            <ToolMore tool={t} />
          </span>,
          t.description || "—",
          t.mutating ? <Pill key="m" tone="warn">변경(쓰기)</Pill> : "조회",
          t.risk ? <RiskPill key="r" risk={t.risk} suffix={t.risk_confirmed ? undefined : " (추정)"} /> : "—",
          t.requires_approval ? <Pill key="a" tone="warn">필요</Pill> : "—",
          ROW_SOURCE_LABELS[t.source] ?? t.source,
        ])}
      />
    </>
  )
}

/** 도구 세부 — annotations · 입력/출력 스키마 · 리소스 유형 · 메모(펼쳐 보기) */
function ToolMore({ tool }: { tool: McpTool }) {
  const has = tool.input_schema || tool.output_schema || tool.annotations || tool.resource_types?.length || tool.notes
  if (!has) return null
  return (
    <details className="mt-1">
      <summary className="cursor-pointer text-xs font-normal text-[#063a74]">자세히</summary>
      <div className="mt-2 flex min-w-[340px] flex-col gap-3 font-normal">
        {tool.resource_types?.length ? <p className="text-xs"><InfoTip tip={H["리소스 유형"]}>리소스 유형</InfoTip>: {tool.resource_types.join(", ")}</p> : null}
        {tool.notes && <p className="text-xs"><InfoTip tip={H["메모"]}>메모</InfoTip>: {tool.notes}</p>}
        {tool.annotations && <LabeledJson title="annotations" tip={H["annotations"]!} value={tool.annotations} small />}
        {tool.input_schema && <LabeledJson title="inputSchema" tip={H["inputSchema"]!} value={tool.input_schema} small />}
        {tool.output_schema && <LabeledJson title="outputSchema" tip={H["outputSchema"]!} value={tool.output_schema} small />}
      </div>
    </details>
  )
}

function DeploymentsTab({ server }: { server: McpServerDetail }) {
  const D = DEPLOYMENT_FIELD_HELP
  const deployments = server.deployments ?? []
  return (
    <>
      <SectionTitle count={deployments.length}>배포</SectionTitle>
      <ListTable
        head={["배포", "환경", "상태", "헬스", "전송 · 인증", "노출 도구", "정책", "쓰는 에이전트"]}
        help={{
          "배포": D["이름"],
          "환경": D["환경"],
          "상태": D["상태"],
          "헬스": D["헬스"],
          "전송 · 인증": `${D["전송"]}\n${D["인증 방식"]}`,
          "노출 도구": "이 배포에서 에이전트가 실제로 쓸 수 있는 도구 수 · 켜진 변경 묶음 · 그 가운데 가장 높은 위험도",
          "정책": `${D["정책 모드"]}\n열린 finding: 승인 정책과 실제 설정이 다른 곳`,
          "쓰는 에이전트": "이 배포에 연결된 AI 에이전트 수",
        }}
        empty="배포된 곳이 없습니다."
        rows={deployments.map((d) => [
          <span key="n">
            <span className="block">{d.display_name || d.name}</span>
            {d.endpoint && <span className="block break-all font-mono text-xs text-[#464c53]">{d.endpoint}</span>}
            {d.deployed_version && <span className="block text-xs text-[#464c53]">배포 버전 {d.deployed_version}</span>}
          </span>,
          d.environment,
          <StatusPill key="s" status={d.status} />,
          <span key="h"><Pill tone={HEALTH_TONE[d.health_status] ?? "none"}>{HEALTH_LABEL[d.health_status] ?? d.health_status}</Pill>{d.last_health_check_at && <span className="block text-xs text-[#464c53]">{ymd(d.last_health_check_at)}</span>}</span>,
          `${d.transport} · ${authMethodLabel(d.auth_method)}`,
          <span key="t">
            {d.exposed_tool_count.toLocaleString()}개
            {d.max_exposed_risk && <span className="block text-xs text-[#464c53]">최고 위험도 {RISK_LABEL[d.max_exposed_risk] ?? d.max_exposed_risk}</span>}
            {d.enabled_mutating_groups.length > 0 && <span className="block text-xs text-[#464c53]">변경 묶음: {d.enabled_mutating_groups.join(", ")}</span>}
          </span>,
          <span key="p">
            {POLICY_MODE_LABEL[d.policy_mode] ?? d.policy_mode}
            {d.policy_version && <span className="block text-xs text-[#464c53]">정책 {d.policy_version}</span>}
            {d.open_finding_count > 0 && <span className="block text-xs text-[#8f1d1d]">열린 finding {d.open_finding_count}</span>}
            {d.warning_count > 0 && <span className="block text-xs text-[#6b4500]">경고 {d.warning_count}</span>}
          </span>,
          `${d.agent_count.toLocaleString()}개`,
        ])}
      />
    </>
  )
}

function HistoryTab({ versions, history }: { versions: McpServerVersion[]; history: McpStatusHistory[] }) {
  return (
    <>
      <SectionTitle count={versions.length}><InfoTip tip={H["capability 해시"]}>기능 버전</InfoTip></SectionTitle>
      <ListTable
        head={["일시", "보고 버전", "도구 수", "수집 경로", "지문"]}
        help={{ "보고 버전": "그때 서버가 보고한 버전(serverInfo.version)", "수집 경로": COL_HELP.출처 }}
        empty="기록된 기능 버전이 없습니다."
        rows={versions.map((v) => [
          v.created_at ? ymd(v.created_at) : "—",
          v.reported_version ?? "—",
          `${v.tool_count.toLocaleString()}개`,
          [v.source ? (ROW_SOURCE_LABELS[v.source] ?? v.source) : null, v.deployment_name].filter(Boolean).join(" · ") || "—",
          <span key="h" className="font-mono text-xs">{v.capability_hash.slice(0, 12)}</span>,
        ])}
      />
      <SectionTitle count={history.length}>상태 변경 이력</SectionTitle>
      <ListTable
        head={["일시", "변경", "사유", "변경한 사람"]}
        empty="상태 변경 이력이 없습니다."
        rows={history.map((h) => [
          h.changed_at ? ymd(h.changed_at) : "—",
          <span key="c" className="flex flex-wrap items-center gap-1.5">{h.from_status && <><StatusPill status={h.from_status} /> →</>}<StatusPill status={h.to_status} /></span>,
          h.note || "—",
          h.changed_by || "—",
        ])}
      />
    </>
  )
}

/** server.json(MCP Registry 표준) — 열 때 불러오고 내려받을 수 있다. */
function ServerJson({ name }: { name: string }) {
  const [json, setJson] = useState<Record<string, unknown> | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    fetchMcpServerJson(name).then((j) => alive && setJson(j)).catch((e) => alive && setError(errorMessage(e) ?? "server.json 을 만들지 못했습니다."))
    return () => { alive = false }
  }, [name])
  if (error) return <p className="mt-6 text-sm text-[#8f1d1d]">{error}</p>
  if (!json) return <p className="py-10 text-center text-sm text-[#464c53]">불러오는 중…</p>
  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(json, null, 2)], { type: "application/json" }))
    const a = document.createElement("a")
    a.href = url
    a.download = `${name}.server.json`
    a.click()
    URL.revokeObjectURL(url)
  }
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={download} className="ml-auto flex cursor-pointer items-center gap-1.5 rounded-md border border-[#cdd1d5] px-4 py-2 text-sm font-bold">
          <Download className="size-4" aria-hidden /> 내려받기
        </button>
      </div>
      <JsonBlock value={json} label="server.json" />
    </div>
  )
}

function LabeledJson({ title, tip, value, small }: { title: string; tip: string; value: unknown; small?: boolean }) {
  return (
    <div className="min-w-0">
      <InfoTip tip={tip} className={small ? "mb-1 inline-block text-xs font-bold" : "mb-2 inline-block text-base font-bold"}>{title}</InfoTip>
      <JsonBlock value={value} label={title} />
    </div>
  )
}

function Chips({ items }: { items: string[] }) {
  return (
    <span className="flex flex-wrap gap-1">
      {items.map((t) => <span key={t} className={`rounded-full px-2.5 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{t}</span>)}
    </span>
  )
}

function BackToList() {
  return (
    <div className="mt-10 flex justify-center">
      <Link href={`${HUB_AI_PATH}?tab=mcp`} className="rounded-md border border-[#cdd1d5] px-6 py-3 text-[15px] font-bold">목록으로</Link>
    </div>
  )
}
