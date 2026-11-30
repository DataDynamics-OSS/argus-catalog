"use client"

/**
 * 활용 사례 등록 · 수정 화면(TODO-UI-004) — 제목 · 요약 · 유형 · 업무 분야 · 팀 · 서비스 주소 · 사용 데이터 · 본문.
 * 사용 데이터는 데이터 목록과 같은 통합 검색(GET /hub/search)으로 찾아 넣는다.
 *
 * 입력 부분(UseCaseFormBody)은 관리 콘솔 › 포털 운영(TODO-UI-024)도 함께 쓴다 — 저장 뒤 갈 곳과 취소 단추만 쓰는 쪽이 정한다.
 */

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react"
import { Plus, X } from "lucide-react"

import { SearchInput } from "@/components/search-input"
import { Tip } from "@/components/tip"
import { useAuth } from "@/features/auth/auth-context"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

import { fetchHubFacets, fetchHubSearch, type HubFacets, type HubSearchResponse } from "./api"
import { createUseCase, fetchUseCase, updateUseCase, type UseCaseAsset, type UseCaseDetail, type UseCaseInput, type UseCaseType } from "./board-api"
import { ASSET_KIND_LABEL, USE_CASE_TYPES } from "./board-format"
import { BoardEditor, ErrorBox, FormRow, LoadingBox, SECONDARY_BTN, useBoardAbilities, useBoardStyle } from "./board-ui"
import { HubPageHead } from "./hub-page-head"
import { HUB_USE_CASES_PATH } from "./menu"
import { categoryIndex, categoryLabel } from "./taxonomy"

type Form = {
  title: string
  summary: string
  case_type: UseCaseType
  category_id: number | null
  team: string
  link_url: string
  content: string
  assets: UseCaseAsset[]
}

const EMPTY: Form = { title: "", summary: "", case_type: "SERVICE", category_id: null, team: "", link_url: "", content: "", assets: [] }
const MAX_ASSETS = 30

function toForm(c: UseCaseDetail): Form {
  return {
    title: c.title, summary: c.summary ?? "", case_type: c.case_type, category_id: c.category?.id ?? null, team: c.team ?? "",
    link_url: c.link_url ?? "", content: c.content ?? "", assets: c.assets.map(({ kind, ref, label }) => ({ kind, ref, label })),
  }
}

/** 포털 활용 사례 등록 · 수정 화면 — 저장하면 그 사례 상세로 간다. */
export function UseCaseForm({ id }: { id?: number }) {
  const router = useRouter()
  const title = id ? "활용 사례 수정" : "활용 사례 등록"
  return (
    <HubPageHead trail={["정보공유", "활용 사례", title]} title={title}>
      <UseCaseFormBody
        id={id}
        onSaved={(saved) => router.push(`${HUB_USE_CASES_PATH}/${saved.id}`)}
        cancel={<Link href={id ? `${HUB_USE_CASES_PATH}/${id}` : HUB_USE_CASES_PATH} className={SECONDARY_BTN}>취소</Link>}
      />
    </HubPageHead>
  )
}

/** 활용 사례 입력 · 저장 — 저장하면 onSaved, 취소 단추는 cancel(링크 또는 단추). */
export function UseCaseFormBody({ id, onSaved, cancel }: { id?: number; onSaved: (saved: UseCaseDetail) => void; cancel: ReactNode }) {
  const { user } = useAuth()
  const ab = useBoardAbilities()
  const S = useBoardStyle()
  const [loaded, setLoaded] = useState<UseCaseDetail | null>(null)
  const [form, setForm] = useState<Form | null>(id ? null : EMPTY)
  const [facets, setFacets] = useState<HubFacets | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [problems, setProblems] = useState<Record<string, string>>({})

  useEffect(() => {
    if (!id) return
    fetchUseCase(id).then((c) => { setLoaded(c); setForm(toForm(c)) }).catch((e) => setError(errorMessage(e) ?? "활용 사례를 불러오지 못했습니다."))
  }, [id])
  useEffect(() => { fetchHubFacets().then(setFacets).catch(() => setFacets(null)) }, [])
  useEffect(() => {
    if (id || !user?.department) return
    setForm((f) => (f && !f.team ? { ...f, team: user.department ?? "" } : f))
  }, [id, user?.department])

  // 업무 분야 선택지 — 분류 체계마다 묶고, 경로로 보인다
  const categoryGroups = useMemo(() => {
    if (!facets) return []
    const index = categoryIndex(facets.taxonomies)
    return facets.taxonomies.filter((t) => t.categories.length).map((t) => ({
      id: t.id, name: t.name,
      options: t.categories.map((c) => ({ id: c.id, label: categoryLabel(index, c.id, false) ?? c.name })).sort((a, b) => a.label.localeCompare(b.label, "ko")),
    }))
  }, [facets])

  if (error) return <ErrorBox message={error} />
  if (!form) return <LoadingBox />

  const set = <K extends keyof Form>(k: K, v: Form[K]) => {
    setForm({ ...form, [k]: v })
    setProblems((p) => ({ ...p, [k]: "" }))
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const bad: Record<string, string> = {}
    if (!form.title.trim()) bad.title = "제목을 입력해 주세요."
    if (form.link_url.trim() && !/^https?:\/\//i.test(form.link_url.trim())) bad.link_url = "http:// 또는 https:// 로 시작하는 주소를 넣어 주세요."
    setProblems(bad)
    if (Object.values(bad).some(Boolean)) return
    const body: UseCaseInput = {
      title: form.title.trim(), summary: form.summary.trim() || null, case_type: form.case_type, category_id: form.category_id,
      team: form.team.trim() || null, link_url: form.link_url.trim() || null,
      content: form.content && form.content !== "<p></p>" ? form.content : null, assets: form.assets,
    }
    setSaving(true)
    try {
      const saved = id ? await updateUseCase(id, body) : await createUseCase(body)
      notifySuccess(id ? "활용 사례를 고쳤습니다." : "활용 사례를 등록했습니다.")
      onSaved(saved)
    } catch (err) {
      notifyError(err, id ? "활용 사례를 고치지 못했습니다." : "활용 사례를 등록하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className={S.form}>
        {!ab.usecases_write && (
          <p className={`mt-4 ${S.warn}`}>활용 사례 등록 권한이 없습니다. 저장하면 거절됩니다 — 관리자에게 문의해 주세요.</p>
        )}
        <FormRow label="제목" required htmlFor="uc-title">
          <input id="uc-title" value={form.title} maxLength={300} onChange={(e) => set("title", e.target.value)} aria-invalid={!!problems.title || undefined} placeholder="예: 주간 매출 리포트 자동화" className={S.input} />
          {problems.title && <p className={`mt-1 text-sm ${S.error}`}>{problems.title}</p>}
        </FormRow>
        <FormRow label="요약" htmlFor="uc-summary" help="목록 카드에 두 줄까지 보입니다(500자).">
          <textarea id="uc-summary" value={form.summary} maxLength={500} rows={2} onChange={(e) => set("summary", e.target.value)} className={`${S.input} h-auto py-2`} />
        </FormRow>
        <FormRow label="유형" required>
          <div role="radiogroup" aria-label="유형" className="flex flex-wrap gap-x-5 gap-y-2 pt-2">
            {USE_CASE_TYPES.map((t) => (
              <label key={t.key} title={t.help} className={`flex cursor-pointer items-center gap-1.5 ${S.choice}`}>
                <input type="radio" name="case_type" checked={form.case_type === t.key} onChange={() => set("case_type", t.key)} className={S.check} />
                {t.label}
              </label>
            ))}
          </div>
        </FormRow>
        <FormRow label="업무 분야" htmlFor="uc-category" help="분류 체계의 분류에서 고릅니다. 목록의 '업무 분야' 필터는 첫 분류 체계의 상위 분류로 묶어 셉니다.">
          <select id="uc-category" value={form.category_id ?? ""} onChange={(e) => set("category_id", e.target.value ? Number(e.target.value) : null)} className={`${S.input} max-w-[480px]`}>
            <option value="">선택 안 함</option>
            {categoryGroups.map((g) => (
              <optgroup key={g.id} label={g.name}>
                {g.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
              </optgroup>
            ))}
          </select>
        </FormRow>
        <FormRow label="만든 팀" htmlFor="uc-team" help="카드 머리에 크게 보입니다.">
          <input id="uc-team" value={form.team} maxLength={200} onChange={(e) => set("team", e.target.value)} className={`${S.input} max-w-[360px]`} />
        </FormRow>
        <FormRow label="서비스 주소" htmlFor="uc-link" help="사내 서비스 · 대시보드 주소가 있으면 상세 화면에 '서비스 바로가기' 단추가 생깁니다.">
          <input id="uc-link" value={form.link_url} maxLength={1000} onChange={(e) => set("link_url", e.target.value)} aria-invalid={!!problems.link_url || undefined} placeholder="https://" className={S.input} />
          {problems.link_url && <p className={`mt-1 text-sm ${S.error}`}>{problems.link_url}</p>}
        </FormRow>
        <FormRow label="사용 데이터" help={`데이터셋 · API · 모델 · 에이전트 · MCP 를 ${MAX_ASSETS}개까지 넣을 수 있습니다. 데이터셋 상세의 '활용 사례'에 이 사례가 보입니다.`}>
          <AssetPicker value={form.assets} onChange={(v) => set("assets", v)} />
        </FormRow>
        <FormRow label="내용" help="배경 · 쓴 방법 · 효과를 적어 주세요. 표 · 이미지 붙여넣기 · 링크를 쓸 수 있습니다.">
          <BoardEditor initial={loaded?.content} onChange={(html) => set("content", html)} placeholder="사례 내용을 입력하세요" />
        </FormRow>
        <div className={S.actions}>
          {cancel}
          <button type="submit" disabled={saving} className={S.primaryBtn}>{id ? "저장" : "등록"}</button>
        </div>
    </form>
  )
}

type Candidate = UseCaseAsset & { sub: string }

function candidates(r: HubSearchResponse): Candidate[] {
  const out: Candidate[] = r.datasets.items.map((d) => ({
    kind: "dataset", ref: String(d.id), label: d.display_name || d.name, sub: `${d.datasource_name} · ${d.name}`,
  }))
  for (const sec of [r.apis, r.models, r.agents]) {
    for (const a of sec.items) out.push({ kind: a.kind, ref: a.name, label: a.display_name || a.name, sub: a.description ?? "" })
  }
  return out
}

/** 통합 검색으로 사용 데이터 고르기 — 고른 것은 칩으로, 순서대로 저장. */
function AssetPicker({ value, onChange }: { value: UseCaseAsset[]; onChange: (v: UseCaseAsset[]) => void }) {
  const [q, setQ] = useState("")
  const [found, setFound] = useState<Candidate[] | null>(null)
  const [busy, setBusy] = useState(false)
  const S = useBoardStyle()
  const has = (a: UseCaseAsset) => value.some((v) => v.kind === a.kind && v.ref === a.ref)

  const search = async () => {
    if (!q.trim()) return
    setBusy(true)
    try {
      setFound(candidates(await fetchHubSearch({ q, tab: "all", sort: "relevance", page: 1, pageSize: 8 })))
    } catch (e) {
      notifyError(e, "검색하지 못했습니다.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      {value.length > 0 && (
        <ul className="mb-3 flex flex-wrap gap-2">
          {value.map((a) => (
            <li key={`${a.kind}-${a.ref}`} className={`flex items-center gap-1.5 rounded-full border ${S.chip} py-1 pl-3 pr-1.5 text-sm`}>
              <span className={S.muted}>{ASSET_KIND_LABEL[a.kind]}</span> <b>{a.label || a.ref}</b>
              <Tip label="빼기">
                <button type="button" aria-label={`${a.label || a.ref} 빼기`} onClick={() => onChange(value.filter((v) => !(v.kind === a.kind && v.ref === a.ref)))} className={`cursor-pointer rounded-full p-0.5 ${S.chipHover}`}>
                  <X className="size-3.5" aria-hidden />
                </button>
              </Tip>
            </li>
          ))}
        </ul>
      )}
      <div className="flex gap-2">
        <SearchInput
          value={q}
          onValueChange={setQ}
          onSearch={() => void search()}
          placeholder="데이터 이름 · 설명 검색…"
          aria-label="사용 데이터 찾기"
          className="min-w-0 flex-1 sm:max-w-[440px]"
          inputClassName={S.searchInput}
        />
        <button type="button" disabled={busy || !q.trim()} onClick={() => void search()} className={S.secondaryBtn}>찾기</button>
      </div>
      {found && (
        found.length === 0 ? <p className={`mt-2 text-sm ${S.muted}`}>찾은 데이터가 없습니다.</p> : (
          <ul className={`mt-2 max-h-[320px] overflow-auto rounded-md border ${S.line}`}>
            {found.map((a) => (
              <li key={`${a.kind}-${a.ref}`} className={`flex items-center justify-between gap-3 border-b ${S.line} px-3 py-2 last:border-b-0`}>
                <span className="min-w-0">
                  <span className={`mr-2 ${S.hint}`}>{ASSET_KIND_LABEL[a.kind]}</span>
                  <b className={S.strong}>{a.label}</b>
                  {a.sub && <span className={`block truncate ${S.hint}`}>{a.sub}</span>}
                </span>
                <button
                  type="button"
                  disabled={has(a) || value.length >= MAX_ASSETS}
                  onClick={() => onChange([...value, { kind: a.kind, ref: a.ref, label: a.label }])}
                  className={S.pickBtn}
                >
                  {has(a) ? "넣음" : <><Plus className="size-3.5" aria-hidden /> 넣기</>}
                </button>
              </li>
            ))}
          </ul>
        )
      )}
    </div>
  )
}
