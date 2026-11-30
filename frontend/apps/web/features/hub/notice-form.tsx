"use client"

/**
 * 공지 작성 · 수정 화면(TODO-UI-004) — 구분, 제목, 작성 부서, 상단 고정, 중요(알림), 점검 기간, 본문. 초안 저장 · 게시.
 *
 * 입력 부분(NoticeFormBody)은 관리 콘솔 › 포털 운영(TODO-UI-024)도 함께 쓴다 — 저장 뒤 갈 곳과 취소 단추만 쓰는 쪽이 정한다.
 */

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect, useState, type FormEvent, type ReactNode } from "react"

import { useAuth } from "@/features/auth/auth-context"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

import { createNotice, fetchNotice, type NoticeCategory, type NoticeDetail, type NoticeInput, updateNotice } from "./board-api"
import { fromLocalInput, isBlankHtml, NOTICE_CATEGORIES, toLocalInput } from "./board-format"
import { BoardEditor, ErrorBox, FormRow, LoadingBox, SECONDARY_BTN, useBoardAbilities, useBoardStyle } from "./board-ui"
import { HubPageHead } from "./hub-page-head"
import { HUB_NOTICES_PATH } from "./menu"

type Form = {
  category: NoticeCategory
  title: string
  content: string
  pinned: boolean
  important: boolean
  department: string
  maintStart: string
  maintEnd: string
}

function toForm(n: NoticeDetail): Form {
  return {
    category: n.category, title: n.title, content: n.content, pinned: n.pinned, important: n.important,
    department: n.department ?? "", maintStart: toLocalInput(n.maint_start), maintEnd: toLocalInput(n.maint_end),
  }
}

/** 포털 공지 작성 · 수정 화면 — 저장하면 그 공지 상세로 간다. */
export function NoticeForm({ id }: { id?: number }) {
  const router = useRouter()
  const title = id ? "공지 수정" : "공지 작성"
  return (
    <HubPageHead trail={["정보공유", "공지사항", title]} title={title}>
      <NoticeFormBody
        id={id}
        onSaved={(saved) => router.push(`${HUB_NOTICES_PATH}/${saved.id}`)}
        cancel={<Link href={id ? `${HUB_NOTICES_PATH}/${id}` : HUB_NOTICES_PATH} className={SECONDARY_BTN}>취소</Link>}
      />
    </HubPageHead>
  )
}

/** 공지 입력 · 저장 — 저장하면 onSaved, 취소 단추는 cancel(링크 또는 단추). */
export function NoticeFormBody({ id, onSaved, cancel }: { id?: number; onSaved: (saved: NoticeDetail) => void; cancel: ReactNode }) {
  const { user } = useAuth()
  const ab = useBoardAbilities()
  const S = useBoardStyle()
  const [loaded, setLoaded] = useState<NoticeDetail | null>(null)
  const [form, setForm] = useState<Form | null>(id ? null : {
    category: "NOTICE", title: "", content: "", pinned: false, important: false, department: "", maintStart: "", maintEnd: "",
  })
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [problems, setProblems] = useState<Record<string, string>>({})

  useEffect(() => {
    if (!id) return
    fetchNotice(id).then((n) => { setLoaded(n); setForm(toForm(n)) }).catch((e) => setError(errorMessage(e) ?? "공지를 불러오지 못했습니다."))
  }, [id])

  // 새 글이면 작성 부서를 내 부서로 채운다(비어 있을 때만)
  useEffect(() => {
    if (id || !user?.department) return
    setForm((f) => (f && !f.department ? { ...f, department: user.department ?? "" } : f))
  }, [id, user?.department])

  if (error) return <ErrorBox message={error} />
  if (!form) return <LoadingBox />

  const set = <K extends keyof Form>(k: K, v: Form[K]) => {
    setForm({ ...form, [k]: v })
    setProblems((p) => ({ ...p, [k]: "" }))
  }

  const save = async (status: "DRAFT" | "PUBLISHED", e?: FormEvent) => {
    e?.preventDefault()
    const bad: Record<string, string> = {}
    if (!form.title.trim()) bad.title = "제목을 입력해 주세요."
    if (isBlankHtml(form.content)) bad.content = "본문을 입력해 주세요."
    if (form.category === "MAINT" && form.maintStart && form.maintEnd && form.maintEnd <= form.maintStart) {
      bad.maintEnd = "점검 종료는 시작보다 뒤여야 합니다."
    }
    setProblems(bad)
    if (Object.values(bad).some(Boolean)) return
    const body: NoticeInput = {
      category: form.category, title: form.title.trim(), content: form.content, pinned: form.pinned, important: form.important,
      department: form.department.trim() || null, status,
      maint_start: form.category === "MAINT" ? fromLocalInput(form.maintStart) : null,
      maint_end: form.category === "MAINT" ? fromLocalInput(form.maintEnd) : null,
    }
    setSaving(true)
    try {
      const saved = id ? await updateNotice(id, body) : await createNotice(body)
      notifySuccess(status === "DRAFT" ? "초안으로 저장했습니다." : saved.notified_at && !loaded?.notified_at ? "게시하고 모든 사용자에게 알림을 보냈습니다." : "게시했습니다.")
      onSaved(saved)
    } catch (err) {
      notifyError(err, id ? "공지를 고치지 못했습니다." : "공지를 등록하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  const published = loaded?.status === "PUBLISHED"
  const alreadyNotified = !!loaded?.notified_at

  return (
    <form onSubmit={(e) => save("PUBLISHED", e)} className={S.form}>
        {!ab.notices_write && (
          <p className={`mt-4 ${S.warn}`}>공지 작성 권한이 없습니다. 저장하면 거절됩니다 — 관리자에게 권한을 요청해 주세요.</p>
        )}
        <FormRow label="구분" required>
          <div role="radiogroup" aria-label="구분" className="flex flex-wrap gap-x-5 gap-y-2 pt-2">
            {NOTICE_CATEGORIES.map((c) => (
              <label key={c.key} title={c.help} className={`flex cursor-pointer items-center gap-1.5 ${S.choice}`}>
                <input type="radio" name="category" checked={form.category === c.key} onChange={() => set("category", c.key)} className={S.check} />
                {c.label}
              </label>
            ))}
          </div>
        </FormRow>
        <FormRow label="제목" required htmlFor="notice-title">
          <input id="notice-title" value={form.title} maxLength={300} onChange={(e) => set("title", e.target.value)} aria-invalid={!!problems.title || undefined} className={S.input} />
          {problems.title && <p className={`mt-1 text-sm ${S.error}`}>{problems.title}</p>}
        </FormRow>
        <FormRow label="작성 부서" htmlFor="notice-dept" help="목록의 '작성 부서' 칸에 보입니다.">
          <input id="notice-dept" value={form.department} maxLength={200} onChange={(e) => set("department", e.target.value)} className={`${S.input} max-w-[360px]`} />
        </FormRow>
        <FormRow label="표시">
          <div className={`flex flex-col gap-2 pt-2 ${S.choice}`}>
            <label className="flex cursor-pointer items-center gap-2">
              <input type="checkbox" checked={form.pinned} onChange={(e) => set("pinned", e.target.checked)} className={S.check} />
              상단 고정 <span className={S.hint}>— 목록 맨 위에 파란 줄로 늘 보입니다</span>
            </label>
            <label className="flex cursor-pointer items-center gap-2">
              <input type="checkbox" checked={form.important} disabled={alreadyNotified} onChange={(e) => set("important", e.target.checked)} className={S.check} />
              중요 공지 <span className={S.hint}>
                {alreadyNotified ? "— 이미 모든 사용자에게 알림을 보냈습니다(다시 보내지 않음)" : "— 게시할 때 모든 사용자의 '내 알림'에 한 번 보냅니다"}
              </span>
            </label>
          </div>
        </FormRow>
        {form.category === "MAINT" && (
          <FormRow label="점검 기간" help="시작 · 종료를 모두 넣으면 그 시간 동안 포털 위에 점검 안내 띠가 보입니다.">
            <div className="flex flex-wrap items-center gap-2">
              <input type="datetime-local" aria-label="점검 시작" value={form.maintStart} onChange={(e) => set("maintStart", e.target.value)} className={`${S.input} w-auto`} />
              <span>~</span>
              <input type="datetime-local" aria-label="점검 종료" value={form.maintEnd} onChange={(e) => set("maintEnd", e.target.value)} aria-invalid={!!problems.maintEnd || undefined} className={`${S.input} w-auto`} />
            </div>
            {problems.maintEnd && <p className={`mt-1 text-sm ${S.error}`}>{problems.maintEnd}</p>}
          </FormRow>
        )}
        <FormRow label="본문" required help="표 · 이미지 붙여넣기 · 링크를 쓸 수 있습니다. 첨부 파일은 받지 않으니 파일은 사내 문서함 링크로 넣어 주세요.">
          <BoardEditor initial={loaded?.content} onChange={(html) => set("content", html)} placeholder="공지 내용을 입력하세요" />
          {problems.content && <p className={`mt-1 text-sm ${S.error}`}>{problems.content}</p>}
        </FormRow>

        <div className={S.actions}>
          {cancel}
          <div className="flex gap-2">
            {!published && (
              <button type="button" disabled={saving} onClick={() => save("DRAFT")} className={S.secondaryBtn}>초안 저장</button>
            )}
            <button type="submit" disabled={saving} className={S.primaryBtn}>{published ? "저장" : "게시"}</button>
          </div>
        </div>
    </form>
  )
}
