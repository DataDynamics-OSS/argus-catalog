/**
 * 정보공유 화면의 표시 규칙 — 구분 · 유형 이름, 새 글, 사용 데이터 링크(TODO-UI-004).
 */

import type { AssetKind, NoticeCategory, NoticeItem, UseCaseType } from "./board-api"
import { type BadgeTone, hubAgentHref, hubApiHref, hubDatasetHref, hubMcpHref, hubModelHref, hubOciModelHref } from "./format"

export const NOTICE_CATEGORIES: { key: NoticeCategory; label: string; help: string }[] = [
  { key: "NOTICE", label: "공지", help: "모두가 알아야 할 운영 공지 — 이용 수칙 · 정책 변경" },
  { key: "INFO", label: "안내", help: "절차 · 교육 · 행사 같은 안내" },
  { key: "NEW", label: "신규", help: "새로 공개한 데이터 · 기능" },
  { key: "API", label: "API", help: "오픈 API 변경 · 지원 종료 안내" },
  { key: "MAINT", label: "점검", help: "시스템 점검 — 점검 기간에는 포털 위에 띠로 보입니다" },
]

export const NOTICE_LABEL: Record<string, string> = Object.fromEntries(NOTICE_CATEGORIES.map((c) => [c.key, c.label]))

/** 구분 배지 색 — 공지는 진한 파랑(목업), 신규는 초록, 점검은 주황, 나머지는 회색. */
export const NOTICE_BADGE: Record<string, string> = {
  NOTICE: "bg-[#063a74] text-white",
  INFO: "bg-[#eef0f2] text-[#33363d]",
  NEW: "bg-[#e8f5e9] text-[#1b5e20]",
  API: "bg-[#e6eefb] text-[#063a74]",
  MAINT: "bg-[#fff3e0] text-[#8a4b00]",
}

export const NEW_DAYS = 7

/** 게시한 지 7일 안이면 "새 글". */
export function isNewNotice(n: Pick<NoticeItem, "published_at" | "created_at">, now: Date = new Date()): boolean {
  const at = n.published_at ?? n.created_at
  if (!at) return false
  const t = new Date(at).getTime()
  if (Number.isNaN(t)) return false
  return now.getTime() - t < NEW_DAYS * 24 * 3600 * 1000 && t <= now.getTime() + 60_000
}

export const USE_CASE_TYPES: { key: UseCaseType; label: string; help: string }[] = [
  { key: "SERVICE", label: "사내 서비스", help: "데이터를 써서 만든 사내 업무 서비스 · 챗봇 · 자동화" },
  { key: "REPORT", label: "리포트 · 대시보드", help: "정기 리포트 · BI 대시보드" },
  { key: "MODEL", label: "AI 모델", help: "데이터로 학습하거나 추론에 쓰는 AI 모델" },
  { key: "ETC", label: "기타", help: "분석 · 연구 · 그 밖의 활용" },
]

export const USE_CASE_LABEL: Record<string, string> = {
  SERVICE: "서비스", REPORT: "리포트", MODEL: "AI 모델", ETC: "기타",
}

/** 카드 머리 색(목업 08) — 유형마다 다르게. */
export const USE_CASE_TONE: Record<string, { head: string; text: string; badge: BadgeTone }> = {
  SERVICE: { head: "bg-[#e9f7ec]", text: "text-[#1b5e20]", badge: "data" },
  REPORT: { head: "bg-[#e9f0fb]", text: "text-[#063a74]", badge: "api" },
  MODEL: { head: "bg-[#f3e8fb]", text: "text-[#5b1f84]", badge: "model" },
  ETC: { head: "bg-[#fff6dc]", text: "text-[#7a5400]", badge: "plain" },
}

export const ASSET_KIND_LABEL: Record<AssetKind, string> = {
  dataset: "데이터셋", api: "API", mlflow: "MLflow 모델", oci: "OCI 모델", agent: "AI Agent", mcp: "MCP Server",
}

/** 사용 데이터의 포털 상세 주소. */
export function assetHref(kind: AssetKind, ref: string): string | null {
  switch (kind) {
    case "dataset": return /^\d+$/.test(ref) ? hubDatasetHref(Number(ref)) : null
    case "api": return hubApiHref(ref)
    case "mlflow": return hubModelHref(ref)
    case "oci": return hubOciModelHref(ref)
    case "agent": return hubAgentHref(ref)
    case "mcp": return hubMcpHref(ref)
  }
}

/** datetime-local 입력값 ↔ ISO. 빈 값은 null. */
export function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return ""
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ""
  const p = (n: number) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}

export function fromLocalInput(v: string): string | null {
  if (!v) return null
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? null : d.toISOString()
}

/** 점검 기간 표시 — "2026-11-30 22:00 ~ 2026-12-01 02:00". */
export function maintRange(start: string | null, end: string | null): string {
  const f = (v: string | null) => toLocalInput(v).replace("T", " ")
  if (!start && !end) return ""
  return `${f(start)} ~ ${f(end)}`
}

/** HTML 본문이 비었는지(태그 · 공백만) — 이미지가 있으면 비지 않았다. */
export function isBlankHtml(html: string): boolean {
  if (/<img\b/i.test(html)) return false
  return html.replace(/<[^>]*>|&nbsp;|\s/g, "") === ""
}
