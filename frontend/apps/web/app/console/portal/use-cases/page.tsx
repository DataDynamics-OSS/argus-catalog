"use client"

/**
 * 포털 운영 › 활용 사례(TODO-UI-024) — 포털 정보공유의 활용 사례를 표로 모아 보고 숨김 · 다시 게시 · 삭제를 한다.
 *
 * 활용 사례 관리 권한(usecases.manage, 미설정이면 관리자만)을 받은 사람에게 열린다 — 이 권한이 있어야 숨긴 사례와
 * 남의 사례를 다룰 수 있다. 2단계: 등록 · 고치기는 콘솔 안(`/console/portal/use-cases/new` · `/{id}/edit`), 여러 건 고르기 · 한꺼번에 처리.
 * 연결 자산 중 지워진 데이터셋이 있으면 경고로 보인다(서버는 데이터셋만 있는지 확인한다).
 */

import Link from "next/link"
import { useCallback, useEffect, useState } from "react"
import { AlertTriangle, Eye, EyeOff, Pencil, Plus, Trash2 } from "lucide-react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@workspace/ui/components/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { cn } from "@workspace/ui/lib/utils"

import { useConfirm } from "@/components/confirm-provider"
import { DashboardHeader } from "@/components/dashboard-header"
import { GridPagination } from "@/components/grid-pagination"
import { Tip } from "@/components/tip"
import {
  bulkUseCases, deleteUseCase, fetchUseCases, setUseCaseStatus,
  type UseCaseBulkAction, type UseCaseItem, type UseCasePage, type UseCaseType,
} from "@/features/hub/board-api"
import { ASSET_KIND_LABEL, USE_CASE_TYPES } from "@/features/hub/board-format"
import {
  BulkBar, bulkMessage, formatDate, PortalLink, ReloadButton, SearchBox, SelectAllBox, StatCards, TableNote, useSelection,
  type BulkAction,
} from "@/features/portal-ops/shared"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

const COLS = 10
const BASE = "/console/portal/use-cases"

const BULK: BulkAction<UseCaseBulkAction>[] = [
  { action: "hide", label: "숨기기" },
  { action: "publish", label: "다시 게시" },
  { action: "delete", label: "삭제", destructive: true },
]

type StatusFilter = "all" | "PUBLISHED" | "HIDDEN"

const TYPE_LABEL: Record<string, string> = Object.fromEntries(USE_CASE_TYPES.map((t) => [t.key, t.label]))

export default function PortalUseCasesPage() {
  const askConfirm = useConfirm()
  const [data, setData] = useState<UseCasePage | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<StatusFilter>("all")
  const [type, setType] = useState<UseCaseType | "all">("all")
  const [query, setQuery] = useState("")
  const [q, setQ] = useState("")
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [busy, setBusy] = useState<number | null>(null)
  const [bulkBusy, setBulkBusy] = useState(false)
  const sel = useSelection(`${status}|${type}|${q}|${page}|${pageSize}`)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await fetchUseCases({
        status: status === "all" ? null : status, type: type === "all" ? null : type, q, page, page_size: pageSize,
      }))
    } catch (e) {
      setError(errorMessage(e) ?? "활용 사례를 불러오지 못했습니다.")
    } finally {
      setLoading(false)
    }
  }, [status, type, q, page, pageSize])

  useEffect(() => { load() }, [load])

  const sc = data?.status_counts ?? {}
  const published = data ? sc.PUBLISHED ?? 0 : null
  const hidden = data ? sc.HIDDEN ?? 0 : null

  const rowIds = data?.items.map((u) => u.id) ?? []

  async function runBulk(a: BulkAction<UseCaseBulkAction>) {
    const ids = rowIds.filter((i) => sel.picked.has(i))
    if (ids.length === 0) return
    if (a.action === "delete") {
      const ok = await askConfirm({
        title: "활용 사례 삭제", description: `고른 사례 ${ids.length}건을 지웁니다(댓글 · 사용 데이터 연결도 함께). 되돌릴 수 없습니다.`,
        confirmText: "삭제", destructive: true,
      })
      if (!ok) return
    }
    setBulkBusy(true)
    try {
      const r = await bulkUseCases(ids, a.action)
      notifySuccess(bulkMessage(a.label, r.done, r.missing))
      sel.clear()
      if (a.action === "delete" && ids.length === rowIds.length && page > 1) setPage(page - 1)
      else await load()
    } catch (e) {
      notifyError(e, "활용 사례를 한꺼번에 바꾸지 못했습니다.")
    } finally {
      setBulkBusy(false)
    }
  }

  async function toggle(u: UseCaseItem) {
    const next = u.status === "PUBLISHED" ? "HIDDEN" : "PUBLISHED"
    setBusy(u.id)
    try {
      await setUseCaseStatus(u.id, next)
      notifySuccess(next === "HIDDEN" ? "사례를 숨겼습니다." : "사례를 다시 게시했습니다.")
      await load()
    } catch (e) {
      notifyError(e, "활용 사례 상태를 바꾸지 못했습니다.")
    } finally {
      setBusy(null)
    }
  }

  async function remove(u: UseCaseItem) {
    const ok = await askConfirm({
      title: "활용 사례 삭제",
      description: `"${u.title}" 사례를 지웁니다. 되돌릴 수 없습니다. 잠시 내리려면 숨기기를 쓰세요.`,
      confirmText: "삭제", destructive: true,
    })
    if (!ok) return
    setBusy(u.id)
    try {
      await deleteUseCase(u.id)
      notifySuccess("활용 사례를 지웠습니다.")
      if (data?.items.length === 1 && page > 1) setPage(page - 1)
      else await load()
    } catch (e) {
      notifyError(e, "활용 사례를 지우지 못했습니다.")
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <DashboardHeader title="활용 사례" />
      <div className="flex flex-1 flex-col gap-4 p-4">
        <p className="text-sm">
          사용자 포털 › 정보공유 › 활용 사례를 모아 관리합니다. 사례는 사용자가 올리면 바로 게시되고, 맞지 않는 사례는 여기서 숨기거나 지웁니다.
          숨긴 사례는 작성자와 관리 권한이 있는 사람만 봅니다. 여러 건을 골라 한꺼번에 처리할 수 있고, 제목을 누르면 포털 화면을 새 탭으로 엽니다.
        </p>

        <StatCards<StatusFilter>
          value={status}
          onChange={(v) => { setStatus(v); setPage(1) }}
          cards={[
            { value: "all", label: "전체", count: published === null || hidden === null ? null : published + hidden },
            { value: "PUBLISHED", label: "게시", count: published, note: "포털에 보이는 사례" },
            { value: "HIDDEN", label: "숨김", count: hidden, note: "작성자 · 관리자만 보는 사례", warn: true },
          ]}
        />

        <div className="flex flex-wrap items-center gap-2">
          <Select value={type} onValueChange={(v) => { setType(v as UseCaseType | "all"); setPage(1) }}>
            <SelectTrigger className="h-8 w-44" aria-label="유형"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">모든 유형</SelectItem>
              {USE_CASE_TYPES.map((t) => <SelectItem key={t.key} value={t.key}>{t.label}</SelectItem>)}
            </SelectContent>
          </Select>
          <SearchBox value={query} onChange={setQuery} onSearch={() => { setQ(query.trim()); setPage(1) }} placeholder="제목 · 요약 · 내용 · 팀 검색" />
          <div className="ml-auto flex items-center gap-2">
            <ReloadButton onClick={load} loading={loading} />
            <PortalLink href="/portal/use-cases" button>포털에서 보기</PortalLink>
            <Button asChild size="sm">
              <Link href={`${BASE}/new`}><Plus className="mr-1 h-3.5 w-3.5" aria-hidden />사례 등록</Link>
            </Button>
          </div>
        </div>

        <BulkBar count={sel.picked.size} actions={BULK} busy={bulkBusy} onRun={runBulk} onClear={sel.clear} />

        <div className="overflow-hidden rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-10"><SelectAllBox ids={rowIds} picked={sel.picked} setAll={sel.setAll} /></TableHead>
                <TableHead className="w-28">유형</TableHead>
                <TableHead>제목</TableHead>
                <TableHead className="w-36">업무 분야</TableHead>
                <TableHead className="w-28">연결 자산</TableHead>
                <TableHead className="w-20">상태</TableHead>
                <TableHead className="w-16 text-right">조회</TableHead>
                <TableHead className="w-32">작성자 · 팀</TableHead>
                <TableHead className="w-24">등록일</TableHead>
                <TableHead className="w-28"><span className="sr-only">관리</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {loading && !data && <TableNote colSpan={COLS}>불러오는 중…</TableNote>}
              {error && <TableNote colSpan={COLS} tone="error">{error}</TableNote>}
              {data && !error && data.items.length === 0 && <TableNote colSpan={COLS}>해당하는 활용 사례가 없습니다.</TableNote>}
              {data && !error && data.items.map((u) => {
                const missing = u.assets.filter((a) => a.exists === false)
                return (
                  <TableRow key={u.id} data-state={sel.picked.has(u.id) ? "selected" : undefined}
                    className={cn("align-top", u.status === "HIDDEN" && "bg-muted/40")}>
                    <TableCell>
                      <Checkbox aria-label={`${u.title} 고르기`} checked={sel.picked.has(u.id)} onCheckedChange={() => sel.toggle(u.id)} />
                    </TableCell>
                    <TableCell className="text-xs">{TYPE_LABEL[u.case_type] ?? u.case_type}</TableCell>
                    <TableCell className="whitespace-normal">
                      <PortalLink href={`/portal/use-cases/${u.id}`} className="font-medium">{u.title}</PortalLink>
                      {u.summary && <div className="mt-0.5 line-clamp-1 text-xs">{u.summary}</div>}
                    </TableCell>
                    <TableCell className="whitespace-normal text-xs">{u.category?.path ?? "-"}</TableCell>
                    <TableCell className="text-xs">
                      <Tip label={u.assets.length ? u.assets.map((a) => `${ASSET_KIND_LABEL[a.kind]} ${a.label ?? a.ref}`).join(" · ") : "연결한 자산 없음"}>
                        <span className="tabular-nums">{u.assets.length}개</span>
                      </Tip>
                      {missing.length > 0 && (
                        <Tip label={`지워진 자산: ${missing.map((a) => a.label ?? a.ref).join(" · ")}`}>
                          <span className="ml-1.5 inline-flex items-center gap-0.5 text-amber-600">
                            <AlertTriangle className="h-3 w-3" aria-hidden />{missing.length}개 없음
                          </span>
                        </Tip>
                      )}
                    </TableCell>
                    <TableCell>
                      {u.status === "PUBLISHED" ? <Badge variant="success">게시</Badge> : <Badge variant="secondary">숨김</Badge>}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{u.view_count}</TableCell>
                    <TableCell className="break-all text-xs">
                      <div>{u.author_name ?? u.author}</div>
                      {u.team && <div>{u.team}</div>}
                    </TableCell>
                    <TableCell className="text-xs">{formatDate(u.created_at)}</TableCell>
                    <TableCell>
                      <div className="flex items-center justify-end gap-0.5">
                        <Tip label={u.status === "PUBLISHED" ? "숨기기" : "다시 게시"}>
                          <Button variant="ghost" size="icon" className="h-7 w-7" disabled={busy === u.id}
                            aria-label={u.status === "PUBLISHED" ? "숨기기" : "다시 게시"} onClick={() => toggle(u)}>
                            {u.status === "PUBLISHED" ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                          </Button>
                        </Tip>
                        <Tip label="고치기">
                          <Button asChild variant="ghost" size="icon" className="h-7 w-7" aria-label="고치기">
                            <Link href={`${BASE}/${u.id}/edit`}><Pencil className="h-3.5 w-3.5" /></Link>
                          </Button>
                        </Tip>
                        <Tip label="삭제">
                          <Button variant="ghost" size="icon" className="h-7 w-7 text-destructive" disabled={busy === u.id}
                            aria-label="삭제" onClick={() => remove(u)}>
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </Tip>
                      </div>
                    </TableCell>
                  </TableRow>
                )
              })}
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
