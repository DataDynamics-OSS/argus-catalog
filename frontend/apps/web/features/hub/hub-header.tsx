"use client"

import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import { useEffect, useMemo, useState } from "react"
import { ChevronDown, LayoutDashboard, Menu, ShieldCheck, UserRound } from "lucide-react"

import { Tip } from "@/components/tip"
import { useAuth } from "@/features/auth"
import { useBranding } from "@/features/branding/use-branding"
import { usePermissions } from "@/features/permissions/use-permissions"
import { DEFAULT_BRANDING, fetchBrandingConfig } from "@/features/settings/api"
import { CONSOLE_PATH } from "@/lib/portal-entry"
import { activeHubMenu, visibleHubMenus } from "./menu"

function displayName(first: string | null | undefined, last: string | null | undefined, username: string): string {
  const f = first ?? ""
  const l = last ?? ""
  if (!f && !l) return username
  return /[A-Za-z]/.test(f + l) ? `${f} ${l}`.trim() : `${l}${f}`.trim()
}

/** 사용자 포털 헤더 — 안내 띠, 브랜드, 사용자 메뉴, 가로 메뉴(마우스를 올리면 하위 메뉴가 펼쳐진다). */
export function HubHeader() {
  const pathname = usePathname() ?? ""
  const router = useRouter()
  const { user, logout } = useAuth()
  const { isMenuAllowed } = usePermissions()
  const brand = useBranding(fetchBrandingConfig)
  const menus = useMemo(() => visibleHubMenus(isMenuAllowed), [isMenuAllowed])
  const active = activeHubMenu(pathname)
  const [open, setOpen] = useState(false)
  // 다른 화면으로 가면 펼친 메뉴를 닫는다
  useEffect(() => setOpen(false), [pathname])

  async function handleLogout() {
    await logout()
    router.replace("/login")
  }

  return (
    <header className="relative bg-white text-[#1e2124]" onMouseLeave={() => setOpen(false)}>
      {/* 안내 띠 — 설정 > 브랜드 · 화면 표시에서 끄거나 문구를 바꾼다(TODO-UI-023). 예전 캐시에 값이 없으면 보인다 */}
      {brand.portal_notice_enabled !== false && (
        <div className="bg-[#f4f5f6] text-[13px] text-[#464c53]">
          <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2 px-6 py-1.5">
            <span className="flex items-center gap-1.5">
              <ShieldCheck className="size-3.5 shrink-0 text-[#063a74]" aria-hidden />
              {brand.portal_notice?.trim() || DEFAULT_BRANDING.portal_notice}
            </span>
          </div>
        </div>
      )}

      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-4 px-6 pb-2.5 pt-3.5">
        {/* 포털 이름을 크게, 제품명은 옆에 작게(TODO-UI-012) — 둘 다 설정 > 브랜드 · 화면 표시 */}
        <Link href="/portal" className="flex items-baseline gap-2.5 text-[#1e2124] no-underline">
          <span className="font-display text-[28px] font-extrabold leading-none tracking-tight">
            {brand.portal_title || DEFAULT_BRANDING.portal_title}
          </span>
          <span className="text-[13px] font-bold leading-none text-[#6d7882]">
            {brand.title || DEFAULT_BRANDING.title}
          </span>
        </Link>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-sm font-bold">
          <Link href={CONSOLE_PATH} className="flex items-center gap-1 text-[#063a74]">
            <LayoutDashboard className="size-4" aria-hidden />
            관리 콘솔
          </Link>
          {user && (
            <span className="flex items-center gap-1.5">
              <UserRound className="size-4" aria-hidden />
              {displayName(user.first_name, user.last_name, user.username)} 님
            </span>
          )}
          <Link href="/portal/my" className="font-bold">마이페이지</Link>
          <button type="button" onClick={handleLogout} className="cursor-pointer font-bold">로그아웃</button>
        </div>
      </div>

      <div className="border-y border-[#cdd1d5]">
        <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-4 px-6">
          {/* 휴대폰 폭에서는 가로 메뉴를 숨기고 ☰ 전체메뉴만 둔다 — 줄바꿈되면 머리가 세 줄이 된다(DEF-UI-006) */}
          <nav aria-label="주 메뉴" className="hidden flex-wrap gap-x-14 md:flex">
            {menus.map((m) => {
              const on = m.key === active
              const cls = `flex min-h-11 items-center gap-1.5 py-4 text-[17px] font-bold ${on ? "text-[#063a74] shadow-[inset_0_-3px_0_#063a74]" : "text-[#1e2124]"} hover:text-[#063a74]`
              return m.href ? (
                <Link key={m.key} href={m.href} className={cls} onMouseEnter={() => setOpen(true)} onFocus={() => setOpen(true)}>
                  {m.label}
                  <ChevronDown className="size-3.5" aria-hidden />
                </Link>
              ) : (
                <button key={m.key} type="button" className={`${cls} cursor-pointer`} onMouseEnter={() => setOpen(true)} onClick={() => setOpen((v) => !v)}>
                  {m.label}
                  <ChevronDown className="size-3.5" aria-hidden />
                </button>
              )
            })}
          </nav>
          <Tip label={open ? "전체메뉴 닫기" : "전체메뉴 열기"}>
            <button
              type="button"
              aria-label={open ? "전체메뉴 닫기" : "전체메뉴 열기"}
              aria-expanded={open}
              onClick={() => setOpen((v) => !v)}
              className="ml-auto flex size-11 cursor-pointer items-center justify-center"
            >
              <Menu className="size-6" aria-hidden />
            </button>
          </Tip>
        </div>
      </div>

      {open && (
        <div className="absolute inset-x-0 top-full z-30 border-b border-[#cdd1d5] bg-white shadow-[0_12px_24px_rgba(0,0,0,0.08)]">
          <div className="mx-auto grid max-w-[1440px] grid-cols-2 gap-6 px-6 py-6 md:grid-cols-5">
            {menus.map((m) => (
              <div key={m.key} className="flex flex-col gap-2.5 rounded-lg p-4 hover:bg-[#ecf2fe]">
                <span className="text-base font-extrabold text-[#063a74]">{m.label}</span>
                {m.items.map((i) =>
                  i.href ? (
                    <Link key={i.label} href={i.href} className="text-[15px] text-[#33363d] hover:text-[#063a74] hover:underline">
                      {i.label}
                    </Link>
                  ) : (
                    <span key={i.label} className="text-[15px] text-[#5f6b75]">
                      {i.label} <span className="text-xs">(준비 중)</span>
                    </span>
                  ),
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </header>
  )
}
