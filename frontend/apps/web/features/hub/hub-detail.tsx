/**
 * 포털 상세 화면이 같이 쓰는 조각 — 구획 제목, 정보 표, 상태 안내, 목록 표(TODO-UI-003).
 */

"use client"

import { useEffect, useState, type ReactNode } from "react"

import { FitCodeViewer } from "@/components/fit-code-viewer"
import { InfoTip } from "@/components/tip"
import { fetchUsers } from "@/features/users/api"
import { LIFECYCLE_LABEL, LIFECYCLE_STATUS } from "@/lib/lifecycle"
import { RISK_LABEL } from "@/lib/risk"

import { Pill, type Tone } from "./dataset-views"

export function SectionTitle({ children, count }: { children: ReactNode; count?: number }) {
  return (
    <h2 className="mb-3 mt-10 text-[22px] font-extrabold">
      {children}
      {count != null && <span className="ml-1 text-base font-medium text-[#464c53]">({count.toLocaleString()})</span>}
    </h2>
  )
}

/** [항목 이름, 값, 항목 설명(툴팁)] */
export type InfoRow = [string, ReactNode] | [string, ReactNode, ReactNode]

/** 두 칸 정보 표 — 값이 비어 있는 줄은 뺀다. 세 번째 칸이 있으면 항목 이름에 설명 툴팁. */
/** 값이 있는 행만 보인다. 보일 행이 없으면 `empty` 안내(점선 상자)를, 없으면 아무것도 그리지 않는다(빈 굵은 줄만 남지 않게). */
export function InfoTable({ rows, empty }: { rows: InfoRow[]; empty?: string }) {
  const shown = rows.filter(([, v]) => v !== null && v !== undefined && v !== "" && v !== false)
  if (shown.length === 0) {
    return empty ? <p className="rounded-xl border border-dashed border-[#cdd1d5] px-6 py-8 text-center text-[15px] text-[#464c53]">{empty}</p> : null
  }
  return (
    <dl className="grid grid-cols-1 border-t-2 border-[#1e2124] md:grid-cols-2">
      {shown.map(([k, v, help]) => (
        <div key={k} className="grid grid-cols-[140px_1fr] border-b border-[#e6e8ea] text-sm">
          <dt className="bg-[#f4f5f6] px-4 py-3 font-bold">{help ? <InfoTip tip={help} side="right">{k}</InfoTip> : k}</dt>
          <dd className="break-all px-4 py-3">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

const LIFECYCLE_NOTICE: Record<string, string> = {
  draft: "아직 운영에 올리지 않은(초안) 항목입니다. 내용이 바뀔 수 있습니다.",
  staging: "검증 중인 항목입니다. 운영 업무에 쓰기 전에 담당자에게 확인하세요.",
  blocked: "사용이 막힌 항목입니다. 담당자에게 문의하세요.",
  deprecated: "사용 중단 예정입니다. 새로 쓰려면 담당자에게 대체 항목을 문의하세요.",
  retired: "폐기된 항목입니다. 더 이상 쓸 수 없습니다.",
}

/** 운영(active)이 아닌 상태 안내 — 초안 · 검증 · 차단 · 중단 예정 · 폐기. */
export function LifecycleNotice({ status }: { status: string }) {
  const text = LIFECYCLE_NOTICE[status]
  if (!text) return null
  return (
    <p className="mb-5 rounded-lg border border-[#f3d9a4] bg-[#fff8e6] px-5 py-3 text-sm text-[#6b4500]">
      <b>{LIFECYCLE_LABEL[status] ?? status}</b> — {text}
    </p>
  )
}

/** 머리 줄이 있는 목록 표. 비면 안내 문구. help 에 머리 이름별 설명을 주면 툴팁. */
export function ListTable({ head, rows, empty, help }: { head: string[]; rows: ReactNode[][]; empty: string; help?: Record<string, ReactNode> }) {
  if (rows.length === 0) {
    return <p className="rounded-xl border border-dashed border-[#cdd1d5] px-6 py-8 text-center text-[15px] text-[#464c53]">{empty}</p>
  }
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full min-w-[560px] border-t-2 border-[#1e2124] text-left text-sm">
        <thead className="bg-[#f4f5f6]">
          <tr>{head.map((h) => <th key={h} scope="col" className="px-4 py-3 font-bold">{help?.[h] ? <InfoTip tip={help[h]}>{h}</InfoTip> : h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-b border-[#e6e8ea] align-top">
              {r.map((c, j) => <td key={j} className={`px-4 py-3 ${j === 0 ? "font-medium" : "text-[#33363d]"}`}>{c}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** 짧은 낱말 목록(기능 · 활용 예 · 한계) — 점 목록. */
export function BulletList({ items }: { items: string[] }) {
  return (
    <ul className="flex list-disc flex-col gap-1.5 pl-5 text-[15px] leading-relaxed text-[#33363d]">
      {items.map((t) => <li key={t}>{t}</li>)}
    </ul>
  )
}

/** 설명이 붙은 툴팁 목록(· 항목: 뜻) — 선택지마다 뜻을 보여 줄 때. */
export function HelpList({ intro, items, note }: { intro: string; items: [string, string][]; note?: string }) {
  return (
    <div>
      <div>{intro}</div>
      <ul className="mt-1 space-y-0.5">{items.map(([k, v]) => <li key={k}>· {k}: {v}</li>)}</ul>
      {note && <div className="mt-1">※ {note}</div>}
    </div>
  )
}

/** JSON 값 보기(복사 가능) — 비어 있으면 아무것도 보이지 않는다. */
export function JsonBlock({ value, label }: { value: unknown; label?: string }) {
  if (value == null) return null
  if (typeof value === "object" && Object.keys(value as object).length === 0) return null
  return <div aria-label={label}><FitCodeViewer text={JSON.stringify(value, null, 2)} language="json" maxHeight={420} /></div>
}

type OwnerUser = { name: string; username: string; email: string; organization?: string | null; department?: string | null }

/**
 * 담당자 — 이메일로 사용자를 찾아 "이름 (username)" 으로, 마우스를 올리면 소속 · 부서 · 이메일(관리 콘솔과 같은 표기).
 * 사용자 목록에 없으면 이메일 그대로.
 */
export function OwnerName({ email }: { email: string | null | undefined }) {
  const [user, setUser] = useState<OwnerUser | null>(null)
  useEffect(() => {
    if (!email) return
    let alive = true
    fetchUsers({ search: email, pageSize: 0 })
      .then((r) => {
        const u = r.items.find((it) => it.email?.toLowerCase() === email.toLowerCase())
        if (!alive || !u) return
        const full = `${u.lastName ?? ""}${u.firstName ?? ""}`.trim()
        setUser({ name: full, username: u.username, email: u.email, organization: u.organization, department: u.department })
      })
      .catch(() => {})
    return () => { alive = false }
  }, [email])
  if (!email) return null
  const text = user ? (user.name ? `${user.name} (${user.username})` : user.username) : email
  return (
    <InfoTip
      side="right"
      tip={
        <div className="space-y-0.5">
          <div>소속: {user?.organization || "—"}</div>
          <div>소속부서: {user?.department || "—"}</div>
          <div>Username: {user?.username || "—"}</div>
          <div>Email: {user?.email || email}</div>
        </div>
      }
    >
      {text}
    </InfoTip>
  )
}

/** 공통 수명 주기 톤(lib/lifecycle)을 포털 Pill 톤으로 — AI Agent · MCP 서버 상세(TODO-UI-015 · 016) */
const PILL_TONE: Record<string, Tone> = { success: "good", warning: "warn", danger: "bad" }
export function StatusPill({ status }: { status: string }) {
  return <Pill tone={PILL_TONE[LIFECYCLE_STATUS[status]?.tone ?? ""] ?? "none"}>{LIFECYCLE_LABEL[status] ?? status}</Pill>
}

/** 위험도 — 낮음 초록 · 보통 주황 · 높음 · 치명 빨강. `suffix` 는 '(추정)' 같은 덧붙임. */
const RISK_TONE: Record<string, Tone> = { low: "good", medium: "warn", high: "bad", critical: "bad" }
export function RiskPill({ risk, suffix }: { risk: string; suffix?: string }) {
  return <Pill tone={RISK_TONE[risk] ?? "none"}>{RISK_LABEL[risk] ?? risk}{suffix}</Pill>
}
