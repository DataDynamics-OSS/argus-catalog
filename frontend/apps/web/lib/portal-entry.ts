/**
 * 화면 영역과 첫 화면(TODO-UI-025).
 *
 * - 사용자 포털 `/portal/*`: 찾아보기 · 이용 신청 · 내 활동 · 공지/FAQ/활용 사례 열람. 로그인한 모든 사용자.
 * - 관리 콘솔 `/console/*`: 등록 · 수정 · 운영 · 설정. 메뉴 권한이 있는 사용자.
 *
 * 첫 화면
 * - 주소창의 `/` 는 누구든 `/portal` 로 보낸다(next.config.mjs 의 서버 리다이렉트).
 * - 로그인 직후 돌아갈 주소(`?next=`)가 없으면 관리자(`is_admin`)는 관리 콘솔, 그 밖은 사용자 포털.
 *   콘솔 메뉴 권한만 있는 사용자(데이터 오너 등)는 포털에서 시작해 헤더의 "관리 콘솔" 링크로 넘어간다.
 */

export const PORTAL_PATH = "/portal"
export const CONSOLE_PATH = "/console"

/** 로그인 직후 기본 화면 — 관리자는 관리 콘솔, 그 밖은 사용자 포털. */
export function landingPath(isAdmin: boolean | null | undefined): string {
  return isAdmin ? CONSOLE_PATH : PORTAL_PATH
}
