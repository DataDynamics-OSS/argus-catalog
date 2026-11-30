/**
 * 정보공유 API — 공지사항 · 활용 사례 · 자주 묻는 질문(/api/v1/board, TODO-UI-004).
 */

import { authFetch, throwOnError } from "@/features/auth/auth-fetch"

const BASE = "/api/v1/board"

export type NoticeCategory = "NOTICE" | "INFO" | "NEW" | "API" | "MAINT"
export type UseCaseType = "SERVICE" | "REPORT" | "MODEL" | "ETC"
export type AssetKind = "dataset" | "api" | "mlflow" | "oci" | "agent" | "mcp"

export type BoardAbilities = {
  notices_write: boolean
  faq_write: boolean
  usecases_write: boolean
  usecases_manage: boolean
}

export type NoticeItem = {
  id: number
  category: NoticeCategory
  title: string
  pinned: boolean
  important: boolean
  department: string | null
  status: "DRAFT" | "PUBLISHED"
  maint_start: string | null
  maint_end: string | null
  view_count: number
  published_at: string | null
  author: string
  author_name: string | null
  created_at: string | null
  updated_at: string | null
}

export type NoticeDetail = NoticeItem & {
  content: string
  updated_by: string | null
  notified_at: string | null
  prev: { id: number; title: string } | null
  next: { id: number; title: string } | null
}

export type NoticePage = {
  pinned: NoticeItem[]
  items: NoticeItem[]
  total: number
  page: number
  page_size: number
  counts: Record<string, number>
  /** 상태(게시 · 초안)별 건수 — 볼 수 있는 글만(포털 운영, TODO-UI-024) */
  status_counts?: Record<string, number>
}

export type NoticeInput = {
  category: NoticeCategory
  title: string
  content: string
  pinned: boolean
  important: boolean
  department: string | null
  status: "DRAFT" | "PUBLISHED"
  maint_start: string | null
  maint_end: string | null
}

export type UseCaseAsset = { kind: AssetKind; ref: string; label: string | null; exists?: boolean }

export type UseCaseItem = {
  id: number
  title: string
  summary: string | null
  case_type: UseCaseType
  category: { id: number; name: string; path: string } | null
  team: string | null
  link_url: string | null
  status: "PUBLISHED" | "HIDDEN"
  view_count: number
  author: string
  author_name: string | null
  created_at: string | null
  updated_at: string | null
  assets: UseCaseAsset[]
}

export type UseCaseDetail = UseCaseItem & { content: string | null }

export type UseCasePage = {
  items: UseCaseItem[]
  total: number
  page: number
  page_size: number
  type_counts: Record<string, number>
  categories: { id: number; name: string; count: number }[]
  taxonomy: string | null
  /** 상태(게시 · 숨김)별 건수 — 볼 수 있는 사례만(포털 운영, TODO-UI-024) */
  status_counts?: Record<string, number>
}

export type UseCaseInput = {
  title: string
  summary: string | null
  content: string | null
  case_type: UseCaseType
  category_id: number | null
  team: string | null
  link_url: string | null
  assets: UseCaseAsset[]
}

export type FaqItem = {
  id: number
  category: string
  question: string
  answer: string
  sort_order: number
  published: boolean
  author: string
  created_at: string | null
  updated_at: string | null
}

export type FaqInput = { category: string; question: string; answer: string; sort_order: number; published: boolean }

function qs(params: Record<string, string | number | boolean | (string | number)[] | null | undefined>): string {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === null || v === undefined || v === "" || v === false) continue
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, String(x)))
    else sp.set(k, String(v))
  }
  const s = sp.toString()
  return s ? `?${s}` : ""
}

async function getJson<T>(url: string, fallback: string): Promise<T> {
  const res = await authFetch(url)
  if (!res.ok) await throwOnError(res, fallback)
  return res.json()
}

async function send<T>(url: string, method: string, body: unknown, fallback: string): Promise<T> {
  const res = await authFetch(url, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) await throwOnError(res, fallback)
  return res.json()
}

export const fetchBoardAbilities = () => getJson<BoardAbilities>(`${BASE}/abilities`, "권한을 불러오지 못했습니다.")

// 공지사항
export const fetchNotices = (p: { category?: string | null; q?: string; page?: number; page_size?: number; include_drafts?: boolean; status?: "DRAFT" | "PUBLISHED" | null }) =>
  getJson<NoticePage>(`${BASE}/notices${qs(p)}`, "공지사항을 불러오지 못했습니다.")
export const fetchNotice = (id: number) => getJson<NoticeDetail>(`${BASE}/notices/${id}`, "공지를 불러오지 못했습니다.")
export const fetchNoticeBanner = () => getJson<NoticeItem[]>(`${BASE}/notices/banner`, "점검 공지를 불러오지 못했습니다.")
export const createNotice = (body: NoticeInput) => send<NoticeDetail>(`${BASE}/notices`, "POST", body, "공지를 등록하지 못했습니다.")
export const updateNotice = (id: number, body: NoticeInput) =>
  send<NoticeDetail>(`${BASE}/notices/${id}`, "PUT", body, "공지를 고치지 못했습니다.")
export const deleteNotice = (id: number) => send<unknown>(`${BASE}/notices/${id}`, "DELETE", undefined, "공지를 지우지 못했습니다.")

// 활용 사례
export const fetchUseCases = (p: { type?: string | null; category?: number[]; q?: string; dataset_id?: number; mine?: boolean; page?: number; page_size?: number; status?: "PUBLISHED" | "HIDDEN" | null }) =>
  getJson<UseCasePage>(`${BASE}/use-cases${qs(p)}`, "활용 사례를 불러오지 못했습니다.")
export const fetchUseCase = (id: number) => getJson<UseCaseDetail>(`${BASE}/use-cases/${id}`, "활용 사례를 불러오지 못했습니다.")
export const createUseCase = (body: UseCaseInput) => send<UseCaseDetail>(`${BASE}/use-cases`, "POST", body, "활용 사례를 등록하지 못했습니다.")
export const updateUseCase = (id: number, body: UseCaseInput) =>
  send<UseCaseDetail>(`${BASE}/use-cases/${id}`, "PUT", body, "활용 사례를 고치지 못했습니다.")
export const setUseCaseStatus = (id: number, status: "PUBLISHED" | "HIDDEN") =>
  send<UseCaseDetail>(`${BASE}/use-cases/${id}/status`, "PUT", { status }, "활용 사례 상태를 바꾸지 못했습니다.")
export const deleteUseCase = (id: number) => send<unknown>(`${BASE}/use-cases/${id}`, "DELETE", undefined, "활용 사례를 지우지 못했습니다.")

// 자주 묻는 질문
export const fetchFaq = (p: { category?: string[]; q?: string }) =>
  getJson<{ items: FaqItem[]; counts: Record<string, number> }>(`${BASE}/faq${qs(p)}`, "자주 묻는 질문을 불러오지 못했습니다.")
export const createFaq = (body: FaqInput) => send<FaqItem>(`${BASE}/faq`, "POST", body, "질문을 등록하지 못했습니다.")
export const updateFaq = (id: number, body: FaqInput) => send<FaqItem>(`${BASE}/faq/${id}`, "PUT", body, "질문을 고치지 못했습니다.")
export const deleteFaq = (id: number) => send<unknown>(`${BASE}/faq/${id}`, "DELETE", undefined, "질문을 지우지 못했습니다.")

// 관리 콘솔 › 포털 운영(TODO-UI-024 2단계) — 여러 건 처리 · FAQ 순서
export type BulkResult = { done: number; missing: number[]; notified: number }
export type NoticeBulkAction = "publish" | "draft" | "pin" | "unpin" | "delete"
export type UseCaseBulkAction = "publish" | "hide" | "delete"
export type FaqBulkAction = "publish" | "unpublish" | "delete"

export const bulkNotices = (ids: number[], action: NoticeBulkAction) =>
  send<BulkResult>(`${BASE}/notices/bulk`, "POST", { ids, action }, "공지를 한꺼번에 바꾸지 못했습니다.")
export const bulkUseCases = (ids: number[], action: UseCaseBulkAction) =>
  send<BulkResult>(`${BASE}/use-cases/bulk`, "POST", { ids, action }, "활용 사례를 한꺼번에 바꾸지 못했습니다.")
export const bulkFaq = (ids: number[], action: FaqBulkAction) =>
  send<BulkResult>(`${BASE}/faq/bulk`, "POST", { ids, action }, "질문을 한꺼번에 바꾸지 못했습니다.")
export const reorderFaq = (ids: number[]) =>
  send<BulkResult>(`${BASE}/faq/reorder`, "POST", { ids }, "질문 순서를 저장하지 못했습니다.")
