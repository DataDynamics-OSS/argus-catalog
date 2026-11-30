/**
 * 레거시 CSV 샘플을 저장된 구분자 설정으로 읽는다(포털 샘플 데이터 — TODO-UI-010).
 * 관리 콘솔 샘플 탭(`sample-data-tab.tsx`)과 같은 규칙: 인코딩 · 줄 구분 · 구분자(프리셋 · 이스케이프 · 직접 입력) · 인용 부호 · 머리글.
 */

import Papa from "papaparse"

export type DelimiterConfig = {
  encoding?: string | null
  line_delimiter?: string | null
  delimiter?: string | null
  delimiter_mode?: "escape" | "custom" | null
  delimiter_input?: string | null
  has_header?: boolean | null
  quote_char?: string | null
  custom_quote_char?: string | null
  is_custom_quote?: boolean | null
}

const NO_QUOTE = "__none__"

/** `\t` · `\x1f` · `\u0001` 같은 이스케이프 표기를 실제 문자로. */
export function unescapeDelimiter(input: string): string {
  return input.replace(/\\x([0-9A-Fa-f]{2})|\\u([0-9A-Fa-f]{4})|\\([nrt0\\])/g, (_, h2, h4, c) => {
    if (h2) return String.fromCharCode(parseInt(h2, 16))
    if (h4) return String.fromCharCode(parseInt(h4, 16))
    return ({ n: "\n", r: "\r", t: "\t", "0": "\0", "\\": "\\" } as Record<string, string>)[c] ?? c
  })
}

/** 설정이 없으면 UTF-8 · 쉼표 · 머리글 있음 · 인용 부호 없음(콘솔 기본값과 같다). */
export function parseSampleCsv(text: string, cfg: DelimiterConfig | null): { columns: string[]; rows: (string | null)[][] } {
  const base = cfg?.delimiter || ","
  const input = cfg?.delimiter_input ?? ""
  const delimiter = cfg?.delimiter_mode === "escape" ? unescapeDelimiter(input).charAt(0) || base
    : cfg?.delimiter_mode === "custom" ? input.charAt(0) || base : base
  const quote = cfg?.is_custom_quote ? cfg.custom_quote_char || false
    : !cfg?.quote_char || cfg.quote_char === NO_QUOTE ? false : cfg.quote_char
  const result = Papa.parse<string[]>(text.replace(/\r\n?/g, "\n"), {
    delimiter, newline: "\n", header: false, skipEmptyLines: true,
    // 인용 부호 없음 — 나오지 않는 NULL 문자로 꺼 둔다
    quoteChar: quote === false ? "\0" : quote,
    ...(cfg?.delimiter_mode === "escape" && input ? { escapeChar: unescapeDelimiter(input).charAt(0) || undefined } : {}),
  })
  const data = result.data
  const width = Math.max(0, ...data.map((r) => r.length))
  const header = cfg?.has_header ?? true
  const columns = header && data[0] ? Array.from({ length: width }, (_, i) => data[0]![i] ?? `컬럼 ${i + 1}`)
    : Array.from({ length: width }, (_, i) => `컬럼 ${i + 1}`)
  return { columns, rows: header ? data.slice(1) : data }
}

/** 응답 바이트를 저장된 인코딩으로 푼다 — 모르는 인코딩이면 UTF-8. */
export function decodeSample(buf: ArrayBuffer, encoding: string | null | undefined): string {
  try {
    return new TextDecoder(encoding || "UTF-8").decode(buf)
  } catch {
    return new TextDecoder("UTF-8").decode(buf)
  }
}
