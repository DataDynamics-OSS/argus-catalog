// ER 다이어그램 배치 — 화면(React Flow)과 떼어 낸 순수 함수(TODO-166).
// 데이터셋 중심: 자식(이 테이블을 참조) 왼쪽 / 중심 가운데 / 부모(참조 대상) 오른쪽.
// 데이터 소스 전체: 참조가 있는 테이블은 부모 방향 레벨로 열을 나누고(자식 왼쪽, 루트 부모 오른쪽),
// 참조가 없는 테이블은 따로 격자로 모아 다이어그램 옆이나 아래에 둔다 — 한 열에 길게 쌓이면
// 화면 맞춤 배율이 크게 떨어진다(Sakila 23개 중 12개가 참조 없음 → 예전 처음 배율 약 0.27).

import type { Node } from "@xyflow/react"

export type ErdColumn = {
  name: string; type: string; nullable: boolean
  is_pk: boolean; is_unique: boolean; fk_to: string | null
}
export type ErdTable = {
  dataset_id: number; name: string; full_name: string
  quality_status: string | null; is_center: boolean; columns: ErdColumn[]
}
export type ErdRelation = {
  source_dataset_id: number; source_columns: string[]
  target_dataset_id: number; target_columns: string[]
  constraint_name: string | null; cardinality: string; origin: string
}
export type ErdData = { tables: ErdTable[]; relations: ErdRelation[] }

export type Size = { width: number; height: number }
export type Bounds = { x: number; y: number; width: number; height: number }

export const MAX_VISIBLE_COLUMNS = 10
// 화면 맞춤이 줄일 수 있는 최소 배율 — 테이블 수십 개짜리 데이터 소스도 한 화면에 들어오게
export const MIN_ZOOM = 0.1
export const FIT_PADDING = 0.15

/** 노드 폭 어림값 — 노드는 최소 220px 이고 컬럼 이름 · 형식에 따라 조금 넓어진다 */
const NODE_W = 260
/** 열 간격(노드 왼쪽 끝 사이) */
const COL_PITCH = 340
/** 같은 열에서 노드 사이 세로 틈 */
const ROW_GAP = 28
/** 참조가 있는 묶음과 참조 없는 격자 사이 틈 */
const GROUP_GAP = 120

/** 첫 화면 크기를 모를 때 쓰는 어림값 */
export const DEFAULT_VIEWPORT: Size = { width: 1100, height: 720 }

export function nodeHeight(t: ErdTable, expandedIds: Set<number>): number {
  const shown = expandedIds.has(t.dataset_id) ? t.columns.length : Math.min(t.columns.length, MAX_VISIBLE_COLUMNS)
  return 64 + shown * 22
}

/** React Flow 의 fitView 와 같은 셈(숫자 padding: 화면의 1/(1+p) 안에 맞춤)으로 배율을 어림한다 */
export function fitZoom(
  bounds: Size, viewport: Size, padding = FIT_PADDING, minZoom = MIN_ZOOM, maxZoom = 1,
): number {
  if (bounds.width <= 0 || bounds.height <= 0) return maxZoom
  const z = Math.min(
    viewport.width / (1 + padding) / bounds.width,
    viewport.height / (1 + padding) / bounds.height,
  )
  return Math.min(maxZoom, Math.max(minZoom, z))
}

/** 부모 방향 레벨링 — level(t) = 1 + max(level(참조하는 부모들)), 사이클은 방문 중 차단. */
export function levelByParents(data: ErdData): Map<number, number> {
  const parents = new Map<number, number[]>()
  for (const r of data.relations) {
    if (r.source_dataset_id === r.target_dataset_id) continue
    const list = parents.get(r.source_dataset_id) ?? []
    list.push(r.target_dataset_id)
    parents.set(r.source_dataset_id, list)
  }
  const levels = new Map<number, number>()
  const visiting = new Set<number>()
  const visit = (id: number): number => {
    const cached = levels.get(id)
    if (cached != null) return cached
    if (visiting.has(id)) return 0 // 사이클(staff↔store) 보호
    visiting.add(id)
    const ps = parents.get(id) ?? []
    const lv = ps.length === 0 ? 0 : 1 + Math.max(...ps.map(visit))
    visiting.delete(id)
    levels.set(id, lv)
    return lv
  }
  for (const t of data.tables) visit(t.dataset_id)
  return levels
}

type Placed = { table: ErdTable; x: number; y: number }

function toNode(p: Placed): Node {
  return {
    id: String(p.table.dataset_id),
    type: "erdTable",
    position: { x: p.x, y: p.y },
    data: p.table as unknown as Record<string, unknown>,
    draggable: true,
  }
}

function boundsOf(placed: Placed[], heights: Map<number, number>): Bounds {
  if (placed.length === 0) return { x: 0, y: 0, width: 0, height: 0 }
  const minX = Math.min(...placed.map((p) => p.x))
  const minY = Math.min(...placed.map((p) => p.y))
  const maxX = Math.max(...placed.map((p) => p.x + NODE_W))
  const maxY = Math.max(...placed.map((p) => p.y + (heights.get(p.table.dataset_id) ?? 0)))
  return { x: minX, y: minY, width: maxX - minX, height: maxY - minY }
}

/** 격자 — 이름순으로 가장 짧은 열에 하나씩 채운다(높이가 다른 노드도 열 길이가 고르게) */
function packColumns(tables: ErdTable[], cols: number, heights: Map<number, number>, x0: number, y0: number): Placed[] {
  const colY = new Array<number>(cols).fill(0)
  const placed: Placed[] = []
  for (const t of tables) {
    let c = 0
    for (let i = 1; i < cols; i++) if (colY[i]! < colY[c]!) c = i
    placed.push({ table: t, x: x0 + c * COL_PITCH, y: y0 + colY[c]! })
    colY[c]! += heights.get(t.dataset_id)! + ROW_GAP
  }
  return placed
}

export type ErdLayout = {
  nodes: Node[]
  /** 노드 전체가 차지하는 범위(어림) */
  bounds: Bounds
  /** 화면 맞춤 처음 배율(어림) */
  zoom: number
}

/**
 * 테이블 위치를 정한다. ``viewport`` 는 캔버스 크기 — 참조 없는 테이블 격자의 열 수와 위치(오른쪽 · 아래)를
 * 처음 배율이 가장 커지는 쪽으로 고르는 데 쓴다.
 */
export function layoutErd(
  data: ErdData, expandedIds: Set<number>, viewport: Size = DEFAULT_VIEWPORT,
): ErdLayout {
  const heights = new Map(data.tables.map((t) => [t.dataset_id, nodeHeight(t, expandedIds)]))
  const byId = new Map(data.tables.map((t) => [t.dataset_id, t]))
  const centerId = data.tables.find((t) => t.is_center)?.dataset_id

  if (centerId != null) {
    // 데이터셋 중심 모드: 자식 왼쪽 / 중심 / 부모 오른쪽
    const inIds: number[] = []   // 중심을 참조하는 자식들 (FK 소유)
    const outIds: number[] = []  // 중심이 참조하는 부모들
    for (const r of data.relations) {
      if (r.target_dataset_id === centerId && r.source_dataset_id !== centerId
          && !inIds.includes(r.source_dataset_id)) inIds.push(r.source_dataset_id)
      if (r.source_dataset_id === centerId && r.target_dataset_id !== centerId
          && !outIds.includes(r.target_dataset_id)) outIds.push(r.target_dataset_id)
    }
    // 양방향(상호 참조)이면 왼쪽(자식) 우선 배치
    const outOnly = outIds.filter((id) => !inIds.includes(id))
    const colX = { left: 0, center: 380, right: 760 }
    const yCursor = { left: 0, center: 0, right: 0 }
    const placed: Placed[] = []
    const place = (id: number, col: keyof typeof colX) => {
      const t = byId.get(id)
      if (!t) return
      placed.push({ table: t, x: colX[col], y: yCursor[col] })
      yCursor[col] += heights.get(id)! + 32
    }
    for (const id of inIds) place(id, "left")
    place(centerId, "center")
    for (const id of outOnly) place(id, "right")
    const bounds = boundsOf(placed, heights)
    return { nodes: placed.map(toNode), bounds, zoom: fitZoom(bounds, viewport) }
  }

  // 데이터 소스 전체 모드 — 다른 테이블과 참조로 이어진 테이블만 레벨로 배치
  const related = new Set<number>()
  for (const r of data.relations) {
    if (r.source_dataset_id === r.target_dataset_id) continue
    related.add(r.source_dataset_id)
    related.add(r.target_dataset_id)
  }
  const connectedTables = data.tables.filter((t) => related.has(t.dataset_id))
  const isolated = data.tables
    .filter((t) => !related.has(t.dataset_id))
    .sort((a, b) => a.name.localeCompare(b.name))

  const levels = levelByParents({ tables: connectedTables, relations: data.relations })
  const maxLv = Math.max(0, ...connectedTables.map((t) => levels.get(t.dataset_id) ?? 0))
  const yByLv = new Map<number, number>()
  // 레벨 안에서는 컬럼 수가 적은(코드성) 테이블이 위로 오도록 정렬해 균형 잡기
  const sorted = [...connectedTables].sort((a, b) => {
    const lv = (levels.get(b.dataset_id) ?? 0) - (levels.get(a.dataset_id) ?? 0)
    return lv !== 0 ? lv : a.columns.length - b.columns.length
  })
  const connected: Placed[] = []
  for (const t of sorted) {
    const lv = levels.get(t.dataset_id) ?? 0
    const y = yByLv.get(lv) ?? 0
    connected.push({ table: t, x: (maxLv - lv) * COL_PITCH, y })
    yByLv.set(lv, y + heights.get(t.dataset_id)! + ROW_GAP)
  }
  const conn = boundsOf(connected, heights)

  if (isolated.length === 0) {
    return { nodes: connected.map(toNode), bounds: conn, zoom: fitZoom(conn, viewport) }
  }

  // 참조 없는 테이블 격자 — 열 수 1..n, 오른쪽 · 아래 중 처음 배율이 가장 큰 배치(같으면 열이 적고 오른쪽)
  let best: { placed: Placed[]; bounds: Bounds; raw: number } | null = null
  for (let cols = 1; cols <= isolated.length; cols++) {
    const spots: [number, number][] = connected.length === 0
      ? [[0, 0]]
      : [[conn.width + GROUP_GAP, 0], [0, conn.height + GROUP_GAP]]
    for (const [x0, y0] of spots) {
      const grid = packColumns(isolated, cols, heights, x0, y0)
      const all = [...connected, ...grid]
      const bounds = boundsOf(all, heights)
      // 비교는 상한(1)을 걸지 않은 배율로 — 다 1 로 같아져 열 수가 아무렇게나 정해지지 않게
      const raw = fitZoom(bounds, viewport, FIT_PADDING, 0, Number.POSITIVE_INFINITY)
      if (!best || raw > best.raw + 1e-9) best = { placed: all, bounds, raw }
    }
  }
  return { nodes: best!.placed.map(toNode), bounds: best!.bounds, zoom: fitZoom(best!.bounds, viewport) }
}

/**
 * ER 캔버스 높이 — 스크롤 영역(상세 영역)의 보이는 높이에서 캔버스 위쪽 내용과 아래 여백을 뺀 만큼.
 * ``offsetTop`` 은 스크롤 영역 내용 맨 위에서 캔버스 위 끝까지 거리. 너무 작아지면 ``min`` 을 지킨다.
 */
export function erdCanvasHeight(scrollerHeight: number, offsetTop: number, bottomGap: number, min = 480): number {
  return Math.max(min, Math.floor(scrollerHeight - offsetTop - bottomGap))
}
