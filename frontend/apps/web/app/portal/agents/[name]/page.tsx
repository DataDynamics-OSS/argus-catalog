"use client"

import Link from "next/link"
import { useParams, useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState, type ReactNode } from "react"
import { LayoutDashboard } from "lucide-react"

import { RichTextViewer } from "@/components/comments/rich-text-viewer"
import { Tip } from "@/components/tip"
import {
  fetchAIAgentCard,
  fetchAIAgentDetail,
  fetchAIAgentEvals,
  fetchAIAgentMetering,
  fetchAIAgentStatusHistory,
  type AIAgentCard,
  type AIAgentDetail,
  type AIAgentEval,
  type AIAgentMetering,
  type AIAgentStatusHistory,
} from "@/features/ai-agents/api"
import {
  ACCESS_LABEL,
  AUTONOMY_LABEL,
  IDENTITY_STATE_LABEL,
  IDENTITY_TYPE_LABEL,
  IMPACT_RESULT_LABEL,
  RISK_TIER_LABEL,
} from "@/features/ai-agents/components/ai-agents-skills-data"
import {
  AGENT_LINK_RELATION_LABEL,
  AGENT_LINK_TARGET_LABEL,
  COMPLETENESS_LABEL,
  MANAGED_BY_LABEL,
  OWNER_STATE_HINT,
  OWNER_STATE_LABEL,
} from "@/features/ai-agents/data/schema"
import { descriptionToHtml } from "@/features/datasets/description"
import {
  AGENT_FIELD_HELP as H,
  AUTH_HELP,
  AUTONOMY_HELP,
  EXEC_POLICY_HELP,
  IDENTITY_HELP,
  INVOCATION_HELP,
  MEMORY_HELP,
  PII_HELP,
  PROTOCOL_HELP,
  RISK_TIER_HELP,
  TOOL_RISK_HELP,
} from "@/features/hub/agent-help"
import { HUB_AGENTS_PATH, HUB_AI_PATH } from "@/features/hub/menu"
import { BADGE_CLASS, hubAgentHref, hubDatasetHref, hubMcpHref, hubModelHref, ymd } from "@/features/hub/format"
import { BulletList, HelpList, InfoTable, JsonBlock, LifecycleNotice, ListTable, OwnerName, RiskPill, SectionTitle, StatusPill, type InfoRow } from "@/features/hub/hub-detail"
import { HubNote, Metric, Pill } from "@/features/hub/dataset-views"
import { FavoriteButton } from "@/features/hub/favorite-button"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { usePermissions } from "@/features/permissions/use-permissions"
import { LIFECYCLE_LABEL } from "@/lib/lifecycle"
import { errorMessage } from "@/lib/notify"
import { RISK_LABEL } from "@/lib/risk"

const TRAIL = ["AI 모델·에이전트", "AI Agent", "AI Agent 상세"]

type Tab = "overview" | "skills" | "data" | "governance" | "quality" | "card"
const TAB_HELP: Record<Tab, string> = {
  overview: "기본 정보 · 모델과 구조 · 호출 방법 · 이용 현황 · 할 수 있는 일",
  skills: "에이전트가 하는 일(스킬)과 쓰는 도구 · 연결된 MCP 서버, 입출력 형식",
  data: "접근하는 데이터와 다른 에이전트 · 모델 · 데이터셋과의 연결",
  governance: "개인정보 처리 · 위험 등급 · 사람 승인 · 실행 신원 · 가드레일 등 안전장치",
  quality: "평가 기록 · 버전 · 상태 변경 이력",
  card: "다른 에이전트가 이 에이전트를 찾고 부를 때 쓰는 A2A 에이전트 카드",
}

function help(intro: string, items: [string, string][], note?: string) {
  return <HelpList intro={intro} items={items} note={note} />
}

function yesNo(v: boolean) {
  return v ? "예" : "아니오"
}

/** 탭마다 위에 두는 안내(TODO-UI-015 — 데이터셋 · API · 모델 상세와 같은 문법) */
const TAB_NOTE: Record<Tab, ReactNode> = {
  overview: null,
  skills: <>이 에이전트가 하는 일(<b>스킬</b>)과 그 일을 위해 부르는 <b>도구</b> · <b>MCP 서버</b>입니다. 위험도가 높거나 사람 승인이 필요한 도구를 먼저 확인하세요.</>,
  data: <>이 에이전트가 읽고 쓰는 <b>데이터</b>와 다른 에이전트 · 모델과의 <b>연결</b>입니다. 개인정보가 든 데이터에 접근하면 거버넌스 탭의 처리 방식을 함께 보세요.</>,
  governance: <>개인정보 처리 · 위험 등급 · 사람 승인 · 실행 신원 같은 <b>안전장치</b>입니다. 업무에 쓰기 전에 사내 기준에 맞는지 확인하세요.</>,
  quality: <>이 에이전트를 시험한 <b>평가 기록</b>과 <b>버전</b>, 상태(초안 · 운영 · 중단 등) 변경 이력입니다.</>,
  card: <>다른 에이전트가 이 에이전트를 찾아 부를 때 읽는 카드(Agent2Agent 규격)입니다. 등록 정보로 자동으로 만듭니다.</>,
}


export default function HubAgentDetailPage() {
  return (
    <Suspense>
      <HubAgentDetailInner />
    </Suspense>
  )
}

/**
 * AI Agent 상세 — 관리 콘솔과 같은 정보를 읽기 전용으로(TODO-UI-003). 편집 · 평가 등록 · 배포는 관리 콘솔.
 * 데이터셋 · API · 모델 상세와 같은 포털 문법(TODO-UI-015): 할 일 줄, 탭은 주소(?tab=)에, 탭마다 안내 상자, 이용 현황은 숫자 카드.
 */
function HubAgentDetailInner() {
  const params = useParams<{ name: string }>()
  const router = useRouter()
  const search = useSearchParams()
  const name = decodeURIComponent(params?.name ?? "")
  const { isMenuAllowed, canUseFeature, loaded } = usePermissions()
  const allowed = isMenuAllowed("ai-agents")
  const [agent, setAgent] = useState<AIAgentDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [metering, setMetering] = useState<AIAgentMetering | null>(null)
  const [evals, setEvals] = useState<AIAgentEval[]>([])
  const [history, setHistory] = useState<AIAgentStatusHistory[]>([])
  const [card, setCard] = useState<AIAgentCard | null>(null)

  useEffect(() => {
    if (!loaded || !allowed || !name) return
    let alive = true
    setAgent(null)
    setError(null)
    fetchAIAgentDetail(name)
      .then((d) => alive && setAgent(d))
      .catch((e) => alive && setError(errorMessage(e) ?? "AI Agent 정보를 불러오지 못했습니다."))
    // 부수 정보 — 실패해도 상세는 그대로 보인다
    fetchAIAgentMetering(name).then((m) => alive && setMetering(m)).catch(() => alive && setMetering(null))
    fetchAIAgentEvals(name).then((v) => alive && setEvals(v)).catch(() => alive && setEvals([]))
    fetchAIAgentStatusHistory(name).then((h) => alive && setHistory(h)).catch(() => alive && setHistory([]))
    fetchAIAgentCard(name).then((c) => alive && setCard(c)).catch(() => alive && setCard(null))
    return () => { alive = false }
  }, [loaded, allowed, name])

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={TRAIL} title="AI Agent 상세">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">AI Agent 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }
  if (error) {
    return (
      <HubPageHead trail={TRAIL} title="AI Agent 상세">
        <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-6 py-5 text-[15px] text-[#8f1d1d]">{error}</p>
        <BackToList />
      </HubPageHead>
    )
  }
  if (!agent) {
    return (
      <HubPageHead trail={TRAIL} title="AI Agent 상세">
        <p className="py-16 text-center text-sm text-[#464c53]">불러오는 중…</p>
      </HubPageHead>
    )
  }

  const html = descriptionToHtml(agent.description)
  const statusNote = history.find((h) => h.to_status === agent.status)?.note ?? null
  const tabs: { key: Tab; label: string }[] = [
    { key: "overview", label: "개요" },
    { key: "skills", label: `스킬 · 도구 (${(agent.skills?.length ?? 0) + (agent.tools?.length ?? 0)})` },
    { key: "data", label: `데이터 · 연결 (${(agent.data_access?.length ?? 0) + (agent.lineage?.length ?? 0)})` },
    { key: "governance", label: "거버넌스" },
    { key: "quality", label: `평가 · 이력 (${evals.length})` },
    ...(card ? [{ key: "card" as Tab, label: "에이전트 카드" }] : []),
  ]
  const asked = search.get("tab") as Tab | null
  const tab: Tab = asked && tabs.some((t) => t.key === asked) ? asked : "overview"
  const setTab = (t: Tab) => router.replace(`${HUB_AGENTS_PATH}/${encodeURIComponent(agent.name)}${t === "overview" ? "" : `?tab=${t}`}`, { scroll: false })

  return (
    <HubPageHead trail={TRAIL} title={agent.display_name || agent.name}>
      <div className="-mt-2 mb-4 flex flex-wrap items-center gap-1.5">
        <span className={`rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.model}`}>AI Agent</span>
        <Tip label={H["상태"]}><span><StatusPill status={agent.status} /></span></Tip>
        {agent.framework && <Tip label={H["프레임워크"]}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.model}`}>{agent.framework}</span></Tip>}
        {agent.category && <Tip label={H["분류"]}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{agent.category}</span></Tip>}
        {agent.risk_tier && <Tip label="AI 위험 등급 — 거버넌스 탭에 근거"><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>위험 등급 {RISK_TIER_LABEL[agent.risk_tier] ?? agent.risk_tier}</span></Tip>}
        {agent.is_multi_agent && <Tip label={H["멀티 에이전트"]}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>멀티 에이전트</span></Tip>}
        {agent.display_name && <span className="ml-1 font-mono text-[13px] text-[#464c53]">{agent.name}</span>}
      </div>

      <LifecycleNotice status={agent.status} />
      {statusNote && agent.status !== "active" && <p className="-mt-3 mb-5 px-1 text-sm text-[#6b4500]">사유: {statusNote}</p>}
      <GovernanceNotice agent={agent} />

      {html && (
        <div className="mb-5 flex flex-col gap-3 rounded-xl bg-[#ecf2fe] px-6 py-5 md:flex-row md:gap-5">
          <span className="shrink-0 text-lg font-extrabold leading-tight text-[#063a74]">소개</span>
          <div className="min-w-0 text-[15px] leading-relaxed"><RichTextViewer html={html} /></div>
        </div>
      )}

      {/* 할 수 있는 일 — 데이터셋 · API · 모델 상세와 같은 줄 */}
      <div className="mb-8 flex flex-wrap items-center gap-2">
        <FavoriteButton kind="agent" targetKey={agent.name} />
        {canUseFeature("agents.edit") && (
          <Link href={`/console/ai-agents?agent=${encodeURIComponent(agent.name)}`} className="flex items-center gap-1.5 rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">
            <LayoutDashboard className="size-4" aria-hidden /> 관리 콘솔에서 열기
          </Link>
        )}
        <span className="ml-auto text-sm text-[#464c53]">
          버전 <b className="text-[#1e2124]">{agent.version || "–"}</b> · 누적 호출 <b className="text-[#1e2124]">{(metering?.total_invocations ?? agent.usage_count).toLocaleString()}</b>회
        </span>
      </div>

      <div role="tablist" aria-label="AI Agent 상세" className="mb-6 flex flex-wrap border-b border-[#cdd1d5]">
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
      {tab === "overview" && <OverviewTab agent={agent} metering={metering} />}
      {tab === "skills" && <SkillsTab agent={agent} />}
      {tab === "data" && <DataTab agent={agent} />}
      {tab === "governance" && <GovernanceTab agent={agent} />}
      {tab === "quality" && <QualityTab agent={agent} evals={evals} history={history} />}
      {tab === "card" && card && (
        <>
          <SectionTitle>A2A 에이전트 카드</SectionTitle>
          <JsonBlock value={card} label="에이전트 카드" />
        </>
      )}

      <BackToList />
    </HubPageHead>
  )
}

/** 책임자 · 정보 완성도 경고 — 관리 콘솔 상단 배너와 같은 기준 */
function GovernanceNotice({ agent }: { agent: AIAgentDetail }) {
  const ownerBad = agent.owner_state && agent.owner_state !== "ok"
  const missing = agent.missing_fields ?? []
  const identityBad = agent.identity_state && agent.identity_state !== "ok"
  if (!ownerBad && missing.length === 0 && !identityBad) return null
  return (
    <div className="mb-5 flex flex-col gap-1 rounded-lg border border-[#f3d9a4] bg-[#fff8e6] px-5 py-3 text-sm text-[#6b4500]">
      {ownerBad && (
        <p><b>책임자 확인 필요 — {OWNER_STATE_LABEL[agent.owner_state!] ?? agent.owner_state}</b>{OWNER_STATE_HINT[agent.owner_state!] ? ` · ${OWNER_STATE_HINT[agent.owner_state!]}` : ""}</p>
      )}
      {identityBad && <p><b>실행 신원 확인 필요</b> — {IDENTITY_STATE_LABEL[agent.identity_state!] ?? agent.identity_state}</p>}
      {missing.length > 0 && (
        <p>
          <b>정보 완성도 {agent.completeness ?? 0}%</b> — 빠진 항목: {missing.map((m) => COMPLETENESS_LABEL[m] ?? m).join(", ")}
        </p>
      )}
    </div>
  )
}

function OverviewTab({ agent, metering }: { agent: AIAgentDetail; metering: AIAgentMetering | null }) {
  const model = agent.base_model
  const m = metering
  const pct = (v: number | null | undefined) => (v == null ? null : `${(v * (v <= 1 ? 100 : 1)).toFixed(1)}%`)
  const ms = (v: number | null | undefined) => (v == null ? null : `${Math.round(v).toLocaleString()} ms`)
  return (
    <>
      <SectionTitle>기본 정보</SectionTitle>
      <InfoTable rows={[
        ["식별자", <span key="n" className="font-mono text-[13px]">{agent.name}</span>, H["식별자"]],
        ["표시 이름", agent.display_name, H["표시 이름"]],
        ["URN", <span key="u" className="font-mono text-[13px]">{agent.urn}</span>, H["URN"]],
        ["분류", agent.category, H["분류"]],
        ["소유 부서", agent.department, H["소유 부서"]],
        ["담당자", agent.owner_email ? <OwnerName key="o" email={agent.owner_email} /> : null, H["담당자"]],
        ["버전", agent.version, H["버전"]],
        ["상태", LIFECYCLE_LABEL[agent.status] ?? agent.status, H["상태"]],
        ["관리 방식", MANAGED_BY_LABEL[agent.managed_by] ?? agent.managed_by, H["관리 방식"]],
        ["정보 완성도", agent.completeness != null ? `${agent.completeness}%` : null, H["정보 완성도"]],
        ["최고 위험도", agent.max_risk ? (RISK_LABEL[agent.max_risk] ?? agent.max_risk) : null, H["최고 위험도"]],
        ["지원 언어", agent.supported_languages?.join(", "), H["지원 언어"]],
        ["태그", agent.tags?.length ? <Chips key="t" items={agent.tags} /> : null, H["태그"]],
        ["등록일", ymd(agent.created_at), H["등록일"]],
        ["수정일", ymd(agent.updated_at), H["수정일"]],
      ]} />

      <SectionTitle>모델 · 구조</SectionTitle>
      <InfoTable rows={[
        ["기반 모델", model, H["기반 모델"]],
        ["모델 제공사", agent.model_provider, H["모델 제공사"]],
        ["등록 모델", agent.base_model_ref == null ? null : agent.base_model_name
          ? <Link key="m" href={hubModelHref(agent.base_model_name)} className="font-bold text-[#063a74] hover:underline">{agent.base_model_name} ›</Link>
          : `#${agent.base_model_ref} (삭제된 모델)`, H["등록 모델"]],
        ["프레임워크", agent.framework, H["프레임워크"]],
        ["실행 정책", agent.execution_policy, help("작업 수행 추론 · 실행 전략(벤더 중립 분류)", EXEC_POLICY_HELP, "프레임워크별 실제 명칭은 다를 수 있음")],
        ["메모리", agent.memory_type, help("실행 중 대화 · 상태 보존 방식(벤더 중립 분류)", MEMORY_HELP)],
        ["멀티 에이전트", yesNo(agent.is_multi_agent), H["멀티 에이전트"]],
        ["최대 단계", agent.max_steps != null ? `${agent.max_steps.toLocaleString()}단계` : null, H["최대 단계"]],
      ]} />
      {(agent.sub_agents?.length ?? 0) > 0 && (
        <>
          <h3 className="mb-2 mt-6 text-base font-bold">하위 에이전트</h3>
          <JsonBlock value={agent.sub_agents} label="하위 에이전트" />
        </>
      )}

      <SectionTitle>호출 방법</SectionTitle>
      <InfoTable rows={[
        ["엔드포인트", agent.endpoint ? <span key="e" className="font-mono text-[13px]">{agent.endpoint}</span> : null, H["엔드포인트"]],
        ["프로토콜", agent.protocol, help("에이전트 호출에 쓰는 통신 프로토콜", PROTOCOL_HELP)],
        ["호출 방식", agent.invocation_method, help("에이전트를 호출하는 인터페이스 유형(벤더 중립 분류)", INVOCATION_HELP)],
        ["인증", agent.auth_method, help("이 에이전트를 부를 때 쓰는 인증 방식", AUTH_HELP)],
        ["스트리밍", yesNo(agent.streaming), H["스트리밍"]],
        ["입력 형식", agent.default_input_modes?.join(", "), H["입력 형식"]],
        ["출력 형식", agent.default_output_modes?.join(", "), H["출력 형식"]],
      ]} />

      <SectionTitle>이용 현황</SectionTitle>
      {(() => {
        const calls = m?.total_invocations ?? agent.usage_count
        const success = m && m.total_invocations > 0 ? m.success_rate * (m.success_rate <= 1 ? 100 : 1) : null
        const p95 = m?.latency_p95 ?? agent.latency_p95
        const rep = m?.reputation_score ?? agent.reputation_score
        return (
          <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Metric label="누적 호출" value={calls.toLocaleString()} unit="회" note={agent.last_invoked_at ? `최근 ${ymd(agent.last_invoked_at)}` : "호출 기록 없음"} />
            <Metric label="성공률" value={success == null ? "–" : success.toFixed(1)} unit={success == null ? undefined : "%"} bar={success} note={m && m.total_invocations > 0 ? `오류 ${m.error_count.toLocaleString()}회` : undefined} />
            <Metric label="응답 시간 p95" value={p95 == null ? "–" : Math.round(p95).toLocaleString()} unit={p95 == null ? undefined : "ms"} note={(m?.latency_p50 ?? agent.latency_p50) != null ? `중앙값 ${ms(m?.latency_p50 ?? agent.latency_p50)}` : undefined} />
            <Metric label="평판 점수" value={rep == null ? "–" : String(rep)} note="이용자 평가 · 호출 결과로 매긴 점수" />
          </div>
        )
      })()}
      <InfoTable rows={[
        ["평균 토큰", agent.avg_token_usage != null ? agent.avg_token_usage.toLocaleString() : null, H["평균 토큰"]],
        ["누적 토큰", m && (m.total_input_tokens || m.total_output_tokens) ? `${m.total_input_tokens.toLocaleString()} / ${m.total_output_tokens.toLocaleString()}` : null, H["누적 토큰"]],
        ["호출당 비용", agent.cost_per_call != null ? agent.cost_per_call.toLocaleString() : null, H["호출당 비용"]],
        ["오류율", pct(m && m.total_invocations > 0 ? m.error_rate : agent.error_rate), H["오류율"]],
      ]} />
      {m && m.by_consumer.length > 0 && (
        <>
          <h3 className="mb-2 mt-6 text-base font-bold">많이 부른 곳</h3>
          <ListTable head={["호출한 곳", "호출 수"]} empty="" rows={m.by_consumer.slice(0, 10).map((c) => [c.name, `${c.count.toLocaleString()}회`])} />
        </>
      )}

      {(agent.capabilities?.length || agent.use_cases?.length || agent.limitations?.length) ? (
        <div className="mt-10 grid gap-6 md:grid-cols-3">
          {agent.capabilities?.length ? <ListBox title="할 수 있는 일" items={agent.capabilities} /> : null}
          {agent.use_cases?.length ? <ListBox title="활용 예" items={agent.use_cases} /> : null}
          {agent.limitations?.length ? <ListBox title="한계 · 주의" items={agent.limitations} /> : null}
        </div>
      ) : null}
    </>
  )
}

function SkillsTab({ agent }: { agent: AIAgentDetail }) {
  const tools = agent.tools ?? []
  const skills = [...(agent.skills ?? [])].sort((a, b) => a.sort_order - b.sort_order)
  const mcps = agent.mcp_servers ?? []
  return (
    <>
      <SectionTitle count={skills.length}>스킬</SectionTitle>
      <ListTable
        head={["스킬", "설명", "예시 요청", "입출력"]}
        help={{ "스킬": "에이전트 카드에 실리는 기능 단위(A2A skill)", "입출력": "스킬이 받는 입력 / 돌려주는 출력 형식(MIME)" }}
        empty="등록된 스킬이 없습니다."
        rows={skills.map((s) => [
          <span key="n"><span className="block">{s.name}</span><span className="font-mono text-xs text-[#464c53]">{s.skill_key}</span>{s.tags?.length ? <Chips items={s.tags} /> : null}</span>,
          s.description || "—",
          s.examples?.length ? <BulletList key="e" items={s.examples} /> : "—",
          [s.input_modes?.join(", "), s.output_modes?.join(", ")].filter(Boolean).join(" → ") || "—",
        ])}
      />

      <SectionTitle count={tools.length}>사용하는 도구</SectionTitle>
      <ListTable
        head={["도구", "설명", "위험도", "사람 승인"]}
        help={{
          "위험도": help("도구를 잘못 썼을 때 영향의 크기", TOOL_RISK_HELP),
          "사람 승인": "이 도구를 쓰기 전에 사람이 승인해야 하는지",
        }}
        empty="등록된 도구가 없습니다."
        rows={tools.map((t) => [
          <span key="n">
            <span className="font-mono text-[13px]">{t.name}</span>
            {t.tool_schema && Object.keys(t.tool_schema).length > 0 && (
              <details className="mt-1">
                <summary className="cursor-pointer text-xs font-normal text-[#063a74]">입력 스키마 보기</summary>
                <div className="mt-2 min-w-[320px]"><JsonBlock value={t.tool_schema} label={`${t.name} 스키마`} /></div>
              </details>
            )}
          </span>,
          t.description || "—",
          t.risk ? <RiskPill key="r" risk={t.risk} /> : "—",
          t.requires_approval ? <Pill key="a" tone="warn">필요</Pill> : "—",
        ])}
      />

      <SectionTitle count={mcps.length}>연결된 MCP 서버</SectionTitle>
      <ListTable
        head={["MCP 서버", "주소 · 인증", "배포", "쓰는 도구"]}
        help={{
          "MCP 서버": "카탈로그에 등록된 MCP 서버는 눌러서 상세로. '미등록'은 주소만 직접 적은 서버입니다",
          "배포": "연결한 MCP 서버 배포의 환경 · 상태",
          "쓰는 도구": "허용한 도구 묶음 · 도구만 쓰도록 제한했을 때 실제로 쓸 수 있는 도구 수",
        }}
        empty="연결된 MCP 서버가 없습니다."
        rows={mcps.map((m) => [
          <span key="n">
            {m.registered && m.mcp_server_name
              ? <Link href={hubMcpHref(m.mcp_server_name)} className="font-bold text-[#063a74] hover:underline">{m.name} ›</Link>
              : <span>{m.name} <Tip label="카탈로그에 등록되지 않은 MCP 서버 — 주소만 직접 적었습니다"><span className="cursor-help text-xs text-[#464c53] underline decoration-dotted">(미등록)</span></Tip></span>}
            {m.description && <span className="mt-1 block text-xs text-[#464c53]">{m.description}</span>}
          </span>,
          <span key="u">{m.url && <span className="block break-all font-mono text-xs">{m.url}</span>}{m.auth_method && <span className="text-xs">인증: {m.auth_method}</span>}{!m.url && !m.auth_method && "—"}</span>,
          [m.deployment_environment, m.deployment_status ? (LIFECYCLE_LABEL[m.deployment_status] ?? m.deployment_status) : null].filter(Boolean).join(" · ") || "—",
          <span key="t">
            {m.effective_tool_count != null ? `${m.effective_tool_count.toLocaleString()}개` : "전체"}
            {m.allowed_groups?.length ? <span className="block text-xs text-[#464c53]">묶음: {m.allowed_groups.join(", ")}</span> : null}
            {m.allowed_tools?.length ? <span className="block text-xs text-[#464c53]">도구: {m.allowed_tools.join(", ")}</span> : null}
          </span>,
        ])}
      />

      {(agent.input_schema || agent.output_schema || agent.inference_params) && <SectionTitle>입출력 형식 · 추론 설정</SectionTitle>}
      <div className="grid gap-6 md:grid-cols-2">
        {agent.input_schema && <LabeledJson title="입력 스키마" tip="에이전트가 받는 입력의 구조(JSON Schema)" value={agent.input_schema} />}
        {agent.output_schema && <LabeledJson title="출력 스키마" tip="에이전트가 돌려주는 출력의 구조(JSON Schema)" value={agent.output_schema} />}
        {agent.inference_params && <LabeledJson title="추론 파라미터" tip="temperature · max_tokens 등 모델 호출 설정" value={agent.inference_params} />}
      </div>
    </>
  )
}

function DataTab({ agent }: { agent: AIAgentDetail }) {
  const data = agent.data_access ?? []
  const links = agent.lineage ?? []
  const linkHref = (type: string, ref: string, id: number | null) =>
    type === "agent" ? hubAgentHref(ref) : type === "model" ? hubModelHref(ref) : type === "dataset" && id ? hubDatasetHref(id) : null
  return (
    <>
      <SectionTitle count={data.length}>사용하는 데이터</SectionTitle>
      <ListTable
        head={["대상", "종류", "접근", "개인정보", "용도"]}
        help={{
          "종류": "데이터셋 하나 또는 데이터 소스 전체",
          "접근": "읽기 · 쓰기 · 읽기·쓰기",
          "개인정보": "데이터셋에 개인정보 컬럼이 있는지(데이터 소스 전체 접근은 판단하지 않음)",
        }}
        empty="등록된 데이터 접근이 없습니다."
        rows={data.map((d) => [
          <span key="n">
            {d.target_type === "dataset" && d.dataset_id
              ? <Link href={hubDatasetHref(d.dataset_id)} className="font-bold text-[#063a74] hover:underline">{d.target_name ?? d.target_urn} ›</Link>
              : <span>{d.target_name ?? d.target_urn ?? "—"}</span>}
            {d.target_urn && <span className="mt-0.5 block break-all font-mono text-xs text-[#464c53]">{d.target_urn}</span>}
          </span>,
          d.target_type === "dataset" ? `데이터셋${d.datasource_name ? ` (${d.datasource_name})` : ""}` : "데이터 소스 전체",
          ACCESS_LABEL[d.access] ?? d.access,
          d.contains_pii == null ? "—" : d.contains_pii ? <Pill key="p" tone="bad">포함</Pill> : "없음",
          d.description || "—",
        ])}
      />

      <SectionTitle count={links.length}>연결</SectionTitle>
      <ListTable
        head={["관계", "종류", "대상", "설명"]}
        help={{ "관계": "의존: 이 에이전트가 대상을 씀 · 호출됨: 대상이 이 에이전트를 부름 · 연관: 그 밖의 관련" }}
        empty="등록된 연결이 없습니다."
        rows={links.map((l) => {
          const href = linkHref(l.target_type, l.target_ref, l.target_id)
          return [
            AGENT_LINK_RELATION_LABEL[l.relation] ?? l.relation,
            AGENT_LINK_TARGET_LABEL[l.target_type] ?? l.target_type,
            href ? <Link key="t" href={href} className="font-bold text-[#063a74] hover:underline">{l.target_ref} ›</Link> : l.target_ref,
            l.description || "—",
          ]
        })}
      />

      {(agent.rag_config || agent.network_allowlist?.length) && <SectionTitle>검색 증강 · 네트워크</SectionTitle>}
      {agent.network_allowlist?.length ? (
        <InfoTable rows={[["허용 주소", <Chips key="n" items={agent.network_allowlist} />, "에이전트가 바깥으로 접속할 수 있는 주소 목록(그 밖은 막힘)"]]} />
      ) : null}
      {agent.rag_config && <div className="mt-4"><LabeledJson title="RAG 설정" tip="검색 증강 생성(RAG) — 참고 문서 저장소 · 검색 방식 · 개수 등" value={agent.rag_config} /></div>}
    </>
  )
}

function GovernanceTab({ agent }: { agent: AIAgentDetail }) {
  const rows: InfoRow[] = [
    ["개인정보 처리", agent.pii_handling, help("개인정보(PII) 처리 방식", PII_HELP)],
    ["데이터 위치", agent.data_residency, H["데이터 위치"]],
    ["예산 한도", agent.budget_limit != null ? `${agent.budget_limit.toLocaleString()}만원` : null, H["예산 한도"]],
    ["사람 승인", agent.hitl_required ? "필요" : "필요 없음", H["사람 승인"]],
    ["감사 로그", agent.audit_log_ref, H["감사 로그"]],
    ["DLP 정책", agent.dlp_policies?.length ? <Chips key="d" items={agent.dlp_policies} /> : null, H["DLP 정책"]],
  ]
  const risk: InfoRow[] = [
    ["위험 등급", agent.risk_tier ? (RISK_TIER_LABEL[agent.risk_tier] ?? agent.risk_tier) : null,
      help("에이전트 자체의 위험 분류(EU AI Act 4단계와 같은 이름). 도구에서 계산한 '최고 위험도'와 별개입니다.", RISK_TIER_HELP)],
    ["등급 근거", agent.risk_rationale, H["등급 근거"]],
    ["영향 평가일", agent.impact_assessed_at ? ymd(agent.impact_assessed_at) : null, H["영향 평가일"]],
    ["영향 평가 결과", agent.impact_assessment_result ? (IMPACT_RESULT_LABEL[agent.impact_assessment_result] ?? agent.impact_assessment_result) : null, H["영향 평가 결과"]],
    ["영향 평가 문서", agent.impact_assessment_ref, H["영향 평가 문서"]],
    ["준수 대상", agent.compliance?.length ? <Chips key="c" items={agent.compliance} /> : null, H["준수 대상"]],
    ["로그 보존 기간", agent.log_retention_days != null ? `${agent.log_retention_days}일` : null, H["로그 보존 기간"]],
    ["자율 수준", agent.autonomy_level ? (AUTONOMY_LABEL[agent.autonomy_level] ?? agent.autonomy_level) : null,
      help("에이전트가 결과를 얼마나 스스로 실행하는지(전체 운영 방식)", AUTONOMY_HELP, "'사람 승인'은 특정 행동에 사람 개입이 필요한지이고, 자율 수준은 에이전트 전체의 운영 방식입니다.")],
  ]
  const identity: InfoRow[] = [
    ["신원 유형", agent.identity_type ? (IDENTITY_TYPE_LABEL[agent.identity_type] ?? agent.identity_type) : null,
      help("에이전트가 다른 시스템을 부를 때 쓰는 신원. 개요의 '인증'(이 에이전트를 부르는 방법)과 다릅니다.", IDENTITY_HELP)],
    ["신원 식별자", agent.identity_principal ? (
      <span key="p"><span className="font-mono text-[13px]">{agent.identity_principal}</span>{agent.identity_state && <span className="ml-2 text-xs text-[#464c53]">({IDENTITY_STATE_LABEL[agent.identity_state] ?? agent.identity_state})</span>}</span>
    ) : null, H["신원 식별자"]],
    ["신원 제공자", agent.identity_provider, H["신원 제공자"]],
    ["부여 권한", agent.granted_scopes?.length ? <Chips key="s" items={agent.granted_scopes} /> : null, H["부여 권한"]],
    ["사용자 대신 실행", agent.identity_type ? yesNo(agent.on_behalf_of) : null, H["사용자 대신 실행"]],
  ]
  return (
    <>
      <SectionTitle>보안 · 정책</SectionTitle>
      <InfoTable rows={rows} empty="등록된 보안 · 정책 정보가 없습니다." />
      <SectionTitle>위험 등급 · 규제 준수</SectionTitle>
      <InfoTable rows={risk} empty="등록된 위험 등급 · 규제 준수 정보가 없습니다." />
      <SectionTitle>실행 신원 · 권한</SectionTitle>
      <InfoTable rows={identity} empty="등록된 실행 신원이 없습니다. 다른 시스템을 부를 때 쓰는 신원은 관리 콘솔에서 등록합니다." />
      {(agent.guardrails || agent.hitl_config) && <SectionTitle>가드레일 · 사람 승인 설정</SectionTitle>}
      <div className="grid gap-6 md:grid-cols-2">
        {agent.guardrails && <LabeledJson title="가드레일" tip="입출력 필터 · 금칙어 · 안전장치 등 가드레일 설정" value={agent.guardrails} />}
        {agent.hitl_config && <LabeledJson title="사람 승인(HITL) 설정" tip="사람 개입이 필요한 조건 · 승인 흐름" value={agent.hitl_config} />}
      </div>
    </>
  )
}

function QualityTab({ agent, evals, history }: { agent: AIAgentDetail; evals: AIAgentEval[]; history: AIAgentStatusHistory[] }) {
  const versions = agent.versions ?? []
  return (
    <>
      <SectionTitle count={evals.length}>평가 기록</SectionTitle>
      <ListTable
        head={["평가일", "버전", "종류", "지표", "값", "결과", "메모"]}
        help={{ "종류": "오프라인 평가 · 운영 중 평가 · 레드팀 등", "결과": "기준을 넘었는지(통과 · 미통과)" }}
        empty="등록된 평가가 없습니다."
        rows={evals.map((e) => [
          ymd(e.evaluated_at),
          e.version ?? "—",
          e.eval_type,
          <span key="k" className="font-mono text-[13px]">{e.metric_key}</span>,
          e.metric_value.toLocaleString(undefined, { maximumFractionDigits: 4 }),
          e.passed == null ? "—" : <Pill key="r" tone={e.passed ? "good" : "bad"}>{e.passed ? "통과" : "미통과"}</Pill>,
          [e.dataset_ref ? `데이터: ${e.dataset_ref}` : null, e.notes].filter(Boolean).join(" · ") || "—",
        ])}
      />

      <SectionTitle count={versions.length}>버전</SectionTitle>
      <ListTable
        head={["버전", "상태", "변경 내용", "등록"]}
        empty="등록된 버전이 없습니다."
        rows={versions.map((v) => [
          <span key="v">
            <b>{v.version}</b>
            {v.system_prompt && (
              <details className="mt-1">
                <summary className="cursor-pointer text-xs font-normal text-[#063a74]">시스템 프롬프트</summary>
                <p className="mt-2 max-w-[520px] whitespace-pre-wrap rounded bg-[#f4f5f6] px-3 py-2 text-xs font-normal">{v.system_prompt}</p>
              </details>
            )}
          </span>,
          <StatusPill key="s" status={v.status} />,
          v.changelog || "—",
          `${ymd(v.created_at)}${v.created_by ? ` · ${v.created_by}` : ""}`,
        ])}
      />

      <SectionTitle count={history.length}>상태 변경 이력</SectionTitle>
      <ListTable
        head={["일시", "변경", "사유", "변경한 사람"]}
        empty="상태 변경 이력이 없습니다."
        rows={history.map((h) => [
          ymd(h.changed_at),
          <span key="c" className="flex flex-wrap items-center gap-1.5">{h.from_status && <><StatusPill status={h.from_status} /> →</>}<StatusPill status={h.to_status} /></span>,
          h.note || "—",
          h.changed_by || "—",
        ])}
      />
    </>
  )
}

function LabeledJson({ title, tip, value }: { title: string; tip: string; value: unknown }) {
  return (
    <div className="min-w-0">
      <Tip label={tip}><h3 className="mb-2 inline-block cursor-help text-base font-bold underline decoration-dotted underline-offset-2">{title}</h3></Tip>
      <JsonBlock value={value} label={title} />
    </div>
  )
}

function Chips({ items }: { items: string[] }) {
  return (
    <span className="mt-1 flex flex-wrap gap-1">
      {items.map((t) => <span key={t} className={`rounded-full px-2.5 py-0.5 text-xs font-normal ${BADGE_CLASS.plain}`}>{t}</span>)}
    </span>
  )
}

function ListBox({ title, items }: { title: string; items: string[] }): ReactNode {
  return (
    <div className="rounded-xl border border-[#cdd1d5] px-5 py-4">
      <p className="mb-2 font-bold">{title}</p>
      <BulletList items={items} />
    </div>
  )
}

function BackToList() {
  return (
    <div className="mt-10 flex justify-center">
      <Link href={`${HUB_AI_PATH}?tab=agent`} className="rounded-md border border-[#cdd1d5] px-6 py-3 text-[15px] font-bold">목록으로</Link>
    </div>
  )
}
