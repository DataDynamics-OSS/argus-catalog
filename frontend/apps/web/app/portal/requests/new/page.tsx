"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useMemo, useState, type FormEvent } from "react"
import { ArrowRight, CheckCircle2, Info, Search, ShieldAlert, Users } from "lucide-react"

import {
  ACCESS_LEVEL_LABEL, ACCESS_USAGE_LABEL, createAccessRequest, fetchAccessPolicy,
  type AccessLevel, type AccessPolicy, type AccessUsage,
} from "@/features/access/api"
import { addDays, myRequestHref } from "@/features/access/labels"
import { fetchDataset } from "@/features/datasets/api"
import type { DatasetDetail } from "@/features/datasets/data/schema"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { hubDatasetHref } from "@/features/hub/format"
import { HUB_DATASETS_PATH } from "@/features/hub/menu"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"

const LEVELS: AccessLevel[] = ["READ_MASKED", "READ", "EXPORT"]
const LEVEL_HINT: Record<AccessLevel, string> = {
  READ_MASKED: "개인정보 컬럼 값은 가려진 채로 조회",
  READ: "모든 값을 조회(반출 · 내려받기 제외)",
  EXPORT: "파일로 내려받거나 다른 시스템으로 반출 — 결재 단계가 늘어납니다",
}
const USAGES: AccessUsage[] = ["ANALYSIS", "REPORTING", "DASHBOARD", "ETL", "ML_TRAINING", "OTHER"]

type FieldWithPii = DatasetDetail["schema_fields"][number] & { pii_type?: string | null }

/** 이용 신청서 — 공공데이터포털 활용신청처럼 확인사항 · 처리 절차 · 신청 항목을 한 화면에(TODO-083 1-d, 목업 07). */
export default function HubAccessRequestPage() {
  return (
    <Suspense>
      <RequestForm />
    </Suspense>
  )
}

function RequestForm() {
  const router = useRouter()
  const params = useSearchParams()
  const datasetId = Number(params.get("dataset"))
  const renewId = params.get("renew") ? Number(params.get("renew")) : null
  const { canUseFeature, loaded } = usePermissions()

  const [ds, setDs] = useState<DatasetDetail | null>(null)
  const [policy, setPolicy] = useState<AccessPolicy | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [level, setLevel] = useState<AccessLevel>("READ")
  const [usage, setUsage] = useState<AccessUsage>("ANALYSIS")
  const [purpose, setPurpose] = useState("")
  const [validFrom, setValidFrom] = useState("")
  const [validUntil, setValidUntil] = useState("")
  const [scopeAll, setScopeAll] = useState(true)
  const [columns, setColumns] = useState<string[]>([])
  const [system, setSystem] = useState("")
  const [agreePrivacy, setAgreePrivacy] = useState(false)
  const [agreeUse, setAgreeUse] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [prefilled, setPrefilled] = useState(false)

  useEffect(() => {
    if (!Number.isInteger(datasetId) || datasetId <= 0) return
    fetchDataset(datasetId).then(setDs).catch((e) => setLoadError(errorMessage(e) ?? "데이터셋을 불러오지 못했습니다."))
  }, [datasetId])

  // 수준 · 컬럼 범위가 바뀌면 예상 결재선 · 기간 상한이 달라진다
  const scopeCols = scopeAll ? null : columns
  useEffect(() => {
    if (!Number.isInteger(datasetId) || datasetId <= 0) return
    let alive = true
    fetchAccessPolicy(datasetId, level, scopeCols && scopeCols.length ? scopeCols : null)
      .then((p) => alive && setPolicy(p))
      .catch((e) => alive && setLoadError(errorMessage(e) ?? "이용 신청 정보를 불러오지 못했습니다."))
    return () => { alive = false }
  }, [datasetId, level, scopeCols])

  // 처음 한 번 — 기간 기본값, 연장이면 원 권한의 수준 · 범위
  useEffect(() => {
    if (!policy || prefilled) return
    setPrefilled(true)
    const g = policy.active_grant
    if (renewId && g && g.id === renewId) {
      setLevel(g.access_level)
      if (g.columns) {
        setScopeAll(false)
        setColumns(g.columns)
      }
      // 연장은 오늘부터 상한까지 — 승인되면 원 권한의 종료일이 이 날짜로 늘어난다
      setValidFrom(policy.default_valid_from)
      setValidUntil(addDays(policy.default_valid_from, policy.max_valid_days))
    } else {
      setValidFrom(policy.default_valid_from)
      setValidUntil(policy.default_valid_until)
    }
  }, [policy, prefilled, renewId])

  const fields = useMemo(() => [...(ds?.schema_fields ?? [])].sort((a, b) => a.ordinal - b.ordinal) as FieldWithPii[], [ds])
  const piiNames = useMemo(() => new Set([...(ds?.pii_fields ?? []), ...fields.filter((f) => f.pii_type).map((f) => f.field_path)]), [ds, fields])
  const maxUntil = validFrom && policy ? addDays(validFrom, policy.max_valid_days) : undefined

  const trail = ["데이터 요청 지원센터", "이용 신청"]
  if (!Number.isInteger(datasetId) || datasetId <= 0) {
    return (
      <HubPageHead trail={trail} title="이용 신청">
        <Notice>신청할 데이터셋을 먼저 고르세요. <Link href={HUB_DATASETS_PATH} className="font-bold underline">데이터 목록으로 →</Link></Notice>
      </HubPageHead>
    )
  }
  if (loaded && !canUseFeature("access.request")) {
    return <HubPageHead trail={trail} title="이용 신청"><Notice>이용 신청 권한이 없습니다. 관리자에게 문의해 주세요.</Notice></HubPageHead>
  }
  if (loadError) {
    return <HubPageHead trail={trail} title="이용 신청"><Notice tone="error">{loadError}</Notice></HubPageHead>
  }
  if (!ds || !policy) {
    return <HubPageHead trail={trail} title="이용 신청"><p className="py-16 text-center text-sm text-[#464c53]">불러오는 중…</p></HubPageHead>
  }

  const isRenew = !!renewId && policy.active_grant?.id === renewId
  const blocked =
    policy.is_owner ? <>이 데이터셋의 소유자라 신청 없이 이용할 수 있습니다.</>
      : policy.open_request ? <>진행 중인 신청이 있습니다. <Link href={myRequestHref(policy.open_request.id)} className="font-bold underline">{policy.open_request.req_code} 진행 상황 보기 →</Link></>
        : (policy.my_status === "ACTIVE" || policy.my_status === "EXPIRING" || policy.my_status === "PENDING") && !isRenew
          ? <>이미 이용 권한이 있습니다. 기한을 늘리려면 마이페이지 보유 권한에서 연장 신청을 하세요.</>
          : null

  const purposeOk = purpose.trim().length >= 10
  const scopeOk = scopeAll || columns.length > 0
  const periodOk = !!validFrom && !!validUntil && validUntil > validFrom && (!maxUntil || validUntil <= maxUntil)
  const ready = purposeOk && scopeOk && periodOk && agreePrivacy && agreeUse && !submitting && !blocked

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!ready) return
    setSubmitting(true)
    setSubmitError(null)
    try {
      const req = await createAccessRequest({
        dataset_id: datasetId, access_level: level, usage, purpose: purpose.trim(),
        valid_from: validFrom, valid_until: validUntil, columns: scopeAll ? null : columns,
        consumer_system: system.trim() || null, renew_of_grant_id: isRenew ? renewId : null,
      })
      router.push(myRequestHref(req.id))
    } catch (err) {
      setSubmitError(errorMessage(err) ?? "이용 신청을 하지 못했습니다.")
      setSubmitting(false)
    }
  }

  return (
    <HubPageHead trail={trail} title={isRenew ? "이용 기간 연장 신청" : "이용 신청"}>
      <div className="mx-auto max-w-[1100px]">
        <p className="mb-8 rounded-lg bg-[#f4f5f6] px-6 py-4 text-[15px]">
          <Link href={hubDatasetHref(ds.id)} className="font-bold underline">{ds.display_name || ds.name}</Link>
          {" "}데이터셋의 이용을 신청합니다. 데이터 소유자 등의 결재를 거쳐 승인되면 마이페이지에서 진행 상황과 이용 권한을 확인할 수 있습니다.
        </p>
        {blocked && <Notice>{blocked}</Notice>}

        <Section title="신청 전 확인사항">
          <div className="grid gap-4 md:grid-cols-3">
            <InfoCard icon={<Search className="size-6" aria-hidden />} title="같은 데이터가 있는지">
              비슷한 데이터셋에 이미 이용 권한이 있는지 먼저 확인하세요. 소유자는 신청 없이 이용합니다.
            </InfoCard>
            <InfoCard icon={<ShieldAlert className="size-6" aria-hidden />} title="민감도 · 개인정보">
              이 데이터셋은 <b>{policy.sensitivity}</b>{policy.sensitivity_defaulted ? "(미지정 → 내부로 처리)" : ""}
              {policy.pii_in_scope ? " 이고, 신청 범위에 개인정보 컬럼이 들어 있습니다. 필요한 컬럼만 고르면 결재가 줄어듭니다." : " 입니다."}
            </InfoCard>
            <InfoCard icon={<Info className="size-6" aria-hidden />} title="원천 시스템 권한">
              승인 뒤 담당자가 원천 시스템(Trino · DB 등)에 권한을 부여하면 &lsquo;이용 중&rsquo;으로 바뀝니다.
              {policy.fulfillment_required ? "" : " 이 설치는 승인 즉시 이용 중으로 바뀝니다."}
            </InfoCard>
          </div>
        </Section>

        <Section title="처리 절차">
          {policy.auto_approve ? (
            <p className="flex items-center gap-2 rounded-xl border border-[#cdd1d5] px-6 py-5 text-[15px]">
              <CheckCircle2 className="size-5 text-[#1b5e20]" aria-hidden /> 이 신청은 결재 없이 바로 승인됩니다.
            </p>
          ) : (
            <ol className="flex flex-wrap items-stretch gap-2">
              <Step n={0} title="신청" who="신청자" />
              {policy.chain.map((s) => (
                <li key={s.step_order} className="flex items-stretch gap-2">
                  <ArrowRight className="mt-6 size-4 shrink-0 text-[#464c53]" aria-hidden />
                  <Step n={s.step_order} title={s.role_label}
                    who={s.candidates.join(", ")} note={`${policy.step_due_days}일 안 처리 · 후보 중 한 명`} />
                </li>
              ))}
              <li className="flex items-stretch gap-2">
                <ArrowRight className="mt-6 size-4 shrink-0 text-[#464c53]" aria-hidden />
                <Step n={policy.chain.length + 1} title="승인 · 이용" who={policy.fulfillment_required ? "담당자 권한 부여 후" : "바로"} />
              </li>
            </ol>
          )}
          {policy.excluded_approvers.length > 0 && (
            <p className="mt-2 text-[13px] text-[#464c53]">
              결재 후보에서 빠진 사람: {policy.excluded_approvers.map((x) => `${x.name}(${x.reason})`).join(", ")}
            </p>
          )}
          <p className="mt-2 text-[13px] text-[#8f1d1d]">※ 결재자가 기한 안에 처리하지 않으면 신청은 자동으로 반려됩니다. 반려되면 사유를 확인하고 다시 신청할 수 있습니다.</p>
        </Section>

        <form onSubmit={submit}>
          <Section title="신청 항목">
            <div className="flex flex-col divide-y divide-[#e6e8ea] border-t-2 border-[#1e2124]">
              <Row label="접근 수준" required>
                <fieldset className="flex flex-col gap-2">
                  <legend className="sr-only">접근 수준</legend>
                  {LEVELS.map((l) => (
                    <label key={l} className="flex cursor-pointer items-start gap-2 text-[15px]">
                      <input type="radio" name="level" value={l} checked={level === l} onChange={() => setLevel(l)} className="mt-1 size-4 accent-[#063a74]" />
                      <span><b>{ACCESS_LEVEL_LABEL[l]}</b> <span className="text-[13px] text-[#464c53]">— {LEVEL_HINT[l]}</span></span>
                    </label>
                  ))}
                </fieldset>
              </Row>
              <Row label="이용 범위" required>
                <div className="flex flex-col gap-2">
                  <div className="flex gap-4 text-[15px]">
                    <label className="flex cursor-pointer items-center gap-2"><input type="radio" name="scope" checked={scopeAll} onChange={() => setScopeAll(true)} className="size-4 accent-[#063a74]" />전체 컬럼</label>
                    <label className="flex cursor-pointer items-center gap-2"><input type="radio" name="scope" checked={!scopeAll} onChange={() => setScopeAll(false)} className="size-4 accent-[#063a74]" />컬럼 고르기</label>
                  </div>
                  {!scopeAll && (
                    <div className="max-h-64 overflow-y-auto rounded-md border border-[#cdd1d5] p-3">
                      <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                        {fields.map((f) => (
                          <label key={f.id} className="flex cursor-pointer items-center gap-2 text-sm">
                            <input
                              type="checkbox"
                              checked={columns.includes(f.field_path)}
                              onChange={() => setColumns((c) => c.includes(f.field_path) ? c.filter((x) => x !== f.field_path) : [...c, f.field_path])}
                              className="size-4 accent-[#063a74]"
                            />
                            <span className="font-mono text-[13px]">{f.field_path}</span>
                            {f.display_name && <span className="text-[#464c53]">{f.display_name}</span>}
                            {piiNames.has(f.field_path) && <span className="rounded bg-[#fde2e2] px-1.5 text-xs text-[#8f1d1d]">개인정보</span>}
                          </label>
                        ))}
                      </div>
                      {!scopeOk && <p className="mt-2 text-[13px] text-[#8f1d1d]">컬럼을 하나 이상 고르세요.</p>}
                    </div>
                  )}
                </div>
              </Row>
              <Row label="사용 방식" required htmlFor="usage">
                <select id="usage" value={usage} onChange={(e) => setUsage(e.target.value as AccessUsage)}
                  className="h-11 rounded-md border border-[#cdd1d5] bg-white px-3 text-[15px]">
                  {USAGES.map((u) => <option key={u} value={u}>{ACCESS_USAGE_LABEL[u]}</option>)}
                </select>
              </Row>
              <Row label="이용 목적" required htmlFor="purpose">
                <textarea id="purpose" rows={4} value={purpose} onChange={(e) => setPurpose(e.target.value)} maxLength={4000}
                  placeholder="예: 월간 채널별 매출 리포트를 자동으로 만들기 위해 지난 2년 데이터를 조회합니다."
                  className="w-full rounded-md border border-[#cdd1d5] px-3 py-2 text-[15px]" />
                <p className={`mt-1 text-[13px] ${purposeOk || !purpose ? "text-[#464c53]" : "text-[#8f1d1d]"}`}>10자 이상 · {purpose.trim().length}자</p>
              </Row>
              <Row label="이용 기간" required>
                <div className="flex flex-wrap items-center gap-2 text-[15px]">
                  <label className="sr-only" htmlFor="from">시작일</label>
                  <input id="from" type="date" value={validFrom} min={policy.default_valid_from} onChange={(e) => setValidFrom(e.target.value)}
                    className="h-11 rounded-md border border-[#cdd1d5] px-3" />
                  <span>~</span>
                  <label className="sr-only" htmlFor="until">종료일</label>
                  <input id="until" type="date" value={validUntil} min={validFrom || undefined} max={maxUntil} onChange={(e) => setValidUntil(e.target.value)}
                    className="h-11 rounded-md border border-[#cdd1d5] px-3" />
                  <span className="text-[13px] text-[#464c53]">최대 {policy.max_valid_days}일</span>
                </div>
                {!periodOk && validUntil && <p className="mt-1 text-[13px] text-[#8f1d1d]">종료일은 시작일 뒤, 최대 {policy.max_valid_days}일 안이어야 합니다.</p>}
              </Row>
              <Row label="사용 시스템" htmlFor="system">
                <input id="system" value={system} onChange={(e) => setSystem(e.target.value)} maxLength={200}
                  placeholder="예: 마케팅 대시보드 (선택)" className="h-11 w-full max-w-md rounded-md border border-[#cdd1d5] px-3 text-[15px]" />
              </Row>
            </div>
          </Section>

          <Section title="동의">
            <div className="flex flex-col gap-2 rounded-xl bg-[#f4f5f6] px-6 py-5 text-[15px]">
              <label className="flex cursor-pointer items-start gap-2">
                <input type="checkbox" checked={agreePrivacy} onChange={(e) => setAgreePrivacy(e.target.checked)} className="mt-1 size-4 accent-[#063a74]" />
                신청 내용(목적 · 범위 · 기간)이 결재자와 데이터 소유자에게 공유되고 이용 기록으로 남는 데 동의합니다.
              </label>
              <label className="flex cursor-pointer items-start gap-2">
                <input type="checkbox" checked={agreeUse} onChange={(e) => setAgreeUse(e.target.checked)} className="mt-1 size-4 accent-[#063a74]" />
                승인된 목적 · 범위 · 기간 안에서만 이용하고, 개인정보를 포함한 데이터를 외부에 반출하지 않겠습니다.
              </label>
            </div>
          </Section>

          {submitError && <Notice tone="error">{submitError}</Notice>}
          <div className="mt-8 flex justify-end gap-2">
            <Link href={hubDatasetHref(ds.id)} className="rounded-md border border-[#cdd1d5] px-6 py-3 text-[15px] font-bold">취소</Link>
            <button type="submit" disabled={!ready}
              className="cursor-pointer rounded-md bg-[#063a74] px-8 py-3 text-[15px] font-bold text-white disabled:cursor-not-allowed disabled:opacity-40">
              {submitting ? "신청하는 중…" : isRenew ? "연장 신청하기" : "신청하기"}
            </button>
          </div>
        </form>
      </div>
    </HubPageHead>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mb-10">
      <h2 className="mb-4 text-2xl font-extrabold">{title}</h2>
      {children}
    </section>
  )
}

function Notice({ children, tone = "info" }: { children: React.ReactNode; tone?: "info" | "error" }) {
  return (
    <p className={`mb-6 rounded-lg px-6 py-4 text-[15px] ${tone === "error" ? "border border-[#fde2e2] bg-[#fff6f6] text-[#8f1d1d]" : "bg-[#ecf2fe] text-[#1e2124]"}`}>
      {children}
    </p>
  )
}

function InfoCard({ icon, title, children }: { icon: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-[#cdd1d5] p-5">
      <span className="flex size-11 items-center justify-center rounded-full bg-[#ecf2fe] text-[#063a74]">{icon}</span>
      <strong className="text-base">{title}</strong>
      <p className="text-sm leading-relaxed text-[#464c53]">{children}</p>
    </div>
  )
}

function Step({ n, title, who, note }: { n: number; title: string; who: string; note?: string }) {
  return (
    <div className="flex min-w-[160px] flex-col gap-1 rounded-lg border border-[#cdd1d5] px-4 py-3">
      <span className="flex items-center gap-2">
        <span className="flex size-6 items-center justify-center rounded bg-[#063a74] text-xs font-bold text-white">{n + 1}</span>
        <b className="text-[15px]">{title}</b>
      </span>
      <span className="flex items-center gap-1 text-[13px] text-[#33363d]"><Users className="size-3.5" aria-hidden />{who || "—"}</span>
      {note && <span className="text-xs text-[#464c53]">{note}</span>}
    </div>
  )
}

function Row({ label, required, htmlFor, children }: { label: string; required?: boolean; htmlFor?: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-1 gap-2 py-4 md:grid-cols-[180px_1fr]">
      {htmlFor ? (
        <label htmlFor={htmlFor} className="pt-2 text-[15px] font-bold">{label}{required && <span className="text-[#8f1d1d]"> *</span>}</label>
      ) : (
        <span className="pt-2 text-[15px] font-bold">{label}{required && <span className="text-[#8f1d1d]"> *</span>}</span>
      )}
      <div>{children}</div>
    </div>
  )
}
