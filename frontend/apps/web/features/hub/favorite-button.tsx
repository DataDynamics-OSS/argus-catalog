"use client"

import { useEffect, useState } from "react"
import { Heart } from "lucide-react"

import { notifyError, notifySuccess } from "@/lib/notify"

import { fetchFavoriteState, setFavorite, type FavoriteType } from "./mine-api"

/** 상세 화면의 [관심 데이터] 단추 — 누르면 마이페이지 관심 데이터에 담거나 뺀다(TODO-UI-008). */
export function FavoriteButton({ kind, targetKey, className = "" }: { kind: FavoriteType; targetKey: string | number; className?: string }) {
  const [on, setOn] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let alive = true
    fetchFavoriteState(kind, targetKey).then((v) => alive && setOn(v)).catch(() => alive && setOn(false))
    return () => { alive = false }
  }, [kind, targetKey])

  const toggle = async () => {
    if (on == null) return
    setBusy(true)
    try {
      const next = await setFavorite(kind, targetKey, !on)
      setOn(next)
      notifySuccess(next ? "관심 데이터에 담았습니다. 마이페이지에서 모아 볼 수 있습니다." : "관심 데이터에서 뺐습니다.")
    } catch (e) {
      notifyError(e, "관심 데이터를 바꾸지 못했습니다.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <button type="button" onClick={() => void toggle()} disabled={busy || on == null} aria-pressed={!!on}
      className={`inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-md border px-3.5 text-sm font-bold disabled:cursor-default ${on ? "border-[#063a74] bg-[#ecf2fe] text-[#063a74]" : "border-[#cdd1d5] bg-white text-[#1e2124] hover:bg-[#f4f5f6]"} ${className}`}>
      <Heart className={`size-4 ${on ? "fill-[#063a74]" : ""}`} aria-hidden />
      {on ? "관심 데이터" : "관심 데이터 담기"}
    </button>
  )
}
