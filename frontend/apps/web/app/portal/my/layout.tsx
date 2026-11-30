"use client"

import Link from "next/link"
import { usePathname, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"
import { ExternalLink, UserRound } from "lucide-react"

import { getAccessInboxCount } from "@/features/access/api"
import { HUB_MY, HUB_MY_DATA, HUB_MY_GRANTS, HUB_MY_REQUESTS } from "@/features/access/labels"
import { useAuth } from "@/features/auth"
import { getMyInboxCount } from "@/features/change-mgmt/api"
import { fetchReports } from "@/features/comments/api"
import { fetchOwnedCount } from "@/features/hub/mine-api"
import { fetchRequestInboxCount } from "@/features/hub/support-api"

const MY_MENU = [
  { href: HUB_MY, label: "마이페이지 홈", exact: true },
  { href: `${HUB_MY}/favorites`, label: "관심 데이터" },
  { href: HUB_MY_REQUESTS, label: "이용 신청 현황" },
  { href: HUB_MY_GRANTS, label: "보유 이용 권한" },
  { href: `${HUB_MY}/tickets`, label: "내 요청 · 신고" },
  { href: `${HUB_MY}/notifications`, label: "알림" },
  { href: `${HUB_MY}/profile`, label: "회원 정보" },
]

type Counts = { access: number; tickets: number; changes: number }

/** 내 데이터 관리 메뉴 — ?tab= 으로 나뉜다(알림 링크 ?tab=requests · fulfillment 는 그대로). */
const DATA_MENU: { tab: string; label: string; badge?: keyof Counts }[] = [
  { tab: "home", label: "내 데이터 홈" },
  { tab: "requests", label: "받은 이용 신청", badge: "access" },
  { tab: "tickets", label: "받은 오류 신고 · 요청", badge: "tickets" },
  { tab: "changes", label: "변경 요청 결재", badge: "changes" },
  { tab: "owned", label: "내가 소유한 데이터" },
  { tab: "fulfillment", label: "이행 · 회수 확인" },
  { tab: "holders", label: "권한 보유자" },
]

const ITEM = "flex items-center justify-between px-5 py-2.5 text-[15px]"
const ON = "bg-[#063a74] font-bold text-white"
const OFF = "text-[#1e2124] hover:bg-[#f4f5f6]"

function Badge({ n, on }: { n: number; on: boolean }) {
  if (n <= 0) return null
  return <span className={`rounded-full px-2 text-xs font-bold ${on ? "bg-white text-[#063a74]" : "bg-[#8f1d1d] text-white"}`}>{n}</span>
}

/**
 * 마이페이지 틀(목업 13 · 14) — 왼쪽 메뉴(휴대폰에서는 위로 쌓임) + 본문.
 * "내 데이터 관리"는 소유 데이터가 있거나 처리할 일이 있거나 관리자일 때만 보인다.
 */
export default function HubMyLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto flex max-w-[1440px] flex-wrap gap-8 px-6 pt-8">
      <aside className="flex-[1_1_220px] md:max-w-[240px]">
        <Suspense><SideMenu /></Suspense>
      </aside>
      <div className="min-w-0 flex-[999_1_560px]">{children}</div>
    </div>
  )
}

function SideMenu() {
  const pathname = usePathname() ?? ""
  const tab = useSearchParams().get("tab") ?? "home"
  const { user } = useAuth()
  const [counts, setCounts] = useState<Counts>({ access: 0, tickets: 0, changes: 0 })
  const [owned, setOwned] = useState(0)

  useEffect(() => {
    let alive = true
    fetchOwnedCount().then((n) => alive && setOwned(n)).catch(() => undefined)
    return () => { alive = false }
  }, [])

  useEffect(() => {
    let alive = true
    // 받은 이용 신청 · (담당한 제공 요청 + 내 데이터셋의 처리할 신고) · 변경 요청 결재
    Promise.all([
      getAccessInboxCount(),
      fetchRequestInboxCount(),
      fetchReports({ state: "open", mine: "owned", pageSize: 1 }).then((p) => p.total).catch(() => 0),
      getMyInboxCount(),
    ]).then(([a, t, r, c]) => alive && setCounts({ access: a, tickets: t + r, changes: c }))
    return () => { alive = false }
  }, [pathname, tab])

  const name = user ? `${user.last_name ?? ""}${user.first_name ?? ""}`.trim() || user.username : ""
  const pending = counts.access + counts.tickets + counts.changes
  const showData = owned > 0 || pending > 0 || !!user?.is_admin
  const consoleUser = !!(user?.is_admin || user?.is_superuser)
  const inData = pathname === HUB_MY_DATA

  return (
    <div className="overflow-hidden rounded-xl border border-[#cdd1d5]">
      <div className="flex items-center gap-2 bg-[#ecf2fe] px-5 py-4">
        <UserRound className="size-5 text-[#063a74]" aria-hidden />
        <span className="flex flex-col">
          <b className="text-[15px]">{name} 님</b>
          {user?.department && <span className="text-[13px] text-[#464c53]">{user.department}</span>}
        </span>
      </div>
      <nav aria-label="마이페이지" className="flex flex-col py-2">
        <span className="px-5 pb-1 pt-2 text-[13px] font-bold text-[#464c53]">마이페이지</span>
        {MY_MENU.map((m) => {
          const on = m.exact ? pathname === m.href : pathname === m.href || pathname.startsWith(`${m.href}/`)
          return (
            <Link key={m.href} href={m.href} aria-current={on ? "page" : undefined} className={`${ITEM} ${on ? ON : OFF}`}>
              {m.label}
            </Link>
          )
        })}
        {showData && (
          <>
            <span className="mt-2 border-t border-[#e6e8ea] px-5 pb-1 pt-3 text-[13px] font-bold text-[#464c53]">내 데이터 관리</span>
            {DATA_MENU.map((m) => {
              const on = inData && tab === m.tab
              return (
                <Link key={m.tab} href={m.tab === "home" ? HUB_MY_DATA : `${HUB_MY_DATA}?tab=${m.tab}`} aria-current={on ? "page" : undefined}
                  className={`${ITEM} ${on ? ON : OFF}`}>
                  {m.label}
                  {m.badge && <Badge n={counts[m.badge]} on={on} />}
                </Link>
              )
            })}
            {consoleUser && (
              <Link href="/console" className={`${ITEM} ${OFF} text-[#063a74]`}>
                데이터 등록 · 관리 콘솔 <ExternalLink className="size-3.5" aria-hidden />
              </Link>
            )}
          </>
        )}
      </nav>
    </div>
  )
}
