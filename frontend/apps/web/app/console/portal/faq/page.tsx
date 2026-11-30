"use client"

/**
 * 포털 운영 › 자주 묻는 질문(TODO-UI-024) — 포털 정보공유의 FAQ 를 표로 모아 보고 게시 · 내리기 · 삭제를 한다.
 *
 * FAQ 쓰기 권한(faq.write, 미설정이면 관리자만)을 받은 사람에게 열린다. 목록은 포털과 같은 순서(순서 · 분야 순) 전부이고,
 * 게시 상태 · 분야 · 검색은 화면에서 거른다.
 * 2단계: 질문 추가 · 고치기는 표 위 편집 칸(포털 FAQ 편집기와 같은 부품), 여러 건 고르기 · 한꺼번에 처리,
 * 순서 바꾸기(끌어 놓기 또는 위 · 아래 단추 — 거르지 않은 전체 목록에서만, 바꿀 때마다 전체 순서를 저장).
 */

import { useCallback, useEffect, useMemo, useState, type DragEvent } from "react"
import { ArrowDown, ArrowUp, GripVertical, Pencil, Plus, Trash2 } from "lucide-react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@workspace/ui/components/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { cn } from "@workspace/ui/lib/utils"

import { useConfirm } from "@/components/confirm-provider"
import { DashboardHeader } from "@/components/dashboard-header"
import { Tip } from "@/components/tip"
import {
  bulkFaq, deleteFaq, fetchFaq, reorderFaq, updateFaq, type FaqBulkAction, type FaqItem,
} from "@/features/hub/board-api"
import { ConsoleBoardStyle } from "@/features/hub/board-ui"
import { FaqEditor } from "@/features/hub/faq-editor"
import {
  BulkBar, bulkMessage, formatDate, moveItem, PortalLink, ReloadButton, SearchBox, SelectAllBox, StatCards, TableNote,
  useSelection, type BulkAction,
} from "@/features/portal-ops/shared"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

const COLS = 8

type StatusFilter = "all" | "published" | "unpublished"

const BULK: BulkAction<FaqBulkAction>[] = [
  { action: "publish", label: "게시" },
  { action: "unpublish", label: "내리기" },
  { action: "delete", label: "삭제", destructive: true },
]

/** 답변 HTML → 한 줄 미리보기 글. */
function plain(html: string): string {
  return html.replace(/<[^>]*>/g, " ").replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim()
}

export default function PortalFaqPage() {
  const askConfirm = useConfirm()
  const [items, setItems] = useState<FaqItem[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<StatusFilter>("all")
  const [category, setCategory] = useState("all")
  const [query, setQuery] = useState("")
  const [q, setQ] = useState("")
  const [busy, setBusy] = useState<number | null>(null)
  const [bulkBusy, setBulkBusy] = useState(false)
  const [editing, setEditing] = useState<FaqItem | "new" | null>(null)
  const [dragId, setDragId] = useState<number | null>(null)
  const [saving, setSaving] = useState(false)
  const sel = useSelection(`${status}|${category}|${q}`)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setItems((await fetchFaq({})).items)
    } catch (e) {
      setError(errorMessage(e) ?? "자주 묻는 질문을 불러오지 못했습니다.")
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const categories = useMemo(() => [...new Set((items ?? []).map((f) => f.category))].sort((a, b) => a.localeCompare(b, "ko")), [items])
  const published = items ? items.filter((f) => f.published).length : null
  const unpublished = items ? items.length - (published ?? 0) : null
  const filtered = status !== "all" || category !== "all" || !!q
  const rows = useMemo(() => {
    const needle = q.toLowerCase()
    return (items ?? []).filter((f) =>
      (status === "all" || f.published === (status === "published"))
      && (category === "all" || f.category === category)
      && (!needle || f.question.toLowerCase().includes(needle) || plain(f.answer).toLowerCase().includes(needle)))
  }, [items, status, category, q])
  const rowIds = rows.map((f) => f.id)
  const nextOrder = (items ?? []).reduce((m, f) => Math.max(m, f.sort_order), 0) + 1

  async function saveOrder(next: FaqItem[]) {
    const before = items
    setItems(next)   // 먼저 보이고, 실패하면 되돌린다
    setSaving(true)
    try {
      await reorderFaq(next.map((f) => f.id))
      notifySuccess("순서를 저장했습니다.")
    } catch (e) {
      setItems(before)
      notifyError(e, "질문 순서를 저장하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  function move(id: number, delta: number) {
    if (!items || filtered) return
    const from = items.findIndex((f) => f.id === id)
    void saveOrder(moveItem(items, from, from + delta))
  }

  function onDrop(e: DragEvent, targetId: number) {
    e.preventDefault()
    if (!items || filtered || dragId === null || dragId === targetId) return setDragId(null)
    const from = items.findIndex((f) => f.id === dragId)
    const to = items.findIndex((f) => f.id === targetId)
    setDragId(null)
    void saveOrder(moveItem(items, from, to))
  }

  async function togglePublished(f: FaqItem) {
    setBusy(f.id)
    try {
      await updateFaq(f.id, {
        category: f.category, question: f.question, answer: f.answer, sort_order: f.sort_order, published: !f.published,
      })
      notifySuccess(f.published ? "질문을 내렸습니다." : "질문을 게시했습니다.")
      await load()
    } catch (e) {
      notifyError(e, "질문을 바꾸지 못했습니다.")
    } finally {
      setBusy(null)
    }
  }

  async function remove(f: FaqItem) {
    const ok = await askConfirm({
      title: "질문 삭제", description: `"${f.question}" 질문을 지웁니다. 되돌릴 수 없습니다. 잠시 내리려면 내리기를 쓰세요.`,
      confirmText: "삭제", destructive: true,
    })
    if (!ok) return
    setBusy(f.id)
    try {
      await deleteFaq(f.id)
      notifySuccess("질문을 지웠습니다.")
      await load()
    } catch (e) {
      notifyError(e, "질문을 지우지 못했습니다.")
    } finally {
      setBusy(null)
    }
  }

  async function runBulk(a: BulkAction<FaqBulkAction>) {
    const ids = rowIds.filter((i) => sel.picked.has(i))
    if (ids.length === 0) return
    if (a.action === "delete") {
      const ok = await askConfirm({
        title: "질문 삭제", description: `고른 질문 ${ids.length}건을 지웁니다. 되돌릴 수 없습니다.`, confirmText: "삭제", destructive: true,
      })
      if (!ok) return
    }
    setBulkBusy(true)
    try {
      const r = await bulkFaq(ids, a.action)
      notifySuccess(bulkMessage(a.label, r.done, r.missing))
      sel.clear()
      await load()
    } catch (e) {
      notifyError(e, "질문을 한꺼번에 바꾸지 못했습니다.")
    } finally {
      setBulkBusy(false)
    }
  }

  return (
    <>
      <DashboardHeader title="자주 묻는 질문" />
      <div className="flex flex-1 flex-col gap-4 p-4">
        <p className="text-sm">
          사용자 포털 › 정보공유 › 자주 묻는 질문을 모아 관리합니다. 포털에는 이 표의 순서대로 보입니다. 순서는 손잡이를 끌어 놓거나
          위 · 아래 단추로 바꾸며, 거르지 않은 전체 목록에서만 바꿀 수 있습니다.
        </p>

        <StatCards<StatusFilter>
          value={status}
          onChange={setStatus}
          cards={[
            { value: "all", label: "전체", count: items ? items.length : null },
            { value: "published", label: "게시", count: published, note: "포털에 보이는 질문" },
            { value: "unpublished", label: "내림", count: unpublished, note: "쓰기 권한이 있는 사람만 보는 질문", warn: true },
          ]}
        />

        <div className="flex flex-wrap items-center gap-2">
          <Select value={category} onValueChange={setCategory}>
            <SelectTrigger className="h-8 w-40" aria-label="분야"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">모든 분야</SelectItem>
              {categories.map((c) => <SelectItem key={c} value={c}>{c}</SelectItem>)}
            </SelectContent>
          </Select>
          <SearchBox value={query} onChange={setQuery} onSearch={() => setQ(query.trim())} placeholder="질문 · 답변 검색" />
          <div className="ml-auto flex items-center gap-2">
            <ReloadButton onClick={load} loading={loading} />
            <PortalLink href="/portal/faq" button>포털에서 보기</PortalLink>
            <Button size="sm" onClick={() => setEditing("new")} disabled={editing === "new"}>
              <Plus className="mr-1 h-3.5 w-3.5" aria-hidden />질문 추가
            </Button>
          </div>
        </div>

        {editing !== null && (
          <ConsoleBoardStyle>
            <section className="rounded-md border px-4 pt-4">
              <h2 className="text-base font-semibold">{editing === "new" ? "질문 추가" : "질문 고치기"}</h2>
              <FaqEditor
                key={editing === "new" ? "new" : editing.id}
                categories={categories}
                item={editing === "new" ? undefined : editing}
                nextOrder={nextOrder}
                onDone={(saved) => { setEditing(null); if (saved) void load() }}
              />
            </section>
          </ConsoleBoardStyle>
        )}

        <BulkBar count={sel.picked.size} actions={BULK} busy={bulkBusy} onRun={runBulk} onClear={sel.clear} />

        <div className="overflow-hidden rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-10"><SelectAllBox ids={rowIds} picked={sel.picked} setAll={sel.setAll} /></TableHead>
                <TableHead className="w-24">순서</TableHead>
                <TableHead className="w-32">분야</TableHead>
                <TableHead>질문</TableHead>
                <TableHead className="w-20">상태</TableHead>
                <TableHead className="w-28">작성자</TableHead>
                <TableHead className="w-24">수정일</TableHead>
                <TableHead className="w-28"><span className="sr-only">관리</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {loading && !items && <TableNote colSpan={COLS}>불러오는 중…</TableNote>}
              {error && <TableNote colSpan={COLS} tone="error">{error}</TableNote>}
              {items && !error && rows.length === 0 && <TableNote colSpan={COLS}>해당하는 질문이 없습니다.</TableNote>}
              {items && !error && rows.map((f, i) => (
                <TableRow key={f.id} data-state={sel.picked.has(f.id) ? "selected" : undefined}
                  draggable={!filtered && !saving}
                  onDragStart={() => setDragId(f.id)}
                  onDragEnd={() => setDragId(null)}
                  onDragOver={(e) => { if (dragId !== null) e.preventDefault() }}
                  onDrop={(e) => onDrop(e, f.id)}
                  className={cn("align-top", !f.published && "bg-muted/40", dragId === f.id && "opacity-50")}>
                  <TableCell>
                    <Checkbox aria-label={`${f.question} 고르기`} checked={sel.picked.has(f.id)} onCheckedChange={() => sel.toggle(f.id)} />
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-0.5">
                      <GripVertical className={cn("h-4 w-4 shrink-0", filtered ? "opacity-30" : "cursor-grab")} aria-hidden />
                      <span className="w-6 text-right tabular-nums">{f.sort_order}</span>
                      {!filtered && (
                        <>
                          <Tip label="위로">
                            <Button variant="ghost" size="icon" className="h-6 w-6" aria-label="위로" disabled={i === 0 || saving}
                              onClick={() => move(f.id, -1)}>
                              <ArrowUp className="h-3 w-3" />
                            </Button>
                          </Tip>
                          <Tip label="아래로">
                            <Button variant="ghost" size="icon" className="h-6 w-6" aria-label="아래로" disabled={i === rows.length - 1 || saving}
                              onClick={() => move(f.id, 1)}>
                              <ArrowDown className="h-3 w-3" />
                            </Button>
                          </Tip>
                        </>
                      )}
                    </div>
                  </TableCell>
                  <TableCell className="text-xs">{f.category}</TableCell>
                  <TableCell className="whitespace-normal">
                    <div className="font-medium">{f.question}</div>
                    <div className="mt-0.5 line-clamp-1 text-xs">{plain(f.answer)}</div>
                  </TableCell>
                  <TableCell>
                    {f.published ? <Badge variant="success">게시</Badge> : <Badge variant="secondary">내림</Badge>}
                  </TableCell>
                  <TableCell className="break-all text-xs">{f.author}</TableCell>
                  <TableCell className="text-xs">{formatDate(f.updated_at)}</TableCell>
                  <TableCell>
                    <div className="flex items-center justify-end gap-0.5">
                      <Button variant="ghost" size="sm" className="h-7 px-2 text-xs" disabled={busy === f.id}
                        onClick={() => togglePublished(f)}>
                        {f.published ? "내리기" : "게시"}
                      </Button>
                      <Tip label="고치기">
                        <Button variant="ghost" size="icon" className="h-7 w-7" aria-label="고치기" onClick={() => setEditing(f)}>
                          <Pencil className="h-3.5 w-3.5" />
                        </Button>
                      </Tip>
                      <Tip label="삭제">
                        <Button variant="ghost" size="icon" className="h-7 w-7 text-destructive" disabled={busy === f.id}
                          aria-label="삭제" onClick={() => remove(f)}>
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </Tip>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </div>
    </>
  )
}
