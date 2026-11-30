"use client"

import Link from "next/link"
import { useEffect, useState } from "react"

import { ACCESS_LEVEL_LABEL, ACCESS_STATUS_LABEL, listMyAccessRequests, listMyGrants, type AccessRequest } from "@/features/access/api"
import { HUB_MY, HUB_MY_GRANTS, HUB_MY_REQUESTS, myRequestHref, REQUEST_STATUS_CLASS } from "@/features/access/labels"
import { MyTitle } from "@/features/access/my-title"
import { fetchReports } from "@/features/comments/api"
import { ymd } from "@/features/hub/format"
import { fetchFavorites, type FavoriteItem } from "@/features/hub/mine-api"
import { Empty, FavoriteRows, NotificationRows, SectionHead, StatCard } from "@/features/hub/mine-ui"
import { HUB_DATASETS_PATH } from "@/features/hub/menu"
import { listRequests } from "@/features/hub/support-api"
import { fetchMyNotifications, markMyNotificationRead, type MyNotification } from "@/features/notifications/api"

const OPEN_ACCESS = new Set(["SUBMITTED", "APPROVING"])

/** 마이페이지 홈(목업 13) — 숫자 카드 4장, 최근 이용 신청, 관심 데이터, 알림. */
export default function MyHomePage() {
  const [requests, setRequests] = useState<AccessRequest[] | null>(null)
  const [grants, setGrants] = useState<number | null>(null)
  const [favorites, setFavorites] = useState<FavoriteItem[] | null>(null)
  const [tickets, setTickets] = useState<number | null>(null)
  const [notes, setNotes] = useState<MyNotification[] | null>(null)

  useEffect(() => {
    let alive = true
    const ok = <T,>(set: (v: T) => void) => (v: T) => { if (alive) set(v) }
    listMyAccessRequests().then(ok(setRequests)).catch(() => alive && setRequests([]))
    listMyGrants().then((g) => alive && setGrants(g.filter((x) => x.status === "ACTIVE" || x.status === "PENDING_FULFILLMENT").length))
      .catch(() => alive && setGrants(0))
    fetchFavorites().then(ok(setFavorites)).catch(() => alive && setFavorites([]))
    Promise.all([
      listRequests({ scope: "mine", status: "OPEN", page_size: 1 }).then((p) => p.total).catch(() => 0),
      fetchReports({ state: "open", mine: "reported", pageSize: 1 }).then((p) => p.total).catch(() => 0),
    ]).then(([a, b]) => alive && setTickets(a + b))
    fetchMyNotifications(6).then((p) => alive && setNotes(p.items)).catch(() => alive && setNotes([]))
    return () => { alive = false }
  }, [])

  const open = requests?.filter((r) => OPEN_ACCESS.has(r.status)).length ?? null

  return (
    <>
      <MyTitle trail={["마이페이지 홈"]} title="마이페이지" />
      <div className="mb-10 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="관심 데이터" value={favorites?.length ?? null} href={`${HUB_MY}/favorites`} />
        <StatCard label="이용 신청 진행" value={open} href={HUB_MY_REQUESTS} />
        <StatCard label="보유 이용 권한" value={grants} href={HUB_MY_GRANTS} />
        <StatCard label="진행 중 요청 · 신고" value={tickets} href={`${HUB_MY}/tickets?state=open`} />
      </div>

      <section className="mb-10">
        <SectionHead title="최근 이용 신청" href={HUB_MY_REQUESTS} />
        {requests && requests.length === 0 ? (
          <Empty>이용 신청 내역이 없습니다. <Link href={HUB_DATASETS_PATH} className="font-bold text-[#063a74] underline">데이터 찾기</Link>에서 신청해 보세요.</Empty>
        ) : (
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[560px] border-t-2 border-[#1e2124] text-sm">
              <thead className="bg-[#f4f5f6]">
                <tr>
                  <th className="px-3 py-3 text-left font-bold">대상</th>
                  <th className="px-3 py-3 font-bold">수준</th>
                  <th className="px-3 py-3 font-bold">신청일</th>
                  <th className="px-3 py-3 font-bold">상태</th>
                </tr>
              </thead>
              <tbody>
                {(requests ?? []).slice(0, 5).map((r) => (
                  <tr key={r.id} className="border-b border-[#e6e8ea] text-center">
                    <td className="px-3 py-3 text-left"><Link href={myRequestHref(r.id)} className="font-bold hover:underline">{r.dataset_name ?? `데이터셋 #${r.dataset_id}`}</Link></td>
                    <td className="px-3 py-3">{ACCESS_LEVEL_LABEL[r.access_level]}</td>
                    <td className="px-3 py-3 text-[#33363d]">{ymd(r.created_at)}</td>
                    <td className="px-3 py-3"><span className={`rounded px-2 py-0.5 text-xs font-bold ${REQUEST_STATUS_CLASS[r.status]}`}>{ACCESS_STATUS_LABEL[r.status]}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="grid gap-10 lg:grid-cols-2">
        <section>
          <SectionHead title="관심 데이터" href={`${HUB_MY}/favorites`} />
          {favorites && favorites.length === 0
            ? <Empty>상세 화면의 [관심 데이터 담기]로 자주 보는 데이터를 모아 두세요.</Empty>
            : <FavoriteRows items={(favorites ?? []).slice(0, 5)} />}
        </section>
        <section>
          <SectionHead title="알림" href={`${HUB_MY}/notifications`} />
          {notes && notes.length === 0
            ? <Empty>새 알림이 없습니다.</Empty>
            : <NotificationRows items={notes ?? []} onOpen={(n) => { if (!n.read_at) void markMyNotificationRead(n.id).catch(() => undefined) }} />}
        </section>
      </div>
    </>
  )
}
