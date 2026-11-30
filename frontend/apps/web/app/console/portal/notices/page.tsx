"use client"

/**
 * 포털 운영 › 공지사항(TODO-UI-024) — 포털 정보공유의 공지를 표로 모아 보고 게시 · 초안, 상단 고정, 삭제를 한다.
 *
 * 공지 쓰기 권한(notices.write, 미설정이면 관리자만)을 받은 사람에게 열린다.
 * 2단계: 쓰기 · 고치기는 콘솔 안(`/console/portal/notices/new` · `/{id}/edit`, 포털 작성 화면의 입력 부분), 여러 건 고르기 · 한꺼번에 처리.
 * 게시로 바꿀 때 아직 알림을 보내지 않은 중요 공지가 있으면 전 사용자 알림이 나가므로 먼저 묻는다.
 */

import Link from "next/link"
import { useCallback, useEffect, useState } from "react"
import { Pencil, Pin, PinOff, Plus, Trash2 } from "lucide-react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@workspace/ui/components/select"
import { StatusBadge } from "@workspace/ui/components/status-badge"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { cn } from "@workspace/ui/lib/utils"

import { useConfirm } from "@/components/confirm-provider"
import { DashboardHeader } from "@/components/dashboard-header"
import { GridPagination } from "@/components/grid-pagination"
import { Tip } from "@/components/tip"
import {
  bulkNotices, deleteNotice, fetchNotice, fetchNotices, updateNotice,
  type NoticeBulkAction, type NoticeCategory, type NoticeDetail, type NoticeItem, type NoticePage,
} from "@/features/hub/board-api"
import { NOTICE_BADGE, NOTICE_CATEGORIES, NOTICE_LABEL, maintRange } from "@/features/hub/board-format"
import {
  BulkBar, bulkMessage, formatDate, PortalLink, ReloadButton, SearchBox, SelectAllBox, StatCards, TableNote, useSelection,
  type BulkAction,
} from "@/features/portal-ops/shared"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

const COLS = 9
const BASE = "/console/portal/notices"

type StatusFilter = "all" | "PUBLISHED" | "DRAFT"

const BULK: BulkAction<NoticeBulkAction>[] = [
  { action: "publish", label: "게시" },
  { action: "draft", label: "초안으로" },
  { action: "pin", label: "상단 고정" },
  { action: "unpin", label: "고정 풀기" },
  { action: "delete", label: "삭제", destructive: true },
]

function toInput(d: NoticeDetail, patch: Partial<Pick<NoticeDetail, "status" | "pinned">>) {
  return {
    category: d.category, title: d.title, content: d.content, pinned: d.pinned, important: d.important,
    department: d.department, status: d.status, maint_start: d.maint_start, maint_end: d.maint_end, ...patch,
  }
}

export default function PortalNoticesPage() {
  const askConfirm = useConfirm()
  const [data, setData] = useState<NoticePage | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<StatusFilter>("all")
  const [category, setCategory] = useState<NoticeCategory | "all">("all")
  const [query, setQuery] = useState("")
  const [q, setQ] = useState("")
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [busy, setBusy] = useState<number | null>(null)
  const [bulkBusy, setBulkBusy] = useState(false)
  const sel = useSelection(`${status}|${category}|${q}|${page}|${pageSize}`)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await fetchNotices({
        include_drafts: true, status: status === "all" ? null : status, category: category === "all" ? null : category,
        q, page, page_size: pageSize,
      }))
    } catch (e) {
      setError(errorMessage(e) ?? "공지사항을 불러오지 못했습니다.")
    } finally {
      setLoading(false)
    }
  }, [status, category, q, page, pageSize])

  useEffect(() => { load() }, [load])

  const sc = data?.status_counts ?? {}
  const published = data ? sc.PUBLISHED ?? 0 : null
  const drafts = data ? sc.DRAFT ?? 0 : null
  // 고정 공지는 쪽과 무관하게 함께 오므로 첫 쪽에만 보인다
  const rows: NoticeItem[] = data ? [...(page === 1 ? data.pinned : []), ...data.items] : []
  const rowIds = rows.map((n) => n.id)

  async function change(n: NoticeItem, patch: Partial<Pick<NoticeDetail, "status" | "pinned">>, done: string) {
    setBusy(n.id)
    try {
      const d = await fetchNotice(n.id)
      if (patch.status === "PUBLISHED" && d.important && !d.notified_at) {
        const ok = await askConfirm({
          title: "중요 공지 게시",
          description: "중요 공지로 표시된 글입니다. 게시하면 활성 사용자 모두에게 알림이 한 번 나갑니다. 게시할까요?",
          confirmText: "게시",
        })
        if (!ok) return
      }
      await updateNotice(n.id, toInput(d, patch))
      notifySuccess(done)
      await load()
    } catch (e) {
      notifyError(e, "공지를 바꾸지 못했습니다.")
    } finally {
      setBusy(null)
    }
  }

  async function remove(n: NoticeItem) {
    const ok = await askConfirm({
      title: "공지 삭제", description: `"${n.title}" 공지를 지웁니다. 되돌릴 수 없습니다.`, confirmText: "삭제", destructive: true,
    })
    if (!ok) return
    setBusy(n.id)
    try {
      await deleteNotice(n.id)
      notifySuccess("공지를 지웠습니다.")
      if (rows.length === 1 && page > 1) setPage(page - 1)
      else await load()
    } catch (e) {
      notifyError(e, "공지를 지우지 못했습니다.")
    } finally {
      setBusy(null)
    }
  }

  async function runBulk(a: BulkAction<NoticeBulkAction>) {
    const picked = rows.filter((n) => sel.picked.has(n.id))
    if (picked.length === 0) return
    if (a.action === "delete") {
      const ok = await askConfirm({
        title: "공지 삭제", description: `고른 공지 ${picked.length}건을 지웁니다. 되돌릴 수 없습니다.`, confirmText: "삭제", destructive: true,
      })
      if (!ok) return
    }
    // 중요 공지 초안을 게시하면 아직 알림을 보내지 않은 것은 전 사용자 알림이 나간다(이미 보낸 공지는 서버가 다시 보내지 않음)
    const importantDrafts = picked.filter((n) => n.important && n.status !== "PUBLISHED").length
    if (a.action === "publish" && importantDrafts > 0) {
      const ok = await askConfirm({
        title: "중요 공지 게시",
        description: `고른 공지 중 중요 공지 초안이 ${importantDrafts}건 있습니다. 게시하면 아직 알림을 보내지 않은 공지는 활성 사용자 모두에게 알림이 한 번 나갑니다. 게시할까요?`,
        confirmText: "게시",
      })
      if (!ok) return
    }
    setBulkBusy(true)
    try {
      const r = await bulkNotices(picked.map((n) => n.id), a.action)
      notifySuccess(bulkMessage(a.label, r.done, r.missing, r.notified))
      sel.clear()
      if (a.action === "delete" && picked.length === rows.length && page > 1) setPage(page - 1)
      else await load()
    } catch (e) {
      notifyError(e, "공지를 한꺼번에 바꾸지 못했습니다.")
    } finally {
      setBulkBusy(false)
    }
  }

  return (
    <>
      <DashboardHeader title="공지사항" />
      <div className="flex flex-1 flex-col gap-4 p-4">
        <p className="text-sm">
          사용자 포털 › 정보공유 › 공지사항의 글을 모아 관리합니다. 게시 · 초안과 상단 고정을 바꾸고, 여러 건을 골라 한꺼번에 처리할 수 있습니다.
          제목을 누르면 포털에서 어떻게 보이는지 새 탭으로 엽니다.
        </p>

        <StatCards<StatusFilter>
          value={status}
          onChange={(v) => { setStatus(v); setPage(1) }}
          cards={[
            { value: "all", label: "전체", count: published === null || drafts === null ? null : published + drafts },
            { value: "PUBLISHED", label: "게시", count: published, note: "포털에 보이는 공지" },
            { value: "DRAFT", label: "초안", count: drafts, note: "쓰기 권한이 있는 사람만 보는 글", warn: true },
          ]}
        />

        <div className="flex flex-wrap items-center gap-2">
          <Select value={category} onValueChange={(v) => { setCategory(v as NoticeCategory | "all"); setPage(1) }}>
            <SelectTrigger className="h-8 w-36" aria-label="구분"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">모든 구분</SelectItem>
              {NOTICE_CATEGORIES.map((c) => <SelectItem key={c.key} value={c.key}>{c.label}</SelectItem>)}
            </SelectContent>
          </Select>
          <SearchBox value={query} onChange={setQuery} onSearch={() => { setQ(query.trim()); setPage(1) }} placeholder="제목 · 본문 검색" />
          <div className="ml-auto flex items-center gap-2">
            <ReloadButton onClick={load} loading={loading} />
            <PortalLink href="/portal/notices" button>포털에서 보기</PortalLink>
            <Button asChild size="sm">
              <Link href={`${BASE}/new`}><Plus className="mr-1 h-3.5 w-3.5" aria-hidden />공지 추가</Link>
            </Button>
          </div>
        </div>

        <BulkBar count={sel.picked.size} actions={BULK} busy={bulkBusy} onRun={runBulk} onClear={sel.clear} />

        <div className="overflow-hidden rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-10"><SelectAllBox ids={rowIds} picked={sel.picked} setAll={sel.setAll} /></TableHead>
                <TableHead className="w-20">구분</TableHead>
                <TableHead>제목</TableHead>
                <TableHead className="w-20">상태</TableHead>
                <TableHead className="w-16 text-right">조회</TableHead>
                <TableHead className="w-32">작성자</TableHead>
                <TableHead className="w-24">게시일</TableHead>
                <TableHead className="w-24">수정일</TableHead>
                <TableHead className="w-36"><span className="sr-only">관리</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {loading && !data && <TableNote colSpan={COLS}>불러오는 중…</TableNote>}
              {error && <TableNote colSpan={COLS} tone="error">{error}</TableNote>}
              {data && !error && rows.length === 0 && <TableNote colSpan={COLS}>해당하는 공지가 없습니다.</TableNote>}
              {data && !error && rows.map((n) => (
                <TableRow key={n.id} data-state={sel.picked.has(n.id) ? "selected" : undefined}
                  className={cn("align-top", n.pinned && "bg-muted/40")}>
                  <TableCell>
                    <Checkbox aria-label={`${n.title} 고르기`} checked={sel.picked.has(n.id)} onCheckedChange={() => sel.toggle(n.id)} />
                  </TableCell>
                  <TableCell>
                    <span className={cn("inline-block rounded px-1.5 py-0.5 text-xs font-bold", NOTICE_BADGE[n.category])}>
                      {NOTICE_LABEL[n.category] ?? n.category}
                    </span>
                  </TableCell>
                  <TableCell className="whitespace-normal">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {n.pinned && <Pin className="h-3.5 w-3.5 text-primary" aria-label="상단 고정" />}
                      <PortalLink href={`/portal/notices/${n.id}`} className="font-medium">{n.title}</PortalLink>
                      {n.important && <StatusBadge tone="danger">중요</StatusBadge>}
                    </div>
                    {n.category === "MAINT" && (n.maint_start || n.maint_end) && (
                      <div className="mt-0.5 text-xs">점검 {maintRange(n.maint_start, n.maint_end)}</div>
                    )}
                  </TableCell>
                  <TableCell>
                    {n.status === "PUBLISHED" ? <Badge variant="success">게시</Badge> : <Badge variant="warning">초안</Badge>}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{n.view_count}</TableCell>
                  <TableCell className="break-all text-xs">{n.author_name ?? n.author}</TableCell>
                  <TableCell className="text-xs">{formatDate(n.published_at)}</TableCell>
                  <TableCell className="text-xs">{formatDate(n.updated_at)}</TableCell>
                  <TableCell>
                    <div className="flex items-center justify-end gap-0.5">
                      <Button variant="ghost" size="sm" className="h-7 px-2 text-xs" disabled={busy === n.id}
                        onClick={() => change(n, { status: n.status === "PUBLISHED" ? "DRAFT" : "PUBLISHED" },
                          n.status === "PUBLISHED" ? "초안으로 내렸습니다." : "게시했습니다.")}>
                        {n.status === "PUBLISHED" ? "내리기" : "게시"}
                      </Button>
                      <Tip label={n.pinned ? "상단 고정 풀기" : "상단 고정"}>
                        <Button variant="ghost" size="icon" className="h-7 w-7" disabled={busy === n.id}
                          aria-label={n.pinned ? "상단 고정 풀기" : "상단 고정"}
                          onClick={() => change(n, { pinned: !n.pinned }, n.pinned ? "상단 고정을 풀었습니다." : "상단에 고정했습니다.")}>
                          {n.pinned ? <PinOff className="h-3.5 w-3.5" /> : <Pin className="h-3.5 w-3.5" />}
                        </Button>
                      </Tip>
                      <Tip label="고치기">
                        <Button asChild variant="ghost" size="icon" className="h-7 w-7" aria-label="고치기">
                          <Link href={`${BASE}/${n.id}/edit`}><Pencil className="h-3.5 w-3.5" /></Link>
                        </Button>
                      </Tip>
                      <Tip label="삭제">
                        <Button variant="ghost" size="icon" className="h-7 w-7 text-destructive" disabled={busy === n.id}
                          aria-label="삭제" onClick={() => remove(n)}>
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

        {data && data.total > 0 && (
          <GridPagination
            page={page - 1}
            pageCount={Math.max(1, Math.ceil(data.total / pageSize))}
            pageSize={pageSize}
            onPage={(p) => setPage(p + 1)}
            onPageSize={(n) => { setPageSize(n); setPage(1) }}
          />
        )}
      </div>
    </>
  )
}
