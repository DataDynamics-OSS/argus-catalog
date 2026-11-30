"use client"

/**
 * AI 어시스턴트 도구 실행 카드 (TODO-064, TODO-065, TODO-080, TODO-038, TODO-039).
 *
 * ai-service 가 `tool_result` 로 보내 주는 도구 결과(ai-service/argus_catalog_ai/tools.py 반환값)를 도구별로 그린다.
 * 같은 내용을 LLM 이 문장으로 다시 쓰면 숫자가 틀리거나 빠질 수 있어, 실제 결과를 카드로 함께 보여 준다.
 * 모든 카드는 펼쳐서 원본 결과(JSON)를 볼 수 있다. 결과 모양이 예상과 다르면 원본 보기만 남긴다.
 */

import { catalogKeyOf } from "@/lib/urn"
import { useState, type ReactNode } from "react"
import Link from "next/link"
import {
  AlertTriangle, Bell, BookOpen, CheckCircle2, ChevronDown, ChevronRight, Database, GitPullRequest, Shield, User, Wrench, XCircle,
} from "lucide-react"

import type { ToolCall } from "./use-assistant-stream"
import { arr, datasetHref, isObj, num, str, type Obj } from "./dataset-index"
import { sqlCheckSummary } from "./answer-format"
import { StatusBadge as ToneBadge } from "@workspace/ui/components/status-badge"
import { SeverityBadge } from "@/components/severity-badge"
import { STATUS_LABEL as ALERT_STATUS_LABEL, STATUS_TONE as ALERT_STATUS_TONE } from "@/features/alerts/labels"
import { STATUS_LABEL as CR_STATUS_LABEL, STATUS_TONE as CR_STATUS_TONE } from "@/features/change-mgmt/labels"
import { datasetHref as datasetTabHref } from "@/features/datasets/links"
import { ErdMiniGraph, LineageMiniGraph, type ErdResult, type LineageResult } from "./mini-graphs"

/** 도구 이름 → 사용자에게 보여줄 한글 라벨. */
export const TOOL_LABELS: Record<string, string> = {
  search_datasets: "카탈로그 검색",
  get_dataset_detail: "스키마 조회",
  get_erd: "ER 관계 조회",
  get_quality: "품질 조회",
  get_lineage: "리니지 조회",
  get_glossary_term: "용어집 조회",
  get_standard_compliance: "표준 준수 조회",
  get_quality_rule_recommendations: "품질 규칙 추천",
  get_dataset_owners: "소유자 조회",
  get_change_requests: "변경 요청 조회",
  get_recent_alerts: "알림 조회",
  validate_sql: "SQL 검증",
}

export function ToolCard({ call }: { call: ToolCall }) {
  const [open, setOpen] = useState(false)
  const label = TOOL_LABELS[call.name] ?? call.name
  const running = call.result === undefined
  const error = isObj(call.result) && typeof call.result.error === "string" ? call.result.error : null
  const argText = Object.values(call.args ?? {}).filter((v) => typeof v === "string").join(", ")
  const body = running || error ? null : renderResult(call)

  return (
    <div className={`rounded-lg border-l-2 bg-muted/40 text-sm ${
      running ? "border-sky-400" : error ? "border-rose-400" : "border-emerald-400"
    }`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={running}
        aria-expanded={open}
        aria-label={`${label} 결과 ${open ? "접기" : "펼치기"}`}
        className="flex w-full items-center gap-1.5 px-2.5 py-1.5 text-left disabled:cursor-default"
      >
        <Wrench className="h-3.5 w-3.5 shrink-0" />
        <span className="font-medium">{label}</span>
        {argText && <span className="truncate">— {argText.slice(0, 60)}</span>}
        {running ? (
          <span className="ml-auto inline-flex items-center gap-1 text-sky-600">실행 중<Dots /></span>
        ) : (
          <span className="ml-auto inline-flex items-center gap-1">
            {error && <span className="text-rose-600">실패</span>}
            {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          </span>
        )}
      </button>
      {error && <div className="px-2.5 pb-1.5 text-rose-600">{error}</div>}
      {body && <div className="px-2.5 pb-2 text-sm text-foreground">{body}</div>}
      {open && !running && (
        <pre className="mx-2.5 mb-2 max-h-64 overflow-auto rounded-md border border-border bg-background p-2 font-mono text-sm leading-snug text-foreground">
          {JSON.stringify(call.result, null, 2)}
        </pre>
      )}
    </div>
  )
}

function renderResult(call: ToolCall): ReactNode {
  const r = call.result
  if (!isObj(r)) return null
  switch (call.name) {
    case "search_datasets":
      return <DatasetList datasets={arr(r.datasets)} />
    case "get_dataset_detail":
      return <DatasetDetail r={r} />
    case "get_quality":
      return <QualityCard r={r} datasetId={num(call.args?.dataset_id)} />
    case "validate_sql":
      return <SqlValidation r={r} />
    case "get_lineage":
      return (arr(r.upstream).length || arr(r.downstream).length)
        ? (
          <div className="space-y-1">
            <LineageMiniGraph result={r as LineageResult} />
            {r.truncated === true && <div className="text-sm text-muted-foreground">리니지가 넓어 일부만 보여 줍니다.</div>}
          </div>
        )
        : <Empty text="연결된 상·하류 데이터셋이 없습니다." />
    case "get_erd":
      return arr(r.relations).length
        ? <ErdMiniGraph result={r as ErdResult} focusId={num(call.args?.dataset_id)} />
        : <Empty text="FK 관계가 없습니다." />
    case "get_glossary_term":
      return <GlossaryTerms terms={arr(r.terms)} note={str(r.note)} />
    case "get_standard_compliance":
      return <StandardCompliance r={r} datasetId={num(call.args?.dataset_id)} />
    case "get_dataset_owners":
      return <DatasetOwners r={r} />
    case "get_change_requests":
      return <ChangeRequests items={arr(r.change_requests)} openCount={num(r.open_count)} note={str(r.note)} />
    case "get_recent_alerts":
      return <RecentAlerts items={arr(r.alerts)} total={num(r.total)} note={str(r.note)} />
    default:
      return null
  }
}

function Empty({ text }: { text: string }) {
  return <div className="text-sm">{text}</div>
}

function DatasetList({ datasets }: { datasets: Obj[] }) {
  if (!datasets.length) return <Empty text="찾은 데이터셋이 없습니다." />
  return (
    <ul className="space-y-1">
      {datasets.map((d, i) => {
        const id = num(d.id)
        const name = str(d.name) || "(이름 없음)"
        // URN 의 카탈로그 키로 출처를 짐작하게 보여 준다(design/urn-design.md)
        const source = catalogKeyOf(str(d.urn)) ?? ""
        return (
          <li key={id ?? i} className="rounded-md border border-border bg-background px-2 py-1.5">
            <div className="flex items-center gap-1.5">
              <Database className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              {id !== null
                ? <Link href={datasetHref(id)} className="truncate font-medium text-primary hover:underline">{name}</Link>
                : <span className="truncate font-medium">{name}</span>}
              {source && <span className="ml-auto shrink-0 text-sm">{source}</span>}
            </div>
            {str(d.description) && <div className="mt-0.5 line-clamp-2 text-sm">{str(d.description)}</div>}
          </li>
        )
      })}
    </ul>
  )
}

function DatasetDetail({ r }: { r: Obj }) {
  const id = num(r.id)
  const columns = arr(r.columns)
  const pk = columns.filter((c) => c.pk === true).length
  const pii = columns.filter((c) => c.pii).length
  const rows = num(r.row_count)
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
      {id !== null && (
        <Link href={datasetHref(id)} className="font-medium text-sm text-primary hover:underline">{str(r.name)}</Link>
      )}
      <span>컬럼 {columns.length}</span>
      {pk > 0 && <span>PK {pk}</span>}
      {pii > 0 && <span className="text-amber-700">PII {pii}</span>}
      {rows !== null && <span>행 {rows.toLocaleString()}</span>}
      {str(r.quality_status) && <span>품질 {str(r.quality_status)}</span>}
    </div>
  )
}

/** 품질 점수 색 — 데이터셋 품질 탭과 같은 기준(90 이상 양호, 70 이상 주의). */
function scoreTone(score: number) {
  if (score >= 90) return "border-emerald-300 bg-emerald-50 text-emerald-700"
  if (score >= 70) return "border-amber-300 bg-amber-50 text-amber-700"
  return "border-rose-300 bg-rose-50 text-rose-700"
}

function QualityCard({ r, datasetId }: { r: Obj; datasetId: number | null }) {
  const score = num(r.score)
  const passed = num(r.passed)
  const total = num(r.total)
  const failed = arr(r.failed_rules)
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        {score !== null
          ? <span className={`rounded-full border px-2 py-0.5 text-sm font-semibold ${scoreTone(score)}`}>점수 {score}</span>
          : <span className="text-sm">점수 미산출</span>}
        {passed !== null && total !== null && <span className="text-sm">통과 {passed}/{total}</span>}
        {datasetId !== null && (
          <Link href={datasetHref(datasetId)} className="ml-auto text-sm text-primary hover:underline">데이터셋 보기</Link>
        )}
      </div>
      {failed.length > 0 && (
        <ul className="space-y-0.5 text-sm">
          {failed.slice(0, 5).map((f, i) => (
            <li key={i} className="flex gap-1.5">
              <XCircle className="mt-0.5 h-3 w-3 shrink-0 text-rose-500" />
              <span>
                <span className="font-medium">{str(f.rule) || str(f.type)}</span>
                {str(f.column) && <span > · {str(f.column)}</span>}
                {str(f.severity) && <span > · {str(f.severity)}</span>}
              </span>
            </li>
          ))}
          {failed.length > 5 && <li >외 {failed.length - 5}개</li>}
        </ul>
      )}
    </div>
  )
}

/** 용어집 화면에서 그 용어를 열어 두는 주소 — 용어집 화면이 `?term=<id>` 로 용어를 고르고 상위 분류를 펼친다. */
export const glossaryTermHref = (id: number) => `/console/glossary?term=${id}`

/** 용어집 조회 결과(TODO-080) — 용어 이름은 용어집 화면 링크, 정의는 두 줄까지. */
function GlossaryTerms({ terms, note }: { terms: Obj[]; note: string }) {
  if (!terms.length) return <Empty text={note || "용어집에 해당하는 용어가 없습니다."} />
  return (
    <ul className="space-y-1">
      {terms.map((t, i) => {
        const id = num(t.id)
        const name = str(t.name) || "(이름 없음)"
        return (
          <li key={id ?? i} className="rounded-md border border-border bg-background px-2 py-1.5">
            <div className="flex items-center gap-1.5">
              <BookOpen className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              {id !== null
                ? <Link href={glossaryTermHref(id)} className="truncate font-medium text-primary hover:underline">{name}</Link>
                : <span className="truncate font-medium">{name}</span>}
            </div>
            {str(t.description)
              ? <div className="mt-0.5 line-clamp-2 text-sm">{str(t.description)}</div>
              : <div className="mt-0.5 text-sm text-muted-foreground">정의 없음</div>}
          </li>
        )
      })}
    </ul>
  )
}

/** 표준 준수 상태 이름 — 데이터셋 표준 용어 탭과 같은 말. */
const MAPPING_LABELS: Record<string, string> = { VIOLATION: "위반", UNMAPPED: "미매핑", SIMILAR: "유사" }

/**
 * 표준 준수 조회 결과(TODO-080) — 준수율 · 준수/위반/미매핑 수, 어긋난 컬럼 몇 개, 데이터셋 표준 용어 탭 링크.
 * 준수율 색은 품질 점수와 같은 기준(90 이상 양호, 70 이상 주의).
 */
function StandardCompliance({ r, datasetId }: { r: Obj; datasetId: number | null }) {
  const rate = num(r.compliance_rate)
  const total = num(r.total_columns)
  const issues = arr(r.non_compliant_columns)
  const counts: [string, number | null][] = [["준수", num(r.matched)], ["위반", num(r.violation)], ["미매핑", num(r.unmapped)]]
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <Shield className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        {rate !== null
          ? <span className={`rounded-full border px-2 py-0.5 text-sm font-semibold ${scoreTone(rate)}`}>준수율 {rate}%</span>
          : <span className="text-sm">준수율 미산출</span>}
        {counts.map(([label, n]) => n !== null && <span key={label} className="text-sm">{label} {n}</span>)}
        {total !== null && <span className="text-sm">/ 컬럼 {total}</span>}
        {datasetId !== null && (
          <Link href={datasetTabHref(datasetId, "terms")} className="ml-auto text-sm text-primary hover:underline">표준 용어 탭</Link>
        )}
      </div>
      {issues.length > 0 && (
        <ul className="space-y-0.5 text-sm">
          {issues.slice(0, 5).map((c, i) => {
            const status = str(c.status)
            return (
              <li key={i} className="flex gap-1.5">
                <XCircle className={`mt-0.5 h-3 w-3 shrink-0 ${status === "VIOLATION" ? "text-rose-500" : "text-amber-500"}`} />
                <span>
                  <span className="font-mono">{str(c.column)}</span>
                  <span> · {MAPPING_LABELS[status] ?? status}</span>
                  {str(c.mapped_term) && <span> · {str(c.mapped_term)}</span>}
                  {str(c.standard_physical_name) && <span className="font-mono"> ({str(c.standard_physical_name)})</span>}
                </span>
              </li>
            )
          })}
          {issues.length > 5 && <li>외 {issues.length - 5}개</li>}
        </ul>
      )}
    </div>
  )
}

/**
 * SQL 검증 결과 — 조회 전용 여부와 카탈로그 대조(TODO-038): 없는 테이블 · 컬럼은 빨간 글자로, 찾은 테이블은 데이터셋 링크로.
 * 대조를 못 했거나(옛 백엔드) 테이블만 봤으면 그 안내를 함께 보인다.
 */
function SqlValidation({ r }: { r: Obj }) {
  const ok = r.valid === true
  const check = sqlCheckSummary(r)
  const tables = arr(r.tables)
  return (
    <div className="space-y-1 text-sm">
      <div className={`inline-flex items-center gap-1.5 ${ok ? "text-emerald-700" : "text-rose-700"}`}>
        {ok ? <CheckCircle2 className="h-3.5 w-3.5" /> : <XCircle className="h-3.5 w-3.5" />}
        <span className="font-medium">{ok ? "통과" : "거부"}</span>
        {ok && r.catalog_checked === true && <span>— 카탈로그 대조 완료</span>}
        {!ok && !check.missing.length && str(r.reason) && <span>— {str(r.reason)}</span>}
      </div>
      {check.missingTables.length > 0 && (
        <div className="text-rose-700">
          카탈로그에 없는 테이블: <span className="font-mono">{check.missingTables.join(", ")}</span>
        </div>
      )}
      {check.missingColumns.length > 0 && (
        <div className="text-rose-700">
          스키마에 없는 컬럼: <span className="font-mono">{check.missingColumns.join(", ")}</span>
        </div>
      )}
      {tables.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
          <span>확인한 테이블</span>
          {tables.map((t, i) => {
            const id = num(t.dataset_id)
            const name = str(t.name)
            return id !== null
              ? <Link key={i} href={datasetHref(id)} className="font-mono text-primary hover:underline">{name}</Link>
              : <span key={i} className="font-mono">{name}</span>
          })}
        </div>
      )}
      {str(r.note) && <div className="text-muted-foreground">{str(r.note)}</div>}
    </div>
  )
}

/** 소유자 유형 이름 — 데이터셋 상세 소유자 영역과 같은 말. */
const OWNER_TYPE_LABELS: Record<string, string> = {
  TECHNICAL_OWNER: "기술 담당", BUSINESS_OWNER: "업무 담당", DATA_STEWARD: "데이터 스튜어드",
}

/** 소유자 조회 결과(TODO-039) — 소유자(유형) · 스튜어드 · 연락처 · 등록자. */
function DatasetOwners({ r }: { r: Obj }) {
  const id = num(r.id)
  const owners = arr(r.owners)
  const rows: [string, string][] = [["스튜어드", str(r.steward)], ["연락처", str(r.contact_email)], ["등록자", str(r.created_by)]]
  return (
    <div className="space-y-1 text-sm">
      {id !== null && <Link href={datasetHref(id)} className="font-medium text-primary hover:underline">{str(r.name)}</Link>}
      {owners.length > 0 ? (
        <ul className="flex flex-wrap gap-1.5">
          {owners.map((o, i) => (
            <li key={i} className="inline-flex items-center gap-1 rounded-md border border-border bg-background px-2 py-0.5">
              <User className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <span className="font-medium">{str(o.name)}</span>
              {str(o.type) && <span>· {OWNER_TYPE_LABELS[str(o.type)] ?? str(o.type)}</span>}
            </li>
          ))}
        </ul>
      ) : <div>지정된 소유자가 없습니다.</div>}
      <div className="flex flex-wrap gap-x-3 gap-y-0.5">
        {rows.filter(([, v]) => v).map(([k, v]) => <span key={k}>{k} {v}</span>)}
      </div>
    </div>
  )
}

/** 날짜만(YYYY-MM-DD) — 도구 결과의 ISO 시각에서. */
const day = (v: unknown) => str(v).slice(0, 10)

/** 열린 변경 요청 조회 결과(TODO-039) — 코드 · 제목은 변경 요청 상세 링크, 상태 · 데이터셋 · 요청자 · 날짜. */
function ChangeRequests({ items, openCount, note }: { items: Obj[]; openCount: number | null; note: string }) {
  if (!items.length) return <Empty text={note || "열린 변경 요청이 없습니다."} />
  return (
    <div className="space-y-1">
      {openCount !== null && openCount > items.length && <div className="text-sm">열린 요청 {openCount}건 중 최근 {items.length}건</div>}
      <ul className="space-y-1">
        {items.map((c, i) => {
          const id = num(c.id)
          const status = str(c.status)
          const title = `${str(c.code)} ${str(c.title)}`.trim()
          return (
            <li key={id ?? i} className="rounded-md border border-border bg-background px-2 py-1.5">
              <div className="flex items-center gap-1.5">
                <GitPullRequest className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                {id !== null
                  ? <Link href={`/console/changes/${id}`} className="truncate font-medium text-primary hover:underline">{title}</Link>
                  : <span className="truncate font-medium">{title}</span>}
                <ToneBadge size="sm" className="ml-auto shrink-0"
                  tone={CR_STATUS_TONE[status as keyof typeof CR_STATUS_TONE] ?? "neutral"}
                  label={CR_STATUS_LABEL[status as keyof typeof CR_STATUS_LABEL] ?? status} />
              </div>
              <div className="mt-0.5 flex flex-wrap gap-x-2 text-sm">
                {str(c.dataset_name) && <span>{str(c.dataset_name)}</span>}
                {str(c.requested_by) && <span>요청 {str(c.requested_by)}</span>}
                {day(c.created_at) && <span>{day(c.created_at)}</span>}
              </div>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

/** 최근 알림 조회 결과(TODO-039) — 요약은 알림 상세 링크, 심각도 · 상태 · 데이터셋 · 날짜. */
function RecentAlerts({ items, total, note }: { items: Obj[]; total: number | null; note: string }) {
  if (!items.length) return <Empty text={note || "조건에 맞는 알림이 없습니다."} />
  return (
    <div className="space-y-1">
      {total !== null && total > items.length && <div className="text-sm">전체 {total}건 중 최근 {items.length}건</div>}
      <ul className="space-y-1">
        {items.map((a, i) => {
          const id = num(a.id)
          const severity = str(a.severity)
          const summary = str(a.summary) || str(a.type) || "(요약 없음)"
          return (
            <li key={id ?? i} className="rounded-md border border-border bg-background px-2 py-1.5">
              <div className="flex items-center gap-1.5">
                {severity === "INFO"
                  ? <Bell className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  : <AlertTriangle className={`h-3.5 w-3.5 shrink-0 ${severity === "BREAKING" ? "text-rose-600" : "text-amber-600"}`} />}
                {id !== null
                  ? <Link href={`/console/alerts?alert=${id}`} className="truncate font-medium text-primary hover:underline">{summary}</Link>
                  : <span className="truncate font-medium">{summary}</span>}
                <ToneBadge size="sm" className="ml-auto shrink-0" tone={ALERT_STATUS_TONE[str(a.status)] ?? "neutral"}
                  label={ALERT_STATUS_LABEL[str(a.status)] ?? str(a.status)} />
              </div>
              <div className="mt-0.5 flex flex-wrap gap-x-2 text-sm">
                {severity && <SeverityBadge severity={severity} size="sm" />}
                {str(a.dataset_name) && <span>{str(a.dataset_name)}</span>}
                {str(a.affected_dataset_name) && <span>→ {str(a.affected_dataset_name)}</span>}
                {day(a.created_at) && <span>{day(a.created_at)}</span>}
              </div>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function Dots() {
  return (
    <span className="inline-flex gap-0.5 items-center">
      <span className="h-1 w-1 rounded-full bg-muted-foreground/60 motion-safe:animate-bounce [animation-delay:-0.3s]" />
      <span className="h-1 w-1 rounded-full bg-muted-foreground/60 motion-safe:animate-bounce [animation-delay:-0.15s]" />
      <span className="h-1 w-1 rounded-full bg-muted-foreground/60 motion-safe:animate-bounce" />
    </span>
  )
}
