"use client"

import Link from "next/link"
import { useParams } from "next/navigation"
import { useEffect, useMemo, useState } from "react"
import { LayoutDashboard } from "lucide-react"

import { RichTextViewer } from "@/components/comments/rich-text-viewer"
import { fetchDatasets } from "@/features/datasets/api"
import type { DatasetSummary, GlossaryTerm } from "@/features/datasets/data/schema"
import { descriptionToHtml } from "@/features/datasets/description"
import { datasourceTypeLabel } from "@/features/datasources/datasource-configs"
import { fetchGlossaryTerms } from "@/features/glossary/api"
import { BADGE_CLASS, hubDatasetHref, hubGlossaryHref, ymd } from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HUB_GLOSSARY_PATH } from "@/features/hub/menu"
import { glossaryIndex, glossaryTermsUnder, glossaryTrail } from "@/features/hub/standards-format"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"

const DATASET_LIMIT = 50

/** 용어 상세 — 뜻 · 분류 경로 · 하위 용어 · 연결된 데이터셋(TODO-UI-003). 편집은 관리 콘솔. */
export default function HubGlossaryTermPage() {
  const params = useParams<{ id: string }>()
  const id = Number(params?.id)
  const { isMenuAllowed, canUseFeature, loaded } = usePermissions()
  const allowed = isMenuAllowed("glossary")
  const datasetsOpen = isMenuAllowed("datasets")

  const [terms, setTerms] = useState<GlossaryTerm[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [datasets, setDatasets] = useState<{ items: DatasetSummary[]; total: number } | null>(null)

  useEffect(() => {
    if (!loaded || !allowed) return
    fetchGlossaryTerms().then(setTerms).catch((e) => setError(errorMessage(e) ?? "용어집을 불러오지 못했습니다."))
  }, [loaded, allowed])

  const index = useMemo(() => glossaryIndex(terms ?? []), [terms])
  const term = Number.isInteger(id) ? index.byId.get(id) : undefined
  const isCategory = term?.term_type === "CATEGORY"

  useEffect(() => {
    if (!term || isCategory || !datasetsOpen) return
    let alive = true
    setDatasets(null)
    fetchDatasets({ termId: term.id, page: 1, pageSize: DATASET_LIMIT })
      .then((r) => alive && setDatasets({ items: r.items, total: r.total }))
      .catch(() => alive && setDatasets({ items: [], total: 0 }))
    return () => { alive = false }
  }, [term, isCategory, datasetsOpen])

  const trail = ["데이터 찾기", "용어집", "용어 상세"]

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={trail} title="용어 상세">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">용어집 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }
  if (error || (terms && !term)) {
    return (
      <HubPageHead trail={trail} title="용어 상세">
        <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-6 py-5 text-[15px] text-[#8f1d1d]">
          {error ?? "용어를 찾을 수 없습니다. 삭제되었거나 주소가 잘못되었을 수 있습니다."}
        </p>
        <BackToList />
      </HubPageHead>
    )
  }
  if (!term) {
    return (
      <HubPageHead trail={trail} title="용어 상세">
        <p className="py-16 text-center text-sm text-[#464c53]">불러오는 중…</p>
      </HubPageHead>
    )
  }

  const path = glossaryTrail(index, term)
  const html = descriptionToHtml(term.description)
  const children = index.children.get(term.id) ?? []

  return (
    <HubPageHead trail={trail} title={term.name}>
      <div className="-mt-2 mb-5 flex flex-wrap items-center gap-1.5 text-[13px]">
        <span className={`rounded px-2 py-0.5 text-xs font-bold ${BADGE_CLASS.plain}`}>{isCategory ? "분류" : "용어"}</span>
        {path.map((p) => (
          <Link key={p.id} href={`${HUB_GLOSSARY_PATH}?cat=${p.id}`} className="text-[#464c53] hover:underline">{p.name} ›</Link>
        ))}
        <span className="ml-auto text-[#464c53]">수정일 {ymd(term.updated_at)}</span>
      </div>

      <h2 className="mb-3 text-xl font-extrabold">뜻</h2>
      {html ? (
        <div className="rounded-xl bg-[#ecf2fe] px-6 py-5 text-[15px] leading-relaxed"><RichTextViewer html={html} /></div>
      ) : (
        <p className="rounded-xl bg-[#f4f5f6] px-6 py-5 text-[15px] text-[#464c53]">설명이 아직 없습니다.</p>
      )}

      {canUseFeature("glossary.edit") && (
        <div className="mt-4">
          <Link href={`/console/glossary?term=${term.id}`} className="inline-flex items-center gap-1.5 rounded-md border border-[#cdd1d5] px-4 py-2.5 text-sm font-bold">
            <LayoutDashboard className="size-4" aria-hidden /> 관리 콘솔에서 편집
          </Link>
        </div>
      )}

      {children.length > 0 && (
        <>
          <h2 className="mb-3 mt-10 text-xl font-extrabold">{isCategory ? "이 분류의 용어" : "하위 용어"} <span className="text-base font-medium">({children.length})</span></h2>
          <ul className="flex flex-wrap gap-2">
            {children.map((c) => (
              <li key={c.id}>
                <Link href={c.term_type === "CATEGORY" ? `${HUB_GLOSSARY_PATH}?cat=${c.id}` : hubGlossaryHref(c.id)} className="inline-block rounded-full border border-[#cdd1d5] px-4 py-1.5 text-sm hover:border-[#063a74]">
                  {c.name}{c.term_type === "CATEGORY" && <span className="ml-1 text-[#464c53]">(분류 · {glossaryTermsUnder(index, c.id).length})</span>}
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}

      {!isCategory && datasetsOpen && (
        <>
          <h2 className="mb-3 mt-10 text-xl font-extrabold">
            연결된 데이터셋 <span className="text-base font-medium">({datasets ? datasets.total.toLocaleString() : "…"})</span>
          </h2>
          {datasets === null && <p className="py-6 text-center text-sm text-[#464c53]">불러오는 중…</p>}
          {datasets && datasets.items.length === 0 && (
            <p className="rounded-xl border border-[#cdd1d5] px-6 py-8 text-center text-[15px] text-[#464c53]">이 용어가 붙은 데이터셋이 없습니다.</p>
          )}
          {datasets && datasets.items.length > 0 && (
            <ul className="divide-y divide-[#eef0f2] rounded-xl border border-[#cdd1d5] px-6">
              {datasets.items.map((d) => (
                <li key={d.id}>
                  <Link href={hubDatasetHref(d.id)} className="group flex flex-wrap items-center gap-3 py-3">
                    <span className="min-w-0 truncate text-base font-bold group-hover:underline">{d.display_name || d.name}</span>
                    <span className={`shrink-0 rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.data}`}>{datasourceTypeLabel(d.datasource_type)}</span>
                    <span className="ml-auto shrink-0 text-[13px] text-[#464c53]">{d.datasource_name} · {ymd(d.updated_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {datasets && datasets.total > DATASET_LIMIT && (
            <p className="mt-2 text-[13px] text-[#464c53]">앞의 {DATASET_LIMIT}개만 보입니다.</p>
          )}
        </>
      )}

      <BackToList />
    </HubPageHead>
  )
}

function BackToList() {
  return (
    <div className="mt-10 flex justify-end">
      <Link href={HUB_GLOSSARY_PATH} className="rounded-md border border-[#cdd1d5] px-5 py-2.5 text-sm font-bold">목록으로 돌아가기</Link>
    </div>
  )
}
