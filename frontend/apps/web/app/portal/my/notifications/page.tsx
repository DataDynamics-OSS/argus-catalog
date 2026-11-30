"use client"

import { useCallback, useEffect, useState } from "react"

import { MyTitle } from "@/features/access/my-title"
import { ErrorBox, LoadingBox } from "@/features/hub/board-ui"
import { NOTIFY_KINDS } from "@/features/hub/mine-format"
import { Empty, NotificationRows } from "@/features/hub/mine-ui"
import {
  fetchMyNotifications, markAllMyNotificationsRead, markMyNotificationRead, type MyNotificationPage,
} from "@/features/notifications/api"
import { errorMessage, notifyError } from "@/lib/notify"

/** 마이페이지 · 알림 — 최근 100건, 종류 · 읽지 않음으로 거르기, 모두 읽음. */
export default function MyNotificationsPage() {
  const [page, setPage] = useState<MyNotificationPage | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [kind, setKind] = useState<string>("all")
  const [unreadOnly, setUnreadOnly] = useState(false)

  const load = useCallback(() => {
    fetchMyNotifications(100).then(setPage).catch((e) => setError(errorMessage(e) ?? "알림을 불러오지 못했습니다."))
  }, [])
  useEffect(load, [load])

  const readAll = async () => {
    try {
      await markAllMyNotificationsRead()
      load()
    } catch (e) {
      notifyError(e, "알림을 읽음으로 바꾸지 못했습니다.")
    }
  }

  const items = (page?.items ?? []).filter((n) => (kind === "all" || n.kind === kind) && (!unreadOnly || !n.read_at))
  const present = new Set((page?.items ?? []).map((n) => n.kind))

  return (
    <>
      <MyTitle trail={["알림"]} title="알림">
        <button type="button" disabled={!page || page.unread === 0} onClick={() => void readAll()}
          className="cursor-pointer rounded-md border border-[#cdd1d5] px-4 py-2.5 text-sm font-bold disabled:cursor-default disabled:opacity-50">
          모두 읽음으로
        </button>
      </MyTitle>
      <p className="mb-5 rounded-lg bg-[#f4f5f6] px-5 py-4 text-[15px]">
        이용 신청 결재 · 결과, 데이터 요청 처리, 데이터 변경 · 오류 신고, 나를 부른 댓글, 중요 공지를 알려 드립니다. 최근 100건까지 보입니다.
        화면 오른쪽 위 종 모양에서도 볼 수 있습니다.
      </p>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {[{ key: "all", label: "전체" }, ...NOTIFY_KINDS.filter((k) => present.has(k.key))].map((k) => (
          <button key={k.key} type="button" aria-pressed={kind === k.key} onClick={() => setKind(k.key)}
            className={`cursor-pointer rounded-full border px-4 py-1.5 text-sm ${kind === k.key ? "border-[#063a74] bg-[#063a74] font-bold text-white" : "border-[#cdd1d5] bg-white"}`}>
            {k.label}
          </button>
        ))}
        <label className="ml-auto flex cursor-pointer items-center gap-1.5 text-sm">
          <input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} className="size-4 accent-[#063a74]" />
          읽지 않은 것만{page && page.unread > 0 && ` (${page.unread})`}
        </label>
      </div>
      {error ? <ErrorBox message={error} /> : !page ? <LoadingBox /> : items.length === 0
        ? <Empty>{unreadOnly ? "읽지 않은 알림이 없습니다." : "알림이 없습니다."}</Empty>
        : (
          <NotificationRows items={items} onOpen={(n) => {
            if (n.read_at) return
            void markMyNotificationRead(n.id).then(() => setPage((p) => p && ({
              unread: Math.max(0, p.unread - 1),
              items: p.items.map((x) => (x.id === n.id ? { ...x, read_at: new Date().toISOString() } : x)),
            }))).catch(() => undefined)
          }} />
        )}
    </>
  )
}
