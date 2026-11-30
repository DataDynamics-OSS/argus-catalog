// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, createElement, useEffect } from "react"
import { createRoot, type Root } from "react-dom/client"
import type { Editor } from "@tiptap/core"
import { EditorContent, useEditor } from "@tiptap/react"
import { StarterKit } from "@tiptap/starter-kit"

vi.mock("@/features/users/api", () => ({
  fetchUsers: vi.fn(async ({ search }: { search?: string }) => ({
    items: [
      { username: "kim", lastName: "김", firstName: "철수", department: "데이터팀" },
      { username: "kang", lastName: "", firstName: "", department: "" },
    ].filter((u) => !search || u.username.startsWith(search)),
    total: 2, page: 1, pageSize: 8,
  })),
}))

import { CommentMention, mentionLabel } from "./mention"

const tick = (ms = 250) => new Promise((r) => setTimeout(r, ms))

// ReactRenderer(제안 목록)는 React 의 EditorContent 안에서만 그려진다 — 실제 편집기처럼 React 로 띄운다
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let editor: Editor | null = null
let root: Root | null = null

function TestEditor({ onReady }: { onReady: (e: Editor) => void }) {
  const e = useEditor({ immediatelyRender: true, extensions: [StarterKit, CommentMention], content: "<p></p>" })
  useEffect(() => { if (e) onReady(e) }, [e, onReady])
  return createElement(EditorContent, { editor: e })
}

afterEach(() => {
  act(() => root?.unmount())
  root = null
  editor = null
  document.body.innerHTML = ""
})

function key(name: string) {
  editor!.view.dom.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true }))
}

describe("댓글 @멘션 (TODO-081)", () => {
  it("표시명은 성이름, 없으면 아이디", () => {
    expect(mentionLabel({ username: "kim", lastName: "김", firstName: "철수" })).toBe("김철수")
    expect(mentionLabel({ username: "kang" })).toBe("kang")
  })

  it("@ 로 사용자를 찾아 고르면 data-id 가 붙은 멘션이 들어간다", async () => {
    const el = document.createElement("div")
    document.body.appendChild(el)
    root = createRoot(el)
    await act(async () => { root!.render(createElement(TestEditor, { onReady: (e: Editor) => { editor = e } })) })
    await act(async () => {
      editor!.commands.focus()
      editor!.commands.insertContent("@k")
      await tick()
    })
    const list = document.querySelector('[role="listbox"]')
    expect(list).not.toBeNull()
    expect([...list!.querySelectorAll('[role="option"]')].map((o) => o.textContent)).toEqual([
      "김철수kim · 데이터팀", "kangkang",
    ])
    await act(async () => { key("ArrowDown"); key("ArrowUp"); key("Enter"); await tick(0) })
    const span = editor!.view.dom.querySelector('span[data-type="mention"]')!
    expect([span.getAttribute("data-id"), span.getAttribute("data-label"), span.textContent]).toEqual(["kim", "김철수", "@김철수"])
    expect(editor!.getHTML()).toContain('data-id="kim"')
    expect(document.querySelector('[role="listbox"]')).toBeNull()   // 고르면 목록이 닫힌다
  })
})
