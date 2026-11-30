"use client"

/**
 * 데이터 요청 지원센터 화면 조각(TODO-UI-007).
 * - 데이터 제공 요청: 요청서 · 목록 표 · 상세(처리 기록 · 처리 상자) — /api/v1/support
 * - 오류 신고 · 개선 요청: 신고서 · 목록 표 — 데이터셋 댓글 신고(TODO-096 4단계)를 그대로 쓴다
 */

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useCallback, useEffect, useState, type FormEvent } from "react"
import { Database, X } from "lucide-react"

import { useConfirm } from "@/components/confirm-provider"
import { DueText, REPORT_STATUS_LABEL, ReportStatusDialog } from "@/components/comments/report-status"
import { SearchInput } from "@/components/search-input"
import { Tip } from "@/components/tip"
import { useAuth } from "@/features/auth/auth-context"
import { createComment, fetchReports, type ReportItem, type ReportStatus } from "@/features/comments/api"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

import { fetchHubSearch } from "./api"
import { isBlankHtml } from "./board-format"
import { BoardContent, BoardEditor, ErrorBox, FormRow, INPUT, LoadingBox, PRIMARY_BTN, SECONDARY_BTN } from "./board-ui"
import { hubDatasetHref, ymd } from "./format"
import {
  assignRequest, cancelRequest, changeRequestStatus, commentRequest, createRequest, fetchRequest, listRequests, reopenRequest,
  type HandlerStatus, type RequestDetail, type RequestItem, type RequestStatus,
} from "./support-api"
import {
  eventTitle, ISSUE_IMPACTS, ISSUE_TYPES, issueCommentHtml, type IssueType, nextStatuses, PROVIDE_PURPOSES, PROVIDE_TYPES,
  purposeLabel, reportHref, requestStatusLabel, STATUS_CLASS, typeLabel,
} from "./support-format"

export const SUPPORT_PATH = "/portal/requests"
export const MY_TICKETS_PATH = "/portal/my/tickets"
export const requestHref = (id: number) => `${SUPPORT_PATH}/${id}`

export function StatusBadge({ status }: { status: RequestStatus }) {
  return <span className={`whitespace-nowrap rounded px-2 py-0.5 text-xs font-bold ${STATUS_CLASS[status]}`}>{requestStatusLabel(status)}</span>
}

const REPORT_CLASS: Record<ReportStatus, string> = {
  OPEN: "bg-[#e6eefb] text-[#063a74]",
  IN_PROGRESS: "bg-[#fdeedd] text-[#8a3b00]",
  RESOLVED: "bg-[#e8f5e9] text-[#1b5e20]",
  REJECTED: "bg-[#eef0f2] text-[#464c53]",
}

export function ReportBadge({ status }: { status: ReportStatus }) {
  return <span className={`whitespace-nowrap rounded px-2 py-0.5 text-xs font-bold ${REPORT_CLASS[status]}`}>{REPORT_STATUS_LABEL[status] ?? status}</span>
}

// ---------------------------------------------------------------------------- 데이터셋 고르기

export type PickedDataset = { id: number; name: string }

/** 데이터셋 검색으로 하나를 고른다(데이터 목록 검색 API). */
export function DatasetPicker({ value, onChange, invalid }: {
  value: PickedDataset | null
  onChange: (t: PickedDataset | null) => void
  invalid?: boolean
}) {
  const [q, setQ] = useState("")
  const [results, setResults] = useState<PickedDataset[] | null>(null)
  const [busy, setBusy] = useState(false)

  const search = async () => {
    if (!q.trim()) return
    setBusy(true)
    try {
      const r = await fetchHubSearch({ q, tab: "dataset", sort: "relevance", page: 1, pageSize: 8 })
      setResults(r.datasets.items.map((d) => ({ id: d.id, name: d.display_name || d.name })))
    } catch (e) {
      notifyError(e, "검색하지 못했습니다.")
    } finally {
      setBusy(false)
    }
  }

  if (value) {
    return (
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-[#cdd1d5] bg-[#f4f5f6] px-3 py-2 text-[15px]">
        <Database className="size-4 text-[#063a74]" aria-hidden />
        <b>{value.name}</b>
        <Tip label="데이터셋 다시 고르기">
          <button type="button" onClick={() => onChange(null)} aria-label="데이터셋 다시 고르기" className="ml-auto cursor-pointer rounded p-1 hover:bg-white">
            <X className="size-4" aria-hidden />
          </button>
        </Tip>
      </div>
    )
  }
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <SearchInput
          value={q}
          onValueChange={setQ}
          onSearch={() => void search()}
          onClear={() => { setQ(""); setResults(null) }}
          placeholder="데이터셋 이름 검색…"
          aria-label="데이터셋 검색어"
          aria-invalid={invalid || undefined}
          className="min-w-0 flex-1 sm:max-w-[420px]"
          inputClassName="h-10 bg-white text-[15px]"
        />
        <button type="button" disabled={busy} onClick={() => void search()} className={SECONDARY_BTN}>찾기</button>
      </div>
      {results && (
        <ul className="mt-2 max-h-64 overflow-y-auto rounded-md border border-[#cdd1d5] bg-white">
          {results.length === 0 && <li className="px-3 py-3 text-sm text-[#464c53]">찾은 데이터셋이 없습니다. 다른 이름으로 찾아 보세요.</li>}
          {results.map((t) => (
            <li key={t.id}>
              <button type="button" onClick={() => onChange(t)} className="flex w-full cursor-pointer items-center gap-2 px-3 py-2.5 text-left text-[15px] hover:bg-[#ecf2fe]">
                <Database className="size-4 text-[#063a74]" aria-hidden />{t.name}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function Problem({ text }: { text?: string }) {
  return text ? <p className="mt-1 text-sm text-[#b3261e]">{text}</p> : null
}

function PeriodInputs({ label, from, to, setFrom, setTo, invalid }: {
  label: string; from: string; to: string; setFrom: (v: string) => void; setTo: (v: string) => void; invalid?: boolean
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <input type="date" aria-label={`${label} 시작`} value={from} onChange={(e) => setFrom(e.target.value)} className={`${INPUT} w-auto`} />
      <span>~</span>
      <input type="date" aria-label={`${label} 끝`} value={to} onChange={(e) => setTo(e.target.value)} aria-invalid={invalid || undefined} className={`${INPUT} w-auto`} />
    </div>
  )
}

// ---------------------------------------------------------------------------- 제공 요청서

/** 데이터 제공 요청서(목업 07 아래쪽). 제출하면 상세로 간다. */
export function ProvideForm() {
  const router = useRouter()
  const [reqType, setReqType] = useState<string>(PROVIDE_TYPES[0].key)
  const [title, setTitle] = useState("")
  const [purpose, setPurpose] = useState<string>(PROVIDE_PURPOSES[0].key)
  const [content, setContent] = useState("")
  const [dept, setDept] = useState("")
  const [from, setFrom] = useState("")
  const [to, setTo] = useState("")
  const [problems, setProblems] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const bad: Record<string, string> = {}
    if (!title.trim()) bad.title = "요청 데이터명을 입력해 주세요."
    if (isBlankHtml(content)) bad.content = "상세 내용을 입력해 주세요."
    if (from && to && to < from) bad.period = "기간의 끝이 시작보다 앞입니다."
    setProblems(bad)
    if (Object.keys(bad).length) return
    setSaving(true)
    try {
      const saved = await createRequest({
        req_type: reqType, title: title.trim(), content, purpose, owner_dept: dept.trim() || null,
        period_from: from || null, period_to: to || null,
      })
      notifySuccess(`${saved.req_code} 로 접수했습니다. 처리 상황은 알림과 마이페이지에서 확인하세요.`)
      router.push(requestHref(saved.id))
    } catch (err) {
      notifyError(err, "접수하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className="border-t-2 border-[#1e2124]">
      <FormRow label="신청 유형" required>
        <div role="radiogroup" aria-label="신청 유형" className="flex flex-wrap gap-x-5 gap-y-2 pt-2">
          {PROVIDE_TYPES.map((o) => (
            <label key={o.key} title={o.help} className="flex cursor-pointer items-center gap-1.5 text-[15px]">
              <input type="radio" name="provide-type" checked={reqType === o.key} onChange={() => setReqType(o.key)} className="size-4 accent-[#063a74]" />
              {o.label}
            </label>
          ))}
        </div>
      </FormRow>
      <FormRow label="요청 데이터명" required htmlFor="provide-title">
        <input id="provide-title" value={title} maxLength={300} placeholder="예: 지역별 날씨와 일매출 결합 데이터" aria-invalid={!!problems.title || undefined}
          onChange={(e) => { setTitle(e.target.value); setProblems((p) => ({ ...p, title: "" })) }} className={`${INPUT} max-w-[560px]`} />
        <Problem text={problems.title} />
      </FormRow>
      <FormRow label="이용 목적" required htmlFor="provide-purpose">
        <select id="provide-purpose" value={purpose} onChange={(e) => setPurpose(e.target.value)} className={`${INPUT} max-w-[320px]`}>
          {PROVIDE_PURPOSES.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
        </select>
      </FormRow>
      <FormRow label="상세 내용" required help="표 · 화면 캡처를 붙여 넣을 수 있습니다. 첨부 파일은 받지 않습니다.">
        <BoardEditor onChange={(html) => { setContent(html); setProblems((p) => ({ ...p, content: "" })) }}
          placeholder="필요한 항목(컬럼), 단위(일 · 월), 기간, 갱신 주기를 적어 주세요. 개인을 식별할 수 있는 항목이 필요하면 근거(내부 규정 · 동의 여부)도 함께 적어 주세요." />
        <Problem text={problems.content} />
      </FormRow>
      <FormRow label="소유 부서" htmlFor="provide-dept" help="어느 부서 데이터인지 알면 처리가 빨라집니다. 모르면 비워 두세요 — 요청 관리자가 담당을 정합니다.">
        <input id="provide-dept" value={dept} maxLength={200} onChange={(e) => setDept(e.target.value)} className={`${INPUT} max-w-[320px]`} />
      </FormRow>
      <FormRow label="희망 이용 기간">
        <PeriodInputs label="희망 이용 기간" from={from} to={to} setFrom={setFrom} setTo={setTo} invalid={!!problems.period} />
        <Problem text={problems.period} />
      </FormRow>
      <div className="mt-6 flex justify-center">
        <button type="submit" disabled={saving} className={`${PRIMARY_BTN} px-8`}>요청하기</button>
      </div>
    </form>
  )
}

// ---------------------------------------------------------------------------- 오류 신고서(데이터셋 댓글 신고)

/**
 * 오류 신고 · 개선 요청서 — 고른 데이터셋에 분류 '오류 신고'(bug) · '개선 요청'(suggestion) 댓글로 남긴다.
 * 접수 · 처리 기한 · 소유자 알림 · 처리 상태는 기존 신고 처리(TODO-096 4단계)가 맡는다.
 */
export function IssueForm({ initialDataset }: { initialDataset?: PickedDataset | null }) {
  const router = useRouter()
  const { user } = useAuth()
  const [type, setType] = useState<IssueType>("VALUE")
  const [dataset, setDataset] = useState<PickedDataset | null>(initialDataset ?? null)
  const [title, setTitle] = useState("")
  const [impact, setImpact] = useState<string>(ISSUE_IMPACTS[0])
  const [content, setContent] = useState("")
  const [from, setFrom] = useState("")
  const [to, setTo] = useState("")
  const [problems, setProblems] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)

  useEffect(() => { if (initialDataset) setDataset(initialDataset) }, [initialDataset])

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const bad: Record<string, string> = {}
    if (!dataset) bad.dataset = "대상 데이터셋을 골라 주세요."
    if (!title.trim()) bad.title = "제목을 입력해 주세요."
    if (isBlankHtml(content)) bad.content = "상세 내용을 입력해 주세요."
    if (from && to && to < from) bad.period = "기간의 끝이 시작보다 앞입니다."
    setProblems(bad)
    if (Object.keys(bad).length || !dataset) return
    setSaving(true)
    try {
      const html = issueCommentHtml({ type, title, impact, from, to, body: content })
      const saved = await createComment({
        entity_type: "dataset", entity_id: String(dataset.id), content: html,
        category: ISSUE_TYPES.find((t) => t.key === type)!.category, author_name: user?.username ?? "",
      })
      notifySuccess("신고를 접수했습니다. 데이터 소유자에게 알림이 갔고, 처리 결과는 알림과 마이페이지에서 확인하세요.")
      router.push(reportHref(dataset.id, saved.id))
    } catch (err) {
      notifyError(err, "신고를 접수하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className="border-t-2 border-[#1e2124]">
      <FormRow label="신고 유형" required>
        <div role="radiogroup" aria-label="신고 유형" className="flex flex-wrap gap-x-5 gap-y-2 pt-2">
          {ISSUE_TYPES.map((o) => (
            <label key={o.key} title={o.help} className="flex cursor-pointer items-center gap-1.5 text-[15px]">
              <input type="radio" name="issue-type" checked={type === o.key} onChange={() => setType(o.key)} className="size-4 accent-[#063a74]" />
              {o.label}
            </label>
          ))}
        </div>
      </FormRow>
      <FormRow label="대상 데이터" required help="데이터셋 상세의 [오류 신고 · 개선 요청]으로 오면 자동으로 채워집니다.">
        <DatasetPicker value={dataset} onChange={(v) => { setDataset(v); setProblems((p) => ({ ...p, dataset: "" })) }} invalid={!!problems.dataset} />
        <Problem text={problems.dataset} />
      </FormRow>
      <FormRow label="제목" required htmlFor="issue-title">
        <input id="issue-title" value={title} maxLength={200} placeholder="예: 10월 값이 일부 사업부에서 누락되었습니다" aria-invalid={!!problems.title || undefined}
          onChange={(e) => { setTitle(e.target.value); setProblems((p) => ({ ...p, title: "" })) }} className={`${INPUT} max-w-[560px]`} />
        <Problem text={problems.title} />
      </FormRow>
      <FormRow label="오류 영향" required htmlFor="issue-impact">
        <select id="issue-impact" value={impact} onChange={(e) => setImpact(e.target.value)} className={`${INPUT} max-w-[320px]`}>
          {ISSUE_IMPACTS.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
      </FormRow>
      <FormRow label="상세 내용" required help="표 · 화면 캡처를 붙여 넣을 수 있습니다. 첨부 파일은 받지 않습니다.">
        <BoardEditor onChange={(html) => { setContent(html); setProblems((p) => ({ ...p, content: "" })) }}
          placeholder="어떤 컬럼 · 기간에서 어떤 값이 기대와 다른지, 확인한 쿼리와 결과 캡처를 함께 붙여 주세요." />
        <Problem text={problems.content} />
      </FormRow>
      <FormRow label="오류 발생 기간">
        <PeriodInputs label="오류 발생 기간" from={from} to={to} setFrom={setFrom} setTo={setTo} invalid={!!problems.period} />
        <Problem text={problems.period} />
      </FormRow>
      <div className="mt-6 flex justify-center">
        <button type="submit" disabled={saving} className={`${PRIMARY_BTN} px-8`}>신고하기</button>
      </div>
    </form>
  )
}

// ---------------------------------------------------------------------------- 목록

/** 데이터 제공 요청 표 — inbox 면 신청자 · 담당 칸을 더한다. */
export function ProvideTable({ items, inbox, empty }: { items: RequestItem[]; inbox?: boolean; empty: string }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full min-w-[720px] border-t-2 border-[#1e2124] text-sm">
        <thead className="bg-[#f4f5f6] text-left">
          <tr>
            <th className="px-3 py-3 font-bold">접수번호</th>
            <th className="px-3 py-3 font-bold">요청 데이터</th>
            {inbox && <th className="px-3 py-3 font-bold">신청자</th>}
            {inbox && <th className="px-3 py-3 font-bold">담당</th>}
            <th className="px-3 py-3 font-bold">접수일</th>
            <th className="px-3 py-3 font-bold">상태</th>
          </tr>
        </thead>
        <tbody>
          {items.length === 0 && <tr><td colSpan={inbox ? 6 : 4} className="px-3 py-10 text-center text-[#464c53]">{empty}</td></tr>}
          {items.map((r) => (
            <tr key={r.id} className="border-b border-[#e6e8ea]">
              <td className="px-3 py-3"><Link href={requestHref(r.id)} className="font-mono text-[13px] font-bold text-[#063a74] hover:underline">{r.req_code}</Link></td>
              <td className="px-3 py-3">
                <Link href={requestHref(r.id)} className="font-bold hover:underline">{r.title}</Link>
                <span className="block text-xs text-[#464c53]">{typeLabel(r.req_type)}{r.owner_dept && ` · ${r.owner_dept}`}</span>
              </td>
              {inbox && <td className="px-3 py-3">{r.requester_name ?? r.requester}{r.requester_dept && <span className="block text-xs text-[#464c53]">{r.requester_dept}</span>}</td>}
              {inbox && <td className="px-3 py-3">{r.assignee ?? <span className="text-[#8a949e]">미지정</span>}</td>}
              <td className="px-3 py-3 whitespace-nowrap text-[#33363d]">{ymd(r.created_at)}</td>
              <td className="px-3 py-3"><StatusBadge status={r.status} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function reportTitle(r: ReportItem): string {
  const first = (r.content_plain ?? "").split("\n")[0]?.trim()
  return first || "(내용 없음)"
}

/** 오류 신고 · 개선 요청 표(댓글 신고). canHandle 이면 처리 단추로 상태 대화상자를 연다. */
export function ReportTable({ items, empty, owner, canHandle, onChanged }: {
  items: ReportItem[]
  empty: string
  owner?: boolean
  canHandle?: boolean
  onChanged?: () => void
}) {
  const [editing, setEditing] = useState<ReportItem | null>(null)
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full min-w-[720px] border-t-2 border-[#1e2124] text-sm">
        <thead className="bg-[#f4f5f6] text-left">
          <tr>
            <th className="px-3 py-3 font-bold">구분</th>
            <th className="px-3 py-3 font-bold">내용</th>
            <th className="px-3 py-3 font-bold">대상 데이터</th>
            {owner && <th className="px-3 py-3 font-bold">신고자</th>}
            <th className="px-3 py-3 font-bold">접수일 · 기한</th>
            <th className="px-3 py-3 font-bold">상태</th>
            {canHandle && <th className="px-3 py-3 font-bold"><span className="sr-only">처리</span></th>}
          </tr>
        </thead>
        <tbody>
          {items.length === 0 && <tr><td colSpan={5 + (owner ? 1 : 0) + (canHandle ? 1 : 0)} className="px-3 py-10 text-center text-[#464c53]">{empty}</td></tr>}
          {items.map((r) => (
            <tr key={r.id} className="border-b border-[#e6e8ea]">
              <td className="px-3 py-3 whitespace-nowrap">{r.category === "bug" ? "오류 신고" : "개선 요청"}</td>
              <td className="max-w-[360px] px-3 py-3">
                <Link href={reportHref(r.entity_id, r.id)} className="line-clamp-2 font-bold hover:underline">{reportTitle(r)}</Link>
                {r.resolution && <span className="mt-0.5 block truncate text-xs text-[#464c53]">처리: {r.resolution}</span>}
              </td>
              <td className="px-3 py-3">
                {r.entity_name ? <Link href={hubDatasetHref(Number(r.entity_id))} className="hover:underline">{r.entity_name}</Link> : <span className="text-[#8a949e]">(삭제된 데이터셋)</span>}
              </td>
              {owner && <td className="px-3 py-3">{r.author_name}</td>}
              <td className="px-3 py-3 whitespace-nowrap text-[#33363d]">
                {ymd(r.created_at)}
                <DueText status={r.status} dueAt={r.due_at} resolvedAt={r.resolved_at} overdue={r.overdue} className="block" />
              </td>
              <td className="px-3 py-3"><ReportBadge status={r.status} /></td>
              {canHandle && (
                <td className="px-3 py-3 text-right">
                  {r.can_handle && <button type="button" onClick={() => setEditing(r)} className={SECONDARY_BTN}>처리</button>}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {canHandle && (
        <ReportStatusDialog report={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); onChanged?.() }} />
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------- 상세(제공 요청)

function InfoRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid border-b border-[#e6e8ea] md:grid-cols-[160px_1fr]">
      <dt className="bg-[#f4f5f6] px-4 py-3 text-sm font-bold">{label}</dt>
      <dd className="px-4 py-3 text-[15px]">{children}</dd>
    </div>
  )
}

export function RequestDetailView({ id }: { id: number }) {
  const [d, setD] = useState<RequestDetail | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    fetchRequest(id).then(setD).catch((e) => setError(errorMessage(e) ?? "요청을 불러오지 못했습니다."))
  }, [id])
  useEffect(load, [load])

  if (error) return <ErrorBox message={error} />
  if (!d) return <LoadingBox />

  return (
    <div className="mx-auto max-w-[1060px]">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <span className="font-mono text-sm font-bold text-[#063a74]">{d.req_code}</span>
        <span className="rounded bg-[#eef0f2] px-2 py-0.5 text-xs font-bold text-[#33363d]">데이터 제공 요청 · {typeLabel(d.req_type)}</span>
        <StatusBadge status={d.status} />
      </div>
      <h2 className="mb-6 text-[26px] font-extrabold leading-snug">{d.title}</h2>

      <dl className="mb-8 border-t-2 border-[#1e2124]">
        <InfoRow label="이용 목적">{purposeLabel(d.purpose)}</InfoRow>
        {d.owner_dept && <InfoRow label="소유 부서">{d.owner_dept}</InfoRow>}
        {(d.period_from || d.period_to) && <InfoRow label="희망 이용 기간">{d.period_from ?? ""} ~ {d.period_to ?? ""}</InfoRow>}
        <InfoRow label="신청자">{d.requester_name ?? d.requester}{d.requester_dept && ` · ${d.requester_dept}`} · {ymd(d.created_at)}</InfoRow>
        <InfoRow label="처리 담당">{d.assignee ?? <span className="text-[#464c53]">배정 전 — 요청 관리자가 담당을 정합니다</span>}</InfoRow>
        {d.result_dataset_id && (
          <InfoRow label="등록된 데이터">
            <Link href={hubDatasetHref(d.result_dataset_id)} className="font-bold text-[#063a74] hover:underline">{d.result_dataset_name ?? `데이터셋 #${d.result_dataset_id}`}</Link>
            <span className="ml-2 text-[13px] text-[#464c53]">— 상세에서 [이용 신청]으로 권한을 받으세요</span>
          </InfoRow>
        )}
      </dl>

      <section className="mb-10">
        <h3 className="mb-3 text-lg font-bold">상세 내용</h3>
        <div className="rounded-lg border border-[#e6e8ea] px-5 py-4"><BoardContent html={d.content} /></div>
      </section>

      <section className="mb-10">
        <h3 className="mb-3 text-lg font-bold">처리 기록</h3>
        <ol className="flex flex-col gap-3 border-l-2 border-[#cdd1d5] pl-5">
          {d.events.map((e) => (
            <li key={e.id} className="relative">
              <span className="absolute -left-[27px] top-1.5 size-3 rounded-full border-2 border-white bg-[#063a74]" aria-hidden />
              <p className="text-sm">
                <b>{eventTitle(e)}</b>
                <span className="ml-2 text-[#464c53]">{e.actor_name ?? e.actor} · {e.created_at ? new Date(e.created_at).toLocaleString("ko-KR") : ""}</span>
              </p>
              {e.body && e.kind !== "ASSIGN" && <div className="mt-1.5 rounded-md bg-[#f4f5f6] px-4 py-3"><BoardContent html={e.body} /></div>}
            </li>
          ))}
        </ol>
      </section>

      <RequestActions d={d} onChange={setD} />

      <div className="mt-12 flex justify-center gap-2">
        <Link href={MY_TICKETS_PATH} className={SECONDARY_BTN}>내 요청 · 신고</Link>
        <Link href={`${SUPPORT_PATH}?tab=provide`} className={SECONDARY_BTN}>지원센터로</Link>
      </div>
    </div>
  )
}

const STATUS_HELP: Record<HandlerStatus, string> = {
  IN_REVIEW: "내용을 보고 있다고 알립니다",
  IN_PROGRESS: "등록 · 제공 작업을 시작했다고 알립니다",
  DONE: "등록 · 제공을 끝냈다고 알립니다(답변 필수)",
  REJECTED: "제공할 수 없는 이유를 알립니다(답변 필수)",
}

/** 역할별 동작 — 처리 · 담당 지정 · 의견 · 취소 · 재검토 요청. */
function RequestActions({ d, onChange }: { d: RequestDetail; onChange: (d: RequestDetail) => void }) {
  const askConfirm = useConfirm()
  const [busy, setBusy] = useState(false)
  const [editorKey, setEditorKey] = useState(0)
  const [body, setBody] = useState("")
  const [status, setStatus] = useState<HandlerStatus>(nextStatuses(d.status)[0]!)
  const [result, setResult] = useState<PickedDataset | null>(null)
  const [assignee, setAssignee] = useState(d.assignee ?? "")
  const [reopening, setReopening] = useState(false)

  const run = async (fn: () => Promise<RequestDetail>, ok: string, fail: string) => {
    setBusy(true)
    try {
      const next = await fn()
      onChange(next)
      setBody("")
      setEditorKey((k) => k + 1)
      setReopening(false)
      setStatus(nextStatuses(next.status)[0]!)
      notifySuccess(ok)
    } catch (e) {
      notifyError(e, fail)
    } finally {
      setBusy(false)
    }
  }

  const blank = isBlankHtml(body)
  const needsAnswer = status === "DONE" || status === "REJECTED"
  const showBox = d.can_handle || d.can_comment || d.can_cancel || d.can_reopen
  if (!showBox && !d.can_assign) return null

  return (
    <div className="flex flex-col gap-6">
      {d.can_assign && (
        <section className="rounded-xl border border-[#cdd1d5] px-5 py-4">
          <h3 className="mb-2 font-bold">담당자 지정</h3>
          <div className="flex flex-wrap items-center gap-2">
            <input value={assignee} onChange={(e) => setAssignee(e.target.value)} placeholder="사용자 아이디" aria-label="담당자 아이디" className={`${INPUT} max-w-[260px]`} />
            <button type="button" disabled={busy} className={SECONDARY_BTN}
              onClick={() => run(() => assignRequest(d.id, assignee.trim() || null), assignee.trim() ? "담당자를 지정했습니다." : "담당 지정을 풀었습니다.", "담당자를 지정하지 못했습니다.")}>
              지정
            </button>
            <span className="text-[13px] text-[#464c53]">지정된 사람에게 알림이 가고, 그 사람의 내 데이터 관리 › 받은 요청 · 신고에 보입니다.</span>
          </div>
        </section>
      )}

      {showBox && (
        <section className="rounded-xl border border-[#cdd1d5] px-5 py-4">
          <h3 className="mb-3 font-bold">{d.can_handle ? "처리 · 답변" : reopening ? "재검토 요청" : "의견 남기기"}</h3>
          {d.can_handle && (
            <div role="radiogroup" aria-label="바꿀 상태" className="mb-3 flex flex-wrap gap-x-5 gap-y-2">
              {nextStatuses(d.status).map((s) => (
                <label key={s} title={STATUS_HELP[s]} className="flex cursor-pointer items-center gap-1.5 text-[15px]">
                  <input type="radio" name="next-status" checked={status === s} onChange={() => setStatus(s)} className="size-4 accent-[#063a74]" />
                  {requestStatusLabel(s)}
                </label>
              ))}
            </div>
          )}
          {d.can_handle && status === "DONE" && (
            <div className="mb-3">
              <p className="mb-1.5 text-sm font-bold">등록한 데이터셋(선택) — 신청자에게 바로가기가 보입니다</p>
              <DatasetPicker value={result} onChange={setResult} />
            </div>
          )}
          {(d.can_comment || d.can_handle) && (
            <BoardEditor key={editorKey} onChange={setBody}
              placeholder={d.can_handle ? "신청자에게 보낼 답변 · 진행 상황을 적어 주세요" : reopening ? "다시 검토가 필요한 이유를 적어 주세요" : "추가로 알릴 내용을 적어 주세요"} />
          )}
          <div className="mt-3 flex flex-wrap justify-end gap-2">
            {d.can_cancel && (
              <button type="button" disabled={busy} className={SECONDARY_BTN} onClick={async () => {
                if (!(await askConfirm({ title: "요청 취소", description: `${d.req_code} 을(를) 취소합니다. 되돌릴 수 없습니다.`, confirmText: "취소하기", destructive: true }))) return
                await run(() => cancelRequest(d.id), "취소했습니다.", "취소하지 못했습니다.")
              }}>
                요청 취소
              </button>
            )}
            {d.can_reopen && !reopening && (
              <button type="button" disabled={busy} className={SECONDARY_BTN} onClick={() => setReopening(true)}>
                재검토 요청{d.reopen_until && ` (${ymd(d.reopen_until)}까지)`}
              </button>
            )}
            {reopening ? (
              <button type="button" disabled={busy || blank} className={PRIMARY_BTN}
                onClick={() => run(() => reopenRequest(d.id, body), "재검토를 요청했습니다.", "재검토를 요청하지 못했습니다.")}>
                재검토 요청 보내기
              </button>
            ) : d.can_comment && (
              <button type="button" disabled={busy || blank} className={d.can_handle ? SECONDARY_BTN : PRIMARY_BTN}
                onClick={() => run(() => commentRequest(d.id, body), "의견을 남겼습니다.", "의견을 남기지 못했습니다.")}>
                {d.can_handle ? "의견만 남기기" : "의견 남기기"}
              </button>
            )}
            {d.can_handle && !reopening && (
              <button type="button" disabled={busy || (needsAnswer && blank)} className={PRIMARY_BTN}
                onClick={() => run(() => changeRequestStatus(d.id, status, blank ? null : body, status === "DONE" ? result?.id : null),
                  `${requestStatusLabel(status)}(으)로 바꿨습니다.`, "상태를 바꾸지 못했습니다.")}>
                {requestStatusLabel(status)}(으)로 변경
              </button>
            )}
          </div>
        </section>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------- 지원센터 아래 "내 신청 내역"

/** 최근 3건 — 제공 요청은 /support, 오류 신고는 댓글 신고(mine=reported). */
export function RecentMine({ kind }: { kind: "provide" | "issue" }) {
  const [provide, setProvide] = useState<RequestItem[] | null>(null)
  const [reports, setReports] = useState<ReportItem[] | null>(null)
  useEffect(() => {
    let alive = true
    if (kind === "provide") {
      listRequests({ scope: "mine", page_size: 3 }).then((p) => alive && setProvide(p.items)).catch(() => alive && setProvide([]))
    } else {
      fetchReports({ state: "all", mine: "reported", pageSize: 3 })
        .then((p) => alive && setReports(p.items))
        .catch(() => alive && setReports([]))
    }
    return () => { alive = false }
  }, [kind])
  return (
    <section className="mt-14">
      <div className="mb-3 flex items-end justify-between">
        <h2 className="text-2xl font-extrabold">내 신청 내역</h2>
        <Link href={`${MY_TICKETS_PATH}?kind=${kind}`} className="text-sm text-[#464c53] hover:underline">마이페이지에서 전체 보기 ›</Link>
      </div>
      {kind === "provide"
        ? (!provide ? <LoadingBox /> : <ProvideTable items={provide} empty="제공 요청 내역이 없습니다." />)
        : (!reports ? <LoadingBox /> : <ReportTable items={reports} empty="신고 내역이 없습니다." />)}
    </section>
  )
}
