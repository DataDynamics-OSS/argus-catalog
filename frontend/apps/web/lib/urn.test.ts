import { readFileSync } from "node:fs"
import { resolve } from "node:path"

import { describe, expect, it } from "vitest"

import { catalogKeyOf, parseUrn } from "./urn"

// 공용 테스트 벡터 — backend app/core/urn.py · metadata-sync 와 같은 파일(design/urn-vectors.json)
const VEC = JSON.parse(readFileSync(resolve(__dirname, "../../../../design/urn-vectors.json"), "utf-8")) as {
  datasets: { catalog_key: string; segments: string[]; urn: string; qualified_name: string }[]
  entities: { kind: string; name: string; urn: string }[]
  mcp_deployments: { server: string; environment: string; urn: string }[]
  invalid: string[]
}

describe("parseUrn", () => {
  it("데이터셋", () => {
    for (const v of VEC.datasets) {
      expect(parseUrn(v.urn)).toEqual({ kind: "dataset", scope: v.catalog_key, name: v.qualified_name, segments: v.segments })
      expect(catalogKeyOf(v.urn)).toBe(v.catalog_key)
    }
  })

  it("데이터셋이 아닌 것", () => {
    for (const v of VEC.entities) expect(parseUrn(v.urn)).toEqual({ kind: v.kind, scope: null, name: v.name, segments: [] })
    for (const v of VEC.mcp_deployments) {
      expect(parseUrn(v.urn)).toEqual({ kind: "mcp-deployment", scope: v.server, name: v.environment, segments: [] })
    }
  })

  it("형식이 틀리면 null", () => {
    for (const s of VEC.invalid) expect(parseUrn(s)).toBeNull()
    expect(parseUrn(null)).toBeNull()
    expect(catalogKeyOf("urn:argus:model:x")).toBeNull()
  })
})
