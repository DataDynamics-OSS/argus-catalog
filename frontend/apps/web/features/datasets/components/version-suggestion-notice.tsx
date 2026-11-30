"use client"

/**
 * 데이터 버전 올림 제안 (TODO-096 남은 일 5) — 마지막 버전 이후 스키마가 크게 바뀌었으면(컬럼 삭제 · 타입 변경 · 기본키 변경)
 * 메타데이터 탭 위에 알리고, '버전 올리기'로 버전 · 버전 노트 칸을 채운다. 저장은 담당자가 — 자동으로 올리지 않는다.
 */

import { useEffect, useState } from "react"
import { GitCompareArrows } from "lucide-react"

import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import { Button } from "@workspace/ui/components/button"

import { fetchVersionSuggestion, type VersionSuggestion } from "../api"
import { CHANGE_KIND_LABELS, summarizeChanges } from "../version-suggestion"

export function VersionSuggestionNotice({
  datasetId,
  refreshKey,
  onApply,
}: {
  datasetId: number
  /** 바뀌면 다시 묻는다(저장 뒤 — 버전을 올리면 제안이 사라진다) */
  refreshKey?: string | number | null
  onApply: (s: VersionSuggestion) => void
}) {
  const [sug, setSug] = useState<VersionSuggestion | null>(null)

  useEffect(() => {
    let alive = true
    // 제안은 보조 정보 — 실패하면 조용히 숨긴다
    fetchVersionSuggestion(datasetId).then((s) => { if (alive) setSug(s) }).catch(() => { if (alive) setSug(null) })
    return () => { alive = false }
  }, [datasetId, refreshKey])

  if (!sug?.suggest) return null
  const shown = sug.changes.slice(0, 5)
  return (
    <Alert data-testid="version-suggestion">
      <GitCompareArrows className="h-4 w-4" />
      <AlertTitle>스키마가 크게 바뀌었습니다 — 데이터 버전을 올릴까요?</AlertTitle>
      <AlertDescription>
        <p>
          버전 {sug.current_version} 이후 {summarizeChanges(sug.changes)}. 이용자의 쿼리 · 적재가 깨질 수 있는 변경
          ({sug.criteria})이라 새 버전으로 알리기를 권합니다.
        </p>
        <ul className="list-disc pl-5 text-xs">
          {shown.map((c, i) => (
            <li key={`${c.kind}-${c.field}-${i}`}>
              {CHANGE_KIND_LABELS[c.kind]}: <span className="font-mono">{c.field}</span>
              {c.kind === "TYPE" && ` (${c.before ?? "?"} → ${c.after ?? "?"})`}
            </li>
          ))}
          {sug.changes.length > shown.length && <li>외 {sug.changes.length - shown.length}건</li>}
        </ul>
        <div className="mt-1 flex items-center gap-2">
          <Button type="button" size="sm" className="h-7 text-xs" onClick={() => onApply(sug)}>
            버전 올리기{sug.suggested_version ? ` (${sug.suggested_version})` : ""}
          </Button>
          <span className="text-xs">버전 · 버전 노트 칸을 채웁니다. 확인한 뒤 저장하세요.</span>
        </div>
      </AlertDescription>
    </Alert>
  )
}
