"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"
import { Pencil, Star } from "lucide-react"

import { Tip } from "@/components/tip"
import { fetchNotices, type NoticeItem, type NoticePage } from "@/features/hub/board-api"
import { isNewNotice, maintRange, NOTICE_BADGE, NOTICE_CATEGORIES, NOTICE_LABEL } from "@/features/hub/board-format"
import { EmptyBox, ErrorBox, IntroBox, LoadingBox, PRIMARY_BTN, SearchRow, useBoardAbilities } from "@/features/hub/board-ui"
import { ymd } from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HubPager } from "@/features/hub/hub-pager"
import { HUB_NOTICES_PATH } from "@/features/hub/menu"
import { errorMessage } from "@/lib/notify"

const TRAIL = ["정보공유", "공지사항"]
const PAGE_SIZES = [10, 20, 50]

/** 공지사항 목록(목업 09) — 구분 탭, 검색, 고정 공지, 새 글 표시, 조회수. */
export default function HubNoticesPage() {
  return (
    <Suspense fallback={<HubPageHead trail={TRAIL} title="공지사항"><LoadingBox /></HubPageHead>}>
      <NoticesView />
    </Suspense>
  )
}

function NoticesView() {
  const router = useRouter()
  const sp = useSearchParams()
  const category = sp.get("cat") || ""
  const q = sp.get("q") || ""
  const page = Math.max(1, Number(sp.get("page")) || 1)
  const size = PAGE_SIZES.includes(Number(sp.get("size"))) ? Number(sp.get("size")) : 10
  const drafts = sp.get("drafts") === "1"
  const ab = useBoardAbilities()
  const [data, setData] = useState<NoticePage | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    setError(null)
    fetchNotices({ category: category || null, q, page, page_size: size, include_drafts: drafts })
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(errorMessage(e) ?? "공지사항을 불러오지 못했습니다."))
    return () => { alive = false }
  }, [category, q, page, size, drafts])

  const go = (patch: Record<string, string | number | null>) => {
    const next = new URLSearchParams(sp.toString())
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === "" || (v === 1 && k === "page")) next.delete(k)
      else next.set(k, String(v))
    }
    const s = next.toString()
    router.push(s ? `${HUB_NOTICES_PATH}?${s}` : HUB_NOTICES_PATH)
  }

  const total = data ? Object.values(data.counts).reduce((a, b) => a + b, 0) : 0
  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1

  return (
    <HubPageHead trail={TRAIL} title="공지사항">
      <div className="mx-auto max-w-[1060px]">
        <IntroBox>포털 운영 소식, API 변경 · 지원 종료 안내, 시스템 점검 일정을 알려 드립니다. 중요한 공지는 알림으로도 보냅니다.</IntroBox>

        <div role="tablist" aria-label="구분" className="mb-6 flex flex-wrap gap-x-6 gap-y-2 border-b border-[#cdd1d5]">
          {[{ key: "", label: "전체", help: "모든 공지" }, ...NOTICE_CATEGORIES].map((c) => {
            const on = category === c.key
            const n = c.key ? data?.counts[c.key] ?? 0 : total
            return (
              <Tip key={c.key || "all"} label={c.help}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={on}
                  onClick={() => go({ cat: c.key || null, page: null })}
                  className={`-mb-px cursor-pointer border-b-[3px] px-1 pb-2.5 text-[17px] ${on ? "border-[#063a74] font-bold text-[#1e2124]" : "border-transparent text-[#464c53]"}`}
                >
                  {c.label}{data && <span className="ml-1 text-sm font-normal text-[#464c53]">{n.toLocaleString()}</span>}
                </button>
              </Tip>
            )
          })}
        </div>

        <div className="mb-8 rounded-xl bg-[#f4f5f6] px-6 py-5">
          <SearchRow initial={q} placeholder="제목 · 내용 검색…" onSearch={(v) => go({ q: v || null, page: null })} />
        </div>

        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <p className="text-[17px] font-bold">
            {q ? "검색 결과" : "전체"} <span className="text-[#063a74]">{(data?.total ?? 0).toLocaleString()}</span>건
            {data && data.pinned.length > 0 && <span className="ml-2 text-sm font-normal text-[#464c53]">(고정 공지 {data.pinned.length}건 별도)</span>}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            {ab.notices_write && (
              <label className="flex cursor-pointer items-center gap-1.5 text-sm text-[#464c53]">
                <input type="checkbox" checked={drafts} onChange={(e) => go({ drafts: e.target.checked ? "1" : null, page: null })} className="size-4 accent-[#063a74]" />
                초안 함께 보기
              </label>
            )}
            <label className="flex items-center gap-2 text-sm text-[#464c53]">
              목록 표시 개수
              <select value={size} onChange={(e) => go({ size: Number(e.target.value) === 10 ? null : e.target.value, page: null })} className="h-9 rounded-md border border-[#cdd1d5] bg-white px-2 text-[#1e2124]">
                {PAGE_SIZES.map((s) => <option key={s} value={s}>{s}개</option>)}
              </select>
            </label>
            {ab.notices_write && (
              <Link href={`${HUB_NOTICES_PATH}/new`} className={PRIMARY_BTN}><Pencil className="size-4" aria-hidden /> 글쓰기</Link>
            )}
          </div>
        </div>

        {error ? <ErrorBox message={error} /> : !data ? <LoadingBox /> : data.pinned.length + data.items.length === 0 ? (
          <EmptyBox>{q || category ? "조건에 맞는 공지가 없습니다." : "등록된 공지가 없습니다."}</EmptyBox>
        ) : (
          <>
            <table className="w-full border-t-2 border-[#1e2124] text-[15px]">
              <caption className="sr-only">공지사항 목록 — 번호, 구분, 제목, 작성 부서, 등록일, 조회수</caption>
              <thead>
                <tr className="border-b border-[#cdd1d5] text-center font-bold">
                  <th scope="col" className="w-20 py-3 max-md:hidden">No.</th>
                  <th scope="col" className="w-20 py-3">구분</th>
                  <th scope="col" className="py-3">제목</th>
                  <th scope="col" className="w-40 py-3 max-md:hidden">작성 부서</th>
                  <th scope="col" className="w-28 py-3 max-sm:hidden">등록일</th>
                  <th scope="col" className="w-20 py-3 max-sm:hidden">조회</th>
                </tr>
              </thead>
              <tbody>
                {data.pinned.map((n) => <Row key={`p${n.id}`} n={n} no={<span className="font-bold text-[#063a74]">공지</span>} pinned />)}
                {data.items.map((n, i) => <Row key={n.id} n={n} no={data.total - (data.page - 1) * data.page_size - i} />)}
              </tbody>
            </table>
            {totalPages > 1 && <div className="mt-8"><HubPager page={data.page} totalPages={totalPages} onPage={(p) => go({ page: p })} /></div>}
          </>
        )}
      </div>
    </HubPageHead>
  )
}

function Row({ n, no, pinned }: { n: NoticeItem; no: React.ReactNode; pinned?: boolean }) {
  const fresh = isNewNotice(n)
  return (
    <tr className={`border-b border-[#e6e8ea] ${pinned ? "bg-[#ecf2fe]" : ""}`}>
      <td className="py-4 text-center text-[#464c53] max-md:hidden">{no}</td>
      <td className="py-4 text-center">
        <span className={`inline-block rounded px-2 py-0.5 text-[13px] font-bold ${NOTICE_BADGE[n.category] ?? NOTICE_BADGE.INFO}`}>{NOTICE_LABEL[n.category] ?? n.category}</span>
      </td>
      <td className="py-4 pl-2">
        <Link href={`${HUB_NOTICES_PATH}/${n.id}`} className={`hover:underline ${pinned ? "font-bold" : ""}`}>{n.title}</Link>
        {n.status === "DRAFT" && <span className="ml-2 text-[13px] font-bold text-[#8a4b00]">초안</span>}
        {n.important && (
          <Tip label="중요 공지 — 게시할 때 모든 사용자에게 알림을 보냈습니다">
            <Star className="ml-1.5 inline size-4 fill-[#f2b705] text-[#f2b705]" aria-label="중요" />
          </Tip>
        )}
        {fresh && <span className="ml-2 rounded bg-[#fff1e6] px-1.5 py-0.5 text-xs font-bold text-[#c2410c]">새 글</span>}
        {n.category === "MAINT" && (n.maint_start || n.maint_end) && (
          <span className="ml-2 text-[13px] text-[#464c53]">{maintRange(n.maint_start, n.maint_end)}</span>
        )}
      </td>
      <td className="py-4 text-center text-[#464c53] max-md:hidden">{n.department || "—"}</td>
      <td className="py-4 text-center text-[#464c53] max-sm:hidden">{ymd(n.published_at ?? n.created_at)}</td>
      <td className="py-4 text-center text-[#464c53] max-sm:hidden">{n.view_count.toLocaleString()}</td>
    </tr>
  )
}
