/**
 * 마이페이지 표시 규칙(TODO-UI-008) — 관심 데이터 종류 이름 · 주소, 최근 변경 표현, 알림 종류.
 */

import { hubAgentHref, hubApiHref, hubDatasetHref, hubModelHref } from "./format"
import type { FavoriteType } from "./mine-api"

export const FAVORITE_LABEL: Record<FavoriteType, string> = { dataset: "데이터셋", api: "API", model: "AI 모델", agent: "AI 에이전트" }

export function favoriteHref(kind: FavoriteType, key: string): string {
  switch (kind) {
    case "dataset": return hubDatasetHref(Number(key))
    case "api": return hubApiHref(key)
    case "model": return hubModelHref(key)
    case "agent": return hubAgentHref(key)
  }
}

/** "오늘 수정" · "어제 수정" · "3일 전 수정" · "2주 전 수정" · 그보다 오래면 날짜(목업 13). */
export function changedAgo(value: string | null | undefined, now: Date = new Date()): string {
  if (!value) return ""
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return ""
  const day = (x: Date) => Date.UTC(x.getFullYear(), x.getMonth(), x.getDate())
  const days = Math.round((day(now) - day(d)) / 86_400_000)
  if (days <= 0) return "오늘 수정"
  if (days === 1) return "어제 수정"
  if (days < 14) return `${days}일 전 수정`
  if (days < 56) return `${Math.floor(days / 7)}주 전 수정`
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")} 수정`
}

/** 알림 종류 — 배지 이름과 색(목업 13 알림). */
export const NOTIFY_KINDS = [
  { key: "ACCESS", label: "이용 신청", cls: "bg-[#e8f5e9] text-[#1b5e20]" },
  { key: "REQUEST", label: "요청", cls: "bg-[#e6eefb] text-[#063a74]" },
  { key: "ALERT", label: "변경 · 신고", cls: "bg-[#fdeedd] text-[#8a3b00]" },
  { key: "MENTION", label: "멘션", cls: "bg-[#eef0f2] text-[#33363d]" },
  { key: "NOTICE", label: "공지", cls: "bg-[#fde2e2] text-[#8f1d1d]" },
] as const

export function notifyKind(kind: string): { label: string; cls: string } {
  return NOTIFY_KINDS.find((k) => k.key === kind) ?? { label: "알림", cls: "bg-[#eef0f2] text-[#33363d]" }
}

/** 품질 점수 막대 색 — 80 미만이면 주황(목업 14). */
export function qualityTone(score: number | null): string {
  return score == null ? "bg-[#cdd1d5]" : score < 80 ? "bg-[#8a3b00]" : "bg-[#063a74]"
}

/** 새 비밀번호 규칙(관리 콘솔 계정 설정과 같음) — 문제 문구, 없으면 null. 최종 판정은 서버. */
export function passwordProblem(pw: string, confirm: string): string | null {
  if (pw.length < 8) return "8자 이상이어야 합니다."
  if (!/[a-z]/.test(pw)) return "소문자를 1자 이상 넣어 주세요."
  if (!/\d/.test(pw)) return "숫자를 1자 이상 넣어 주세요."
  if (pw !== confirm) return "새 비밀번호 확인이 다릅니다."
  return null
}
