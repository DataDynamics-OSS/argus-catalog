// 데이터 품질 > 작업 이력 탭의 상태 · 기간 거르기 — 서버 GET /job-runs 의 status · started_from 으로 바꾼다.
import type { QualityJobRunStatus } from "@/features/quality/api"

/** 상태 거르기 — 전체, 문제 있음(일부 실패 · 실패), 상태 하나 */
export const JOB_RUN_STATUS_FILTERS: { value: string; label: string; statuses: QualityJobRunStatus[] }[] = [
  { value: "all", label: "전체 상태", statuses: [] },
  { value: "problem", label: "문제 있음 (일부 실패 · 실패)", statuses: ["PARTIAL", "FAILED"] },
  { value: "RUNNING", label: "실행 중", statuses: ["RUNNING"] },
  { value: "SUCCEEDED", label: "완료", statuses: ["SUCCEEDED"] },
  { value: "PARTIAL", label: "일부 실패", statuses: ["PARTIAL"] },
  { value: "FAILED", label: "실패", statuses: ["FAILED"] },
  { value: "CANCELLED", label: "중지됨", statuses: ["CANCELLED"] },
  { value: "SKIPPED", label: "건너뜀", statuses: ["SKIPPED"] },
]

/** 기간 거르기 — 시작 시각이 지금부터 그 시간 안인 실행 */
export const JOB_RUN_PERIOD_FILTERS: { value: string; label: string; hours: number | null }[] = [
  { value: "all", label: "전체 기간", hours: null },
  { value: "24h", label: "최근 24시간", hours: 24 },
  { value: "7d", label: "최근 7일", hours: 24 * 7 },
  { value: "30d", label: "최근 30일", hours: 24 * 30 },
  { value: "90d", label: "최근 90일", hours: 24 * 90 },
]

/** 고른 상태 거르기의 상태 목록 — 모르는 값이면 전체(빈 목록).
 *
 * ``hideSkipped`` 면 "건너뜀"(이전 실행이 끝나지 않아 건너뛴 주기 차례)을 뺀다(TODO-094) — 전체 상태면 건너뜀을 뺀
 * 모든 상태, 건너뜀만 고른 경우는 고른 것을 따른다. */
export function statusesOf(filter: string, hideSkipped = false): QualityJobRunStatus[] {
  const chosen = JOB_RUN_STATUS_FILTERS.find((f) => f.value === filter)?.statuses ?? []
  if (!hideSkipped || filter === "SKIPPED") return chosen
  if (chosen.length > 0) return chosen.filter((s) => s !== "SKIPPED")
  return JOB_RUN_STATUS_FILTERS.filter((f) => f.statuses.length === 1 && f.value !== "SKIPPED").map((f) => f.statuses[0]!)
}

/** 날짜 하나(YYYY-MM-DD, 브라우저 시간대의 그날 0시 ~ 다음 날 0시)의 시작 시각 범위(ISO, UTC) — 리포트의 날짜로 회차 찾기(TODO-093).
 * 형식이 틀리면 null. */
export function dayRange(day: string): { from: string; to: string } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day.trim())
  if (!m) return null
  const start = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  if (Number.isNaN(start.getTime()) || start.getDate() !== Number(m[3])) return null
  const end = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 1)
  return { from: start.toISOString(), to: end.toISOString() }
}

/** 고른 기간의 시작 시각(ISO 8601, UTC) — 전체 기간이나 모르는 값이면 undefined. */
export function startedFromOf(period: string, now: Date = new Date()): string | undefined {
  const hours = JOB_RUN_PERIOD_FILTERS.find((p) => p.value === period)?.hours
  return hours ? new Date(now.getTime() - hours * 3600_000).toISOString() : undefined
}

/** 작업 실행 리포트 파일 이름 — 리포트 탭과 같다. */
export function reportFileName(jobRunId: number, format: "pdf" | "xlsx"): string {
  return `quality-report-${jobRunId}.${format}`
}
