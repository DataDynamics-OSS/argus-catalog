"use client"

import { useEffect } from "react"

/**
 * 포털에 있는 동안 <html> 에 hub-scope 를 붙이고 어두운 테마를 잠시 끈다(app/portal/hub-theme.css, TODO-UI-009).
 * 관리 콘솔로 나가면 원래대로 돌린다.
 */
export function HubTheme() {
  useEffect(() => {
    const root = document.documentElement
    const wasDark = root.classList.contains("dark")
    root.classList.add("hub-scope")
    root.classList.remove("dark")
    // 테마 제공자가 다시 dark 를 붙이면 바로 뗀다(포털은 밝은 화면만)
    const watch = new MutationObserver(() => { if (root.classList.contains("dark")) root.classList.remove("dark") })
    watch.observe(root, { attributes: true, attributeFilter: ["class"] })
    return () => {
      watch.disconnect()
      root.classList.remove("hub-scope")
      if (wasDark) root.classList.add("dark")
    }
  }, [])
  return null
}
