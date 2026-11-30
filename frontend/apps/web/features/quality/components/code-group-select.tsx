"use client"

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"
import { codeGroupExpected, codeGroupRef } from "@/features/datasets/quality-rules"
import type { QualityCodeGroupOption } from "@/features/quality/api"

/**
 * 허용 값 규칙 · 품질 지표의 표준 코드 그룹 선택(TODO-096 · TODO-160) — 기준값은 `{"code_group_id": N}` 로 둔다.
 * groups 가 null 이면 불러오는 중. 지금 연결된 그룹이 목록에 없으면(지워짐) "찾을 수 없는 코드 그룹" 으로 보인다.
 */
export function QualityCodeGroupSelect({ groups, expected, onChange, disabled = false }: {
  groups: QualityCodeGroupOption[] | null
  expected: string
  onChange: (expected: string) => void
  disabled?: boolean
}) {
  const current = codeGroupRef(expected)
  return (
    <>
      <Select disabled={disabled || groups === null} value={current != null ? String(current) : ""}
        onValueChange={(v) => onChange(codeGroupExpected(Number(v)))}>
        <SelectTrigger className="h-9">
          <SelectValue placeholder={groups === null ? "코드 그룹을 불러오는 중…" : "코드 그룹 선택"} />
        </SelectTrigger>
        <SelectContent>
          {current != null && !groups?.some((g) => g.id === current) && (
            <SelectItem value={String(current)}>#{current} (찾을 수 없는 코드 그룹)</SelectItem>
          )}
          {(groups ?? []).map((g) => (
            <SelectItem key={g.id} value={String(g.id)}>
              {g.dictionary_name ? `${g.dictionary_name} › ` : ""}{g.name}
              <span className="text-muted-foreground"> — 코드 값 {g.value_count}개
                {g.sample_values.length > 0 ? ` (${g.sample_values.join(" · ")}${g.value_count > g.sample_values.length ? " …" : ""})` : ""}
              </span>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <p className="text-xs">
        {groups !== null && groups.length === 0
          ? "데이터 표준에 코드 그룹이 없습니다 — 데이터 표준 화면에서 코드 그룹과 코드 값을 먼저 만드세요."
          : "진단할 때마다 그 그룹의 사용 중인 코드 값을 허용 값으로 씁니다 — 코드 값을 고치면 다음 진단부터 반영됩니다."}
      </p>
    </>
  )
}
