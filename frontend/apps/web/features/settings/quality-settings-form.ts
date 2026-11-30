// 설정 › 데이터 품질 — 서버 GET/PUT /api/v1/quality/settings 의 값과 입력 검증(서버 router.QualitySettingsUpdate 와 맞춘다).
import { authFetch, throwOnError } from "@/features/auth/auth-fetch"

export type QualitySettings = {
  /** 시간대 없는 시각 값을 해석할 원천 데이터 시간대 (IANA 이름 또는 +09:00) */
  source_timezone: string
  /** 여부(YN) 규칙이 허용 값을 비웠을 때 쓰는 기관 공통 여부 값 */
  default_yn_values: string[]
  /** 날짜 형식 · 날짜 범위 규칙이 형식을 비웠을 때 쓰는 기관 표준 날짜 형식 */
  default_date_format: string
  /** 품질 진단 작업 이력 보존 기간(일). 0 이면 지우지 않는다 */
  job_run_retention_days: number
}

export type QualitySettingsForm = {
  timezone: string
  ynValues: string[]
  dateFormat: string
  retentionDays: string
}

/** 서버의 보존 기간 상한(일) — router.QualitySettingsUpdate 와 같다 */
export const MAX_RETENTION_DAYS = 3650

export function toForm(s: QualitySettings): QualitySettingsForm {
  return {
    timezone: s.source_timezone,
    ynValues: [...s.default_yn_values],
    dateFormat: s.default_date_format,
    retentionDays: String(s.job_run_retention_days),
  }
}

/** 저장할 수 없는 이유(없으면 null) — 시간대 · 날짜 형식의 모양은 서버가 본다(틀리면 422 메시지). */
export function formError(form: QualitySettingsForm): string | null {
  if (!form.timezone.trim()) return "원천 데이터 시간대를 적으세요."
  if (!form.ynValues.some((v) => v.trim())) return "여부 값을 하나 이상 넣으세요."
  if (!form.dateFormat.trim()) return "기관 표준 날짜 형식을 적으세요."
  const days = form.retentionDays.trim()
  if (!/^\d+$/.test(days) || Number(days) > MAX_RETENTION_DAYS) {
    return `이력 보존 기간은 0 ~ ${MAX_RETENTION_DAYS} 일 사이의 정수로 적습니다(0 = 지우지 않음).`
  }
  return null
}

/** 바뀐 항목만 담은 저장 요청 — 아무것도 바뀌지 않았으면 빈 객체. */
export function changedSettings(saved: QualitySettings, form: QualitySettingsForm): Partial<QualitySettings> {
  const out: Partial<QualitySettings> = {}
  const timezone = form.timezone.trim()
  if (timezone !== saved.source_timezone) out.source_timezone = timezone
  const yn = [...new Set(form.ynValues.map((v) => v.trim()).filter(Boolean))]
  if (yn.join("\u0000") !== saved.default_yn_values.join("\u0000")) out.default_yn_values = yn
  const fmt = form.dateFormat.trim().toUpperCase()
  if (fmt !== saved.default_date_format) out.default_date_format = fmt
  const days = Number(form.retentionDays.trim())
  if (days !== saved.job_run_retention_days) out.job_run_retention_days = days
  return out
}

export async function fetchQualitySettings(): Promise<QualitySettings> {
  const res = await authFetch("/api/v1/quality/settings")
  if (!res.ok) await throwOnError(res, "데이터 품질 설정을 불러오지 못했습니다.")
  return res.json()
}

export async function saveQualitySettings(changes: Partial<QualitySettings>): Promise<QualitySettings> {
  const res = await authFetch("/api/v1/quality/settings", {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes),
  })
  if (!res.ok) await throwOnError(res, "데이터 품질 설정을 저장하지 못했습니다.")
  return res.json()
}
