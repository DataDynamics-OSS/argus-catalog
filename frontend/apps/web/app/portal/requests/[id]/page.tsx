"use client"

import { use } from "react"

import { HubPageHead } from "@/features/hub/hub-page-head"
import { RequestDetailView } from "@/features/hub/support-ui"

/** 제공 요청 · 오류 신고 상세 — 처리 기록 · 처리 상자(TODO-UI-007). 알림 링크가 여기로 온다. */
export default function HubRequestDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params)
  return (
    <HubPageHead trail={["데이터 요청 지원센터", "요청 상세"]} title="요청 상세">
      <RequestDetailView id={Number(id)} />
    </HubPageHead>
  )
}
