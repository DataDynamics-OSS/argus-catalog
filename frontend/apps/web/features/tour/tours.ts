// 기능별 화면 투어 정의와 고르는 규칙 (TODO-UI-001). React · driver.js 없이 테스트할 수 있게 따로 둔다.
//
// - 투어는 화면(path)마다 있고, 헤더의 Tour 아이콘에서 고른다. "처음 둘러보기"는 어느 화면에서나 시작하고
//   첫 로그인 때 자동으로 뜬다(마지막 단계가 Tour 아이콘을 알려 준다).
// - 단계는 화면 요소의 `data-tour` 속성으로 가리킨다. 메뉴 · 기능 권한이 없거나 화면에 보이지 않는 요소의 단계는 건너뛴다.

export type TourSide = "top" | "right" | "bottom" | "left"
export type TourAlign = "start" | "center" | "end"

export interface TourStep {
  /** 가리킬 요소(CSS 선택자). 없으면 화면 가운데 안내 창 */
  element?: string
  title: string
  description: string
  side?: TourSide
  align?: TourAlign
  /** 이 메뉴를 열 수 있어야 보이는 단계 */
  menu?: string
  /** 이 기능(여러 개면 그중 하나)을 쓸 수 있어야 보이는 단계 */
  feature?: string | string[]
}

export interface TourDef {
  id: string
  title: string
  /** 투어 목록에 보이는 한 줄 설명 */
  summary: string
  /** 시작할 수 있는 화면. "*" 는 어느 대시보드 화면이든 */
  path: "*" | string | RegExp
  /** 다른 화면에서 고르면 이동할 주소. 없으면 그 화면에서만 시작한다(예: 데이터셋 상세) */
  href?: string
  /** href 가 없을 때 목록에 보일 안내 */
  startHint?: string
  /** 이 투어 자체를 보려면 열 수 있어야 하는 메뉴 */
  menu?: string
  /** 시작 전에 화면에 나타날 때까지 기다릴 요소(데이터를 불러오는 화면) */
  anchor?: string
  steps: TourStep[]
}

export const WELCOME_TOUR_ID = "welcome"

const t = (key: string) => `[data-tour="${key}"]`
/** Radix 탭 — 탭 목록 안에서 값으로 고른다(트리거 id 가 `…-trigger-<값>`). */
const tab = (list: string, value: string) => `${t(list)} [role="tab"][id$="-trigger-${value}"]`

export const TOURS: TourDef[] = [
  {
    id: WELCOME_TOUR_ID,
    title: "처음 둘러보기",
    summary: "메뉴 · 검색 · 알림 · 도움말 위치",
    path: "*",
    anchor: t("sidebar-nav"),
    steps: [
      {
        title: "Argus Catalog 에 오신 것을 환영합니다",
        description: "회사의 데이터 · AI 자산을 한곳에서 찾고 관리하는 카탈로그입니다. 자주 쓰는 위치를 짧게 안내합니다.",
      },
      {
        element: t("sidebar-nav"),
        title: "메뉴",
        description: "데이터 카탈로그 · AI 카탈로그 · API 카탈로그 · 거버넌스 메뉴가 그룹으로 모여 있습니다. 그룹 이름을 눌러 접고 펼칩니다. 권한이 있는 메뉴만 보입니다.",
        side: "right",
      },
      {
        element: t("menu-search"),
        title: "메뉴 검색",
        description: "메뉴 이름 일부를 입력해 바로 찾습니다. Ctrl + / 로도 열립니다.",
        side: "right",
      },
      {
        element: t("header-search"),
        title: "통합 검색",
        description: "이름 · 설명 · 의미로 데이터셋, 용어, API, AI Agent 를 함께 찾습니다. 키워드와 의미(임베딩) 검색을 섞어 씁니다.",
        side: "bottom",
      },
      {
        element: t("alerts"),
        title: "알림",
        description: "누군가 댓글에서 나를 @언급하거나 내가 받는 알림(스키마 변경 · 품질 실패 · 신고 처리 결과 등)이 생기면 ‘내 알림’ 에 쌓입니다. 알림 메뉴 권한이 있으면 열린 알림 전체도 여기서 봅니다.",
        side: "bottom",
      },
      {
        element: t("help"),
        title: "도움말",
        description: "지금 보고 있는 화면의 사용자 매뉴얼을 새 창으로 엽니다. F1 키로도 열립니다.",
        side: "bottom",
        align: "end",
      },
      {
        element: t("user-menu"),
        title: "내 계정",
        description: "계정 설정과 로그아웃은 여기에 있습니다.",
        side: "right",
        align: "end",
      },
      {
        element: t("tour"),
        title: "기능별 투어",
        description: "데이터셋 · 데이터 소스 · 분류 체계 등 화면마다 투어가 있습니다. 이 아이콘을 눌러 지금 화면이나 다른 화면의 투어를 언제든 다시 볼 수 있습니다.",
        side: "bottom",
        align: "end",
      },
    ],
  },
  {
    id: "datasets",
    title: "데이터셋 목록",
    summary: "찾기 · 필터 · 보기 전환 · 등록",
    path: "/console/datasets",
    href: "/console/datasets",
    menu: "datasets",
    anchor: t("datasets-toolbar"),
    steps: [
      {
        element: t("datasets-filters"),
        title: "조직 · 시스템",
        description: "데이터 소스가 속한 조직과 시스템으로 목록을 좁힙니다.",
        side: "bottom",
        align: "start",
      },
      {
        element: t("datasets-toolbar"),
        title: "검색과 필터",
        description: "이름으로 찾고, 데이터 소스 · 환경 · 상태 · 태그로 거릅니다. 조건은 주소에 남아 그대로 공유할 수 있습니다.",
        side: "bottom",
        align: "start",
      },
      {
        element: t("datasets-view-toggle"),
        title: "표 · 카드 보기",
        description: "목록을 표로 볼지 카드로 볼지 고릅니다.",
        side: "bottom",
        align: "end",
      },
      {
        element: t("datasets-add"),
        title: "데이터셋 등록",
        description: "데이터 소스 없이 데이터셋을 직접 등록하거나 Excel 로 한꺼번에 등록합니다. 수집되는 데이터셋은 데이터 소스의 메타데이터 수집으로 들어옵니다.",
        side: "bottom",
        align: "end",
        feature: "datasets.create",
      },
      {
        element: t("datasets-results"),
        title: "데이터셋 열기",
        description: "이름을 누르면 스키마 · 리니지 · 품질 · AI-Ready 를 볼 수 있는 상세 화면으로 갑니다. 상세 화면에도 투어가 있습니다.",
        side: "top",
        align: "start",
      },
    ],
  },
  {
    id: "dataset-detail",
    title: "데이터셋 상세",
    summary: "개요 · 스키마 · 품질 · AI-Ready · 리니지",
    path: /^\/console\/datasets\/[^/]+\/?$/,
    startHint: "데이터셋 상세 화면에서 시작합니다",
    menu: "datasets",
    anchor: t("dataset-tabs"),
    steps: [
      {
        element: t("dataset-header"),
        title: "데이터셋 요약",
        description: "이름 · 상태 · 환경과 경로가 보입니다. 오른쪽 ⋯ 메뉴에서 편집 · 삭제 같은 작업을 합니다.",
        side: "bottom",
        align: "start",
      },
      {
        element: t("dataset-tabs"),
        title: "탭",
        description: "개요 · 메타데이터 · 스키마 · 품질 · AI-Ready · 댓글 등 정보가 탭으로 나뉘어 있습니다.",
        side: "bottom",
        align: "start",
      },
      {
        element: tab("dataset-tabs", "schema"),
        title: "스키마",
        description: "컬럼 · 타입 · 설명을 봅니다. 권한이 있으면 컬럼 설명 · 단위 · 산정기준을 고칩니다.",
        side: "bottom",
      },
      {
        element: tab("dataset-tabs", "quality"),
        title: "품질",
        description: "품질 점수와 규칙별 결과를 봅니다. 규칙을 더하고 진단을 실행할 수 있습니다.",
        side: "bottom",
      },
      {
        element: tab("dataset-tabs", "ai-ready"),
        title: "AI-Ready",
        description: "공공데이터 AI 친화 가이드라인 체크리스트를 자동으로 판정하고 충족률을 보여 줍니다.",
        side: "bottom",
      },
      {
        element: tab("dataset-tabs", "comments"),
        title: "댓글 · 오류 신고",
        description: "질문을 남기거나 데이터 오류를 신고합니다. 소유자에게 알림이 갑니다.",
        side: "bottom",
      },
      {
        element: t("dataset-more-tabs"),
        title: "더보기",
        description: "리니지 · 관계 · ER 다이어그램 · Avro · 적재 코드 · 변경 이력은 여기에 있습니다.",
        side: "bottom",
        align: "end",
      },
    ],
  },
  {
    id: "datasources",
    title: "데이터 소스",
    summary: "조직 트리 · 데이터 소스 추가 · 수집",
    path: "/console/datasources",
    href: "/console/datasources",
    menu: "datasources",
    anchor: t("datasources-tree"),
    steps: [
      {
        element: t("datasources-tree"),
        title: "조직 · 시스템 · 데이터 소스",
        description: "데이터 소스가 조직 → 시스템 아래 트리로 정리됩니다. 행의 ⋯ 메뉴나 우클릭으로 하위 항목을 추가 · 편집합니다.",
        side: "right",
      },
      {
        element: t("datasources-add"),
        title: "데이터 소스 추가",
        description: "MySQL · PostgreSQL · Oracle · Hive · Trino 등 데이터 소스를 등록하고 연결을 시험합니다.",
        side: "bottom",
        align: "end",
        feature: "datasources.manage",
      },
      {
        element: t("datasources-detail"),
        title: "상세",
        description: "트리에서 데이터 소스를 고르면 기본 정보 · 카탈로그 연결 · 메타데이터 수집 · ER 다이어그램을 봅니다.",
        side: "left",
      },
    ],
  },
  {
    id: "taxonomies",
    title: "분류 체계",
    summary: "분류 트리 · 데이터셋 끌어 놓기",
    path: "/console/taxonomies",
    href: "/console/taxonomies",
    menu: "taxonomies",
    anchor: t("taxonomy-toolbar"),
    steps: [
      {
        element: t("taxonomy-toolbar"),
        title: "분류체계 고르기",
        description: "업무 도메인 · 데이터 유형처럼 기준이 다른 분류체계를 여러 개 둘 수 있습니다. 여기서 고르거나 새로 만듭니다.",
        side: "bottom",
        align: "start",
      },
      {
        element: t("taxonomy-tree"),
        title: "분류 트리",
        description: "분류를 누르면 그 분류의 데이터셋이 오른쪽에 보입니다. 우클릭이나 ⋯ 메뉴로 하위 분류를 더하고, 끌어서 순서를 바꿉니다.",
        side: "right",
      },
      {
        element: t("taxonomy-datasets"),
        title: "데이터셋 매핑",
        description: "데이터셋을 여러 개 골라 왼쪽 분류로 끌어 놓으면 매핑됩니다(Ctrl 을 누르면 복사). 분류를 고르면 데이터셋 등록 · 매핑 단추도 나옵니다.",
        side: "left",
        feature: "taxonomies.map",
      },
    ],
  },
  {
    id: "quality",
    title: "데이터 품질",
    summary: "실행 현황 · 지표 · 진단 작업 · 리포트",
    path: "/console/quality-runs",
    href: "/console/quality-runs",
    menu: "quality-runs",
    anchor: t("quality-tabs"),
    steps: [
      {
        element: tab("quality-tabs", "runs"),
        title: "실행 현황",
        description: "지금 돌고 있거나 끝난 품질 진단을 봅니다. 실행을 취소하거나 다시 실행합니다.",
        side: "bottom",
        align: "start",
      },
      {
        element: tab("quality-tabs", "definitions"),
        title: "품질 지표",
        description: "공공데이터 품질관리 지침 · AI-Ready 기준의 지표와 컬럼 할당을 관리합니다.",
        side: "bottom",
      },
      {
        element: tab("quality-tabs", "jobs"),
        title: "품질 진단 작업",
        description: "데이터셋 · 지표 단위로 진단 작업을 만들고 매시간 · 매일 · 매주 · 매월 주기로 돌립니다.",
        side: "bottom",
      },
      {
        element: tab("quality-tabs", "history"),
        title: "작업 이력",
        description: "진단 작업이 언제 돌았고 결과가 어땠는지 봅니다.",
        side: "bottom",
      },
      {
        element: tab("quality-tabs", "report"),
        title: "리포트",
        description: "오류율과 진단 기준 · 지표 · 규칙별 결과를 보고 PDF · 엑셀로 내려받습니다.",
        side: "bottom",
      },
    ],
  },
  {
    id: "catalogs",
    title: "카탈로그",
    summary: "카탈로그 목록 · 직접 등록 · 원천 매핑",
    path: "/console/catalogs",
    href: "/console/catalogs",
    menu: "catalogs",
    anchor: t("catalogs-list"),
    steps: [
      {
        element: t("catalogs-list"),
        title: "카탈로그 목록",
        description: "데이터 소스를 등록하면 생기는 카탈로그와, 데이터 소스 없이 직접 등록한 카탈로그가 함께 보입니다.",
        side: "right",
      },
      {
        element: t("catalogs-add"),
        title: "카탈로그 등록",
        description: "엑셀로 관리하는 자료처럼 자동 수집할 수 없는 데이터셋을 담을 카탈로그를 직접 만듭니다.",
        side: "bottom",
        align: "end",
        feature: ["catalogs.manage", "datasources.manage"],
      },
      {
        element: t("catalogs-detail"),
        title: "카탈로그 상세",
        description: "카탈로그를 고르면 개요 · 데이터셋 · 데이터 소스 연결을 봅니다. 수동 데이터셋은 여기서 실제 테이블에 원천 매핑합니다.",
        side: "left",
      },
    ],
  },
]

/** 권한 판정 — 화면과 같은 기준(관리자는 모두, 관리 메뉴는 위임 기능, 그 밖은 차단 목록). */
export interface TourAccess {
  canOpenMenu: (menuKey: string) => boolean
  canUseFeature: (featureKey: string) => boolean
}

export function tourMatchesPath(tour: TourDef, pathname: string): boolean {
  if (tour.path === "*") return pathname.startsWith("/console")
  if (tour.path instanceof RegExp) return tour.path.test(pathname)
  return pathname.replace(/\/+$/, "") === tour.path
}

export function tourAllowed(tour: TourDef, access: TourAccess): boolean {
  return !tour.menu || access.canOpenMenu(tour.menu)
}

export function stepAllowed(step: TourStep, access: TourAccess): boolean {
  if (step.menu && !access.canOpenMenu(step.menu)) return false
  if (step.feature) {
    const keys = Array.isArray(step.feature) ? step.feature : [step.feature]
    if (!keys.some((k) => access.canUseFeature(k))) return false
  }
  return true
}

/** 실제로 보여 줄 단계 — 권한이 없거나 화면에 보이지 않는 요소의 단계를 뺀다. */
export function visibleSteps(
  tour: TourDef,
  access: TourAccess,
  isShown: (selector: string) => boolean,
): TourStep[] {
  return tour.steps.filter((s) => stepAllowed(s, access) && (!s.element || isShown(s.element)))
}

export interface TourMenuEntry {
  tour: TourDef
  /** 지금 화면에서 바로 시작할 수 있음 */
  here: boolean
  /** 다른 화면으로 이동해 시작할 수 있음 */
  canNavigate: boolean
}

/** Tour 아이콘 목록 — 권한 있는 투어만, 지금 화면에서 시작할 수 있는 것을 앞에. */
export function tourMenu(pathname: string, access: TourAccess, tours: TourDef[] = TOURS): TourMenuEntry[] {
  const entries = tours
    .filter((tour) => tourAllowed(tour, access))
    .map((tour) => ({ tour, here: tourMatchesPath(tour, pathname), canNavigate: !!tour.href }))
  const rank = (e: TourMenuEntry) => (e.tour.id === WELCOME_TOUR_ID ? 1 : e.here ? 0 : 2)
  return entries.sort((a, b) => rank(a) - rank(b))
}

export function tourById(id: string, tours: TourDef[] = TOURS): TourDef | undefined {
  return tours.find((tour) => tour.id === id)
}
