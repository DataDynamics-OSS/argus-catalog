import { describe, expect, it } from "vitest"

import {
  TOURS, WELCOME_TOUR_ID, stepAllowed, tourById, tourMatchesPath, tourMenu, visibleSteps,
  type TourAccess, type TourDef,
} from "./tours"

const all: TourAccess = { canOpenMenu: () => true, canUseFeature: () => true }
const none: TourAccess = { canOpenMenu: () => false, canUseFeature: () => false }

describe("tourMatchesPath", () => {
  it("처음 둘러보기는 대시보드 어느 화면에서나", () => {
    const welcome = tourById(WELCOME_TOUR_ID)!
    expect(tourMatchesPath(welcome, "/console")).toBe(true)
    expect(tourMatchesPath(welcome, "/console/taxonomies")).toBe(true)
    expect(tourMatchesPath(welcome, "/login")).toBe(false)
  })
  it("정적 경로는 끝 슬래시를 무시하고 정확히", () => {
    const ds = tourById("datasets")!
    expect(tourMatchesPath(ds, "/console/datasets")).toBe(true)
    expect(tourMatchesPath(ds, "/console/datasets/")).toBe(true)
    expect(tourMatchesPath(ds, "/console/datasets/12")).toBe(false)
  })
  it("데이터셋 상세는 정규식", () => {
    const detail = tourById("dataset-detail")!
    expect(tourMatchesPath(detail, "/console/datasets/12")).toBe(true)
    expect(tourMatchesPath(detail, "/console/datasets")).toBe(false)
    expect(tourMatchesPath(detail, "/console/datasets/12/edit")).toBe(false)
  })
})

describe("권한 걸러 내기", () => {
  it("메뉴가 막힌 단계 · 기능이 없는 단계는 뺀다", () => {
    const noAlerts: TourAccess = { canOpenMenu: (k) => k !== "alerts", canUseFeature: () => true }
    expect(stepAllowed({ element: '[data-tour="x"]', title: "x", description: "x", menu: "alerts" }, noAlerts)).toBe(false)
    expect(stepAllowed({ element: '[data-tour="x"]', title: "x", description: "x", menu: "alerts" }, all)).toBe(true)
    // 헤더 벨은 내 알림 때문에 누구에게나 보인다(TODO-159) — 알림 메뉴가 없어도 처음 둘러보기에 남는다
    const steps = visibleSteps(tourById(WELCOME_TOUR_ID)!, noAlerts, () => true)
    expect(steps.some((s) => s.element === '[data-tour="alerts"]')).toBe(true)
    expect(steps.at(-1)?.element).toBe('[data-tour="tour"]')
  })
  it("기능 여러 개면 하나만 있어도 보인다", () => {
    const step = tourById("catalogs")!.steps.find((s) => s.element === '[data-tour="catalogs-add"]')!
    expect(stepAllowed(step, { canOpenMenu: () => true, canUseFeature: (k) => k === "datasources.manage" })).toBe(true)
    expect(stepAllowed(step, none)).toBe(false)
  })
  it("화면에 보이지 않는 요소의 단계는 뺀다(요소 없는 안내 창은 남는다)", () => {
    const welcome = tourById(WELCOME_TOUR_ID)!
    const steps = visibleSteps(welcome, all, (sel) => sel !== '[data-tour="menu-search"]')
    expect(steps[0]!.element).toBeUndefined()
    expect(steps.some((s) => s.element === '[data-tour="menu-search"]')).toBe(false)
  })
})

describe("tourMenu", () => {
  it("메뉴가 막힌 투어는 목록에 없다", () => {
    const ids = tourMenu("/console", { canOpenMenu: (k) => k !== "quality-runs", canUseFeature: () => true }).map((e) => e.tour.id)
    expect(ids).not.toContain("quality")
    expect(ids).toContain(WELCOME_TOUR_ID)
  })
  it("지금 화면의 투어가 맨 앞, 처음 둘러보기가 다음", () => {
    const menu = tourMenu("/console/taxonomies", all)
    expect(menu[0]!.tour.id).toBe("taxonomies")
    expect(menu[0]!.here).toBe(true)
    expect(menu[1]!.tour.id).toBe(WELCOME_TOUR_ID)
  })
  it("이동할 주소가 없는 투어는 그 화면에서만", () => {
    const entry = tourMenu("/console", all).find((e) => e.tour.id === "dataset-detail")!
    expect(entry.here).toBe(false)
    expect(entry.canNavigate).toBe(false)
  })
})

describe("투어 정의", () => {
  it("id 가 겹치지 않고, 단계가 하나 이상", () => {
    const ids = TOURS.map((tour: TourDef) => tour.id)
    expect(new Set(ids).size).toBe(ids.length)
    for (const tour of TOURS) expect(tour.steps.length).toBeGreaterThan(0)
  })
  it("다른 화면에서 시작하는 투어는 이동 주소가 그 화면과 맞는다", () => {
    for (const tour of TOURS.filter((x) => x.href)) expect(tourMatchesPath(tour, tour.href!)).toBe(true)
  })
})
