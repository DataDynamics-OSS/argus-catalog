/**
 * 데이터 허브(사용자 포털) 메뉴 — 공공데이터포털처럼 가로 메뉴 5개와 펼치는 하위 메뉴(TODO-UI-002).
 *
 * 1단계에서는 데이터 찾기(홈 · 목록 · 상세)만 포털 화면이고, 나머지는 관리 콘솔의 기존 화면으로 보낸다.
 * 아직 없는 기능(데이터 제공 요청 등)은 href 없이 "준비 중"으로 보인다. 자주 묻는 질문은 정보공유 · 이용안내 두 곳에 있다(목업은 이용안내 › 문의하기).
 * 데이터 표준 · 용어집은 데이터를 이해하려고 찾아보는 대상이라 "데이터 찾기"에 둔다(이용안내에서 옮김).
 * AI 검색은 메뉴에서 뺐다 — 대화형 AI 검색 화면을 만들 때 다시 넣는다(TODO-AST-011).
 * menuKey 는 권한 매트릭스의 메뉴 키 — 막힌 메뉴는 숨긴다.
 */

export type HubMenuItem = {
  label: string
  href?: string
  menuKey?: string
  /** 이 메뉴 키 중 하나라도 열려 있으면 보인다(여러 종류를 함께 보여 주는 "전체" 항목) */
  anyMenuKey?: readonly string[]
}

export type HubMenu = {
  key: "find" | "ai" | "req" | "share" | "guide"
  label: string
  href?: string
  items: HubMenuItem[]
}

export const HUB_DATASETS_PATH = "/portal/datasets"
export const HUB_REQUESTS_PATH = "/portal/requests"
/** AI Agent · MCP 서버 포털 상세 */
export const HUB_AGENTS_PATH = "/portal/agents"
export const HUB_MCP_PATH = "/portal/mcp-servers"
/** AI 모델 포털 상세 — MLflow 등록 모델 · OCI 모델 허브 */
export const HUB_MODELS_PATH = "/portal/models"
export const HUB_OCI_MODELS_PATH = "/portal/oci-models"
/** AI 모델·에이전트 목록 — 종류 탭은 ?tab=mlflow|oci|agent|mcp(TODO-UI-006) */
export const HUB_AI_PATH = "/portal/ai"
export const HUB_APIS_PATH = "/portal/apis"
export const HUB_STANDARDS_PATH = "/portal/standards"
export const HUB_GLOSSARY_PATH = "/portal/glossary"
/** 분류 체계로 둘러보기 */
export const HUB_CATEGORIES_PATH = "/portal/categories"
/** 정보공유 — 공지사항 · 활용 사례 · 자주 묻는 질문(TODO-UI-004) */
export const HUB_NOTICES_PATH = "/portal/notices"
export const HUB_USE_CASES_PATH = "/portal/use-cases"
export const HUB_FAQ_PATH = "/portal/faq"
/** 이용안내 — 이용가이드 · 개발자 가이드(TODO-UI-005) */
export const HUB_GUIDE_PATH = "/portal/guide"
export const HUB_DEV_GUIDE_PATH = "/portal/guide/developer"

export const HUB_MENUS: HubMenu[] = [
  {
    key: "find", label: "데이터 찾기", href: HUB_DATASETS_PATH,
    items: [
      { label: "데이터 목록", href: HUB_DATASETS_PATH, menuKey: "datasets" },
      { label: "분류별 둘러보기", href: HUB_CATEGORIES_PATH, menuKey: "datasets" },
      { label: "API 목록", href: HUB_APIS_PATH, menuKey: "apis" },
      { label: "데이터 표준", href: HUB_STANDARDS_PATH, menuKey: "standards" },
      { label: "용어집", href: HUB_GLOSSARY_PATH, menuKey: "glossary" },
    ],
  },
  {
    key: "ai", label: "AI 모델·에이전트", href: HUB_AI_PATH,
    items: [
      { label: "전체", href: HUB_AI_PATH, anyMenuKey: ["models", "oci-hub", "ai-agents", "mcp-servers"] },
      { label: "MLflow 모델", href: `${HUB_AI_PATH}?tab=mlflow`, menuKey: "models" },
      { label: "OCI 모델 허브", href: `${HUB_AI_PATH}?tab=oci`, menuKey: "oci-hub" },
      { label: "AI Agent", href: `${HUB_AI_PATH}?tab=agent`, menuKey: "ai-agents" },
      { label: "MCP Server", href: `${HUB_AI_PATH}?tab=mcp`, menuKey: "mcp-servers" },
    ],
  },
  {
    key: "req", label: "데이터 요청 지원센터", href: `${HUB_REQUESTS_PATH}?tab=provide`,
    items: [
      { label: "데이터 제공 요청", href: `${HUB_REQUESTS_PATH}?tab=provide` },
      { label: "이용(접근 권한) 신청", href: `${HUB_REQUESTS_PATH}?tab=access`, menuKey: "datasets" },
      { label: "오류 신고 · 개선 요청", href: `${HUB_REQUESTS_PATH}?tab=issue` },
      { label: "내 신청 현황", href: "/portal/my/requests" },
      { label: "내 요청 · 신고", href: "/portal/my/tickets" },
    ],
  },
  {
    key: "share", label: "정보공유", href: HUB_NOTICES_PATH,
    items: [
      { label: "공지사항", href: HUB_NOTICES_PATH },
      { label: "활용 사례", href: HUB_USE_CASES_PATH },
      { label: "자주 묻는 질문", href: HUB_FAQ_PATH },
    ],
  },
  {
    key: "guide", label: "이용안내", href: HUB_GUIDE_PATH,
    items: [
      { label: "이용가이드", href: HUB_GUIDE_PATH },
      { label: "개발자 가이드", href: HUB_DEV_GUIDE_PATH },
      { label: "자주 묻는 질문", href: HUB_FAQ_PATH },
    ],
  },
]

/** 권한으로 막힌 하위 메뉴를 뺀 메뉴. 하위 메뉴가 모두 막히면 그 메뉴도 뺀다. */
export function visibleHubMenus(isMenuAllowed: (key: string | null) => boolean): HubMenu[] {
  return HUB_MENUS
    .map((m) => ({
      ...m,
      items: m.items.filter((i) => (i.anyMenuKey ? i.anyMenuKey.some((k) => isMenuAllowed(k)) : !i.menuKey || isMenuAllowed(i.menuKey))),
    }))
    .filter((m) => m.items.length > 0)
    .map((m) => {
      // 대표 링크가 막힌 메뉴를 가리키면 처음 열린 하위 메뉴로 바꾼다
      const allowedHrefs = new Set(m.items.filter((i) => i.href).map((i) => i.href))
      const href = m.href && allowedHrefs.has(m.href) ? m.href : m.items.find((i) => i.href)?.href
      return { ...m, href }
    })
}

/** 경로가 어느 메뉴에 속하는지(활성 표시용). 홈은 null. */
export function activeHubMenu(pathname: string): HubMenu["key"] | null {
  if ([HUB_DATASETS_PATH, HUB_CATEGORIES_PATH, HUB_APIS_PATH, HUB_STANDARDS_PATH, HUB_GLOSSARY_PATH].some((p) => pathname.startsWith(p))) return "find"
  if (pathname.startsWith(HUB_REQUESTS_PATH)) return "req"
  if ([HUB_NOTICES_PATH, HUB_USE_CASES_PATH, HUB_FAQ_PATH].some((p) => pathname.startsWith(p))) return "share"
  if (pathname.startsWith(HUB_GUIDE_PATH)) return "guide"
  if ([HUB_AI_PATH, HUB_AGENTS_PATH, HUB_MCP_PATH, HUB_MODELS_PATH, HUB_OCI_MODELS_PATH].some((p) => pathname.startsWith(p))) return "ai"
  return null
}
