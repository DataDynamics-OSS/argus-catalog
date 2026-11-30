import { describe, expect, it } from "vitest"

import { applyResultMessage, candidateStatusText, curatedSummary } from "./rename-candidate"

describe("이름 변경 후보 문구", () => {
  it("옮길 값 요약", () => {
    expect(curatedSummary({ curated: { description: "x", pii_type: "PHONE" }, terms: [{ term_id: 1, mapping_type: "MATCHED" }] }))
      .toBe("설명 · 개인정보 유형 · 용어 매핑 1개")
    expect(curatedSummary({})).toBe("")
  })

  it("값 옮기기 결과 — 건너뛴 칸", () => {
    expect(applyResultMessage({
      from: "phone", to: "mobile", applied: ["pii_type", "unit"], skipped: ["description"],
      terms_restored: [3], terms_skipped: [],
    })).toBe("phone → mobile: 개인정보 유형 · 단위 · 용어 매핑 1개 을(를) 옮겼습니다. 이미 값이 있어 건너뜀: 설명")
    expect(applyResultMessage({ from: "a", to: "b", applied: [], skipped: [], terms_restored: [], terms_skipped: [] }))
      .toBe("a → b: 옮길 값이 없었습니다.")
  })

  it("처리 상태", () => {
    expect(candidateStatusText({ status: "pending" })).toBeNull()
    expect(candidateStatusText({ status: "applied", by: "alice" })).toBe("alice 님이 값을 옮겼습니다.")
    expect(candidateStatusText({ status: "dismissed" })).toBe("무시했습니다.")
  })
})
