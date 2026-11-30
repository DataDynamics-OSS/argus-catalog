"use client"

import { catalogKeyOf } from "@/lib/urn"
import Link from "next/link"
import { useParams, useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"
import { Flag, LayoutDashboard, Star } from "lucide-react"

import { CodeViewer } from "@/components/code-viewer"
import { CommentSection } from "@/components/comments"
import { RichTextViewer } from "@/components/comments/rich-text-viewer"
import { InfoTip, Tip } from "@/components/tip"
import { fetchAccessPolicy, type AccessPolicy } from "@/features/access/api"
import { canRenew, HUB_MY_DATA, MY_STATUS_BADGE, myRequestHref, requestFormHref } from "@/features/access/labels"
import { AgentUsagePanel } from "@/features/ai-agents/components/ai-agents-skills-data"
import { useAuth } from "@/features/auth/auth-context"
import { fetchDataset, fetchDatasetRatings, fetchSampleExists, type DatasetRatingList } from "@/features/datasets/api"
import { generateAvroSchema, pathFromUrn } from "@/features/datasets/avro"
import { isDatasetOwner } from "@/features/datasets/permissions"
import { DatasetMetadataSummary } from "@/features/datasets/components/dataset-metadata-summary"
import { DatasetRatingsSection } from "@/features/datasets/components/dataset-ratings"
import { DatasetUseCases } from "@/features/hub/dataset-use-cases"
import { HubRelationsView, HubSampleView, HubTermsView, hubLinksHref } from "@/features/hub/dataset-data-views"
import { HubH2, HubNote, HubQualityView, HubSchemaHistory } from "@/features/hub/dataset-views"
import { FavoriteButton } from "@/features/hub/favorite-button"
import { DatasourceSpecificCard } from "@/features/datasets/components/datasource-specific-card"
import { ErdTab } from "@/features/datasets/components/erd-tab"
import { LineageTab } from "@/features/datasets/components/lineage-tab"
import type { DatasetDetail, SchemaField } from "@/features/datasets/data/schema"
import { descriptionToHtml } from "@/features/datasets/description"
import { datasetHref } from "@/features/datasets/links"
import { originLabel } from "@/features/datasets/origin"
import { datasetStatus } from "@/features/datasets/status"
import { datasourceTypeLabel } from "@/features/datasources/datasource-configs"
import { fetchHubFacets, recordDatasetView } from "@/features/hub/api"
import { BADGE_CLASS, hubGlossaryHref, hubListHref } from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HUB_CATEGORIES_PATH, HUB_DATASETS_PATH } from "@/features/hub/menu"
import { ancestry, categoryIndex, PATH_SEP, type CategoryNode } from "@/features/hub/taxonomy"
import { usePermissions } from "@/features/permissions/use-permissions"
import { fetchDatasetCategories, type DatasetCategoryRef } from "@/features/taxonomy/api"
import { fetchUsers } from "@/features/users/api"
import { errorMessage } from "@/lib/notify"

/** ER 다이어그램은 DDL 외래 키로 그리므로 관계형 DB 에서만(관리 콘솔과 같은 기준) */
const RDBMS_TYPES = ["mysql", "mariadb", "postgresql", "greenplum", "oracle", "mssql", "sqlserver", "starrocks", "tibero"]
const AVRO_OVERRIDE_KEY = "argus.avro_schema"

/** 탭 6개(TODO-UI-009) — 관리 콘솔의 13개 탭을 이용자가 보는 순서로 묶었다. */
type Tab = "overview" | "schema" | "quality" | "sample" | "links" | "reviews"

/** 예전 탭 주소(?tab=) → 묶인 탭. 알림 · 북마크로 들어온 옛 주소도 열린다. */
const TAB_ALIAS: Record<string, Tab> = {
  ddl: "schema", avro: "schema", terms: "schema", "ai-ready": "quality",
  lineage: "links", relationships: "links", erd: "links", history: "reviews",
}

/** 탭 이름에 붙는 설명(툴팁) */
const TAB_HELP: Record<Tab, string> = {
  overview: "데이터셋의 기본 정보 · 분류 · 소유자 · 수집 방식 · 민감도와 상세 설명",
  schema: "컬럼 이름 · 타입 · 키 · 설명, 표준 용어 매핑, 테이블 생성문(DDL) · Avro 스키마",
  quality: "품질 점검 결과 · 점수와 AI 학습 · 활용 준비도(AI-Ready) 점검표",
  sample: "실제 데이터 일부 — 이용 권한에 따라 가려질 수 있습니다",
  links: "이 데이터가 어디서 와서 어디로 가는지(리니지), 함께 쓰이는 데이터 · 테이블 관계",
  reviews: "이용자 별점 · 활용 사례 · 댓글 · 오류 신고와 스키마 변경 이력",
}

const HEAD_HELP = {
  platform: "데이터가 저장된 시스템(데이터 소스)의 종류",
  origin: "배포 환경 — 운영(PROD) · 스테이징(STAGING) · 개발(DEV)",
  status: "데이터셋 상태 — 활성 · 비활성 · 사용 중단 · 삭제됨",
}

export default function HubDatasetDetailPage() {
  return (
    <Suspense>
      <HubDatasetDetailInner />
    </Suspense>
  )
}

/**
 * 데이터셋 상세 — 관리 콘솔과 같은 정보를 읽기 전용으로(TODO-UI-003, 목업 02-dataset-*.png). 편집은 관리 콘솔.
 * 탭은 6개로 묶고, 품질 · AI-Ready · 변경 이력(TODO-UI-009)과 표준 용어 · 관계 · 샘플 데이터(TODO-UI-010)는 포털 문법으로 다시 그렸다. 나머지 콘솔 컴포넌트는 포털 테마(hub-theme.css)로 색만 맞춘다.
 */
function HubDatasetDetailInner() {
  const params = useParams<{ id: string }>()
  const id = Number(params?.id)
  const router = useRouter()
  const search = useSearchParams()
  const { isMenuAllowed, canUseFeature, loaded } = usePermissions()
  const allowed = isMenuAllowed("datasets")
  const { user } = useAuth()
  // 관리 콘솔 바로가기는 관리자 · 슈퍼유저에게만 — 일반 사용자는 포털 안에서 본다
  const consoleUser = !!(user?.is_admin || user?.is_superuser)
  const canSample = canUseFeature("datasets.sample-view")

  const [ds, setDs] = useState<DatasetDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [ratings, setRatings] = useState<DatasetRatingList | null>(null)
  const [ratingsKey, setRatingsKey] = useState(0)
  const [access, setAccess] = useState<AccessPolicy | null>(null)
  const [hasSample, setHasSample] = useState(false)
  const [categories, setCategories] = useState<DatasetCategoryRef[]>([])
  const [catIndex, setCatIndex] = useState<Map<number, CategoryNode>>(new Map())
  const [ownerInfo, setOwnerInfo] = useState<Record<string, { email?: string; organization?: string; department?: string }>>({})

  useEffect(() => {
    if (!loaded || !allowed || !Number.isInteger(id)) return
    let alive = true
    setDs(null)
    setError(null)
    fetchDataset(id)
      .then((d) => {
        if (!alive) return
        setDs(d)
        recordDatasetView(id) // 조회수 — 같은 사람의 30분 안 재조회는 서버가 거른다
      })
      .catch((e) => alive && setError(errorMessage(e) ?? "데이터셋을 불러오지 못했습니다."))
    // 내 이용 상태 — 실패해도(예: 이용 신청 기능이 없는 서버) 상세는 그대로 보인다
    fetchAccessPolicy(id).then((p) => alive && setAccess(p)).catch(() => alive && setAccess(null))
    fetchDatasetCategories(id).then((c) => alive && setCategories(c)).catch(() => alive && setCategories([]))
    // 분류 경로의 단계마다 링크를 걸려고 분류 전체를 읽는다(검색조건과 같은 값)
    fetchHubFacets().then((f) => alive && setCatIndex(categoryIndex(f.taxonomies))).catch(() => {})
    // 샘플 파일이 없으면 샘플 탭을 감춘다
    setHasSample(false)
    if (canSample) fetchSampleExists(id).then((v) => alive && setHasSample(v))
    return () => { alive = false }
  }, [loaded, allowed, id, canSample])

  useEffect(() => {
    if (!loaded || !allowed || !Number.isInteger(id)) return
    let alive = true
    fetchDatasetRatings(id, 1, 20).then((r) => alive && setRatings(r)).catch(() => alive && setRatings(null))
    return () => { alive = false }
  }, [loaded, allowed, id, ratingsKey])

  // 소유자 툴팁(소속 · 부서 · 이메일) — owner_name "이름 (username)" 의 username 으로 사용자 조회(관리 콘솔과 같은 방식)
  useEffect(() => {
    const names = Array.from(new Set((ds?.owners ?? [])
      .map((o) => o.owner_name.match(/\(([^()]+)\)\s*$/)?.[1]?.trim())
      .filter((u): u is string => Boolean(u))))
    if (names.length === 0) return
    let alive = true
    Promise.all(names.map((u) => fetchUsers({ search: u, pageSize: 0 })
      .then((r) => {
        const hit = r.items.find((it) => it.username === u)
        return hit ? [u, { email: hit.email, organization: hit.organization, department: hit.department }] as const : null
      })
      .catch(() => null)))
      .then((pairs) => {
        if (!alive) return
        const next: Record<string, { email?: string; organization?: string; department?: string }> = {}
        for (const p of pairs) if (p) next[p[0]] = p[1]
        setOwnerInfo(next)
      })
    return () => { alive = false }
  }, [ds?.owners])

  const trail = ["데이터 찾기", "데이터 목록", "데이터셋 상세"]

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={trail} title="데이터셋 상세">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">데이터셋 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }
  if (!Number.isInteger(id) || error) {
    return (
      <HubPageHead trail={trail} title="데이터셋 상세">
        <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-6 py-5 text-[15px] text-[#8f1d1d]">{error ?? "잘못된 주소입니다."}</p>
        <BackToList />
      </HubPageHead>
    )
  }
  if (!ds) {
    return (
      <HubPageHead trail={trail} title="데이터셋 상세">
        <p className="py-16 text-center text-sm text-[#464c53]">불러오는 중…</p>
      </HubPageHead>
    )
  }

  const status = datasetStatus(ds.status)
  const isRdbms = RDBMS_TYPES.includes(ds.datasource.type)
  const tabs: { key: Tab; label: string }[] = [
    { key: "overview", label: "기본 정보" },
    { key: "schema", label: `스키마 (${ds.schema_fields.length})` },
    { key: "quality", label: "품질 · AI-Ready" },
    ...(canSample && hasSample ? [{ key: "sample" as Tab, label: "샘플 데이터" }] : []),
    { key: "links", label: "연결" },
    { key: "reviews", label: `평가 · 이력${ratings ? ` (${ratings.count})` : ""}` },
  ]
  const raw = search.get("tab")
  const asked = (raw && (TAB_ALIAS[raw] ?? raw)) as Tab | null
  const tab: Tab = asked && tabs.some((t) => t.key === asked) ? asked : "overview"
  const selectTab = (t: Tab) => router.replace(`${HUB_DATASETS_PATH}/${ds.id}${t === "overview" ? "" : `?tab=${t}`}`, { scroll: false })
  const html = descriptionToHtml(ds.description)

  return (
    <HubPageHead trail={trail} title={ds.display_name || ds.name}>
      <div className="-mt-2 mb-4 flex flex-wrap items-center gap-1.5">
        <Tip label={HEAD_HELP.platform}><span className={`rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.data}`}>{datasourceTypeLabel(ds.datasource.type)}</span></Tip>
        <Tip label="데이터 소스 이름"><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{ds.datasource.name}</span></Tip>
        {ds.catalog_name && <Tip label="카탈로그(데이터베이스) 이름"><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{ds.catalog_name}</span></Tip>}
        <Tip label={HEAD_HELP.origin}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{originLabel(ds.origin)}</span></Tip>
        <Tip label={HEAD_HELP.status}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.api}`}>{status.label}</span></Tip>
        {ds.is_synced === "true" && <Tip label="원천에서 동기화(수집)된 데이터셋입니다"><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>동기화됨</span></Tip>}
        {ds.is_manual && <Tip label={`${ds.catalog_name ?? "카탈로그"} 에 직접 등록 — 메타데이터를 수집하지 않습니다`}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>수동 등록</span></Tip>}
        {ds.display_name && <Tip label="물리명(physical name) — 원천에서 쓰는 이름"><span className="ml-1 font-mono text-[13px] text-[#464c53]">{ds.name}</span></Tip>}
      </div>

      {ds.summary && (
        <div className="mb-5 flex gap-5 rounded-xl bg-[#ecf2fe] px-6 py-5">
          <span className="shrink-0 text-lg font-extrabold leading-tight text-[#063a74]">요약</span>
          <p className="text-[15px] leading-relaxed">{ds.summary}</p>
        </div>
      )}

      {access && <AccessBar access={access} datasetId={ds.id} canRequest={canUseFeature("access.request")} />}

      {/* 할 수 있는 일 */}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <FavoriteButton kind="dataset" targetKey={ds.id} />
        {consoleUser && (
          <Link href={datasetHref(ds.id)} className="flex items-center gap-1.5 rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">
            <LayoutDashboard className="size-4" aria-hidden /> 관리 콘솔에서 열기
          </Link>
        )}
        {ratings && ratings.average != null && (
          <Tip label={`이용자 평가 평균 ${ratings.average.toFixed(1)} — 눌러서 평가 보기`}>
            <button type="button" onClick={() => selectTab("reviews")} className="ml-auto flex cursor-pointer items-center gap-1 text-sm">
              <Star className="size-4 fill-[#eab308] text-[#eab308]" aria-hidden />
              <b>{ratings.average.toFixed(1)}</b>
              <span className="text-[#464c53]">({ratings.count}명 평가)</span>
            </button>
          </Tip>
        )}
      </div>
      <p className="mb-8 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-[#464c53]">
        데이터 오류 · 개선 의견이 있으신가요?
        <Link href={`/portal/requests?tab=issue&dataset=${ds.id}`} className="flex items-center gap-1 font-bold text-[#1e2124] hover:underline">
          <Flag className="size-3.5" aria-hidden /> 오류 신고 · 개선 요청 ›
        </Link>
      </p>

      <div role="tablist" aria-label="상세 정보" className="mb-6 flex flex-wrap border-b border-[#cdd1d5]">
        {tabs.map((t) => (
          <Tip key={t.key} label={TAB_HELP[t.key]}>
            <button
              type="button"
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => selectTab(t.key)}
              className={`min-h-12 cursor-pointer px-4 text-[15px] font-bold ${tab === t.key ? "text-[#063a74] shadow-[inset_0_-3px_0_#063a74]" : "text-[#464c53]"}`}
            >
              {t.label}
            </button>
          </Tip>
        ))}
      </div>

      {tab === "overview" && (
        <DatasetMetadataSummary
          dataset={ds}
          categories={categories}
          ownerInfo={ownerInfo}
          hrefs={{
            glossary: hubGlossaryHref,
            tag: null,
            category: (c) => hubListHref({ cat: [String(c.category_id)] }),
            renderCategory: (c) => <CategoryPath c={c} index={catIndex} />,
          }}
        >
          {html ? <div className="rounded-xl border border-[#e6e8ea] px-6 py-5"><RichTextViewer html={html} /></div> : <p className="text-sm text-[#464c53]">상세 설명이 없습니다.</p>}
        </DatasetMetadataSummary>
      )}
      {tab === "schema" && (
        <>
          <SchemaTab ds={ds} />
          <section className="mt-12">
            <HubH2>표준 용어</HubH2>
            <p className="mb-4 text-[15px] text-[#33363d]">컬럼이 전사 표준 용어 사전의 어떤 용어에 해당하는지 보여 줍니다. 같은 뜻의 데이터를 찾거나 합칠 때 기준이 됩니다.</p>
            <HubTermsView datasetId={ds.id} />
          </section>
          {(ds.ddl || ds.schema_fields.length > 0) && (
            <section className="mt-12">
              <HubH2>개발자용 정의</HubH2>
              <div className="flex flex-col gap-3">
                {ds.ddl && (
                  <Fold title="테이블 생성문 (DDL)" note="원천 DB 에서 가져온 CREATE 문">
                    <CodeViewer code={ds.ddl} language="sql" height={Math.min(ds.ddl.split("\n").length * 20 + 24, 600)} copyLabel="DDL" border className="py-2" />
                  </Fold>
                )}
                {ds.schema_fields.length > 0 && (
                  <Fold title="Avro 스키마" note="파이프라인 · 메시지 연동용">
                    <AvroView ds={ds} />
                  </Fold>
                )}
              </div>
            </section>
          )}
        </>
      )}
      {tab === "quality" && <HubQualityView datasetId={ds.id} manageable={consoleUser || isDatasetOwner(user, ds)} />}
      {tab === "sample" && (
        <>
          <HubNote>
            실제 데이터 일부입니다. 이용 권한과 민감도에 따라 일부 컬럼은 가려(마스킹) 보이고, 권한이 없으면 볼 수 없습니다. 전체 데이터는 이용 신청 뒤 원천 시스템에서 조회합니다.
          </HubNote>
          <HubSampleView datasetId={ds.id} />
        </>
      )}
      {tab === "links" && (
        <>
          <HubNote>
            이 데이터가 어디서 만들어져 어디로 흘러가는지(<b>리니지</b>)와 함께 쓰이는 데이터(<b>관계</b>)입니다. 원천이 바뀌거나 오류가 났을 때 영향을 받는 리포트 · 모델을 찾는 데 씁니다.
          </HubNote>
          <section className="mb-12">
            <HubH2>리니지</HubH2>
            <LineageTab datasetId={ds.id} datasetName={ds.name} readOnly hrefFor={hubLinksHref} />
            {/* 이 데이터셋에 접근하는 AI 에이전트 — AI Agent 메뉴가 막힌 사람에게는 패널이 스스로 숨는다 */}
            <div className="mt-8"><AgentUsagePanel target={{ dataset_id: ds.id }} /></div>
          </section>
          <section className="mb-12">
            <HubH2>관계</HubH2>
            <p className="mb-4 text-[15px] text-[#33363d]">수집한 쿼리에서 이 데이터와 함께 조인 · 조회된 데이터셋과 컬럼입니다.</p>
            <HubRelationsView datasetId={ds.id} />
          </section>
          {isRdbms && (
            <section>
              <HubH2>ER 다이어그램</HubH2>
              <p className="mb-4 text-[15px] text-[#33363d]">외래 키로 이어진 테이블입니다.</p>
              <ErdTab datasetId={ds.id} />
            </section>
          )}
        </>
      )}
      {tab === "reviews" && (
        <div className="flex flex-col gap-12">
          <DatasetRatingsSection datasetId={ds.id} onChanged={() => setRatingsKey((n) => n + 1)} />
          <DatasetUseCases datasetId={ds.id} />
          {/* 오류 신고 · 개선 요청 처리(TODO-096) — 소유자는 포털에서도 상태를 바꾼다. ?comment= 는 신고 목록 · 알림 링크(TODO-UI-007) */}
          <CommentSection entityType="dataset" entityId={String(ds.id)}
            canHandleReports={isDatasetOwner(user, ds) && canUseFeature("data-reports.handle")}
            focusCommentId={Number(search.get("comment")) || null} />
          <HubSchemaHistory datasetId={ds.id} />
        </div>
      )}

      <BackToList />
    </HubPageHead>
  )
}

/** 내 이용 상태와 할 일 — 이용 신청 · 연장 신청 · 신청 현황 · 받은 신청(TODO-083 1-d). */
function AccessBar({ access, datasetId, canRequest }: { access: AccessPolicy; datasetId: number; canRequest: boolean }) {
  const badge = MY_STATUS_BADGE[access.my_status]
  const grant = access.active_grant
  let text: React.ReactNode = "이 데이터셋을 쓰려면 이용 신청을 하세요."
  let action: React.ReactNode = canRequest
    ? <Link href={requestFormHref(datasetId)} className="rounded-md bg-[#063a74] px-5 py-2.5 text-sm font-bold text-white">이용 신청</Link>
    : null
  if (access.is_owner) {
    text = "내가 소유 · 관리하는 데이터셋입니다. 이 데이터셋에 온 이용 신청을 결재합니다."
    action = <Link href={HUB_MY_DATA} className="rounded-md border border-[#063a74] px-5 py-2.5 text-sm font-bold text-[#063a74]">받은 신청 보기</Link>
  } else if (access.open_request) {
    text = <>이용 신청 <b>{access.open_request.req_code}</b>이(가) 결재 중입니다.</>
    action = <Link href={myRequestHref(access.open_request.id)} className="rounded-md border border-[#063a74] px-5 py-2.5 text-sm font-bold text-[#063a74]">진행 상황 보기</Link>
  } else if (grant) {
    text = grant.status === "PENDING_FULFILLMENT"
      ? <>승인되었습니다. 담당자가 원천 시스템 권한을 준비하고 있습니다 ({grant.valid_from} ~ {grant.valid_until}).</>
      : <>이용 권한이 있습니다 ({grant.valid_from} ~ {grant.valid_until}).</>
    action = canRequest && canRenew(grant)
      ? <Link href={requestFormHref(datasetId, grant.id)} className="rounded-md bg-[#063a74] px-5 py-2.5 text-sm font-bold text-white">연장 신청</Link>
      : grant.request_id ? <Link href={myRequestHref(grant.request_id)} className="rounded-md border border-[#cdd1d5] px-5 py-2.5 text-sm font-bold">신청 보기</Link> : null
  }
  return (
    <div className="mb-5 flex flex-wrap items-center gap-3 rounded-xl border border-[#cdd1d5] px-6 py-4">
      <span className="text-[15px] font-bold">이용 권한</span>
      {badge && <span className={`rounded px-2 py-0.5 text-xs font-bold ${badge.className}`}>{badge.label}</span>}
      <span className="text-[15px] text-[#33363d]">{text}</span>
      <span className="ml-auto">{action}</span>
    </div>
  )
}

/** 분류 경로 — 체계 이름은 분류별 둘러보기로, 각 단계는 그 분류(하위 포함)의 데이터 목록으로. */
function CategoryPath({ c, index }: { c: DatasetCategoryRef; index: Map<number, CategoryNode> }) {
  const chain = ancestry(index, c.category_id)
  if (chain.length === 0) {
    return <Link href={hubListHref({ cat: [String(c.category_id)] })} className="font-medium text-[#063a74] hover:underline">{c.path}</Link>
  }
  return (
    <span className="flex flex-wrap items-center gap-x-1 font-medium">
      <Tip label="분류 체계 — 눌러서 이 체계의 분류 전체 보기">
        <Link href={`${HUB_CATEGORIES_PATH}#tax-${c.taxonomy_id}`} className="text-[#464c53] hover:underline">{c.taxonomy_name}</Link>
      </Tip>
      {chain.map((n) => (
        <span key={n.id} className="flex items-center gap-x-1">
          <span className="text-[#6d7882]">{PATH_SEP.trim()}</span>
          <Tip label={`${n.description ? `${n.description}\n` : ""}이 분류의 데이터 ${n.count.toLocaleString()}건 보기`}>
            <Link href={hubListHref({ cat: [String(n.id)] })} className="text-[#063a74] hover:underline">{n.name}</Link>
          </Tip>
        </span>
      ))}
    </span>
  )
}

/** 접어 두는 구획 — 개발자만 보는 정의(DDL · Avro). */
function Fold({ title, note, children }: { title: string; note: string; children: React.ReactNode }) {
  return (
    <details className="group rounded-xl border border-[#cdd1d5]">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-5 py-4 text-[15px] font-bold">
        <span className="text-[#063a74] transition-transform group-open:rotate-90" aria-hidden>›</span>
        {title}
        <span className="text-[13px] font-normal text-[#464c53]">— {note}</span>
      </summary>
      <div className="border-t border-[#e6e8ea] px-5 py-4">{children}</div>
    </details>
  )
}

function BackToList() {
  return (
    <div className="mt-10 flex justify-end">
      <Link href={HUB_DATASETS_PATH} className="rounded-md border border-[#cdd1d5] px-5 py-2.5 text-sm font-bold">목록으로 돌아가기</Link>
    </div>
  )
}

/** 스키마 머리글 설명 */
const COL_HELP: Record<string, string> = {
  "컬럼명": "원천에서 쓰는 컬럼 이름(물리명)",
  "논리명": "사람이 읽기 위한 컬럼 이름",
  "타입": "카탈로그가 맞춘 공통 타입(STRING · NUMBER · DATE …)",
  "원천 타입": "원천 DB 에 정의된 실제 타입",
  "PK": "기본 키 — 행 하나를 구분하는 컬럼",
  "고유": "값이 겹치지 않는(UNIQUE) 컬럼",
  "인덱스": "조회를 빠르게 하는 인덱스가 걸린 컬럼",
  "파티션": "데이터를 나눠 저장하는 기준 컬럼 — 조건에 넣으면 빨리 찾습니다",
  "분산": "분산 DB 에서 데이터를 노드에 나누는 기준 컬럼",
  "NULL": "빈 값(NULL)을 허용하는 컬럼",
  "설명": "컬럼의 뜻 · 쓰임",
  "단위": "값의 단위(원 · 건 · % 등)",
  "산정기준": "값을 계산 · 집계하는 방법",
}

function Th({ label, center }: { label: string; center?: boolean }) {
  return (
    <th scope="col" className={`whitespace-nowrap px-3 py-2.5 font-bold ${center ? "text-center" : ""}`}>
      {COL_HELP[label] ? <InfoTip tip={COL_HELP[label]}>{label}</InfoTip> : label}
    </th>
  )
}

function Mark({ on, tip }: { on: boolean; tip: string }) {
  if (!on) return <td className="px-3 py-2.5" />
  return <td className="px-3 py-2.5 text-center"><Tip label={tip}><span className="font-bold text-[#063a74]">✓</span></Tip></td>
}

function SchemaTab({ ds }: { ds: DatasetDetail }) {
  const fields: SchemaField[] = [...ds.schema_fields].sort((a, b) => a.ordinal - b.ordinal)
  const yes = (v: string | undefined | null) => v === "true"
  return (
    <div className="flex flex-col gap-8">
      {fields.length === 0 ? (
        <p className="py-10 text-center text-sm text-[#464c53]">수집된 컬럼이 없습니다.</p>
      ) : (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[1080px] border-t-2 border-[#1e2124] text-sm">
            <thead className="bg-[#f4f5f6] text-left">
              <tr>
                <th scope="col" className="px-3 py-2.5 font-bold">#</th>
                {["컬럼명", "논리명", "타입", "원천 타입"].map((h) => <Th key={h} label={h} />)}
                {["PK", "고유", "인덱스", "파티션", "분산", "NULL"].map((h) => <Th key={h} label={h} center />)}
                {["설명", "단위", "산정기준"].map((h) => <Th key={h} label={h} />)}
              </tr>
            </thead>
            <tbody>
              {fields.map((f, i) => (
                <tr key={f.id} className="border-b border-[#e6e8ea] align-top">
                  <td className="px-3 py-2.5 text-[#464c53]">{i + 1}</td>
                  <td className="px-3 py-2.5 font-mono text-[13px]">{f.field_path}</td>
                  <td className="px-3 py-2.5">{f.display_name}</td>
                  <td className="px-3 py-2.5"><span className={`rounded px-1.5 py-0.5 font-mono text-xs ${BADGE_CLASS.plain}`}>{f.field_type}</span></td>
                  <td className="px-3 py-2.5 font-mono text-[13px] uppercase">
                    {f.native_type ? (
                      <span title={f.native_type}>{f.native_type.length > 25 ? `${f.native_type.slice(0, 25)}…` : f.native_type}</span>
                    ) : "—"}
                  </td>
                  <Mark on={yes(f.is_primary_key)} tip="기본 키" />
                  <Mark on={yes(f.is_unique)} tip="고유 값" />
                  <Mark on={yes(f.is_indexed)} tip="인덱스 있음" />
                  <Mark on={yes(f.is_partition_key)} tip="파티션 키" />
                  <Mark on={yes(f.is_distribution_key)} tip="분산 키" />
                  <Mark on={f.nullable !== "false"} tip="NULL 허용" />
                  <td className="min-w-[200px] whitespace-pre-wrap break-words px-3 py-2.5 text-[#33363d]">{f.description || "—"}</td>
                  <td className="whitespace-nowrap px-3 py-2.5">{f.unit || "—"}</td>
                  <td className="min-w-[160px] whitespace-pre-wrap break-words px-3 py-2.5 text-[#33363d]">{f.calculation || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(ds.datasource_properties || (ds.properties && ds.properties.length > 0)) && (
        <DatasourceSpecificCard
          datasourceType={ds.datasource.type}
          properties={ds.datasource_properties || {}}
          datasetProperties={ds.properties}
          datasetName={ds.name}
        />
      )}
    </div>
  )
}

/** Avro 스키마 — 저장된 수정본이 있으면 그것, 없으면 컬럼 정의로 만든 것(관리 콘솔과 같은 규칙). */
function AvroView({ ds }: { ds: DatasetDetail }) {
  const override = (ds.properties ?? []).find((p) => p.property_key === AVRO_OVERRIDE_KEY)?.property_value ?? ""
  const namespace = catalogKeyOf(ds.urn) ?? ds.datasource.datasource_id
  const generated = generateAvroSchema(pathFromUrn(ds.urn) || ds.name, namespace, ds.schema_fields, ds.description)
  const code = override || generated
  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm text-[#464c53]">
        {override ? "데이터 관리자가 고친 Avro 스키마입니다." : "컬럼 정의로 자동으로 만든 Avro 스키마입니다."}
      </p>
      <CodeViewer code={code} language="json" height={Math.min(code.split("\n").length * 20 + 24, 600)} copyLabel="Avro" border className="py-2" />
    </div>
  )
}
