"use client"

import Link from "next/link"
import { useParams } from "next/navigation"
import { useCallback, useEffect, useState } from "react"
import { Check, Circle, Clock, X } from "lucide-react"

import { usePrompt } from "@/components/confirm-provider"
import {
  ACCESS_LEVEL_LABEL, ACCESS_STATUS_LABEL, ACCESS_USAGE_LABEL, cancelAccessRequest, getAccessRequest,
  type AccessRequest, type AccessStep,
} from "@/features/access/api"
import {
  canRenew, GRANT_STATUS_CLASS, GRANT_STATUS_LABEL, HUB_MY_REQUESTS, REQUEST_STATUS_CLASS, requestFormHref,
  STEP_DECISION_LABEL,
} from "@/features/access/labels"
import { MyTitle } from "@/features/access/my-title"
import { hubDatasetHref, ymd } from "@/features/hub/format"
import { errorMessage, notifyError } from "@/lib/notify"

function dt(s?: string | null): string {
  if (!s) return ""
  const d = new Date(s)
  if (Number.isNaN(d.getTime())) return ""
  const p = (n: number) => String(n).padStart(2, "0")
  return `${ymd(d)} ${p(d.getHours())}:${p(d.getMinutes())}`
}

/** 마이페이지 · 이용 신청 상세 — 단계 타임라인, 취소, 연장(알림 링크 /portal/my/requests/{id}). */
export default function MyRequestDetailPage() {
  const params = useParams<{ id: string }>()
  const id = Number(params?.id)
  const askInput = usePrompt()
  const [req, setReq] = useState<AccessRequest | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setReq(await getAccessRequest(id))
    } catch (e) {
      setError(errorMessage(e) ?? "이용 신청을 불러오지 못했습니다.")
    }
  }, [id])

  useEffect(() => {
    if (Number.isInteger(id)) void load()
  }, [id, load])

  async function cancel() {
    if (!req) return
    const reason = await askInput({
      title: "이용 신청 취소", label: "취소 사유 (선택)", multiline: true, maxLength: 1000, confirmText: "신청 취소", destructive: true,
    })
    if (reason === null) return
    setBusy(true)
    try {
      await cancelAccessRequest(req.id, reason.trim() || undefined)
      await new Promise((ok) => setTimeout(ok, 600))   // 워크플로 신호 반영 대기
      await load()
    } catch (e) {
      notifyError(e, "이용 신청을 취소하지 못했습니다.")
    } finally {
      setBusy(false)
    }
  }

  if (error) return <><MyTitle trail={["이용 신청 현황", "상세"]} title="이용 신청 상세" /><p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">{error}</p></>
  if (!req) return <><MyTitle trail={["이용 신청 현황", "상세"]} title="이용 신청 상세" /><p className="py-10 text-center text-sm text-[#464c53]">불러오는 중…</p></>

  const open = req.status === "SUBMITTED" || req.status === "APPROVING"
  const grant = req.grant
  const rows: [string, React.ReactNode][] = [
    ["신청번호", <span key="c" className="font-mono">{req.req_code}</span>],
    ["데이터셋", <Link key="d" href={hubDatasetHref(req.dataset_id)} className="font-bold underline">{req.dataset_name ?? "(삭제된 데이터셋)"}</Link>],
    ["접근 수준", ACCESS_LEVEL_LABEL[req.access_level]],
    ["사용 방식", ACCESS_USAGE_LABEL[req.usage]],
    ["이용 범위", req.columns ? req.columns.join(", ") : "전체 컬럼"],
    ["이용 기간", `${req.valid_from} ~ ${req.valid_until}`],
    ["사용 시스템", req.consumer_system ?? "—"],
    ["민감도(신청 시)", req.sensitivity_snapshot ?? "—"],
    ["신청일", dt(req.created_at)],
    ["이용 목적", <span key="p" className="whitespace-pre-wrap">{req.purpose}</span>],
  ]

  return (
    <>
      <MyTitle trail={["이용 신청 현황", req.req_code]} title={<>이용 신청 상세 <span className={`ml-2 rounded px-2.5 py-1 align-middle text-sm font-bold ${REQUEST_STATUS_CLASS[req.status]}`}>{ACCESS_STATUS_LABEL[req.status]}</span></>}>
        <div className="flex gap-2">
          {open && (
            <button type="button" disabled={busy} onClick={() => void cancel()}
              className="cursor-pointer rounded-md border border-[#8f1d1d] px-4 py-2.5 text-sm font-bold text-[#8f1d1d] disabled:opacity-40">신청 취소</button>
          )}
          {(req.status === "REJECTED" || req.status === "CANCELLED") && (
            <Link href={requestFormHref(req.dataset_id)} className="rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">다시 신청</Link>
          )}
          {grant && canRenew(grant) && (
            <Link href={requestFormHref(req.dataset_id, grant.id)} className="rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">연장 신청</Link>
          )}
        </div>
      </MyTitle>

      <h2 className="mb-3 text-xl font-extrabold">결재 진행</h2>
      {req.steps.length === 0 ? (
        <p className="mb-8 rounded-xl border border-[#cdd1d5] px-6 py-5 text-[15px]">결재 없이 처리된 신청입니다(자동 승인).</p>
      ) : (
        <ol className="mb-8 flex flex-col">
          {req.steps.map((s) => <StepItem key={s.step_order} s={s} current={req.current_step === s.step_order} />)}
        </ol>
      )}

      {grant && (
        <>
          <h2 className="mb-3 text-xl font-extrabold">이용 권한</h2>
          <div className="mb-8 flex flex-wrap items-center gap-4 rounded-xl bg-[#f4f5f6] px-6 py-5 text-[15px]">
            <span className={`rounded px-2.5 py-1 text-sm font-bold ${GRANT_STATUS_CLASS[grant.status]}`}>{GRANT_STATUS_LABEL[grant.status]}</span>
            <span>{ACCESS_LEVEL_LABEL[grant.access_level]} · {grant.valid_from} ~ {grant.valid_until}</span>
            {grant.status === "PENDING_FULFILLMENT" && <span className="text-[#464c53]">담당자가 원천 시스템 권한을 준비하고 있습니다.</span>}
            {grant.fulfillment_note && <span className="text-[#464c53]">이행 메모: {grant.fulfillment_note}</span>}
          </div>
        </>
      )}

      <h2 className="mb-3 text-xl font-extrabold">신청 내용</h2>
      <dl className="grid grid-cols-1 border-t-2 border-[#1e2124] md:grid-cols-2">
        {rows.map(([k, v]) => (
          <div key={k} className={`grid grid-cols-[140px_1fr] border-b border-[#e6e8ea] text-sm ${k === "이용 목적" ? "md:col-span-2" : ""}`}>
            <dt className="bg-[#f4f5f6] px-4 py-3 font-bold">{k}</dt>
            <dd className="break-all px-4 py-3">{v}</dd>
          </div>
        ))}
      </dl>
      {req.excluded_approvers.length > 0 && (
        <p className="mt-3 text-[13px] text-[#464c53]">결재 후보에서 빠진 사람: {req.excluded_approvers.map((x) => `${x.name}(${x.reason})`).join(", ")}</p>
      )}
      <div className="mt-10 flex justify-end">
        <Link href={HUB_MY_REQUESTS} className="rounded-md border border-[#cdd1d5] px-5 py-2.5 text-sm font-bold">목록으로</Link>
      </div>
    </>
  )
}

function StepItem({ s, current }: { s: AccessStep; current: boolean }) {
  const done = s.decision === "APPROVED" || s.decision === "CONDITIONAL"
  const bad = s.decision === "REJECTED" || s.decision === "TIMEOUT"
  const icon = done ? <Check className="size-4" aria-hidden /> : bad ? <X className="size-4" aria-hidden /> : current ? <Clock className="size-4" aria-hidden /> : <Circle className="size-3" aria-hidden />
  const color = done ? "bg-[#1b5e20] text-white" : bad ? "bg-[#8f1d1d] text-white" : current ? "bg-[#063a74] text-white" : "bg-[#e6e8ea] text-[#464c53]"
  return (
    <li className="relative flex gap-4 pb-5 pl-1 last:pb-0">
      <span className={`z-10 flex size-8 shrink-0 items-center justify-center rounded-full ${color}`}>{icon}</span>
      <div className="flex flex-col gap-1 text-[15px]">
        <span className="flex flex-wrap items-center gap-2">
          <b>{s.step_order}단계 · {s.role_label}</b>
          <span className="text-sm text-[#464c53]">{STEP_DECISION_LABEL[s.decision] ?? s.decision}{current ? " (결재 차례)" : ""}</span>
        </span>
        <span className="text-sm text-[#33363d]">
          {s.decided_by ? `${s.decided_by} · ${dt(s.decided_at)}` : `후보: ${s.candidates.join(", ")}`}
          {!s.decided_by && s.due_at ? ` · 기한 ${dt(s.due_at)}` : ""}
        </span>
        {s.comment && <span className="rounded bg-[#f4f5f6] px-3 py-2 text-sm">{s.comment}</span>}
        {s.conditions && (
          <span className="text-sm text-[#8a3b00]">
            조건: {[s.conditions.valid_until && `종료일 ${s.conditions.valid_until}`, s.conditions.access_level && `수준 ${ACCESS_LEVEL_LABEL[s.conditions.access_level]}`].filter(Boolean).join(" · ")}
          </span>
        )}
      </div>
    </li>
  )
}
