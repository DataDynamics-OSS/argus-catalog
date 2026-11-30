import Link from "next/link"
import { ChevronRight, House } from "lucide-react"

/** 마이페이지 본문 머리 — 이동 경로와 제목(틀은 app/portal/my/layout.tsx). */
export function MyTitle({ trail, title, children }: { trail: string[]; title: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="mb-6">
      <nav aria-label="현재 위치" className="flex flex-wrap items-center gap-1.5 text-[13px] text-[#464c53]">
        <Link href="/portal" aria-label="홈" className="flex items-center"><House className="size-3.5" aria-hidden /></Link>
        {["마이페이지", ...trail].map((t, i, all) => (
          <span key={`${i}-${t}`} className="flex items-center gap-1.5">
            <ChevronRight className="size-3" aria-hidden />
            <span className={i === all.length - 1 ? "font-bold text-[#1e2124]" : undefined}>{t}</span>
          </span>
        ))}
      </nav>
      <div className="mt-4 flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-[30px] font-extrabold tracking-tight">{title}</h1>
        {children}
      </div>
    </div>
  )
}
