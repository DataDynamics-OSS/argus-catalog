import { describe, expect, it } from "vitest"

import {
  erdCanvasHeight,
  fitZoom,
  layoutErd,
  levelByParents,
  nodeHeight,
  type ErdData,
  type ErdRelation,
  type ErdTable,
} from "./erd-layout"

// Sakila 와 같은 모양 — 테이블 · 뷰 23개, 다른 테이블과 참조로 이어진 11개 · 참조 없는 12개(TODO-166)
const SAKILA: [string, number][] = [
  ["actor", 4], ["address", 8], ["category", 3], ["city", 4], ["country", 3], ["customer", 9],
  ["film", 13], ["film_actor", 3], ["film_category", 3], ["film_text", 3], ["inventory", 4],
  ["language", 3], ["payment", 7], ["rental", 7], ["staff", 11], ["store", 4],
  ["actor_info", 4], ["customer_list", 9], ["film_list", 8], ["nicer_but_slower_film_list", 8],
  ["sales_by_film_category", 2], ["sales_by_store", 3], ["staff_list", 8],
]
const FKS: [string, string][] = [
  ["payment", "customer"], ["payment", "rental"], ["payment", "staff"],
  ["rental", "inventory"], ["rental", "customer"], ["rental", "staff"],
  ["inventory", "film"], ["inventory", "store"], ["film", "language"],
  ["customer", "store"], ["customer", "address"], ["staff", "store"], ["staff", "address"],
  ["store", "address"], ["address", "city"], ["city", "country"],
]

function table(id: number, name: string, cols: number): ErdTable {
  return {
    dataset_id: id, name, full_name: `sakila.${name}`, quality_status: null, is_center: false,
    columns: Array.from({ length: cols }, (_, i) => ({
      name: `c${i}`, type: "int", nullable: false, is_pk: i === 0, is_unique: false, fk_to: null,
    })),
  }
}

function sakila(): ErdData {
  const tables = SAKILA.map(([name, cols], i) => table(i + 1, name, cols))
  const id = (n: string) => tables.find((t) => t.name === n)!.dataset_id
  const relations: ErdRelation[] = FKS.map(([s, t]) => ({
    source_dataset_id: id(s), source_columns: [`${t}_id`], target_dataset_id: id(t), target_columns: [`${t}_id`],
    constraint_name: null, cardinality: "N:1", origin: "DDL",
  }))
  return { tables, relations }
}

/** 예전 배치(참조 없는 테이블도 레벨 0 열에 함께 쌓음)의 범위 — 비교 기준 */
function oldBounds(data: ErdData) {
  const none = new Set<number>()
  const levels = levelByParents(data)
  const maxLv = Math.max(0, ...levels.values())
  const colH = new Map<number, number>()
  for (const t of data.tables) {
    const lv = levels.get(t.dataset_id) ?? 0
    colH.set(lv, (colH.get(lv) ?? 0) + nodeHeight(t, none) + 28)
  }
  return { width: maxLv * 340 + 260, height: Math.max(...colH.values()) - 28 }
}

const VIEWPORT = { width: 1300, height: 760 }

describe("layoutErd — 데이터 소스 전체(Sakila)", () => {
  const data = sakila()
  const layout = layoutErd(data, new Set(), VIEWPORT)
  const pos = new Map(layout.nodes.map((n) => [n.data.name as string, n.position]))
  const isolatedNames = ["actor", "category", "film_actor", "film_category", "film_text", "actor_info",
    "customer_list", "film_list", "nicer_but_slower_film_list", "sales_by_film_category", "sales_by_store", "staff_list"]

  it("23개 모두 배치하고 겹치지 않는다", () => {
    expect(layout.nodes).toHaveLength(23)
    const none = new Set<number>()
    const rects = layout.nodes.map((n) => {
      const t = data.tables.find((x) => String(x.dataset_id) === n.id)!
      return { x: n.position.x, y: n.position.y, h: nodeHeight(t, none) }
    })
    for (let i = 0; i < rects.length; i++) {
      for (let j = i + 1; j < rects.length; j++) {
        const a = rects[i]!, b = rects[j]!
        const sameCol = Math.abs(a.x - b.x) < 260
        const overlapY = a.y < b.y + b.h && b.y < a.y + a.h
        expect(sameCol && overlapY).toBe(false)
      }
    }
  })

  it("참조 없는 12개는 한 열이 아니라 여러 열(격자)로", () => {
    const xs = new Set(isolatedNames.map((n) => pos.get(n)!.x))
    expect(xs.size).toBeGreaterThan(1)
    // 참조로 이어진 테이블은 예전처럼 레벨 열 — 부모(country)가 자식(payment)보다 오른쪽
    expect(pos.get("country")!.x).toBeGreaterThan(pos.get("payment")!.x)
  })

  it("처음 배율이 예전(한 열)보다 크게 오르고 전체 크기가 화면 비율에 가까워진다", () => {
    const before = fitZoom(oldBounds(data), VIEWPORT)
    expect(before).toBeLessThan(0.3) // 예전 ≈ 0.25 (화면 1300×760)
    expect(layout.zoom).toBeGreaterThan(before * 1.8) // 이제 ≈ 0.49
    expect(layout.zoom).toBeGreaterThanOrEqual(0.45)
    // 예전 다이어그램은 세로로 길었다 — 이제 세로가 예전보다 짧다
    expect(layout.bounds.height).toBeLessThan(oldBounds(data).height)
  })

  it("기본 화면 크기로도 배율이 오른다", () => {
    const d = layoutErd(data, new Set())
    expect(d.zoom).toBeGreaterThan(fitZoom(oldBounds(data), { width: 1100, height: 720 }))
  })
})

describe("layoutErd — 경계 경우", () => {
  it("참조가 하나도 없으면 격자만 — 화면에 맞는 열 수", () => {
    const tables = Array.from({ length: 12 }, (_, i) => table(i + 1, `t${String(i).padStart(2, "0")}`, 6))
    const l = layoutErd({ tables, relations: [] }, new Set(), VIEWPORT)
    const cols = new Set(l.nodes.map((n) => n.position.x)).size
    expect(cols).toBeGreaterThan(2)
    expect(l.nodes).toHaveLength(12)
  })

  it("참조 없는 테이블이 없으면 레벨 배치 그대로", () => {
    const data = sakila()
    const linked = new Set(FKS.flat())
    const only = { tables: data.tables.filter((t) => linked.has(t.name)), relations: data.relations }
    const l = layoutErd(only, new Set(), VIEWPORT)
    expect(l.nodes).toHaveLength(11)
    expect(Math.max(...l.nodes.map((n) => n.position.x))).toBe(levelByParents(only).get(only.tables.find((t) => t.name === "payment")!.dataset_id)! * 340)
  })

  it("데이터셋 중심 모드는 자식 왼쪽 · 중심 · 부모 오른쪽", () => {
    const data = sakila()
    const rental = data.tables.find((t) => t.name === "rental")!
    rental.is_center = true
    const l = layoutErd(data, new Set(), VIEWPORT)
    const pos = new Map(l.nodes.map((n) => [n.data.name as string, n.position.x]))
    expect(pos.get("payment")).toBe(0)
    expect(pos.get("rental")).toBe(380)
    expect(pos.get("inventory")).toBe(760)
    expect(pos.has("actor")).toBe(false) // 관계 없는 테이블은 그리지 않음
  })
})

describe("fitZoom · erdCanvasHeight", () => {
  it("React Flow fitView 와 같은 셈, 상한 · 하한", () => {
    expect(fitZoom({ width: 1000, height: 500 }, { width: 1150, height: 1150 })).toBeCloseTo(1, 5)
    expect(fitZoom({ width: 2000, height: 500 }, { width: 1150, height: 1150 })).toBeCloseTo(0.5, 5)
    expect(fitZoom({ width: 100000, height: 10 }, { width: 1000, height: 1000 })).toBe(0.1)
    expect(fitZoom({ width: 10, height: 10 }, { width: 1000, height: 1000 })).toBe(1)
  })

  it("상세 영역의 남은 높이를 채우고, 너무 작으면 최소 높이", () => {
    expect(erdCanvasHeight(1000, 220, 16)).toBe(764)
    expect(erdCanvasHeight(600, 220, 16)).toBe(480)
  })
})
