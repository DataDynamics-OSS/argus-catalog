"use client"

// driver.js 로 투어를 실행한다. 단계는 시작할 때 권한 · 화면에 보이는지로 거른다(진행 표시 n/m 이 맞도록).

import { driver, type Driver } from "driver.js"
import "driver.js/dist/driver.css"
import "./tour.css"

import { visibleSteps, type TourAccess, type TourDef } from "./tours"

let active: Driver | null = null

/** 요소가 화면에 보이는가 — 없거나 display:none(접힌 사이드바의 메뉴 검색 등)이면 아니다. */
export function isShown(selector: string): boolean {
  const el = document.querySelector(selector)
  if (!el) return false
  if (el.getClientRects().length === 0) return false
  return window.getComputedStyle(el).visibility !== "hidden"
}

function waitFor(selector: string | undefined, timeoutMs: number): Promise<void> {
  if (!selector) return Promise.resolve()
  return new Promise((resolve) => {
    const started = Date.now()
    const tick = () => {
      if (isShown(selector) || Date.now() - started >= timeoutMs) resolve()
      else window.setTimeout(tick, 150)
    }
    tick()
  })
}

export function isTourActive(): boolean {
  return !!active?.isActive()
}

/**
 * 투어를 시작한다. 데이터를 불러오는 화면은 anchor 가 나타날 때까지(최대 timeoutMs) 기다린다.
 * 보여 줄 단계가 없으면 시작하지 않고 false. 끝나거나 닫히면 onFinish.
 */
export async function runTour(
  tour: TourDef,
  access: TourAccess,
  { onFinish, timeoutMs = 6000 }: { onFinish?: () => void; timeoutMs?: number } = {},
): Promise<boolean> {
  await waitFor(tour.anchor, timeoutMs)
  const steps = visibleSteps(tour, access, isShown)
  if (steps.length === 0) return false

  active?.destroy()
  const d = driver({
    popoverClass: "argus-tour",
    showProgress: steps.length > 1,
    progressText: "{{current}} / {{total}}",
    nextBtnText: "다음",
    prevBtnText: "이전",
    doneBtnText: "마침",
    closeBtnLabel: "투어 닫기",
    overlayOpacity: 0.45,
    stagePadding: 6,
    stageRadius: 8,
    smoothScroll: true,
    allowClose: true,
    steps: steps.map((s, i) => ({
      element: s.element,
      popover: {
        title: s.title,
        description: s.description,
        side: s.side,
        align: s.align,
        // 첫 단계에는 [이전]이 할 일이 없다
        showButtons: i === 0 ? ["next", "close"] : ["next", "previous", "close"],
      },
    })),
    onDestroyed: () => {
      if (active === d) active = null
      onFinish?.()
    },
  })
  active = d
  d.drive()
  return true
}
