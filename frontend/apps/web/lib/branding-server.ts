/**
 * 브라우저 탭 제목(TODO-147) — 서버에서 설정 > 브랜드 · 화면 표시의 제품명 · 포털 이름을 읽는다.
 * 루트 레이아웃 `generateMetadata` 는 제품명, 사용자 포털(/portal) 레이아웃은 포털 이름(TODO-UI-012)을 쓴다.
 * 30초마다 다시 읽고, 백엔드가 없으면(빌드 때 등) 기본값.
 */
const API_BASE_URL = process.env.API_BASE_URL || "http://localhost:4600"
export const DEFAULT_TITLE = "Argus Catalog"
export const DEFAULT_PORTAL_TITLE = "데이터·AI 카탈로그 포털"

async function publicBranding(): Promise<{ title?: string; portal_title?: string }> {
  try {
    const res = await fetch(`${API_BASE_URL}/api/v1/settings/branding/public`, {
      next: { revalidate: 30 },
      signal: AbortSignal.timeout(2000),
    })
    return res.ok ? await res.json() : {}
  } catch {
    return {}
  }
}

export async function brandTitle(): Promise<string> {
  return (await publicBranding()).title?.trim() || DEFAULT_TITLE
}

export async function portalTitle(): Promise<string> {
  return (await publicBranding()).portal_title?.trim() || DEFAULT_PORTAL_TITLE
}
