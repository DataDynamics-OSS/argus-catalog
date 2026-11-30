/**
 * 데이터 제공 요청 API(/api/v1/support, TODO-UI-007). 오류 신고 · 개선 요청은 데이터셋 댓글 신고(features/comments/api)를 쓴다.
 */

import { authFetch, throwOnError } from "@/features/auth/auth-fetch"

const BASE = "/api/v1/support"

export type RequestStatus = "SUBMITTED" | "IN_REVIEW" | "IN_PROGRESS" | "DONE" | "REJECTED" | "CANCELLED"
export type HandlerStatus = "IN_REVIEW" | "IN_PROGRESS" | "DONE" | "REJECTED"

export type RequestItem = {
  id: number
  req_code: string | null
  req_type: string
  title: string
  status: RequestStatus
  owner_dept: string | null
  requester: string
  requester_name: string | null
  requester_dept: string | null
  assignee: string | null
  created_at: string | null
  updated_at: string | null
  closed_at: string | null
}

export type RequestEvent = {
  id: number
  kind: "SUBMIT" | "COMMENT" | "STATUS" | "ASSIGN" | "REOPEN" | "CANCEL"
  actor: string
  actor_name: string | null
  from_status: RequestStatus | null
  to_status: RequestStatus | null
  body: string | null
  created_at: string | null
}

export type RequestDetail = RequestItem & {
  content: string
  purpose: string
  period_from: string | null
  period_to: string | null
  result_dataset_id: number | null
  result_dataset_name: string | null
  events: RequestEvent[]
  is_requester: boolean
  can_handle: boolean
  can_assign: boolean
  can_comment: boolean
  can_cancel: boolean
  can_reopen: boolean
  reopen_until: string | null
}

export type RequestPage = { total: number; page: number; page_size: number; items: RequestItem[] }

export type RequestInput = {
  req_type: string
  title: string
  content: string
  purpose: string
  owner_dept?: string | null
  period_from?: string | null
  period_to?: string | null
}

export type RequestListParams = {
  scope: "mine" | "inbox"
  status?: string
  q?: string
  page?: number
  page_size?: number
}

async function json<T>(res: Response, fallback: string): Promise<T> {
  if (!res.ok) await throwOnError(res, fallback)
  return res.json()
}

const post = (url: string, body?: unknown) =>
  authFetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) })

export async function fetchSupportAbilities(): Promise<{ manage: boolean }> {
  return json(await authFetch(`${BASE}/abilities`), "권한을 확인하지 못했습니다.")
}

export async function createRequest(body: RequestInput): Promise<RequestDetail> {
  return json(await post(`${BASE}/requests`, body), "접수하지 못했습니다.")
}

export async function listRequests(p: RequestListParams): Promise<RequestPage> {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== "" && v !== null) sp.set(k, String(v))
  return json(await authFetch(`${BASE}/requests?${sp}`), "목록을 불러오지 못했습니다.")
}

export async function fetchRequestInboxCount(): Promise<number> {
  try {
    const res = await authFetch(`${BASE}/requests/inbox/count`)
    return res.ok ? ((await res.json()).count as number) : 0
  } catch {
    return 0
  }
}

export async function fetchRequest(id: number): Promise<RequestDetail> {
  return json(await authFetch(`${BASE}/requests/${id}`), "요청을 불러오지 못했습니다.")
}

export async function commentRequest(id: number, body: string): Promise<RequestDetail> {
  return json(await post(`${BASE}/requests/${id}/comments`, { body }), "의견을 남기지 못했습니다.")
}

export async function changeRequestStatus(id: number, status: HandlerStatus, body: string | null, resultDatasetId?: number | null): Promise<RequestDetail> {
  return json(await post(`${BASE}/requests/${id}/status`, { status, body, result_dataset_id: resultDatasetId ?? null }), "상태를 바꾸지 못했습니다.")
}

export async function assignRequest(id: number, assignee: string | null): Promise<RequestDetail> {
  return json(await post(`${BASE}/requests/${id}/assign`, { assignee }), "담당자를 지정하지 못했습니다.")
}

export async function cancelRequest(id: number): Promise<RequestDetail> {
  return json(await post(`${BASE}/requests/${id}/cancel`), "취소하지 못했습니다.")
}

export async function reopenRequest(id: number, body: string): Promise<RequestDetail> {
  return json(await post(`${BASE}/requests/${id}/reopen`, { body }), "재검토를 요청하지 못했습니다.")
}
