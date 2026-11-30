"use client"

import Link from "next/link"
import { useEffect, useState } from "react"

import { MyTitle } from "@/features/access/my-title"
import { ErrorBox, LoadingBox } from "@/features/hub/board-ui"
import { hubListHref } from "@/features/hub/format"
import { fetchFavorites, setFavorite, type FavoriteItem, type FavoriteType } from "@/features/hub/mine-api"
import { FAVORITE_LABEL } from "@/features/hub/mine-format"
import { Empty, FavoriteRows } from "@/features/hub/mine-ui"
import { errorMessage, notifyError } from "@/lib/notify"

const KINDS: ("all" | FavoriteType)[] = ["all", "dataset", "api", "model", "agent"]

/** 마이페이지 · 관심 데이터(목업 13) — 상세 화면에서 담은 데이터셋 · API · 모델 · 에이전트. */
export default function MyFavoritesPage() {
  const [items, setItems] = useState<FavoriteItem[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [kind, setKind] = useState<(typeof KINDS)[number]>("all")

  useEffect(() => {
    fetchFavorites().then(setItems).catch((e) => setError(errorMessage(e) ?? "관심 데이터를 불러오지 못했습니다."))
  }, [])

  const remove = async (f: FavoriteItem) => {
    try {
      await setFavorite(f.target_type, f.target_key, false)
      setItems((xs) => (xs ?? []).filter((x) => !(x.target_type === f.target_type && x.target_key === f.target_key)))
    } catch (e) {
      notifyError(e, "관심 데이터에서 빼지 못했습니다.")
    }
  }

  const count = (k: (typeof KINDS)[number]) => (items ?? []).filter((x) => k === "all" || x.target_type === k).length
  const shown = (items ?? []).filter((x) => kind === "all" || x.target_type === kind)

  return (
    <>
      <MyTitle trail={["관심 데이터"]} title="관심 데이터">
        <Link href={hubListHref({})} className="rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">데이터 찾기</Link>
      </MyTitle>
      <p className="mb-5 rounded-lg bg-[#f4f5f6] px-5 py-4 text-[15px]">
        데이터셋 · 오픈 API · AI 모델 · AI 에이전트 상세 화면의 [관심 데이터 담기]로 모은 목록입니다. 최근에 담은 순서로 보이고, 대상이 지워지면 목록에서도 빠집니다.
      </p>
      <div className="mb-3 flex flex-wrap gap-2">
        {KINDS.map((k) => (
          <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)}
            className={`cursor-pointer rounded-full border px-4 py-1.5 text-sm ${kind === k ? "border-[#063a74] bg-[#063a74] font-bold text-white" : "border-[#cdd1d5] bg-white"}`}>
            {k === "all" ? "전체" : FAVORITE_LABEL[k]} {items && count(k)}
          </button>
        ))}
      </div>
      {error ? <ErrorBox message={error} /> : !items ? <LoadingBox /> : shown.length === 0
        ? <Empty>담은 데이터가 없습니다. 상세 화면의 [관심 데이터 담기]를 눌러 보세요.</Empty>
        : <FavoriteRows items={shown} onRemove={(f) => void remove(f)} />}
    </>
  )
}
