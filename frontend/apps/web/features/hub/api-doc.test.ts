import { describe, expect, it } from "vitest"

import type { ApiEndpoint } from "@/features/apis/api"
import { flattenSchema, parseSpecRoot, requestBodyDoc, requestParams, responseDoc, securityText } from "./api-doc"

const ep = (over: Partial<ApiEndpoint>): ApiEndpoint => ({
  id: 1, method: "GET", path: "/x", operation_id: null, summary: null, description: null, tags: null,
  parameters: null, request_body: null, responses: null, security: null, extra: null, ...over,
})

const SPEC = JSON.stringify({
  components: {
    schemas: {
      Customer: {
        type: "object",
        required: ["custNo"],
        properties: {
          custNo: { type: "string", description: "고객 번호", example: "C0001" },
          grade: { type: "string", enum: ["GOLD", "SILVER"] },
          consent: { type: "object", properties: { email: { type: "boolean", description: "이메일 동의" } } },
          orders: { type: "array", items: { $ref: "#/components/schemas/Order" } },
          tags: { type: "array", items: { type: "string" } },
        },
      },
      Order: { type: "object", properties: { id: { type: "integer", format: "int64" }, parent: { $ref: "#/components/schemas/Order" } } },
      Loop: { $ref: "#/components/schemas/Loop" },
    },
    parameters: { Page: { name: "page", in: "query", schema: { type: "integer", default: 1 } } },
  },
})
const root = parseSpecRoot(SPEC)

describe("flattenSchema", () => {
  it("중첩 객체는 점, 객체 배열은 [] 로 펼치고 $ref 를 푼다", () => {
    const { fields } = flattenSchema(root, { $ref: "#/components/schemas/Customer" })
    const names = fields.map((f) => f.name)
    expect(names).toEqual(expect.arrayContaining(["custNo", "grade", "consent", "consent.email", "orders", "orders[].id", "tags"]))
    expect(names).not.toContain("tags[]") // 단순 값 배열은 펼치지 않는다
    const cust = fields.find((f) => f.name === "custNo")!
    expect(cust).toMatchObject({ required: true, description: "고객 번호", example: "C0001", type: "string" })
    expect(fields.find((f) => f.name === "grade")!.example).toBe("GOLD | SILVER")
    expect(fields.find((f) => f.name === "orders")!.type).toBe("array<Order>")
    expect(fields.find((f) => f.name === "orders[].id")!.type).toBe("integer (int64)")
  })

  it("자기 자신을 가리키는 스키마도 멈추지 않는다", () => {
    expect(() => flattenSchema(root, { $ref: "#/components/schemas/Order" })).not.toThrow()
    expect(flattenSchema(root, { $ref: "#/components/schemas/Loop" }).fields).toEqual([])
  })

  it("최상위 배열은 [] 아래로", () => {
    const { fields } = flattenSchema(null, { type: "array", items: { type: "object", properties: { a: { type: "string" } } } })
    expect(fields.map((f) => f.name)).toEqual(["[].a"])
  })

  it("allOf 는 속성을 합친다", () => {
    const { fields } = flattenSchema(null, { allOf: [{ type: "object", properties: { a: { type: "string" } } }, { properties: { b: { type: "integer" } }, required: ["b"] }] })
    expect(fields.map((f) => [f.name, f.required])).toEqual([["a", false], ["b", true]])
  })
})

describe("requestParams", () => {
  it("본문 파라미터는 빼고 경로 변수는 필수, 필수를 앞에", () => {
    const rows = requestParams(ep({
      parameters: [
        { $ref: "#/components/parameters/Page" },
        { name: "id", in: "path", type: "integer" },
        { name: "body", in: "body", schema: { type: "object" } },
      ],
    }), root)
    expect(rows.map((r) => [r.name, r.location, r.required])).toEqual([["id", "path", true], ["page", "query", false]])
    expect(rows[1]!.example).toBe("1")
  })
})

describe("requestBodyDoc", () => {
  it("OpenAPI 3 본문은 JSON 미디어 타입을 고른다", () => {
    const doc = requestBodyDoc(ep({ request_body: { content: { "text/plain": {}, "application/json": { schema: { $ref: "#/components/schemas/Order" } } } } }), root)
    expect(doc?.mime).toBe("application/json")
    expect(doc?.fields.map((f) => f.name)).toContain("id")
  })

  it("Swagger 2 in: body, 본문이 없으면 null", () => {
    expect(requestBodyDoc(ep({ parameters: [{ name: "b", in: "body", schema: { properties: { x: { type: "string" } } } }] }), null)?.fields.map((f) => f.name)).toEqual(["x"])
    expect(requestBodyDoc(ep({}), null)).toBeNull()
  })
})

describe("responseDoc", () => {
  it("2xx 응답을 고르고 스키마를 펼친다", () => {
    const doc = responseDoc(ep({
      responses: {
        "404": { description: "없음" },
        "200": { description: "성공", content: { "application/json": { schema: { $ref: "#/components/schemas/Order" } } } },
      },
    }), root)
    expect(doc).toMatchObject({ status: "200", description: "성공", mime: "application/json" })
    expect(doc?.fields.map((f) => f.name)).toContain("id")
  })

  it("설명만 있는 수동 등록 응답", () => {
    expect(responseDoc(ep({ responses: { "200": "대여 상세", "404": "없음" } }), null)).toMatchObject({ status: "200", description: "대여 상세", fields: [] })
  })

  it("상태 코드가 아닌 평문 스키마는 그대로 본문으로", () => {
    const doc = responseDoc(ep({ responses: { type: "object", properties: { ok: { type: "boolean" } } } }), null)
    expect(doc?.fields.map((f) => f.name)).toEqual(["ok"])
  })

  it("응답 정의가 없으면 null", () => {
    expect(responseDoc(ep({}), null)).toBeNull()
  })
})

describe("securityText", () => {
  it("스킴 종류별 한 줄", () => {
    expect(securityText([
      { scheme_name: "k", type: "apiKey", config: { type: "apiKey", in: "header", name: "X-API-Key" } },
      { scheme_name: "b", type: "http", config: { scheme: "bearer", bearerFormat: "JWT" } },
      { scheme_name: "o", type: "oauth2", config: null },
    ])).toBe("API 키 (header X-API-Key), Bearer 토큰 (JWT), OAuth 2.0")
    expect(securityText([])).toBe("")
  })
})
