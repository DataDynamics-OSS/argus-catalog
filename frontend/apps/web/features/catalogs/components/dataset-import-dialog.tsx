"use client"

// Excel 로 데이터셋 · 컬럼 일괄 등록 (TODO-CAT-008, design/dataset-bulk-import-design.md 8장)
// 1) 서식 · 파일 · 기존 데이터셋 처리 방식 → 2) 미리 보기(저장 없음) → 3) 등록 결과

import { Fragment, useEffect, useMemo, useRef, useState } from "react"
import { ChevronDown, ChevronRight, Download, FileSpreadsheet, Upload } from "lucide-react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@workspace/ui/components/dialog"
import { Label } from "@workspace/ui/components/label"
import { RadioGroup, RadioGroupItem } from "@workspace/ui/components/radio-group"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"
import {
  fetchBulkTemplate,
  fetchCatalogs,
  importCatalogDatasets,
  syncConnection,
  type BulkImportAction,
  type BulkImportMode,
  type BulkImportResponse,
  type BulkImportResult,
  type Catalog,
} from "@/features/catalogs/api"
import { Tip } from "@/components/tip"
import { ACTION_LABEL, MODE_OPTIONS, downloadBlob, issueWhere, resultCsv } from "@/features/catalogs/bulk-import"
import { datasetHref } from "@/features/datasets/links"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

type Step = "select" | "preview" | "done"

const ACTION_VARIANT: Record<BulkImportAction, "success" | "info" | "muted" | "warning" | "destructive"> = {
  created: "success",
  updated: "info",
  unchanged: "muted",
  skipped: "muted",
  failed: "destructive",
}
const SUMMARY_KEYS: (BulkImportAction | "warnings")[] = ["created", "updated", "unchanged", "skipped", "failed", "warnings"]

function SummaryLine({ resp }: { resp: BulkImportResponse }) {
  return (
    <div className="flex flex-wrap gap-2 text-sm" data-testid="bulk-summary">
      {SUMMARY_KEYS.map((k) => (
        <span key={k} className="rounded-md border px-2 py-1">
          {k === "warnings" ? "경고" : ACTION_LABEL[k]}{" "}
          <b className={k === "failed" && resp.summary[k] ? "text-destructive" : undefined}>{resp.summary[k]}</b>
        </span>
      ))}
    </div>
  )
}

function ResultRow({ r, done }: { r: BulkImportResult; done: boolean }) {
  const [open, setOpen] = useState(r.errors.length > 0)
  const detail = r.errors.length + r.warnings.length + r.changes.length > 0
  return (
    <Fragment>
      <tr className="border-t">
        <td className="w-6 px-2 py-1.5">
          {detail && (
            <Tip label={open ? "접기" : "펼치기"}>
              <button type="button" aria-label={open ? "접기" : "펼치기"} onClick={() => setOpen((o) => !o)}>
                {open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
              </button>
            </Tip>
          )}
        </td>
        <td className="px-2 py-1.5 font-mono text-xs">
          {done && r.dataset_id && r.action !== "failed"
            ? <a className="hover:underline" href={datasetHref(r.dataset_id)} target="_blank" rel="noreferrer">{r.path}</a>
            : r.path}
          {r.is_synced && <Badge variant="muted" className="ml-2">수집</Badge>}
        </td>
        <td className="px-2 py-1.5"><Badge variant={ACTION_VARIANT[r.action]}>{ACTION_LABEL[r.action]}</Badge></td>
        <td className="px-2 py-1.5 text-right tabular-nums">{r.columns}</td>
        <td className="px-2 py-1.5 text-right tabular-nums">
          {r.errors.length > 0 && <span className="text-destructive">오류 {r.errors.length}</span>}
          {r.errors.length > 0 && r.warnings.length > 0 && " · "}
          {r.warnings.length > 0 && <span className="text-warning">경고 {r.warnings.length}</span>}
        </td>
      </tr>
      {open && detail && (
        <tr className="bg-muted/30">
          <td />
          <td colSpan={4} className="px-2 py-1.5 text-xs">
            <ul className="space-y-0.5">
              {r.errors.map((e, i) => (
                <li key={`e${i}`} className="text-destructive">오류 · {issueWhere(e)} — {e.message}</li>
              ))}
              {r.warnings.map((w, i) => (
                <li key={`w${i}`} className="text-warning">경고 · {issueWhere(w)} — {w.message}</li>
              ))}
              {r.changes.map((c, i) => <li key={`c${i}`} className="text-muted-foreground">{c}</li>)}
            </ul>
          </td>
        </tr>
      )}
    </Fragment>
  )
}

function ResultTable({ resp, done }: { resp: BulkImportResponse; done: boolean }) {
  const [issuesOnly, setIssuesOnly] = useState(false)
  const rows = useMemo(
    () => (issuesOnly ? resp.results.filter((r) => r.errors.length + r.warnings.length > 0) : resp.results),
    [resp, issuesOnly],
  )
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <SummaryLine resp={resp} />
        <label className="flex items-center gap-1.5 text-sm">
          <Checkbox checked={issuesOnly} onCheckedChange={(v) => setIssuesOnly(v === true)} /> 오류 · 경고만
        </label>
      </div>
      {resp.file_warnings.length > 0 && (
        <ul className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-warning">
          {resp.file_warnings.map((w, i) => <li key={i}>{issueWhere(w)} — {w.message}</li>)}
        </ul>
      )}
      <div className="max-h-[50vh] overflow-auto rounded-md border">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-muted text-left text-xs">
            <tr>
              <th />
              <th className="px-2 py-1.5 font-medium">경로</th>
              <th className="px-2 py-1.5 font-medium">동작</th>
              <th className="px-2 py-1.5 text-right font-medium">컬럼</th>
              <th className="px-2 py-1.5 text-right font-medium">오류 · 경고</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => <ResultRow key={r.path} r={r} done={done} />)}
            {rows.length === 0 && (
              <tr><td colSpan={5} className="px-2 py-4 text-center text-muted-foreground">표시할 데이터셋이 없습니다.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function DatasetImportDialog({
  open,
  onOpenChange,
  presetCatalogId,
  onImported,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 카탈로그 상세에서 열면 그 카탈로그로 고정 */
  presetCatalogId?: number
  onImported?: () => void | Promise<void>
}) {
  const [catalogs, setCatalogs] = useState<Catalog[]>([])
  const [catalogId, setCatalogId] = useState(presetCatalogId ? String(presetCatalogId) : "")
  const [file, setFile] = useState<File | null>(null)
  const [mode, setMode] = useState<BulkImportMode>("skip")
  const [step, setStep] = useState<Step>("select")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [resp, setResp] = useState<BulkImportResponse | null>(null)
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!open || presetCatalogId) return
    fetchCatalogs()
      .then((c) => setCatalogs(c.filter((x) => x.source_type === "ARGUS" || Boolean(syncConnection(x)))))
      .catch((e) => setError(errorMessage(e) ?? "카탈로그 목록을 불러오지 못했습니다."))
  }, [open, presetCatalogId])

  const pick = (f: File | undefined | null) => {
    if (!f) return
    if (!f.name.toLowerCase().endsWith(".xlsx")) {
      setError("Excel(.xlsx) 파일만 올릴 수 있습니다.")
      return
    }
    setError(null)
    setFile(f)
  }

  const template = async () => {
    try {
      downloadBlob(await fetchBulkTemplate(), "데이터셋_일괄등록_서식.xlsx")
    } catch (e) {
      notifyError(e, "서식을 내려받지 못했습니다.")
    }
  }

  const run = async (dryRun: boolean) => {
    if (!file || !catalogId) return
    setBusy(true)
    setError(null)
    try {
      const r = await importCatalogDatasets(Number(catalogId), file, { dryRun, mode })
      setResp(r)
      setStep(dryRun ? "preview" : "done")
      if (!dryRun) {
        const s = r.summary
        notifySuccess(`일괄 등록 — 새로 만듦 ${s.created} · 갱신 ${s.updated}${s.failed ? ` · 실패 ${s.failed}` : ""}`)
        await onImported?.()
      }
    } catch (e) {
      setError(errorMessage(e) ?? "처리하지 못했습니다.")
    } finally {
      setBusy(false)
    }
  }

  const applicable = resp ? resp.summary.created + resp.summary.updated : 0

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent className="sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>Excel 로 데이터셋 일괄 등록</DialogTitle>
          <DialogDescription>
            {step === "select" && "서식에 데이터셋과 컬럼을 적어 올리면, 저장하기 전에 검증 결과를 먼저 보여 줍니다."}
            {step === "preview" && "아직 저장하지 않았습니다. 결과를 확인하고 [등록]을 누르세요 — 오류가 있는 데이터셋은 건너뜁니다."}
            {step === "done" && "등록을 마쳤습니다. 실패한 데이터셋은 사유를 보고 파일을 고쳐 다시 올리세요."}
          </DialogDescription>
        </DialogHeader>

        {step === "select" && (
          <div className="space-y-4">
            {!presetCatalogId && (
              <div className="space-y-1.5">
                <Label htmlFor="bulk-catalog">카탈로그</Label>
                <Select value={catalogId} onValueChange={setCatalogId}>
                  <SelectTrigger id="bulk-catalog"><SelectValue placeholder="데이터셋을 등록할 카탈로그" /></SelectTrigger>
                  <SelectContent>
                    {catalogs.map((c) => (
                      <SelectItem key={c.id} value={String(c.id)}>
                        {c.name}{c.source_type === "ARGUS" ? " (직접 등록)" : ""}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            <div className="flex items-center justify-between gap-2 rounded-md border px-3 py-2 text-sm">
              <span>
                <b>데이터셋</b> 시트에 한 행에 데이터셋 하나, <b>컬럼</b> 시트에 한 행에 컬럼 하나를 적습니다. 열 설명은 <b>안내</b> 시트에 있습니다.
              </span>
              <Button size="sm" variant="outline" onClick={template}>
                <Download className="mr-1 h-3.5 w-3.5" /> 서식 내려받기
              </Button>
            </div>
            <div
              role="button"
              tabIndex={0}
              data-testid="bulk-drop"
              onClick={() => inputRef.current?.click()}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
              onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files?.[0]) }}
              className={`flex cursor-pointer flex-col items-center gap-1 rounded-md border-2 border-dashed px-4 py-6 text-sm ${dragging ? "border-primary bg-primary/5" : "border-muted-foreground/30"}`}
            >
              {file ? (
                <>
                  <FileSpreadsheet className="h-6 w-6 text-success" />
                  <span className="font-medium">{file.name}</span>
                  <span className="text-xs text-muted-foreground">{(file.size / 1024).toFixed(1)} KB · 다른 파일을 고르려면 누르세요</span>
                </>
              ) : (
                <>
                  <Upload className="h-6 w-6 text-muted-foreground" />
                  <span>.xlsx 파일을 끌어 놓거나 눌러서 고르세요</span>
                  <span className="text-xs text-muted-foreground">10 MB · 데이터셋 1,000개 · 컬럼 50,000개까지</span>
                </>
              )}
              <input ref={inputRef} type="file" accept=".xlsx" className="hidden" aria-label="일괄 등록 파일"
                onChange={(e) => { pick(e.target.files?.[0]); e.target.value = "" }} />
            </div>
            <div className="space-y-1.5">
              <Label>이미 있는 데이터셋</Label>
              <RadioGroup value={mode} onValueChange={(v) => setMode(v as BulkImportMode)} className="gap-1.5">
                {MODE_OPTIONS.map((o) => (
                  <label key={o.value} className="flex items-start gap-2 text-sm">
                    <RadioGroupItem value={o.value} className="mt-0.5" />
                    <span><b>{o.label}</b> <span className="text-muted-foreground">— {o.hint}</span></span>
                  </label>
                ))}
              </RadioGroup>
              <p className="text-xs text-muted-foreground">
                태그 · 소유자는 어느 방식이든 더하기만 합니다. 수집된 데이터셋은 논리명 · 요약 · 설명과 컬럼 설명성 칸(논리명 · 설명 · 단위 · 산정기준)만 바뀝니다.
              </p>
            </div>
          </div>
        )}

        {step !== "select" && resp && <ResultTable resp={resp} done={step === "done"} />}

        {error && <p className="text-sm text-destructive">{error}</p>}

        <div className="flex justify-end gap-2">
          {step === "select" && (
            <>
              <Button variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>취소</Button>
              <Button onClick={() => run(true)} disabled={busy || !file || !catalogId}>
                {busy ? "검증 중…" : "검증"}
              </Button>
            </>
          )}
          {step === "preview" && (
            <>
              <Button variant="outline" onClick={() => { setStep("select"); setResp(null) }} disabled={busy}>뒤로</Button>
              <Button onClick={() => run(false)} disabled={busy || applicable === 0}>
                {busy ? "등록 중…" : applicable === 0 ? "등록할 데이터셋 없음" : `등록 (${applicable}개)`}
              </Button>
            </>
          )}
          {step === "done" && resp && (
            <>
              <Button variant="outline" onClick={() => downloadBlob(new Blob([resultCsv(resp)], { type: "text/csv" }), "일괄등록_결과.csv")}>
                <Download className="mr-1 h-3.5 w-3.5" /> 결과 내려받기(CSV)
              </Button>
              <Button onClick={() => onOpenChange(false)}>닫기</Button>
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
