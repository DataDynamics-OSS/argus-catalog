/**
 * 사용자 포털 오픈 API 상세 — 엔드포인트 문서를 공공데이터포털식 "요청 변수 · 출력 결과" 표로 풀어 주는 규칙(TODO-UI-003).
 *
 * OpenAPI 3(content.schema), Swagger 2(in: body · responses.schema), 수동 등록의 평문 JSON 스키마를 모두 받고,
 * $ref 는 원본 스펙(raw_spec, JSON)에서 푼다. 중첩 객체는 점(.)으로, 배열 항목은 `[]` 로 이어 한 줄씩 펼친다.
 */

import type { ApiEndpoint } from "@/features/apis/api"

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => !!v && typeof v === "object" && !Array.isArray(v)

/** 펼칠 깊이와 줄 수 상한 — 아주 큰 스키마도 화면이 멈추지 않게 */
const MAX_DEPTH = 5
const MAX_ROWS = 200

export type DocField = {
  /** 펼친 이름(예: `consent.email`, `items[].id`) */
  name: string
  /** 위치(path · query · header · cookie · body) — 출력 결과에는 없음 */
  location?: string
  type: string
  required: boolean
  description: string
  example: string
}

export type ResponseDoc = {
  status: string
  description: string
  mime: string | null
  fields: DocField[]
  /** 줄 수 상한으로 잘렸으면 true */
  truncated: boolean
}

/** 원본 스펙 JSON 을 객체로(YAML · 잘못된 값이면 null — 그때는 $ref 를 풀지 못한다). */
export function parseSpecRoot(rawSpec: string | null | undefined): Obj | null {
  if (!rawSpec) return null
  try {
    const r = JSON.parse(rawSpec) as unknown
    return isObj(r) ? r : null
  } catch {
    return null
  }
}

function resolveRef(root: Obj | null, ref: string): unknown {
  if (!root || !ref.startsWith("#/")) return undefined
  let cur: unknown = root
  for (const raw of ref.slice(2).split("/")) {
    const key = raw.replace(/~1/g, "/").replace(/~0/g, "~")
    if (!isObj(cur)) return undefined
    cur = cur[key]
  }
  return cur
}

/** $ref 사슬을 따라간 값. 순환이거나 못 찾으면 undefined. */
function deref(root: Obj | null, v: unknown, seen: Set<string> = new Set()): unknown {
  let cur = v
  while (isObj(cur) && typeof cur.$ref === "string") {
    const ref = cur.$ref
    if (seen.has(ref)) return undefined
    seen.add(ref)
    cur = resolveRef(root, ref)
  }
  return cur
}

function typeName(s: Obj): string {
  const t = Array.isArray(s.type) ? s.type.filter((x) => x !== "null").join(" | ") : String(s.type ?? "")
  if (t === "array" && isObj(s.items)) {
    const it = s.items
    const inner = typeof it.$ref === "string" ? it.$ref.split("/").pop() : String(it.type ?? "")
    return inner ? `array<${inner}>` : "array"
  }
  const base = t || (isObj(s.properties) ? "object" : "")
  if (!base) return "-"
  return s.format ? `${base} (${String(s.format)})` : base
}

function exampleText(s: Obj): string {
  const v = s.example !== undefined ? s.example
    : s.default !== undefined ? s.default
    : Array.isArray(s.enum) && s.enum.length > 0 ? s.enum.slice(0, 5).join(" | ")
    : undefined
  if (v === undefined || v === null) return ""
  return typeof v === "string" ? v : JSON.stringify(v)
}

function describe(s: Obj): string {
  return String(s.description ?? s.title ?? "").trim()
}

/** allOf 는 속성을 합치고, oneOf · anyOf 는 첫 갈래만 본다. */
function mergeComposite(root: Obj | null, s: Obj, seen: Set<string>): Obj {
  if (Array.isArray(s.allOf)) {
    const props: Obj = {}
    const required: string[] = []
    for (const part of s.allOf) {
      const p = deref(root, part, new Set(seen))
      if (!isObj(p)) continue
      const m = mergeComposite(root, p, seen)
      if (isObj(m.properties)) Object.assign(props, m.properties)
      if (Array.isArray(m.required)) required.push(...(m.required as string[]))
    }
    return { ...s, type: "object", properties: { ...(isObj(s.properties) ? s.properties : {}), ...props }, required }
  }
  for (const k of ["oneOf", "anyOf"] as const) {
    const arr = s[k]
    if (Array.isArray(arr) && arr.length > 0) {
      const first = deref(root, arr[0], new Set(seen))
      if (isObj(first)) return { ...mergeComposite(root, first, seen), description: s.description ?? first.description }
    }
  }
  return s
}

/** 스키마를 한 줄씩 펼친다. prefix 가 빈 문자열이면 최상위(이름 없는 본문). */
export function flattenSchema(root: Obj | null, schema: unknown): { fields: DocField[]; truncated: boolean } {
  const out: DocField[] = []
  let truncated = false

  const walk = (raw: unknown, prefix: string, required: boolean, depth: number, seen: Set<string>) => {
    if (out.length >= MAX_ROWS) { truncated = true; return }
    const localSeen = new Set(seen)
    const d = deref(root, raw, localSeen)
    if (!isObj(d)) return
    const s = mergeComposite(root, d, localSeen)
    const props = isObj(s.properties) ? s.properties : null
    const req = new Set(Array.isArray(s.required) ? (s.required as string[]) : [])

    if (prefix) {
      out.push({ name: prefix, type: typeName(s), required, description: describe(s), example: exampleText(s) })
    }
    if (depth >= MAX_DEPTH) return
    if (props) {
      for (const [name, ps] of Object.entries(props)) {
        walk(ps, prefix ? `${prefix}.${name}` : name, req.has(name), depth + 1, localSeen)
      }
    } else if (s.type === "array" || isObj(s.items)) {
      const items = deref(root, s.items, new Set(localSeen))
      if (isObj(items)) {
        const merged = mergeComposite(root, items, localSeen)
        // 항목이 객체면 속성을 `이름[].속성` 으로, 단순 값이면 위 줄의 타입(array<string>)으로 충분하다
        if (isObj(merged.properties)) walk(s.items, `${prefix}[]`, false, depth + 1, localSeen)
      }
    }
  }

  const top = deref(root, schema)
  if (isObj(top)) {
    const s = mergeComposite(root, top, new Set())
    // 최상위가 배열이면 `[]` 아래로 펼친다
    if (!isObj(s.properties) && (s.type === "array" || isObj(s.items))) walk(s.items, "[]", false, 0, new Set())
    else walk(s, "", false, 0, new Set())
  }
  // 최상위 `[]` 줄은 표에 의미가 없어 뺀다(아래 줄의 `[].id` 로 알 수 있음)
  return { fields: out.filter((f) => f.name !== "[]"), truncated }
}

type RawParam = {
  name?: string; in?: string; required?: boolean; description?: string
  type?: string; format?: string; example?: unknown; default?: unknown; enum?: unknown[]
  schema?: unknown; $ref?: string
}

/** 요청 변수 — 경로 · 쿼리 · 헤더 · 쿠키 파라미터(본문은 requestBodyDoc). 필수를 앞에. */
export function requestParams(endpoint: ApiEndpoint, root: Obj | null): DocField[] {
  const rows: DocField[] = []
  for (const raw of endpoint.parameters ?? []) {
    const p = deref(root, raw) as RawParam | undefined
    if (!isObj(p) || !p.name || p.in === "body" || p.in === "formData") continue
    const schema = deref(root, p.schema)
    const s: Obj = isObj(schema) ? schema : (p as Obj)
    const example = p.example !== undefined ? (typeof p.example === "string" ? p.example : JSON.stringify(p.example)) : exampleText(s)
    rows.push({
      name: p.name,
      location: p.in ?? "",
      type: typeName(s),
      required: p.required === true || p.in === "path",
      description: String(p.description ?? describe(s)).trim(),
      example,
    })
  }
  return rows.sort((a, b) => Number(b.required) - Number(a.required))
}

const JSON_MIME = /json/i

function pickMedia(content: unknown): { mime: string | null; schema: unknown } | null {
  if (!isObj(content)) return null
  const entries = Object.entries(content)
  if (entries.length === 0) return null
  const [mime, media] = entries.find(([m]) => JSON_MIME.test(m)) ?? entries[0]!
  return { mime, schema: isObj(media) ? media.schema : undefined }
}

/** 요청 본문의 필드 — 없으면 null. */
export function requestBodyDoc(endpoint: ApiEndpoint, root: Obj | null): { mime: string | null; fields: DocField[]; truncated: boolean } | null {
  const rb = deref(root, endpoint.request_body)
  let mime: string | null = null
  let schema: unknown
  if (isObj(rb) && isObj(rb.content)) {
    const m = pickMedia(rb.content)
    if (!m) return null
    mime = m.mime
    schema = m.schema
  } else if (isObj(rb) && (rb.type !== undefined || isObj(rb.properties))) {
    schema = rb
  } else {
    const bodyParam = (endpoint.parameters ?? []).map((p) => deref(root, p)).find((p) => isObj(p) && p.in === "body") as Obj | undefined
    if (!bodyParam) return null
    schema = bodyParam.schema
  }
  const { fields, truncated } = flattenSchema(root, schema)
  return fields.length > 0 ? { mime, fields, truncated } : null
}

/** 출력 결과 — 성공 응답(2xx, 없으면 default · 첫 응답) 하나를 펼친다. 응답 정의가 없으면 null. */
export function responseDoc(endpoint: ApiEndpoint, root: Obj | null): ResponseDoc | null {
  const responses = endpoint.responses
  if (!isObj(responses)) return null
  const codes = Object.keys(responses)
  if (codes.length === 0) return null
  // 상태 코드 형태가 아니면(수동 등록의 평문 스키마) 그 자체를 응답 본문 스키마로 본다
  if (!codes.every((k) => /^\d{3}$/.test(k) || /^\dXX$/i.test(k) || k === "default")) {
    const { fields, truncated } = flattenSchema(root, responses)
    return fields.length > 0 ? { status: "", description: "", mime: null, fields, truncated } : null
  }
  const code = codes.filter((c) => /^2/.test(c)).sort()[0] ?? (codes.includes("default") ? "default" : codes[0]!)
  const r = deref(root, responses[code])
  // 수동 등록은 `{"200": "대여 상세"}` 처럼 설명만 두기도 한다
  if (typeof r === "string") return { status: code, description: r.trim(), mime: null, fields: [], truncated: false }
  if (!isObj(r)) return { status: code, description: "", mime: null, fields: [], truncated: false }
  const media = isObj(r.content) ? pickMedia(r.content) : null
  const schema = media ? media.schema : r.schema
  const { fields, truncated } = flattenSchema(root, schema)
  return { status: code, description: String(r.description ?? "").trim(), mime: media?.mime ?? null, fields, truncated }
}

/** 인증 방식 한 줄 — 보안 스킴 이름 · 종류 · 넣는 곳(헤더 이름 등). 없으면 빈 문자열. */
export function securityText(schemes: { scheme_name: string; type: string | null; config: Record<string, unknown> | null }[]): string {
  return schemes.map((s) => {
    const c = s.config ?? {}
    const type = String(s.type ?? c.type ?? "").toLowerCase()
    if (type === "apikey") return `API 키 (${String(c.in ?? "header")} ${String(c.name ?? "")})`.replace(/\s+\)/, ")")
    if (type === "http") return String(c.scheme ?? "").toLowerCase() === "basic" ? "HTTP Basic" : `Bearer 토큰${c.bearerFormat ? ` (${String(c.bearerFormat)})` : ""}`
    if (type === "oauth2") return "OAuth 2.0"
    if (type === "openidconnect") return "OpenID Connect"
    if (type === "mutualtls") return "상호 TLS"
    return s.scheme_name
  }).filter(Boolean).join(", ")
}
