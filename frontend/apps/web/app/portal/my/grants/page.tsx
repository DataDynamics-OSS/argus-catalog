"use client"

import Link from "next/link"
import { useEffect, useState } from "react"

import { ACCESS_LEVEL_LABEL, listMyGrants, type AccessGrant } from "@/features/access/api"
import { canRenew, daysLeft, GRANT_STATUS_CLASS, GRANT_STATUS_LABEL, myRequestHref, requestFormHref } from "@/features/access/labels"
import { MyTitle } from "@/features/access/my-title"
import { hubDatasetHref } from "@/features/hub/format"
import { errorMessage } from "@/lib/notify"

/** 마이페이지 · 보유 이용 권한 — 이용 중 · 이행 대기가 먼저, 만료 임박 강조, 연장 신청(목업 13). */
export default function MyGrantsPage() {
  const [items, setItems] = useState<AccessGrant[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    listMyGrants().then(setItems).catch((e) => setError(errorMessage(e) ?? "이용 권한을 불러오지 못했습니다."))
  }, [])

  return (
    <>
      <MyTitle trail={["보유 이용 권한"]} title="보유 이용 권한" />
      <p className="mb-5 rounded-lg bg-[#f4f5f6] px-5 py-4 text-[15px]">
        승인된 이용 권한입니다. 끝나기 30일 전부터 연장 신청을 할 수 있고, 기한이 지나면 자동으로 만료됩니다.
      </p>
      {error && <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-5 py-4 text-sm text-[#8f1d1d]">{error}</p>}
      {!items && !error && <p className="py-10 text-center text-sm text-[#464c53]">불러오는 중…</p>}
      {items && (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[760px] border-t-2 border-[#1e2124] text-sm">
            <thead className="bg-[#f4f5f6] text-left">
              <tr>
                <th className="px-3 py-3 font-bold">데이터셋</th>
                <th className="px-3 py-3 font-bold">수준 · 범위</th>
                <th className="px-3 py-3 font-bold">이용 기간</th>
                <th className="px-3 py-3 font-bold">상태</th>
                <th className="px-3 py-3 font-bold">이행 메모</th>
                <th className="px-3 py-3 font-bold"><span className="sr-only">할 일</span></th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 && <tr><td colSpan={6} className="px-3 py-10 text-center text-[#464c53]">보유한 이용 권한이 없습니다.</td></tr>}
              {items.map((g) => {
                const left = daysLeft(g.valid_until)
                const live = g.status === "ACTIVE" || g.status === "PENDING_FULFILLMENT"
                return (
                  <tr key={g.id} className="border-b border-[#e6e8ea]">
                    <td className="px-3 py-3"><Link href={hubDatasetHref(g.dataset_id)} className="font-bold hover:underline">{g.dataset_name ?? "(삭제된 데이터셋)"}</Link></td>
                    <td className="px-3 py-3">{ACCESS_LEVEL_LABEL[g.access_level]} · {g.columns ? `${g.columns.length}개 컬럼` : "전체"}</td>
                    <td className="px-3 py-3">
                      {g.valid_from} ~ {g.valid_until}
                      {live && left !== null && left <= 30 && (
                        <span className={`ml-2 rounded px-1.5 text-xs font-bold ${left <= 7 ? "bg-[#fde2e2] text-[#8f1d1d]" : "bg-[#fdeedd] text-[#8a3b00]"}`}>D-{Math.max(left, 0)}</span>
                      )}
                    </td>
                    <td className="px-3 py-3"><span className={`rounded px-2 py-0.5 text-xs font-bold ${GRANT_STATUS_CLASS[g.status]}`}>{GRANT_STATUS_LABEL[g.status]}</span></td>
                    <td className="px-3 py-3 text-[#33363d]">{g.fulfillment_note ?? ""}</td>
                    <td className="px-3 py-3 text-right">
                      {canRenew(g) ? (
                        <Link href={requestFormHref(g.dataset_id, g.id)} className="rounded-md bg-[#063a74] px-3 py-1.5 text-xs font-bold text-white">연장 신청</Link>
                      ) : g.request_id ? (
                        <Link href={myRequestHref(g.request_id)} className="text-xs text-[#464c53] underline">신청 보기</Link>
                      ) : null}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
