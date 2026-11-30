"use client"

/**
 * 댓글 @멘션(TODO-081) — TipTap Mention 확장 + 사용자 제안 목록.
 *
 * `@` 뒤에 이름 · 아이디를 치면 활성 사용자를 찾아 보여 주고, 고르면
 * `<span class="mention" data-type="mention" data-id="username" data-label="표시명">@표시명</span>` 을 넣는다.
 * 저장할 때 서버가 `data-id` 를 읽어 새로 멘션된 사람의 '내 알림' 에 남긴다(backend `app/notifications`).
 */

import { forwardRef, useEffect, useImperativeHandle, useState } from "react"
import { ReactRenderer } from "@tiptap/react"
import { Mention } from "@tiptap/extension-mention"
import type { SuggestionKeyDownProps, SuggestionProps } from "@tiptap/suggestion"

import { cn } from "@workspace/ui/lib/utils"
import { fetchUsers } from "@/features/users/api"

export type MentionItem = { id: string; label: string; hint?: string }

const LIMIT = 8
const DEBOUNCE_MS = 150

/** 표시명 — 화면의 다른 곳과 같은 "성이름", 이름이 없으면 아이디. */
export function mentionLabel(u: { username: string; firstName?: string; lastName?: string }): string {
  return `${u.lastName ?? ""}${u.firstName ?? ""}`.trim() || u.username
}

let timer: ReturnType<typeof setTimeout> | undefined

/** 검색어로 활성 사용자를 찾는다 — 빠르게 칠 때는 마지막 입력만 묻는다. 실패하면 빈 목록. */
function searchUsers(query: string): Promise<MentionItem[]> {
  clearTimeout(timer)
  return new Promise((resolve) => {
    timer = setTimeout(() => {
      fetchUsers({ search: query.trim() || undefined, status: "active", pageSize: LIMIT })
        .then((r) => resolve(r.items.map((u) => ({
          id: u.username,
          label: mentionLabel(u),
          hint: [u.username, u.department].filter(Boolean).join(" · "),
        }))))
        .catch(() => resolve([]))
    }, query ? DEBOUNCE_MS : 0)
  })
}

type ListHandle = { onKeyDown: (props: SuggestionKeyDownProps) => boolean }

const MentionList = forwardRef<ListHandle, SuggestionProps<MentionItem>>(function MentionList(props, ref) {
  const [active, setActive] = useState(0)
  useEffect(() => setActive(0), [props.items])

  const pick = (i: number) => {
    const item = props.items[i]
    if (item) props.command({ id: item.id, label: item.label })
  }

  useImperativeHandle(ref, () => ({
    onKeyDown: ({ event }) => {
      if (props.items.length === 0) return false
      if (event.key === "ArrowDown") { setActive((a) => (a + 1) % props.items.length); return true }
      if (event.key === "ArrowUp") { setActive((a) => (a + props.items.length - 1) % props.items.length); return true }
      if (event.key === "Enter" || event.key === "Tab") { pick(active); return true }
      return false
    },
  }))

  return (
    <div role="listbox" aria-label="멘션할 사용자"
      className="max-h-64 w-64 overflow-auto rounded-md border bg-popover p-1 text-sm text-popover-foreground shadow-md">
      {props.items.length === 0 ? (
        <p className="px-2 py-1.5 text-xs text-muted-foreground">
          {props.query ? "일치하는 사용자가 없습니다." : "이름이나 아이디를 입력하세요."}
        </p>
      ) : props.items.map((item, i) => (
        <button
          key={item.id}
          type="button"
          role="option"
          aria-selected={i === active}
          onMouseDown={(e) => { e.preventDefault(); pick(i) }}
          onMouseEnter={() => setActive(i)}
          className={cn("flex w-full flex-col items-start rounded px-2 py-1 text-left", i === active && "bg-accent")}
        >
          <span className="font-medium">{item.label}</span>
          {item.hint && <span className="text-xs text-muted-foreground">{item.hint}</span>}
        </button>
      ))}
    </div>
  )
})

/** 제안 목록을 커서 아래에 띄운다 — body 에 고정 위치로, 화면 오른쪽 · 아래를 넘지 않게. */
function place(el: HTMLElement, rect: DOMRect | null | undefined) {
  if (!rect) return
  const width = el.offsetWidth || 256
  const height = el.offsetHeight || 0
  const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8))
  const below = rect.bottom + 4
  const top = below + height > window.innerHeight - 8 && rect.top - height - 4 > 8 ? rect.top - height - 4 : below
  el.style.left = `${left}px`
  el.style.top = `${top}px`
}

export const CommentMention = Mention.configure({
  HTMLAttributes: { class: "mention" },
  deleteTriggerWithBackspace: true,
  suggestion: {
    char: "@",
    items: ({ query }) => searchUsers(query),
    render: () => {
      let renderer: ReactRenderer<ListHandle, SuggestionProps<MentionItem>> | null = null
      let box: HTMLDivElement | null = null
      return {
        onStart: (props) => {
          renderer = new ReactRenderer(MentionList, { props, editor: props.editor })
          box = document.createElement("div")
          box.style.position = "fixed"
          box.style.zIndex = "60"
          box.appendChild(renderer.element)
          document.body.appendChild(box)
          place(box, props.clientRect?.())
        },
        onUpdate: (props) => {
          renderer?.updateProps(props)
          if (box) place(box, props.clientRect?.())
        },
        onKeyDown: (props) => {
          if (props.event.key === "Escape") { box?.remove(); box = null; return true }
          return renderer?.ref?.onKeyDown(props) ?? false
        },
        onExit: () => {
          box?.remove()
          box = null
          renderer?.destroy()
          renderer = null
        },
      }
    },
  },
})
