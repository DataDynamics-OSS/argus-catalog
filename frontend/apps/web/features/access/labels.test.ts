import { describe, expect, it } from "vitest"

import { addDays, canRenew, daysLeft, myRequestHref, requestFormHref } from "./labels"

describe("이용 신청 표시 규칙", () => {
  const today = new Date(2026, 10, 23)

  it("남은 날 · 연장 가능", () => {
    expect(daysLeft("2026-11-23", today)).toBe(0)
    expect(daysLeft("2026-12-23", today)).toBe(30)
    expect(daysLeft("bad", today)).toBeNull()
    expect(canRenew({ status: "ACTIVE", valid_until: "2026-12-23" }, today)).toBe(true)
    expect(canRenew({ status: "ACTIVE", valid_until: "2026-12-24" }, today)).toBe(false)
    expect(canRenew({ status: "EXPIRED", valid_until: "2026-11-30" }, today)).toBe(false)
    expect(canRenew({ status: "ACTIVE", valid_until: "2026-11-22" }, today)).toBe(false)
  })

  it("주소 · 날짜 더하기", () => {
    expect(requestFormHref(3)).toBe("/portal/requests/new?dataset=3")
    expect(requestFormHref(3, 9)).toBe("/portal/requests/new?dataset=3&renew=9")
    expect(myRequestHref(7)).toBe("/portal/my/requests/7")
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01")
  })
})
