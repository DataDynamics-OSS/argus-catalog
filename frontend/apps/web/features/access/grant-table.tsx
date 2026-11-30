"use client"

/**
 * 이용 권한 표(TODO-083 1-b) — 데이터 허브 "내 데이터 관리"(이행 대기 · 권한 보유자)와 관리 콘솔 "이용 권한 대장"이 함께 쓴다.
 *
 * 상태에 따라 할 일을 보인다(권한 판정은 서버가 한다):
 * - 이행 대기: [이행 완료](메모) · [회수]
 * - 이용 중: [회수](사유 필수)
 * - 만료 · 회수됐는데 원천 권한 회수를 확인하지 않음: [회수 확인]
 */

import { useState } from "react"
import Link from "next/link"

import { usePrompt } from "@/components/confirm-provider"
import { notifyError } from "@/lib/notify"
import { ACCESS_LEVEL_LABEL, confirmRevoked, fulfillGrant, revokeGrant, type AccessGrant } from "./api"
import { daysLeft, GRANT_STATUS_CLASS, GRANT_STATUS_LABEL } from "./labels"

export function GrantTable({ items, onChanged, allowRevoke = true, datasetHref, empty = "이용 권한이 없습니다." }: {
  items: AccessGrant[]
  onChanged: () => Promise<void> | void
  allowRevoke?: boolean
  datasetHref: (id: number) => string
  empty?: string
}) {
  const askInput = usePrompt()
  const [busy, setBusy] = useState<number | null>(null)

  async function run(id: number, work: () => Promise<unknown>, fail: string) {
    setBusy(id)
    try {
      await work()
      await onChanged()
    } catch (e) {
      notifyError(e, fail)
    } finally {
      setBusy(null)
    }
  }

  async function fulfill(g: AccessGrant) {
    const note = await askInput({
      title: "이행 완료", label: "이행 메모 (선택)", maxLength: 2000, confirmText: "이행 완료",
      placeholder: "예: Trino role analyst_mkt 부여, DB 계정 kim_ro 에 SELECT 권한",
    })
    if (note === null) return
    await run(g.id, () => fulfillGrant(g.id, note.trim() || undefined), "이행 완료로 표시하지 못했습니다.")
  }

  async function revoke(g: AccessGrant) {
    const reason = await askInput({
      title: `${g.grantee} 이용 권한 회수`, label: "회수 사유", required: true, multiline: true, maxLength: 2000,
      confirmText: "회수", destructive: true, placeholder: "이용자에게 전달됩니다.",
    })
    if (reason === null) return
    await run(g.id, () => revokeGrant(g.id, reason.trim()), "이용 권한을 회수하지 못했습니다.")
  }

  return (
    <div className="relative overflow-x-auto">
      <table className="w-full min-w-[860px] border-t-2 border-[#1e2124] text-sm">
        <thead className="bg-[#f4f5f6] text-left">
          <tr>
            <th className="px-3 py-3 font-bold">데이터셋</th>
            <th className="px-3 py-3 font-bold">이용자</th>
            <th className="px-3 py-3 font-bold">수준 · 범위</th>
            <th className="px-3 py-3 font-bold">기간</th>
            <th className="px-3 py-3 font-bold">상태</th>
            <th className="px-3 py-3 font-bold">이행 · 회수 기록</th>
            <th className="px-3 py-3 font-bold"><span className="sr-only">할 일</span></th>
          </tr>
        </thead>
        <tbody>
          {items.length === 0 && <tr><td colSpan={7} className="px-3 py-10 text-center text-[#464c53]">{empty}</td></tr>}
          {items.map((g) => {
            const left = daysLeft(g.valid_until)
            const live = g.status === "ACTIVE" || g.status === "PENDING_FULFILLMENT"
            const needConfirm = (g.status === "EXPIRED" || g.status === "REVOKED") && !g.revoke_confirmed_at
            const disabled = busy === g.id
            return (
              <tr key={g.id} className="border-b border-[#e6e8ea] align-top">
                <td className="px-3 py-3"><Link href={datasetHref(g.dataset_id)} className="font-bold hover:underline">{g.dataset_name ?? "(삭제된 데이터셋)"}</Link></td>
                <td className="px-3 py-3">{g.grantee}</td>
                <td className="px-3 py-3">{ACCESS_LEVEL_LABEL[g.access_level]} · {g.columns ? `${g.columns.length}개 컬럼` : "전체"}</td>
                <td className="px-3 py-3 whitespace-nowrap">
                  {g.valid_from} ~ {g.valid_until}
                  {live && left !== null && left <= 7 && (
                    <span className="ml-1.5 rounded bg-[#fde2e2] px-1.5 text-xs font-bold text-[#8f1d1d]">D-{Math.max(left, 0)}</span>
                  )}
                </td>
                <td className="px-3 py-3">
                  <span className={`rounded px-2 py-0.5 text-xs font-bold ${GRANT_STATUS_CLASS[g.status]}`}>{GRANT_STATUS_LABEL[g.status]}</span>
                  {needConfirm && <span className="mt-1 block text-xs font-bold text-[#8a3b00]">원천 권한 회수 필요</span>}
                </td>
                <td className="px-3 py-3 text-xs text-[#33363d]">
                  {g.fulfilled_by && <div>이행: {g.fulfilled_by}{g.fulfillment_note ? ` — ${g.fulfillment_note}` : ""}</div>}
                  {g.revoked_by && <div>회수: {g.revoked_by}{g.revoke_reason ? ` — ${g.revoke_reason}` : ""}</div>}
                  {g.revoke_confirmed_by && <div>원천 회수 확인: {g.revoke_confirmed_by}</div>}
                </td>
                <td className="px-3 py-3">
                  <div className="flex justify-end gap-1.5 whitespace-nowrap">
                    {g.status === "PENDING_FULFILLMENT" && (
                      <button type="button" disabled={disabled} onClick={() => void fulfill(g)}
                        className="cursor-pointer rounded-md bg-[#063a74] px-3 py-1.5 text-xs font-bold text-white disabled:opacity-40">이행 완료</button>
                    )}
                    {live && allowRevoke && (
                      <button type="button" disabled={disabled} onClick={() => void revoke(g)}
                        className="cursor-pointer rounded-md border border-[#8f1d1d] px-3 py-1.5 text-xs font-bold text-[#8f1d1d] disabled:opacity-40">회수</button>
                    )}
                    {needConfirm && (
                      <button type="button" disabled={disabled}
                        onClick={() => void run(g.id, () => confirmRevoked(g.id), "원천 권한 회수를 확인하지 못했습니다.")}
                        className="cursor-pointer rounded-md border border-[#063a74] px-3 py-1.5 text-xs font-bold text-[#063a74] disabled:opacity-40">회수 확인</button>
                    )}
                  </div>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
