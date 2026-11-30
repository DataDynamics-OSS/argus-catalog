"use client"

/**
 * 포털 운영 › 공지 수정 (TODO-UI-024 2단계) — 포털 작성 화면의 입력 부분을 콘솔 안에서 그대로 쓴다. 저장하면 목록으로 돌아간다.
 */

import { useParams, useRouter } from "next/navigation"

import { Button } from "@workspace/ui/components/button"

import { DashboardHeader } from "@/components/dashboard-header"
import { ConsoleBoardStyle } from "@/features/hub/board-ui"
import { NoticeFormBody } from "@/features/hub/notice-form"

export default function PortalNoticeEditPage() {
  const router = useRouter()
  const { id } = useParams<{ id: string }>()
  const back = () => router.push("/console/portal/notices")
  return (
    <>
      <DashboardHeader title="공지 수정" />
      <div className="flex flex-1 flex-col gap-4 p-4">
        <ConsoleBoardStyle>
          <NoticeFormBody
            id={Number(id)}
            onSaved={back}
            cancel={<Button type="button" variant="outline" size="sm" onClick={back}>취소</Button>}
          />
        </ConsoleBoardStyle>
      </div>
    </>
  )
}
