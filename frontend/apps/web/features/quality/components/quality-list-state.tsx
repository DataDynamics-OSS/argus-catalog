import { useState, type KeyboardEvent, type ReactNode } from "react"

import { Button } from "@workspace/ui/components/button"

/** 표가 비었을 때의 한 줄 — 불러오는 중 · 실패(다시 시도) · 없음을 구분한다. */
export function EmptyRow({ colSpan, loading, error, onRetry, children }: {
  colSpan: number; loading: boolean; error: string | null; onRetry?: () => void; children: ReactNode
}) {
  return (
    <tr>
      <td colSpan={colSpan} className="px-3 py-8 text-center">
        {error ? (
          <span className="flex flex-col items-center gap-2">
            <span className="text-destructive">불러오지 못했습니다: {error}</span>
            {onRetry && <Button variant="outline" size="sm" onClick={onRetry}>다시 시도</Button>}
          </span>
        ) : loading ? "불러오는 중…" : children}
      </td>
    </tr>
  )
}

/** 목록은 있는데 최근 새로고침이 실패했을 때 — 보이는 내용이 예전 것임을 알린다. */
export function StaleNote({ error, show }: { error: string | null; show: boolean }) {
  if (!error || !show) return null
  return (
    <p className="text-xs text-destructive" role="status">
      새로고침하지 못했습니다 — 마지막으로 읽은 내용입니다. ({error})
    </p>
  )
}

/**
 * 줄을 눌러 여는 표의 줄에 붙일 속성 — 마우스 클릭과 함께 키보드(Tab 으로 와서 Enter · Space)로도 연다(TODO-094).
 * 줄 안의 링크 · 단추에서 누른 키는 그 요소의 것이라 건드리지 않는다.
 */
export function rowOpenProps(open: () => void, label: string) {
  return {
    tabIndex: 0,
    "aria-label": label,
    onClick: open,
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      if (e.target !== e.currentTarget) return
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault()
        open()
      }
    },
  }
}

/** 긴 글(실패 사유 등)을 잘라 보이고 "전체 보기" 로 펼친다 — 잘린 내용을 마우스 툴팁으로만 볼 수 있던 것(TODO-094). */
export function FullText({ text, max = 40, className = "" }: { text: string; max?: number; className?: string }) {
  const [open, setOpen] = useState(false)
  if (text.length <= max) return <span className={className}>{text}</span>
  return (
    <span className={className}>
      <span className={open ? "whitespace-pre-wrap break-all" : ""}>{open ? text : `${text.slice(0, max)}…`}</span>
      <button type="button" className="ml-1 underline underline-offset-2" aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation()
          setOpen((v) => !v)
        }}>
        {open ? "접기" : "전체 보기"}
      </button>
    </span>
  )
}

/** 목록이 "더 보기" 로 불러올 수 있는 끝(``max`` 줄)에 닿았을 때 — 그 뒤는 조건으로 좁히라고 알린다(TODO-094). */
export function MaxRowsNote({ shown, max }: { shown: number; max: number }) {
  if (shown < max) return null
  return (
    <p className="self-center text-xs" role="status">
      최근 {max}줄까지 보여 줍니다 — 더 오래된 것은 위의 조건(상태 · 기간 등)으로 좁혀 보세요.
    </p>
  )
}
