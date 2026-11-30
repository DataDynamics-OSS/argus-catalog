"use client"

/**
 * 데이터셋 상세 "평가 · 의견" 탭의 "이 데이터를 쓴 활용 사례"(TODO-UI-004). 없으면 등록을 권한다.
 */

import Link from "next/link"
import { useEffect, useState } from "react"

import { fetchUseCases, type UseCasePage } from "./board-api"
import { USE_CASE_LABEL, USE_CASE_TONE } from "./board-format"
import { CaseTypeIcon } from "./board-ui"
import { ymd } from "./format"
import { SectionTitle } from "./hub-detail"
import { HUB_USE_CASES_PATH } from "./menu"

export function DatasetUseCases({ datasetId }: { datasetId: number }) {
  const [data, setData] = useState<UseCasePage | null>(null)

  useEffect(() => {
    let alive = true
    fetchUseCases({ dataset_id: datasetId, page: 1, page_size: 6 }).then((d) => alive && setData(d)).catch(() => alive && setData(null))
    return () => { alive = false }
  }, [datasetId])

  if (!data) return null
  return (
    <section>
      <SectionTitle count={data.total}>이 데이터를 쓴 활용 사례</SectionTitle>
      {data.items.length === 0 ? (
        <p className="text-[15px] text-[#464c53]">
          아직 이 데이터를 쓴 활용 사례가 없습니다. 이 데이터로 만든 서비스 · 리포트가 있다면{" "}
          <Link href={`${HUB_USE_CASES_PATH}/new`} className="font-bold text-[#063a74] underline">활용 사례로 나눠 주세요</Link>.
        </p>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {data.items.map((c) => {
            const tone = USE_CASE_TONE[c.case_type] ?? USE_CASE_TONE.ETC!
            return (
              <li key={c.id}>
                <Link href={`${HUB_USE_CASES_PATH}/${c.id}`} className="flex items-start gap-3 rounded-xl border border-[#cdd1d5] px-4 py-3 hover:border-[#063a74]">
                  <span className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${tone.head}`}>
                    <CaseTypeIcon type={c.case_type} className={`size-5 ${tone.text}`} />
                  </span>
                  <span className="min-w-0">
                    <span className="block font-bold">{c.title}</span>
                    <span className="block text-[13px] text-[#464c53]">{USE_CASE_LABEL[c.case_type] ?? c.case_type} · {c.team || c.author_name || c.author} · {ymd(c.created_at)}</span>
                  </span>
                </Link>
              </li>
            )
          })}
        </ul>
      )}
      {data.total > data.items.length && (
        <p className="mt-2 text-sm text-[#464c53]">최근 {data.items.length}건만 보입니다 — 모두 {data.total}건.</p>
      )}
    </section>
  )
}
