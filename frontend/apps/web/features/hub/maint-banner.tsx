"use client"

/**
 * 점검 안내 띠(TODO-UI-004) — 지금 점검 기간인 점검 공지가 있으면 포털 머리 아래에 보인다. 닫으면 그 공지는 이 탭에서 다시 보이지 않는다.
 */

import Link from "next/link"
import { useEffect, useState } from "react"
import { TriangleAlert, X } from "lucide-react"

import { Tip } from "@/components/tip"

import { fetchNoticeBanner, type NoticeItem } from "./board-api"
import { maintRange } from "./board-format"
import { HUB_NOTICES_PATH } from "./menu"

const KEY = "argus.hub.maint-dismissed"

function dismissed(): Set<number> {
  try {
    return new Set(JSON.parse(sessionStorage.getItem(KEY) || "[]") as number[])
  } catch {
    return new Set()
  }
}

export function MaintBanner() {
  const [items, setItems] = useState<NoticeItem[]>([])

  useEffect(() => {
    let alive = true
    fetchNoticeBanner()
      .then((list) => {
        if (!alive) return
        const hide = dismissed()
        setItems(list.filter((n) => !hide.has(n.id)))
      })
      .catch(() => undefined)
    return () => { alive = false }
  }, [])

  if (items.length === 0) return null
  const close = (id: number) => {
    const hide = dismissed()
    hide.add(id)
    try { sessionStorage.setItem(KEY, JSON.stringify([...hide])) } catch { /* 저장 못 해도 이번 화면에서만 닫는다 */ }
    setItems((l) => l.filter((n) => n.id !== id))
  }

  return (
    <div role="status" className="border-b border-[#f5d7a8] bg-[#fff3e0]">
      {items.map((n) => (
        <div key={n.id} className="mx-auto flex max-w-[1440px] items-center gap-3 px-6 py-2.5 text-[15px] text-[#8a4b00]">
          <TriangleAlert className="size-4 shrink-0" aria-hidden />
          <span className="min-w-0 flex-1">
            <b>점검 중</b> {maintRange(n.maint_start, n.maint_end)} ·{" "}
            <Link href={`${HUB_NOTICES_PATH}/${n.id}`} className="underline">{n.title}</Link>
          </span>
          <Tip label="이 안내 닫기">
            <button type="button" aria-label="점검 안내 닫기" onClick={() => close(n.id)} className="cursor-pointer rounded p-1 hover:bg-[#fde7c4]">
              <X className="size-4" aria-hidden />
            </button>
          </Tip>
        </div>
      ))}
    </div>
  )
}
