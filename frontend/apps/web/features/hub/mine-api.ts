/**
 * 마이페이지 API — 관심 데이터 · 내가 소유한 데이터(/api/v1/hub/me, TODO-UI-008).
 */

import { authFetch, throwOnError } from "@/features/auth/auth-fetch"

const BASE = "/api/v1/hub/me"

export type FavoriteType = "dataset" | "api" | "model" | "agent"

export type FavoriteItem = {
  target_type: FavoriteType
  target_key: string
  name: string
  description: string | null
  updated_at: string | null
  created_at: string | null
}

export type OwnedDataset = {
  id: number
  name: string
  display_name: string | null
  datasource_type: string
  updated_at: string | null
  quality_score: number | null
  quality_failed: number
  ai_ready: boolean
  holders: number
  rating_avg: number | null
  rating_count: number
  open_reports: number
  week_requests: number
}

async function json<T>(res: Response, fallback: string): Promise<T> {
  if (!res.ok) await throwOnError(res, fallback)
  return res.json()
}

const target = (kind: FavoriteType, key: string | number) => `${BASE}/favorites/${kind}/${encodeURIComponent(String(key))}`

export async function fetchFavorites(): Promise<FavoriteItem[]> {
  return json(await authFetch(`${BASE}/favorites`), "관심 데이터를 불러오지 못했습니다.")
}

export async function fetchFavoriteState(kind: FavoriteType, key: string | number): Promise<boolean> {
  return (await json<{ favorite: boolean }>(await authFetch(target(kind, key)), "관심 데이터 여부를 확인하지 못했습니다.")).favorite
}

/** 담기 · 빼기 — 바뀐 상태를 돌려준다. */
export async function setFavorite(kind: FavoriteType, key: string | number, on: boolean): Promise<boolean> {
  const res = await authFetch(target(kind, key), { method: on ? "PUT" : "DELETE" })
  return (await json<{ favorite: boolean }>(res, on ? "관심 데이터에 담지 못했습니다." : "관심 데이터에서 빼지 못했습니다.")).favorite
}

export async function fetchOwnedDatasets(): Promise<{ items: OwnedDataset[]; total: number }> {
  return json(await authFetch(`${BASE}/datasets`), "내가 소유한 데이터를 불러오지 못했습니다.")
}

export async function fetchOwnedCount(): Promise<number> {
  return (await json<{ count: number }>(await authFetch(`${BASE}/datasets/count`), "소유 데이터 수를 확인하지 못했습니다.")).count
}

export type ProfileInput = { first_name?: string; last_name?: string; phone_number?: string }

/** 본인 이름 · 연락처 수정(로컬 인증만 — Keycloak 은 서버가 400). 바뀐 사용자 정보를 돌려준다. */
export async function updateMyProfile(body: ProfileInput): Promise<import("@/features/auth/api").UserInfo> {
  const res = await authFetch("/api/v1/auth/me", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
  return json(res, "회원 정보를 저장하지 못했습니다.")
}
