"use client"

import Link from "next/link"
import { useParams, useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useMemo, useState } from "react"
import { AlertTriangle, Download, ExternalLink, LayoutDashboard } from "lucide-react"

import { CodeViewer } from "@/components/code-viewer"
import { RichTextViewer } from "@/components/comments/rich-text-viewer"
import { InfoTip, Tip } from "@/components/tip"
import { useAuth } from "@/features/auth"
import {
  fetchApiAlerts,
  fetchApiDetail,
  fetchApiIncomingLineage,
  fetchApiLineage,
  fetchApiStatusHistory,
  type ApiAlert,
  type ApiDetail,
  type ApiEndpoint,
  type ApiIncomingLineage,
  type ApiLineage,
  type ApiStatusHistory,
} from "@/features/apis/api"
import { OwnerValue } from "@/features/apis/components/api-owner"
import { ApisLineageGraph } from "@/features/apis/components/apis-lineage-graph"
import { MethodBadge, detectContractKind, fmtDateTime } from "@/features/apis/components/apis-detail-shared"
import { API_FIELD_HELP } from "@/features/apis/components/overview-tab"
import { API_STATUS_LABEL, CERT_LABEL, SPEC_FORMAT_LABEL, TIER_LABEL, protocolLabel } from "@/features/apis/components/apis-constants"
import { EndpointTryIt, GraphQLTryIt, SoapTryIt } from "@/features/apis/components/endpoint-try-it"
import { callServerOptions } from "@/features/apis/components/endpoints-tab"
import { descriptionToHtml } from "@/features/datasets/description"
import { parseSpecRoot, requestBodyDoc, requestParams, responseDoc, securityText, type DocField } from "@/features/hub/api-doc"
import { BADGE_CLASS, hubAgentHref, hubApiHref, hubDatasetHref, hubModelHref } from "@/features/hub/format"
import { HubApiAuth, HubApiHistory, HubApiLint } from "@/features/hub/api-views"
import { HubH2, HubNote, Metric, Pill, type Tone } from "@/features/hub/dataset-views"
import { FavoriteButton } from "@/features/hub/favorite-button"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HUB_APIS_PATH } from "@/features/hub/menu"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"

/** API 상태 톤 — 게시 초록 · 사용 중단 주황 · 초안 · 폐기 회색(TODO-UI-020) */
const STATUS_TONE: Record<string, Tone> = { published: "good", deprecated: "warn" }
function StatusPill({ status }: { status: string }) {
  return <Pill tone={STATUS_TONE[status] ?? "none"}>{API_STATUS_LABEL[status] ?? status}</Pill>
}

const TRY_PROTOCOLS = ["REST", "GraphQL", "SOAP"]

/** 탭(TODO-UI-011) — 스펙 품질은 스펙 문서 탭으로 합쳤다. TODO-UI-020: API 정보 표를 '개요' 탭으로(AI Agent · MCP · OCI 상세와 같음). */
type View = "overview" | "endpoints" | "auth" | "lineage" | "history" | "spec"
/** 예전 탭 주소 → 합친 탭 */
const VIEW_ALIAS: Record<string, View> = { lint: "spec" }
const VIEW_HELP: Record<View, string> = {
  overview: "API 정보 — 제공 부서 · 담당자 · 버전 · 상태 · 인증 · 등급 · 서비스 URL",
  endpoints: "기능(엔드포인트)마다 요청 변수 · 요청 본문 · 출력 결과 · 응답 코드와 호출해 보기",
  auth: "이 API 를 부를 때 필요한 인증 방식과 설정(OAuth 범위 · 토큰 주소 · 헤더 이름 등)",
  lineage: "이 API 가 제공 · 사용 · 의존하는 데이터셋 · 모델 · 에이전트 · 시스템과, 이 API 를 가리키는 다른 API",
  history: "상태 변경 이력(사유 포함)과 스펙 버전 · 버전 사이 변경(Breaking 변경) 비교",
  spec: "스펙 품질 점수 · 지적 사항과 등록된 스펙 원문(OpenAPI · GraphQL SDL · WSDL 등)",
}

/** 정보 표 항목 설명 — 관리 콘솔 항목 설명(API_FIELD_HELP)을 포털 이름에 맞춰 쓴다. */
const INFO_HELP: Record<string, string> = {
  "API 식별자": API_FIELD_HELP["이름"]!,
  "표시 이름": API_FIELD_HELP["표시명"]!,
  "URN": "API 의 고유 식별자(Uniform Resource Name)",
  "분류": API_FIELD_HELP["카테고리"]!,
  "제공 부서": "API 를 운영 · 소유하는 부서/팀",
  "담당자": "API 책임자. 이름에 마우스를 올리면 소속 · 부서 · 이메일이 보입니다",
  "API 유형": API_FIELD_HELP["프로토콜"]!,
  "스펙 형식": API_FIELD_HELP["스펙 포맷"]!,
  "버전": API_FIELD_HELP["버전"]!,
  "상태": API_FIELD_HELP["상태"]!,
  "인증 방식": "호출할 때 필요한 인증 — 자세한 설정은 '인증' 탭",
  "인증 등급": API_FIELD_HELP["인증 상태"]!,
  "서비스 등급": API_FIELD_HELP["등급"]!,
  "기능 수": API_FIELD_HELP["엔드포인트 수"]!,
  "태그": API_FIELD_HELP["태그"]!,
  "등록일": API_FIELD_HELP["등록일"]!,
  "수정일": API_FIELD_HELP["수정일"]!,
}

/** 메서드 뜻(관리 콘솔 범례와 같은 내용) */
const METHOD_HELP: [string, string][] = [
  ["GET", "리소스 조회(읽기, 부수효과 없음)"],
  ["POST", "리소스 생성 · 작업 실행"],
  ["PUT", "리소스 전체 교체(멱등)"],
  ["PATCH", "리소스 부분 수정"],
  ["DELETE", "리소스 삭제"],
  ["HEAD · OPTIONS", "헤더 조회 · 사전 요청(CORS 등)"],
]
const RELATION_LABEL: Record<string, string> = { provides: "제공", consumes: "사용(소비)", depends_on: "의존" }
const RELATION_HELP: Record<string, string> = {
  provides: "이 API 가 데이터 · 기능을 제공하는 소비처",
  consumes: "이 API 가 내부에서 사용 · 소비하는 대상",
  depends_on: "이 API 가 런타임에 의존하는 대상",
}
const TARGET_LABEL: Record<string, string> = { api: "API", dataset: "데이터셋", model: "모델", agent: "AI 에이전트", system: "시스템" }

/** 기능을 태그로 묶는다 — 태그가 없으면 이름 없는 묶음 하나. */
function endpointGroups(api: ApiDetail): [string | null, ApiEndpoint[]][] {
  const hasTags = api.endpoints.some((e) => e.tags?.length)
  if (!hasTags) return [[null, api.endpoints]]
  const groups = new Map<string, ApiEndpoint[]>()
  for (const e of api.endpoints) {
    const tag = e.tags?.[0] || "기타"
    groups.set(tag, [...(groups.get(tag) ?? []), e])
  }
  return [...groups.entries()]
}
const LOCATION_LABEL: Record<string, string> = { path: "경로", query: "쿼리", header: "헤더", cookie: "쿠키" }

/**
 * 오픈 API 상세 — 공공데이터포털 "오픈API 상세"를 본뜬 읽기 화면(TODO-UI-003, 목업 03-api-*.png). 편집은 관리 콘솔.
 * 데이터셋 상세와 같은 포털 문법으로 맞췄다(TODO-UI-011): 머리 할 일 줄, 탭마다 안내 상자, 변경 이력 · 스펙 품질 · 인증은 포털 화면.
 */
export default function HubApiDetailPage() {
  return (
    <Suspense>
      <HubApiDetailInner />
    </Suspense>
  )
}

function HubApiDetailInner() {
  const params = useParams<{ name: string }>()
  const name = decodeURIComponent(params?.name ?? "")
  const router = useRouter()
  const search = useSearchParams()
  const { isMenuAllowed, canUseFeature, loaded } = usePermissions()
  const allowed = isMenuAllowed("apis")
  const { user } = useAuth()

  const [api, setApi] = useState<ApiDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [history, setHistory] = useState<ApiStatusHistory[]>([])
  const [alerts, setAlerts] = useState<ApiAlert[]>([])
  const [lineage, setLineage] = useState<ApiLineage[]>([])
  const [incoming, setIncoming] = useState<ApiIncomingLineage[]>([])

  useEffect(() => {
    if (!loaded || !allowed || !name) return
    let alive = true
    setApi(null)
    setError(null)
    fetchApiDetail(name).then((d) => alive && setApi(d)).catch((e) => alive && setError(errorMessage(e) ?? "API 정보를 불러오지 못했습니다."))
    // 부수 정보 — 실패해도 상세는 그대로 보인다
    fetchApiStatusHistory(name).then((h) => alive && setHistory(h)).catch(() => alive && setHistory([]))
    fetchApiAlerts(name, "OPEN").then((a) => alive && setAlerts(a)).catch(() => alive && setAlerts([]))
    fetchApiLineage(name).then((l) => alive && setLineage(l)).catch(() => alive && setLineage([]))
    fetchApiIncomingLineage(name).then((l) => alive && setIncoming(l)).catch(() => alive && setIncoming([]))
    return () => { alive = false }
  }, [loaded, allowed, name])

  const trail = ["데이터 찾기", "API 목록", "오픈 API 상세"]

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={trail} title="오픈 API 상세">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">API 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }
  if (error) {
    return (
      <HubPageHead trail={trail} title="오픈 API 상세">
        <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-6 py-5 text-[15px] text-[#8f1d1d]">{error}</p>
        <BackToList />
      </HubPageHead>
    )
  }
  if (!api) {
    return (
      <HubPageHead trail={trail} title="오픈 API 상세">
        <p className="py-16 text-center text-sm text-[#464c53]">불러오는 중…</p>
      </HubPageHead>
    )
  }

  const html = descriptionToHtml(api.description)
  // 선택한 기능은 주소(?ep=)에 남겨 링크로 나눌 수 있게 한다
  const epId = Number(search.get("ep"))
  const selected = api.endpoints.find((e) => e.id === epId) ?? api.endpoints[0] ?? null
  const views: { key: View; label: string }[] = [
    { key: "overview", label: "개요" },
    { key: "endpoints", label: `상세 기능 (${api.endpoints.length})` },
    { key: "auth", label: "인증" },
    { key: "lineage", label: `연관 관계 (${lineage.length + incoming.length})` },
    { key: "history", label: "변경 이력" },
    ...(api.specs.length > 0 || api.raw_spec || api.contract_text ? [{ key: "spec" as View, label: "스펙 문서" }] : []),
  ]
  const rawView = search.get("tab")
  const askedView = (rawView && (VIEW_ALIAS[rawView] ?? rawView)) as View | null
  // 탭 없이 기능(?ep=)만 있는 예전 링크는 상세 기능 탭으로
  const view: View = askedView && views.some((v) => v.key === askedView) ? askedView : search.get("ep") ? "endpoints" : "overview"
  const go = (nextView: View, ep?: number) => {
    const sp = new URLSearchParams()
    if (nextView !== "overview") sp.set("tab", nextView)
    if (ep) sp.set("ep", String(ep))
    const qs = sp.toString()
    router.replace(`${HUB_APIS_PATH}/${encodeURIComponent(api.name)}${qs ? `?${qs}` : ""}`, { scroll: false })
  }
  const selectEndpoint = (id: number) => go("endpoints", id)
  const selectView = (v: View) => go(v, v === "endpoints" ? selected?.id : undefined)

  return (
    <HubPageHead trail={trail} title={api.display_name || api.name}>
      <div className="-mt-2 mb-4 flex flex-wrap items-center gap-1.5">
        <span className={`rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.api}`}>{protocolLabel(api.protocol) ?? "API"}</span>
        <StatusPill status={api.status} />
        {api.spec_format && <span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.api}`}>{SPEC_FORMAT_LABEL[api.spec_format] ?? api.spec_format}</span>}
        {api.category && <span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{api.category}</span>}
        {api.display_name && <span className="ml-1 font-mono text-[13px] text-[#464c53]">{api.name}</span>}
      </div>

      <StatusNotice status={api.status} note={history.find((h) => h.to_status === api.status)?.note ?? null} />
      {alerts.length > 0 && (
        <div className="mb-5 flex flex-col gap-2 rounded-lg border border-[#f5c2c2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">
          {alerts.map((a) => (
            <p key={a.id} className="flex flex-wrap items-center gap-2">
              <AlertTriangle className="size-4 shrink-0" aria-hidden />
              <InfoTip tip="새 스펙 버전에서 기존 호출이 깨질 수 있는 변경(필수 변수 추가 · 기능 제거 · 타입 변경 등)이 발견되었습니다. 변경 이력 탭에서 버전을 비교해 보세요.">
                <b>Breaking 변경 감지</b>
              </InfoTip>
              <span>{a.summary}</span>
              <span className="text-[13px] text-[#464c53]">{fmtDateTime(a.created_at)}</span>
              <button type="button" onClick={() => selectView("history")} className="cursor-pointer font-bold underline">자세히</button>
            </p>
          ))}
        </div>
      )}

      {html && (
        <div className="mb-5 flex flex-col gap-3 rounded-xl bg-[#ecf2fe] px-6 py-5 md:flex-row md:gap-5">
          <span className="shrink-0 text-lg font-extrabold leading-tight text-[#063a74]">소개</span>
          <div className="min-w-0 text-[15px] leading-relaxed"><RichTextViewer html={html} /></div>
        </div>
      )}

      {/* 할 수 있는 일 — 데이터셋 상세와 같은 줄(TODO-UI-011) */}
      <div className="mb-8 flex flex-wrap items-center gap-2">
        <FavoriteButton kind="api" targetKey={api.name} />
        {(api.permissions.can_edit || user?.is_admin || user?.is_superuser) && (
          <Link href={`/console/apis?api=${encodeURIComponent(api.name)}`} className="flex items-center gap-1.5 rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">
            <LayoutDashboard className="size-4" aria-hidden /> 관리 콘솔에서 열기
          </Link>
        )}
        {api.endpoints.length > 0 && (
          <span className="ml-auto text-sm text-[#464c53]">기능 <b className="text-[#1e2124]">{api.endpoints.length.toLocaleString()}</b>개 · 버전 <b className="text-[#1e2124]">{api.version || "–"}</b></span>
        )}
      </div>

      <div role="tablist" aria-label="API 상세" className="mb-6 flex flex-wrap border-b border-[#cdd1d5]">
        {views.map((v) => (
          <Tip key={v.key} label={VIEW_HELP[v.key]}>
            <button
              type="button"
              role="tab"
              aria-selected={view === v.key}
              onClick={() => selectView(v.key)}
              className={`min-h-12 cursor-pointer px-4 text-[15px] font-bold ${view === v.key ? "text-[#063a74] shadow-[inset_0_-3px_0_#063a74]" : "text-[#464c53]"}`}
            >
              {v.label}
            </button>
          </Tip>
        ))}
      </div>

      {view === "overview" && (
        <>
          <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Metric label="기능" value={api.endpoints.length.toLocaleString()} unit="개" note={(() => { const g = endpointGroups(api).filter(([t]) => t).length; return g ? `묶음 ${g}개` : "상세 기능 탭에서 하나씩" })()} />
            <Metric label="버전" value={api.version || "–"} note={api.specs.length ? `스펙 버전 ${api.specs.length}개` : "등록된 스펙 버전 없음"} />
            <Metric label="연관 관계" value={(lineage.length + incoming.length).toLocaleString()} unit="건" note={`나가는 ${lineage.length} · 들어오는 ${incoming.length}`} />
            <Metric label="서비스 등급" value={api.tier ? (TIER_LABEL[api.tier] ?? api.tier) : "–"} note={api.certification && api.certification !== "NONE" ? `인증 등급 ${CERT_LABEL[api.certification] ?? api.certification}` : "인증 등급 없음"} />
          </div>
          <InfoSection api={api} />
        </>
      )}
      {view === "endpoints" && <HubNote>API 가 제공하는 <b>기능</b>(엔드포인트)입니다. 기능을 고르면 요청 변수 · 요청 본문 · 출력 결과 · 응답 코드를 보고, 권한이 있으면 직접 호출해 볼 수 있습니다.</HubNote>}
      {view === "endpoints" && (api.endpoints.length === 0 ? (
        <p className="rounded-xl border border-dashed border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">등록된 기능(엔드포인트)이 없습니다.</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3 rounded-xl bg-[#f4f5f6] px-5 py-4">
            <label htmlFor="hub-api-ep" className="text-sm font-bold">API 서비스</label>
            <select
              id="hub-api-ep"
              value={selected?.id ?? ""}
              onChange={(e) => selectEndpoint(Number(e.target.value))}
              className="h-10 min-w-0 flex-1 rounded-md border border-[#cdd1d5] bg-white px-3 font-mono text-sm md:max-w-[640px]"
            >
              {endpointGroups(api).map(([tag, eps]) => {
                const opts = eps.map((e) => (
                  <option key={e.id} value={e.id}>{e.method.toUpperCase()} {e.path}{e.summary ? ` — ${e.summary}` : ""}</option>
                ))
                return tag ? <optgroup key={tag} label={`${tag} (${eps.length})`}>{opts}</optgroup> : opts
              })}
            </select>
            <span className="text-[13px] text-[#464c53]">기능 {api.endpoints.length.toLocaleString()}개</span>
            <MethodLegend protocol={api.protocol} />
          </div>
          {selected && <TagNote api={api} endpoint={selected} />}
          {selected && <EndpointDoc key={selected.id} api={api} endpoint={selected} canTry={canUseFeature("apis.try-it")} />}
        </>
      ))}
      {view === "auth" && (
        <>
          <HubNote>이 API 를 부를 때 필요한 인증입니다. 스펙에 적힌 방식과 설정(키 이름 · 위치, 토큰 주소 · 범위 등)을 보여 줍니다.</HubNote>
          <HubApiAuth schemes={api.security_schemes ?? []} department={api.department ?? null} />
        </>
      )}
      {view === "lineage" && (
        <>
          <HubNote>
            이 API 가 데이터를 <b>제공</b>하는 곳, 안에서 <b>사용</b>하는 데이터 · 모델, 런타임에 <b>의존</b>하는 시스템과 이 API 를 부르는 다른 API 입니다.
            API 를 바꾸거나 멈출 때 영향을 받는 곳을 찾는 데 씁니다.
          </HubNote>
          <LineageView api={api} lineage={lineage} incoming={incoming} />
        </>
      )}
      {view === "history" && (
        <>
          <HubNote>API 상태(초안 · 게시 · 사용 중단 · 폐기) 변경과 스펙 버전 등록 이력입니다. 스펙 버전이 둘 이상이면 두 버전 사이에 바뀐 기능과 Breaking 변경을 비교할 수 있습니다.</HubNote>
          <HubApiHistory apiName={api.name} history={history} specs={api.specs} />
        </>
      )}
      {view === "spec" && (
        <>
          <HubNote>등록된 스펙 문서와 품질 검사 결과입니다. 스펙 원문으로 클라이언트 코드(SDK)를 만들거나 다른 도구에 불러올 수 있습니다.</HubNote>
          {api.specs.length > 0 && <HubApiLint apiName={api.name} specs={api.specs} />}
          {(api.raw_spec || api.contract_text) && (
            <section>
              <HubH2>스펙 원문</HubH2>
              <SpecView api={api} />
            </section>
          )}
        </>
      )}

      <BackToList />
    </HubPageHead>
  )
}

function StatusNotice({ status, note }: { status: string; note: string | null }) {
  if (status === "published") return null
  const text = status === "deprecated"
    ? "사용 중단 예정인 API입니다. 새로 연동한다면 담당자에게 대체 API를 문의하세요."
    : status === "retired"
      ? "폐기된 API입니다. 더 이상 호출할 수 없습니다."
      : "아직 게시되지 않은(초안) API입니다. 내용이 바뀔 수 있습니다."
  return (
    <p className="mb-5 rounded-lg border border-[#f3d9a4] bg-[#fff8e6] px-5 py-3 text-sm text-[#6b4500]">
      <b>{API_STATUS_LABEL[status] ?? status}</b> — {text}
      {note && <span className="mt-1 block">사유: {note}</span>}
    </p>
  )
}

function InfoSection({ api }: { api: ApiDetail }) {
  const servers = callServerOptions(api)
  const rows: [string, React.ReactNode][] = [
    ["API 식별자", api.name],
    ["표시 이름", api.display_name],
    ["URN", <span key="u" className="font-mono text-[13px]">{api.urn}</span>],
    ["분류", api.category],
    ["제공 부서", api.department || api.owner?.department],
    ["담당자", api.owner_email ? <OwnerValue key="o" email={api.owner_email} owner={api.owner} /> : null],
    ["API 유형", protocolLabel(api.protocol)],
    ["스펙 형식", api.spec_format ? (SPEC_FORMAT_LABEL[api.spec_format] ?? api.spec_format) : null],
    ["버전", api.version],
    ["상태", <StatusPill key="s" status={api.status} />],
    ["인증 방식", securityText(api.security_schemes) || "없음"],
    ["인증 등급", api.certification && api.certification !== "NONE" ? (CERT_LABEL[api.certification] ?? api.certification) : null],
    ["서비스 등급", api.tier ? (TIER_LABEL[api.tier] ?? api.tier) : null],
    ["기능 수", `${api.endpoints.length.toLocaleString()}개`],
    ["태그", api.tags?.length ? (
      <span key="t" className="flex flex-wrap gap-1">{api.tags.map((t) => <span key={t} className={`rounded-full px-2.5 py-0.5 text-[13px] ${BADGE_CLASS.plain}`}>#{t}</span>)}</span>
    ) : null],
    ["등록일", fmtDateTime(api.created_at)],
    ["수정일", fmtDateTime(api.updated_at)],
  ]
  const shown = rows.filter(([, v]) => v !== null && v !== undefined && v !== "")
  return (
    <>
      <SectionTitle>오픈 API 정보</SectionTitle>
      <dl className="grid grid-cols-1 border-t-2 border-[#1e2124] md:grid-cols-2">
        {shown.map(([k, v]) => (
          <div key={k} className="grid grid-cols-[140px_1fr] border-b border-[#e6e8ea] text-sm">
            <dt className="bg-[#f4f5f6] px-4 py-3 font-bold">{INFO_HELP[k] ? <InfoTip tip={INFO_HELP[k]} side="right">{k}</InfoTip> : k}</dt>
            <dd className="break-all px-4 py-3">{v}</dd>
          </div>
        ))}
        {servers.length > 0 && (
          <div className="grid grid-cols-[140px_1fr] border-b border-[#e6e8ea] text-sm md:col-span-2">
            <dt className="bg-[#f4f5f6] px-4 py-3 font-bold"><InfoTip tip="이 API 를 부르는 서버 주소(스펙의 servers · host)" side="right">서비스 URL</InfoTip></dt>
            <dd className="flex flex-col gap-1 break-all px-4 py-3 font-mono text-[13px]">{servers.map((s) => <span key={s}>{s}</span>)}</dd>
          </div>
        )}
        {api.contract_url && (
          <div className="grid grid-cols-[140px_1fr] border-b border-[#e6e8ea] text-sm md:col-span-2">
            <dt className="bg-[#f4f5f6] px-4 py-3 font-bold">스펙 문서</dt>
            <dd className="break-all px-4 py-3">
              {/^https?:\/\//i.test(api.contract_url) ? (
                <a href={api.contract_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[#063a74] hover:underline">
                  {api.contract_url} <ExternalLink className="size-3.5" aria-hidden />
                </a>
              ) : api.contract_url}
            </dd>
          </div>
        )}
      </dl>
    </>
  )
}

function EndpointDoc({ api, endpoint, canTry }: { api: ApiDetail; endpoint: ApiEndpoint; canTry: boolean }) {
  const root = useMemo(() => parseSpecRoot(api.raw_spec), [api.raw_spec])
  const params = useMemo(() => requestParams(endpoint, root), [endpoint, root])
  const body = useMemo(() => requestBodyDoc(endpoint, root), [endpoint, root])
  const response = useMemo(() => responseDoc(endpoint, root), [endpoint, root])
  const servers = callServerOptions(api)
  const protocol = api.protocol || "REST"
  const showTry = canTry && TRY_PROTOCOLS.includes(protocol) && servers.length > 0 && api.status !== "retired"

  return (
    <div className="mt-6">
      <h3 className="mb-4 flex flex-wrap items-center gap-2 text-lg font-extrabold">
        <MethodBadge method={endpoint.method} />
        {endpoint.summary || endpoint.path}
      </h3>

      <SubTitle>API 기본 정보</SubTitle>
      <dl className="border-t-2 border-[#1e2124] text-sm">
        <DocRow label="요청 주소"><span className="font-mono text-[13px]">{endpoint.method.toUpperCase()} {endpoint.path}</span></DocRow>
        {servers[0] && <DocRow label="서비스 URL"><span className="font-mono text-[13px]">{servers[0]}</span></DocRow>}
        {endpoint.description && endpoint.description !== endpoint.summary && (
          <DocRow label="설명"><span className="whitespace-pre-line">{endpoint.description}</span></DocRow>
        )}
      </dl>

      <SubTitle>요청 변수 (Request Parameter)</SubTitle>
      <FieldTable fields={params} withLocation empty="요청 변수가 없습니다." />

      {body && (
        <>
          <SubTitle>요청 본문 (Request Body){body.mime && <span className="ml-2 font-mono text-[13px] font-normal text-[#464c53]">{body.mime}</span>}</SubTitle>
          <FieldTable fields={body.fields} empty="" />
          {body.truncated && <Truncated />}
        </>
      )}

      <SubTitle>
        출력 결과 (Response Element)
        {response?.status && <span className="ml-2 text-[13px] font-normal text-[#464c53]">응답 {response.status}{response.description ? ` · ${response.description}` : ""}</span>}
      </SubTitle>
      <FieldTable fields={response?.fields ?? []} empty={response ? "응답 항목이 정의되지 않았습니다." : "응답 정의가 없습니다."} />
      {response?.truncated && <Truncated />}

      <ResponseCodes responses={endpoint.responses} />
      {endpoint.operation_id && (
        <p className="mt-3 text-[13px] text-[#464c53]">
          <InfoTip tip="스펙에서 이 기능을 가리키는 고유 이름(operationId) — SDK 생성 · 코드에서 함수 이름으로 쓰입니다">operationId</InfoTip>{" "}
          <span className="font-mono">{endpoint.operation_id}</span>
        </p>
      )}

      {showTry && <TryItBox api={api} endpoint={endpoint} servers={servers} protocol={protocol} />}
    </div>
  )
}

function TryItBox({ api, endpoint, servers, protocol }: { api: ApiDetail; endpoint: ApiEndpoint; servers: string[]; protocol: string }) {
  const [open, setOpen] = useState(false)
  const [server, setServer] = useState(servers[0]!)
  return (
    <section className="mt-8 overflow-hidden rounded-xl border border-[#cdd1d5]">
      <div className="flex items-center justify-between gap-3 bg-[#f4f5f6] px-5 py-4">
        <h4 className="text-base font-bold">Try-it (호출해 보기)</h4>
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="cursor-pointer rounded-md border border-[#cdd1d5] bg-white px-4 py-2 text-sm font-bold"
        >
          {open ? "접기" : "펼치기"}
        </button>
      </div>
      {open && (
        <div className="flex flex-col gap-4 px-5 py-5">
          <p className="text-[13px] text-[#464c53]">
            호출은 카탈로그 서버를 거쳐 실행되고 내 호출 이력에 남습니다. 인증 키가 필요한 API는 헤더에 직접 넣어 주세요.
          </p>
          {servers.length > 1 && (
            <label className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-bold">서버</span>
              <select value={server} onChange={(e) => setServer(e.target.value)} className="h-9 rounded-md border border-[#cdd1d5] bg-white px-2 font-mono text-[13px]">
                {servers.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
          )}
          {protocol === "GraphQL" ? <GraphQLTryIt api={api} endpoint={endpoint} server={server} credId="none" />
            : protocol === "SOAP" ? <SoapTryIt api={api} endpoint={endpoint} server={server} credId="none" />
            : <EndpointTryIt api={api} endpoint={endpoint} server={server} credId="none" />}
        </div>
      )}
    </section>
  )
}

function FieldTable({ fields, withLocation, empty }: { fields: DocField[]; withLocation?: boolean; empty: string }) {
  if (fields.length === 0) {
    return empty ? <p className="border-y border-[#e6e8ea] px-4 py-4 text-sm text-[#464c53]">{empty}</p> : null
  }
  return (
    <div className="overflow-x-auto border-t-2 border-[#1e2124]">
      <table className="w-full min-w-[720px] text-sm">
        <thead className="bg-[#f4f5f6] text-left">
          <tr>
            <th className="px-4 py-3 font-bold">항목명</th>
            {withLocation && <th className="w-20 px-4 py-3 font-bold">위치</th>}
            <th className="w-36 px-4 py-3 font-bold">타입</th>
            <th className="w-20 px-4 py-3 font-bold">구분</th>
            <th className="w-44 px-4 py-3 font-bold">샘플 데이터</th>
            <th className="px-4 py-3 font-bold">항목 설명</th>
          </tr>
        </thead>
        <tbody>
          {fields.map((f, i) => (
            <tr key={`${f.location ?? ""}:${f.name}:${i}`} className="border-b border-[#e6e8ea] align-top">
              <td className="break-all px-4 py-3 font-mono text-[13px]">{f.name}</td>
              {withLocation && <td className="px-4 py-3">{LOCATION_LABEL[f.location ?? ""] ?? f.location}</td>}
              <td className="break-all px-4 py-3 font-mono text-[13px]">{f.type}</td>
              <td className="px-4 py-3">{f.required ? <b className="text-[#8f1d1d]">필수</b> : "옵션"}</td>
              <td className="break-all px-4 py-3 font-mono text-[13px]">{f.example}</td>
              <td className="px-4 py-3">{f.description}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Truncated() {
  return <p className="mt-2 text-[13px] text-[#464c53]">항목이 많아 앞부분만 보입니다. 전체 스키마는 스펙 문서를 확인하세요.</p>
}

function DocRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[140px_1fr] border-b border-[#e6e8ea]">
      <dt className="bg-[#f4f5f6] px-4 py-3 font-bold">{label}</dt>
      <dd className="break-all px-4 py-3">{children}</dd>
    </div>
  )
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return <h2 className="mb-4 mt-10 text-2xl font-extrabold">{children}</h2>
}

function SubTitle({ children }: { children: React.ReactNode }) {
  return <h4 className="mb-2 mt-6 flex flex-wrap items-baseline text-base font-bold">{children}</h4>
}

function BackToList() {
  return (
    <div className="mt-10 flex justify-center">
      <Link href={HUB_APIS_PATH} className="rounded-md border border-[#cdd1d5] px-6 py-3 text-[15px] font-bold">목록으로</Link>
    </div>
  )
}

/** 응답 코드 목록 — 성공(2xx · 3xx)과 오류(4xx · 5xx)를 모두. */
function ResponseCodes({ responses }: { responses: Record<string, unknown> | null }) {
  if (!responses || typeof responses !== "object") return null
  const codes = Object.keys(responses).filter((k) => /^\d{3}$/.test(k) || k === "default")
  if (codes.length === 0) return null
  return (
    <>
      <SubTitle>
        <InfoTip tip="이 기능이 돌려줄 수 있는 HTTP 상태 코드 — 2xx · 3xx 는 성공, 4xx 는 요청 오류, 5xx 는 서버 오류">응답 코드</InfoTip>
      </SubTitle>
      <div className="overflow-x-auto border-t-2 border-[#1e2124]">
        <table className="w-full min-w-[480px] text-sm">
          <thead className="bg-[#f4f5f6] text-left">
            <tr><th className="w-28 px-4 py-3 font-bold">코드</th><th className="px-4 py-3 font-bold">설명</th></tr>
          </thead>
          <tbody>
            {codes.map((code) => {
              const d = responses[code]
              const desc = typeof d === "string" ? d : (d && typeof d === "object" ? (d as { description?: string }).description : null)
              const tone = /^[23]/.test(code) ? "text-[#1b5e20]" : /^[45]/.test(code) ? "text-[#8f1d1d]" : ""
              return (
                <tr key={code} className="border-b border-[#e6e8ea]">
                  <td className={`px-4 py-3 font-mono font-bold ${tone}`}>{code}</td>
                  <td className="px-4 py-3">{desc || "—"}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </>
  )
}

function MethodLegend({ protocol }: { protocol: string | null }) {
  if (protocol && protocol !== "REST") return null
  return (
    <Tip label={METHOD_HELP.map(([m, d]) => `${m}: ${d}`).join("\n")}>
      <span tabIndex={0} className="cursor-help text-[13px] text-[#464c53] underline decoration-dotted underline-offset-2">메서드 범례</span>
    </Tip>
  )
}

/** 선택한 기능이 속한 태그 설명(스펙의 tags 정의) */
function TagNote({ api, endpoint }: { api: ApiDetail; endpoint: ApiEndpoint }) {
  const tag = endpoint.tags?.[0]
  const def = tag ? api.tag_defs?.find((t) => t.name === tag) : null
  if (!def?.description) return null
  return <p className="mt-3 text-sm text-[#464c53]"><b className="text-[#1e2124]">{def.name}</b> — {def.description}</p>
}

function lineageHref(type: string, ref: string, id?: number | null): string | null {
  if (type === "api") return hubApiHref(ref)
  if (type === "dataset" && id) return hubDatasetHref(id)
  if (type === "agent") return hubAgentHref(ref)
  if (type === "model") return hubModelHref(ref)
  return null
}

function LineageView({ api, lineage, incoming }: { api: ApiDetail; lineage: ApiLineage[]; incoming: ApiIncomingLineage[] }) {
  if (lineage.length === 0 && incoming.length === 0) {
    return <p className="rounded-xl border border-dashed border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">등록된 연관 관계가 없습니다.</p>
  }
  return (
    <div className="flex flex-col gap-10">
      {lineage.length > 0 && <div className="overflow-hidden rounded-xl border border-[#cdd1d5]"><ApisLineageGraph apiName={api.name} lineage={lineage} /></div>}
      {(["provides", "consumes", "depends_on"] as const).map((rel) => {
        const rows = lineage.filter((l) => l.relation === rel)
        if (rows.length === 0) return null
        return (
          <section key={rel}>
            <HubH2 aside={<span className="text-sm text-[#464c53]">{rows.length}건</span>}><InfoTip tip={RELATION_HELP[rel]}>{RELATION_LABEL[rel]}</InfoTip></HubH2>
            <LineageRows rows={rows.map((l) => ({ id: l.id, type: l.target_type, href: lineageHref(l.target_type, l.target_ref, l.target_id), text: l.target_label || l.target_ref, ref: l.target_label ? l.target_ref : null, note: l.note }))} />
          </section>
        )
      })}
      {incoming.length > 0 && (
        <section>
          <HubH2 aside={<span className="text-sm text-[#464c53]">{incoming.length}건</span>}><InfoTip tip="다른 API 가 이 API 를 대상으로 등록한 관계">들어오는 관계</InfoTip></HubH2>
          <LineageRows rows={incoming.map((l) => ({ id: l.id, type: "api", href: hubApiHref(l.source_api_name), text: l.source_display_name || l.source_api_name, ref: null, note: `${RELATION_LABEL[l.relation] ?? l.relation}${l.note ? ` · ${l.note}` : ""}` }))} />
        </section>
      )}
    </div>
  )
}

function LineageRows({ rows }: { rows: { id: number; type: string; href: string | null; text: string; ref: string | null; note: string | null }[] }) {
  return (
    <div className="overflow-x-auto border-t-2 border-[#1e2124]">
      <table className="w-full min-w-[560px] text-sm">
        <thead className="bg-[#f4f5f6] text-left">
          <tr><th className="w-32 px-4 py-3 font-bold">종류</th><th className="px-4 py-3 font-bold">대상</th><th className="px-4 py-3 font-bold">메모</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className="border-b border-[#e6e8ea] align-top">
              <td className="px-4 py-3">{TARGET_LABEL[r.type] ?? r.type}</td>
              <td className="px-4 py-3">
                {r.href ? <Link href={r.href} className="font-bold text-[#063a74] hover:underline">{r.text} ›</Link> : <span className="font-bold">{r.text}</span>}
                {r.ref && <span className="ml-2 font-mono text-xs text-[#464c53]">{r.ref}</span>}
              </td>
              <td className="px-4 py-3 text-[#33363d]">{r.note || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** 스펙 원문 — 등록 스펙(JSON 정리) 또는 수동 계약 문서. 복사 · 내려받기. */
function SpecView({ api }: { api: ApiDetail }) {
  let code = api.raw_spec ?? api.contract_text ?? ""
  let language = "json"
  if (api.raw_spec) {
    try { code = JSON.stringify(JSON.parse(api.raw_spec), null, 2) } catch { language = "yaml" }
  } else {
    language = detectContractKind(api.contract_text, api.protocol).language
  }
  const EXT: Record<string, string> = { xml: "xml", json: "json", yaml: "yaml", graphql: "graphql", proto: "proto" }
  const ext = EXT[language] ?? "txt"
  function download() {
    const url = URL.createObjectURL(new Blob([code], { type: "text/plain;charset=utf-8" }))
    const a = document.createElement("a")
    a.href = url
    a.download = `${api.name}-spec.${ext}`
    a.click()
    URL.revokeObjectURL(url)
  }
  const current = api.specs.find((sp) => sp.is_current === "true") ?? api.specs[0]
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3 text-sm text-[#464c53]">
        {current && <span>현재 버전 <b className="text-[#1e2124]">v{current.version}</b> · {fmtDateTime(current.created_at)} 등록{current.source_url ? ` · 출처 ${current.source_url}` : ""} · 전체 {api.specs.length}개 버전</span>}
        <button type="button" onClick={download} className="ml-auto flex cursor-pointer items-center gap-1.5 rounded-md border border-[#cdd1d5] px-4 py-2 text-sm font-bold text-[#1e2124]">
          <Download className="size-4" aria-hidden /> 내려받기
        </button>
      </div>
      <CodeViewer code={code} language={language} height={600} copyLabel="스펙" border className="py-2" />
    </div>
  )
}
