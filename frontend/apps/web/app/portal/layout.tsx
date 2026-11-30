import type { Metadata } from "next"

import { AuthGuardWrapper } from "@/components/auth-guard-wrapper"
import { NavigationTracker } from "@/components/navigation-tracker"
import { HubHeader } from "@/features/hub/hub-header"
import { HubLinksProvider } from "@/features/hub/hub-links"
import { HubTheme } from "@/features/hub/hub-theme"
import { MaintBanner } from "@/features/hub/maint-banner"
import { PermissionProvider } from "@/features/permissions/use-permissions"
import { portalTitle } from "@/lib/branding-server"

import "./hub-theme.css"

// 포털 화면은 요청마다 그린다 — 정적으로 미리 그린 화면(○)을 조건이 붙은 주소(`?q=…`)로 처음 열면 같은 화면의
// 다른 조건으로 옮기는 router.push 가 처음 주소로 되돌아간다(Next.js 16.2, DEF-UI-004). 관리 콘솔은 cookies() 로 이미 동적이다.
export const dynamic = "force-dynamic"

// 브라우저 탭 제목 = 설정 > 브랜드 · 화면 표시의 포털 이름(TODO-UI-012) — 관리 콘솔(제품명)과 탭에서 구분된다
export async function generateMetadata(): Promise<Metadata> {
  return { title: await portalTitle() }
}

/**
 * 사용자 포털 틀 — 관리 콘솔(/console)의 사이드바 대신 가로 메뉴 헤더(TODO-UI-002). 푸터는 두지 않는다(2026-11-23 사용자 결정).
 * 로그인이 필요하고, 메뉴 권한은 관리 콘솔과 같은 권한 매트릭스를 따른다.
 */
export default function HubLayout({ children }: { children: React.ReactNode }) {
  return (
    <AuthGuardWrapper>
      <PermissionProvider>
        <HubTheme />
        <div className="min-h-svh bg-white font-sans text-[#1e2124]">
          <HubHeader />
          <MaintBanner />
          <main id="contents" className="pb-16"><HubLinksProvider>{children}</HubLinksProvider></main>
        </div>
        <NavigationTracker />
      </PermissionProvider>
    </AuthGuardWrapper>
  )
}
