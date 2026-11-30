/**
 * 데이터 요청 지원센터 표시 규칙 — 제공 요청 유형 · 목적 · 상태, 오류 신고서 유형(TODO-UI-007, 목업 07 · 14).
 */

import type { RequestStatus } from "./support-api"

export const PROVIDE_TYPES = [
  { key: "NEW", label: "신규 데이터 등록", help: "카탈로그에 아직 없는 데이터를 등록해 달라는 요청" },
  { key: "ADD_FIELDS", label: "기존 데이터 항목 추가", help: "이미 있는 데이터에 컬럼 · 항목을 더해 달라는 요청" },
  { key: "REFRESH", label: "갱신 주기 변경", help: "적재 주기를 더 짧게(또는 길게) 바꿔 달라는 요청" },
] as const

export const PROVIDE_PURPOSES = [
  { key: "ANALYSIS", label: "분석 · 리포트" },
  { key: "ML", label: "AI 모델 학습" },
  { key: "INTEGRATION", label: "서비스 · 시스템 연동" },
  { key: "OTHER", label: "기타" },
] as const

const STATUS_LABEL: Record<RequestStatus, string> = {
  SUBMITTED: "접수", IN_REVIEW: "검토 중", IN_PROGRESS: "준비 중", DONE: "제공 완료", REJECTED: "반려", CANCELLED: "취소",
}

export function requestStatusLabel(status: RequestStatus): string {
  return STATUS_LABEL[status] ?? status
}

/** 상태 배지 색 — 접수 파랑, 진행 주황, 완료 초록, 반려 빨강, 취소 회색(목업 07). */
export const STATUS_CLASS: Record<RequestStatus, string> = {
  SUBMITTED: "bg-[#e6eefb] text-[#063a74]",
  IN_REVIEW: "bg-[#fdeedd] text-[#8a3b00]",
  IN_PROGRESS: "bg-[#fdeedd] text-[#8a3b00]",
  DONE: "bg-[#e8f5e9] text-[#1b5e20]",
  REJECTED: "bg-[#fde2e2] text-[#8f1d1d]",
  CANCELLED: "bg-[#eef0f2] text-[#464c53]",
}

export function typeLabel(type: string): string {
  return PROVIDE_TYPES.find((t) => t.key === type)?.label ?? type
}

export function purposeLabel(purpose: string): string {
  return PROVIDE_PURPOSES.find((p) => p.key === purpose)?.label ?? purpose
}

/** 처리 기록 한 줄의 제목. */
export function eventTitle(e: { kind: string; to_status: RequestStatus | null; body: string | null }): string {
  switch (e.kind) {
    case "SUBMIT": return "접수"
    case "COMMENT": return "의견"
    case "STATUS": return e.to_status ? `상태 변경 — ${requestStatusLabel(e.to_status)}` : "상태 변경"
    case "ASSIGN": return e.body ? `담당 지정 — ${e.body}` : "담당 지정 해제"
    case "REOPEN": return "재검토 요청"
    case "CANCEL": return "취소"
    default: return e.kind
  }
}

/** 처리 담당이 고를 수 있는 다음 상태 — 지금 상태는 뺀다. */
export function nextStatuses(current: RequestStatus): ("IN_REVIEW" | "IN_PROGRESS" | "DONE" | "REJECTED")[] {
  return (["IN_REVIEW", "IN_PROGRESS", "DONE", "REJECTED"] as const).filter((s) => s !== current)
}

// ---------------------------------------------------------------------------- 오류 신고 · 개선 요청(댓글 신고)

/** 신고서 유형 — 개선 요청은 댓글 분류 suggestion, 나머지는 bug(TODO-096 4단계). */
export const ISSUE_TYPES = [
  { key: "VALUE", label: "값 오류 · 누락", category: "bug", help: "값이 비었거나 중복 · 잘못된 코드" },
  { key: "DELAY", label: "적재 지연", category: "bug", help: "예정된 시각에 데이터가 들어오지 않음" },
  { key: "SCHEMA", label: "설명 · 스키마 불일치", category: "bug", help: "설명 · 컬럼 정의가 실제 데이터와 다름" },
  { key: "IMPROVE", label: "개선 요청", category: "suggestion", help: "오류는 아니지만 바꾸면 좋은 점(설명 보강 · 주기 단축 등)" },
] as const
export type IssueType = (typeof ISSUE_TYPES)[number]["key"]

export const ISSUE_IMPACTS = ["리포트 수치가 다름", "모델 학습 · 추론 오류", "서비스 장애", "영향 없음 (개선 제안)"] as const

function esc(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;")
}

/**
 * 신고서 → 댓글 본문. 댓글에는 제목 · 영향 · 기간 칸이 없어 본문 머리에 적는다(서버가 다시 거른다).
 * 목록(content_plain)의 첫 줄이 "[유형] 제목" 이 된다.
 */
export function issueCommentHtml(f: { type: IssueType; title: string; impact: string; from?: string; to?: string; body: string }): string {
  const t = ISSUE_TYPES.find((x) => x.key === f.type)!
  const period = f.from || f.to ? ` · 발생 기간: ${esc(f.from ?? "")} ~ ${esc(f.to ?? "")}` : ""
  return `<p><strong>[${t.label}] ${esc(f.title.trim())}</strong></p><p>오류 영향: ${esc(f.impact)}${period}</p>${f.body}`
}

export const SUPPORT_TABS = ["provide", "access", "issue"] as const
export type SupportTab = (typeof SUPPORT_TABS)[number]
export const SUPPORT_TAB_LABEL: Record<SupportTab, string> = {
  provide: "데이터 제공 요청", access: "이용(접근 권한) 신청", issue: "오류 신고 · 개선 요청",
}

export function parseSupportTab(v: string | null): SupportTab {
  return (SUPPORT_TABS as readonly string[]).includes(v ?? "") ? (v as SupportTab) : "provide"
}

/** 신고 댓글로 가는 주소 — 포털 데이터셋 상세의 평가 · 의견 탭에서 그 댓글을 펼친다. */
export function reportHref(datasetId: string | number, commentId: number): string {
  return `/portal/datasets/${datasetId}?tab=reviews&comment=${commentId}`
}
