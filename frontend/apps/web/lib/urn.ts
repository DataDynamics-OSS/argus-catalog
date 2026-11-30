// Argus URN 해석 — backend ``app/core/urn.py`` 와 같은 규칙(design/urn-design.md). 화면은 URN 을 만들지 않고 해석만 한다.
//   urn:argus:{종류}:{이름}                 데이터셋이 아닌 것 (model · api · agent · mcp)
//   urn:argus:dataset:{카탈로그 키}:{경로}   데이터셋 — 경로 단계는 "." 로 구분, 단계 안의 "." ":" "%" 등은 퍼센트 인코딩
//   urn:argus:mcp-deployment:{서버}:{환경}

export type UrnKind = "dataset" | "model" | "api" | "agent" | "mcp" | "mcp-deployment"

export type ParsedUrn = {
  kind: UrnKind
  /** 데이터셋: 카탈로그 키, MCP 배포: 서버 이름, 그 밖: null */
  scope: string | null
  /** 데이터셋: qualified_name(디코딩), MCP 배포: 환경, 그 밖: 이름 */
  name: string
  /** 데이터셋 경로 단계(디코딩) */
  segments: string[]
}

const PREFIX = "urn:argus:"
const KINDS = new Set<string>(["dataset", "model", "api", "agent", "mcp", "mcp-deployment"])
/** 카탈로그 키 · 데이터 소스 식별자 형식 — backend app/core/urn.py KEY_RE 와 같다 */
export const IDENTIFIER_RE = /^[a-z0-9][a-z0-9_-]{1,35}$/
const KEY_RE = IDENTIFIER_RE
/** 식별자 형식이 틀렸을 때 안내 */
export const IDENTIFIER_HINT = "영문 소문자 · 숫자 · '-' · '_' 2~36자, 첫 글자는 영문 소문자나 숫자로 입력하세요."

function decode(s: string): string {
  try {
    return decodeURIComponent(s)
  } catch {
    return s
  }
}

export function parseUrn(urn: string | null | undefined): ParsedUrn | null {
  if (!urn || !urn.startsWith(PREFIX)) return null
  const rest = urn.slice(PREFIX.length)
  const i = rest.indexOf(":")
  if (i <= 0) return null
  const kind = rest.slice(0, i)
  const body = rest.slice(i + 1)
  if (!KINDS.has(kind) || !body) return null
  if (kind === "dataset" || kind === "mcp-deployment") {
    const j = body.indexOf(":")
    if (j <= 0) return null
    const scope = body.slice(0, j)
    const tail = body.slice(j + 1)
    if (!tail || tail.includes(":")) return null
    if (kind === "dataset") {
      if (!KEY_RE.test(scope)) return null
      const raw = tail.split(".")
      if (raw.some((s) => !s)) return null
      const segments = raw.map(decode)
      return { kind, scope, name: segments.join("."), segments }
    }
    return { kind: "mcp-deployment", scope: decode(scope), name: decode(tail), segments: [] }
  }
  if (body.includes(":")) return null
  return { kind: kind as UrnKind, scope: null, name: decode(body), segments: [] }
}

/** 데이터셋 URN 의 카탈로그 키(URN 범위). 데이터셋 URN 이 아니면 null. */
export function catalogKeyOf(urn: string | null | undefined): string | null {
  const p = parseUrn(urn)
  return p?.kind === "dataset" ? p.scope : null
}
