"use client"

import Link from "next/link"
import { useParams, useRouter } from "next/navigation"
import { useEffect, useState } from "react"
import { Eye, EyeOff, ExternalLink, List, Pencil, Trash2 } from "lucide-react"

import { CommentSection } from "@/components/comments"
import { useConfirm } from "@/components/confirm-provider"
import { Tip } from "@/components/tip"
import { useAuth } from "@/features/auth/auth-context"
import { deleteUseCase, fetchUseCase, setUseCaseStatus, type UseCaseDetail } from "@/features/hub/board-api"
import { ASSET_KIND_LABEL, assetHref, USE_CASE_TONE, USE_CASE_TYPES } from "@/features/hub/board-format"
import { BoardContent, CaseTypeIcon, DANGER_BTN, ErrorBox, LoadingBox, SECONDARY_BTN, useBoardAbilities } from "@/features/hub/board-ui"
import { BADGE_CLASS, ymd } from "@/features/hub/format"
import { SectionTitle } from "@/features/hub/hub-detail"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HUB_USE_CASES_PATH } from "@/features/hub/menu"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

const TRAIL = ["정보공유", "활용 사례"]
const TYPE_LABEL: Record<string, string> = Object.fromEntries(USE_CASE_TYPES.map((t) => [t.key, t.label]))

/** 활용 사례 상세 — 요약 · 본문 · 사용 데이터(포털 상세로) · 서비스 바로가기 · 댓글. */
export default function HubUseCaseDetailPage() {
  const { id } = useParams<{ id: string }>()
  const router = useRouter()
  const askConfirm = useConfirm()
  const { user } = useAuth()
  const ab = useBoardAbilities()
  const [c, setC] = useState<UseCaseDetail | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    setC(null)
    setError(null)
    fetchUseCase(Number(id)).then((d) => alive && setC(d)).catch((e) => alive && setError(errorMessage(e) ?? "활용 사례를 불러오지 못했습니다."))
    return () => { alive = false }
  }, [id])

  if (error) return <HubPageHead trail={TRAIL} title="활용 사례"><ErrorBox message={error} /></HubPageHead>
  if (!c) return <HubPageHead trail={TRAIL} title="활용 사례"><LoadingBox /></HubPageHead>

  const editable = ab.usecases_manage || c.author === user?.username
  const tone = USE_CASE_TONE[c.case_type] ?? USE_CASE_TONE.ETC!

  const toggleHidden = async () => {
    const next = c.status === "HIDDEN" ? "PUBLISHED" : "HIDDEN"
    try {
      setC(await setUseCaseStatus(c.id, next))
      notifySuccess(next === "HIDDEN" ? "사례를 숨겼습니다. 작성자와 관리 권한이 있는 사람만 봅니다." : "사례를 다시 게시했습니다.")
    } catch (e) {
      notifyError(e, "활용 사례 상태를 바꾸지 못했습니다.")
    }
  }
  const remove = async () => {
    if (!(await askConfirm({ title: "활용 사례 삭제", description: `"${c.title}" 사례와 댓글을 지웁니다. 되돌릴 수 없습니다.`, confirmText: "삭제", destructive: true }))) return
    try {
      await deleteUseCase(c.id)
      notifySuccess("활용 사례를 지웠습니다.")
      router.push(HUB_USE_CASES_PATH)
    } catch (e) {
      notifyError(e, "활용 사례를 지우지 못했습니다.")
    }
  }

  return (
    <HubPageHead trail={[...TRAIL, c.title]} title={c.title}>
      {c.status === "HIDDEN" && (
        <p className="mb-5 rounded-md bg-[#fff3e0] px-4 py-3 text-[15px] text-[#8a4b00]">숨긴 사례입니다 — 목록에 보이지 않고, 작성자와 활용 사례 관리 권한이 있는 사람만 볼 수 있습니다.</p>
      )}
      <div className="grid gap-8 lg:grid-cols-[1fr_320px]">
        <div className="min-w-0">
          <div className="mb-6 flex flex-wrap items-center gap-2">
            {c.category && (
              <Tip label={`업무 분야 — ${c.category.path}`}>
                <Link href={`${HUB_USE_CASES_PATH}?cat=${c.category.id}`} className={`rounded px-2 py-0.5 text-[13px] ${BADGE_CLASS.plain}`}>{c.category.path}</Link>
              </Tip>
            )}
            <Link href={`${HUB_USE_CASES_PATH}?type=${c.case_type}`} className={`rounded px-2 py-0.5 text-[13px] font-bold ${BADGE_CLASS[tone.badge]}`}>{TYPE_LABEL[c.case_type] ?? c.case_type}</Link>
          </div>
          {c.summary && <p className="mb-6 rounded-lg bg-[#f4f5f6] px-6 py-5 text-[17px] leading-relaxed">{c.summary}</p>}
          {c.content ? <BoardContent html={c.content} /> : !c.summary && <p className="text-[#464c53]">내용이 없습니다.</p>}

          <SectionTitle>사용 데이터</SectionTitle>
          {c.assets.length === 0 ? <p className="text-[15px] text-[#464c53]">등록한 사용 데이터가 없습니다.</p> : (
            <ul className="grid gap-2 sm:grid-cols-2">
              {c.assets.map((a) => {
                const to = a.exists === false ? null : assetHref(a.kind, a.ref)
                return (
                  <li key={`${a.kind}-${a.ref}`} className="flex items-center justify-between gap-3 rounded-lg border border-[#cdd1d5] px-4 py-3">
                    <span className="min-w-0">
                      <span className="mr-2 text-[13px] text-[#464c53]">{ASSET_KIND_LABEL[a.kind] ?? a.kind}</span>
                      {to ? <Link href={to} className="font-bold text-[#063a74] hover:underline">{a.label || a.ref}</Link> : <span className="text-[#8a949e] line-through">{a.label || a.ref}</span>}
                    </span>
                    {!to && <span className="shrink-0 text-[13px] text-[#8a949e]">지금은 없는 데이터</span>}
                  </li>
                )
              })}
            </ul>
          )}
          {c.assets.some((a) => a.kind === "dataset" && a.exists !== false) && (
            <p className="mt-2 text-[13px] text-[#464c53]">데이터셋을 눌러 상세 화면에서 이용 신청할 수 있습니다.</p>
          )}

          <SectionTitle>의견</SectionTitle>
          <CommentSection entityType="use-case" entityId={String(c.id)} />
        </div>

        <aside className="flex flex-col gap-4">
          <div className={`flex flex-col items-center gap-3 rounded-xl py-8 ${tone.head}`}>
            <CaseTypeIcon type={c.case_type} className={`size-12 ${tone.text}`} />
            <span className={`text-[17px] font-bold ${tone.text}`}>{c.team || c.author_name || c.author}</span>
          </div>
          {c.link_url && (
            <a href={c.link_url} target="_blank" rel="noopener noreferrer" className="flex h-11 items-center justify-center gap-1.5 rounded-md bg-[#063a74] font-bold text-white">
              서비스 바로가기 <ExternalLink className="size-4" aria-hidden />
            </a>
          )}
          <dl className="rounded-xl border border-[#cdd1d5] px-5 py-4 text-[15px]">
            {([
              ["만든 팀", c.team || "—"],
              ["올린 사람", c.author_name || c.author],
              ["등록일", ymd(c.created_at)],
              ["수정일", ymd(c.updated_at)],
              ["조회", c.view_count.toLocaleString()],
            ] as const).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-3 border-b border-[#e6e8ea] py-2 last:border-b-0">
                <dt className="text-[#464c53]">{k}</dt><dd className="text-right">{v}</dd>
              </div>
            ))}
          </dl>
          <div className="flex flex-wrap gap-2">
            <Link href={HUB_USE_CASES_PATH} className={SECONDARY_BTN}><List className="size-4" aria-hidden /> 목록</Link>
            {editable && (
              <>
                <Link href={`${HUB_USE_CASES_PATH}/${c.id}/edit`} className={SECONDARY_BTN}><Pencil className="size-4" aria-hidden /> 수정</Link>
                <button type="button" onClick={toggleHidden} className={SECONDARY_BTN}>
                  {c.status === "HIDDEN" ? <><Eye className="size-4" aria-hidden /> 다시 게시</> : <><EyeOff className="size-4" aria-hidden /> 숨기기</>}
                </button>
                <button type="button" onClick={remove} className={DANGER_BTN}><Trash2 className="size-4" aria-hidden /> 삭제</button>
              </>
            )}
          </div>
        </aside>
      </div>
    </HubPageHead>
  )
}
