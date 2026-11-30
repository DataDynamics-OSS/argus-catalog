"use client"

/**
 * 포털 데이터셋 상세의 포털 전용 화면(TODO-UI-009) — 관리 콘솔 탭과 같은 API 를 읽고, 데이터 요청 지원센터 화면 문법으로 그린다:
 * 회색 안내 상자 → 숫자 카드 → 구획 제목 + 위쪽 2px 선 표 → ※ 각주. 편집 · 실행은 관리 콘솔에서.
 */

import Link from "next/link"
import { useEffect, useState } from "react"

import { authFetch } from "@/features/auth/auth-fetch"
import {
  fetchAiReadyCheck, fetchSchemaHistory, type AiReadyCheck, type AiReadyRate, type AiReadyStatus, type SchemaChangeEntry,
  type SchemaSnapshot,
} from "@/features/datasets/api"
import { STATUS_LABEL as AI_STATUS_LABEL } from "@/features/datasets/components/ai-ready-check-tab"
import { datasetHref } from "@/features/datasets/links"
import { checkTypeLabel } from "@/features/quality/check-types"
import { errorMessage } from "@/lib/notify"

import { ymd } from "./format"

// ---------------------------------------------------------------------------- 공용 조각

export function HubNote({ children }: { children: React.ReactNode }) {
  return <p className="mb-8 rounded-lg bg-[#f4f5f6] px-6 py-4 text-[15px] leading-relaxed">{children}</p>
}

export function HubH2({ children, aside }: { children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-2">
      <h2 className="text-2xl font-extrabold">{children}</h2>
      {aside}
    </div>
  )
}

export function Footnote({ children }: { children: React.ReactNode }) {
  return <p className="mt-2 text-[13px] text-[#464c53]">※ {children}</p>
}

export function Loading() {
  return <p className="py-12 text-center text-sm text-[#464c53]">불러오는 중…</p>
}

export function Problem({ text }: { text: string }) {
  return <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-6 py-4 text-[15px] text-[#8f1d1d]">{text}</p>
}

const TONE = {
  good: "bg-[#e8f5e9] text-[#1b5e20]",
  warn: "bg-[#fdeedd] text-[#8a3b00]",
  bad: "bg-[#fde2e2] text-[#8f1d1d]",
  none: "bg-[#eef0f2] text-[#464c53]",
} as const
export type Tone = keyof typeof TONE

export function Pill({ tone, children }: { tone: Tone; children: React.ReactNode }) {
  return <span className={`inline-block whitespace-nowrap rounded px-2 py-0.5 text-xs font-bold ${TONE[tone]}`}>{children}</span>
}

/** 숫자 카드 — 큰 수 + (있으면) 막대 + 작은 설명(목업 02 AI-Ready). */
export function Metric({ label, value, unit, bar, note, badge }: {
  label: string
  value: string
  unit?: string
  bar?: number | null
  note?: string
  badge?: React.ReactNode
}) {
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-[#cdd1d5] px-6 py-5">
      <span className="text-[15px] text-[#33363d]">{label}</span>
      {badge ?? (
        <span className="text-[#063a74]">
          <b className="text-[32px] font-extrabold leading-none">{value}</b>
          {unit && <span className="ml-1 text-sm text-[#464c53]">{unit}</span>}
        </span>
      )}
      {bar != null && (
        <span className="h-2 overflow-hidden rounded bg-[#e6e8ea]" aria-hidden>
          <span className="block h-full bg-[#063a74]" style={{ width: `${Math.max(0, Math.min(100, bar))}%` }} />
        </span>
      )}
      {note && <span className="text-[13px] text-[#464c53]">{note}</span>}
    </div>
  )
}

export const TABLE = "w-full border-t-2 border-[#1e2124] text-sm"
export const TH = "px-3 py-3 text-left font-bold"
export const TD = "px-3 py-3 align-top"

// ---------------------------------------------------------------------------- 품질 · AI-Ready

type QualityScore = { score: number; total_rules: number; passed_rules: number; failed_rules: number; scored_at?: string }
type QualityResult = {
  id: number | null; rule_id: number; rule_name: string | null; check_type: string | null; column_name: string | null
  passed: string | null; actual_value: string | null; detail: string | null; severity: string | null; checked_at: string | null
  carried_forward?: boolean
}

async function getJson<T>(url: string): Promise<T | null> {
  const res = await authFetch(url)
  if (res.status === 404) return null
  if (!res.ok) throw new Error(`품질 정보를 불러오지 못했습니다. (HTTP ${res.status})`)
  return res.json()
}

function resultTone(r: QualityResult): [Tone, string] {
  if (r.passed === "true") return ["good", "통과"]
  if (r.passed === "false") return [r.severity === "WARNING" ? "warn" : "bad", r.severity === "WARNING" ? "경고" : "실패"]
  return ["none", "미평가"]
}

const AI_TONE: Record<AiReadyStatus | "UNKNOWN", Tone> = { PASS: "good", FAIL: "bad", NA: "none", UNKNOWN: "warn" }

function rateText(r: AiReadyRate): string {
  return r.rate == null ? "–" : `${r.rate}`
}

/** 품질 · AI-Ready 탭 — 품질 점수 · 점검 결과와 AI-Ready 점검표를 한 화면에. */
export function HubQualityView({ datasetId, manageable }: { datasetId: number; manageable: boolean }) {
  const [score, setScore] = useState<QualityScore | null | undefined>(undefined)
  const [results, setResults] = useState<QualityResult[] | null>(null)
  const [ai, setAi] = useState<AiReadyCheck | null | undefined>(undefined)
  const [error, setError] = useState<string | null>(null)
  // 점검표는 기본으로 손볼 항목(미흡 · 판정 필요)만 — 전체는 펼쳐서
  const [allItems, setAllItems] = useState(false)

  useEffect(() => {
    let alive = true
    const base = `/api/v1/quality/datasets/${datasetId}`
    Promise.all([getJson<QualityScore>(`${base}/score`), getJson<QualityResult[]>(`${base}/results`)])
      .then(([s, r]) => { if (alive) { setScore(s); setResults(r ?? []) } })
      .catch((e) => alive && setError(errorMessage(e) ?? "품질 정보를 불러오지 못했습니다."))
    fetchAiReadyCheck(datasetId).then((v) => alive && setAi(v)).catch(() => alive && setAi(null))
    return () => { alive = false }
  }, [datasetId])

  if (error) return <Problem text={error} />
  if (score === undefined || results === null || ai === undefined) return <Loading />

  // 실패 → 경고 → 미평가 → 통과 순, 같은 판정이면 규칙 이름순
  const order = (r: QualityResult) => (r.passed === "false" ? (r.severity === "WARNING" ? 1 : 0) : r.passed == null ? 2 : 3)
  const sorted = [...results].sort((a, b) => order(a) - order(b) || (a.rule_name ?? "").localeCompare(b.rule_name ?? ""))
  const lastChecked = results.map((r) => r.checked_at).filter(Boolean).sort().at(-1) ?? score?.scored_at ?? null
  const pending = (i: AiReadyCheck["items"][number]) => i.status === "FAIL" || i.status == null
  const shownItems = ai ? ai.items.filter((i) => allItems || pending(i)) : []
  const groups = Array.from(new Set(shownItems.map((i) => i.group)))

  return (
    <>
      <HubNote>
        이 데이터를 믿고 써도 되는지 보는 화면입니다. <b>품질 점수</b>는 데이터 소유자가 정한 점검 규칙을 통과한 비율이고,{" "}
        <b>AI-Ready</b>는 AI 학습 · 활용에 필요한 정보(설명 · 출처 · 이용 조건 · 결측 등)를 갖췄는지 보는 점검표입니다.
      </HubNote>

      <div className="mb-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Metric label="품질 점수" value={score ? String(Math.round(score.score)) : "–"} unit={score ? "점" : undefined} bar={score?.score ?? null}
          note={score ? `규칙 ${score.total_rules}개 중 ${score.passed_rules}개 통과` : "아직 진단하지 않았습니다"} />
        <Metric label="AI-Ready 필수 항목 충족률" value={ai ? rateText(ai.required) : "–"} unit={ai?.required.rate != null ? "%" : undefined}
          bar={ai?.required.rate ?? null} note={ai ? `${ai.required.passed} / ${ai.required.total} 항목 충족` : undefined} />
        <Metric label="AI-Ready 권장 항목 충족률" value={ai ? rateText(ai.recommended) : "–"} unit={ai?.recommended.rate != null ? "%" : undefined}
          bar={ai?.recommended.rate ?? null} note={ai ? `${ai.recommended.passed} / ${ai.recommended.total} 항목 충족` : undefined} />
        <Metric label="AI-Ready 최소 요건" value="" note="공유 · 학습에 쓰기 위한 최소 조건"
          badge={ai ? <span><Pill tone={ai.min_requirements.met ? "good" : "bad"}>{ai.min_requirements.met ? "충족" : "미충족"}</Pill></span> : <span className="text-[#464c53]">–</span>} />
      </div>

      <section className="mb-12">
        <HubH2 aside={lastChecked && <span className="text-sm text-[#464c53]">최근 진단 {ymd(lastChecked)}</span>}>품질 점검 결과</HubH2>
        {sorted.length === 0 ? (
          <p className="rounded-xl border border-dashed border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">
            정해진 점검 규칙이 없습니다. 품질 점검이 필요하면 데이터 소유자에게 알려 주세요.
          </p>
        ) : (
          <div className="relative overflow-x-auto">
            <table className={`${TABLE} min-w-[760px]`}>
              <thead className="bg-[#f4f5f6]">
                <tr><th className={TH}>점검 규칙</th><th className={TH}>컬럼</th><th className={TH}>점검 방식</th><th className={TH}>결과</th><th className={TH}>실제 값</th></tr>
              </thead>
              <tbody>
                {sorted.map((r) => {
                  const [tone, label] = resultTone(r)
                  return (
                    <tr key={r.rule_id} className="border-b border-[#e6e8ea]">
                      <td className={TD}><b>{r.rule_name ?? `규칙 #${r.rule_id}`}</b>{r.detail && r.passed === "false" && <span className="mt-0.5 block text-[13px] text-[#464c53]">{r.detail}</span>}</td>
                      <td className={`${TD} font-mono text-[13px]`}>{r.column_name ?? "테이블 전체"}</td>
                      <td className={TD}>{checkTypeLabel(r.check_type)}</td>
                      <td className={TD}><Pill tone={tone}>{label}</Pill>{r.carried_forward && <span className="ml-1 text-xs text-[#464c53]">이전 결과</span>}</td>
                      <td className={`${TD} max-w-[240px] break-words text-[#33363d]`}>{r.actual_value ?? "–"}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        <Footnote>실패는 기준에 못 미친 규칙, 경고는 참고용 규칙입니다. 미평가는 아직 진단하지 않았거나 이 데이터에 적용할 수 없는 규칙으로, 점수에서 뺍니다.</Footnote>
      </section>

      {ai && (
        <>
          <section className="mb-12">
            <HubH2>AI-Ready 최소 요건 점검</HubH2>
            <div className="relative overflow-x-auto">
              <table className={`${TABLE} min-w-[560px]`}>
                <thead className="bg-[#f4f5f6]"><tr><th className={`${TH} w-[110px]`}>판정</th><th className={TH}>요건</th><th className={TH}>근거</th></tr></thead>
                <tbody>
                  {ai.min_requirements.checks.map((c) => (
                    <tr key={c.key} className="border-b border-[#e6e8ea]">
                      <td className={TD}><Pill tone={c.met == null ? "warn" : c.met ? "good" : "bad"}>{c.met == null ? "판정 전" : c.met ? "충족" : "미충족"}</Pill></td>
                      <td className={`${TD} font-bold`}>{c.label}</td>
                      <td className={`${TD} text-[#33363d]`}>{c.detail || "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="mb-12">
            <HubH2 aside={<span className="text-sm text-[#464c53]">적정 {ai.counts.PASS} · 미흡 {ai.counts.FAIL} · 해당없음 {ai.counts.NA} · 판정 필요 {ai.counts.UNKNOWN}</span>}>
              AI-Ready 점검표
            </HubH2>
            <div className="relative overflow-x-auto">
              <table className={`${TABLE} min-w-[760px]`}>
                <thead className="bg-[#f4f5f6]">
                  <tr><th className={`${TH} w-[90px]`}>구분</th><th className={TH}>점검 항목</th><th className={`${TH} w-[110px]`}>판정</th><th className={TH}>근거</th></tr>
                </thead>
                {groups.length === 0 && (
                  <tbody><tr><td colSpan={4} className="px-3 py-8 text-center text-[15px] text-[#464c53]">손볼 항목이 없습니다 — 모든 항목이 적정이거나 해당없음입니다.</td></tr></tbody>
                )}
                {groups.map((g) => (
                  <tbody key={g}>
                    <tr className="border-b border-[#e6e8ea] bg-[#fafbfc]"><td colSpan={4} className="px-3 py-2 text-[13px] font-bold text-[#33363d]">{g}</td></tr>
                    {shownItems.filter((i) => i.group === g).map((i) => (
                      <tr key={i.key} className="border-b border-[#e6e8ea]">
                        <td className={TD}><span className="text-[13px]">{i.level === "REQUIRED" ? "필수" : "권장"}</span></td>
                        <td className={TD}>{i.text}</td>
                        <td className={TD}><Pill tone={AI_TONE[i.status ?? "UNKNOWN"]}>{AI_STATUS_LABEL[i.status ?? "UNKNOWN"]}</Pill></td>
                        <td className={`${TD} text-[#33363d]`}>{i.evidence || "–"}</td>
                      </tr>
                    ))}
                  </tbody>
                ))}
              </table>
            </div>
            <div className="mt-3 flex justify-center">
              <button type="button" onClick={() => setAllItems((v) => !v)} aria-expanded={allItems}
                className="cursor-pointer rounded-md border border-[#cdd1d5] px-5 py-2.5 text-sm font-bold hover:bg-[#f4f5f6]">
                {allItems ? "손볼 항목만 보기" : `전체 ${ai.items.length}개 항목 보기`}
              </button>
            </div>
            <Footnote>
              {allItems ? "전체 항목입니다." : "미흡 · 판정 필요 항목만 보입니다."} 충족률은 적정 항목 수 ÷ (전체 − 해당없음)이고, 판정 필요 항목은 데이터 소유자가 확인해 판정합니다.
            </Footnote>
          </section>
        </>
      )}

      {manageable && (
        <div className="flex flex-wrap justify-center gap-3">
          <Link href={datasetHref(datasetId, "quality")} className="rounded-md bg-[#063a74] px-6 py-3 text-[15px] font-bold text-white">품질 규칙 · 정밀 진단 관리</Link>
          <Link href={datasetHref(datasetId, "ai-ready")} className="rounded-md border border-[#cdd1d5] px-6 py-3 text-[15px] font-bold">AI-Ready 판정 · 내보내기</Link>
        </div>
      )}
    </>
  )
}

// ---------------------------------------------------------------------------- 변경 이력

const CHANGE_LABEL: Record<SchemaChangeEntry["type"], [Tone, string]> = { ADD: ["good", "추가"], MODIFY: ["warn", "변경"], DROP: ["bad", "삭제"] }

/** 스냅숏 속성 이름 → 화면 이름(스키마 탭 머리글과 같게). */
const FIELD_LABEL: Record<string, string> = {
  field_type: "타입", native_type: "원천 타입", nullable: "NULL 허용", is_primary_key: "PK", is_unique: "고유",
  is_indexed: "인덱스", is_partition_key: "파티션", is_distribution_key: "분산", description: "설명", display_name: "논리명",
  ordinal: "순서", unit: "단위", calculation: "산정기준",
}

function fieldValue(v: string | undefined): string {
  if (v == null || v === "") return "없음"
  return v === "true" ? "예" : v === "false" ? "아니오" : v
}

/**
 * 한 건의 변경 — 추가는 "컬럼 (타입)", 변경은 "컬럼: 원천 타입 A → B, 인덱스 아니오 → 예".
 * 대소문자만 다른 값(원천 타입 표기 변경 등)은 실제 변경이 아니라 뺀다.
 */
export function changeText(c: SchemaChangeEntry): string {
  if (c.type === "ADD") return c.after?.field_type ? `${c.field} (${c.after.field_type})` : c.field
  if (c.type === "DROP") return c.field
  const keys = Array.from(new Set([...Object.keys(c.before ?? {}), ...Object.keys(c.after ?? {})]))
    .filter((k) => (c.before?.[k] ?? "").toLowerCase() !== (c.after?.[k] ?? "").toLowerCase())
  const parts = keys.map((k) => `${FIELD_LABEL[k] ?? k} ${fieldValue(c.before?.[k])} → ${fieldValue(c.after?.[k])}`)
  return parts.length ? `${c.field}: ${parts.join(", ")}` : `${c.field}: 표기만 바뀜`
}

/** 변경 이력 — 동기화 때마다 남는 스키마 스냅숏(최근 20개). */
export function HubSchemaHistory({ datasetId }: { datasetId: number }) {
  const [items, setItems] = useState<SchemaSnapshot[] | null>(null)
  const [total, setTotal] = useState(0)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    fetchSchemaHistory(datasetId, 1, 20)
      .then((d) => { if (alive) { setItems(d.items); setTotal(d.total) } })
      .catch((e) => alive && setError(errorMessage(e) ?? "변경 이력을 불러오지 못했습니다."))
    return () => { alive = false }
  }, [datasetId])

  return (
    <section>
      <HubH2 aside={items && <span className="text-sm text-[#464c53]">스냅숏 {items.length} / {total}</span>}>스키마 변경 이력</HubH2>
      {error ? <Problem text={error} /> : !items ? <Loading /> : items.length === 0 ? (
        <p className="rounded-xl border border-dashed border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">
          스키마 변경 이력이 없습니다. 원천에서 다시 수집하면 컬럼 추가 · 삭제 · 타입 변경이 여기에 남습니다.
        </p>
      ) : (
        <div className="relative overflow-x-auto">
          <table className={`${TABLE} min-w-[640px]`}>
            <thead className="bg-[#f4f5f6]">
              <tr><th className={`${TH} w-[130px]`}>수집 일시</th><th className={`${TH} w-[80px]`}>컬럼 수</th><th className={TH}>변경 내역</th></tr>
            </thead>
            <tbody>
              {items.map((s) => (
                <tr key={s.id} className="border-b border-[#e6e8ea]">
                  <td className={`${TD} whitespace-nowrap`}>{s.synced_at ? new Date(s.synced_at).toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" }) : "–"}</td>
                  <td className={TD}>{s.field_count}</td>
                  <td className={TD}>
                    {s.changes.length === 0 ? <span className="text-[#464c53]">{s.change_summary || "첫 수집 — 기준 스냅숏"}</span> : (
                      <ul className="flex flex-col gap-1">
                        {s.changes.map((c, i) => {
                          const [tone, label] = CHANGE_LABEL[c.type]
                          return (
                            <li key={`${c.type}-${c.field}-${i}`} className="flex items-start gap-2">
                              <Pill tone={tone}>{label}</Pill>
                              <span className="font-mono text-[13px] break-all">{changeText(c)}</span>
                            </li>
                          )
                        })}
                      </ul>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Footnote>최근 20개의 스냅숏만 보관합니다. 컬럼 이름이 바뀐 것으로 보이는 변경의 확인은 관리 콘솔에서 합니다.</Footnote>
    </section>
  )
}
