/**
 * 알림 링크를 지금 보고 있는 화면 영역에 맞춘다(TODO-UI-027).
 *
 * 백엔드는 알림을 만들 때 링크 하나만 저장한다(예: 이용 신청 결재 → `/portal/my/data?tab=requests`).
 * 결재함은 관리 콘솔(`/console/my-approvals`)과 사용자 포털(마이페이지 "내 데이터 관리")에 모두 있으므로,
 * 결재 링크는 알림을 연 영역의 결재함으로 보낸다. 그 밖의 링크는 그대로 둔다.
 */

export type Area = "console" | "portal"

const CONSOLE_INBOX = "/console/my-approvals"
const PORTAL_DATA = "/portal/my/data"

/** 결재 대기 화면을 가리키는 포털 링크(`?tab=requests` · `?tab=changes`)인지. */
function portalApprovalTab(link: string): string | null {
  const [path, query = ""] = link.split("?", 2)
  if (path !== PORTAL_DATA) return null
  const tab = new URLSearchParams(query).get("tab")
  return tab === "requests" || tab === "changes" ? tab : null
}

export function linkForArea(link: string, area: Area): string {
  if (area === "console") {
    return portalApprovalTab(link) ? CONSOLE_INBOX : link
  }
  const [path] = link.split(/[?#]/, 1)
  return path === CONSOLE_INBOX ? PORTAL_DATA : link
}
