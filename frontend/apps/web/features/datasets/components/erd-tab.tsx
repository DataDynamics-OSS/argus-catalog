"use client"

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import Link from "next/link"
import { ReactFlow, Background, Controls, MarkerType, Position, Handle, useEdgesState, useNodesState, type Edge, type Node } from "@xyflow/react"
import "@xyflow/react/dist/style.css"
import { Copy, Key, Link2, Table2 } from "lucide-react"
import { errorMessage, notifyError, toast } from "@/lib/notify"

import { Button } from "@workspace/ui/components/button"
import { authFetch, throwOnError } from "@/features/auth/auth-fetch"
import { copyText } from "@/lib/clipboard"
import {
  erdCanvasHeight,
  FIT_PADDING,
  layoutErd,
  MAX_VISIBLE_COLUMNS,
  MIN_ZOOM,
  type ErdColumn,
  type ErdData,
  type ErdTable,
  type Size,
} from "@/features/datasets/erd-layout"

// 응답 형식(GET /catalog/datasets/{id}/erd)과 배치 함수는 erd-layout.ts (TODO-166)

// ---------------------------------------------------------------------------
// 테이블 노드 — PK 🔑 / FK 🔗 / nullable ? 표기, 컬럼 많으면 접기
// ---------------------------------------------------------------------------

function TableNode({ data }: { data: ErdTable & { expanded: boolean; onToggle: () => void } }) {
  // PK → FK → 일반 순으로 정렬해 키 컬럼이 항상 위에 보이도록
  const sorted = [...data.columns].sort((a, b) => {
    const rank = (c: ErdColumn) => (c.is_pk ? 0 : c.fk_to ? 1 : 2)
    return rank(a) - rank(b)
  })
  const visible = data.expanded ? sorted : sorted.slice(0, MAX_VISIBLE_COLUMNS)
  const hidden = sorted.length - visible.length

  return (
    <div
      className={`min-w-[220px] rounded-lg border-2 bg-card text-sm shadow-sm ${
        data.is_center ? "border-primary ring-2 ring-primary/40 shadow-md" : "border-border"
      }`}
    >
      <Handle type="target" position={Position.Left} className="!bg-muted-foreground !w-2 !h-2" />
      {/* 헤더: 테이블명 + 품질 상태 */}
      <div className="flex items-center gap-2 rounded-t-md border-b bg-muted/60 px-3 py-2">
        <Table2 className="h-4 w-4 text-muted-foreground" />
        <Link href={`/console/datasets/${data.dataset_id}`} className="font-semibold hover:underline">
          {data.name}
        </Link>
        {data.is_center && (
          <span className="rounded-full bg-primary px-1.5 py-0.5 text-[11px] font-semibold text-primary-foreground">현재</span>
        )}
        {data.quality_status && data.quality_status !== "GOOD" && (
          <span className={`ml-auto h-2.5 w-2.5 rounded-full ${
            data.quality_status === "BAD" ? "bg-red-500" : "bg-amber-500"
          }`} title={`품질 ${data.quality_status}`} />
        )}
      </div>
      {/* 컬럼 목록 */}
      <div className="px-1 py-1">
        {visible.map((c) => (
          <div key={c.name} className="flex items-center gap-1.5 rounded px-2 py-0.5 font-mono text-xs hover:bg-muted/40">
            <span className="w-3.5 flex-shrink-0">
              {c.is_pk ? <Key className="h-3 w-3 text-amber-600" /> :
               c.fk_to ? <Link2 className="h-3 w-3 text-sky-600" /> : null}
            </span>
            <span className={c.is_pk ? "font-semibold" : ""}>{c.name}</span>
            {c.nullable && <span >?</span>}
            <span className="ml-auto pl-3">{c.type}</span>
          </div>
        ))}
        {hidden > 0 && (
          <button type="button" onClick={data.onToggle}
            className="w-full rounded px-2 py-0.5 text-left text-xs text-primary hover:underline">
            … {hidden}개 더보기
          </button>
        )}
        {data.expanded && sorted.length > MAX_VISIBLE_COLUMNS && (
          <button type="button" onClick={data.onToggle}
            className="w-full rounded px-2 py-0.5 text-left text-xs text-muted-foreground hover:underline">
            접기
          </button>
        )}
      </div>
      <Handle type="source" position={Position.Right} className="!bg-muted-foreground !w-2 !h-2" />
    </div>
  )
}

const nodeTypes = { erdTable: TableNode }

// ---------------------------------------------------------------------------
// 관계 선 — DDL 제약은 실선, 리니지 추정은 점선
// ---------------------------------------------------------------------------

function erdEdges(data: ErdData): Edge[] {
  return data.relations.map((r, i) => ({
    id: `fk-${i}`,
    source: String(r.source_dataset_id),
    target: String(r.target_dataset_id),
    label: `${r.source_columns.join(",") || "—"} ${r.cardinality}`,
    style: { stroke: r.origin === "DDL" ? "#0ea5e9" : "#9ca3af", strokeWidth: 1.5,
             strokeDasharray: r.origin === "DDL" ? undefined : "5 4" },
    markerEnd: { type: MarkerType.ArrowClosed, color: r.origin === "DDL" ? "#0ea5e9" : "#9ca3af" },
    labelStyle: { fontSize: 10, fill: "#0369a1", fontFamily: "monospace" },
    labelBgPadding: [4, 2] as [number, number],
    labelBgBorderRadius: 4,
    labelBgStyle: { fill: "white", stroke: "#e0f2fe" },
  }))
}

// ---------------------------------------------------------------------------
// Mermaid erDiagram 소스 생성 — 문서화/공유용
// ---------------------------------------------------------------------------

function toMermaid(data: ErdData): string {
  const lines = ["erDiagram"]
  const byId = new Map(data.tables.map((t) => [t.dataset_id, t]))
  for (const r of data.relations) {
    const src = byId.get(r.source_dataset_id)?.name
    const tgt = byId.get(r.target_dataset_id)?.name
    if (!src || !tgt) continue
    // 자식 N — 부모 1 : Mermaid 표기는 부모 ||--o{ 자식
    const conn = r.cardinality === "1:1" ? "||--||" : "||--o{"
    const label = r.source_columns.join(",") || "ref"
    lines.push(`  ${tgt} ${conn} ${src} : "${label}"`)
  }
  for (const t of data.tables) {
    lines.push(`  ${t.name} {`)
    for (const c of t.columns) {
      const type = c.type.replace(/\s+/g, "_").replace(/[(),]/g, "_")
      const keys = [c.is_pk ? "PK" : null, c.fk_to ? "FK" : null].filter(Boolean).join(",")
      lines.push(`    ${type} ${c.name}${keys ? ` ${keys}` : ""}`)
    }
    lines.push("  }")
  }
  return lines.join("\n")
}

// ---------------------------------------------------------------------------
// ErdTab
// ---------------------------------------------------------------------------

/** 가장 가까운 세로 스크롤 영역 — 데이터 소스 화면의 상세 영역(main, overflow-auto) */
function scrollParent(el: HTMLElement): HTMLElement | null {
  for (let p = el.parentElement; p; p = p.parentElement) {
    const oy = getComputedStyle(p).overflowY
    if (oy === "auto" || oy === "scroll") return p
  }
  return null
}

export function ErdTab({ datasetId, datasourceId }: { datasetId?: number; datasourceId?: number }) {
  const [data, setData] = useState<ErdData | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set())

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setLoadError(null)
    const url = datasourceId != null
      ? `/api/v1/catalog/datasources/${datasourceId}/erd`
      : `/api/v1/catalog/datasets/${datasetId}/erd`
    authFetch(url)
      .then(async (r: Response) => {
        if (!r.ok) await throwOnError(r, "ER 다이어그램을 불러오지 못했습니다.")
        return (await r.json()) as ErdData
      })
      .then((d: ErdData | null) => { if (!cancelled) setData(d) })
      .catch((err: unknown) => {
        console.error("Failed to load ERD", { datasetId, err })
        if (cancelled) return
        setData(null)
        setLoadError(errorMessage(err) ?? "ER 다이어그램을 불러오지 못했습니다.")
      })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [datasetId, datasourceId])

  const toggleExpand = useCallback((id: number) => {
    setExpandedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id); else next.add(id)
      return next
    })
  }, [])

  // 캔버스 크기 — 데이터 소스 화면은 상세 영역(스크롤 영역)의 남은 높이를 채운다(TODO-166, 예전 720 고정).
  // 배치는 크기를 안 뒤에 한다: 참조 없는 테이블 격자의 열 수를 화면 비율에 맞춰 고르기 때문.
  const canvasRef = useRef<HTMLDivElement>(null)
  const [canvasSize, setCanvasSize] = useState<Size | null>(null)
  // 배치에 쓰는 크기는 처음 잰 값 — 창 크기를 바꿀 때마다 다시 배치하지 않는다
  const [viewport, setViewport] = useState<Size | null>(null)
  const hasCanvas = !loading && !loadError && !!data && data.tables.length > 0
  useLayoutEffect(() => {
    const el = canvasRef.current
    if (!hasCanvas || !el) return
    const scroller = datasourceId != null ? scrollParent(el) : null
    const measure = () => {
      let height = 560
      if (scroller) {
        const offsetTop = el.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop
        const pad = parseFloat(getComputedStyle(scroller).paddingBottom) || 0
        height = erdCanvasHeight(scroller.clientHeight, offsetTop, pad)
      }
      const size = { width: el.clientWidth, height }
      setCanvasSize((prev) => (prev && prev.width === size.width && prev.height === size.height ? prev : size))
      setViewport((prev) => prev ?? size)
    }
    measure()
    // 상세 영역(창) 크기가 바뀌면 높이만 다시 맞춘다 — 배치(노드 위치)는 처음 것을 유지
    const ro = typeof ResizeObserver !== "undefined" && scroller ? new ResizeObserver(measure) : null
    if (ro && scroller) ro.observe(scroller)
    return () => ro?.disconnect()
  }, [hasCanvas, datasourceId])

  const layouted = useMemo(() => {
    if (!data || !viewport) return { nodes: [] as Node[], edges: [] as Edge[] }
    const enriched: ErdData = {
      ...data,
      tables: data.tables.map((t) => ({
        ...t,
        expanded: expandedIds.has(t.dataset_id),
        onToggle: () => toggleExpand(t.dataset_id),
      })) as ErdTable[],
    }
    return { nodes: layoutErd(enriched, expandedIds, viewport).nodes, edges: erdEdges(data) }
  }, [data, expandedIds, toggleExpand, viewport])

  // 드래그를 지원하려면 노드가 state 여야 한다 (controlled 직접 전달 시 위치 변경이 무시됨).
  // 레이아웃 재계산 시(데이터 로드/컬럼 접기) 드래그로 옮긴 위치는 유지하고 data 만 갱신한다.
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([])
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([])
  useEffect(() => {
    setNodes((prev) => {
      const prevPos = new Map(prev.map((n) => [n.id, n.position]))
      return layouted.nodes.map((n) => ({ ...n, position: prevPos.get(n.id) ?? n.position }))
    })
    setEdges(layouted.edges)
  }, [layouted, setNodes, setEdges])

  const copyMermaid = () => {
    if (!data) return
    copyText(toMermaid(data)).then(
      () => toast.success("Mermaid erDiagram 소스를 복사했습니다."),
      (e) => notifyError(e, "클립보드에 복사하지 못했습니다."),
    )
  }

  if (loading) {
    return <p className="py-12 text-center text-sm text-muted-foreground">ER 다이어그램 구성 중…</p>
  }
  if (loadError) {
    return (
      <p className="py-12 text-center text-sm text-destructive">
        ER 다이어그램을 불러오지 못했습니다. {loadError !== "ER 다이어그램을 불러오지 못했습니다." && loadError}
      </p>
    )
  }
  if (!data || data.tables.length === 0) {
    return (
      <p className="py-12 text-center text-sm text-muted-foreground">
        ERD 를 구성할 수 없습니다 — DDL 또는 스키마 정보가 필요합니다.
      </p>
    )
  }

  return (
    // 박스는 다이어그램 캔버스 하나 — 범례 · 복사 단추는 위 한 줄
    <div>
        <div className="mb-2 flex items-center justify-between">
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <span className="inline-flex items-center gap-1"><Key className="h-3 w-3 text-amber-600" /> PK</span>
            <span className="inline-flex items-center gap-1"><Link2 className="h-3 w-3 text-sky-600" /> FK</span>
            <span><span className="font-mono">?</span> = NULL 허용</span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-0.5 w-5 bg-sky-500" /> DDL 제약
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-0.5 w-5"
                style={{ backgroundImage: "repeating-linear-gradient(90deg, #9ca3af 0 5px, transparent 5px 9px)" }} />
              리니지 추정
            </span>
            <span>엣지 라벨: FK 컬럼 + 카디널리티 (자식 N:1 부모)</span>
          </div>
          <Button variant="outline" size="sm" onClick={copyMermaid} className="gap-1.5">
            <Copy className="h-3.5 w-3.5" /> Mermaid 복사
          </Button>
        </div>
        <div ref={canvasRef} style={{ height: canvasSize?.height ?? 560 }} className="rounded-md border">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            nodeTypes={nodeTypes}
            fitView
            // 기본 최소 배율(0.5)로는 테이블이 많은 다이어그램이 화면에 다 들어오지 않는다 —
            // 전체가 보일 때까지 줄어들게 하고, 읽을 때는 사용자가 확대한다.
            minZoom={MIN_ZOOM}
            fitViewOptions={{ padding: FIT_PADDING, minZoom: MIN_ZOOM, maxZoom: 1 }}
            proOptions={{ hideAttribution: true }}
            nodesConnectable={false}
          >
            <Background gap={16} />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
    </div>
  )
}
