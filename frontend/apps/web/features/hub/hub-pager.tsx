import { ChevronLeft, ChevronRight } from "lucide-react"

import { pageWindow } from "./format"

/** 사용자 포털 목록의 페이지 번호 — 현재 쪽을 가운데 두고 최대 5개. */
export function HubPager({ page, totalPages, onPage }: { page: number; totalPages: number; onPage: (p: number) => void }) {
  return (
    <nav aria-label="페이지" className="flex items-center justify-center gap-1 text-sm">
      <button type="button" disabled={page <= 1} onClick={() => onPage(page - 1)} className="flex cursor-pointer items-center gap-0.5 px-2 py-1 text-[#464c53] disabled:cursor-default disabled:opacity-40">
        <ChevronLeft className="size-4" aria-hidden /> 이전
      </button>
      {pageWindow(page, totalPages).map((p) => (
        <button
          key={p}
          type="button"
          aria-current={p === page ? "page" : undefined}
          onClick={() => onPage(p)}
          className={`size-8 cursor-pointer rounded ${p === page ? "bg-[#063a74] font-bold text-white" : "text-[#1e2124] hover:bg-[#f4f5f6]"}`}
        >
          {p}
        </button>
      ))}
      <button type="button" disabled={page >= totalPages} onClick={() => onPage(page + 1)} className="flex cursor-pointer items-center gap-0.5 px-2 py-1 text-[#464c53] disabled:cursor-default disabled:opacity-40">
        다음 <ChevronRight className="size-4" aria-hidden />
      </button>
    </nav>
  )
}
