"use client"

/**
 * 내 결재함의 "이용 신청" 묶음(TODO-083) — 지금 내가 결재할 차례인 데이터셋 이용 신청.
 * 승인 · 조건부 승인(기간 단축 · 수준 낮춤) · 반려(사유 필수). 결정은 Temporal 신호라 잠시 뒤 목록을 다시 읽는다.
 */

import { useState } from "react"
import Link from "next/link"
import { CheckCircle2, Clock } from "lucide-react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@workspace/ui/components/dialog"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import { interactiveBoxClass } from "@/components/card-hover"
import { usePrompt } from "@/components/confirm-provider"
import { datasetHref as consoleDatasetHref } from "@/features/datasets/links"
import { notifyError } from "@/lib/notify"
import {
  ACCESS_LEVEL_LABEL, ACCESS_USAGE_LABEL, decideAccessRequest,
  type AccessDecision, type AccessLevel, type AccessRequest,
} from "./api"

const LEVEL_ORDER: AccessLevel[] = ["READ_MASKED", "READ", "EXPORT"]

function fmtDate(s?: string | null): string {
  if (!s) return "—"
  const d = new Date(s)
  if (Number.isNaN(d.getTime())) return "—"
  const p = (n: number) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

/** 기한이 지났는지 — 지연 강조용 */
function isOverdue(due?: string | null): boolean {
  if (!due) return false
  const t = new Date(due).getTime()
  return !Number.isNaN(t) && t < Date.now()
}

/**
 * 받은 이용 신청 결재 목록. `datasetHref` 는 데이터셋 이름 링크 — 관리 콘솔은 콘솔 상세(기본값),
 * 사용자 포털은 포털 상세를 넘겨 지금 화면 안에 머문다(TODO-UI-027).
 */
export function AccessInboxSection({ items, onChanged, datasetHref = consoleDatasetHref }: {
  items: AccessRequest[]
  onChanged: () => Promise<void> | void
  datasetHref?: (id: number) => string
}) {
  const askInput = usePrompt()
  const [busyId, setBusyId] = useState<number | null>(null)
  const [cond, setCond] = useState<AccessRequest | null>(null)
  const [condUntil, setCondUntil] = useState("")
  const [condLevel, setCondLevel] = useState<AccessLevel>("READ")

  async function decide(r: AccessRequest, body: AccessDecision) {
    setBusyId(r.id)
    try {
      await decideAccessRequest(r.id, body)
      await new Promise((ok) => setTimeout(ok, 600))   // 워크플로 신호 반영 대기
      await onChanged()
    } catch (e) {
      notifyError(e, "결재를 처리하지 못했습니다.")
    } finally {
      setBusyId(null)
    }
  }

  async function reject(r: AccessRequest) {
    const reason = await askInput({
      title: "이용 신청 반려", label: "반려 사유", required: true, multiline: true, maxLength: 1000,
      placeholder: "신청자에게 전달할 사유를 적어 주세요.", confirmText: "반려", destructive: true,
    })
    if (reason === null) return
    await decide(r, { decision: "REJECTED", comment: reason.trim() })
  }

  function openConditional(r: AccessRequest) {
    setCond(r)
    setCondUntil(r.valid_until)
    setCondLevel(r.access_level)
  }

  async function submitConditional() {
    if (!cond) return
    const conditions: { valid_until?: string; access_level?: AccessLevel } = {}
    if (condUntil && condUntil !== cond.valid_until) conditions.valid_until = condUntil
    if (condLevel !== cond.access_level) conditions.access_level = condLevel
    const r = cond
    setCond(null)
    await decide(r, { decision: "CONDITIONAL", conditions })
  }

  if (items.length === 0) return null

  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-semibold">데이터셋 이용 신청 {items.length}건</h2>
      {items.map((r) => {
        const step = r.steps.find((s) => s.step_order === r.current_step)
        const overdue = isOverdue(step?.due_at)
        const busy = busyId === r.id
        return (
          <div key={r.id} className={`flex flex-col gap-2 rounded-lg border p-3 sm:flex-row sm:items-center sm:justify-between ${interactiveBoxClass}`}>
            <div className="flex flex-1 flex-col gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs">{r.req_code}</span>
                <Badge variant="outline">이용 신청</Badge>
                {r.dataset_name ? (
                  <Link href={datasetHref(r.dataset_id)} className="font-medium hover:underline">{r.dataset_name}</Link>
                ) : <span className="font-medium">(삭제된 데이터셋)</span>}
                <Badge variant="secondary">{ACCESS_LEVEL_LABEL[r.access_level]}</Badge>
                {r.sensitivity_snapshot && <Badge variant="outline">{r.sensitivity_snapshot}</Badge>}
              </div>
              <p className="text-sm">{r.purpose}</p>
              <div className="flex flex-wrap items-center gap-3 text-xs">
                <span>신청자: {r.requester}{r.requester_department ? ` (${r.requester_department})` : ""}</span>
                <span>사용 방식: {ACCESS_USAGE_LABEL[r.usage]}</span>
                <span>기간: {r.valid_from} ~ {r.valid_until}</span>
                <span>범위: {r.columns ? `${r.columns.length}개 컬럼` : "전체"}</span>
                {step && <span>{r.current_step}/{r.steps.length}단계 · {step.role_label}</span>}
                <span className={overdue ? "font-medium text-rose-600" : ""}>
                  <Clock className="mr-0.5 inline h-3 w-3" />기한: {fmtDate(step?.due_at)}{overdue ? " (지연)" : ""}
                </span>
              </div>
            </div>
            <div className="flex shrink-0 gap-1">
              <Button size="sm" variant="outline" disabled={busy} onClick={() => decide(r, { decision: "APPROVED" })}>
                <CheckCircle2 className="mr-1 h-4 w-4" /> 승인
              </Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => openConditional(r)}>조건부 승인</Button>
              <Button size="sm" variant="destructive" disabled={busy} onClick={() => reject(r)}>반려</Button>
            </div>
          </div>
        )
      })}

      <Dialog open={!!cond} onOpenChange={(o) => !o && setCond(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>조건부 승인</DialogTitle>
            <DialogDescription>기간을 줄이거나 접근 수준을 낮춰 승인합니다. 신청자에게 바뀐 조건이 알려집니다.</DialogDescription>
          </DialogHeader>
          {cond && (
            <div className="flex flex-col gap-3">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="cond-until">종료일 (신청: {cond.valid_until})</Label>
                <Input id="cond-until" type="date" value={condUntil} min={cond.valid_from} max={cond.valid_until}
                  onChange={(e) => setCondUntil(e.target.value)} />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="cond-level">접근 수준 (신청: {ACCESS_LEVEL_LABEL[cond.access_level]})</Label>
                <select id="cond-level" value={condLevel} onChange={(e) => setCondLevel(e.target.value as AccessLevel)}
                  className="h-9 rounded-md border bg-background px-2 text-sm">
                  {LEVEL_ORDER.slice(0, LEVEL_ORDER.indexOf(cond.access_level) + 1).map((l) => (
                    <option key={l} value={l}>{ACCESS_LEVEL_LABEL[l]}</option>
                  ))}
                </select>
              </div>
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setCond(null)}>닫기</Button>
            <Button
              onClick={() => void submitConditional()}
              disabled={!cond || (condUntil === cond.valid_until && condLevel === cond.access_level) || !condUntil}
            >
              조건부 승인
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
