/**
 * 데이터셋 이용 신청 API(`/api/v1/access`, TODO-083) — 관리 콘솔 내 결재함과 데이터 허브가 함께 쓴다.
 */

import { authFetch, throwOnError } from "@/features/auth/auth-fetch"

const BASE = "/api/v1/access"

export type AccessLevel = "READ_MASKED" | "READ" | "EXPORT"
export type AccessUsage = "ANALYSIS" | "ETL" | "DASHBOARD" | "ML_TRAINING" | "REPORTING" | "OTHER"
export type AccessRequestStatus = "SUBMITTED" | "APPROVING" | "APPROVED" | "REJECTED" | "CANCELLED"
export type MyAccessStatus = "NONE" | "PENDING" | "ACTIVE" | "EXPIRING" | "OWNER"

export const ACCESS_LEVEL_LABEL: Record<AccessLevel, string> = {
  READ_MASKED: "마스킹 조회", READ: "조회", EXPORT: "반출 · 내려받기",
}
export const ACCESS_USAGE_LABEL: Record<AccessUsage, string> = {
  ANALYSIS: "분석", ETL: "적재(ETL)", DASHBOARD: "대시보드", ML_TRAINING: "모델 학습", REPORTING: "리포트", OTHER: "기타",
}
export const ACCESS_STATUS_LABEL: Record<AccessRequestStatus, string> = {
  SUBMITTED: "접수", APPROVING: "결재 중", APPROVED: "승인", REJECTED: "반려", CANCELLED: "취소",
}

export type AccessStep = {
  step_order: number
  role: string
  role_label: string
  candidates: string[]
  decision: string
  decided_by: string | null
  comment: string | null
  conditions: { valid_until?: string; access_level?: AccessLevel } | null
  due_at: string | null
  decided_at: string | null
}

export type AccessGrant = {
  id: number
  dataset_id: number
  dataset_name: string | null
  grantee: string
  access_level: AccessLevel
  columns: string[] | null
  valid_from: string
  valid_until: string
  status: "PENDING_FULFILLMENT" | "ACTIVE" | "EXPIRED" | "REVOKED"
  request_id: number | null
  fulfilled_by?: string | null
  fulfilled_at?: string | null
  fulfillment_note: string | null
  created_at?: string | null
  revoked_by?: string | null
  revoked_at?: string | null
  revoke_reason?: string | null
  revoke_confirmed_by?: string | null
  revoke_confirmed_at?: string | null
}

export type AccessRequest = {
  id: number
  req_code: string
  dataset_id: number
  dataset_name: string | null
  requester: string
  requester_department: string | null
  access_level: AccessLevel
  columns: string[] | null
  purpose: string
  usage: AccessUsage
  consumer_system: string | null
  valid_from: string
  valid_until: string
  status: AccessRequestStatus
  renew_of_grant_id: number | null
  sensitivity_snapshot: string | null
  excluded_approvers: { name: string; reason: string }[]
  decided_at: string | null
  created_at: string | null
  steps: AccessStep[]
  current_step: number | null
  grant: AccessGrant | null
}

export type AccessRequestInput = {
  dataset_id: number
  access_level: AccessLevel
  purpose: string
  usage: AccessUsage
  valid_from?: string
  valid_until?: string
  columns?: string[] | null
  consumer_system?: string | null
  renew_of_grant_id?: number | null
}

export type AccessDecision =
  | { decision: "APPROVED"; comment?: string }
  | { decision: "REJECTED"; comment: string }
  | { decision: "CONDITIONAL"; comment?: string; conditions: { valid_until?: string; access_level?: AccessLevel } }

export async function listAccessInbox(): Promise<AccessRequest[]> {
  const res = await authFetch(`${BASE}/inbox`)
  if (!res.ok) await throwOnError(res, "이용 신청 결재 목록을 불러오지 못했습니다.")
  return res.json()
}

/** 사이드바 뱃지용 — 실패하면 0 */
export async function getAccessInboxCount(): Promise<number> {
  try {
    const res = await authFetch(`${BASE}/inbox/count`)
    if (!res.ok) return 0
    return ((await res.json()) as { count?: number }).count ?? 0
  } catch {
    return 0
  }
}

export async function decideAccessRequest(id: number, body: AccessDecision): Promise<void> {
  const res = await authFetch(`${BASE}/requests/${id}/decision`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  })
  if (!res.ok) await throwOnError(res, "결재를 처리하지 못했습니다.")
}

export async function createAccessRequest(body: AccessRequestInput): Promise<AccessRequest> {
  const res = await authFetch(`${BASE}/requests`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  })
  if (!res.ok) await throwOnError(res, "이용 신청을 하지 못했습니다.")
  return res.json()
}

export async function listMyAccessRequests(status?: string): Promise<AccessRequest[]> {
  const q = status ? `?status=${encodeURIComponent(status)}` : ""
  const res = await authFetch(`${BASE}/requests${q}`)
  if (!res.ok) await throwOnError(res, "이용 신청 목록을 불러오지 못했습니다.")
  return res.json()
}

export async function cancelAccessRequest(id: number, reason?: string): Promise<void> {
  const res = await authFetch(`${BASE}/requests/${id}/cancel`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason: reason ?? null }),
  })
  if (!res.ok) await throwOnError(res, "이용 신청을 취소하지 못했습니다.")
}

/** 목록 배지용 — 데이터셋 id → 내 상태. 100건씩 나눠 부른다. 실패하면 빈 값. */
export async function fetchMyAccessStatuses(ids: number[]): Promise<Record<number, MyAccessStatus>> {
  const out: Record<number, MyAccessStatus> = {}
  for (let i = 0; i < ids.length; i += 100) {
    const chunk = ids.slice(i, i + 100)
    if (chunk.length === 0) continue
    try {
      const res = await authFetch(`${BASE}/datasets/status?ids=${chunk.join(",")}`)
      if (res.ok) Object.assign(out, await res.json())
    } catch {
      // 배지는 보조 정보라 실패해도 화면을 막지 않는다
    }
  }
  return out
}

export type AccessChainStep = {
  step_order: number
  role: string
  role_label: string
  candidates: string[]
  substitute_for: string | null
}

export type AccessPolicy = {
  dataset_id: number
  my_status: MyAccessStatus
  is_owner: boolean
  sensitivity: string
  sensitivity_defaulted: boolean
  pii_in_scope: boolean
  auto_approve: boolean
  chain: AccessChainStep[]
  excluded_approvers: { name: string; reason: string }[]
  max_valid_days: number
  default_valid_from: string
  default_valid_until: string
  step_due_days: number
  fulfillment_required: boolean
  open_request: AccessRequest | null
  active_grant: AccessGrant | null
}

/** 신청 화면용 — 내 상태 · 예상 결재선 · 기간 상한. 수준 · 컬럼에 따라 결재선이 달라진다. */
export async function fetchAccessPolicy(datasetId: number, level: AccessLevel = "READ", columns?: string[] | null): Promise<AccessPolicy> {
  const sp = new URLSearchParams({ access_level: level })
  if (columns && columns.length) sp.set("columns", columns.join(","))
  const res = await authFetch(`${BASE}/datasets/${datasetId}/policy?${sp}`)
  if (!res.ok) await throwOnError(res, "이용 신청 정보를 불러오지 못했습니다.")
  return res.json()
}

export async function getAccessRequest(id: number): Promise<AccessRequest> {
  const res = await authFetch(`${BASE}/requests/${id}`)
  if (!res.ok) await throwOnError(res, "이용 신청을 불러오지 못했습니다.")
  return res.json()
}

export async function listMyGrants(): Promise<AccessGrant[]> {
  const res = await authFetch(`${BASE}/grants`)
  if (!res.ok) await throwOnError(res, "이용 권한을 불러오지 못했습니다.")
  return res.json()
}

// ---------------------------------------------------------------------------
// 1-b — 이행 · 회수 · 관리 목록 · 대장 · 정책 설정
// ---------------------------------------------------------------------------

async function postGrant(id: number, action: string, body: unknown, fail: string): Promise<AccessGrant> {
  const res = await authFetch(`${BASE}/grants/${id}/${action}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}),
  })
  if (!res.ok) await throwOnError(res, fail)
  return res.json()
}

export const fulfillGrant = (id: number, note?: string) =>
  postGrant(id, "fulfill", { note: note ?? null }, "이행 완료로 표시하지 못했습니다.")
export const revokeGrant = (id: number, reason: string) =>
  postGrant(id, "revoke", { reason }, "이용 권한을 회수하지 못했습니다.")
export const confirmRevoked = (id: number) =>
  postGrant(id, "confirm-revoked", {}, "원천 권한 회수를 확인하지 못했습니다.")

export type ManagedView = "queue" | "holders"

/** 내가 관리하는 권한 — queue: 이행 대기 · 원천 회수 확인 대기, holders: 이용 중 · 이행 대기 */
export async function listManagedGrants(view: ManagedView, datasetId?: number): Promise<AccessGrant[]> {
  const sp = new URLSearchParams({ view })
  if (datasetId) sp.set("dataset_id", String(datasetId))
  const res = await authFetch(`${BASE}/managed-grants?${sp}`)
  if (!res.ok) await throwOnError(res, "이용 권한 목록을 불러오지 못했습니다.")
  return res.json()
}

export type LedgerFilter = { status?: string; grantee?: string; datasetId?: number; expiringDays?: number }

function ledgerQuery(f: LedgerFilter, format: "json" | "csv"): string {
  const sp = new URLSearchParams({ format })
  if (f.status) sp.set("status", f.status)
  if (f.grantee?.trim()) sp.set("grantee", f.grantee.trim())
  if (f.datasetId) sp.set("dataset_id", String(f.datasetId))
  if (f.expiringDays != null) sp.set("expiring_days", String(f.expiringDays))
  return sp.toString()
}

export async function fetchLedger(f: LedgerFilter): Promise<AccessGrant[]> {
  const res = await authFetch(`${BASE}/ledger?${ledgerQuery(f, "json")}`)
  if (!res.ok) await throwOnError(res, "이용 권한 대장을 불러오지 못했습니다.")
  return res.json()
}

/** 대장 CSV 내려받기 — 인증 헤더가 필요해 blob 으로 받아 저장한다. */
export async function downloadLedgerCsv(f: LedgerFilter): Promise<void> {
  const res = await authFetch(`${BASE}/ledger?${ledgerQuery(f, "csv")}`)
  if (!res.ok) await throwOnError(res, "CSV 를 내려받지 못했습니다.")
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement("a")
  a.href = url
  a.download = "access-ledger.csv"
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export type AccessSettings = {
  default_sensitivity: string
  auto_approve_sensitivities: string[]
  security_approvers: string[]
  fulfillers: string[]
  max_days: Record<string, number>
  step_due_days: number
  fulfillment_required: boolean
  /** 카탈로그 안 실데이터 통제(1-c) — off: 끔, audit: 관찰(막지 않고 기록), on: 켬 */
  enforce: "off" | "audit" | "on"
  /** 신청 없이 열람할 민감도(개인정보가 없을 때) */
  open_sensitivities: string[]
}

export async function getAccessSettings(): Promise<AccessSettings> {
  const res = await authFetch(`${BASE}/settings`)
  if (!res.ok) await throwOnError(res, "이용 신청 정책을 불러오지 못했습니다.")
  return res.json()
}

export async function putAccessSettings(body: AccessSettings): Promise<AccessSettings> {
  const res = await authFetch(`${BASE}/settings`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  })
  if (!res.ok) await throwOnError(res, "이용 신청 정책을 저장하지 못했습니다.")
  return res.json()
}
