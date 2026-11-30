// 스키마 변경 이력의 "이름 변경 후보"(TODO-DSET-001) 표시 문구 — 값 옮기기 결과 · 후보 상태.

import type { RenameCandidate, RenameCandidateResult } from "@/features/datasets/api"

const LABELS: Record<string, string> = {
  display_name: "논리명",
  description: "설명",
  pii_type: "개인정보 유형",
  unit: "단위",
  calculation: "산정기준",
}

export function curatedLabel(attr: string): string {
  return LABELS[attr] ?? attr
}

/** 후보에 담긴 옮길 값 — "설명 · 개인정보 유형 · 용어 매핑 1개" (없으면 빈 문자열). */
export function curatedSummary(c: RenameCandidate): string {
  const parts = Object.keys(c.curated ?? {}).map(curatedLabel)
  if (c.terms?.length) parts.push(`용어 매핑 ${c.terms.length}개`)
  return parts.join(" · ")
}

/** [값 옮기기] 결과 안내 — 옮긴 칸과 이미 값이 있어 건너뛴 칸. */
export function applyResultMessage(r: RenameCandidateResult): string {
  const moved = r.applied.map(curatedLabel)
  if (r.terms_restored.length) moved.push(`용어 매핑 ${r.terms_restored.length}개`)
  let msg = `${r.from} → ${r.to}: ` + (moved.length ? `${moved.join(" · ")} 을(를) 옮겼습니다.` : "옮길 값이 없었습니다.")
  if (r.skipped.length) msg += ` 이미 값이 있어 건너뜀: ${r.skipped.map(curatedLabel).join(" · ")}`
  return msg
}

/** 처리한 후보의 상태 문구 — 대기 중이면 null. */
export function candidateStatusText(c: RenameCandidate): string | null {
  if (!c.status || c.status === "pending") return null
  const who = c.by ? `${c.by} 님이 ` : ""
  return c.status === "applied" ? `${who}값을 옮겼습니다.` : `${who}무시했습니다.`
}
