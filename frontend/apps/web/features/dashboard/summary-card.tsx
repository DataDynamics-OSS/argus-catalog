"use client"

import type { ReactNode } from "react"
import Link from "next/link"

import { Card, CardContent, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { interactiveCardClass } from "@/components/card-hover"

/** 요약 카드 — href 가 있으면 카드 전체가 그 목록으로 가는 링크(TODO-079). */
export function SummaryCard({
  title, value, icon, valueClass, note, href,
}: {
  title: string
  value: number
  icon: ReactNode
  valueClass?: string
  note?: string
  href?: string
}) {
  const body = (
    <Card className={href ? `h-full ${interactiveCardClass}` : "h-full"}>
      <CardHeader className="flex flex-row items-center justify-between pb-2">
        <CardTitle className="text-sm font-medium">{title}</CardTitle>
        {icon}
      </CardHeader>
      <CardContent>
        <div className={`text-2xl font-bold ${valueClass ?? ""}`}>{value}</div>
        {note && <p className="text-xs">{note}</p>}
      </CardContent>
    </Card>
  )
  return href ? <Link href={href} aria-label={`${title} ${value} — 목록 보기`}>{body}</Link> : body
}
