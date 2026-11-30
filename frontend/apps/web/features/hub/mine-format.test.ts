import { describe, expect, it } from "vitest"

import { changedAgo, favoriteHref, notifyKind, passwordProblem, qualityTone } from "./mine-format"

describe("마이페이지 표시", () => {
  const now = new Date(2026, 10, 24, 15, 0)
  it("최근 수정 표현", () => {
    expect(changedAgo(new Date(2026, 10, 24, 1, 0).toISOString(), now)).toBe("오늘 수정")
    expect(changedAgo(new Date(2026, 10, 23, 23, 0).toISOString(), now)).toBe("어제 수정")
    expect(changedAgo(new Date(2026, 10, 21).toISOString(), now)).toBe("3일 전 수정")
    expect(changedAgo(new Date(2026, 10, 10).toISOString(), now)).toBe("2주 전 수정")
    expect(changedAgo(new Date(2026, 5, 1).toISOString(), now)).toBe("2026-06-01 수정")
    expect(changedAgo(null, now)).toBe("")
  })
  it("관심 데이터 주소", () => {
    expect(favoriteHref("dataset", "12")).toBe("/portal/datasets/12")
    expect(favoriteHref("model", "argus.ml.iris")).toBe("/portal/models/argus.ml.iris")
    expect(favoriteHref("api", "a b")).toBe("/portal/apis/a%20b")
  })
  it("알림 종류 · 품질 색", () => {
    expect(notifyKind("ACCESS").label).toBe("이용 신청")
    expect(notifyKind("X").label).toBe("알림")
    expect(qualityTone(71)).toContain("8a3b00")
    expect(qualityTone(null)).toContain("cdd1d5")
  })
  it("비밀번호 규칙 — 8자 · 소문자 · 숫자 · 확인 일치", () => {
    expect(passwordProblem("abc1", "abc1")).toBe("8자 이상이어야 합니다.")
    expect(passwordProblem("ABCDEFG1", "ABCDEFG1")).toBe("소문자를 1자 이상 넣어 주세요.")
    expect(passwordProblem("abcdefgh", "abcdefgh")).toBe("숫자를 1자 이상 넣어 주세요.")
    expect(passwordProblem("abcdefg1", "abcdefg2")).toBe("새 비밀번호 확인이 다릅니다.")
    expect(passwordProblem("abcdefg1", "abcdefg1")).toBeNull()
  })
})
