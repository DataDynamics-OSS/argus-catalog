import { describe, expect, it } from "vitest"

import { linkForArea } from "./area-link"

describe("linkForArea (TODO-UI-027)", () => {
  it("콘솔에서 연 결재 알림은 콘솔 내 결재함으로", () => {
    expect(linkForArea("/portal/my/data?tab=requests", "console")).toBe("/console/my-approvals")
    expect(linkForArea("/portal/my/data?tab=changes", "console")).toBe("/console/my-approvals")
  })

  it("포털에서 연 결재 알림은 그대로 포털 결재 화면", () => {
    expect(linkForArea("/portal/my/data?tab=requests", "portal")).toBe("/portal/my/data?tab=requests")
  })

  it("포털에서 연 콘솔 결재함 링크는 포털 내 데이터 관리로", () => {
    expect(linkForArea("/console/my-approvals", "portal")).toBe("/portal/my/data")
  })

  it("결재가 아닌 링크는 바꾸지 않는다", () => {
    expect(linkForArea("/portal/my/data?tab=fulfillment", "console")).toBe("/portal/my/data?tab=fulfillment")
    expect(linkForArea("/portal/my/grants", "console")).toBe("/portal/my/grants")
    expect(linkForArea("/console/datasets/5?tab=comments&comment=3", "portal")).toBe("/console/datasets/5?tab=comments&comment=3")
    expect(linkForArea("/console/my-approvals-x", "portal")).toBe("/console/my-approvals-x")
  })
})
