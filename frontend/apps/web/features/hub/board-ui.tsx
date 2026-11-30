"use client"

/**
 * 정보공유 화면이 함께 쓰는 조각 — 내 권한, 안내 상자, 검색 줄, 상태 상자, 본문 보기 · 편집기(TODO-UI-004).
 */

import { createContext, useContext, useEffect, useState, type FormEvent, type ReactNode } from "react"
import { BarChart3, Cpu, Lightbulb, type LucideIcon, MonitorSmartphone, Search } from "lucide-react"

import { buttonVariants } from "@workspace/ui/components/button"
import { cn } from "@workspace/ui/lib/utils"

import { CommentEditor } from "@/components/comments"
import { SearchInput } from "@/components/search-input"
import { RichTextViewer } from "@/components/comments/rich-text-viewer"

import { type BoardAbilities, fetchBoardAbilities } from "./board-api"

const NONE: BoardAbilities = { notices_write: false, faq_write: false, usecases_write: false, usecases_manage: false }

/** 글쓰기 · 수정 버튼을 보일지 — 서버가 판정한 내 권한(불러오기 전에는 모두 false). */
export function useBoardAbilities(): BoardAbilities {
  const [ab, setAb] = useState<BoardAbilities>(NONE)
  useEffect(() => {
    let alive = true
    fetchBoardAbilities().then((a) => alive && setAb(a)).catch(() => undefined)
    return () => { alive = false }
  }, [])
  return ab
}

export function IntroBox({ children }: { children: ReactNode }) {
  return <p className="mb-8 rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px] leading-relaxed text-[#33363d]">{children}</p>
}

export function LoadingBox() {
  const inConsole = useContext(BoardStyleContext) === CONSOLE_STYLE
  return <p className={cn("py-16 text-center text-sm", inConsole ? "text-muted-foreground" : "text-[#464c53]")}>불러오는 중…</p>
}

export function ErrorBox({ message }: { message: string }) {
  const inConsole = useContext(BoardStyleContext) === CONSOLE_STYLE
  return (
    <p className={inConsole
      ? "rounded-md border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive"
      : "rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-6 py-5 text-[15px] text-[#8f1d1d]"}>{message}</p>
  )
}

export function EmptyBox({ children }: { children: ReactNode }) {
  return <p className="rounded-xl border border-[#cdd1d5] px-6 py-12 text-center text-[15px] text-[#464c53]">{children}</p>
}

/** 검색어 입력 + 검색 단추(목업 09 · 10 의 회색 상자 안 검색 줄). 플레이스홀더는 "○○ 검색…" 꼴. */
export function SearchRow({ initial, placeholder, onSearch }: {
  initial: string
  placeholder: string
  onSearch: (q: string) => void
}) {
  const [q, setQ] = useState(initial)
  useEffect(() => { setQ(initial) }, [initial])
  const submit = (e: FormEvent) => {
    e.preventDefault()
    onSearch(q.trim())
  }
  return (
    <form onSubmit={submit} role="search" className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
      <SearchInput
        value={q}
        onValueChange={setQ}
        onClear={() => { setQ(""); if (initial) onSearch("") }}
        placeholder={placeholder}
        aria-label="검색어"
        className="min-w-0 flex-1 sm:max-w-[440px]"
        inputClassName="h-10 bg-white text-[15px]"
      />
      <button type="submit" className="flex h-10 cursor-pointer items-center gap-1 rounded-md bg-[#063a74] px-5 font-bold text-white">
        <Search className="size-4" aria-hidden /> 검색
      </button>
    </form>
  )
}

export const PRIMARY_BTN = "inline-flex h-10 cursor-pointer items-center gap-1.5 rounded-md bg-[#063a74] px-4 text-[15px] font-bold text-white disabled:cursor-default disabled:opacity-50"
export const SECONDARY_BTN = "inline-flex h-10 cursor-pointer items-center gap-1.5 rounded-md border border-[#cdd1d5] bg-white px-4 text-[15px] text-[#1e2124] hover:border-[#063a74] disabled:cursor-default disabled:opacity-50"
export const DANGER_BTN = "inline-flex h-10 cursor-pointer items-center gap-1.5 rounded-md border border-[#f3c2c2] bg-white px-4 text-[15px] text-[#b3261e] hover:bg-[#fff6f6] disabled:cursor-default disabled:opacity-50"
export const INPUT = "h-10 w-full rounded-md border border-[#cdd1d5] bg-white px-3 text-[15px] outline-none focus:border-[#063a74]"

/**
 * 작성 화면 모양 — 포털(기본)과 관리 콘솔(TODO-UI-024). 작성 화면은 둘이 함께 쓰므로 색 · 크기를 여기서 고른다.
 * 콘솔은 ConsoleBoardStyle 로 감싸면 콘솔 입력 · 단추 모양과 어두운 테마를 따른다.
 */
export type BoardStyle = {
  form: string
  faqForm: string
  actions: string
  faqActions: string
  input: string
  primaryBtn: string
  secondaryBtn: string
  pickBtn: string
  choice: string
  check: string
  hint: string
  muted: string
  error: string
  warn: string
  searchInput: string
  line: string
  chip: string
  chipHover: string
  strong: string
}

const PORTAL_STYLE: BoardStyle = {
  form: "mx-auto max-w-[1060px] border-t-2 border-[#1e2124]",
  faqForm: "mb-6 rounded-xl border border-[#063a74] px-6 py-2",
  actions: "mt-6 flex flex-wrap justify-between gap-2",
  faqActions: "flex justify-end gap-2 py-4",
  input: INPUT,
  primaryBtn: PRIMARY_BTN,
  secondaryBtn: SECONDARY_BTN,
  pickBtn: "inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-md border border-[#063a74] px-2.5 py-1 text-sm font-bold text-[#063a74] disabled:cursor-default disabled:border-[#cdd1d5] disabled:text-[#8a949e]",
  choice: "text-[15px]",
  check: "size-4 accent-[#063a74]",
  hint: "text-[13px] text-[#464c53]",
  muted: "text-[#464c53]",
  error: "text-[#b3261e]",
  warn: "rounded-md bg-[#fff6f6] px-4 py-3 text-sm text-[#8f1d1d]",
  searchInput: "h-10 bg-white text-[15px]",
  line: "border-[#cdd1d5]",
  chip: "border-[#cdd1d5] bg-[#f4f5f6]",
  chipHover: "hover:bg-[#e6e8ea]",
  strong: "text-[15px]",
}

const CONSOLE_STYLE: BoardStyle = {
  form: "max-w-5xl border-t",
  faqForm: "max-w-5xl",
  // 콘솔 작성 화면은 오른쪽 끝에 취소 · 저장 순서(변경 요청 작성 등과 같음)
  actions: "flex flex-wrap justify-end gap-2 py-4",
  faqActions: "flex flex-wrap justify-end gap-2 py-4",
  input: "h-9 w-full min-w-0 rounded-md border border-input bg-transparent px-2.5 py-1 text-sm shadow-xs outline-none placeholder:text-placeholder focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 aria-invalid:border-destructive dark:bg-input/30",
  primaryBtn: cn(buttonVariants({ size: "sm" }), "cursor-pointer"),
  secondaryBtn: cn(buttonVariants({ variant: "outline", size: "sm" }), "cursor-pointer"),
  pickBtn: cn(buttonVariants({ variant: "outline", size: "xs" }), "cursor-pointer"),
  choice: "text-sm",
  check: "size-4 accent-primary",
  hint: "text-xs text-muted-foreground",
  muted: "text-muted-foreground",
  error: "text-destructive",
  warn: "rounded-md border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive",
  searchInput: "h-9 text-sm",
  line: "border-border",
  chip: "border-border bg-muted",
  chipHover: "hover:bg-accent",
  strong: "text-sm",
}

const BoardStyleContext = createContext<BoardStyle>(PORTAL_STYLE)

/** 관리 콘솔 안의 작성 화면 — 콘솔 모양으로 그린다. */
export function ConsoleBoardStyle({ children }: { children: ReactNode }) {
  return <BoardStyleContext.Provider value={CONSOLE_STYLE}>{children}</BoardStyleContext.Provider>
}

export function useBoardStyle(): BoardStyle {
  return useContext(BoardStyleContext)
}

/** 서버가 정화해 저장한 본문(댓글과 같은 뷰어 — 화면에서도 한 번 더 거른다). */
export function BoardContent({ html }: { html: string | null | undefined }) {
  if (!html) return null
  return <RichTextViewer html={html} className="text-[16px] leading-relaxed" />
}

/** 본문 편집기 — 댓글과 같은 리치 편집기(서식 · 표 · 이미지 붙여넣기), 제출은 바깥 폼이 한다. */
export function BoardEditor({ initial, onChange, placeholder }: { initial?: string | null; onChange: (html: string) => void; placeholder: string }) {
  const inConsole = useContext(BoardStyleContext) === CONSOLE_STYLE
  return (
    <div className={inConsole ? "rounded-md border border-input bg-background" : "rounded-md border border-[#cdd1d5] bg-white"}>
      <CommentEditor
        showCategory={false}
        hideActions
        placeholder={placeholder}
        initialContent={initial || undefined}
        onChange={onChange}
        onSubmit={async () => {}}
      />
    </div>
  )
}

/** 편집 화면의 한 줄 — 이름(필수 표시) · 입력 · 도움말. */
export function FormRow({ label, required, help, htmlFor, children }: {
  label: string
  required?: boolean
  help?: ReactNode
  htmlFor?: string
  children: ReactNode
}) {
  const inConsole = useContext(BoardStyleContext) === CONSOLE_STYLE
  return (
    <div className={inConsole
      ? "grid gap-2 border-b py-3 md:grid-cols-[160px_1fr] md:gap-6"
      : "grid gap-2 border-b border-[#e6e8ea] py-4 md:grid-cols-[180px_1fr] md:gap-6"}>
      <label htmlFor={htmlFor} className={inConsole ? "pt-2 text-sm font-medium" : "pt-2 text-[15px] font-bold"}>
        {label}{required && <span className={cn("ml-0.5", inConsole ? "text-destructive" : "text-[#b3261e]")} aria-label="필수">*</span>}
      </label>
      <div className="min-w-0">
        {children}
        {help && <p className={cn("mt-1.5", inConsole ? "text-xs text-muted-foreground" : "text-[13px] text-[#464c53]")}>{help}</p>}
      </div>
    </div>
  )
}

const USE_CASE_ICON: Record<string, LucideIcon> = { SERVICE: MonitorSmartphone, REPORT: BarChart3, MODEL: Cpu, ETC: Lightbulb }

/** 활용 사례 유형 아이콘(카드 머리 · 상세 머리). */
export function CaseTypeIcon({ type, className }: { type: string; className?: string }) {
  const Icon = USE_CASE_ICON[type] ?? Lightbulb
  return <Icon className={className} strokeWidth={1.6} aria-hidden />
}
