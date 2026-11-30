"use client"

/**
 * 포털 오픈 API 상세의 포털 전용 화면(TODO-UI-011) — 관리 콘솔 탭(변경 이력 · 스펙 품질)과 같은 API 를 읽고,
 * 데이터셋 상세(TODO-UI-009)와 같은 포털 문법으로 그린다. 인증 설정도 JSON 대신 항목 표로.
 */

import { useEffect, useState } from "react"

import {
  fetchApiDiff, fetchApiLint, type ApiLint, type ApiSecurityScheme, type ApiSpec, type ApiSpecDiff, type ApiStatusHistory,
} from "@/features/apis/api"
import { fmtDateTime } from "@/features/apis/components/apis-detail-shared"
import { API_STATUS_LABEL } from "@/features/apis/components/apis-constants"
import { errorMessage } from "@/lib/notify"

import { Footnote, HubH2, Loading, Metric, Pill, Problem, TABLE, TD, TH, type Tone } from "./dataset-views"

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="rounded-xl border border-dashed border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">{children}</p>
}

const SELECT = "h-10 min-w-[220px] rounded-md border border-[#cdd1d5] bg-white px-3 text-[15px]"

const STATUS_TONE: Record<string, Tone> = { published: "good", deprecated: "warn", retired: "none", draft: "none" }

function StatusPill({ status }: { status: string }) {
  return <Pill tone={STATUS_TONE[status] ?? "none"}>{API_STATUS_LABEL[status] ?? status}</Pill>
}

const specLabel = (s: ApiSpec) => `v${s.version} · ${fmtDateTime(s.created_at)}${s.is_current === "true" ? " (현재)" : ""}`

// ---------------------------------------------------------------------------- 인증

/** 보안 스킴 설정 한 줄 — 중첩 값(OAuth flows 등)은 한 줄 JSON. */
function configValue(v: unknown): string {
  if (v == null) return "–"
  if (typeof v === "object") return JSON.stringify(v)
  return String(v)
}

const CONFIG_LABEL: Record<string, string> = {
  in: "키 위치", name: "키 이름", scheme: "스킴", bearerFormat: "토큰 형식", openIdConnectUrl: "OpenID 설정 주소",
  flows: "OAuth 흐름", description: "설명",
}
const TYPE_LABEL: Record<string, string> = {
  apiKey: "API 키", http: "HTTP 인증", oauth2: "OAuth 2.0", openIdConnect: "OpenID Connect", mutualTLS: "상호 TLS",
}

/** 인증 — 스킴마다 종류와 설정 항목 표. 키 값 같은 비밀은 스펙에 없으므로 보이지 않는다. */
export function HubApiAuth({ schemes, department }: { schemes: ApiSecurityScheme[]; department: string | null }) {
  if (schemes.length === 0) return <Empty>스펙에 정의된 인증 방식이 없습니다(인증 없이 호출).</Empty>
  return (
    <>
      {schemes.map((sc) => {
        // 종류(type)는 제목 옆 배지로 보이므로 표에서 뺀다
        const entries = Object.entries(sc.config ?? {}).filter(([k]) => k !== "type")
        return (
          <section key={sc.id} className="mb-10">
            <HubH2 aside={sc.type && <Pill tone="none">{TYPE_LABEL[sc.type] ?? sc.type}</Pill>}>{sc.scheme_name}</HubH2>
            {entries.length === 0 ? <p className="border-y border-[#e6e8ea] px-4 py-4 text-sm text-[#464c53]">추가 설정이 없습니다.</p> : (
              <dl className="border-t-2 border-[#1e2124] text-sm">
                {entries.map(([k, v]) => (
                  <div key={k} className="grid grid-cols-[180px_1fr] border-b border-[#e6e8ea]">
                    <dt className="bg-[#f4f5f6] px-4 py-3 font-bold">{CONFIG_LABEL[k] ?? k}{CONFIG_LABEL[k] && <span className="ml-1 font-mono text-xs font-normal text-[#464c53]">{k}</span>}</dt>
                    <dd className="break-all px-4 py-3 font-mono text-[13px]">{configValue(v)}</dd>
                  </div>
                ))}
              </dl>
            )}
          </section>
        )
      })}
      <Footnote>키 · 토큰 발급은 제공 부서{department ? `(${department})` : ""}나 담당자에게 문의하세요. 포털은 키 값을 보관하거나 보여 주지 않습니다.</Footnote>
    </>
  )
}

// ---------------------------------------------------------------------------- 변경 이력

type Timeline = { key: string; at: string; kind: "상태 변경" | "스펙 등록"; body: React.ReactNode; by: string | null }

/** 변경 이력 — 상태 변경과 스펙 버전 등록을 시간 역순으로, 스펙이 둘 이상이면 버전 비교. */
export function HubApiHistory({ apiName, history, specs }: { apiName: string; history: ApiStatusHistory[]; specs: ApiSpec[] }) {
  const rows: Timeline[] = [
    ...history.map((h) => ({
      key: `h${h.id}`, at: h.changed_at, kind: "상태 변경" as const, by: h.changed_by,
      body: (
        <>
          <span className="flex flex-wrap items-center gap-1.5">{h.from_status ? <StatusPill status={h.from_status} /> : "–"} → <StatusPill status={h.to_status} /></span>
          {h.note && <span className="mt-1 block whitespace-pre-wrap text-[13px] text-[#33363d]">사유: {h.note}</span>}
        </>
      ),
    })),
    ...specs.map((s) => ({
      key: `s${s.id}`, at: s.created_at, kind: "스펙 등록" as const, by: s.created_by,
      body: (
        <>
          <b>v{s.version}</b>{s.is_current === "true" && <span className="ml-2"><Pill tone="good">현재</Pill></span>}
          {s.source_url && <span className="mt-1 block break-all text-[13px] text-[#464c53]">출처 {s.source_url}</span>}
        </>
      ),
    })),
  ].sort((a, b) => b.at.localeCompare(a.at))

  return (
    <>
      <section className="mb-12">
        <HubH2 aside={<span className="text-sm text-[#464c53]">{rows.length}건</span>}>변경 이력</HubH2>
        {rows.length === 0 ? <Empty>변경 이력이 없습니다.</Empty> : (
          <div className="relative overflow-x-auto">
            <table className={`${TABLE} min-w-[640px]`}>
              <thead className="bg-[#f4f5f6]">
                <tr><th className={`${TH} w-[160px]`}>일시</th><th className={`${TH} w-[110px]`}>구분</th><th className={TH}>내용</th><th className={`${TH} w-[140px]`}>변경자</th></tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.key} className="border-b border-[#e6e8ea]">
                    <td className={`${TD} whitespace-nowrap`}>{fmtDateTime(r.at)}</td>
                    <td className={TD}>{r.kind}</td>
                    <td className={TD}>{r.body}</td>
                    <td className={`${TD} text-[#33363d]`}>{r.by || "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {specs.length >= 2 && <SpecDiff apiName={apiName} specs={specs} />}
    </>
  )
}

function SpecDiff({ apiName, specs }: { apiName: string; specs: ApiSpec[] }) {
  // specs 는 최신순 — 기본은 직전 → 최신
  const [fromId, setFromId] = useState(String(specs[1]!.id))
  const [toId, setToId] = useState(String(specs[0]!.id))
  const key = `${fromId}>${toId}`
  const [result, setResult] = useState<{ key: string; data?: ApiSpecDiff; error?: string } | null>(null)

  useEffect(() => {
    if (fromId === toId) return
    let alive = true
    const k = `${fromId}>${toId}`
    fetchApiDiff(apiName, Number(fromId), Number(toId))
      .then((data) => alive && setResult({ key: k, data }))
      .catch((e) => alive && setResult({ key: k, error: errorMessage(e) ?? "버전을 비교하지 못했습니다." }))
    return () => { alive = false }
  }, [apiName, fromId, toId])
  const cur = result?.key === key ? result : null
  const d = cur?.data

  return (
    <section>
      <HubH2>스펙 버전 비교</HubH2>
      <div className="mb-6 flex flex-wrap items-center gap-3 rounded-xl bg-[#f4f5f6] px-5 py-4">
        <label className="flex flex-wrap items-center gap-2 text-sm font-bold">이전
          <select value={fromId} onChange={(e) => setFromId(e.target.value)} className={SELECT}>{specs.map((s) => <option key={s.id} value={s.id}>{specLabel(s)}</option>)}</select>
        </label>
        <span aria-hidden>→</span>
        <label className="flex flex-wrap items-center gap-2 text-sm font-bold">이후
          <select value={toId} onChange={(e) => setToId(e.target.value)} className={SELECT}>{specs.map((s) => <option key={s.id} value={s.id}>{specLabel(s)}</option>)}</select>
        </label>
      </div>
      {fromId === toId ? <Empty>서로 다른 두 버전을 고르세요.</Empty>
        : !cur ? <Loading />
        : cur.error ? <Problem text={cur.error} />
        : d?.message ? <Empty>{d.message}</Empty>
        : d ? (
          <>
            <div className="mb-8 grid grid-cols-2 gap-4 lg:grid-cols-4">
              <Metric label="Breaking 변경" value="" note="기존 호출이 깨질 수 있는 변경"
                badge={<span><Pill tone={d.breaking ? "bad" : "good"}>{d.breaking ? `${d.breaking_count}건` : "없음"}</Pill></span>} />
              <Metric label="추가된 기능" value={String(d.added_count)} unit="개" />
              <Metric label="제거된 기능" value={String(d.removed_count)} unit="개" />
              <Metric label="바뀐 기능" value={String(d.changed_count)} unit="개" />
            </div>
            {d.added_count + d.removed_count + d.changed_count === 0 ? (
              <Empty>기능(엔드포인트) 변경이 없습니다. 설명 · 스키마 세부만 바뀌었을 수 있습니다.</Empty>
            ) : (
              <div className="relative overflow-x-auto">
                <table className={`${TABLE} min-w-[640px]`}>
                  <thead className="bg-[#f4f5f6]"><tr><th className={`${TH} w-[90px]`}>구분</th><th className={TH}>기능</th><th className={TH}>내용</th></tr></thead>
                  <tbody>
                    {d.removed.map((k) => (
                      <tr key={`r:${k}`} className="border-b border-[#e6e8ea]">
                        <td className={TD}><Pill tone="bad">제거</Pill></td>
                        <td className={`${TD} break-all font-mono text-[13px]`}>{k}</td>
                        <td className={`${TD} text-[#8f1d1d]`}>기능 제거 (Breaking)</td>
                      </tr>
                    ))}
                    {d.changed.map((c) => (
                      <tr key={`c:${c.key}`} className="border-b border-[#e6e8ea]">
                        <td className={TD}><Pill tone={c.breaking ? "bad" : "warn"}>변경</Pill></td>
                        <td className={`${TD} break-all font-mono text-[13px]`}>{c.key}</td>
                        <td className={TD}>
                          <ul className="flex flex-col gap-0.5">
                            {c.items.map((it, i) => <li key={i} className={it.breaking ? "text-[#8f1d1d]" : "text-[#33363d]"}>{it.detail}{it.breaking && " (Breaking)"}</li>)}
                          </ul>
                        </td>
                      </tr>
                    ))}
                    {d.added.map((k) => (
                      <tr key={`a:${k}`} className="border-b border-[#e6e8ea]">
                        <td className={TD}><Pill tone="good">추가</Pill></td>
                        <td className={`${TD} break-all font-mono text-[13px]`}>{k}</td>
                        <td className={TD}>새 기능</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <Footnote>Breaking 변경은 필수 변수 추가 · 기능 제거 · 타입 변경처럼 기존 호출 코드를 고쳐야 하는 변경입니다.</Footnote>
          </>
        ) : null}
    </section>
  )
}

// ---------------------------------------------------------------------------- 스펙 품질

const SEVERITY: Record<string, [Tone, string, number]> = { error: ["bad", "오류", 0], warn: ["warn", "경고", 1], info: ["none", "정보", 2] }

/** 스펙 품질 — 작성 규칙(Spectral oas 스타일) 검사 점수와 지적 사항. */
export function HubApiLint({ apiName, specs }: { apiName: string; specs: ApiSpec[] }) {
  const [specId, setSpecId] = useState("current")
  const [lint, setLint] = useState<{ key: string; data?: ApiLint; error?: string } | null>(null)

  useEffect(() => {
    let alive = true
    fetchApiLint(apiName, specId === "current" ? undefined : Number(specId))
      .then((data) => alive && setLint({ key: specId, data }))
      .catch((e) => alive && setLint({ key: specId, error: errorMessage(e) ?? "스펙 품질을 불러오지 못했습니다." }))
    return () => { alive = false }
  }, [apiName, specId])

  const cur = lint?.key === specId ? lint : null
  const d = cur?.data
  const findings = d ? [...d.findings].sort((a, b) => (SEVERITY[a.severity]?.[2] ?? 3) - (SEVERITY[b.severity]?.[2] ?? 3)) : []

  return (
    <section className="mb-12">
      <HubH2 aside={specs.length > 1 && (
        <label className="flex items-center gap-2 text-sm font-bold">검사할 버전
          <select value={specId} onChange={(e) => setSpecId(e.target.value)} className={SELECT}>
            <option value="current">현재 버전</option>
            {specs.filter((s) => s.is_current !== "true").map((s) => <option key={s.id} value={s.id}>{specLabel(s)}</option>)}
          </select>
        </label>
      )}>스펙 품질</HubH2>
      {!cur ? <Loading /> : cur.error ? <Problem text={cur.error} /> : !d || d.spec_id === null ? (
        <Empty>검사할 스펙이 없습니다. 직접 등록한 API 는 OpenAPI 스펙이 없어 품질을 검사하지 않습니다.</Empty>
      ) : (
        <>
          <div className="mb-8 grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Metric label="품질 점수" value={String(d.score)} unit="/ 100" bar={d.score} note={d.version ? `v${d.version} 기준` : undefined} />
            <Metric label="오류" value={String(d.error_count)} unit="건" note="고쳐야 하는 문제" />
            <Metric label="경고" value={String(d.warning_count)} unit="건" note="고치기를 권하는 문제" />
            <Metric label="정보" value={String(d.info_count)} unit="건" note="참고 사항" />
          </div>
          {findings.length === 0 ? <Empty>발견된 문제가 없습니다. 스펙이 작성 규칙을 잘 지키고 있습니다.</Empty> : (
            <div className="relative overflow-x-auto">
              <table className={`${TABLE} min-w-[720px]`}>
                <thead className="bg-[#f4f5f6]"><tr><th className={`${TH} w-[80px]`}>심각도</th><th className={`${TH} w-[200px]`}>규칙</th><th className={TH}>내용</th><th className={TH}>위치</th></tr></thead>
                <tbody>
                  {findings.map((f, i) => {
                    const [tone, label] = SEVERITY[f.severity] ?? SEVERITY.info!
                    return (
                      <tr key={i} className="border-b border-[#e6e8ea]">
                        <td className={TD}><Pill tone={tone}>{label}</Pill></td>
                        <td className={`${TD} font-mono text-[13px]`}>{f.rule}</td>
                        <td className={TD}>{f.message}</td>
                        <td className={`${TD} break-all font-mono text-[13px] text-[#464c53]`}>{f.location || "–"}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          <Footnote>점수는 info · 서버 · 태그 · operationId · 응답 정의 · 경로 변수 · 보안 같은 작성 규칙을 지킨 정도입니다. 스펙 수정은 API 담당자가 합니다.</Footnote>
        </>
      )}
    </section>
  )
}
