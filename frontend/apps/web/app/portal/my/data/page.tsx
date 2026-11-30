"use client"

import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { Fragment, Suspense, useCallback, useEffect, useState } from "react"
import { ChevronDown } from "lucide-react"

import { AccessInboxSection } from "@/features/access/access-inbox-section"
import {
  ACCESS_LEVEL_LABEL, listAccessInbox, listManagedGrants, type AccessGrant, type AccessRequest,
} from "@/features/access/api"
import { GrantTable } from "@/features/access/grant-table"
import { HUB_MY_DATA } from "@/features/access/labels"
import { MyTitle } from "@/features/access/my-title"
import { useAuth } from "@/features/auth"
import { RichTextViewer } from "@/components/comments/rich-text-viewer"
import { listMyInbox, type ApprovalStep, type ChangeRequest } from "@/features/change-mgmt/api"
import { SchemaChangeView, schemaChangeSummary } from "@/features/change-mgmt/schema-change"
import { isOverdue, myDueAt, useChangeDecision } from "@/features/change-mgmt/use-change-decision"
import { fetchReports, type ReportPage } from "@/features/comments/api"
import { hubDatasetHref, ymd } from "@/features/hub/format"
import { HUB_REQUESTS_PATH } from "@/features/hub/menu"
import { fetchOwnedDatasets, type OwnedDataset } from "@/features/hub/mine-api"
import { Empty, OwnedTable, SectionHead, StatCard } from "@/features/hub/mine-ui"
import { listRequests, type RequestPage } from "@/features/hub/support-api"
import { ProvideTable, ReportTable } from "@/features/hub/support-ui"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"

const TABS = [
  { key: "home", label: "내 데이터 홈", intro: "내가 소유하거나 결재해야 하는 데이터와 요청을 모았습니다. 등록 · 스키마 편집 같은 상세 관리는 관리 콘솔에서 이어집니다." },
  { key: "requests", label: "받은 이용 신청", intro: "내가 결재할 차례인 이용 신청입니다. 승인 · 조건부 승인(기간 단축 · 수준 낮춤) · 반려할 수 있고, 처리하지 않으면 기한이 지나 자동 반려됩니다." },
  { key: "tickets", label: "받은 오류 신고 · 요청", intro: "내 데이터셋에 들어온 오류 신고 · 개선 요청과 내가 담당으로 지정된 데이터 제공 요청입니다. 신고는 [처리]로 상태 · 결과를 적고, 답글은 데이터셋의 평가 · 의견 탭에서 남깁니다." },
  { key: "changes", label: "변경 요청 결재", intro: "내가 결재할 차례인 데이터 변경 요청(스키마 변경 등)입니다. [내용]으로 설명 · 컬럼 변경 · 결재 단계를 펼쳐 보고 여기서 바로 승인 · 반려하세요." },
  { key: "owned", label: "내가 소유한 데이터", intro: "내가 만들었거나 소유자로 지정된 데이터셋입니다. 품질 점수는 최근 진단 결과, 이용자 수는 이용 권한을 가진 사람 수입니다." },
  { key: "fulfillment", label: "이행 · 회수 확인", intro: "승인된 권한을 원천 시스템(Trino · DB 등)에 부여한 뒤 [이행 완료]를 누르세요. 만료 · 회수된 권한은 원천 권한을 거둔 뒤 [회수 확인]을 누릅니다." },
  { key: "holders", label: "권한 보유자", intro: "내 데이터셋의 이용 권한을 가진 사람입니다. 더 이상 필요 없는 권한은 사유와 함께 회수하세요." },
] as const
type Tab = (typeof TABS)[number]["key"]

const tabHref = (t: Tab) => (t === "home" ? HUB_MY_DATA : `${HUB_MY_DATA}?tab=${t}`)

/**
 * 마이페이지 · 내 데이터 관리(목업 14, TODO-UI-008) — 메뉴는 왼쪽(app/portal/my/layout.tsx), 화면은 ?tab= 으로 나뉜다.
 * 받은 이용 신청(1-d) · 이행 · 회수 확인 · 권한 보유자(1-b) · 받은 오류 신고 · 요청(TODO-UI-007).
 * 알림 링크 /portal/my/data?tab=requests · ?tab=fulfillment 가 여기로 온다.
 */
export default function MyDataPage() {
  return (
    <Suspense>
      <MyData />
    </Suspense>
  )
}

function MyData() {
  const raw = useSearchParams().get("tab")
  const tab: Tab = TABS.some((t) => t.key === raw) ? (raw as Tab) : "home"
  const info = TABS.find((t) => t.key === tab)!
  return (
    <>
      <MyTitle trail={tab === "home" ? ["내 데이터 관리"] : ["내 데이터 관리", info.label]} title={tab === "home" ? "내 데이터 관리" : info.label} />
      <p className="mb-6 rounded-lg bg-[#f4f5f6] px-5 py-4 text-[15px]">{info.intro}</p>
      {tab === "home" && <DataHome />}
      {tab === "requests" && <AccessInbox />}
      {tab === "tickets" && <TicketInbox />}
      {tab === "changes" && <ChangeInbox />}
      {tab === "owned" && <OwnedList />}
      {(tab === "fulfillment" || tab === "holders") && <Grants view={tab === "fulfillment" ? "queue" : "holders"} />}
    </>
  )
}

function Problem({ text }: { text: string | null }) {
  return text ? <p className="mb-4 rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">{text}</p> : null
}

// ---------------------------------------------------------------------------- 내 데이터 홈

type ApprovalRow = { key: string; kind: string; title: string; sub: string; who: string; at: string | null; href: string; action: string }

function approvalRows(access: AccessRequest[], changes: ChangeRequest[]): ApprovalRow[] {
  return [
    ...access.map((r) => ({
      key: `a${r.id}`, kind: "이용 신청", title: r.dataset_name ?? `데이터셋 #${r.dataset_id}`,
      sub: `${ACCESS_LEVEL_LABEL[r.access_level]} · ${r.valid_from} ~ ${r.valid_until}`,
      who: r.requester_department ? `${r.requester} (${r.requester_department})` : r.requester,
      at: r.created_at, href: tabHref("requests"), action: "처리",
    })),
    ...changes.map((c) => ({
      key: `c${c.id}`, kind: "변경 요청", title: c.dataset_name ?? c.title, sub: c.dataset_name ? c.title : c.cr_code,
      who: c.requested_by, at: c.created_at, href: tabHref("changes"), action: "결재",
    })),
  ].sort((x, y) => (y.at ?? "").localeCompare(x.at ?? ""))
}

/** 내 데이터 홈(목업 14) — 숫자 카드, 내 결재함, 소유 데이터, 받은 신고, 등록 안내. */
function DataHome() {
  const { user } = useAuth()
  const { canUseFeature } = usePermissions()
  const [access, setAccess] = useState<AccessRequest[] | null>(null)
  const [changes, setChanges] = useState<ChangeRequest[] | null>(null)
  const [owned, setOwned] = useState<{ items: OwnedDataset[]; total: number } | null>(null)
  const [reports, setReports] = useState<ReportPage | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let alive = true
    listAccessInbox().then((v) => alive && setAccess(v)).catch(() => alive && setAccess([]))
    listMyInbox().then((v) => alive && setChanges(v)).catch(() => alive && setChanges([]))
    fetchOwnedDatasets().then((v) => alive && setOwned(v)).catch(() => alive && setOwned({ items: [], total: 0 }))
    return () => { alive = false }
  }, [])
  useEffect(() => {
    let alive = true
    fetchReports({ state: "open", mine: "owned", pageSize: 5 }).then((v) => alive && setReports(v)).catch(() => alive && setReports(null))
    return () => { alive = false }
  }, [reloadKey])

  const consoleUser = !!(user?.is_admin || user?.is_superuser)
  const pending = access && changes ? access.length + changes.length : null
  const warn = owned ? owned.items.filter((d) => d.quality_failed > 0).length : null
  const week = owned ? owned.items.reduce((n, d) => n + d.week_requests, 0) : null
  const rows = access && changes ? approvalRows(access, changes) : null
  const overdue = reports?.counts.overdue ?? 0

  return (
    <>
      <div className="mb-10 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="결재 대기" value={pending} href={tabHref("requests")} tag="처리 필요" tone="warn" />
        <StatCard label="미처리 오류 신고" value={reports?.counts.open ?? null} href={tabHref("tickets")} tag={overdue > 0 ? `기한 넘김 ${overdue}` : "미처리"} tone="alert" />
        <StatCard label="품질 경고" value={warn} href={tabHref("owned")} tag="확인 필요" tone="warn" />
        <StatCard label="이번 주 이용 신청" value={week} href={tabHref("requests")} tag="최근 7일" />
      </div>

      <section className="mb-10">
        <SectionHead title="내 결재함" note={pending != null ? `결재 대기 ${pending}건` : undefined} />
        {!rows ? <Loading /> : rows.length === 0 ? <Empty>결재할 이용 신청 · 변경 요청이 없습니다.</Empty> : (
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[760px] border-t-2 border-[#1e2124] text-sm">
              <thead className="bg-[#f4f5f6] text-left">
                <tr>
                  <th className="px-3 py-3 font-bold">구분</th>
                  <th className="px-3 py-3 font-bold">대상 · 내용</th>
                  <th className="px-3 py-3 font-bold">요청자</th>
                  <th className="px-3 py-3 font-bold">요청일</th>
                  <th className="px-3 py-3 font-bold"><span className="sr-only">처리</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.slice(0, 8).map((r) => (
                  <tr key={r.key} className="border-b border-[#e6e8ea]">
                    <td className="px-3 py-3"><span className="whitespace-nowrap rounded bg-[#eef0f2] px-2 py-0.5 text-xs font-bold text-[#33363d]">{r.kind}</span></td>
                    <td className="px-3 py-3"><b>{r.title}</b><span className="block text-xs text-[#464c53]">{r.sub}</span></td>
                    <td className="px-3 py-3">{r.who}</td>
                    <td className="px-3 py-3 whitespace-nowrap text-[#33363d]">{ymd(r.at)}</td>
                    <td className="px-3 py-3 text-right">
                      <Link href={r.href} className="whitespace-nowrap rounded-md bg-[#063a74] px-3.5 py-2 text-sm font-bold text-white">{r.action}</Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="mb-10">
        <SectionHead title="내가 소유한 데이터" href={owned && owned.total > 8 ? tabHref("owned") : undefined} />
        {!owned ? <Loading /> : owned.total === 0
          ? <Empty>내가 만들었거나 소유자로 지정된 데이터셋이 없습니다.</Empty>
          : <OwnedTable items={owned.items.slice(0, 8)} consoleUser={consoleUser} />}
      </section>

      <section className="mb-10">
        <SectionHead title="받은 오류 신고 · 개선 요청" href={tabHref("tickets")} />
        {!reports ? <Loading /> : (
          <ReportTable items={reports.items} owner canHandle={canUseFeature("data-reports.handle")}
            onChanged={() => setReloadKey((n) => n + 1)} empty="처리할 신고가 없습니다." />
        )}
      </section>

      <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl bg-[#ecf2fe] px-7 py-6">
        <div>
          <h2 className="text-xl font-extrabold">새 데이터를 등록하시겠어요?</h2>
          <p className="mt-1 text-[15px] text-[#33363d]">
            {consoleUser
              ? "등록 화면은 관리 콘솔에서 열립니다. 등록한 데이터는 사용자 포털에 바로 나타납니다."
              : "카탈로그 등록은 관리 콘솔 권한이 있는 담당자가 합니다. 필요한 데이터를 요청해 주세요."}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {consoleUser ? (
            <>
              <Link href="/console/datasets" className="rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">데이터셋 등록</Link>
              <Link href="/console/apis" className="rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">API 등록</Link>
              <Link href="/console/models" className="rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">모델 등록</Link>
            </>
          ) : (
            <Link href={`${HUB_REQUESTS_PATH}?tab=provide`} className="rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">데이터 제공 요청</Link>
          )}
        </div>
      </section>
    </>
  )
}

// ---------------------------------------------------------------------------- 탭별 목록

function AccessInbox() {
  const [inbox, setInbox] = useState<AccessRequest[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => {
    try {
      setInbox(await listAccessInbox())
    } catch (e) {
      setError(errorMessage(e) ?? "목록을 불러오지 못했습니다.")
    }
  }, [])
  useEffect(() => { void load() }, [load])
  return (
    <>
      <Problem text={error} />
      {!inbox ? <Loading /> : inbox.length === 0 ? <Empty>결재할 이용 신청이 없습니다.</Empty> : <AccessInboxSection items={inbox} onChanged={load} datasetHref={hubDatasetHref} />}
    </>
  )
}

function Grants({ view }: { view: "queue" | "holders" }) {
  const [grants, setGrants] = useState<AccessGrant[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => {
    try {
      setGrants(await listManagedGrants(view))
    } catch (e) {
      setError(errorMessage(e) ?? "목록을 불러오지 못했습니다.")
    }
  }, [view])
  useEffect(() => { setGrants(null); void load() }, [load])
  return (
    <>
      <Problem text={error} />
      {!grants ? <Loading /> : (
        <GrantTable items={grants} onChanged={load} datasetHref={hubDatasetHref} allowRevoke={view === "holders"}
          empty={view === "queue" ? "이행하거나 회수를 확인할 권한이 없습니다." : "내 데이터셋의 이용 권한 보유자가 없습니다."} />
      )}
    </>
  )
}

function OwnedList() {
  const { user } = useAuth()
  const [owned, setOwned] = useState<{ items: OwnedDataset[]; total: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    fetchOwnedDatasets().then(setOwned).catch((e) => setError(errorMessage(e) ?? "목록을 불러오지 못했습니다."))
  }, [])
  return (
    <>
      <Problem text={error} />
      {!owned ? (!error && <Loading />) : owned.total === 0 ? <Empty>내가 만들었거나 소유자로 지정된 데이터셋이 없습니다.</Empty> : (
        <>
          <p className="mb-3 text-sm text-[#464c53]">
            전체 <b className="text-[#063a74]">{owned.total}</b>건{owned.total > owned.items.length && ` — 이름순 앞 ${owned.items.length}건`}
          </p>
          <OwnedTable items={owned.items} consoleUser={!!(user?.is_admin || user?.is_superuser)} />
        </>
      )}
    </>
  )
}

const DECISION_LABEL: Record<ApprovalStep["decision"], string> = { PENDING: "대기", APPROVED: "승인", REJECTED: "반려", DELEGATED: "위임" }

/**
 * 변경 요청 결재 — 콘솔의 내 결재함과 같은 목록(GET /changes/inbox)을 포털 안에서 결재한다(TODO-UI-027).
 * [내용]은 설명 · 컬럼 변경 · 결재 단계를 줄 아래에 펼친다. 승인 · 반려는 기능 changes.approve 가 있을 때만.
 */
function ChangeInbox() {
  const { user } = useAuth()
  const me = user?.username
  const [items, setItems] = useState<ChangeRequest[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const load = useCallback(async () => {
    try {
      setItems(await listMyInbox())
      setError(null)
    } catch (e) {
      setError(errorMessage(e) ?? "목록을 불러오지 못했습니다.")
    }
  }, [])
  useEffect(() => { void load() }, [load])
  const { canApprove, busyId, decide } = useChangeDecision(load)

  return (
    <>
      <Problem text={error} />
      {!items ? (!error && <Loading />) : items.length === 0 ? <Empty>결재할 변경 요청이 없습니다.</Empty> : (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[820px] border-t-2 border-[#1e2124] text-sm">
            <thead className="bg-[#f4f5f6] text-left">
              <tr>
                <th className="px-3 py-3 font-bold">요청 번호</th>
                <th className="px-3 py-3 font-bold">제목 · 대상</th>
                <th className="px-3 py-3 font-bold">요청자</th>
                <th className="px-3 py-3 font-bold">요청일 · 기한</th>
                <th className="px-3 py-3 font-bold"><span className="sr-only">결재</span></th>
              </tr>
            </thead>
            <tbody>
              {items.map((c) => {
                const due = myDueAt(c, me)
                const late = isOverdue(due)
                const busy = busyId === c.id
                const expanded = open === c.id
                const summary = schemaChangeSummary(c.schema_after, c.schema_before)
                return (
                  <Fragment key={c.id}>
                    <tr className={expanded ? "" : "border-b border-[#e6e8ea]"}>
                      <td className="px-3 py-3 font-mono text-[13px]">{c.cr_code}</td>
                      <td className="px-3 py-3">
                        <b>{c.title}</b>
                        <span className="block text-xs text-[#464c53]">
                          {c.dataset_name
                            ? <Link href={hubDatasetHref(c.dataset_id)} className="hover:underline">{c.dataset_name}</Link>
                            : "(삭제된 데이터셋)"}
                          {summary && ` · 컬럼 ${[summary.added && `+${summary.added}`, summary.modified && `~${summary.modified}`, summary.dropped && `−${summary.dropped}`].filter(Boolean).join(" ")}`}
                        </span>
                      </td>
                      <td className="px-3 py-3">{c.requested_by}</td>
                      <td className="px-3 py-3 whitespace-nowrap text-[#33363d]">
                        {ymd(c.created_at)}
                        {due && <span className={`block text-xs ${late ? "font-bold text-[#8f1d1d]" : "text-[#464c53]"}`}>기한 {ymd(due)}{late ? " (지연)" : ""}</span>}
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex flex-nowrap justify-end gap-1.5">
                          <button type="button" aria-expanded={expanded} onClick={() => setOpen(expanded ? null : c.id)}
                            className="inline-flex cursor-pointer items-center gap-1 whitespace-nowrap rounded-md border border-[#cdd1d5] bg-white px-3 py-2 text-sm">
                            내용 <ChevronDown className={`size-4 transition-transform ${expanded ? "rotate-180" : ""}`} aria-hidden />
                          </button>
                          {canApprove && (
                            <>
                              <button type="button" disabled={busy} onClick={() => void decide(c, "APPROVED")}
                                className="cursor-pointer whitespace-nowrap rounded-md bg-[#063a74] px-3.5 py-2 text-sm font-bold text-white disabled:opacity-50">승인</button>
                              <button type="button" disabled={busy} onClick={() => void decide(c, "REJECTED")}
                                className="cursor-pointer whitespace-nowrap rounded-md border border-[#8f1d1d] bg-white px-3.5 py-2 text-sm font-bold text-[#8f1d1d] disabled:opacity-50">반려</button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                    {expanded && (
                      <tr className="border-b border-[#e6e8ea]">
                        <td colSpan={5} className="bg-[#f8f9fa] px-5 py-4">
                          <ChangeDetail cr={c} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
          {!canApprove && <p className="mt-3 text-[13px] text-[#464c53]">결재 권한(변경 요청 결재)이 없어 승인 · 반려 단추가 보이지 않습니다. 관리자에게 문의하세요.</p>}
        </div>
      )}
    </>
  )
}

/** 펼친 변경 요청 — 설명, 컬럼 변경, 결재 단계. */
function ChangeDetail({ cr }: { cr: ChangeRequest }) {
  const steps = [...cr.approval_steps].sort((a, b) => a.step_order - b.step_order)
  return (
    <div className="flex flex-col gap-4">
      {cr.description && (
        <div>
          <h3 className="mb-1.5 text-sm font-bold">설명</h3>
          <RichTextViewer html={cr.description} />
        </div>
      )}
      <div>
        <h3 className="mb-1.5 text-sm font-bold">컬럼 변경</h3>
        <SchemaChangeView raw={cr.schema_after} before={cr.schema_before} />
      </div>
      {steps.length > 0 && (
        <div>
          <h3 className="mb-1.5 text-sm font-bold">결재 단계</h3>
          <ol className="flex flex-col gap-1 text-[13px]">
            {steps.map((st) => (
              <li key={st.id}>
                {st.step_order}단계 · {st.approver}{st.role ? ` (${st.role})` : ""} — <b>{DECISION_LABEL[st.decision]}</b>
                {st.decided_at && ` · ${ymd(st.decided_at)}`}
                {st.comment && <span className="text-[#464c53]"> · {st.comment}</span>}
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  )
}

/** 받은 요청 · 신고(목업 14 "받은 오류 신고") — 내 데이터셋의 오류 신고 · 개선 요청과 담당한 데이터 제공 요청. */
function TicketInbox() {
  const { canUseFeature } = usePermissions()
  const [reports, setReports] = useState<ReportPage | null>(null)
  const [state, setState] = useState<"open" | "overdue" | "closed" | "all">("open")
  const [provide, setProvide] = useState<RequestPage | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let alive = true
    setReports(null)
    fetchReports({ state, mine: "owned", pageSize: 50 })
      .then((d) => alive && setReports(d))
      .catch((e) => alive && setError(errorMessage(e) ?? "목록을 불러오지 못했습니다."))
    return () => { alive = false }
  }, [state, reloadKey])

  useEffect(() => {
    let alive = true
    listRequests({ scope: "inbox", page_size: 50 })
      .then((d) => alive && setProvide(d))
      .catch((e) => alive && setError(errorMessage(e) ?? "목록을 불러오지 못했습니다."))
    return () => { alive = false }
  }, [])

  const STATES = [["open", "처리할 것"], ["overdue", "기한 넘김"], ["closed", "끝난 것"], ["all", "전체"]] as const
  return (
    <>
      {error && <p className="mb-4 rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">{error}</p>}
      <h2 className="mb-3 text-xl font-extrabold">오류 신고 · 개선 요청</h2>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {STATES.map(([k, label]) => (
          <button key={k} type="button" aria-pressed={state === k} onClick={() => setState(k)}
            className={`cursor-pointer rounded-full border px-4 py-1.5 text-sm ${state === k ? "border-[#063a74] bg-[#063a74] font-bold text-white" : "border-[#cdd1d5] bg-white"}`}>
            {label}{reports && ` ${reports.counts[k] ?? 0}`}
          </button>
        ))}
      </div>
      {!reports ? <Loading /> : (
        <ReportTable items={reports.items} owner canHandle={canUseFeature("data-reports.handle")} onChanged={() => setReloadKey((n) => n + 1)}
          empty={state === "open" ? "처리할 신고가 없습니다." : "받은 신고가 없습니다."} />
      )}

      <h2 className="mb-3 mt-12 text-xl font-extrabold">데이터 제공 요청</h2>
      <p className="mb-3 text-[13px] text-[#464c53]">내가 담당으로 지정된 요청입니다. 요청 관리자는 모든 요청이 보입니다.</p>
      {!provide ? <Loading /> : <ProvideTable items={provide.items} inbox empty="담당한 제공 요청이 없습니다." />}
    </>
  )
}

function Loading() {
  return <p className="py-10 text-center text-sm text-[#464c53]">불러오는 중…</p>
}
