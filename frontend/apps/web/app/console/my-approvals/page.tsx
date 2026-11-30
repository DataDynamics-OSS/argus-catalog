"use client"

/**
 * 내 결재함 — 현재 사용자가 "지금 결재할 차례"인 변경 요청과 데이터셋 이용 신청(TODO-083)을 한곳에 모아 보여주고,
 * 목록에서 바로 승인/반려할 수 있는 인박스.
 *
 * 데이터는 서버가 결재자 기준으로 필터링한 GET /changes/inbox 를 사용한다
 * (현재 단계 결재자=나). 승인 · 반려는 포털 마이페이지와 같은 useChangeDecision(TODO-UI-027).
 */

import { useCallback, useEffect, useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { AlertTriangle, CheckCircle2, Clock, Inbox, RefreshCw } from "lucide-react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { DashboardHeader } from "@/components/dashboard-header"
import { type ChangeRequest, listMyInbox } from "@/features/change-mgmt/api"
import { isOverdue, myDueAt, useChangeDecision } from "@/features/change-mgmt/use-change-decision"
import {
  CHANGE_TYPE_LABEL,
  PriorityBadge,
  StatusBadge,
  useUserNames,
} from "@/features/change-mgmt/labels"
import { schemaChangeSummary } from "@/features/change-mgmt/schema-change"
import { listAccessInbox, type AccessRequest } from "@/features/access/api"
import { AccessInboxSection } from "@/features/access/access-inbox-section"
import { datasetHref } from "@/features/datasets/links"
import { interactiveBoxClass } from "@/components/card-hover"
import { useAuth } from "@/features/auth"
import { errorMessage } from "@/lib/notify"

function fmtDateTime(s?: string | null): string {
  if (!s) return "—"
  const d = new Date(s)
  if (Number.isNaN(d.getTime())) return "—"
  const pad = (n: number) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export default function MyApprovalsPage() {
  const router = useRouter()
  const { user } = useAuth()
  const me = user?.username
  const { approverLabel } = useUserNames()
  const [items, setItems] = useState<ChangeRequest[]>([])
  const [accessItems, setAccessItems] = useState<AccessRequest[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const reload = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      // 이용 신청 결재함은 따로 실패해도 변경 요청 목록은 보여 준다
      const [crs, access] = await Promise.all([listMyInbox(), listAccessInbox().catch(() => [] as AccessRequest[])])
      setItems(crs)
      setAccessItems(access)
    } catch (e) {
      setError(errorMessage(e) ?? "결재 인박스를 불러오지 못했습니다.")
    } finally {
      setLoading(false)
    }
  }, [])

  const { canApprove, busyId, decide: onDecide } = useChangeDecision(reload)

  useEffect(() => {
    void reload()
    // 결재 진행에 따라 인박스가 바뀌므로 주기적으로 갱신한다
    const t = setInterval(() => void reload(), 60_000)
    return () => clearInterval(t)
  }, [reload])

  return (
    <>
      <DashboardHeader title="내 결재함" />
      <div className="flex flex-1 flex-col gap-4 p-4">
        <div className="flex items-center justify-between">
          <p className="text-sm">
            지금 내가 결재할 차례인 변경 요청 {items.length}건 · 이용 신청 {accessItems.length}건
          </p>
          <Button variant="outline" size="sm" onClick={() => void reload()} disabled={loading}>
            <RefreshCw className={`mr-1 h-4 w-4 ${loading ? "animate-spin" : ""}`} /> 새로고침
          </Button>
        </div>

        {error && (
          <div className="flex items-center gap-2 rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-800">
            <AlertTriangle className="h-4 w-4" />
            {error}
          </div>
        )}

        <AccessInboxSection items={accessItems} onChanged={reload} />

        {accessItems.length > 0 && items.length > 0 && <h2 className="text-sm font-semibold">변경 요청 {items.length}건</h2>}
        {loading && items.length === 0 ? (
          <div className="text-sm text-muted-foreground">불러오는 중…</div>
        ) : items.length === 0 ? (
          <div className="flex flex-col items-center gap-2 rounded-md border border-dashed p-10 text-center text-sm text-muted-foreground">
            <Inbox className="h-8 w-8 opacity-40" />
            결재 대기 중인 변경 요청이 없습니다.
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            {items.map((cr) => {
              const due = myDueAt(cr, me)
              const overdue = isOverdue(due)
              const busy = busyId === cr.id
              const summary = schemaChangeSummary(cr.schema_after, cr.schema_before)
              return (
                <div
                  key={cr.id}
                  className={`flex flex-col gap-2 rounded-lg border p-3 sm:flex-row sm:items-center sm:justify-between ${interactiveBoxClass}`}
                >
                  <div className="flex flex-1 flex-col gap-1">
                  <button
                    type="button"
                    className="flex flex-1 flex-col gap-1 text-left"
                    onClick={() => router.push(`/console/changes/${cr.id}`)}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs">{cr.cr_code}</span>
                      <span className="font-medium">{cr.title}</span>
                      <StatusBadge status={cr.status} />
                      <Badge variant="outline">{CHANGE_TYPE_LABEL[cr.change_type]}</Badge>
                      <PriorityBadge priority={cr.priority} />
                    </div>
                    <div className="flex flex-wrap items-center gap-3 text-xs">
                      <span>요청자: {approverLabel(cr.requested_by)}</span>
                      <span className={overdue ? "font-medium text-rose-600" : ""}>
                        <Clock className="mr-0.5 inline h-3 w-3" />
                        기한: {fmtDateTime(due)}{overdue ? " (지연)" : ""}
                      </span>
                    </div>
                  </button>
                  {/* 무엇을 승인하는지 카드에서 바로 — 대상 데이터셋과 스키마 변경 요약(TODO-077) */}
                  <div className="flex flex-wrap items-center gap-3 text-xs">
                    <span >
                      데이터셋:{" "}
                      {cr.dataset_name ? (
                        <Link href={datasetHref(cr.dataset_id)} className="text-primary hover:underline">{cr.dataset_name}</Link>
                      ) : "(삭제된 데이터셋)"}
                    </span>
                    {summary ? (
                      <span className="flex items-center gap-1.5" title="스키마 변경 — 추가 / 수정 / 삭제 컬럼 수">
                        {summary.added > 0 && <span className="text-emerald-600 dark:text-emerald-400">+{summary.added}</span>}
                        {summary.modified > 0 && <span className="text-amber-600 dark:text-amber-400">~{summary.modified}</span>}
                        {summary.dropped > 0 && <span className="text-destructive">−{summary.dropped}</span>}
                        <span >컬럼</span>
                      </span>
                    ) : (
                      <span className="text-muted-foreground">스키마 변경 없음</span>
                    )}
                  </div>
                  </div>

                  <div className="flex shrink-0 gap-1">
                    {canApprove && (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={busy}
                          onClick={() => onDecide(cr, "APPROVED")}
                        >
                          <CheckCircle2 className="mr-1 h-4 w-4" /> 승인
                        </Button>
                        <Button
                          size="sm"
                          variant="destructive"
                          disabled={busy}
                          onClick={() => onDecide(cr, "REJECTED")}
                        >
                          반려
                        </Button>
                      </>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </>
  )
}
