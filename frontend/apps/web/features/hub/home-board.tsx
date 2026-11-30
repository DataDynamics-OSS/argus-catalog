"use client"

/**
 * 포털 홈의 "공지사항 · 활용 사례" 줄(TODO-UI-004) — 최근 공지 5건(고정 공지 먼저)과 최근 활용 사례 3건.
 */

import Link from "next/link"
import { useEffect, useState } from "react"
import { Plus } from "lucide-react"

import { fetchNotices, fetchUseCases, type NoticeItem, type UseCaseItem } from "./board-api"
import { isNewNotice, NOTICE_BADGE, NOTICE_LABEL, USE_CASE_LABEL, USE_CASE_TONE } from "./board-format"
import { CaseTypeIcon } from "./board-ui"
import { ymd } from "./format"
import { HUB_NOTICES_PATH, HUB_USE_CASES_PATH } from "./menu"

export function HomeBoard() {
  const [notices, setNotices] = useState<NoticeItem[] | null>(null)
  const [cases, setCases] = useState<UseCaseItem[] | null>(null)

  useEffect(() => {
    let alive = true
    fetchNotices({ page: 1, page_size: 5 })
      .then((p) => alive && setNotices([...p.pinned, ...p.items].slice(0, 5)))
      .catch(() => alive && setNotices([]))
    fetchUseCases({ page: 1, page_size: 3 })
      .then((p) => alive && setCases(p.items))
      .catch(() => alive && setCases([]))
    return () => { alive = false }
  }, [])

  // 한 칸 격자도 grid-cols-1(minmax(0, 1fr))로 둔다 — 기본 auto 칸은 줄인 제목(truncate)의 원래 폭만큼 넓어져
  // 휴대폰 폭에서 가로로 넘친다(DEF-UI-006).
  return (
    <section className="mx-auto grid max-w-[1440px] grid-cols-1 gap-8 px-6 pt-14 lg:grid-cols-2">
      <div className="min-w-0">
        <Head title="공지사항" href={HUB_NOTICES_PATH} />
        <ol className="divide-y divide-[#eef0f2] rounded-xl border border-[#cdd1d5] px-6 py-2">
          {notices === null ? <Muted>불러오는 중…</Muted> : notices.length === 0 ? <Muted>등록된 공지가 없습니다.</Muted> : notices.map((n) => (
            <li key={n.id}>
              <Link href={`${HUB_NOTICES_PATH}/${n.id}`} className="group flex items-center gap-3 py-3">
                <span className={`shrink-0 rounded px-2 py-0.5 text-xs font-bold ${NOTICE_BADGE[n.category] ?? NOTICE_BADGE.INFO}`}>{NOTICE_LABEL[n.category] ?? n.category}</span>
                <span className={`min-w-0 truncate group-hover:underline ${n.pinned ? "font-bold" : ""}`}>{n.title}</span>
                {isNewNotice(n) && <span className="shrink-0 rounded bg-[#fff1e6] px-1.5 py-0.5 text-[11px] font-bold text-[#c2410c]">새 글</span>}
                <span className="ml-auto shrink-0 text-[13px] text-[#464c53]">{ymd(n.published_at ?? n.created_at)}</span>
              </Link>
            </li>
          ))}
        </ol>
      </div>
      <div className="min-w-0">
        <Head title="활용 사례" href={HUB_USE_CASES_PATH} />
        <ul className="divide-y divide-[#eef0f2] rounded-xl border border-[#cdd1d5] px-6 py-2">
          {cases === null ? <Muted>불러오는 중…</Muted> : cases.length === 0 ? (
            <Muted>아직 활용 사례가 없습니다. <Link href={`${HUB_USE_CASES_PATH}/new`} className="text-[#063a74] underline">첫 사례 올리기</Link></Muted>
          ) : cases.map((c) => {
            const tone = USE_CASE_TONE[c.case_type] ?? USE_CASE_TONE.ETC!
            return (
              <li key={c.id}>
                <Link href={`${HUB_USE_CASES_PATH}/${c.id}`} className="group flex items-center gap-4 py-3">
                  <span className={`flex size-11 shrink-0 items-center justify-center rounded-lg ${tone.head}`}>
                    <CaseTypeIcon type={c.case_type} className={`size-6 ${tone.text}`} />
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate font-bold group-hover:underline">{c.title}</span>
                    <span className="block truncate text-[13px] text-[#464c53]">{USE_CASE_LABEL[c.case_type] ?? c.case_type} · {c.team || c.author_name || c.author}{c.summary ? ` — ${c.summary}` : ""}</span>
                  </span>
                </Link>
              </li>
            )
          })}
        </ul>
      </div>
    </section>
  )
}

function Head({ title, href }: { title: string; href: string }) {
  return (
    <div className="mb-4 flex items-baseline justify-between">
      <h2 className="text-[28px] font-extrabold">{title}</h2>
      <Link href={href} className="flex items-center gap-1 text-[15px] text-[#464c53]">더보기 <Plus className="size-3.5" aria-hidden /></Link>
    </div>
  )
}

function Muted({ children }: { children: React.ReactNode }) {
  return <li className="py-6 text-center text-sm text-[#464c53]">{children}</li>
}
