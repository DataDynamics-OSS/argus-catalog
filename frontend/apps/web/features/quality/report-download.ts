// 작업 실행 리포트(PDF · 엑셀)를 파일로 받는다 — 작업 이력 · 실행 상세에서 리포트 탭을 열지 않고 바로.
import { fetchQualityJobRunReportPdf, fetchQualityJobRunReportXlsx } from "@/features/quality/api"
import { reportFileName } from "@/features/quality/job-run-filters"

export async function downloadJobRunReport(jobRunId: number, format: "pdf" | "xlsx"): Promise<void> {
  const blob = await (format === "pdf" ? fetchQualityJobRunReportPdf(jobRunId) : fetchQualityJobRunReportXlsx(jobRunId))
  const url = URL.createObjectURL(blob)
  const a = document.createElement("a")
  a.href = url
  a.download = reportFileName(jobRunId, format)
  a.click()
  URL.revokeObjectURL(url)
}
