"use client"

import { useParams } from "next/navigation"

import { NoticeForm } from "@/features/hub/notice-form"

export default function HubNoticeEditPage() {
  const { id } = useParams<{ id: string }>()
  return <NoticeForm id={Number(id)} />
}
