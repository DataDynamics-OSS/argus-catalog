"use client"

import Link from "next/link"
import { useParams, useRouter } from "next/navigation"
import { useEffect, useState } from "react"
import { ChevronDown, ChevronUp, List, Pencil, Trash2 } from "lucide-react"

import { useConfirm } from "@/components/confirm-provider"
import { Tip } from "@/components/tip"
import { deleteNotice, fetchNotice, type NoticeDetail } from "@/features/hub/board-api"
import { maintRange, NOTICE_BADGE, NOTICE_LABEL } from "@/features/hub/board-format"
import { BoardContent, DANGER_BTN, ErrorBox, LoadingBox, SECONDARY_BTN, useBoardAbilities } from "@/features/hub/board-ui"
import { ymd } from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HUB_NOTICES_PATH } from "@/features/hub/menu"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

const TRAIL = ["정보공유", "공지사항"]

/** 공지 상세 — 구분 · 부서 · 등록일 · 조회수, 본문, 이전 · 다음 글. */
export default function HubNoticeDetailPage() {
  const { id } = useParams<{ id: string }>()
  const router = useRouter()
  const askConfirm = useConfirm()
  const ab = useBoardAbilities()
  const [n, setN] = useState<NoticeDetail | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    setN(null)
    setError(null)
    fetchNotice(Number(id)).then((d) => alive && setN(d)).catch((e) => alive && setError(errorMessage(e) ?? "공지를 불러오지 못했습니다."))
    return () => { alive = false }
  }, [id])

  const remove = async () => {
    if (!n) return
    if (!(await askConfirm({ title: "공지 삭제", description: `"${n.title}" 공지를 지웁니다. 되돌릴 수 없습니다.`, confirmText: "삭제", destructive: true }))) return
    try {
      await deleteNotice(n.id)
      notifySuccess("공지를 지웠습니다.")
      router.push(HUB_NOTICES_PATH)
    } catch (e) {
      notifyError(e, "공지를 지우지 못했습니다.")
    }
  }

  return (
    <HubPageHead trail={TRAIL} title="공지사항">
      <div className="mx-auto max-w-[1060px]">
        {error ? <ErrorBox message={error} /> : !n ? <LoadingBox /> : (
          <article>
            <header className="border-t-2 border-[#1e2124] border-b border-b-[#cdd1d5] px-2 py-5">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <span className={`rounded px-2 py-0.5 text-[13px] font-bold ${NOTICE_BADGE[n.category] ?? NOTICE_BADGE.INFO}`}>{NOTICE_LABEL[n.category] ?? n.category}</span>
                {n.pinned && <Tip label="목록 맨 위에 고정한 공지"><span className="cursor-help text-[13px] font-bold text-[#063a74]">상단 고정</span></Tip>}
                {n.important && (
                  <Tip label={n.notified_at ? `중요 공지 — ${ymd(n.notified_at)}에 모든 사용자에게 알림을 보냈습니다` : "중요 공지 — 게시하면 모든 사용자에게 알림이 갑니다"}>
                    <span className="cursor-help text-[13px] font-bold text-[#b45309]">중요</span>
                  </Tip>
                )}
                {n.status === "DRAFT" && <span className="text-[13px] font-bold text-[#8a4b00]">초안 — 아직 게시하지 않았습니다</span>}
              </div>
              <h2 className="text-[24px] font-bold leading-snug">{n.title}</h2>
              <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-[#464c53]">
                <div className="flex gap-1.5"><dt className="font-bold">작성 부서</dt><dd>{n.department || "—"}</dd></div>
                <div className="flex gap-1.5"><dt className="font-bold">작성자</dt><dd>{n.author_name || n.author}</dd></div>
                <div className="flex gap-1.5"><dt className="font-bold">등록일</dt><dd>{ymd(n.published_at ?? n.created_at)}</dd></div>
                {n.updated_at && ymd(n.updated_at) !== ymd(n.published_at ?? n.created_at) && (
                  <div className="flex gap-1.5"><dt className="font-bold">수정일</dt><dd>{ymd(n.updated_at)}</dd></div>
                )}
                <div className="flex gap-1.5"><dt className="font-bold">조회</dt><dd>{n.view_count.toLocaleString()}</dd></div>
              </dl>
              {n.category === "MAINT" && (n.maint_start || n.maint_end) && (
                <p className="mt-3 rounded-md bg-[#fff3e0] px-4 py-2.5 text-[15px] text-[#8a4b00]">
                  <b>점검 기간</b> {maintRange(n.maint_start, n.maint_end)} — 이 시간에는 포털 위에 점검 안내가 보입니다.
                </p>
              )}
            </header>

            <div className="min-h-[200px] border-b border-[#cdd1d5] px-2 py-8">
              <BoardContent html={n.content} />
            </div>

            <nav aria-label="이전 · 다음 글" className="border-b border-[#cdd1d5] text-[15px]">
              <Neighbor label="다음 글" icon={<ChevronUp className="size-4" aria-hidden />} item={n.next} />
              <Neighbor label="이전 글" icon={<ChevronDown className="size-4" aria-hidden />} item={n.prev} />
            </nav>

            <div className="mt-6 flex flex-wrap justify-between gap-2">
              <Link href={HUB_NOTICES_PATH} className={SECONDARY_BTN}><List className="size-4" aria-hidden /> 목록</Link>
              {ab.notices_write && (
                <div className="flex gap-2">
                  <Link href={`${HUB_NOTICES_PATH}/${n.id}/edit`} className={SECONDARY_BTN}><Pencil className="size-4" aria-hidden /> 수정</Link>
                  <button type="button" onClick={remove} className={DANGER_BTN}><Trash2 className="size-4" aria-hidden /> 삭제</button>
                </div>
              )}
            </div>
          </article>
        )}
      </div>
    </HubPageHead>
  )
}

function Neighbor({ label, icon, item }: { label: string; icon: React.ReactNode; item: { id: number; title: string } | null }) {
  return (
    <div className="flex items-center gap-4 border-t border-[#e6e8ea] px-2 py-3 first:border-t-0">
      <span className="flex w-20 shrink-0 items-center gap-1 font-bold">{icon}{label}</span>
      {item ? (
        <Link href={`${HUB_NOTICES_PATH}/${item.id}`} className="truncate hover:underline">{item.title}</Link>
      ) : (
        <span className="text-[#8a949e]">{label === "다음 글" ? "다음 글이 없습니다." : "이전 글이 없습니다."}</span>
      )}
    </div>
  )
}
