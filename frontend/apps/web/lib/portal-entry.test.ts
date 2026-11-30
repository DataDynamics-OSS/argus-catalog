import { describe, expect, it } from "vitest"

import { CONSOLE_PATH, landingPath, PORTAL_PATH } from "./portal-entry"

describe("landingPath", () => {
  it("관리자는 관리 콘솔, 그 밖은 사용자 포털", () => {
    expect(landingPath(true)).toBe(CONSOLE_PATH)
    expect(landingPath(false)).toBe(PORTAL_PATH)
  })

  it("사용자 정보가 없으면 사용자 포털", () => {
    expect(landingPath(undefined)).toBe(PORTAL_PATH)
    expect(landingPath(null)).toBe(PORTAL_PATH)
  })
})
