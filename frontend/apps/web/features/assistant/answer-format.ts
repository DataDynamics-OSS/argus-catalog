/**
 * AI 어시스턴트 답변 표시 보조 — 화면(chat-panel)과 단위 테스트가 함께 쓰는 순수 함수 (TODO-AST-002 · 005 · 006 · 007 · 009).
 */

import { datasetRefs, isObj, str } from "./dataset-index"
import type { ToolCall } from "./use-assistant-stream"

/**
 * 스트리밍 중 아직 닫히지 않은 코드 펜스를 임시로 닫는다(TODO-AST-007).
 * 여는 ``` · ~~~ 가 홀수 개면 끝에 같은 펜스를 붙여, 쓰는 동안에도 코드 블록으로 그린다(원문 기호가 보였다 바뀌며 출렁이지 않게).
 */
export function closeOpenFence(text: string): string {
  let open: string | null = null
  for (const line of text.split("\n")) {
    const m = /^ {0,3}(`{3,}|~{3,})/.exec(line)
    if (!m) continue
    const fence = m[1]!
    if (open === null) open = fence
    // 닫는 펜스는 같은 문자로, 여는 것 이상 길이, 뒤에 정보 문자열 없이
    else if (fence[0] === open[0] && fence.length >= open.length && line.trim() === fence) open = null
  }
  if (open === null) return text
  return `${text}${text.endsWith("\n") ? "" : "\n"}${open}`
}

/** 표 칸이 숫자(천 단위 쉼표 · 소수 · 부호 · % · 단위 없는 값)인지 — 숫자 칸은 오른쪽 정렬한다(TODO-AST-002). */
export function isNumericCell(text: string): boolean {
  const t = text.trim()
  return t !== "" && /^[-+]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?%?$/.test(t)
}

/** 이 답변의 도구 결과에 나온 데이터셋(중복 없이, 나온 순서) — 답변 끝 "참고" 칩(TODO-AST-005). */
export function turnSources(calls: ToolCall[]): { id: number; name: string }[] {
  const seen = new Set<number>()
  const out: { id: number; name: string }[] = []
  for (const call of calls) {
    for (const ref of datasetRefs(call)) {
      if (seen.has(ref.id)) continue
      seen.add(ref.id)
      out.push(ref)
    }
  }
  return out
}

/** SQL 비교용 정규화 — 공백 · 대소문자 · 끝 세미콜론 차이는 같은 쿼리로 본다. */
export function normalizeSql(sql: string): string {
  return sql.replace(/\s+/g, " ").replace(/;\s*$/, "").trim().toLowerCase()
}

export type SqlValidation = {
  valid: boolean
  reason: string
  /** 카탈로그와 대조했는지(TODO-038) — false 면 조회 전용 여부만 본 결과 */
  catalogChecked: boolean
  /** 카탈로그에 없는 테이블 · 스키마에 없는 컬럼(`테이블.컬럼`, 한정자 없으면 컬럼만)을 합친 목록 */
  missing: string[]
}

/** validate_sql 결과에서 없는 테이블 · 컬럼 이름(TODO-038). */
export function sqlCheckSummary(r: Record<string, unknown>): { missingTables: string[]; missingColumns: string[]; missing: string[] } {
  const missingTables = Array.isArray(r.missing_tables) ? r.missing_tables.map(str).filter(Boolean) : []
  const missingColumns = Array.isArray(r.missing_columns)
    ? r.missing_columns.filter(isObj).map((c) => (str(c.table) ? `${str(c.table)}.${str(c.column)}` : str(c.column))).filter(Boolean)
    : []
  return { missingTables, missingColumns, missing: [...missingTables, ...missingColumns] }
}

/**
 * 코드 블록의 SQL 을 어시스턴트가 validate_sql 로 검증했으면 그 결과(TODO-AST-006).
 * 같은 SQL 을 여러 번 검증했으면 마지막 결과 — 고쳐서 다시 통과시킨 경우를 반영한다.
 */
export function findSqlValidation(calls: ToolCall[], sql: string): SqlValidation | null {
  const key = normalizeSql(sql)
  if (!key) return null
  let found: SqlValidation | null = null
  for (const call of calls) {
    if (call.name !== "validate_sql" || !isObj(call.result)) continue
    if (normalizeSql(str(call.args?.sql)) !== key) continue
    found = {
      valid: call.result.valid === true, reason: str(call.result.reason),
      catalogChecked: call.result.catalog_checked === true, missing: sqlCheckSummary(call.result).missing,
    }
  }
  return found
}

/** 코드 블록 위 검증 배지 문구 — 없는 이름이 있으면 그 이름을, 아니면 거부 사유를(TODO-038). */
export function sqlBadgeText(check: SqlValidation): string {
  if (check.valid) return check.catalogChecked ? "조회 전용 · 카탈로그 대조 통과" : "조회 전용 검증 통과"
  if (check.missing.length) return `카탈로그에 없는 이름 — ${check.missing.join(", ")}`
  return `검증 거부${check.reason ? ` — ${check.reason}` : ""}`
}

/** 답변 시각 — 오늘이면 시:분, 올해면 월/일 시:분, 그 밖은 연-월-일 시:분(TODO-AST-009). */
export function formatAnswerTime(at: number, now: number = Date.now()): string {
  const d = new Date(at)
  const n = new Date(now)
  const p = (v: number) => String(v).padStart(2, "0")
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}`
  if (d.toDateString() === n.toDateString()) return hm
  if (d.getFullYear() === n.getFullYear()) return `${d.getMonth() + 1}/${d.getDate()} ${hm}`
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${hm}`
}

/** react-markdown 이 렌더러에 넘기는 hast 노드 중 쓰는 부분. */
export type HastNode = { type: string; value?: string; tagName?: string; children?: HastNode[] }

/** hast 노드의 글자만 이어 붙인다 — 표 열이 숫자인지 판단할 때. */
function hastText(n: HastNode): string {
  if (n.type === "text") return n.value ?? ""
  return (n.children ?? []).map(hastText).join("")
}
function hastRows(table: HastNode | undefined): HastNode[][] {
  const rows: HastNode[][] = []
  const walk = (n: HastNode) => {
    if (n.tagName === "tr") rows.push((n.children ?? []).filter((c) => c.tagName === "td" || c.tagName === "th"))
    else for (const c of n.children ?? []) walk(c)
  }
  if (table) walk(table)
  return rows
}

/** 본문 칸이 모두 숫자(빈 칸 제외, 하나 이상)인 열 번호(1부터) — 머리글까지 오른쪽 정렬한다(TODO-AST-002). */
export function numericColumns(table: HastNode | undefined): number[] {
  const body = hastRows(table).filter((r) => r.every((c) => c.tagName === "td"))
  const width = Math.max(0, ...body.map((r) => r.length))
  const cols: number[] = []
  for (let i = 0; i < width; i++) {
    const cells = body.map((r) => (r[i] ? hastText(r[i]!).trim() : "")).filter(Boolean)
    if (cells.length > 0 && cells.every(isNumericCell)) cols.push(i + 1)
  }
  return cols
}
