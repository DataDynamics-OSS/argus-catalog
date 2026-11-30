import { describe, expect, it } from "vitest"

import { assetHref, fromLocalInput, isBlankHtml, isNewNotice, toLocalInput } from "./board-format"

describe("isNewNotice", () => {
  const now = new Date("2026-11-24T12:00:00Z")
  it("7일 안이면 새 글", () => {
    expect(isNewNotice({ published_at: "2026-11-20T00:00:00Z", created_at: null }, now)).toBe(true)
    expect(isNewNotice({ published_at: "2026-11-10T00:00:00Z", created_at: null }, now)).toBe(false)
  })
  it("게시일이 없으면 작성일, 둘 다 없거나 잘못되면 아님", () => {
    expect(isNewNotice({ published_at: null, created_at: "2026-11-23T00:00:00Z" }, now)).toBe(true)
    expect(isNewNotice({ published_at: null, created_at: null }, now)).toBe(false)
    expect(isNewNotice({ published_at: "x", created_at: null }, now)).toBe(false)
  })
})

describe("assetHref", () => {
  it("종류별 포털 상세 주소", () => {
    expect(assetHref("dataset", "12")).toBe("/portal/datasets/12")
    expect(assetHref("dataset", "sales")).toBeNull()
    expect(assetHref("api", "환율 정보")).toBe(`/portal/apis/${encodeURIComponent("환율 정보")}`)
    expect(assetHref("mcp", "catalog")).toBe("/portal/mcp-servers/catalog")
    expect(assetHref("oci", "a/b")).toBe("/portal/oci-models/a%2Fb")
  })
})

describe("datetime-local", () => {
  it("왕복", () => {
    const iso = fromLocalInput("2026-11-30T22:00")!
    expect(toLocalInput(iso)).toBe("2026-11-30T22:00")
    expect(fromLocalInput("")).toBeNull()
    expect(toLocalInput(null)).toBe("")
  })
})

describe("isBlankHtml", () => {
  it("태그 · 공백만이면 빈 본문, 이미지는 내용", () => {
    expect(isBlankHtml("<p>&nbsp; </p><p></p>")).toBe(true)
    expect(isBlankHtml("<p>가</p>")).toBe(false)
    expect(isBlankHtml('<p><img src="x"></p>')).toBe(false)
  })
})
