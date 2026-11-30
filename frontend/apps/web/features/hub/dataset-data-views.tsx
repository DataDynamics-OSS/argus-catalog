"use client"

/**
 * 포털 데이터셋 상세의 표준 용어 · 관계 · 샘플 데이터(TODO-UI-010) — 관리 콘솔 탭과 같은 API 를 읽고 포털 문법(TODO-UI-009)으로 그린다.
 * 매핑 · 업로드 · 구분자 설정 같은 편집은 관리 콘솔에서 한다. 샘플 값의 가림(마스킹) · 이용 권한 판단은 서버가 한다.
 */

import Link from "next/link"
import { useEffect, useState } from "react"

import { requestFormHref } from "@/features/access/labels"
import { authFetch, throwOnError } from "@/features/auth/auth-fetch"
import { fetchDelimiterConfig, fetchSampleData } from "@/features/datasets/api"
import { RelationshipGraph } from "@/features/datasets/components/relationship-graph"
import { errorMessage } from "@/lib/notify"

import { Footnote, HubH2, Loading, Metric, Pill, Problem, TABLE, TD, TH, type Tone } from "./dataset-views"
import { hubDatasetHref, ymd } from "./format"
import { decodeSample, parseSampleCsv, type DelimiterConfig } from "./sample-csv"

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="rounded-xl border border-dashed border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">{children}</p>
}

/** 포털 상세의 연결 탭으로 — 그래프 · 표의 데이터셋 링크. */
export function hubLinksHref(id: number): string {
  return `${hubDatasetHref(id)}?tab=links`
}

// ---------------------------------------------------------------------------- 표준 용어

type Dictionary = { id: number; dict_name: string; version: string | null }
type ColumnTerm = {
  schema_id: number; column_name: string; column_type: string; native_type: string | null
  mapping_type: string | null; term_name: string | null; term_physical_name: string | null
  term_data_type: string | null; term_data_length: number | null
}
type TermMapping = {
  columns: ColumnTerm[]
  compliance: { total_columns: number; matched: number; similar: number; violation: number; unmapped: number; compliance_rate: number }
}

const TERM_STATE: Record<string, [Tone, string]> = {
  MATCHED: ["good", "일치"], SIMILAR: ["warn", "유사"], VIOLATION: ["bad", "위반"],
}

const STD = "/api/v1/standards"

async function json<T>(url: string, fallback: string): Promise<T> {
  const r = await authFetch(url)
  if (!r.ok) await throwOnError(r, fallback)
  return r.json()
}

/** 표준 용어 — 컬럼이 표준 용어 사전의 어떤 용어에 해당하는지와 준수율. */
export function HubTermsView({ datasetId }: { datasetId: number }) {
  const [dicts, setDicts] = useState<Dictionary[] | null>(null)
  const [dictId, setDictId] = useState<number | null>(null)
  const [mapping, setMapping] = useState<TermMapping | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    Promise.all([
      json<Dictionary[]>(`${STD}/dictionaries`, "표준 용어 사전을 불러오지 못했습니다."),
      authFetch(`${STD}/datasets/${datasetId}/dictionary`).then((r) => (r.ok ? r.json() : null)).catch(() => null) as Promise<{ dictionary_id: number | null } | null>,
    ]).then(([list, saved]) => {
      if (!alive) return
      setDicts(list)
      // 데이터 소유자가 정해 둔 사전이 있으면 그것, 없으면 첫 사전
      const id = saved?.dictionary_id
      setDictId(id && list.some((d) => d.id === id) ? id : list[0]?.id ?? null)
    }).catch((e) => alive && setError(errorMessage(e) ?? "표준 용어 사전을 불러오지 못했습니다."))
    return () => { alive = false }
  }, [datasetId])

  useEffect(() => {
    if (dictId == null) return
    let alive = true
    setMapping(null)
    json<TermMapping>(`${STD}/mappings/dataset?dictionary_id=${dictId}&dataset_id=${datasetId}`, "용어 매핑을 불러오지 못했습니다.")
      .then((m) => alive && setMapping(m))
      .catch((e) => alive && setError(errorMessage(e) ?? "용어 매핑을 불러오지 못했습니다."))
    return () => { alive = false }
  }, [datasetId, dictId])

  if (error) return <Problem text={error} />
  if (!dicts) return <Loading />
  if (dicts.length === 0) return <Empty>등록된 표준 용어 사전이 없습니다.</Empty>

  const c = mapping?.compliance
  return (
    <>
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <label htmlFor="hub-dict" className="text-[15px] font-bold">표준 용어 사전</label>
        <select id="hub-dict" value={dictId ?? ""} onChange={(e) => setDictId(Number(e.target.value))}
          className="h-10 min-w-[240px] rounded-md border border-[#cdd1d5] bg-white px-3 text-[15px]">
          {dicts.map((d) => <option key={d.id} value={d.id}>{d.dict_name}{d.version ? ` (${d.version})` : ""}</option>)}
        </select>
      </div>
      {!mapping || !c ? <Loading /> : (
        <>
          <div className="mb-8 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Metric label="표준 준수율" value={String(c.compliance_rate)} unit="%" bar={c.compliance_rate} note={`컬럼 ${c.total_columns}개 중 ${c.matched}개 일치`} />
            <Metric label="일치" value={String(c.matched)} unit="개" note="표준 용어 · 타입과 같음" />
            <Metric label="유사 · 위반" value={String(c.similar + c.violation)} unit="개" note={`유사 ${c.similar} · 위반 ${c.violation}`} />
            <Metric label="미연결" value={String(c.unmapped)} unit="개" note="아직 표준 용어와 잇지 않음" />
          </div>
          <div className="relative overflow-x-auto">
            <table className={`${TABLE} min-w-[720px]`}>
              <thead className="bg-[#f4f5f6]">
                <tr><th className={`${TH} w-[90px]`}>상태</th><th className={TH}>컬럼</th><th className={TH}>실제 타입</th><th className={TH}>표준 용어</th><th className={TH}>표준 타입</th></tr>
              </thead>
              <tbody>
                {mapping.columns.map((col) => {
                  const [tone, label] = TERM_STATE[col.mapping_type ?? ""] ?? (["none", "미연결"] as [Tone, string])
                  return (
                    <tr key={col.schema_id} className="border-b border-[#e6e8ea]">
                      <td className={TD}><Pill tone={tone}>{label}</Pill></td>
                      <td className={`${TD} font-mono text-[13px]`}>{col.column_name}</td>
                      <td className={`${TD} font-mono text-[13px] text-[#33363d]`}>{col.native_type || col.column_type}</td>
                      <td className={TD}>
                        {col.term_name ? <><b>{col.term_name}</b>{col.term_physical_name && <span className="ml-1.5 font-mono text-[13px] text-[#464c53]">{col.term_physical_name}</span>}</> : <span className="text-[#8a949e]">–</span>}
                      </td>
                      <td className={`${TD} font-mono text-[13px] text-[#33363d]`}>
                        {col.term_data_type ? `${col.term_data_type}${col.term_data_length ? `(${col.term_data_length})` : ""}` : "–"}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <Footnote>일치는 표준 용어와 이름 · 타입이 모두 같은 컬럼, 유사는 이름은 같고 타입이 다른 컬럼, 위반은 표준과 어긋나는 컬럼입니다. 매핑은 데이터 소유자가 관리 콘솔에서 합니다.</Footnote>
        </>
      )}
    </>
  )
}

// ---------------------------------------------------------------------------- 관계

type TableRel = { datasetId: number; name: string; datasourceName: string; datasourceType: string; joinCount: number }
type ColumnRel = {
  field: string; relatedDatasetId: number; relatedDatasetName: string; relatedField: string
  joinCount: number; explicitCount: number; implicitCount: number; lastSeen: string
}

/** 관계 — 수집한 쿼리의 JOIN 으로 찾은, 함께 쓰이는 데이터셋 · 컬럼. */
export function HubRelationsView({ datasetId }: { datasetId: number }) {
  const [data, setData] = useState<{ tableRelationships: TableRel[]; columnRelationships: ColumnRel[] } | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    json<{ tableRelationships: TableRel[]; columnRelationships: ColumnRel[] }>(`/api/v1/catalog/datasets/${datasetId}/relationships`, "관계 정보를 불러오지 못했습니다.")
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(errorMessage(e) ?? "관계 정보를 불러오지 못했습니다."))
    return () => { alive = false }
  }, [datasetId])

  if (error) return <Problem text={error} />
  if (!data) return <Loading />
  const tables = [...data.tableRelationships].sort((a, b) => b.joinCount - a.joinCount)
  const columns = [...data.columnRelationships].sort((a, b) => b.joinCount - a.joinCount)
  if (tables.length === 0 && columns.length === 0) {
    return <Empty>수집한 쿼리에서 함께 쓰인 데이터를 찾지 못했습니다. 쿼리 수집이 켜져 있으면 JOIN 을 분석해 자동으로 채워집니다.</Empty>
  }

  return (
    <>
      <div className="mb-8 overflow-hidden rounded-xl border border-[#cdd1d5]">
        <RelationshipGraph datasetId={datasetId} hrefFor={hubLinksHref} />
      </div>

      <h3 className="mb-3 text-lg font-extrabold">함께 쓰인 데이터셋</h3>
      <div className="mb-8 overflow-x-auto">
        <table className={`${TABLE} min-w-[560px]`}>
          <thead className="bg-[#f4f5f6]"><tr><th className={TH}>데이터셋</th><th className={TH}>데이터 소스</th><th className={`${TH} text-right`}>함께 조인된 횟수</th></tr></thead>
          <tbody>
            {tables.map((t) => (
              <tr key={t.datasetId} className="border-b border-[#e6e8ea]">
                <td className={TD}><Link href={hubLinksHref(t.datasetId)} className="font-bold hover:underline">{t.name}</Link></td>
                <td className={`${TD} text-[#33363d]`}>{t.datasourceName} <span className="text-[13px] text-[#464c53]">· {t.datasourceType}</span></td>
                <td className={`${TD} text-right tabular-nums`}>{t.joinCount}회</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {columns.length > 0 && (
        <>
          <h3 className="mb-3 text-lg font-extrabold">컬럼 관계</h3>
          <div className="relative overflow-x-auto">
            <table className={`${TABLE} min-w-[720px]`}>
              <thead className="bg-[#f4f5f6]">
                <tr><th className={TH}>이 데이터의 컬럼</th><th className={TH}>함께 조인된 컬럼</th><th className={`${TH} text-right`}>횟수</th><th className={`${TH} text-right`}>마지막 발견</th></tr>
              </thead>
              <tbody>
                {columns.map((c, i) => (
                  <tr key={`${c.field}-${c.relatedDatasetId}-${c.relatedField}-${i}`} className="border-b border-[#e6e8ea]">
                    <td className={`${TD} font-mono text-[13px]`}>{c.field}</td>
                    <td className={TD}>
                      <Link href={hubLinksHref(c.relatedDatasetId)} className="font-bold hover:underline">{c.relatedDatasetName}</Link>
                      <span className="font-mono text-[13px]">.{c.relatedField}</span>
                    </td>
                    <td className={`${TD} text-right tabular-nums`}>
                      {c.joinCount}회
                      {(c.explicitCount > 0 || c.implicitCount > 0) && <span className="block text-[13px] text-[#464c53]">명시 {c.explicitCount} · 암묵 {c.implicitCount}</span>}
                    </td>
                    <td className={`${TD} text-right whitespace-nowrap`}>{ymd(c.lastSeen) || "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Footnote>명시는 <code>JOIN … ON</code> 으로, 암묵은 <code>WHERE a.x = b.y</code> 로 이은 경우입니다.</Footnote>
        </>
      )}
    </>
  )
}

// ---------------------------------------------------------------------------- 샘플 데이터

type Sample =
  | { kind: "none" }
  | { kind: "denied"; message: string }
  | { kind: "rows"; format: "Parquet" | "CSV"; columns: string[]; rows: (string | null)[][]; masked: string[] }

const MASK = "***"

/** 샘플 데이터 — 읽기 전용 표. 가림(***) · 이용 권한은 서버가 판단해 내려준다. */
export function HubSampleView({ datasetId }: { datasetId: number }) {
  const [sample, setSample] = useState<Sample | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    ;(async () => {
      const res = await fetchSampleData(datasetId)
      if (res.status === 403) {
        const body = (await res.clone().json().catch(() => null)) as { detail?: string; access_request?: boolean } | null
        if (body?.access_request) return { kind: "denied", message: body.detail ?? "이 데이터의 실제 값을 보려면 이용 권한이 필요합니다." } as Sample
      }
      if (res.status === 404) return { kind: "none" } as Sample
      if (!res.ok) await throwOnError(res, "샘플 데이터를 불러오지 못했습니다.")
      if ((res.headers.get("content-type") ?? "").includes("application/json")) {
        const d = await res.json()
        return { kind: "rows", format: "Parquet", columns: d.columns ?? [], rows: d.rows ?? [], masked: d.masked_columns ?? [] } as Sample
      }
      // 레거시 CSV — 소유자가 저장한 구분자 설정으로 읽는다
      const buf = await res.arrayBuffer()
      const cfgRes = await fetchDelimiterConfig(datasetId).catch(() => null)
      const cfg = cfgRes?.ok ? ((await cfgRes.json()) as DelimiterConfig) : null
      return { kind: "rows", format: "CSV", ...parseSampleCsv(decodeSample(buf, cfg?.encoding), cfg), masked: [] } as Sample
    })()
      .then((s) => alive && setSample(s))
      .catch((e) => alive && setError(errorMessage(e) ?? "샘플 데이터를 불러오지 못했습니다."))
    return () => { alive = false }
  }, [datasetId])

  if (error) return <Problem text={error} />
  if (!sample) return <Loading />
  if (sample.kind === "none") return <Empty>등록된 샘플 데이터가 없습니다.</Empty>
  if (sample.kind === "denied") {
    return (
      <div className="flex flex-col items-center gap-4 rounded-xl border border-dashed border-[#cdd1d5] px-6 py-10 text-center">
        <p className="text-[15px]">{sample.message}</p>
        <Link href={requestFormHref(datasetId)} className="rounded-md bg-[#063a74] px-6 py-3 text-[15px] font-bold text-white">이용 신청</Link>
      </div>
    )
  }

  const masked = new Set(sample.masked)
  return (
    <>
      <HubH2 aside={<span className="text-sm text-[#464c53]">{sample.format} · {sample.rows.length}행 · {sample.columns.length}컬럼</span>}>샘플</HubH2>
      {sample.masked.length > 0 && (
        <p className="mb-3 rounded-lg bg-[#fdeedd] px-5 py-3 text-[15px] text-[#8a3b00]">
          마스킹 조회 권한이라 <b>{sample.masked.join(", ")}</b> 컬럼 값은 ***로 가렸습니다.
        </p>
      )}
      <div className="max-h-[560px] overflow-auto border-t-2 border-[#1e2124]">
        <table className="w-full text-sm">
          <thead className="sticky top-0 z-[1] bg-[#f4f5f6]">
            <tr>
              <th className="px-3 py-3 text-right font-bold text-[#8a949e]">#</th>
              {sample.columns.map((c, i) => (
                <th key={`${c}-${i}`} className="whitespace-nowrap px-3 py-3 text-left font-mono text-[13px] font-bold">
                  {c}{masked.has(c) && <span className="ml-1 rounded bg-[#fdeedd] px-1 font-sans text-xs text-[#8a3b00]">가림</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sample.rows.map((r, ri) => (
              <tr key={ri} className="border-b border-[#e6e8ea]">
                <td className="px-3 py-2 text-right tabular-nums text-[#8a949e]">{ri + 1}</td>
                {sample.columns.map((_, ci) => {
                  const v = r[ci]
                  return (
                    <td key={ci} className={`max-w-[320px] truncate whitespace-nowrap px-3 py-2 font-mono text-[13px] ${v == null ? "text-[#8a949e] italic" : v === MASK ? "text-[#8a949e]" : ""}`} title={v ?? undefined}>
                      {v ?? "NULL"}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Footnote>원천에서 뽑은 일부 행입니다. 값이 긴 칸은 마우스를 올리면 전체가 보입니다. 전체 데이터는 이용 권한을 받은 뒤 원천 시스템에서 조회합니다.</Footnote>
    </>
  )
}
