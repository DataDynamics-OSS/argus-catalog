"use client"

/**
 * 자주 묻는 질문 추가 · 수정(TODO-UI-004) — 포털 FAQ 화면과 관리 콘솔 › 포털 운영 › 자주 묻는 질문(TODO-UI-024)이 함께 쓴다.
 */

import { useState, type FormEvent } from "react"

import { notifyError, notifySuccess } from "@/lib/notify"

import { createFaq, type FaqInput, type FaqItem, updateFaq } from "./board-api"
import { isBlankHtml } from "./board-format"
import { BoardEditor, FormRow, useBoardStyle } from "./board-ui"

/** 질문 추가 · 수정 — 목록 안에서 펼쳐 쓴다. 분야는 있는 것에서 고르거나 새로 적는다. */
export function FaqEditor({ categories, item, nextOrder, onDone }: {
  categories: string[]
  item?: FaqItem
  /** 새 질문의 순서 기본값 — 맨 뒤(가장 큰 순서 + 1). 없으면 0 */
  nextOrder?: number
  onDone: (saved: boolean) => void
}) {
  const [form, setForm] = useState<FaqInput>({
    category: item?.category ?? categories[0] ?? "", question: item?.question ?? "", answer: item?.answer ?? "",
    sort_order: item?.sort_order ?? nextOrder ?? 0, published: item?.published ?? true,
  })
  const [saving, setSaving] = useState(false)
  const S = useBoardStyle()
  const [problem, setProblem] = useState<string | null>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!form.category.trim() || !form.question.trim() || isBlankHtml(form.answer)) {
      setProblem("분야 · 질문 · 답을 모두 입력해 주세요.")
      return
    }
    setSaving(true)
    try {
      const body = { ...form, category: form.category.trim(), question: form.question.trim() }
      if (item) await updateFaq(item.id, body)
      else await createFaq(body)
      notifySuccess(item ? "질문을 고쳤습니다." : "질문을 추가했습니다.")
      onDone(true)
    } catch (err) {
      notifyError(err, item ? "질문을 고치지 못했습니다." : "질문을 등록하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className={S.faqForm}>
      <FormRow label="분야" required htmlFor="faq-cat" help="있는 분야를 고르거나 새 이름을 적으면 새 분야가 됩니다.">
        <input id="faq-cat" list="faq-categories" value={form.category} maxLength={100} onChange={(e) => setForm({ ...form, category: e.target.value })} className={`${S.input} max-w-[320px]`} />
        <datalist id="faq-categories">{categories.map((c) => <option key={c} value={c} />)}</datalist>
      </FormRow>
      <FormRow label="질문" required htmlFor="faq-q">
        <input id="faq-q" value={form.question} maxLength={500} onChange={(e) => setForm({ ...form, question: e.target.value })} className={S.input} />
      </FormRow>
      <FormRow label="답" required>
        <BoardEditor initial={item?.answer} onChange={(html) => setForm((f) => ({ ...f, answer: html }))} placeholder="답을 입력하세요" />
      </FormRow>
      <FormRow label="순서 · 게시" help="순서가 작은 질문이 먼저 보입니다. 게시를 끄면 FAQ 쓰기 권한이 있는 사람만 봅니다.">
        <div className="flex flex-wrap items-center gap-4">
          <input type="number" aria-label="순서" value={form.sort_order} onChange={(e) => setForm({ ...form, sort_order: Number(e.target.value) || 0 })} className={`${S.input} w-24`} />
          <label className={`flex cursor-pointer items-center gap-1.5 ${S.choice}`}>
            <input type="checkbox" checked={form.published} onChange={(e) => setForm({ ...form, published: e.target.checked })} className={S.check} />
            게시
          </label>
        </div>
      </FormRow>
      {problem && <p className={`pt-3 text-sm ${S.error}`}>{problem}</p>}
      <div className={S.faqActions}>
        <button type="button" onClick={() => onDone(false)} className={S.secondaryBtn}>취소</button>
        <button type="submit" disabled={saving} className={S.primaryBtn}>{item ? "저장" : "추가"}</button>
      </div>
    </form>
  )
}
