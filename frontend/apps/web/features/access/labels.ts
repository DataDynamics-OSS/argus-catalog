/**
 * 이용 신청 화면 표시 규칙 — 상태 배지 문구 · 색(데이터 허브 색), 신청 · 연장 주소.
 */

import type { AccessGrant, AccessRequestStatus, MyAccessStatus } from "./api"

export const HUB_REQUEST_NEW = "/portal/requests/new"
export const HUB_MY = "/portal/my"
export const HUB_MY_REQUESTS = "/portal/my/requests"
export const HUB_MY_GRANTS = "/portal/my/grants"
export const HUB_MY_DATA = "/portal/my/data"

/** 이용 신청서 주소. 연장이면 원 권한 id 를 함께. */
export function requestFormHref(datasetId: number, renewGrantId?: number | null): string {
  const sp = new URLSearchParams({ dataset: String(datasetId) })
  if (renewGrantId) sp.set("renew", String(renewGrantId))
  return `${HUB_REQUEST_NEW}?${sp}`
}

export function myRequestHref(id: number): string {
  return `${HUB_MY_REQUESTS}/${id}`
}

/** 데이터셋 목록 · 상세의 내 상태 배지. NONE 은 배지 없음. */
export const MY_STATUS_BADGE: Record<MyAccessStatus, { label: string; className: string } | null> = {
  NONE: null,
  PENDING: { label: "신청 중", className: "bg-[#fdeedd] text-[#8a3b00]" },
  ACTIVE: { label: "이용 가능", className: "bg-[#e8f5e9] text-[#1b5e20]" },
  EXPIRING: { label: "만료 임박", className: "bg-[#fde2e2] text-[#8f1d1d]" },
  OWNER: { label: "내 데이터", className: "bg-[#e6eefb] text-[#063a74]" },
}

export const REQUEST_STATUS_CLASS: Record<AccessRequestStatus, string> = {
  SUBMITTED: "bg-[#e6eefb] text-[#063a74]",
  APPROVING: "bg-[#fdeedd] text-[#8a3b00]",
  APPROVED: "bg-[#e8f5e9] text-[#1b5e20]",
  REJECTED: "bg-[#fde2e2] text-[#8f1d1d]",
  CANCELLED: "bg-[#eef0f2] text-[#33363d]",
}

export const GRANT_STATUS_LABEL: Record<AccessGrant["status"], string> = {
  PENDING_FULFILLMENT: "이행 대기", ACTIVE: "이용 중", EXPIRED: "만료", REVOKED: "회수",
}

export const GRANT_STATUS_CLASS: Record<AccessGrant["status"], string> = {
  PENDING_FULFILLMENT: "bg-[#fdeedd] text-[#8a3b00]",
  ACTIVE: "bg-[#e8f5e9] text-[#1b5e20]",
  EXPIRED: "bg-[#eef0f2] text-[#33363d]",
  REVOKED: "bg-[#fde2e2] text-[#8f1d1d]",
}

export const STEP_DECISION_LABEL: Record<string, string> = {
  PENDING: "대기", APPROVED: "승인", CONDITIONAL: "조건부 승인", REJECTED: "반려", TIMEOUT: "기한 초과", SKIPPED: "건너뜀",
}

/** 오늘부터 종료일까지 남은 날(오늘 끝나면 0). 잘못된 날짜는 null. */
export function daysLeft(validUntil: string, today: Date = new Date()): number | null {
  const end = new Date(`${validUntil}T00:00:00`)
  if (Number.isNaN(end.getTime())) return null
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate())
  return Math.round((end.getTime() - start.getTime()) / 86_400_000)
}

/** 연장 신청을 열어 줄지 — 이용 중이고 30일 안에 끝나는 권한. */
export function canRenew(g: Pick<AccessGrant, "status" | "valid_until">, today: Date = new Date()): boolean {
  if (g.status !== "ACTIVE" && g.status !== "PENDING_FULFILLMENT") return false
  const d = daysLeft(g.valid_until, today)
  return d !== null && d >= 0 && d <= 30
}

/** 날짜 하루 더하기(YYYY-MM-DD). */
export function addDays(ymd: string, days: number): string {
  const d = new Date(`${ymd}T00:00:00`)
  d.setDate(d.getDate() + days)
  const p = (n: number) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}
