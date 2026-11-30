import { authFetch } from "@/features/auth/auth-fetch"

/** 내 알림(TODO-159 · TODO-081) — 로그인한 사용자 본인에게 온 알림. 알림 메뉴 권한과 무관하다. */
export type MyNotification = {
  id: number
  kind: "MENTION" | "ALERT" | string
  title: string
  link: string | null
  actor: string | null
  created_at: string | null
  read_at: string | null
}

export type MyNotificationPage = { items: MyNotification[]; unread: number }

const BASE = "/api/v1/notifications/me"

export async function fetchMyNotifications(limit = 10): Promise<MyNotificationPage> {
  const res = await authFetch(`${BASE}?limit=${limit}`)
  if (!res.ok) throw new Error(`내 알림을 불러오지 못했습니다. (HTTP ${res.status})`)
  return res.json()
}

/** 읽음으로 — 남은 읽지 않은 수를 돌려준다. */
export async function markMyNotificationRead(id: number): Promise<number> {
  const res = await authFetch(`${BASE}/${id}/read`, { method: "POST" })
  if (!res.ok) throw new Error(`알림을 읽음으로 바꾸지 못했습니다. (HTTP ${res.status})`)
  return (await res.json()).unread
}

export async function markAllMyNotificationsRead(): Promise<void> {
  const res = await authFetch(`${BASE}/read-all`, { method: "POST" })
  if (!res.ok) throw new Error(`알림을 읽음으로 바꾸지 못했습니다. (HTTP ${res.status})`)
}
