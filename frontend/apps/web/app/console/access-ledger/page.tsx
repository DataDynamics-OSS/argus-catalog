"use client"

// 관리 › 이용 권한 대장(TODO-083 1-b) — 데이터셋 이용 권한 전체(필터 · CSV), 이행 · 원천 회수 확인 대기, 이용 신청 정책.
// 메뉴는 관리자 또는 access.ledger(명시 허용형)를 받은 역할에 열린다. 정책 저장 · 회수는 서버가 관리자 · 소유자로 다시 확인한다.

import { useCallback, useEffect, useState } from "react"
import { Download, RefreshCw } from "lucide-react"

import { Button } from "@workspace/ui/components/button"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import { Switch } from "@workspace/ui/components/switch"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"
import { DashboardHeader } from "@/components/dashboard-header"
import {
  downloadLedgerCsv, fetchLedger, getAccessSettings, listManagedGrants, putAccessSettings,
  type AccessGrant, type AccessSettings, type LedgerFilter,
} from "@/features/access/api"
import { GrantTable } from "@/features/access/grant-table"
import { useAuth } from "@/features/auth"
import { datasetHref } from "@/features/datasets/links"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

const SENSITIVITIES = ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"] as const
const STATUS_OPTIONS = [
  { value: "", label: "전체 상태" },
  { value: "ACTIVE", label: "이용 중" },
  { value: "PENDING_FULFILLMENT", label: "이행 대기" },
  { value: "EXPIRED", label: "만료" },
  { value: "REVOKED", label: "회수" },
]

export default function AccessLedgerPage() {
  return (
    <>
      <DashboardHeader title="이용 권한 대장" />
      <div className="flex flex-1 flex-col gap-3 p-4">
        <p className="text-sm text-muted-foreground">
          데이터셋 이용 신청으로 승인된 권한의 대장입니다. 누가 어떤 데이터셋을 어떤 수준으로 언제까지 쓰는지, 원천 시스템 권한을 주고
          거뒀는지를 봅니다. 만료는 1시간마다 자동으로 처리되고, 끝나기 7일 · 1일 전에 이용자와 소유자에게 알립니다.
        </p>
        <Tabs defaultValue="ledger">
          <TabsList>
            <TabsTrigger value="ledger">대장</TabsTrigger>
            <TabsTrigger value="queue">이행 · 회수 확인</TabsTrigger>
            <TabsTrigger value="policy">정책 설정</TabsTrigger>
          </TabsList>
          <TabsContent value="ledger" className="pt-3"><LedgerTab /></TabsContent>
          <TabsContent value="queue" className="pt-3"><QueueTab /></TabsContent>
          <TabsContent value="policy" className="pt-3"><PolicyTab /></TabsContent>
        </Tabs>
      </div>
    </>
  )
}

function LedgerTab() {
  const [filter, setFilter] = useState<LedgerFilter>({})
  const [grantee, setGrantee] = useState("")
  const [items, setItems] = useState<AccessGrant[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      setItems(await fetchLedger(filter))
    } catch (e) {
      setError(errorMessage(e) ?? "이용 권한 대장을 불러오지 못했습니다.")
    }
  }, [filter])

  useEffect(() => { void load() }, [load])

  return (
    <div className="flex flex-col gap-3">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); setFilter((f) => ({ ...f, grantee })) }}>
        <div className="flex flex-col gap-1">
          <Label htmlFor="ledger-status">상태</Label>
          <select id="ledger-status" value={filter.status ?? ""} onChange={(e) => setFilter((f) => ({ ...f, status: e.target.value || undefined }))}
            className="h-9 rounded-md border bg-background px-2 text-sm">
            {STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <Label htmlFor="ledger-exp">만료 임박</Label>
          <select id="ledger-exp" value={filter.expiringDays ?? ""} onChange={(e) => setFilter((f) => ({ ...f, expiringDays: e.target.value ? Number(e.target.value) : undefined }))}
            className="h-9 rounded-md border bg-background px-2 text-sm">
            <option value="">전체</option>
            <option value="7">7일 안</option>
            <option value="30">30일 안</option>
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <Label htmlFor="ledger-grantee">이용자 아이디</Label>
          <Input id="ledger-grantee" className="h-9 w-48" value={grantee} onChange={(e) => setGrantee(e.target.value)} placeholder="정확히 일치" />
        </div>
        <Button type="submit" size="sm" variant="outline">찾기</Button>
        <div className="ml-auto flex gap-2">
          <Button type="button" size="sm" variant="outline" onClick={() => void load()}><RefreshCw className="mr-1 h-4 w-4" /> 새로고침</Button>
          <Button type="button" size="sm" variant="outline"
            onClick={() => downloadLedgerCsv(filter).catch((e) => notifyError(e, "CSV 를 내려받지 못했습니다."))}>
            <Download className="mr-1 h-4 w-4" /> CSV
          </Button>
        </div>
      </form>
      {error && <p className="text-sm text-destructive">{error}</p>}
      {!items ? <p className="text-sm text-muted-foreground">불러오는 중…</p> : (
        <>
          <p className="text-sm">{items.length.toLocaleString()}건{items.length >= 2000 ? " (최근 2,000건까지 — 조건으로 좁히세요)" : ""}</p>
          <GrantTable items={items} onChanged={load} datasetHref={datasetHref} empty="조건에 맞는 이용 권한이 없습니다." />
        </>
      )}
    </div>
  )
}

function QueueTab() {
  const [items, setItems] = useState<AccessGrant[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => {
    setError(null)
    try {
      setItems(await listManagedGrants("queue"))
    } catch (e) {
      setError(errorMessage(e) ?? "목록을 불러오지 못했습니다.")
    }
  }, [])
  useEffect(() => { void load() }, [load])
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted-foreground">
        이행 대기 권한은 원천 시스템에 권한을 준 뒤 [이행 완료], 만료 · 회수된 권한은 원천 권한을 거둔 뒤 [회수 확인]을 누르세요.
      </p>
      {error && <p className="text-sm text-destructive">{error}</p>}
      {!items ? <p className="text-sm text-muted-foreground">불러오는 중…</p> : (
        <GrantTable items={items} onChanged={load} datasetHref={datasetHref} allowRevoke={false} empty="처리할 권한이 없습니다." />
      )}
    </div>
  )
}

function names(v: string): string[] {
  return v.split(",").map((s) => s.trim()).filter(Boolean)
}

function PolicyTab() {
  const { user } = useAuth()
  const canEdit = !!user?.is_admin
  const [s, setS] = useState<AccessSettings | null>(null)
  const [security, setSecurity] = useState("")
  const [fulfillers, setFulfillers] = useState("")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getAccessSettings().then((v) => {
      setS(v)
      setSecurity(v.security_approvers.join(", "))
      setFulfillers(v.fulfillers.join(", "))
    }).catch((e) => setError(errorMessage(e) ?? "정책을 불러오지 못했습니다."))
  }, [])

  if (error) return <p className="text-sm text-destructive">{error}</p>
  if (!s) return <p className="text-sm text-muted-foreground">불러오는 중…</p>

  async function save() {
    if (!s) return
    setSaving(true)
    try {
      const v = await putAccessSettings({ ...s, security_approvers: names(security), fulfillers: names(fulfillers) })
      setS(v)
      notifySuccess("이용 신청 정책을 저장했습니다. 새로 들어오는 신청부터 적용됩니다.")
    } catch (e) {
      notifyError(e, "이용 신청 정책을 저장하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  const toggleAuto = (x: string) => setS({
    ...s,
    auto_approve_sensitivities: s.auto_approve_sensitivities.includes(x)
      ? s.auto_approve_sensitivities.filter((v) => v !== x) : [...s.auto_approve_sensitivities, x],
  })

  return (
    <fieldset disabled={!canEdit || saving} className="flex max-w-3xl flex-col gap-5">
      {!canEdit && <p className="text-sm text-muted-foreground">정책은 관리자만 바꿀 수 있습니다(보기 전용).</p>}
      <div className="flex flex-col gap-1.5 rounded-md border p-3">
        <Label htmlFor="pol-enforce">카탈로그 안 실데이터 통제</Label>
        <select id="pol-enforce" value={s.enforce} onChange={(e) => setS({ ...s, enforce: e.target.value as AccessSettings["enforce"] })}
          className="h-9 w-full max-w-md rounded-md border bg-background px-2 text-sm">
          <option value="off">끔 — 샘플 보기 기능 권한만 본다</option>
          <option value="audit">관찰 — 막지 않고, 막혔을 요청을 감사 로그에 남긴다</option>
          <option value="on">켬 — 이용 권한이 없으면 실데이터를 막는다</option>
        </select>
        <p className="text-xs text-muted-foreground">
          샘플 데이터 · 프로파일의 실제 값 · 품질 위반 샘플이 대상입니다(메타데이터는 막지 않음). 켜기 전에 관찰 모드로 감사 로그
          (분류 &lsquo;이용 신청&rsquo;, 작업 ACCESS_DENY_OBSERVED)에서 영향을 확인하세요. 켜면 AI 어시스턴트는 신청 없이 열람할 수 있는
          데이터셋의 샘플만 씁니다.
        </p>
        <span className="mt-1 text-sm font-medium">신청 없이 열람할 민감도(개인정보가 없는 데이터셋)</span>
        <div className="flex flex-wrap gap-4">
          {SENSITIVITIES.map((x) => (
            <label key={x} className="flex items-center gap-1.5 text-sm">
              <input type="checkbox" checked={s.open_sensitivities.includes(x)} className="size-4"
                onChange={() => setS({ ...s, open_sensitivities: s.open_sensitivities.includes(x) ? s.open_sensitivities.filter((v) => v !== x) : [...s.open_sensitivities, x] })} />
              {x}
            </label>
          ))}
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="pol-default">민감도가 비어 있는 데이터셋</Label>
        <select id="pol-default" value={s.default_sensitivity} onChange={(e) => setS({ ...s, default_sensitivity: e.target.value })}
          className="h-9 w-56 rounded-md border bg-background px-2 text-sm">
          {SENSITIVITIES.map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
      </div>
      <div className="flex flex-col gap-1.5">
        <span className="text-sm font-medium">결재 없이 자동 승인할 민감도</span>
        <div className="flex flex-wrap gap-4">
          {SENSITIVITIES.map((x) => (
            <label key={x} className="flex items-center gap-1.5 text-sm">
              <input type="checkbox" checked={s.auto_approve_sensitivities.includes(x)} onChange={() => toggleAuto(x)} className="size-4" />{x}
            </label>
          ))}
        </div>
        <p className="text-xs text-muted-foreground">개인정보 컬럼이 범위에 들거나 반출(EXPORT)이면 자동 승인하지 않습니다.</p>
      </div>
      <div className="flex flex-col gap-1.5">
        <span className="text-sm font-medium">민감도별 최대 이용 기간(일)</span>
        <div className="flex flex-wrap gap-3">
          {SENSITIVITIES.map((x) => (
            <label key={x} className="flex items-center gap-1.5 text-sm">
              {x}
              <Input type="number" min={1} max={3650} className="h-9 w-24" value={s.max_days[x] ?? ""}
                onChange={(e) => setS({ ...s, max_days: { ...s.max_days, [x]: Number(e.target.value) } })} />
            </label>
          ))}
        </div>
        <p className="text-xs text-muted-foreground">개인정보 컬럼이 범위에 들면 90일을 넘지 않습니다.</p>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="pol-due">결재 단계 처리 기한(일)</Label>
        <Input id="pol-due" type="number" min={1} max={90} className="h-9 w-24" value={s.step_due_days}
          onChange={(e) => setS({ ...s, step_due_days: Number(e.target.value) })} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="pol-sec">보안 담당 결재자(아이디, 쉼표)</Label>
        <Input id="pol-sec" value={security} onChange={(e) => setSecurity(e.target.value)} placeholder="비우면 관리자가 대신 결재" />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="pol-ful">이행 담당(아이디, 쉼표)</Label>
        <Input id="pol-ful" value={fulfillers} onChange={(e) => setFulfillers(e.target.value)} placeholder="데이터 소유자와 함께 이행 · 회수 알림을 받습니다" />
        <p className="text-xs text-muted-foreground">모든 데이터셋의 이행을 표시하려면 권한 관리에서 기능 권한 &lsquo;이용 권한 이행 표시&rsquo;도 주세요.</p>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <Switch checked={s.fulfillment_required} onCheckedChange={(v) => setS({ ...s, fulfillment_required: v })} aria-label="이행 확인 필요" />
        승인 뒤 담당자 이행 표시를 기다린다(끄면 승인 즉시 이용 중)
      </label>
      {canEdit && <div><Button type="button" onClick={() => void save()} disabled={saving}>저장</Button></div>}
    </fieldset>
  )
}
