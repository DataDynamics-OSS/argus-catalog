import type { VersionSuggestion, VersionSuggestionChange } from "./api"

/** 주요 변경 종류의 화면 이름 (TODO-096 — 버전 올림 제안의 기준) */
export const CHANGE_KIND_LABELS: Record<VersionSuggestionChange["kind"], string> = {
  DROP: "컬럼 삭제",
  TYPE: "타입 변경",
  PK: "기본키 변경",
}

/** 종류별 건수 요약 — "컬럼 삭제 2 · 타입 변경 1". 같은 컬럼이 여러 번 바뀌어도 한 번으로 센다. */
export function summarizeChanges(changes: VersionSuggestionChange[]): string {
  const order: VersionSuggestionChange["kind"][] = ["DROP", "TYPE", "PK"]
  return order
    .map((k) => [k, new Set(changes.filter((c) => c.kind === k).map((c) => c.field)).size] as const)
    .filter(([, n]) => n > 0)
    .map(([k, n]) => `${CHANGE_KIND_LABELS[k]} ${n}`)
    .join(" · ")
}

/**
 * '버전 올리기' 가 채울 값 — 제안 라벨이 없으면(모르는 모양) 지금 버전을 그대로 두고 담당자가 고친다.
 * 노트는 지금 적힌 노트가 있으면 그 뒤에 덧붙이지 않고 초안으로 바꾼다(새 버전의 노트이므로).
 */
export function bumpFormValues(
  s: Pick<VersionSuggestion, "suggested_version" | "suggested_notes" | "current_version">,
): { data_version: string; version_notes: string } {
  return {
    data_version: s.suggested_version ?? s.current_version ?? "",
    version_notes: s.suggested_notes ?? "",
  }
}
