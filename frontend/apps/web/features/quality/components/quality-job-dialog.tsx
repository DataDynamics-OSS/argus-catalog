"use client"

import { Tip } from "@/components/tip"
import { useEffect, useMemo, useState } from "react"
import Link from "next/link"
import { X } from "lucide-react"

import { Button } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@workspace/ui/components/dialog"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"
import { Switch } from "@workspace/ui/components/switch"
import { Textarea } from "@workspace/ui/components/textarea"
import { fetchDataset, fetchDatasets } from "@/features/datasets/api"
import { fetchCatalogs } from "@/features/catalogs/api"
import {
  fetchQualityDatasetRules,
  fetchQualityDefinitions,
  fetchQualityEngineStatus,
  previewQualityJobSchedule,
  saveQualityJob,
  type QualityDatasetRule,
  type QualityDefinition,
  type QualityEngineStatus,
  type QualityJob,
  type QualityJobWrite,
  type QualityScheduleType,
} from "@/features/quality/api"
import { criteriaText } from "@/features/quality/definitions"
import {
  browserTimezone,
  DEFAULT_JOB_TIMEZONE,
  engineLabel,
  fmtInZone,
  scheduleProblem,
  timezoneChoices,
  WEEKDAYS,
} from "@/features/quality/format"
import { fmtTime } from "@/features/datasources/sync-format"
import {
  definitionsOf,
  mappedDefinitionIds,
  mappingChanges,
  mappingFromRules,
  mappingSize,
  toggleMapping,
  type ColumnMapping,
} from "@/features/quality/job-mapping"
import { qualityDefinitionsHref } from "@/features/quality/links"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage, toast, notifyError } from "@/lib/notify"
import { SearchInput } from "@/components/search-input"

type Props = {
  open: boolean
  /** 고칠 작업 — null 이면 새로 등록 */
  job: QualityJob | null
  onOpenChange: (open: boolean) => void
  onSaved: () => void
}

const SCHEDULE_TYPES: { value: QualityScheduleType; label: string }[] = [
  { value: "DAILY", label: "매일" },
  { value: "WEEKLY", label: "매주" },
  { value: "MONTHLY", label: "매월" },
  { value: "HOURLY", label: "N시간마다" },
  { value: "NONE", label: "수동 실행만" },
]

/** 카탈로그 선택 상자의 "가리지 않음" */
const ANY_CATALOG = "__any__"
/** 목록에 한 번에 보여 줄 데이터셋 수(서버의 페이지 크기 상한) */
const PICK_LIMIT = 100

type DatasetHit = { id: number; name: string; datasource_name: string; catalog_name: string | null }
type Column = { name: string; type: string }
/** 고른 데이터셋의 컬럼 · 지금 할당된 규칙 · 정밀 진단 경로(Trino 또는 원천 직접) */
type Loaded = { columns: Column[]; rules: QualityDatasetRule[]; engine: QualityEngineStatus | null }

/** 예전 방식(카탈로그·스키마, 데이터셋 여러 개)으로 등록한 작업이면 true — 데이터셋 하나를 다시 골라야 한다. */
function isLegacyTarget(job: QualityJob | null): boolean {
  return job != null && !(job.targets.length === 1 && job.targets[0]!.type === "dataset")
}

/**
 * 품질 진단 작업 등록·수정 — 데이터셋 하나를 골라, 그 컬럼마다 품질 지표를 매핑하고, 주기를 정한다.
 * 매핑은 그 데이터셋의 지표 할당과 같은 것이라, 저장하면 더한 매핑은 할당되고 뺀 매핑은 할당이 해제된다.
 */
export function QualityJobDialog({ open, job, onOpenChange, onSaved }: Props) {
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")
  const [dataset, setDataset] = useState<{ id: number; label: string } | null>(null)
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [mapping, setMapping] = useState<ColumnMapping>(new Map())
  const [definitions, setDefinitions] = useState<QualityDefinition[] | null>(null)
  // 주기가 있는 작업은 주기 설정 권한(quality.schedule)이 있어야 저장된다(서버도 403) — 없으면 '수동 실행만'
  const { canUseFeature } = usePermissions()
  const canSchedule = canUseFeature("quality.schedule")
  const [scheduleType, setScheduleType] = useState<QualityScheduleType>("DAILY")
  const [time, setTime] = useState("02:00")
  const [weekday, setWeekday] = useState("0")
  const [monthDay, setMonthDay] = useState("1")
  const [intervalHours, setIntervalHours] = useState("6")
  const [enabled, setEnabled] = useState(true)
  const [includeProfile, setIncludeProfile] = useState(false)
  // 주기를 해석할 시간대(TODO-089) — 기본 Asia/Seoul
  const [timezone, setTimezone] = useState(DEFAULT_JOB_TIMEZONE)
  // 오류율 알림 임계(%) — 빈 값이면 실패만 알림
  const [alertRate, setAlertRate] = useState("")
  // 주기 미리보기 — 서버(스케줄러와 같은 계산)가 준 다음 실행 시각
  const [nextRuns, setNextRuns] = useState<string[] | null>(null)
  // 진단 범위(DEF-147) — ALL: 데이터셋의 활성 규칙 전부(지표 없이 직접 만든 규칙 포함, definition_ids 비움),
  // MAPPED: 매핑한 품질 지표만. 예전 방식에서 옮겨 온 작업은 ALL 로 열린다.
  const [scope, setScope] = useState<"ALL" | "MAPPED">("MAPPED")
  const [saving, setSaving] = useState(false)
  // 조회 실패는 "없음" 과 구분한다
  const [loadError, setLoadError] = useState<string | null>(null)
  const [definitionsError, setDefinitionsError] = useState<string | null>(null)
  const [searchError, setSearchError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  // 데이터셋 고르기 — 카탈로그를 골라 그 안의 목록에서 고르거나, 이름으로 찾는다(둘을 함께 써도 된다, TODO-089)
  const [catalogs, setCatalogs] = useState<{ id: number; name: string; count: number }[]>([])
  const [catalogId, setCatalogId] = useState(ANY_CATALOG)
  const [search, setSearch] = useState("")
  const [hits, setHits] = useState<DatasetHit[]>([])
  const [hitsTotal, setHitsTotal] = useState(0)
  const [searching, setSearching] = useState(false)

  // 열 때마다 작업 값으로 채운다
  useEffect(() => {
    if (!open) return
    const target = job && !isLegacyTarget(job) ? job.targets[0]! : null
    setName(job?.name ?? "")
    setDescription(job?.description ?? "")
    setDataset(target?.dataset_id != null ? { id: target.dataset_id, label: target.label ?? `#${target.dataset_id}` } : null)
    setScheduleType(job?.schedule_type ?? "DAILY")
    setTime(job?.schedule_time ?? "02:00")
    setWeekday(String(job?.schedule_type === "WEEKLY" ? job.schedule_day ?? 0 : 0))
    setMonthDay(String(job?.schedule_type === "MONTHLY" ? job.schedule_day ?? 1 : 1))
    setIntervalHours(String(job?.schedule_interval_hours ?? 6))
    setEnabled(job?.enabled ?? true)
    setIncludeProfile(job?.include_profile ?? false)
    setTimezone(job?.timezone ?? DEFAULT_JOB_TIMEZONE)
    setAlertRate(job?.alert_error_rate != null ? String(job.alert_error_rate) : "")
    setScope(job && job.definition_ids.length === 0 ? "ALL" : "MAPPED")
    setSearch("")
    setCatalogId(ANY_CATALOG)
    setHits([])
    setHitsTotal(0)
    fetchCatalogs()
      .then((rows) => setCatalogs(rows
        .map((r) => ({ id: r.id, name: r.name, count: r.dataset_count }))
        .sort((a, b) => a.name.localeCompare(b.name))))
      .catch(() => setCatalogs([]))
    setDefinitions(null)
    setDefinitionsError(null)
    fetchQualityDefinitions().then(setDefinitions).catch((e) => setDefinitionsError(errorMessage(e) ?? String(e)))
  }, [open, job, reload])

  // 주기 설정 권한이 없으면 새 작업은 '수동 실행만' 으로 시작한다(권한 정보가 늦게 와도 맞춘다)
  useEffect(() => {
    if (open && !job && !canSchedule) setScheduleType("NONE")
  }, [open, job, canSchedule])

  // 카탈로그를 골랐으면 그 데이터셋 목록을, 아니면 이름을 2글자 이상 적었을 때 찾은 것을 보여 준다(입력이 멈춘 뒤)
  const picking = open && dataset == null
  useEffect(() => {
    const term = search.trim()
    if (!picking || (catalogId === ANY_CATALOG && term.length < 2)) {
      setHits([])
      setHitsTotal(0)
      setSearching(false)
      return
    }
    let stale = false
    setSearching(true)
    setSearchError(null)
    const t = setTimeout(() => {
      fetchDatasets({
        search: term || undefined, catalogId: catalogId === ANY_CATALOG ? undefined : Number(catalogId),
        pageSize: PICK_LIMIT,
      }).then((page) => {
        if (stale) return
        setHits(page.items.map((d) => ({
          id: d.id, name: d.name, datasource_name: d.datasource_name, catalog_name: d.catalog_name ?? null,
        })))
        setHitsTotal(page.total)
      }).catch((e) => {
        if (stale) return
        setHits([])
        setHitsTotal(0)
        setSearchError(errorMessage(e) ?? String(e))
      }).finally(() => !stale && setSearching(false))
    }, 300)
    return () => {
      stale = true
      clearTimeout(t)
    }
  }, [picking, catalogId, search])

  // 데이터셋을 고르면 그 컬럼과 지금 할당된 지표를 읽어 매핑의 처음 상태로 삼는다
  const datasetId = dataset?.id ?? null
  useEffect(() => {
    setLoaded(null)
    setLoadError(null)
    setMapping(new Map())
    if (!open || datasetId == null) return
    let stale = false
    Promise.all([
      fetchDataset(datasetId),
      fetchQualityDatasetRules(datasetId),
      fetchQualityEngineStatus(datasetId).catch(() => null),
    ]).then(([detail, rules, engine]) => {
      if (stale) return
      const columns = [...(detail.schema_fields ?? [])]
        .sort((a, b) => (a.ordinal ?? 0) - (b.ordinal ?? 0))
        .map((f) => ({ name: f.field_path, type: f.native_type || f.field_type || "" }))
      setLoaded({ columns, rules, engine })
      setMapping(mappingFromRules(rules))
    }).catch((e) => {
      if (stale) return
      // 읽지 못한 것을 "컬럼 없음" 으로 두지 않는다 — 빈 매핑으로 저장하면 할당이 모두 해제된다
      setLoadError(errorMessage(e) ?? String(e))
    })
    return () => {
      stale = true
    }
  }, [open, datasetId, reload])

  const byId = useMemo(() => new Map((definitions ?? []).map((d) => [d.id, d])), [definitions])
  // 지표 선택 상자 — 영역 · 분류로 묶는다
  const groups = useMemo(() => {
    const out: { name: string; items: QualityDefinition[] }[] = []
    for (const d of definitions ?? []) {
      const label = `${d.area_name} · ${d.category_name}`
      const group = out.find((g) => g.name === label)
      if (group) group.items.push(d)
      else out.push({ name: label, items: [d] })
    }
    return out
  }, [definitions])

  const columnNames = useMemo(() => (loaded?.columns ?? []).map((c) => c.name), [loaded])
  const changes = useMemo(
    () => mappingChanges(loaded?.rules ?? [], mapping, columnNames), [loaded, mapping, columnNames])
  const mapped = mappingSize(mapping)
  const direct = (loaded?.rules ?? []).filter((r) => r.definition_id == null).length
  const timed = scheduleType === "DAILY" || scheduleType === "WEEKLY" || scheduleType === "MONTHLY"
  // 주기 입력은 저장 전에 검사한다 — 서버가 거절하기 전에 매핑(할당·해제)이 먼저 반영되지 않게
  const scheduleError = scheduleProblem({ type: scheduleType, time, monthDay, intervalHours })
  const scheduleDenied = !canSchedule && scheduleType !== "NONE"
  const alertRateValue = alertRate.trim() === "" ? null : Number(alertRate)
  const alertRateError = alertRateValue != null && !(Number.isFinite(alertRateValue) && alertRateValue >= 0 && alertRateValue <= 100)
    ? "오류율 알림 임계는 0 ~ 100 사이의 숫자(%)로 넣거나 비워 두세요." : null
  const zones = useMemo(() => timezoneChoices(timezone, browserTimezone()), [timezone])
  const browserZone = useMemo(() => browserTimezone(), [])

  // 주기 미리보기 — 입력이 멈춘 뒤 서버에 다음 실행 시각을 묻는다(스케줄러와 같은 계산, 시간대 포함)
  useEffect(() => {
    setNextRuns(null)
    if (!open || scheduleType === "NONE" || scheduleError) return
    let stale = false
    const t = setTimeout(() => {
      previewQualityJobSchedule({
        schedule_type: scheduleType, schedule_time: timed ? time : null,
        schedule_day: scheduleType === "WEEKLY" ? Number(weekday) : scheduleType === "MONTHLY" ? Number(monthDay) : null,
        schedule_interval_hours: scheduleType === "HOURLY" ? Number(intervalHours) : null, timezone,
      }).then((rows) => !stale && setNextRuns(rows)).catch(() => !stale && setNextRuns(null))
    }, 400)
    return () => {
      stale = true
      clearTimeout(t)
    }
  }, [open, scheduleType, scheduleError, timed, time, weekday, monthDay, intervalHours, timezone])
  // 매핑한 지표만 진단하면 매핑이 하나 이상, 전부 진단하면 규칙(매핑 또는 직접 만든 규칙)이 하나 이상 있어야 한다
  const hasTarget = scope === "MAPPED" ? mapped > 0 : mapped + direct > 0
  // 원래 전부 진단하던 작업을 '매핑한 지표만' 으로 줄이는지 — 저장 전에 알린다
  const narrowing = job != null && job.definition_ids.length === 0 && scope === "MAPPED"
  // 매핑한 지표만 진단하는 작업의 지표 목록은 저장할 때 정해진다(DEF-148) — 그 뒤 다른 화면에서 이 데이터셋에 할당한
  // 지표는 매핑에 보여도 작업은 진단하지 않는다. 작업 목록과 지금 매핑의 차이를 따로 보여 저장이 명시적인 선택이 되게 한다
  const jobDefinitionIds = useMemo(
    () => new Set(job && job.definition_ids.length > 0 ? job.definition_ids : []), [job])
  const savedMapped = job != null && job.definition_ids.length > 0 && scope === "MAPPED"
  const mappedIds = mappedDefinitionIds(mapping)
  const joining = savedMapped ? mappedIds.filter((id) => !jobDefinitionIds.has(id)) : []
  const leaving = savedMapped ? [...jobDefinitionIds].filter((id) => !mappedIds.includes(id)) : []
  const nameOf = (id: number) => byId.get(id)?.name ?? `삭제된 지표 #${id}`
  const canSave = name.trim().length > 0 && dataset != null && loaded != null && hasTarget && !scheduleError
    && !scheduleDenied && !alertRateError && !saving

  const save = async () => {
    if (!dataset || !loaded || scheduleError) return
    setSaving(true)
    try {
      // 매핑 바꾼 것(더한 것은 할당, 뺀 것은 할당 해제)을 작업 저장과 한 요청으로 보낸다 — 서버가 한 트랜잭션으로
      // 반영하므로 중간에 실패해도 매핑만 바뀌고 작업은 저장되지 않는 일이 없다(TODO-092)
      const payload: QualityJobWrite = {
        name: name.trim(),
        description: description.trim() || null,
        targets: [{ type: "dataset", dataset_id: dataset.id }],
        // 전부 진단하는 작업은 진단 기준(indicators)도 그대로 둔다 — 저장만으로 범위가 바뀌지 않게
        indicators: scope === "ALL" ? (job?.indicators ?? []) : [],
        definition_ids: scope === "ALL" ? [] : mappedDefinitionIds(mapping),
        schedule_type: scheduleType,
        schedule_time: timed ? time : null,
        schedule_day: scheduleType === "WEEKLY" ? Number(weekday) : scheduleType === "MONTHLY" ? Number(monthDay) : null,
        schedule_interval_hours: scheduleType === "HOURLY" ? Number(intervalHours) : null,
        timezone,
        enabled,
        include_profile: includeProfile,
        alert_error_rate: alertRateValue,
        mapping: changes.assign.length + changes.unassign.length > 0
          ? {
            assign: changes.assign.map((a) => ({ definition_id: a.definitionId, columns: a.columns })),
            unassign: changes.unassign.map((u) => ({ definition_id: u.definitionId, rule_ids: u.ruleIds })),
          }
          : null,
      }
      await saveQualityJob(job?.id ?? null, payload)
      toast.success(job ? "품질 진단 작업을 수정했습니다." : "품질 진단 작업을 등록했습니다.")
      onSaved()
      onOpenChange(false)
    } catch (e) {
      // 실패하면 매핑도 반영되지 않는다 — 고친 내용을 그대로 두고 다시 저장할 수 있다
      notifyError(e, "품질 진단 작업을 저장하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{job ? "품질 진단 작업 수정" : "품질 진단 작업 등록"}</DialogTitle>
          <DialogDescription>
            데이터셋 하나를 골라 컬럼마다 품질 지표를 매핑하면, 주기마다 그 컬럼들을 정밀 진단합니다(Trino 연결이 있으면 Trino, 없으면 원천 직접).
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-4 text-sm">
          <div className="grid gap-1.5">
            <Label htmlFor="job-name">이름</Label>
            <Input id="job-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)}
              placeholder="예: 주소 테이블 야간 품질 진단" />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="job-desc">설명</Label>
            <Textarea id="job-desc" value={description} rows={2} maxLength={2000}
              onChange={(e) => setDescription(e.target.value)} />
          </div>

          <div className="grid gap-2">
            <Label>진단 대상 데이터셋</Label>
            {isLegacyTarget(job) && dataset == null && (
              <p className="rounded border border-amber-500/40 bg-amber-500/5 px-3 py-2 text-xs">
                이 작업은 예전 방식(카탈로그 · 스키마 또는 데이터셋 여러 개)으로 등록됐습니다 —{" "}
                {job!.targets.map((t) => t.label ?? "").filter(Boolean).join(", ")}. 지금은 작업 하나가 데이터셋 하나를
                진단합니다. 데이터셋을 하나 골라 저장하면 이 작업이 그 데이터셋의 작업으로 바뀝니다.
              </p>
            )}
            {dataset ? (
              <div className="flex flex-wrap items-center gap-2">
                <span className="flex items-center gap-1 rounded border bg-muted/40 px-2 py-1">
                  <span className="font-medium">{dataset.label}</span>
                  <Tip label="다른 데이터셋 고르기"><button type="button" aria-label="다른 데이터셋 고르기"
                    className="text-muted-foreground hover:text-foreground" onClick={() => setDataset(null)}>
                    <X className="size-3" />
                  </button></Tip>
                </span>
                {loaded?.engine?.engine_table && (
                  <span className="font-mono text-xs">{engineLabel(loaded.engine.engine)}: {loaded.engine.engine_table}</span>
                )}
              </div>
            ) : (
              <div className="grid gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Select value={catalogId} onValueChange={setCatalogId}>
                    <SelectTrigger className="h-8 w-56" aria-label="카탈로그"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value={ANY_CATALOG}>모든 카탈로그</SelectItem>
                      {catalogs.map((c) => (
                        <SelectItem key={c.id} value={String(c.id)}>{c.name} ({c.count.toLocaleString()})</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <SearchInput size="sm" className="min-w-48 flex-1" value={search} onValueChange={setSearch}
                    placeholder={catalogId === ANY_CATALOG ? "데이터셋 이름 검색(2글자 이상)…" : "이 카탈로그에서 이름 검색…"} />
                </div>
                {catalogId === ANY_CATALOG && search.trim().length < 2 ? (
                  <p className="text-xs">
                    카탈로그를 고르면 그 안의 데이터셋 목록이 나옵니다. 이름을 2글자 이상 적어 바로 찾을 수도 있습니다.
                  </p>
                ) : searchError ? (
                  <p className="text-xs text-destructive">데이터셋을 찾지 못했습니다: {searchError}</p>
                ) : hits.length === 0 ? (
                  <p className="text-xs text-muted-foreground">{searching ? "찾는 중…" : "조건에 맞는 데이터셋이 없습니다."}</p>
                ) : (
                  <>
                    <ul className="max-h-48 overflow-auto rounded border">
                      {hits.map((d) => (
                        <li key={d.id} className="border-b last:border-b-0">
                          <button type="button"
                            className="flex w-full items-center justify-between gap-3 px-3 py-1.5 text-left hover:bg-muted"
                            onClick={() => setDataset({ id: d.id, label: d.name })}>
                            <span className="break-all">{d.name}</span>
                            <span className="shrink-0 text-xs">{d.catalog_name ?? d.datasource_name}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                    {hitsTotal > hits.length && (
                      <p className="text-xs">
                        {hitsTotal.toLocaleString()}개 가운데 앞의 {hits.length}개만 보입니다 — 이름을 적어 좁히세요.
                      </p>
                    )}
                  </>
                )}
                <p className="text-xs">
                  작업 하나가 데이터셋 하나를 진단합니다. 여러 테이블을 진단하려면 테이블마다 작업을 만드세요.
                </p>
              </div>
            )}
            {loaded?.engine && !loaded.engine.available && (
              <p className="rounded border border-destructive/40 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                이 데이터셋은 지금 정밀 진단할 수 없습니다 — {loaded.engine.reason ?? "Trino 연결이나 원천 접속 설정을 확인하세요."}
              </p>
            )}
          </div>

          {dataset && (
            <div className="grid gap-2">
              <Label>컬럼별 품질 지표 ({mapped})</Label>
              {loadError || definitionsError ? (
                <p className="flex flex-wrap items-center gap-2 text-sm text-destructive">
                  {loadError ? "데이터셋의 컬럼과 할당을" : "품질 지표를"} 불러오지 못했습니다: {loadError ?? definitionsError}
                  <Button variant="outline" size="sm" onClick={() => setReload((n) => n + 1)}>다시 시도</Button>
                </p>
              ) : loaded == null || definitions == null ? (
                <div className="h-24 animate-pulse rounded border bg-muted/40" />
              ) : loaded.columns.length === 0 ? (
                <p className="text-sm text-muted-foreground">이 데이터셋에 컬럼 정보가 없습니다. 메타데이터 수집을 먼저 실행하세요.</p>
              ) : definitions.length === 0 ? (
                <p className="text-sm">
                  등록한 품질 지표가 없습니다.{" "}
                  <Link href={qualityDefinitionsHref()} className="underline" onClick={() => onOpenChange(false)}>품질 지표 탭</Link>
                  에서 지표를 먼저 만드세요.
                </p>
              ) : (
                <div className="max-h-80 overflow-y-auto rounded border">
                  <table className="w-full text-sm">
                    <thead className="sticky top-0 z-10 bg-muted text-left text-muted-foreground">
                      <tr>
                        <th className="w-48 px-3 py-2 font-medium">컬럼</th>
                        <th className="w-36 px-3 py-2 font-medium">타입</th>
                        <th className="px-3 py-2 font-medium">품질 지표</th>
                      </tr>
                    </thead>
                    <tbody>
                      {loaded.columns.map((c) => {
                        const chosen = definitionsOf(mapping, c.name)
                        return (
                          <tr key={c.name} className="border-t align-top">
                            <td className="break-all px-3 py-2 font-mono">{c.name}</td>
                            <td className="break-all px-3 py-2 font-mono">{c.type}</td>
                            <td className="px-3 py-2">
                              <div className="flex flex-wrap items-center gap-1.5">
                                {chosen.map((id) => {
                                  const d = byId.get(id)
                                  // 이 작업이 아직 진단하지 않는 지표 — 저장하면 작업에 포함된다(DEF-148)
                                  const pending = savedMapped && !jobDefinitionIds.has(id)
                                  return (
                                    <span key={id}
                                      className={`flex items-center gap-1 rounded border px-1.5 py-0.5 ${pending
                                        ? "border-dashed border-amber-500/60 bg-warning/10" : "bg-muted/40"}`}
                                      title={[d ? criteriaText(d) : null,
                                        pending ? "이 작업에 아직 포함되지 않은 지표 — 저장하면 이 작업에 포함됩니다" : null]
                                        .filter(Boolean).join("\n") || undefined}>
                                      {d?.name ?? `삭제된 지표 #${id}`}
                                      {pending && <span className="text-[11px] text-amber-700 dark:text-amber-400">미포함</span>}
                                      <Tip label={`${c.name} 에서 ${d?.name ?? id} 빼기`}><button type="button" aria-label={`${c.name} 에서 ${d?.name ?? id} 빼기`}
                                        className="text-muted-foreground hover:text-foreground"
                                        onClick={() => setMapping((m) => toggleMapping(m, c.name, id, false))}>
                                        <X className="size-3" />
                                      </button></Tip>
                                    </span>
                                  )
                                })}
                                {/* 고르면 바로 더해지고 선택 상자는 다시 비워진다 */}
                                <Select value="" onValueChange={(v) => setMapping((m) => toggleMapping(m, c.name, Number(v), true))}>
                                  <SelectTrigger className="h-8 w-44 text-sm" aria-label={`${c.name} 에 품질 지표 더하기`}>
                                    <SelectValue placeholder={chosen.length ? "지표 더하기" : "선택 안 함"} />
                                  </SelectTrigger>
                                  <SelectContent>
                                    {groups.map((g) => (
                                      <SelectGroup key={g.name}>
                                        <SelectLabel>{g.name}</SelectLabel>
                                        {g.items.map((d) => (
                                          <SelectItem key={d.id} value={String(d.id)} disabled={chosen.includes(d.id)}
                                            title={criteriaText(d)}>
                                            {d.name}
                                          </SelectItem>
                                        ))}
                                      </SelectGroup>
                                    ))}
                                  </SelectContent>
                                </Select>
                              </div>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
              <p className="text-sm">
                매핑은 이 데이터셋의 지표 할당과 같습니다 — 품질 지표 탭이나 데이터셋 품질 탭에서 할당한 것이 여기에 보이고,
                여기서 바꾸면 그쪽에도 반영됩니다.
                {!hasTarget && loaded != null && (scope === "MAPPED"
                  ? " 컬럼에 품질 지표를 하나 이상 매핑해야 저장할 수 있습니다."
                  : " 이 데이터셋에 진단할 규칙이 없습니다 — 컬럼에 품질 지표를 매핑하세요.")}
                {changes.added > 0 && ` 저장하면 ${changes.added}개를 새로 할당합니다.`}
                {changes.removed > 0 && (
                  <span className="text-destructive">
                    {" "}뺀 {changes.removed}개는 저장할 때 할당이 해제되고, 그 규칙의 지난 진단 결과도 함께 지워집니다.
                  </span>
                )}
                {joining.length > 0 && (
                  <span className="text-amber-700 dark:text-amber-400">
                    {" "}이 데이터셋에 할당돼 있지만 이 작업에는 없는 지표 {joining.length}개(
                    {joining.map(nameOf).join(", ")}, &quot;미포함&quot; 표시)는 지금 작업이 진단하지 않습니다 — 저장하면 이 작업에
                    포함됩니다. 넣지 않으려면 빼고 저장하세요(할당도 해제됩니다).
                  </span>
                )}
                {leaving.length > 0 && (
                  <span className="text-amber-700 dark:text-amber-400">
                    {" "}이 작업이 진단하던 지표 {leaving.length}개({leaving.map(nameOf).join(", ")})는 지금 매핑에 없어 저장하면
                    작업에서 빠집니다.
                  </span>
                )}
                {direct > 0 && (scope === "ALL"
                  ? ` 지표 없이 직접 만든 규칙 ${direct}개도 이 작업이 함께 진단합니다.`
                  : ` 지표 없이 직접 만든 규칙 ${direct}개는 이 작업이 진단하지 않습니다(데이터셋 품질 탭의 정밀 진단으로 진단).`)}
              </p>
            </div>
          )}

          {dataset && (
            <div className="grid gap-2">
              <Label>진단 범위</Label>
              <Select value={scope} onValueChange={(v) => v && setScope(v as "ALL" | "MAPPED")}>
                <SelectTrigger className="h-8 w-80" aria-label="진단 범위"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="ALL">데이터셋의 활성 규칙 전부(직접 만든 규칙 포함)</SelectItem>
                  <SelectItem value="MAPPED">매핑한 품질 지표만</SelectItem>
                </SelectContent>
              </Select>
              <p className="text-sm">
                {scope === "ALL"
                  ? "주기마다 이 데이터셋의 활성 규칙을 모두 진단합니다 — 나중에 더한 규칙과 지표 없이 직접 만든 규칙도 포함합니다."
                  : "주기마다 위에서 매핑한 품질 지표의 규칙만 진단합니다."}
                {narrowing && (
                  <span className="text-destructive">
                    {" "}지금은 활성 규칙을 모두 진단하는 작업입니다. 저장하면 매핑한 지표 {mappedDefinitionIds(mapping).length}개의 규칙만 진단하도록 범위가 줄어듭니다
                    {direct > 0 && `(직접 만든 규칙 ${direct}개 제외)`}.
                  </span>
                )}
              </p>
            </div>
          )}

          <div className="grid gap-2">
            <Label>주기</Label>
            <div className="flex flex-wrap items-center gap-2">
              <Select value={scheduleType} onValueChange={(v) => setScheduleType(v as QualityScheduleType)}>
                <SelectTrigger className="h-8 w-32" aria-label="주기"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {SCHEDULE_TYPES.filter((s) => canSchedule || s.value === "NONE" || s.value === scheduleType)
                    .map((s) => <SelectItem key={s.value} value={s.value}>{s.label}</SelectItem>)}
                </SelectContent>
              </Select>
              {scheduleType === "WEEKLY" && (
                <Select value={weekday} onValueChange={setWeekday}>
                  <SelectTrigger className="h-8 w-24" aria-label="요일"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {WEEKDAYS.map((d, i) => <SelectItem key={d} value={String(i)}>{d}요일</SelectItem>)}
                  </SelectContent>
                </Select>
              )}
              {scheduleType === "MONTHLY" && (
                <span className="flex items-center gap-1 text-xs">
                  <Input className="h-8 w-16" type="number" min={1} max={31} value={monthDay}
                    onChange={(e) => setMonthDay(e.target.value)} aria-label="날짜" /> 일
                </span>
              )}
              {timed && (
                <Input className="h-8 w-28" type="time" value={time} onChange={(e) => setTime(e.target.value)}
                  aria-label="실행 시각" />
              )}
              {scheduleType === "HOURLY" && (
                <span className="flex items-center gap-1 text-xs">
                  <Input className="h-8 w-16" type="number" min={1} max={168} value={intervalHours}
                    onChange={(e) => setIntervalHours(e.target.value)} aria-label="간격(시간)" /> 시간마다
                </span>
              )}
              {scheduleType !== "NONE" && scheduleType !== "HOURLY" && (
                <Select value={timezone} onValueChange={setTimezone}>
                  <SelectTrigger className="h-8 w-48" aria-label="시간대"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {zones.map((z) => (
                      <SelectItem key={z} value={z}>{z}{z === browserZone ? " (이 브라우저)" : ""}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
              <span className="ml-auto flex items-center gap-2 text-xs">
                <Switch id="job-enabled" checked={enabled} onCheckedChange={setEnabled} />
                <label htmlFor="job-enabled">주기 실행 사용</label>
              </span>
            </div>
            {scheduleError && <p className="text-xs text-destructive" role="alert">{scheduleError}</p>}
            {scheduleDenied && (
              <p className="text-xs text-destructive" role="alert">
                주기 설정 권한이 없어 주기가 있는 작업은 저장할 수 없습니다. &quot;수동 실행만&quot; 으로 바꿔 저장하세요.
              </p>
            )}
            <p className="text-xs">
              {scheduleType === "NONE"
                ? "\"지금 실행\" 으로만 돌립니다."
                : scheduleType === "HOURLY"
                  ? "저장한 때부터 간격마다 실행합니다. 이전 실행이 끝나지 않았으면 그 차례는 건너뜁니다."
                  : `시각은 ${timezone} 기준입니다(서머타임이 있는 시간대는 그 규칙을 따릅니다). 이전 실행이 끝나지 않았으면 그 차례는 건너뜁니다.`}
              {scheduleType === "MONTHLY" && " 그 달에 없는 날짜는 말일에 실행합니다."}
            </p>
            {scheduleType !== "NONE" && nextRuns && nextRuns.length > 0 && (
              <p className="text-xs" aria-live="polite">
                다음 실행(저장하면 이 시각부터, 이 브라우저 시각):{" "}
                {nextRuns.map((iso) => {
                  const inJob = timezone !== browserZone ? fmtInZone(iso, timezone) : null
                  return inJob ? `${fmtTime(iso)} (${timezone} ${inJob})` : fmtTime(iso)
                }).join(" · ")}
                {!enabled && " — 주기 실행을 끄면 돌지 않습니다."}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Label htmlFor="job-alert-rate" className="text-xs">오류율 알림 임계</Label>
              <Input id="job-alert-rate" className="h-8 w-24" type="number" min={0} max={100} step="0.01"
                value={alertRate} placeholder="없음" onChange={(e) => setAlertRate(e.target.value)} /> %
              <span>
                작업 실행의 오류율이 이 값을 넘거나 실행이 실패하면, 알림 규칙 &quot;품질 진단 작업 실패 · 오류율 초과&quot; 로
                알립니다(알림 메뉴에서 규칙을 만들어야 받습니다). 비우면 실패만 알립니다.
              </span>
            </div>
            {alertRateError && <p className="text-xs text-destructive" role="alert">{alertRateError}</p>}
            <div className="flex items-center gap-2 text-xs">
              <Switch id="job-include-profile" checked={includeProfile} onCheckedChange={setIncludeProfile} />
              <label htmlFor="job-include-profile">진단과 함께 프로파일도 수집</label>
            </div>
            <p className="text-xs">
              회차마다 데이터셋의 컬럼 통계(행 수 · NULL · 고유값 · 최솟값 · 최댓값)를 새로 뜹니다. 규칙이 없는 데이터셋도
              프로파일은 수집하며, 프로파일 실패는 회차를 &quot;일부 실패&quot; 로 표시합니다.
            </p>
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={saving}>닫기</Button>
          <Button onClick={() => void save()} disabled={!canSave}>{saving ? "저장 중…" : "저장"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
