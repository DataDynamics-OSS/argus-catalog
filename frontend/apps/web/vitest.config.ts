import { fileURLToPath } from "node:url"
import { defineConfig } from "vitest/config"

// 순수 로직(메뉴 병합·권한 판단 등) 단위 테스트용. 컴포넌트를 띄우는 테스트(댓글 멘션 등)도 있어
// JSX 는 Next.js 와 같은 자동 런타임(react/jsx-runtime)으로 바꾼다 — React 를 import 하지 않은 .tsx 도 돌게.
export default defineConfig({
  esbuild: { jsx: "automatic" },
  resolve: {
    alias: {
      "@/": fileURLToPath(new URL("./", import.meta.url)),
    },
  },
  test: {
    include: ["**/*.test.ts"],
    exclude: ["node_modules/**", ".next/**"],
  },
})
