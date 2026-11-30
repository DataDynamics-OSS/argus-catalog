"use client"

import Link from "next/link"
import { useEffect, useMemo, useState } from "react"

import {
  ACCESS_LEVEL_LABEL, ACCESS_STATUS_LABEL, listMyAccessRequests, type AccessRequest,
} from "@/features/access/api"
import { myRequestHref, REQUEST_STATUS_CLASS } from "@/features/access/labels"
import { MyTitle } from "@/features/access/my-title"
import { ymd } from "@/features/hub/format"
import { HUB_DATASETS_PATH } from "@/features/hub/menu"
import { errorMessage } from "@/lib/notify"

const FILTERS = [
  { key: "all", label: "전체", match: () => true },
  { key: "open", label: "진행 중", match: (r: AccessRequest) => r.status === "SUBMITTED" || r.status === "APPROVING" },
  { key: "approved", label: "승인", match: (r: AccessRequest) => r.status === "APPROVED" },
  { key: "closed", label: "반려 · 취소", match: (r: AccessRequest) => r.status === "REJECTED" || r.status === "CANCELLED" },
] as const

/** 마이페이지 · 이용 신청 현황(목업 13). */
export default function MyRequestsPage() {
  const [items, setItems] = useState<AccessRequest[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["key"]>("all")

  useEffect(() => {
    listMyAccessRequests().then(setItems).catch((e) => setError(errorMessage(e) ?? "이용 신청을 불러오지 못했습니다."))
  }, [])

  const counts = useMemo(() => Object.fromEntries(FILTERS.map((f) => [f.key, (items ?? []).filter(f.match).length])), [items])
  const shown = (items ?? []).filter(FILTERS.find((f) => f.key === filter)!.match)

  return (
    <>
      <MyTitle trail={["이용 신청 현황"]} title="이용 신청 현황">
        <Link href={HUB_DATASETS_PATH} className="rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">데이터 찾아 신청하기</Link>
      </MyTitle>

      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
        {FILTERS.map((f) => (
          <button key={f.key} type="button" onClick={() => setFilter(f.key)} aria-pressed={filter === f.key}
            className={`flex cursor-pointer flex-col items-start gap-1 rounded-xl border px-5 py-4 text-left ${filter === f.key ? "border-[#063a74] bg-[#ecf2fe]" : "border-[#cdd1d5] bg-white"}`}>
            <span className="text-sm text-[#464c53]">{f.label}</span>
            <span className="text-2xl font-extrabold text-[#063a74]">{items ? counts[f.key] : "…"}<span className="ml-0.5 text-sm font-medium text-[#464c53]">건</span></span>
          </button>
        ))}
      </div>

      {error && <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">{error}</p>}
      {!items && !error && <p className="py-10 text-center text-sm text-[#464c53]">불러오는 중…</p>}
      {items && (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[760px] border-t-2 border-[#1e2124] text-sm">
            <thead className="bg-[#f4f5f6] text-left">
              <tr>
                <th className="px-3 py-3 font-bold">신청번호</th>
                <th className="px-3 py-3 font-bold">데이터셋</th>
                <th className="px-3 py-3 font-bold">수준</th>
                <th className="px-3 py-3 font-bold">이용 기간</th>
                <th className="px-3 py-3 font-bold">신청일</th>
                <th className="px-3 py-3 font-bold">상태</th>
              </tr>
            </thead>
            <tbody>
              {shown.length === 0 && (
                <tr><td colSpan={6} className="px-3 py-10 text-center text-[#464c53]">신청 내역이 없습니다.</td></tr>
              )}
              {shown.map((r) => (
                <tr key={r.id} className="border-b border-[#e6e8ea]">
                  <td className="px-3 py-3"><Link href={myRequestHref(r.id)} className="font-mono text-[13px] font-bold text-[#063a74] hover:underline">{r.req_code}</Link></td>
                  <td className="px-3 py-3"><Link href={myRequestHref(r.id)} className="font-bold hover:underline">{r.dataset_name ?? "(삭제된 데이터셋)"}</Link></td>
                  <td className="px-3 py-3">{ACCESS_LEVEL_LABEL[r.access_level]}</td>
                  <td className="px-3 py-3 text-[#33363d]">{r.valid_from} ~ {r.valid_until}</td>
                  <td className="px-3 py-3 text-[#33363d]">{ymd(r.created_at)}</td>
                  <td className="px-3 py-3">
                    <span className={`rounded px-2 py-0.5 text-xs font-bold ${REQUEST_STATUS_CLASS[r.status]}`}>{ACCESS_STATUS_LABEL[r.status]}</span>
                    {r.status === "APPROVING" && r.current_step && (
                      <span className="ml-1.5 text-xs text-[#464c53]">{r.current_step}/{r.steps.length}단계</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
