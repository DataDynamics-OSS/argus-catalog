"use client"

import { datasourceTypeLabel } from "@/features/datasources/datasource-configs"
import { useRouter } from "next/navigation"
import { useCallback, useEffect, useState } from "react"
import Link from "next/link"
import { Bell, Brain, Store } from "lucide-react"

import { StatusBadge } from "@workspace/ui/components/status-badge"
import { Button } from "@workspace/ui/components/button"
import { Popover, PopoverContent, PopoverTrigger } from "@workspace/ui/components/popover"
import { Separator } from "@workspace/ui/components/separator"
import { SidebarTrigger } from "@workspace/ui/components/sidebar"
import {
  Tooltip, TooltipContent, TooltipTrigger,
} from "@workspace/ui/components/tooltip"
import { authFetch } from "@/features/auth/auth-fetch"
import { SEVERITY_LABEL } from "@/features/alerts/labels"
import { onAlertsChanged } from "@/features/alerts/events"
import { HelpButton } from "@/features/help/help-button"
import { TourButton } from "@/features/tour/tour-button"
import { usePermissions } from "@/features/permissions/use-permissions"
import {
  fetchMyNotifications, markAllMyNotificationsRead, markMyNotificationRead, type MyNotification,
} from "@/features/notifications/api"
import { SearchInput } from "@/components/search-input"
import { PORTAL_PATH } from "@/lib/portal-entry"
import { linkForArea } from "@/features/notifications/area-link"

type AlertSummary = {
  total_open: number
  breaking_count: number
  warning_count: number
  info_count: number
}

type AlertItem = {
  id: number
  severity: string
  change_summary: string
  source_dataset_name: string | null
  source_datasource_type: string | null
  entity_type?: string | null
  entity_ref?: string | null
  affected_dataset_name: string | null
  affected_datasource_type: string | null
  created_at: string
}

interface DashboardHeaderProps {
  title: string
  /** 검색 결과 화면에서 현재 검색어를 검색창에 채워 둔다(다듬어 다시 검색하기 쉽게). */
  searchQuery?: string
}

export function DashboardHeader({ title, searchQuery }: DashboardHeaderProps) {
  const router = useRouter()
  const [query, setQuery] = useState(searchQuery ?? "")
  useEffect(() => {
    if (searchQuery !== undefined) setQuery(searchQuery)
  }, [searchQuery])
  const [summary, setSummary] = useState<AlertSummary | null>(null)
  const [recentAlerts, setRecentAlerts] = useState<AlertItem[]>([])
  const [popoverOpen, setPopoverOpen] = useState(false)
  // 알림 메뉴가 닫힌 역할에는 벨을 보이지 않고 요약도 조회하지 않는다(DEF-064)
  const { loaded: permsLoaded, isMenuAllowed } = usePermissions()
  const alertsAllowed = permsLoaded && isMenuAllowed("alerts")
  // 내 알림(TODO-159 · TODO-081) — 알림 메뉴 권한과 상관없이 본인에게 온 알림(멘션 · 받는 알림 규칙)
  const [mine, setMine] = useState<MyNotification[]>([])
  const [myUnread, setMyUnread] = useState(0)
  const [tab, setTab] = useState<"mine" | "alerts">("mine")

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" && query.trim()) {
      router.push(`/console/search?q=${encodeURIComponent(query.trim())}`)
    }
  }

  // Fetch alert summary periodically
  const fetchSummary = useCallback(async () => {
    try {
      const resp = await authFetch("/api/v1/alerts/summary")
      if (resp.ok) setSummary(await resp.json())
    } catch { /* ignore */ }
  }, [])

  useEffect(() => {
    if (!alertsAllowed) return
    fetchSummary()
    const interval = setInterval(fetchSummary, 30000) // every 30s
    return () => clearInterval(interval)
  }, [fetchSummary, alertsAllowed])

  const fetchRecent = useCallback(() => {
    authFetch("/api/v1/alerts?status=OPEN&page_size=5")
      .then(r => (r.ok ? r.json() : { items: [] }))
      .then(data => setRecentAlerts(data.items || []))
      .catch(() => {})
  }, [])

  // Fetch recent alerts when popover opens
  useEffect(() => {
    if (popoverOpen) fetchRecent()
  }, [popoverOpen, fetchRecent])

  // 알림 화면에서 상태를 바꾸면 30초 주기를 기다리지 않고 바로 반영
  useEffect(() => onAlertsChanged(() => {
    if (!alertsAllowed) return
    fetchSummary()
    if (popoverOpen) fetchRecent()
  }), [fetchSummary, fetchRecent, popoverOpen, alertsAllowed])

  const fetchMine = useCallback(async () => {
    try {
      const page = await fetchMyNotifications(10)
      setMine(page.items)
      setMyUnread(page.unread)
    } catch { /* 다음 주기에 다시 */ }
  }, [])

  useEffect(() => {
    if (!permsLoaded) return
    void fetchMine()
    const interval = setInterval(fetchMine, 30000)
    return () => clearInterval(interval)
  }, [fetchMine, permsLoaded])

  // 벨을 열면 내 알림을 새로 읽고, 읽지 않은 내 알림이 있거나 알림 메뉴가 없으면 내 알림 탭부터
  const openPopover = (open: boolean) => {
    setPopoverOpen(open)
    if (!open) return
    void fetchMine()
    setTab(myUnread > 0 || !alertsAllowed ? "mine" : "alerts")
  }

  const openMine = async (n: MyNotification) => {
    setPopoverOpen(false)
    if (!n.read_at) {
      setMine((rows) => rows.map((r) => (r.id === n.id ? { ...r, read_at: new Date().toISOString() } : r)))
      try { setMyUnread(await markMyNotificationRead(n.id)) } catch { /* 다음 조회에 맞춰진다 */ }
    }
    // 결재 알림은 콘솔 결재함으로(TODO-UI-027) — 결재함 메뉴가 막혔으면 원래 링크(포털 결재 화면)로
    if (n.link) router.push(isMenuAllowed("my-approvals") ? linkForArea(n.link, "console") : n.link)
  }

  const readAll = async () => {
    try {
      await markAllMyNotificationsRead()
      setMyUnread(0)
      setMine((rows) => rows.map((r) => (r.read_at ? r : { ...r, read_at: new Date().toISOString() })))
    } catch { /* ignore */ }
  }

  const totalOpen = alertsAllowed ? summary?.total_open ?? 0 : 0
  const badge = myUnread + totalOpen

  return (
    <header className="sticky top-0 z-20 flex h-16 shrink-0 items-center gap-2 border-b bg-background px-4">
      <SidebarTrigger className="-ml-1" />
      <Separator orientation="vertical" className="mr-2 h-4" />
      <div className="flex flex-1 items-center gap-2">
        <h1 className="text-xl font-semibold leading-none">{title}</h1>
      </div>
      <div className="flex items-center gap-2 ml-auto">
        {/* Notification Bell — 내 알림은 누구나, 열린 알림(전체)은 알림 메뉴 권한이 있을 때만(DEF-064) */}
        {permsLoaded && (
        <Popover open={popoverOpen} onOpenChange={openPopover}>
          <PopoverTrigger asChild>
            <Button aria-label={myUnread > 0 ? `알림 — 읽지 않은 내 알림 ${myUnread}건` : "알림"} variant="ghost" size="icon"
              className="relative h-9 w-9" data-tour="alerts">
              <Bell className="h-4 w-4" />
              {badge > 0 && (
                <span className={`absolute -top-0.5 -right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-sm font-bold text-white ${
                  (summary?.breaking_count ?? 0) > 0 && totalOpen > 0
                    ? "bg-red-500"
                    : totalOpen > 0 ? "bg-amber-500" : "bg-primary"
                }`}>
                  {badge > 99 ? "99+" : badge}
                </span>
              )}
            </Button>
          </PopoverTrigger>
          <PopoverContent className="w-[460px] p-0" align="end">
            <div className="flex items-center gap-1 border-b px-2 pt-2" role="tablist">
              <HeaderTab active={tab === "mine"} onClick={() => setTab("mine")}>
                내 알림{myUnread > 0 && <span className="ml-1 rounded-full bg-primary px-1.5 text-xs text-primary-foreground">{myUnread}</span>}
              </HeaderTab>
              {alertsAllowed && (
                <HeaderTab active={tab === "alerts"} onClick={() => setTab("alerts")}>
                  열린 알림{totalOpen > 0 && <span className="ml-1 text-xs text-muted-foreground">{totalOpen}</span>}
                </HeaderTab>
              )}
            </div>
            {tab === "mine" || !alertsAllowed ? (
              <MyNotificationList items={mine} unread={myUnread} onOpen={openMine} onReadAll={readAll} />
            ) : (
            <>
            <div className="flex items-center justify-between px-4 py-3 border-b">
              <span className="text-sm font-medium">알림</span>
              <div className="flex items-center gap-1.5">
                {(summary?.breaking_count ?? 0) > 0 && (
                  <StatusBadge tone="danger">
                    {SEVERITY_LABEL.BREAKING} {summary!.breaking_count}
                  </StatusBadge>
                )}
                {(summary?.warning_count ?? 0) > 0 && (
                  <StatusBadge tone="warning">
                    {SEVERITY_LABEL.WARNING} {summary!.warning_count}
                  </StatusBadge>
                )}
              </div>
            </div>

            <div className="max-h-80 overflow-y-auto">
              {recentAlerts.length === 0 ? (
                <div className="px-4 py-8 text-center text-sm text-muted-foreground">
                  열려 있는 알림이 없습니다
                </div>
              ) : (
                recentAlerts.map(alert => (
                  <button
                    key={alert.id}
                    type="button"
                    onClick={() => {
                      setPopoverOpen(false)
                      router.push(`/console/alerts?alert=${alert.id}`)
                    }}
                    className="w-full text-left px-4 py-3 border-b last:border-b-0 hover:bg-muted/50 transition-colors"
                  >
                    <div className="flex items-start gap-2">
                      <SeverityDot severity={alert.severity} />
                      <div className="flex-1 min-w-0">
                        <p className="text-sm font-medium truncate">
                          {alert.change_summary}
                        </p>
                        <p className="text-sm mt-0.5">
                          {alert.entity_ref && `${alert.entity_type === "mcp_deployment" ? "MCP 배포" : alert.entity_type === "datasource" ? "데이터 소스" : alert.entity_type === "quality_job" ? "품질 진단 작업" : alert.entity_type} ${alert.entity_ref}`}
                          {alert.source_datasource_type && datasourceTypeLabel(alert.source_datasource_type)}
                          {alert.source_dataset_name && `.${alert.source_dataset_name}`}
                          {alert.affected_dataset_name && ` → ${datasourceTypeLabel(alert.affected_datasource_type)}.${alert.affected_dataset_name}`}
                        </p>
                        <p className="text-sm mt-0.5">
                          {formatTimeAgo(alert.created_at)}
                        </p>
                      </div>
                    </div>
                  </button>
                ))
              )}
            </div>

            {totalOpen > 0 && (
              <div className="border-t px-4 py-2">
                <Button
                  variant="ghost"
                  size="sm"
                  className="w-full text-sm"
                  onClick={() => {
                    setPopoverOpen(false)
                    router.push("/console/alerts")
                  }}
                >
                  전체 알림 보기
                </Button>
              </div>
            )}
            </>
            )}
          </PopoverContent>
        </Popover>
        )}

        {/* Search */}
        <SearchInput
          data-tour="header-search"
          className="hidden w-96 md:block"
          placeholder="이름·설명·의미로 데이터셋 검색…"
          aria-label="데이터셋 검색"
          maxLength={500} // 통합 검색 API q 최대 길이(초과 시 422)
          value={query}
          onValueChange={setQuery}
          onKeyDown={handleKeyDown}
        />
        <Tooltip>
          <TooltipTrigger asChild>
            <div className="hidden md:flex items-center">
              <Brain className="h-4 w-4 text-purple-500" />
            </div>
          </TooltipTrigger>
          <TooltipContent>하이브리드 검색 (키워드 + 의미 기반)</TooltipContent>
        </Tooltip>
        {/* 사용자 포털로 가기(TODO-UI-002) */}
        <Tooltip>
          <TooltipTrigger asChild>
            <Button asChild variant="ghost" size="icon" className="h-9 w-9" aria-label="사용자 포털">
              <Link href={PORTAL_PATH}>
                <Store className="h-4 w-4" />
              </Link>
            </Button>
          </TooltipTrigger>
          <TooltipContent>사용자 포털</TooltipContent>
        </Tooltip>
        {/* 기능별 화면 투어(TODO-UI-001) — 도움말 왼쪽 */}
        <TourButton />
        {/* 화면별 도움말 — 좁은 화면에서도 보인다 */}
        <HelpButton />
      </div>
    </header>
  )
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function HeaderTab({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" role="tab" aria-selected={active} onClick={onClick}
      className={`-mb-px border-b-2 px-3 py-2 text-sm ${active ? "border-primary font-medium" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
      {children}
    </button>
  )
}

/** 내 알림 목록 — 읽지 않은 것은 굵게 · 점, 누르면 읽음으로 바꾸고 그 화면으로. */
function MyNotificationList({ items, unread, onOpen, onReadAll }: {
  items: MyNotification[]
  unread: number
  onOpen: (n: MyNotification) => void
  onReadAll: () => void
}) {
  return (
    <>
      <div className="max-h-80 overflow-y-auto">
        {items.length === 0 ? (
          <div className="px-4 py-8 text-center text-sm text-muted-foreground">
            받은 알림이 없습니다 — 댓글에서 누군가 나를 @언급하면 여기에 보입니다
          </div>
        ) : items.map((n) => (
          <button key={n.id} type="button" onClick={() => onOpen(n)}
            className="w-full border-b px-4 py-3 text-left transition-colors last:border-b-0 hover:bg-muted/50">
            <div className="flex items-start gap-2">
              <span className={`mt-1.5 h-2 w-2 flex-shrink-0 rounded-full ${n.read_at ? "bg-transparent" : "bg-primary"}`} />
              <div className="min-w-0 flex-1">
                <p className={`line-clamp-2 text-sm ${n.read_at ? "text-muted-foreground" : "font-medium"}`}>{n.title}</p>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {n.kind === "MENTION" ? "멘션" : n.kind === "NOTICE" ? "공지" : n.kind === "REQUEST" ? "요청" : "알림"}{n.created_at && ` · ${formatTimeAgo(n.created_at)}`}
                </p>
              </div>
            </div>
          </button>
        ))}
      </div>
      {unread > 0 && (
        <div className="border-t px-4 py-2">
          <Button variant="ghost" size="sm" className="w-full text-sm" onClick={onReadAll}>모두 읽음으로</Button>
        </div>
      )}
    </>
  )
}

function SeverityDot({ severity }: { severity: string }) {
  const color = severity === "BREAKING"
    ? "bg-red-500"
    : severity === "WARNING"
      ? "bg-amber-500"
      : "bg-blue-400"

  return <span className={`mt-1.5 flex-shrink-0 w-2 h-2 rounded-full ${color}`} />
}

function formatTimeAgo(dateStr: string): string {
  const diff = Date.now() - new Date(dateStr).getTime()
  const mins = Math.floor(diff / 60000)
  if (mins < 1) return "방금 전"
  if (mins < 60) return `${mins}분 전`
  const hours = Math.floor(mins / 60)
  if (hours < 24) return `${hours}시간 전`
  const days = Math.floor(hours / 24)
  return `${days}일 전`
}
