import { describe, expect, it } from "vitest"

import {
  eventTitle, issueCommentHtml, nextStatuses, parseSupportTab, purposeLabel, reportHref, requestStatusLabel, typeLabel,
} from "./support-format"

describe("데이터 제공 요청 표시", () => {
  it("상태 · 유형 · 목적 이름(모르는 값은 그대로)", () => {
    expect(requestStatusLabel("DONE")).toBe("제공 완료")
    expect(requestStatusLabel("IN_PROGRESS")).toBe("준비 중")
    expect(typeLabel("ADD_FIELDS")).toBe("기존 데이터 항목 추가")
    expect(purposeLabel("ML")).toBe("AI 모델 학습")
    expect(typeLabel("X")).toBe("X")
  })
  it("처리 기록 제목", () => {
    expect(eventTitle({ kind: "STATUS", to_status: "IN_REVIEW", body: null })).toBe("상태 변경 — 검토 중")
    expect(eventTitle({ kind: "ASSIGN", to_status: null, body: "owen" })).toBe("담당 지정 — owen")
    expect(eventTitle({ kind: "ASSIGN", to_status: null, body: null })).toBe("담당 지정 해제")
  })
  it("다음 상태와 탭", () => {
    expect(nextStatuses("IN_REVIEW")).toEqual(["IN_PROGRESS", "DONE", "REJECTED"])
    expect(parseSupportTab("issue")).toBe("issue")
    expect(parseSupportTab(null)).toBe("provide")
  })
})

describe("오류 신고서 → 댓글", () => {
  it("머리에 [유형] 제목 · 영향 · 기간, 제목은 이스케이프", () => {
    const html = issueCommentHtml({ type: "DELAY", title: " 10월 <적재> 누락 ", impact: "서비스 장애", from: "2026-10-01", to: "2026-10-31", body: "<p>본문</p>" })
    expect(html).toBe("<p><strong>[적재 지연] 10월 &lt;적재&gt; 누락</strong></p><p>오류 영향: 서비스 장애 · 발생 기간: 2026-10-01 ~ 2026-10-31</p><p>본문</p>")
    expect(issueCommentHtml({ type: "IMPROVE", title: "t", impact: "영향 없음 (개선 제안)", body: "" })).not.toContain("발생 기간")
  })
  it("신고 댓글 주소", () => {
    expect(reportHref("12", 7)).toBe("/portal/datasets/12?tab=reviews&comment=7")
  })
})
