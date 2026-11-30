"use client"

import { useEffect, useRef } from "react"
import { usePathname } from "next/navigation"

import { isTourActive, runTour } from "./run-tour"
import { hasSeenTour, markTourSeen, peekPendingTour, takePendingTour } from "./seen"
import { tourById, tourMatchesPath, WELCOME_TOUR_ID } from "./tours"
import { useTourAccess } from "./use-tour-access"

/**
 * 투어 자동 시작 (TODO-UI-001) — 대시보드 레이아웃에 한 번 둔다.
 * - Tour 아이콘에서 다른 화면의 투어를 고르면 그 화면으로 이동한 뒤 시작한다.
 * - 처음 로그인한 사용자(이 브라우저에서 처음 둘러보기를 아직 안 본 사용자)에게 처음 둘러보기를 띄운다.
 *   마지막 단계가 Tour 아이콘을 알려 준다. 끝내거나 닫으면 다시 띄우지 않는다.
 */
export function TourLauncher() {
  const pathname = usePathname() ?? ""
  const { access, ready, username } = useTourAccess()
  const welcomeTried = useRef(false)

  useEffect(() => {
    if (!ready || !username) return
    let cancelled = false
    const seen = (id: string) => () => markTourSeen(username, id)

    const pendingId = peekPendingTour()
    const pending = pendingId ? tourById(pendingId) : undefined
    if (pending && tourMatchesPath(pending, pathname)) {
      takePendingTour()
      void runTour(pending, access, { onFinish: seen(pending.id) })
      return
    }

    if (welcomeTried.current || hasSeenTour(username, WELCOME_TOUR_ID)) return
    welcomeTried.current = true
    const welcome = tourById(WELCOME_TOUR_ID)!
    // 화면이 자리 잡은 뒤에 — 바로 다른 화면으로 옮겨 가면(로그인 직후 이동 등) 그 화면에서 띄운다
    let fired = false
    const timer = window.setTimeout(() => {
      fired = true
      if (cancelled || isTourActive() || !tourMatchesPath(welcome, window.location.pathname)) {
        welcomeTried.current = false
        return
      }
      void runTour(welcome, access, { onFinish: seen(WELCOME_TOUR_ID) })
    }, 800)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
      // 띄우기 전에 화면 · 권한이 바뀌었으면 다음 effect 에서 다시 시도한다
      if (!fired) welcomeTried.current = false
    }
  }, [ready, username, pathname, access])

  return null
}
