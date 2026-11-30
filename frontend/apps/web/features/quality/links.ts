// 데이터 품질 화면으로 가는 링크. 목록 조건(상태·데이터 소스·기간)의 주소 형식은 메타데이터 수집과 같아
// 그 변환 함수(parseSyncRunsParams·syncRunsQuery)를 그대로 쓴다.
import { syncRunsQuery, type SyncRunsState } from "@/features/datasources/links"

export const QUALITY_RUNS_PATH = "/console/quality-runs"

/** 조건을 건 데이터 품질 주소. 예: `qualityRunsHref({ datasource: "3" })` — 그 데이터 소스의 진단 이력. */
export function qualityRunsHref(state: Partial<SyncRunsState> = {}): string {
  const q = syncRunsQuery(state)
  return q ? `${QUALITY_RUNS_PATH}?${q}` : QUALITY_RUNS_PATH
}

/** 작업 이력 탭 주소. 작업 ID 를 주면 그 작업의 이력만. */
export function qualityJobRunsHref(jobId?: number | null): string {
  return jobId ? `${QUALITY_RUNS_PATH}?tab=history&job=${jobId}` : `${QUALITY_RUNS_PATH}?tab=history`
}

/** 리포트 탭 주소. 작업과 작업 실행을 주면 그 리포트가 열린다. */
export function qualityReportHref(jobId?: number | null, jobRunId?: number | null): string {
  const qs = new URLSearchParams({ tab: "report" })
  if (jobId) qs.set("job", String(jobId))
  if (jobId && jobRunId) qs.set("run", String(jobRunId))
  return `${QUALITY_RUNS_PATH}?${qs}`
}

/** 데이터 품질 > 품질 지표 탭 */
export function qualityDefinitionsHref(): string {
  return "/console/quality-runs?tab=definitions"
}

/** 품질 진단 작업 탭 주소. 작업 ID 를 주면 그 작업의 수정 창을 연다(리포트 → 작업 수정). */
export function qualityJobsHref(editJobId?: number | null): string {
  return editJobId ? `${QUALITY_RUNS_PATH}?tab=jobs&edit=${editJobId}` : `${QUALITY_RUNS_PATH}?tab=jobs`
}

/** 데이터 품질 화면의 탭 — 실행 현황(runs)은 주소에 tab 을 두지 않는다 */
export const QUALITY_TABS = ["runs", "definitions", "jobs", "history", "report"] as const
export type QualityTab = (typeof QUALITY_TABS)[number]

/** 주소의 탭 — 모르는 값이면 실행 현황 */
export function qualityTabOf(params: URLSearchParams): QualityTab {
  return QUALITY_TABS.find((t) => t === params.get("tab")) ?? "runs"
}

/** 고른 작업을 이어 가는 탭 — 작업 이력과 리포트는 같은 ?job= 을 쓴다 */
const JOB_TABS: readonly QualityTab[] = ["history", "report"]

/**
 * 탭을 바꿀 때의 주소(쿼리 문자열, ? 없이)와 탭마다 기억해 둘 조건(TODO-094).
 *
 * 예전에는 탭을 바꾸면 ?tab= 만 남아 고른 작업 · 필터가 사라졌다. 떠나는 탭의 조건은 ``saved`` 에 남기고, 그 탭으로
 * 돌아오면 되살린다. 작업 이력 ↔ 리포트 사이에서는 지금 고른 작업(job)을 이어 간다 — 리포트의 회차(run)는 같은
 * 작업일 때만 되살린다.
 */
export function switchTabQuery(
  params: URLSearchParams, to: QualityTab, saved: Partial<Record<QualityTab, string>>,
): { query: string; saved: Partial<Record<QualityTab, string>> } {
  const from = qualityTabOf(params)
  const own = new URLSearchParams(params)
  own.delete("tab")
  own.delete("edit") // 수정 창 열기는 한 번만
  const nextSaved = { ...saved, [from]: own.toString() }
  if (to === from) return { query: params.toString(), saved: nextSaved }
  const next = new URLSearchParams(saved[to] ?? "")
  const job = params.get("job")
  if (JOB_TABS.includes(from) && JOB_TABS.includes(to) && job) {
    if (next.get("job") !== job) next.delete("run")
    next.set("job", job)
  }
  const query = new URLSearchParams(to === "runs" ? [] : [["tab", to]])
  next.forEach((v, k) => query.set(k, v))
  return { query: query.toString(), saved: nextSaved }
}
