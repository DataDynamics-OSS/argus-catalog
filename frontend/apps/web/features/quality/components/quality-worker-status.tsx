"use client"

import { useCallback, useEffect, useState } from "react"

import { fetchQualityServiceStatus, type QualityServiceStatus } from "@/features/quality/api"
import { usePolling } from "@/features/quality/use-polling"

/** 품질 워커 상태를 읽고 ``pollMs`` 마다 다시 읽는다. 실패하면 ``failed``. ``reload`` 로 바로 다시 읽는다. */
export function useQualityServiceStatus(pollMs: number | null = 30_000) {
  const [status, setStatus] = useState<QualityServiceStatus | null>(null)
  const [failed, setFailed] = useState(false)
  const reload = useCallback(async () => {
    try {
      setStatus(await fetchQualityServiceStatus())
      setFailed(false)
    } catch {
      setFailed(true)
    }
  }, [])
  useEffect(() => {
    void reload()
  }, [reload])
  usePolling(pollMs != null, reload, pollMs ?? 30_000)
  return { status, failed, reload }
}

/** 실행 현황 상단의 워커 상태 한 줄 — 살아 있는 워커 수와 실행 · 대기 수. 워커가 없으면 경고. */
export function QualityWorkerStatusBar({ status, failed }: { status: QualityServiceStatus | null; failed: boolean }) {
  if (failed) return <span className="text-xs text-destructive">품질 워커 상태를 확인하지 못했습니다.</span>
  if (!status) return <span className="text-xs text-muted-foreground">품질 워커 상태 확인 중…</span>
  if (status.workers_alive === 0) return <NoWorkerText queued={status.queued} />
  const names = status.workers.map((w) => `${w.worker_id}${w.version ? ` v${w.version}` : ""}`).join("\n")
  return (
    <span className="flex items-center gap-1 text-xs" title={names}>
      <span className="size-2 rounded-full bg-emerald-500" aria-hidden /> 품질 워커 {status.workers_alive}대 정상
      <span>· 실행 {status.running} · 대기 {status.queued}</span>
    </span>
  )
}

function NoWorkerText({ queued }: { queued: number }) {
  return (
    <span className="flex items-center gap-1 text-xs" role="status">
      <span className="size-2 rounded-full bg-destructive" aria-hidden /> 실행 중인 품질 워커 없음
      <span>
        — 대기 {queued}건이 실행되지 않습니다. 품질 워커(argus-catalog-quality-worker)를 시작하세요.
      </span>
    </span>
  )
}

/**
 * 워커가 하나도 없을 때만 보이는 경고 — 품질 진단 작업 · 작업 이력 탭(TODO-094).
 * 예전에는 실행 현황 탭에만 있어, "지금 실행" 뒤 작업이 계속 "실행 중" 인 까닭을 다른 탭에서는 알 수 없었다.
 */
export function QualityWorkerWarning() {
  const { status } = useQualityServiceStatus()
  if (!status || status.workers_alive > 0) return null
  return (
    <div className="rounded border border-destructive/40 bg-destructive/5 px-3 py-2">
      <NoWorkerText queued={status.queued} />
    </div>
  )
}
