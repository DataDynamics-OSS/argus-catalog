"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"

import { MyTitle } from "@/features/access/my-title"
import { fetchReports, type ReportPage, type ReportState } from "@/features/comments/api"
import { ErrorBox, LoadingBox } from "@/features/hub/board-ui"
import { HubPager } from "@/features/hub/hub-pager"
import { listRequests, type RequestPage } from "@/features/hub/support-api"
import { ProvideTable, ReportTable } from "@/features/hub/support-ui"
import { errorMessage } from "@/lib/notify"

const PAGE_SIZE = 20
const KINDS = [
  { key: "provide", label: "데이터 제공 요청" },
  { key: "issue", label: "오류 신고 · 개선 요청" },
] as const
type Kind = (typeof KINDS)[number]["key"]
/** 제공 요청 상태 필터 → API status, 신고 상태 필터 → reports state */
const STATES = [
  { key: "open", label: "진행 중", provide: "OPEN", report: "open" },
  { key: "closed", label: "끝난 것", provide: "CLOSED", report: "closed" },
  { key: "all", label: "전체", provide: "", report: "all" },
] as const
type State = (typeof STATES)[number]["key"]

/** 마이페이지 · 내 요청 · 신고 — 내가 낸 데이터 제공 요청과 오류 신고 · 개선 요청(TODO-UI-007). */
export default function MyTicketsPage() {
  return (
    <Suspense>
      <MyTickets />
    </Suspense>
  )
}

function MyTickets() {
  const router = useRouter()
  const sp = useSearchParams()
  const kind: Kind = sp.get("kind") === "issue" ? "issue" : "provide"
  const state: State = (STATES.find((s) => s.key === sp.get("state"))?.key) ?? "all"
  const page = Math.max(1, Number(sp.get("page")) || 1)
  const [provide, setProvide] = useState<RequestPage | null>(null)
  const [reports, setReports] = useState<ReportPage | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    setError(null)
    setProvide(null)
    setReports(null)
    const st = STATES.find((s) => s.key === state)!
    const fail = (e: unknown) => alive && setError(errorMessage(e) ?? "목록을 불러오지 못했습니다.")
    if (kind === "provide") {
      listRequests({ scope: "mine", status: st.provide || undefined, page, page_size: PAGE_SIZE }).then((d) => alive && setProvide(d)).catch(fail)
    } else {
      fetchReports({ state: st.report as ReportState, mine: "reported", page, pageSize: PAGE_SIZE }).then((d) => alive && setReports(d)).catch(fail)
    }
    return () => { alive = false }
  }, [kind, state, page])

  const go = (next: { kind?: Kind; state?: State; page?: number }) => {
    const q = new URLSearchParams({ kind: next.kind ?? kind })
    const s = next.state ?? state
    if (s !== "all") q.set("state", s)
    if (next.page && next.page > 1) q.set("page", String(next.page))
    router.push(`/portal/my/tickets?${q}`)
  }
  const total = kind === "provide" ? provide?.total : reports?.total

  return (
    <>
      <MyTitle trail={["내 요청 · 신고"]} title="내 요청 · 신고">
        <div className="flex gap-2">
          <Link href="/portal/requests?tab=provide" className="rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">데이터 제공 요청</Link>
          <Link href="/portal/requests?tab=issue" className="rounded-md border border-[#cdd1d5] px-4 py-2.5 text-sm font-bold">오류 신고</Link>
        </div>
      </MyTitle>
      <div role="tablist" aria-label="구분" className="mb-4 grid grid-cols-2">
        {KINDS.map((k) => (
          <button key={k.key} type="button" role="tab" aria-selected={kind === k.key} onClick={() => go({ kind: k.key, page: 1 })}
            className={`min-h-12 cursor-pointer border text-[15px] font-bold ${kind === k.key ? "border-[#063a74] bg-[#063a74] text-white" : "border-[#cdd1d5] bg-white"}`}>
            {k.label}
          </button>
        ))}
      </div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {STATES.map((s) => (
          <button key={s.key} type="button" aria-pressed={state === s.key} onClick={() => go({ state: s.key, page: 1 })}
            className={`cursor-pointer rounded-full border px-4 py-1.5 text-sm ${state === s.key ? "border-[#063a74] bg-[#063a74] font-bold text-white" : "border-[#cdd1d5] bg-white"}`}>
            {s.label}
          </button>
        ))}
        {total != null && <span className="ml-auto text-sm text-[#464c53]">전체 <b className="text-[#063a74]">{total}</b>건</span>}
      </div>
      {kind === "issue" && (
        <p className="mb-3 text-[13px] text-[#464c53]">신고는 데이터셋의 댓글로 남습니다. 내용을 누르면 그 데이터셋의 평가 · 의견 탭에서 답글과 처리 결과를 볼 수 있습니다.</p>
      )}
      {error ? <ErrorBox message={error} /> : kind === "provide" ? (
        !provide ? <LoadingBox /> : <ProvideTable items={provide.items} empty="제공 요청 내역이 없습니다." />
      ) : (
        !reports ? <LoadingBox /> : <ReportTable items={reports.items} empty="신고 내역이 없습니다." />
      )}
      {total != null && total > PAGE_SIZE && (
        <div className="mt-8"><HubPager page={page} totalPages={Math.ceil(total / PAGE_SIZE)} onPage={(p) => go({ page: p })} /></div>
      )}
    </>
  )
}
