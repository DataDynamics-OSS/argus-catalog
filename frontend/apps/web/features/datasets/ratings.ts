/** 이용자 평가 표시 도우미 (TODO-096 — 별점 1~5 · 사용 사례) */

/** 머리글 · 목록의 평균 표시 — "4.2 (12)". 평가가 없으면 null(표시하지 않음). */
export function formatRatingAverage(average: number | null | undefined, count: number): string | null {
  if (!count || average == null) return null
  return `${average.toFixed(1)} (${count})`
}

/** 별 다섯 개의 채움 — 평균을 0.5 단위로 반올림해 "full" · "half" · "empty". */
export function starFills(value: number): Array<"full" | "half" | "empty"> {
  const v = Math.round(Math.max(0, Math.min(5, value)) * 2) / 2
  return [1, 2, 3, 4, 5].map((i) => (v >= i ? "full" : v >= i - 0.5 ? "half" : "empty"))
}

/** 점수별 비율(%) — 막대 그래프용. 총 건수가 0 이면 모두 0. */
export function histogramPercents(histogram: Record<string, number>, count: number): Array<{ score: number; n: number; pct: number }> {
  return [5, 4, 3, 2, 1].map((score) => {
    const n = histogram[String(score)] ?? 0
    return { score, n, pct: count ? Math.round((n / count) * 100) : 0 }
  })
}
