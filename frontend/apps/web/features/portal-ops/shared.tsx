"use client"

/**
 * 관리 콘솔 › 포털 운영(TODO-UI-024) — 정보공유 관리 화면 세 개가 함께 쓰는 부품.
 *
 * 1단계는 목록 · 상태 바꾸기, 2단계는 콘솔 안 쓰기 · 고치기(포털 작성 화면의 입력 부분을 그대로 씀) · 여러 건 처리 · FAQ 순서.
 */

import Link from "next/link"
import { useCallback, useEffect, useState, type ReactNode } from "react"
import { ExternalLink, RefreshCw, Search } from "lucide-react"

import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { Input } from "@workspace/ui/components/input"
import { cn } from "@workspace/ui/lib/utils"

import { Tip } from "@/components/tip"

export function formatDate(v: string | null | undefined): string {
  if (!v) return "-"
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return v
  const p = (n: number) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

/** 포털 화면을 새 탭으로 — 콘솔 목록은 그대로 두고 쓰기 · 고치기 · 보기를 한다. */
export function PortalLink({ href, children, className, button }: {
  href: string
  children: ReactNode
  className?: string
  button?: boolean
}) {
  if (button) {
    return (
      <Button asChild size="sm" variant="outline" className={className}>
        <Link href={href} target="_blank" rel="noopener noreferrer">
          {children}
          <ExternalLink className="ml-1 h-3.5 w-3.5" aria-hidden />
        </Link>
      </Button>
    )
  }
  return (
    <Link href={href} target="_blank" rel="noopener noreferrer" className={cn("hover:underline", className)}>
      {children}
    </Link>
  )
}

export type StatCard<V extends string> = { value: V; label: string; count: number | null; note?: string; warn?: boolean }

/** 상태별 건수 카드 — 누르면 그 상태로 좁힌다(오류 신고 처리 화면과 같은 모양). */
export function StatCards<V extends string>({ cards, value, onChange }: {
  cards: StatCard<V>[]
  value: V
  onChange: (v: V) => void
}) {
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      {cards.map((c) => (
        <button key={c.value} type="button" onClick={() => onChange(c.value)} aria-pressed={value === c.value}
          className={cn("rounded-lg border p-3 text-left transition-colors hover:bg-muted/50",
            value === c.value && "border-primary ring-1 ring-primary")}>
          <div className="text-sm">{c.label}</div>
          <div className={cn("text-2xl font-semibold tabular-nums", c.warn && (c.count ?? 0) > 0 && "text-amber-600")}>
            {c.count ?? "-"}
          </div>
          {c.note && <div className="text-xs">{c.note}</div>}
        </button>
      ))}
    </div>
  )
}

/** 검색칸 — 엔터 또는 단추로 찾는다. */
export function SearchBox({ value, onChange, onSearch, placeholder }: {
  value: string
  onChange: (v: string) => void
  onSearch: () => void
  placeholder: string
}) {
  return (
    <form className="flex items-center gap-1.5" onSubmit={(e) => { e.preventDefault(); onSearch() }}>
      <Input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} className="h-8 w-60"
        aria-label={placeholder} />
      <Button type="submit" size="sm" variant="outline" className="h-8">
        <Search className="mr-1 h-3.5 w-3.5" aria-hidden />찾기
      </Button>
    </form>
  )
}

export function ReloadButton({ onClick, loading }: { onClick: () => void; loading: boolean }) {
  return (
    <Tip label="다시 불러오기 — 포털 탭에서 쓰거나 고친 글을 반영합니다">
      <Button size="icon" variant="outline" className="h-8 w-8" aria-label="다시 불러오기" onClick={onClick} disabled={loading}>
        <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
      </Button>
    </Tip>
  )
}

/** 표의 빈 · 로딩 · 오류 줄. */
export function TableNote({ colSpan, children, tone }: { colSpan: number; children: ReactNode; tone?: "error" }) {
  return (
    <tr>
      <td colSpan={colSpan} className={cn("py-10 text-center text-sm", tone === "error" ? "text-destructive" : "text-muted-foreground")}>
        {children}
      </td>
    </tr>
  )
}

/** 표에서 고른 줄 — 쪽 · 필터가 바뀌면 비운다(보이지 않는 줄을 모르고 처리하지 않게). */
export function useSelection(resetKey: unknown) {
  const [picked, setPicked] = useState<Set<number>>(new Set())
  useEffect(() => { setPicked(new Set()) }, [resetKey])
  const toggle = useCallback((id: number) => setPicked((s) => {
    const n = new Set(s)
    if (n.has(id)) n.delete(id)
    else n.add(id)
    return n
  }), [])
  const setAll = useCallback((ids: number[], on: boolean) => setPicked(on ? new Set(ids) : new Set()), [])
  const clear = useCallback(() => setPicked(new Set()), [])
  return { picked, toggle, setAll, clear }
}

/** 머리 줄의 "모두 고르기" — 일부만 골랐으면 중간 상태. */
export function SelectAllBox({ ids, picked, setAll }: { ids: number[]; picked: Set<number>; setAll: (ids: number[], on: boolean) => void }) {
  const n = ids.filter((i) => picked.has(i)).length
  const state = n === 0 ? false : n === ids.length ? true : "indeterminate"
  return (
    <Checkbox aria-label="이 쪽 모두 고르기" checked={state} disabled={ids.length === 0}
      onCheckedChange={(v) => setAll(ids, v === true)} />
  )
}

export type BulkAction<A extends string> = { action: A; label: string; destructive?: boolean }

/** 고른 줄이 있을 때 표 위에 뜨는 여러 건 처리 줄. */
export function BulkBar<A extends string>({ count, actions, busy, onRun, onClear }: {
  count: number
  actions: BulkAction<A>[]
  busy: boolean
  onRun: (a: BulkAction<A>) => void
  onClear: () => void
}) {
  if (count === 0) return null
  return (
    <div role="toolbar" aria-label="고른 글 한꺼번에 처리"
      className="flex flex-wrap items-center gap-2 rounded-lg border border-primary/40 bg-primary/5 px-3 py-2 text-sm">
      <span className="font-medium">{count}건 고름</span>
      <span className="mx-1 h-4 w-px bg-border" aria-hidden />
      {actions.map((a) => (
        <Button key={a.action} size="sm" variant={a.destructive ? "destructive" : "outline"} className="h-7" disabled={busy}
          onClick={() => onRun(a)}>
          {a.label}
        </Button>
      ))}
      <Button size="sm" variant="ghost" className="ml-auto h-7" onClick={onClear} disabled={busy}>고르기 풀기</Button>
    </div>
  )
}

/** 여러 건 처리 결과 알림 문구. */
export function bulkMessage(label: string, done: number, missing: number[], notified = 0): string {
  let msg = `${done}건을 ${label} 처리했습니다.`
  if (missing.length) msg += ` 이미 없는 ${missing.length}건은 건너뛰었습니다.`
  if (notified) msg += ` 중요 공지 ${notified}건은 모든 사용자에게 알림을 보냈습니다.`
  return msg
}

/** from 자리의 질문을 to 자리로 옮긴 새 목록(순서 값은 1부터 다시). */
export function moveItem<T extends { sort_order: number }>(list: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list
  const next = [...list]
  const [it] = next.splice(from, 1)
  next.splice(to, 0, it!)
  return next.map((x, i) => ({ ...x, sort_order: i + 1 }))
}
