"use client"

/**
 * 포털 모델 상세의 포털 전용 화면(TODO-UI-013) — MLflow 버전 · 성능, OCI 버전을 데이터셋 · API 상세와 같은 포털 문법으로 그린다.
 * 단계 변경 · 버전 삭제 같은 편집은 관리 콘솔에서 한다.
 */

import { formatBytes, formatDateTime } from "@/components/model-hub/format"
import type { ModelStage, ModelVersionItem, VersionMetrics } from "@/features/models/api"
import { formatMetric, isLowerBetter, STAGE_LABEL } from "@/features/models/components/detail/shared"
import { OCI_STATUS_LABELS, type OciModelVersion } from "@/features/oci-hub/api"

import { Footnote, HubH2, Pill, TABLE, TD, TH, type Tone } from "./dataset-views"

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="rounded-xl border border-dashed border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">{children}</p>
}

const STAGE_TONE: Record<ModelStage, Tone> = { PRODUCTION: "good", STAGING: "warn", ARCHIVED: "none", NONE: "none" }

/** 지표마다 가장 좋은 값(낮을수록 좋은 지표는 최소). 버전이 하나면 비교하지 않는다. */
export function bestMetrics(metrics: VersionMetrics[]): Record<string, number> {
  const out: Record<string, number> = {}
  if (metrics.length < 2) return out
  const keys = Array.from(new Set(metrics.flatMap((m) => Object.keys(m.metrics))))
  for (const k of keys) {
    const vals = metrics.map((m) => m.metrics[k]).filter((v): v is number => typeof v === "number")
    if (vals.length) out[k] = isLowerBetter(k) ? Math.min(...vals) : Math.max(...vals)
  }
  return out
}

/** MLflow 버전 · 성능 — 버전 표(단계 · 설명 · 크기 · 등록) + 버전별 평가 지표 비교 표. */
export function HubModelVersions({ versions, metrics }: { versions: ModelVersionItem[]; metrics: VersionMetrics[] }) {
  const desc = [...versions].sort((a, b) => b.version - a.version)
  const missing = desc.filter((v) => v.files_present === false)
  const metricRows = [...metrics].sort((a, b) => b.version - a.version)
  const keys = Array.from(new Set(metricRows.flatMap((m) => Object.keys(m.metrics)))).sort()
  const best = bestMetrics(metricRows)
  const stageOf = new Map(desc.map((v) => [v.version, v.stage]))

  return (
    <>
      <section className="mb-12">
        <HubH2 aside={<span className="text-sm text-[#464c53]">{desc.length}개</span>}>버전</HubH2>
        {missing.length > 0 && (
          <p className="mb-3 rounded-lg bg-[#fdeedd] px-5 py-3 text-[15px] text-[#8a3b00]">
            {missing.map((v) => `v${v.version}`).join(", ")} 의 파일이 저장 위치에 없습니다. 정보만 등록된 버전이라 내려받거나 불러올 수 없습니다.
          </p>
        )}
        {desc.length === 0 ? <Empty>등록된 버전이 없습니다.</Empty> : (
          <div className="relative overflow-x-auto">
            <table className={`${TABLE} min-w-[760px]`}>
              <thead className="bg-[#f4f5f6]">
                <tr><th className={`${TH} w-[70px]`}>버전</th><th className={`${TH} w-[100px]`}>단계</th><th className={TH}>설명</th><th className={`${TH} w-[130px]`}>크기 · 파일</th><th className={`${TH} w-[150px]`}>등록</th></tr>
              </thead>
              <tbody>
                {desc.map((v) => (
                  <tr key={v.id} className="border-b border-[#e6e8ea]">
                    <td className={`${TD} font-bold`}>v{v.version}</td>
                    <td className={TD}>
                      <Pill tone={STAGE_TONE[v.stage]}>{v.stage === "NONE" ? "미지정" : STAGE_LABEL[v.stage]}</Pill>
                      {v.files_present === false && <span className="mt-1 block text-xs text-[#8a3b00]">파일 없음</span>}
                    </td>
                    <td className={TD}>
                      {v.description || <span className="text-[#8a949e]">–</span>}
                      {v.run_id && <span className="mt-0.5 block font-mono text-xs text-[#464c53]">run {v.run_id.slice(0, 8)}</span>}
                    </td>
                    <td className={`${TD} whitespace-nowrap`}>{v.artifact_size ? formatBytes(v.artifact_size) : "–"}<span className="text-[13px] text-[#464c53]"> · {v.artifact_count}개</span></td>
                    <td className={`${TD} whitespace-nowrap text-[#33363d]`}>{formatDateTime(v.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Footnote>운영은 서비스에 쓰는 버전, 스테이징은 운영 전에 시험하는 버전, 보관은 더 쓰지 않는 버전입니다. 단계는 모델 담당자가 관리 콘솔에서 바꿉니다.</Footnote>
      </section>

      <section>
        <HubH2>성능 비교</HubH2>
        {keys.length === 0 ? <Empty>기록된 평가 지표가 없습니다. 학습할 때 MLflow 에 지표를 남기면 버전마다 비교할 수 있습니다.</Empty> : (
          <div className="relative overflow-x-auto">
            <table className={`${TABLE} min-w-[560px]`}>
              <thead className="bg-[#f4f5f6]">
                <tr>
                  <th className={`${TH} w-[140px]`}>버전</th>
                  {keys.map((k) => (
                    <th key={k} className={`${TH} text-right`}>
                      <span className="font-mono text-[13px]">{k}</span>
                      <span className="ml-1 text-xs font-normal text-[#464c53]">{isLowerBetter(k) ? "↓ 낮을수록 좋음" : "↑ 높을수록 좋음"}</span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {metricRows.map((m) => {
                  const stage = stageOf.get(m.version)
                  return (
                    <tr key={m.version} className="border-b border-[#e6e8ea]">
                      <td className={TD}>
                        <b>v{m.version}</b>
                        {stage && stage !== "NONE" && <span className="ml-2"><Pill tone={STAGE_TONE[stage]}>{STAGE_LABEL[stage]}</Pill></span>}
                      </td>
                      {keys.map((k) => {
                        const v = m.metrics[k]
                        const top = v !== undefined && best[k] === v
                        return (
                          <td key={k} className={`${TD} text-right font-mono tabular-nums ${top ? "font-bold text-[#1b5e20]" : ""}`}>
                            {v === undefined ? <span className="text-[#8a949e]">–</span> : formatMetric(v)}
                            {top && <span className="ml-1 font-sans text-xs">최고</span>}
                          </td>
                        )
                      })}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {keys.length > 0 && <Footnote>각 버전의 학습 실행(run)에 기록된 마지막 지표 값입니다. 버전이 둘 이상이면 지표마다 가장 좋은 값을 굵게 표시합니다.</Footnote>}
      </section>
    </>
  )
}

const OCI_TONE: Record<string, Tone> = { ready: "good", importing: "warn", failed: "bad" }

/** OCI 버전 — 상태 · 파일 수 · 크기 · 다이제스트, 버전마다 [파일 보기]. */
export function HubOciVersions({ versions, onShowFiles }: { versions: OciModelVersion[]; onShowFiles: (v: number) => void }) {
  if (versions.length === 0) return <Empty>게시된 버전이 없습니다.</Empty>
  return (
    <>
      <div className="relative overflow-x-auto">
        <table className={`${TABLE} min-w-[760px]`}>
          <thead className="bg-[#f4f5f6]">
            <tr>
              <th className={`${TH} w-[70px]`}>버전</th><th className={`${TH} w-[110px]`}>상태</th><th className={`${TH} w-[80px] text-right`}>파일</th>
              <th className={`${TH} w-[100px] text-right`}>크기</th><th className={TH}>다이제스트</th><th className={`${TH} w-[150px]`}>게시</th><th className={`${TH} w-[110px]`}><span className="sr-only">파일</span></th>
            </tr>
          </thead>
          <tbody>
            {versions.map((v) => {
              const err = typeof v.extra_metadata?.error === "string" ? v.extra_metadata.error : null
              return (
                <tr key={v.id} className="border-b border-[#e6e8ea]">
                  <td className={`${TD} font-bold`}>v{v.version}</td>
                  <td className={TD}><Pill tone={OCI_TONE[v.status] ?? "none"}>{OCI_STATUS_LABELS[v.status] ?? v.status}</Pill></td>
                  <td className={`${TD} text-right tabular-nums`}>{v.file_count}</td>
                  <td className={`${TD} whitespace-nowrap text-right`}>{formatBytes(v.total_size)}</td>
                  <td className={TD}>
                    {v.content_digest ? <span className="break-all font-mono text-xs text-[#33363d]" title={v.content_digest}>{v.content_digest.slice(0, 23)}…</span> : "–"}
                    {err && <span className="mt-1 block text-[13px] text-[#8f1d1d]">{err}</span>}
                  </td>
                  <td className={`${TD} whitespace-nowrap text-[#33363d]`}>{formatDateTime(v.created_at)}</td>
                  <td className={TD}>
                    {v.status === "ready" && (
                      <button type="button" onClick={() => onShowFiles(v.version)} className="cursor-pointer whitespace-nowrap rounded-md border border-[#cdd1d5] px-3 py-1.5 text-sm font-bold hover:bg-[#f4f5f6]">파일 보기</button>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <Footnote>다이제스트는 버전 내용의 지문(sha256)입니다. 같은 다이제스트면 파일이 똑같습니다. 버전 삭제 · 매니페스트 보기는 관리 콘솔에서 합니다.</Footnote>
    </>
  )
}
