import { describe, expect, it } from "vitest"

import type { QualityDefinition, QualityIndicator } from "@/features/quality/api"
import {
  copyName,
  criteriaText,
  definableCategories,
  definitionFormError,
  definitionPayload,
  filterDefinitions,
  typeForCategory,
  usesOrgDefault,
  type DefinitionForm,
} from "@/features/quality/definitions"

const indicator = (key: string, check_types: string[], definable = true): QualityIndicator => ({
  key, name: key, area: "VALIDITY", area_name: "유효성", check_types, description: "", definable,
})
const form = (over: Partial<DefinitionForm> = {}): DefinitionForm => ({
  name: "여부 Y/N", category: "YN", checkType: "ACCEPTED_VALUES", expected: "Y,N", threshold: "100",
  severity: "WARNING", description: "", ...over,
})

describe("품질 지표 정의", () => {
  it("정의할 수 있는 분류만 고른다", () => {
    const all = [indicator("YN", ["ACCEPTED_VALUES"]), indicator("LOGICAL", ["LOGICAL"], false)]
    expect(definableCategories(all).map((i) => i.key)).toEqual(["YN"])
  })

  it("분류를 바꾸면 유형을 그 분류에 맞춘다", () => {
    const amount = indicator("AMOUNT", ["MIN_VALUE", "MAX_VALUE"])
    expect(typeForCategory(amount, "MAX_VALUE")).toBe("MAX_VALUE")
    expect(typeForCategory(amount, "REGEX")).toBe("MIN_VALUE")
    expect(typeForCategory(undefined, "REGEX")).toBe("REGEX")
  })

  it("진단 기준을 한 줄로 적는다", () => {
    const of = (check_type: string, expected_value: string | null, threshold = 100) =>
      criteriaText({ check_type, expected_value, threshold })
    expect(of("NOT_NULL", null)).toBe("NULL 없음")
    expect(of("NOT_NULL", null, 95)).toBe("NULL 아닌 값 95% 이상")
    expect(of("UNIQUE", null)).toBe("중복 없음")
    expect(of("DATE_FORMAT", "YYYYMMDD")).toBe("날짜 형식 YYYYMMDD")
    expect(of("ACCEPTED_VALUES", "Y, N,")).toBe("허용 값 Y · N")
    expect(of("MIN_VALUE", "0")).toBe("0 이상")
    expect(of("MAX_VALUE", "100")).toBe("100 이하")
    expect(of("WHITESPACE", null)).toBe("앞뒤 공백 · 제어 문자 없음")
    expect(of("WHITESPACE", "#$")).toBe("앞뒤 공백 · 제어 문자 · #$ 없음")
  })

  it("저장하기 전에 빠진 값을 알린다", () => {
    expect(definitionFormError(form())).toBeNull()
    expect(definitionFormError(form({ name: " " }))).toBe("이름을 적으세요.")
    expect(definitionFormError(form({ category: "" }))).toBe("진단 기준을 고르세요.")
    expect(definitionFormError(form({ category: "CODE", expected: " " }))).toContain("허용 값")
    expect(definitionFormError(form({ checkType: "MIN_VALUE", expected: "zero" }))).toBe("기준값은 숫자여야 합니다.")
    expect(definitionFormError(form({ checkType: "NOT_NULL", expected: "", threshold: "101" }))).toContain("임계값")
    expect(definitionFormError(form({ checkType: "WHITESPACE", expected: "" }))).toBeNull()
  })

  it("복사본 이름은 겹치지 않게 짓는다", () => {
    expect(copyName("여부 Y/N", ["여부 Y/N"])).toBe("여부 Y/N 복사")
    expect(copyName("여부 Y/N", ["여부 Y/N", "여부 y/n 복사"])).toBe("여부 Y/N 복사 2")
    expect(copyName("여부 Y/N 복사", ["여부 Y/N", "여부 Y/N 복사"])).toBe("여부 Y/N 복사 2")  // 복사본의 복사
    expect(copyName("여부 Y/N 복사 2", ["여부 Y/N 복사", "여부 Y/N 복사 2"])).toBe("여부 Y/N 복사 3")
  })

  it("AI-Ready 더미 값 · 데이터 연속성 기준", () => {
    const of = (check_type: string, expected_value: string | null, threshold = 100) =>
      criteriaText({ check_type, expected_value, threshold })
    expect(of("DUMMY_VALUE", null)).toBe("흔한 더미 값 없음")
    expect(of("DUMMY_VALUE", "999999, N/A", 99)).toBe("더미 값(999999 · N/A) 아닌 값 99% 이상")
    expect(of("CONTINUITY", "DAY")).toBe("빠진 일 없음")
    expect(of("CONTINUITY", "month YYYYMM", 90)).toBe("있는 월 90% 이상 (YYYYMM)")
    const dummy = form({ category: "DUMMY", checkType: "DUMMY_VALUE", expected: "", threshold: "99" })
    expect(definitionFormError(dummy)).toBeNull()
    expect(definitionPayload(dummy)).toMatchObject({ expected_value: null, threshold: 99 })
    const cont = (expected: string) => definitionFormError(form({ category: "CONTINUITY", checkType: "CONTINUITY", expected }))
    expect(cont("")).toContain("기간 단위")
    expect(cont("FORTNIGHT")).toContain("HOUR · DAY · WEEK · MONTH · YEAR")
    expect(cont("day YYYYMMDD")).toBeNull()
    expect(cont("week")).toBeNull()
    expect(of("CONTINUITY", "WEEK")).toBe("빠진 주 없음")
  })

  it("AI-Ready 다양성 · 여러 컬럼 키 · 표준 코드 그룹 기준", () => {
    const of = (check_type: string, expected_value: string | null, threshold = 100) =>
      criteriaText({ check_type, expected_value, threshold })
    expect(of("DIVERSITY", null)).toBe("가장 많은 값 90% 이하")
    expect(of("DIVERSITY", "80")).toBe("가장 많은 값 80% 이하")
    expect(of("COMPOSITE_UNIQUE", '["base_ymd","area_cd"]')).toBe("키 (base_ymd, area_cd) 중복 없음")
    expect(of("COMPOSITE_UNIQUE", "a,b", 99)).toBe("키 (a, b) 겹치지 않는 행 99% 이상")
    expect(of("ACCEPTED_VALUES", '{"code_group_id": 7}')).toBe("표준 코드 그룹 #7 의 코드 값")
    const div = (expected: string) => definitionFormError(form({ category: "DIVERSITY", checkType: "DIVERSITY", expected }))
    expect(div("")).toBeNull()
    expect(div("80")).toBeNull()
    expect(div("0")).toContain("100 이하")
    expect(div("150")).toContain("100 이하")
    expect(definitionPayload(form({ category: "DIVERSITY", checkType: "DIVERSITY", expected: "", threshold: "50" })))
      .toMatchObject({ expected_value: null, threshold: 100 })
  })

  it("날짜 형식 · 여부 허용 값은 비우면 기관 공통 기본값", () => {
    expect(usesOrgDefault("DATE", "DATE_FORMAT")).toBe(true)
    expect(usesOrgDefault("YN", "ACCEPTED_VALUES")).toBe(true)
    expect(usesOrgDefault("CODE", "ACCEPTED_VALUES")).toBe(false)
    expect(usesOrgDefault("DATE", "DATE_RANGE")).toBe(false)
    expect(definitionFormError(form({ expected: "" }))).toBeNull()
    expect(definitionFormError(form({ category: "DATE", checkType: "DATE_FORMAT", expected: "" }))).toBeNull()
    expect(definitionFormError(form({ category: "DATE", checkType: "DATE_RANGE", expected: "" }))).toContain("날짜 범위")
    expect(definitionPayload(form({ expected: " " })).expected_value).toBeNull()
    const of = (check_type: string) => criteriaText({ check_type, expected_value: null, threshold: 100 })
    expect(of("DATE_FORMAT")).toBe("날짜 형식 — 기관 표준 형식")
    expect(of("ACCEPTED_VALUES")).toBe("허용 값 — 기관 공통 여부 값")
  })

  it("분류의 유형 가운데 미리 정의할 수 있는 것만 고르게 한다", () => {
    const dup = { ...indicator("DUPLICATE", ["UNIQUE", "CROSS_DUPLICATE"]), definable_types: ["UNIQUE"] }
    expect(definableCategories([dup])[0]!.check_types).toEqual(["UNIQUE"])
    expect(definableCategories([indicator("YN", ["ACCEPTED_VALUES", "REGEX"])])[0]!.check_types)
      .toEqual(["ACCEPTED_VALUES", "REGEX"])  // 예전 서버(definable_types 없음)는 그대로
  })

  it("유형이 쓰지 않는 값은 보내지 않는다", () => {
    expect(definitionPayload(form({ name: " 여부 ", threshold: "50", description: " " }))).toEqual({
      name: "여부", category: "YN", check_type: "ACCEPTED_VALUES", expected_value: "Y,N", threshold: 100,
      severity: "WARNING", description: null,
    })
    const required = definitionPayload(form({ checkType: "NOT_NULL", category: "REQUIRED", expected: "x", threshold: "95" }))
    expect([required.expected_value, required.threshold]).toEqual([null, 95])
  })
})

describe("품질 지표 탭 거르기", () => {
  const def = (id: number, name: string, category: string, description: string | null = null) =>
    ({ id, name, category, description }) as QualityDefinition
  const all = [def(1, "여부 Y/N", "CODE"), def(2, "우편번호", "FORMAT", "다섯 자리"), def(3, "필수값", "REQUIRED")]

  it("이름 · 설명으로 찾고 분류로 거른다", () => {
    expect(filterDefinitions(all, "", "all").map((d) => d.id)).toEqual([1, 2, 3])
    expect(filterDefinitions(all, "y/n", "all").map((d) => d.id)).toEqual([1])
    expect(filterDefinitions(all, "다섯", "all").map((d) => d.id)).toEqual([2])
    expect(filterDefinitions(all, "", "REQUIRED").map((d) => d.id)).toEqual([3])
    expect(filterDefinitions(all, "우편", "REQUIRED")).toEqual([])
  })
})
