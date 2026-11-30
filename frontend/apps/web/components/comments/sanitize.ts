import DOMPurify from "dompurify"

/**
 * 저장된 리치 텍스트 HTML(댓글 · 설명 · 변경 관리 본문 · 원격 카탈로그 설명)을 화면에 주입하기 전에 정화한다.
 *
 * DOMPurify 기본 규칙으로 ``<script>``·``on*`` 핸들러·``javascript:`` URL·``<iframe>`` 을 걷어낸다.
 * ``<style>`` · ``<form>`` 은 DOMPurify 기본 허용이지만 편집기는 만들지 않는다 — 다른 카탈로그가 보낸
 * 설명(페더레이션 원격 상세)이 화면 전체 스타일을 바꾸거나 입력 양식을 끼워 넣지 못하게 막는다.
 * 입력 요소도 막는다 — form 만 걷어 내면 ``<input placeholder="비밀번호">`` · ``<button>`` 이 남아 가짜 입력 화면을
 * 그릴 수 있다(DEF-CMT-001). 편집기 체크리스트의 ``input[type=checkbox]`` 만 남긴다.
 * TipTap 출력(style 속성·data-*·data: 이미지·체크박스·멘션)은 유지한다. 외부 이미지 · 링크 처리는 ``handleExternal``.
 * DOM 이 있어야 동작한다(브라우저 · jsdom).
 */
const FORBID_TAGS = ["style", "form", "button", "textarea", "select", "option", "optgroup", "datalist", "fieldset"]

/** 다른 출처(origin)의 http(s) 주소면 그 URL, 아니면(상대 경로 · 같은 출처 · data: · mailto: 등) null. */
function externalUrl(raw: string | null, origin: string): URL | null {
  if (!raw) return null
  try {
    const url = new URL(raw, origin)
    if (url.protocol !== "http:" && url.protocol !== "https:") return null
    return url.origin === origin ? null : url
  } catch {
    return null
  }
}

/**
 * 외부 자원 처리(TODO-169).
 * - 다른 출처의 이미지는 불러오지 않는다 — 원격 카탈로그 설명 등의 ``<img src="http://외부">`` 가 열람자의 IP 를 그 서버에
 *   남기지 않게. 그 자리에 "외부 이미지 (호스트)" 링크를 두어 필요하면 직접 열게 한다. data: · 같은 출처 이미지는 그대로.
 * - 다른 출처 링크는 새 탭(``target=_blank``, ``rel="noopener noreferrer"``)으로 연다. 같은 출처 · 상대 경로 링크는 같은 탭.
 */
function handleExternal(root: ParentNode, origin: string): void {
  root.querySelectorAll("img").forEach((img) => {
    const url = externalUrl(img.getAttribute("src"), origin)
    if (!url) return
    const link = document.createElement("a")
    link.setAttribute("href", url.href)
    link.setAttribute("title", url.href)
    link.setAttribute("data-external-image", "")
    link.textContent = `외부 이미지 (${url.host})`
    img.replaceWith(link)
  })
  root.querySelectorAll("a[href]").forEach((a) => {
    const external = externalUrl(a.getAttribute("href"), origin) !== null
    if (external) a.setAttribute("target", "_blank")
    if (external || a.getAttribute("target") === "_blank") {
      // 있던 rel 값(nofollow 등)은 두고 noopener · noreferrer 를 더한다
      const rel = new Set((a.getAttribute("rel") ?? "").split(/\s+/).filter(Boolean))
      rel.add("noopener")
      rel.add("noreferrer")
      a.setAttribute("rel", [...rel].join(" "))
    }
  })
}

export function sanitizeRichHtml(html: string | null | undefined, origin: string = window.location.origin): string {
  const fragment = DOMPurify.sanitize(html ?? "", { FORBID_TAGS, RETURN_DOM_FRAGMENT: true })
  fragment.querySelectorAll("input").forEach((el) => {
    if ((el.getAttribute("type") ?? "").toLowerCase() !== "checkbox") el.remove()
  })
  handleExternal(fragment, origin)
  const box = document.createElement("div")
  box.appendChild(fragment)
  return box.innerHTML
}
