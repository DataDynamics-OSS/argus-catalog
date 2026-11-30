// Excel 일괄 등록 화면 도우미 (TODO-CAT-008) — 라벨 · 위치 문구 · 결과 CSV.
import type { BulkImportAction, BulkImportIssue, BulkImportMode, BulkImportResponse } from "./api"

export const ACTION_LABEL: Record<BulkImportAction, string> = {
  created: "새로 만듦",
  updated: "갱신",
  unchanged: "변경 없음",
  skipped: "건너뜀",
  failed: "실패",
}

export const MODE_OPTIONS: { value: BulkImportMode; label: string; hint: string }[] = [
  { value: "skip", label: "건너뛰기", hint: "이미 있는 데이터셋은 그대로 둡니다." },
  { value: "fill_empty", label: "빈 칸만 채우기", hint: "비어 있는 항목 · 컬럼 설명만 채웁니다. 컬럼을 더하거나 빼지 않습니다." },
  {
    value: "overwrite",
    label: "덮어쓰기",
    hint: "적힌 항목을 파일 값으로 바꿉니다. 직접 등록 데이터셋의 컬럼은 파일의 컬럼으로 교체됩니다(파일에 없는 컬럼은 삭제).",
  },
]

/** "컬럼 시트 12행 · 타입" */
export function issueWhere(i: BulkImportIssue): string {
  return [i.row != null ? `${i.sheet} ${i.row}행` : i.sheet, i.column].filter(Boolean).join(" · ")
}

function csvCell(v: string | number | null | undefined): string {
  const s = v == null ? "" : String(v)
  // 수식 주입 방지 — =, +, -, @ 로 시작하면 앞에 ' 를 붙인다
  const safe = /^[=+\-@]/.test(s) ? `'${s}` : s
  return /[",\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe
}

/** 결과 CSV(엑셀용 BOM) — 데이터셋마다 동작, 오류 · 경고는 한 줄씩. */
export function resultCsv(resp: BulkImportResponse): string {
  const rows: (string | number | null)[][] = [["경로", "동작", "데이터셋 ID", "구분", "시트", "행", "열", "내용"]]
  for (const w of resp.file_warnings) rows.push(["", "", "", "경고", w.sheet, w.row, w.column, w.message])
  for (const r of resp.results) {
    const base = [r.path, ACTION_LABEL[r.action], r.dataset_id]
    if (r.errors.length + r.warnings.length + r.changes.length === 0) rows.push([...base, "", "", "", "", ""])
    for (const e of r.errors) rows.push([...base, "오류", e.sheet, e.row, e.column, e.message])
    for (const w of r.warnings) rows.push([...base, "경고", w.sheet, w.row, w.column, w.message])
    for (const c of r.changes) rows.push([...base, "변경", "", "", "", c])
  }
  return "﻿" + rows.map((r) => r.map(csvCell).join(",")).join("\r\n") + "\r\n"
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement("a")
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}
