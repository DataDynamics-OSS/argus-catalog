"use client"

// Dataset 상세 페이지의 "변경 이력" 탭 — 데이터셋 스키마 스냅샷 목록과 ADD/DROP/MODIFY 변경 내역을 펼쳐 본다.
// 이름 변경 후보(TODO-DSET-001)는 추가 항목 아래에 보이고, 스키마 편집 권한이 있으면 [값 옮기기] · [무시]로 처리한다.

import { useCallback, useEffect, useState } from "react"
import { ChevronRight, History, Loader2, Minus, Plus, RefreshCw } from "lucide-react"

import { DetailSection } from "@/components/detail-section"
import { Button } from "@workspace/ui/components/button"

import {
  applyRenameCandidate,
  dismissRenameCandidate,
  fetchSchemaHistory,
  type SchemaSnapshot,
  type SchemaChangeEntry,
} from "@/features/datasets/api"
import { applyResultMessage, candidateStatusText, curatedSummary } from "@/features/datasets/rename-candidate"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

type SchemaHistoryTabProps = {
  datasetId: number
  /** 스키마 편집 권한(소유자 · 관리자 + datasets.schema-edit) — 이름 변경 후보 [값 옮기기] · [무시] */
  canEdit?: boolean
}

type CandidateActions = {
  datasetId: number
  snapshotId: number
  canEdit: boolean
  onChanged: () => void
}

function RenameCandidateLine({ change, actions }: { change: SchemaChangeEntry; actions: CandidateActions }) {
  const [busy, setBusy] = useState(false)
  const c = change.rename_candidate
  if (!c?.from) return null
  const summary = curatedSummary(c)
  const status = candidateStatusText(c)

  const run = async (kind: "apply" | "dismiss") => {
    setBusy(true)
    try {
      if (kind === "apply") {
        notifySuccess(applyResultMessage(await applyRenameCandidate(actions.datasetId, actions.snapshotId, change.field)))
      } else {
        await dismissRenameCandidate(actions.datasetId, actions.snapshotId, change.field)
        notifySuccess("이름 변경 후보를 닫았습니다.")
      }
      actions.onChanged()
    } catch (e) {
      notifyError(e, kind === "apply" ? "값을 옮기지 못했습니다." : "이름 변경 후보를 닫지 못했습니다.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="pl-8 flex flex-wrap items-center gap-2 px-2 pb-1 text-sm">
      <span className="font-semibold text-blue-600">이름 변경 후보</span>
      <span>
        <span className="line-through text-muted-foreground">{c.from}</span> &rarr; <span>{change.field}</span>
      </span>
      {summary && <span className="text-muted-foreground">옮길 값: {summary}</span>}
      {status ? (
        <span className="text-muted-foreground">— {status}</span>
      ) : actions.canEdit ? (
        <>
          <Button size="sm" variant="outline" className="h-7" disabled={busy} onClick={() => run("apply")}>
            값 옮기기
          </Button>
          <Button size="sm" variant="ghost" className="h-7" disabled={busy} onClick={() => run("dismiss")}>
            무시
          </Button>
        </>
      ) : null}
    </div>
  )
}

function formatDate(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, "0")
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
    `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  )
}

function ChangeTypeBadge({ type }: { type: string }) {
  if (type === "ADD") {
    return (
      <span className="inline-flex items-center gap-0.5 text-sm font-semibold text-green-600">
        <Plus className="h-3.5 w-3.5" /> 추가
      </span>
    )
  }
  if (type === "DROP") {
    return (
      <span className="inline-flex items-center gap-0.5 text-sm font-semibold text-red-500">
        <Minus className="h-3.5 w-3.5" /> 삭제
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-0.5 text-sm font-semibold text-orange-500">
      <RefreshCw className="h-3.5 w-3.5" /> 변경
    </span>
  )
}

function ChangeDetail({ change, actions }: { change: SchemaChangeEntry; actions: CandidateActions }) {
  // 본문/값 모두 text-sm 으로 키우고 monospace 는 유지 (key=value 정렬 가독성).
  return (
    <>
    <div className="flex items-start gap-3 py-1 px-2 text-sm font-[family-name:var(--font-d2coding)]">
      <ChangeTypeBadge type={change.type} />
      <span className="font-medium min-w-[120px]">{change.field}</span>
      <div className="flex-1">
        {change.type === "ADD" && change.after && (
          <span className="text-green-600">
            {Object.entries(change.after).map(([k, v]) => `${k}=${v}`).join(", ")}
          </span>
        )}
        {change.type === "DROP" && change.before && (
          <span className="text-red-500 line-through">
            {Object.entries(change.before).map(([k, v]) => `${k}=${v}`).join(", ")}
          </span>
        )}
        {change.type === "MODIFY" && (
          <div className="flex gap-2">
            {change.before && (
              <span className="text-red-500 line-through">
                {Object.entries(change.before).map(([k, v]) => `${k}=${v}`).join(", ")}
              </span>
            )}
            <span >&rarr;</span>
            {change.after && (
              <span className="text-green-600">
                {Object.entries(change.after).map(([k, v]) => `${k}=${v}`).join(", ")}
              </span>
            )}
          </div>
        )}
      </div>
    </div>
    {change.type === "ADD" && change.rename_candidate?.from && (
      <RenameCandidateLine change={change} actions={actions} />
    )}
    </>
  )
}

function SnapshotRow({ snapshot, actions }: { snapshot: SchemaSnapshot; actions: Omit<CandidateActions, "snapshotId"> }) {
  const [open, setOpen] = useState(false)

  return (
    <>
      <tr
        className="hover:bg-muted/30 cursor-pointer"
        onClick={() => setOpen(!open)}
      >
        <td className="px-3 py-2 text-sm whitespace-nowrap">
          <div className="flex items-center gap-1.5">
            <ChevronRight
              className={`h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform ${open ? "rotate-90" : ""}`}
            />
            <span className="font-[family-name:var(--font-d2coding)]">
              {formatDate(snapshot.synced_at)}
            </span>
          </div>
        </td>
        <td className="px-3 py-2 text-sm text-center">{snapshot.field_count}</td>
        <td className="px-3 py-2 text-sm">{snapshot.change_summary || "-"}</td>
        <td className="px-3 py-2 text-sm text-center">
          {snapshot.changes.length}
        </td>
      </tr>
      {open && snapshot.changes.length > 0 && (
        <tr>
          <td colSpan={4} className="p-0">
            <div className="border-t border-b bg-muted/10 py-1">
              {snapshot.changes.map((c, i) => (
                <ChangeDetail key={`${c.field}-${i}`} change={c} actions={{ ...actions, snapshotId: snapshot.id }} />
              ))}
            </div>
          </td>
        </tr>
      )}
      {open && snapshot.changes.length === 0 && (
        <tr>
          <td colSpan={4} className="p-0">
            <div className="border-t border-b bg-muted/10 py-2 px-3">
              <p className="text-xs text-muted-foreground">최초 동기화 — 비교할 이전 상태 없음</p>
            </div>
          </td>
        </tr>
      )}
    </>
  )
}

export function SchemaHistoryTab({ datasetId, canEdit = false }: SchemaHistoryTabProps) {
  const [snapshots, setSnapshots] = useState<SchemaSnapshot[]>([])
  const [total, setTotal] = useState(0)
  const [isLoading, setIsLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setIsLoading(true)
    setLoadError(null)
    try {
      const data = await fetchSchemaHistory(datasetId, 1, 20)
      setSnapshots(data.items)
      setTotal(data.total)
    } catch (err) {
      console.error("Failed to load schema history", { datasetId, err })
      setLoadError(errorMessage(err) ?? "")
      setSnapshots([])
      setTotal(0)
    } finally {
      setIsLoading(false)
    }
  }, [datasetId])

  useEffect(() => {
    load()
  }, [load])

  return (
    <DetailSection
      title="스키마 변경 이력"
      icon={<History />}
      description="최근 20개의 스냅샷만 보관됩니다."
      actions={<span className="text-xs">{snapshots.length} / {total} 스냅샷</span>}
    >
        {isLoading ? (
          <div className="flex items-center justify-center py-8">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : loadError !== null ? (
          <div className="py-8 text-center text-sm">
            <p className="text-destructive">스키마 변경 이력을 불러오지 못했습니다.</p>
            {loadError && <p className="mt-1 text-xs">{loadError}</p>}
          </div>
        ) : snapshots.length === 0 ? (
          <p className="text-sm text-muted-foreground text-center py-8">
            스키마 변경 이력이 없습니다. 동기화를 실행하면 변경 추적이 시작됩니다.
          </p>
        ) : (
          <div className="border rounded overflow-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/60">
                <tr>
                  <th className="px-3 py-2 text-left font-semibold">동기화 시각</th>
                  <th className="px-3 py-2 text-center font-semibold w-[80px]">필드</th>
                  <th className="px-3 py-2 text-left font-semibold">변경 내역</th>
                  <th className="px-3 py-2 text-center font-semibold w-[80px]">건수</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {snapshots.map((snap) => (
                  <SnapshotRow key={snap.id} snapshot={snap} actions={{ datasetId, canEdit, onChanged: load }} />
                ))}
              </tbody>
            </table>
          </div>
        )}
    </DetailSection>
  )
}
