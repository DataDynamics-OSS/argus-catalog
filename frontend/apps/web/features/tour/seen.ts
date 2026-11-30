// 본 투어 기억 — 브라우저(localStorage)에 사용자별로. 다른 PC · 브라우저에서는 처음 둘러보기가 한 번 더 뜰 수 있다(TODO-UI-001).
// 저장소를 쓸 수 없는 환경(사생활 보호 창 등)에서는 기억하지 못할 뿐 화면은 그대로 동작한다.

const KEY_PREFIX = "argus-tour-seen-v1:"
const PENDING_KEY = "argus-tour-pending"

function read(username: string): string[] {
  try {
    const raw = window.localStorage.getItem(KEY_PREFIX + username)
    const parsed: unknown = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === "string") : []
  } catch {
    return []
  }
}

export function hasSeenTour(username: string, tourId: string): boolean {
  return read(username).includes(tourId)
}

export function markTourSeen(username: string, tourId: string): void {
  try {
    const seen = read(username)
    if (!seen.includes(tourId)) window.localStorage.setItem(KEY_PREFIX + username, JSON.stringify([...seen, tourId]))
  } catch {
    // 기억하지 못해도 투어는 끝난다
  }
}

/** 다른 화면의 투어를 고르면 이동한 뒤 시작한다 — 이동하는 동안 고른 투어를 탭 안에 잠깐 둔다. */
export function setPendingTour(tourId: string): void {
  try { window.sessionStorage.setItem(PENDING_KEY, tourId) } catch { /* 이동 뒤 자동 시작만 빠진다 */ }
}

export function takePendingTour(): string | null {
  try {
    const id = window.sessionStorage.getItem(PENDING_KEY)
    if (id) window.sessionStorage.removeItem(PENDING_KEY)
    return id
  } catch {
    return null
  }
}

export function peekPendingTour(): string | null {
  try { return window.sessionStorage.getItem(PENDING_KEY) } catch { return null }
}
