"use client"

/**
 * 이용자 평가 (TODO-096 남은 일 5, 가이드라인 §3 "이용자 평가·피드백" 권고) — 별점 1~5 · 사용 사례.
 *
 * - 머리글 배지 `DatasetRatingBadge`: 평균 · 건수(평가가 없으면 숨김), 누르면 댓글 탭(맨 위가 평가)으로.
 * - 탭 구획 `DatasetRatingsSection`: 요약(평균 · 점수별 막대) · 내 평가(남기기 · 고치기 · 지우기) · 목록.
 * - 남기기는 로그인한 사람 계정이 데이터셋마다 하나, 기능 권한은 댓글과 같은 comments.write. 삭제는 쓴 사람 · 관리자(서버와 같은 기준).
 */

import { useCallback, useEffect, useState } from "react"
import { Loader2, Star, StarHalf, Trash2 } from "lucide-react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Textarea } from "@workspace/ui/components/textarea"
import { cn } from "@workspace/ui/lib/utils"

import { useAuth } from "@/features/auth"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage, notifyError, toast } from "@/lib/notify"
import { Tip } from "@/components/tip"

import {
  deleteDatasetRating,
  fetchDatasetRatings,
  saveMyDatasetRating,
  type DatasetRatingList,
} from "../api"
import { formatRatingAverage, histogramPercents, starFills } from "../ratings"

const USAGE_CASE_MAX = 1000

/** 읽기 전용 별 다섯 개(0.5 단위) */
export function Stars({ value, className }: { value: number; className?: string }) {
  return (
    <span className={cn("inline-flex items-center text-amber-500", className)} aria-label={`별점 ${value.toFixed(1)}점`}>
      {starFills(value).map((f, i) =>
        f === "half" ? (
          <span key={i} className="relative inline-block h-4 w-4">
            <Star className="absolute h-4 w-4 text-muted-foreground/40" />
            <StarHalf className="absolute h-4 w-4 fill-current" />
          </span>
        ) : (
          <Star key={i} className={cn("h-4 w-4", f === "full" ? "fill-current" : "text-muted-foreground/40")} />
        ),
      )}
    </span>
  )
}

/** 머리글 배지 — 평균 · 건수. 평가가 없거나 불러오지 못하면 그리지 않는다. */
export function DatasetRatingBadge({
  datasetId, refreshKey, onClick,
}: { datasetId: number; refreshKey?: number; onClick?: () => void }) {
  const [data, setData] = useState<{ average: number | null; count: number } | null>(null)
  useEffect(() => {
    let alive = true
    fetchDatasetRatings(datasetId, 1, 1)
      .then((r) => { if (alive) setData({ average: r.average, count: r.count }) })
      .catch(() => { if (alive) setData(null) })
    return () => { alive = false }
  }, [datasetId, refreshKey])
  const label = data ? formatRatingAverage(data.average, data.count) : null
  if (!label) return null
  return (
    <Tip label={`이용자 평가 평균 ${label} — 눌러서 평가 보기`}>
      <Badge variant="outline" className="cursor-pointer gap-1" onClick={onClick} data-testid="rating-badge">
        <Star className="h-3.5 w-3.5 fill-amber-500 text-amber-500" />
        {label}
      </Badge>
    </Tip>
  )
}

/** 별 고르기(1~5) */
function StarPicker({ value, onChange, disabled }: { value: number; onChange: (v: number) => void; disabled?: boolean }) {
  const [hover, setHover] = useState(0)
  const shown = hover || value
  return (
    <div className="inline-flex items-center" onMouseLeave={() => setHover(0)} role="radiogroup" aria-label="별점">
      {[1, 2, 3, 4, 5].map((v) => (
        <Tip key={v} label={`${v}점`}>
        <button
          type="button"
          role="radio"
          aria-checked={value === v}
          aria-label={`${v}점`}
          disabled={disabled}
          className="p-0.5 text-amber-500 disabled:opacity-50"
          onMouseEnter={() => setHover(v)}
          onClick={() => onChange(v)}
        >
          <Star className={cn("h-6 w-6", v <= shown ? "fill-current" : "text-muted-foreground/40")} />
        </button>
        </Tip>
      ))}
    </div>
  )
}

function fmtDate(v: string | null): string {
  return v ? v.slice(0, 10) : ""
}

export function DatasetRatingsSection({ datasetId, onChanged }: { datasetId: number; onChanged?: () => void }) {
  const { user } = useAuth()
  const { canUseFeature } = usePermissions()
  const canWrite = !!user && canUseFeature("comments.write")
  const [data, setData] = useState<DatasetRatingList | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [rating, setRating] = useState(0)
  const [usage, setUsage] = useState("")
  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    try {
      setLoadError(null)
      const r = await fetchDatasetRatings(datasetId)
      setData(r)
      setRating(r.mine?.rating ?? 0)
      setUsage(r.mine?.usage_case ?? "")
    } catch (e) {
      setLoadError(errorMessage(e) ?? "이용자 평가를 불러오지 못했습니다.")
    }
  }, [datasetId])

  useEffect(() => { void load() }, [load])

  const save = async () => {
    if (rating < 1) {
      toast.info("별점을 골라 주세요.")
      return
    }
    setSaving(true)
    try {
      await saveMyDatasetRating(datasetId, { rating, usage_case: usage.trim() || null })
      toast.success("평가를 저장했습니다.")
      setEditing(false)
      await load()
      onChanged?.()
    } catch (e) {
      notifyError(e, "평가를 저장하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  const remove = async (id: number) => {
    try {
      await deleteDatasetRating(datasetId, id)
      toast.success("평가를 지웠습니다.")
      await load()
      onChanged?.()
    } catch (e) {
      notifyError(e, "평가를 지우지 못했습니다.")
    }
  }

  if (loadError) return <p className="text-sm text-destructive">{loadError}</p>
  if (!data) return <Loader2 className="h-4 w-4 animate-spin" />

  const mine = data.mine
  const showForm = canWrite && (editing || !mine)
  const others = data.items.filter((r) => r.id !== mine?.id)

  return (
    <section className="space-y-4" data-testid="dataset-ratings">
      <div className="flex flex-wrap items-start gap-6">
        <div className="flex flex-col items-start gap-1">
          <span data-slot="detail-section-title" className="text-sm font-medium">이용자 평가</span>
          {data.count > 0 && data.average != null ? (
            <div className="flex items-center gap-2">
              <span className="text-2xl font-semibold">{data.average.toFixed(1)}</span>
              <Stars value={data.average} />
              <span className="text-sm text-muted-foreground">{data.count}명</span>
            </div>
          ) : (
            <span className="text-sm text-muted-foreground">아직 평가가 없습니다.</span>
          )}
        </div>
        {data.count > 0 && (
          <div className="min-w-48 space-y-0.5 text-xs">
            {histogramPercents(data.histogram, data.count).map((h) => (
              <div key={h.score} className="flex items-center gap-2">
                <span className="w-6 text-right">{h.score}점</span>
                <div className="h-2 w-32 overflow-hidden rounded bg-muted">
                  <div className="h-full bg-amber-500" style={{ width: `${h.pct}%` }} />
                </div>
                <span className="w-6 text-muted-foreground">{h.n}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {showForm && (
        <div className="space-y-2 rounded-md border p-3">
          <div className="flex items-center gap-3">
            <span className="text-sm">{mine ? "내 평가 고치기" : "이 데이터를 써 봤다면 평가를 남겨 주세요"}</span>
            <StarPicker value={rating} onChange={setRating} disabled={saving} />
          </div>
          <Textarea
            className="min-h-[60px] text-sm"
            rows={2}
            maxLength={USAGE_CASE_MAX}
            value={usage}
            onChange={(e) => setUsage(e.target.value)}
            placeholder="사용 사례(선택) — 어디에 어떻게 썼는지. 예: 교통 수요 예측 모델 학습, 월간 보고서 지표"
            aria-label="사용 사례"
          />
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={save} disabled={saving || rating < 1}>
              {saving && <Loader2 className="mr-1 h-3 w-3 animate-spin" />}
              {mine ? "고치기" : "평가 남기기"}
            </Button>
            {mine && (
              <Button size="sm" variant="ghost" onClick={() => { setEditing(false); setRating(mine.rating); setUsage(mine.usage_case ?? "") }}>
                취소
              </Button>
            )}
            <span className="text-xs text-muted-foreground">데이터셋마다 한 번 — 다시 남기면 고쳐집니다.</span>
          </div>
        </div>
      )}

      <ul className="divide-y rounded-md border">
        {mine && !showForm && (
          <RatingRow
            key={mine.id} r={mine} mineLabel canDelete
            onEdit={canWrite ? () => setEditing(true) : undefined}
            onDelete={() => remove(mine.id)}
          />
        )}
        {others.map((r) => (
          <RatingRow key={r.id} r={r} canDelete={!!user?.is_admin} onDelete={() => remove(r.id)} />
        ))}
        {!mine && others.length === 0 && (
          <li className="px-3 py-2 text-sm text-muted-foreground">남긴 평가가 없습니다.</li>
        )}
      </ul>
      {data.count > data.items.length && (
        <p className="text-xs text-muted-foreground">최근 {data.items.length}건만 보입니다(전체 {data.count}건).</p>
      )}
    </section>
  )
}

function RatingRow({
  r, mineLabel = false, canDelete, onEdit, onDelete,
}: {
  r: DatasetRatingList["items"][number]
  mineLabel?: boolean
  canDelete: boolean
  onEdit?: () => void
  onDelete: () => void
}) {
  return (
    <li className="flex items-start justify-between gap-3 px-3 py-2">
      <div className="min-w-0 space-y-0.5">
        <div className="flex items-center gap-2 text-sm">
          <Stars value={r.rating} />
          <span className="font-medium">{r.author_name || r.username}</span>
          {mineLabel && <Badge variant="secondary">내 평가</Badge>}
          <span className="text-xs text-muted-foreground">{fmtDate(r.updated_at)}</span>
        </div>
        {r.usage_case && <p className="whitespace-pre-wrap text-sm">{r.usage_case}</p>}
      </div>
      <div className="flex shrink-0 items-center gap-1">
        {onEdit && <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={onEdit}>고치기</Button>}
        {canDelete && (
          <Tip label="평가 지우기">
            <Button size="sm" variant="ghost" className="h-7 w-7 p-0" aria-label="평가 지우기" onClick={onDelete}>
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </Tip>
        )}
      </div>
    </li>
  )
}
