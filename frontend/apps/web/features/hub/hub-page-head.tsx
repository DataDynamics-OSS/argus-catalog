import Link from "next/link"
import { ChevronRight, House } from "lucide-react"

/**
 * 데이터 허브 하위 화면의 공통 머리 — 이동 경로, 제목, 본문 폭(공공데이터포털 하위 화면과 같은 구성).
 * trail 은 홈 다음 단계부터의 이름(마지막이 현재 화면).
 */
export function HubPageHead({ trail, title, children }: { trail: string[]; title: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-[1440px] px-6">
      <nav aria-label="현재 위치" className="flex flex-wrap items-center gap-1.5 pt-4 text-[13px] text-[#464c53]">
        <Link href="/portal" aria-label="홈" className="flex items-center"><House className="size-3.5" aria-hidden /></Link>
        {trail.map((t, i) => (
          <span key={`${i}-${t}`} className="flex items-center gap-1.5">
            <ChevronRight className="size-3" aria-hidden />
            <span className={i === trail.length - 1 ? "font-bold text-[#1e2124]" : undefined}>{t}</span>
          </span>
        ))}
      </nav>
      <h1 className="my-5 text-[32px] font-extrabold tracking-tight">{title}</h1>
      {children}
    </div>
  )
}
