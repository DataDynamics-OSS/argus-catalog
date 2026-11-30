"use client"

/**
 * 마이페이지 화면 조각(TODO-UI-008) — 숫자 카드, 구획 머리, 관심 데이터 줄, 알림 줄, 소유 데이터 표.
 */

import Link from "next/link"
import { useRouter } from "next/navigation"

import { datasetHref } from "@/features/datasets/links"
import { linkForArea } from "@/features/notifications/area-link"
import type { MyNotification } from "@/features/notifications/api"

import { hubDatasetHref, ymd } from "./format"
import { changedAgo, FAVORITE_LABEL, favoriteHref, notifyKind, qualityTone } from "./mine-format"
import type { FavoriteItem, OwnedDataset } from "./mine-api"

/** 숫자 카드(목업 13 · 14 위쪽) — 누르면 해당 목록으로. */
export function StatCard({ label, value, unit = "건", href, tag, tone = "normal" }: {
  label: string
  value: number | null
  unit?: string
  href: string
  tag?: string
  tone?: "normal" | "warn" | "alert"
}) {
  const tagCls = tone === "alert" ? "bg-[#fde2e2] text-[#8f1d1d]" : tone === "warn" ? "bg-[#fdeedd] text-[#8a3b00]" : "bg-[#e6eefb] text-[#063a74]"
  return (
    <Link href={href} className="flex min-h-[112px] flex-col justify-between rounded-xl border border-[#cdd1d5] px-5 py-4 hover:border-[#063a74]">
      <span className="flex items-start justify-between gap-2 text-[15px] text-[#33363d]">
        {label}
        {tag && value != null && value > 0 && <span className={`whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-bold ${tagCls}`}>{tag}</span>}
      </span>
      <span className="mt-2 text-[#063a74]">
        <b className="text-[32px] font-extrabold leading-none">{value ?? "–"}</b>
        <span className="ml-1 text-sm text-[#464c53]">{unit}</span>
      </span>
    </Link>
  )
}

export function SectionHead({ title, href, more = "전체 보기", note }: { title: string; href?: string; more?: string; note?: string }) {
  return (
    <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
      <h2 className="text-[22px] font-extrabold">{title}</h2>
      {note && <span className="text-sm text-[#464c53]">{note}</span>}
      {href && <Link href={href} className="rounded-md border border-[#cdd1d5] px-3.5 py-2 text-sm font-bold hover:bg-[#f4f5f6]">{more}</Link>}
    </div>
  )
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="rounded-xl border border-dashed border-[#cdd1d5] px-6 py-10 text-center text-[15px] text-[#464c53]">{children}</p>
}

export function KindTag({ type }: { type: FavoriteItem["target_type"] }) {
  return <span className="whitespace-nowrap rounded bg-[#e6eefb] px-2 py-0.5 text-xs font-bold text-[#063a74]">{FAVORITE_LABEL[type]}</span>
}

/** 관심 데이터 줄(목업 13) — 종류 · 이름 · 최근 수정. */
export function FavoriteRows({ items, onRemove }: { items: FavoriteItem[]; onRemove?: (f: FavoriteItem) => void }) {
  return (
    <ul className="border-t-2 border-[#1e2124]">
      {items.map((f) => (
        <li key={`${f.target_type}:${f.target_key}`} className="flex items-center gap-3 border-b border-[#e6e8ea] px-1 py-3">
          <KindTag type={f.target_type} />
          <span className="min-w-0 flex-1">
            <Link href={favoriteHref(f.target_type, f.target_key)} className="font-bold hover:underline">{f.name}</Link>
            {onRemove && f.description && <span className="mt-0.5 block truncate text-[13px] text-[#464c53]">{f.description}</span>}
          </span>
          <span className="whitespace-nowrap text-[13px] text-[#464c53]">{changedAgo(f.updated_at)}</span>
          {onRemove && (
            <button type="button" onClick={() => onRemove(f)} className="cursor-pointer rounded-md border border-[#cdd1d5] px-3 py-1.5 text-sm hover:bg-[#f4f5f6]">
              빼기
            </button>
          )}
        </li>
      ))}
    </ul>
  )
}

/** 알림 줄(목업 13) — 종류 배지 · 내용 · 날짜. 누르면 읽음으로 바꾸고 링크로 간다. */
export function NotificationRows({ items, onOpen }: { items: MyNotification[]; onOpen: (n: MyNotification) => void }) {
  const router = useRouter()
  return (
    <ul className="border-t-2 border-[#1e2124]">
      {items.map((n) => {
        const k = notifyKind(n.kind)
        return (
          <li key={n.id} className="border-b border-[#e6e8ea]">
            <button type="button" onClick={() => { onOpen(n); if (n.link) router.push(linkForArea(n.link, "portal")) }}
              className={`flex w-full cursor-pointer items-start gap-3 px-1 py-3 text-left hover:bg-[#f8f9fa] ${n.read_at ? "text-[#464c53]" : ""}`}>
              <span className={`mt-0.5 whitespace-nowrap rounded px-2 py-0.5 text-xs font-bold ${k.cls}`}>{k.label}</span>
              <span className={`min-w-0 flex-1 text-[15px] ${n.read_at ? "" : "font-bold"}`}>
                {n.title}
                {n.actor && <span className="ml-1.5 text-[13px] font-normal text-[#464c53]">· {n.actor}</span>}
              </span>
              <span className="whitespace-nowrap text-[13px] text-[#464c53]">{n.created_at ? ymd(n.created_at).slice(5).replace("-", ".") : ""}</span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

function QualityBar({ score, failed }: { score: number | null; failed: number }) {
  if (score == null) return <span className="text-[13px] text-[#8a949e]">진단 전</span>
  return (
    <span className="flex items-center gap-2" title={failed > 0 ? `실패한 규칙 ${failed}개` : undefined}>
      <span className="h-1.5 w-20 overflow-hidden rounded bg-[#e6e8ea]" aria-hidden>
        <span className={`block h-full ${qualityTone(score)}`} style={{ width: `${Math.max(0, Math.min(100, score))}%` }} />
      </span>
      <b>{Math.round(score)}</b>
      {failed > 0 && <span className="rounded bg-[#fdeedd] px-1.5 text-xs font-bold text-[#8a3b00]">경고 {failed}</span>}
    </span>
  )
}

/** 내가 소유한 데이터 표(목업 14). */
export function OwnedTable({ items, consoleUser }: { items: OwnedDataset[]; consoleUser: boolean }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full min-w-[860px] border-t-2 border-[#1e2124] text-sm">
        <thead className="bg-[#f4f5f6] text-left">
          <tr>
            <th className="px-3 py-3 font-bold">이름</th>
            <th className="px-3 py-3 font-bold">유형</th>
            <th className="px-3 py-3 font-bold">품질 점수</th>
            <th className="px-3 py-3 font-bold">AI-Ready</th>
            <th className="px-3 py-3 font-bold">최근 변경</th>
            <th className="px-3 py-3 text-right font-bold">이용자 수</th>
            <th className="px-3 py-3 text-right font-bold">별점</th>
            <th className="px-3 py-3 text-right font-bold">처리할 신고</th>
            {consoleUser && <th className="px-3 py-3 font-bold"><span className="sr-only">관리</span></th>}
          </tr>
        </thead>
        <tbody>
          {items.map((d) => (
            <tr key={d.id} className="border-b border-[#e6e8ea]">
              <td className="px-3 py-3"><Link href={hubDatasetHref(d.id)} className="font-bold hover:underline">{d.display_name || d.name}</Link></td>
              <td className="px-3 py-3 text-[#33363d]">{d.datasource_type}</td>
              <td className="px-3 py-3"><QualityBar score={d.quality_score} failed={d.quality_failed} /></td>
              <td className="px-3 py-3">
                <span className={`rounded px-2 py-0.5 text-xs font-bold ${d.ai_ready ? "bg-[#e8f5e9] text-[#1b5e20]" : "bg-[#fde2e2] text-[#8f1d1d]"}`}>{d.ai_ready ? "충족" : "미충족"}</span>
              </td>
              <td className="px-3 py-3 whitespace-nowrap text-[#33363d]">{ymd(d.updated_at)}</td>
              <td className="px-3 py-3 text-right">{d.holders}</td>
              <td className="px-3 py-3 text-right">{d.rating_avg != null ? `★ ${d.rating_avg.toFixed(1)}` : "–"}</td>
              <td className="px-3 py-3 text-right">
                {d.open_reports > 0
                  ? <Link href={`${hubDatasetHref(d.id)}?tab=reviews`} className="font-bold text-[#8f1d1d] hover:underline">{d.open_reports}</Link>
                  : <span className="text-[#8a949e]">0</span>}
              </td>
              {consoleUser && <td className="px-3 py-3"><Link href={datasetHref(d.id)} className="text-[#063a74] underline">관리</Link></td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
