"use client"

import Link from "next/link"
import { useParams, useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"
import { LayoutDashboard } from "lucide-react"

import { RichTextViewer } from "@/components/comments/rich-text-viewer"
import { Tip } from "@/components/tip"
import { AgentUsagePanel } from "@/features/ai-agents/components/ai-agents-skills-data"
import { useAuth } from "@/features/auth/auth-context"
import { descriptionToHtml } from "@/features/datasets/description"
import { BADGE_CLASS, ymd } from "@/features/hub/format"
import { InfoTable, SectionTitle } from "@/features/hub/hub-detail"
import { HubNote } from "@/features/hub/dataset-views"
import { FavoriteButton } from "@/features/hub/favorite-button"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HUB_AI_PATH, HUB_MODELS_PATH } from "@/features/hub/menu"
import { HubModelVersions } from "@/features/hub/model-views"
import {
  fetchModelDetail,
  fetchModelLineage,
  fetchModelMetrics,
  fetchModelVersions,
  type ModelDetail,
  type ModelLineage,
  type ModelVersionItem,
  type VersionMetrics,
} from "@/features/models/api"
import { ActivityTab } from "@/features/models/components/detail/activity"
import { LineageTab } from "@/features/models/components/detail/lineage"
import { OverviewTab } from "@/features/models/components/detail/overview"
import { STAGE_LABEL, frameworkLabel } from "@/features/models/components/detail/shared"
import { UsageTab } from "@/features/models/components/detail/usage"
import { fetchOciLinkedToMlflow, type LinkedOciModel } from "@/features/oci-hub/api"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"

const TRAIL = ["AI 모델·에이전트", "AI 모델", "모델 상세"]

/** 탭 5개(TODO-UI-013) — 버전과 성능을 한 탭으로 합쳤다. */
type Tab = "overview" | "versions" | "lineage" | "usage" | "activity"
const TAB_ALIAS: Record<string, Tab> = { performance: "versions" }
const TABS: { key: Tab; label: string; help: string }[] = [
  { key: "overview", label: "개요", help: "모델 카드(용도 · 성능 · 한계 · 학습 데이터) · 대표 버전 · 실행 환경 요약" },
  { key: "versions", label: "버전 · 성능", help: "등록된 버전마다 단계(운영 · 스테이징 · 보관) · 크기, 버전별 평가 지표(정확도 · 손실 등) 비교" },
  { key: "lineage", label: "리니지", help: "학습 · 평가에 쓴 데이터셋, 이 모델로 만든 OCI 모델, 이 모델을 쓰는 AI 에이전트" },
  { key: "usage", label: "사용 방법", help: "모델을 내려받아 불러오는 코드 예시(Python · REST)" },
  { key: "activity", label: "활동", help: "내려받기 추이와 댓글" },
]

const FIELD_HELP: Record<string, string> = {
  "이름": "MLflow 에 등록된 모델 이름 — 코드에서 모델을 불러올 때 씁니다",
  "URN": "모델의 고유 식별자(Uniform Resource Name)",
  "담당자": "모델을 책임지는 사람(사용자 이름)",
  "등록한 사람": "모델을 처음 등록한 사용자",
  "프레임워크": "모델을 만든 라이브러리(scikit-learn · PyTorch 등) — 모델 파일에서 자동으로 읽습니다",
  "운영 버전": "운영(PRODUCTION) 단계로 지정된 최신 버전 — 서비스에 쓰는 버전",
  "스테이징 버전": "검증(STAGING) 단계 버전 — 운영 전에 시험하는 버전",
  "최신 버전": "가장 최근에 등록된 버전 번호",
  "저장 위치": "모델 파일이 저장된 곳",
  "내려받기": "모델 파일을 내려받은 누적 횟수",
  "등록일": "모델을 처음 등록한 날",
  "수정일": "모델 정보가 마지막으로 바뀐 날",
}

export default function HubModelDetailPage() {
  return (
    <Suspense>
      <HubModelDetailInner />
    </Suspense>
  )
}

/**
 * MLflow 등록 모델 상세 — 관리 콘솔과 같은 정보를 읽기 전용으로(TODO-UI-003). 단계 변경 · 모델 카드 편집은 관리 콘솔.
 * 데이터셋 · API 상세와 같은 포털 문법(TODO-UI-013): 할 일 줄, 탭마다 안내 상자, 버전 · 성능은 포털 표.
 */
function HubModelDetailInner() {
  const params = useParams<{ name: string }>()
  const name = decodeURIComponent(params?.name ?? "")
  const router = useRouter()
  const search = useSearchParams()
  const { isMenuAllowed, canUseFeature, loaded } = usePermissions()
  const allowed = isMenuAllowed("models")
  const { user } = useAuth()

  const [detail, setDetail] = useState<ModelDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [versions, setVersions] = useState<ModelVersionItem[]>([])
  const [metrics, setMetrics] = useState<VersionMetrics[]>([])
  const [lineage, setLineage] = useState<ModelLineage[]>([])
  const [linked, setLinked] = useState<LinkedOciModel[] | null>(null)

  useEffect(() => {
    if (!loaded || !allowed || !name) return
    let alive = true
    setDetail(null)
    setError(null)
    fetchModelDetail(name)
      .then((d) => alive && setDetail(d))
      .catch((e) => alive && setError(errorMessage(e) ?? "모델 정보를 불러오지 못했습니다."))
    // 부가 정보는 실패해도 화면을 막지 않는다
    fetchModelVersions(name, 1, 100).then((r) => alive && setVersions(r.items)).catch(() => {})
    fetchModelMetrics(name).then((m) => alive && setMetrics(m)).catch(() => {})
    fetchModelLineage(name).then((l) => alive && setLineage(l)).catch(() => {})
    fetchOciLinkedToMlflow(name).then((o) => alive && setLinked(o)).catch(() => alive && setLinked([]))
    return () => { alive = false }
  }, [loaded, allowed, name])

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={TRAIL} title="모델 상세">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">AI 모델 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }
  if (error) {
    return (
      <HubPageHead trail={TRAIL} title="모델 상세">
        <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-6 py-5 text-[15px] text-[#8f1d1d]">{error}</p>
        <BackToList />
      </HubPageHead>
    )
  }
  if (!detail) {
    return (
      <HubPageHead trail={TRAIL} title="모델 상세">
        <p className="py-16 text-center text-sm text-[#464c53]">불러오는 중…</p>
      </HubPageHead>
    )
  }

  const raw = search.get("tab")
  const asked = (raw && (TAB_ALIAS[raw] ?? raw)) as Tab | null
  const tab: Tab = asked && TABS.some((t) => t.key === asked) ? asked : "overview"
  const selectTab = (t: string) => router.replace(`${HUB_MODELS_PATH}/${encodeURIComponent(detail.name)}${t === "overview" ? "" : `?tab=${t}`}`, { scroll: false })
  const desc = [...versions].sort((a, b) => b.version - a.version)
  const prod = desc.find((v) => v.stage === "PRODUCTION") ?? null
  const staging = desc.find((v) => v.stage === "STAGING") ?? null
  const fw = frameworkLabel(detail.catalog)
  const html = descriptionToHtml(detail.description)
  const canEditConsole = !!user && (user.is_admin || [detail.owner, detail.created_by].includes(user.username)) && canUseFeature("models.edit")
  const count = (t: Tab) => (t === "versions" ? ` (${versions.length})` : t === "lineage" ? ` (${lineage.length + (linked?.length ?? 0)})` : "")

  return (
    <HubPageHead trail={TRAIL} title={detail.name}>
      <div className="-mt-2 mb-4 flex flex-wrap items-center gap-1.5">
        <Tip label="MLflow 에 등록된 학습 모델"><span className={`rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.model}`}>MLflow 모델</span></Tip>
        {prod
          ? <Tip label={FIELD_HELP["운영 버전"]}><span className="rounded bg-[#e8f5e9] px-2 py-0.5 text-xs text-[#1b5e20]">{STAGE_LABEL.PRODUCTION} v{prod.version}</span></Tip>
          : versions.length > 0 && <Tip label="운영(PRODUCTION) 단계로 지정된 버전이 없습니다"><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>운영 버전 없음</span></Tip>}
        {staging && <Tip label={FIELD_HELP["스테이징 버전"]}><span className="rounded bg-[#fff8e6] px-2 py-0.5 text-xs text-[#6b4500]">{STAGE_LABEL.STAGING} v{staging.version}</span></Tip>}
        {fw && <Tip label={FIELD_HELP["프레임워크"]}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{fw}</span></Tip>}
      </div>

      {html && (
        <div className="mb-5 flex flex-col gap-3 rounded-xl bg-[#ecf2fe] px-6 py-5 md:flex-row md:gap-5">
          <span className="shrink-0 text-lg font-extrabold leading-tight text-[#063a74]">소개</span>
          <div className="min-w-0 text-[15px] leading-relaxed"><RichTextViewer html={html} /></div>
        </div>
      )}

      {/* 할 수 있는 일 — 데이터셋 · API 상세와 같은 줄(TODO-UI-013) */}
      <div className="mb-8 flex flex-wrap items-center gap-2">
        <FavoriteButton kind="model" targetKey={detail.name} />
        {canEditConsole && (
          <Link href={`/console/models/${encodeURIComponent(detail.name)}`} className="flex items-center gap-1.5 rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">
            <LayoutDashboard className="size-4" aria-hidden /> 관리 콘솔에서 열기
          </Link>
        )}
        <span className="ml-auto text-sm text-[#464c53]">
          버전 <b className="text-[#1e2124]">{versions.length}</b>개 · 내려받기 <b className="text-[#1e2124]">{detail.download_count.toLocaleString()}</b>회
        </span>
      </div>

      <SectionTitle>모델 정보</SectionTitle>
      <InfoTable rows={[
        ["이름", <span key="n" className="font-mono text-[13px]">{detail.name}</span>, FIELD_HELP["이름"]],
        ["URN", <span key="u" className="font-mono text-[13px]">{detail.urn}</span>, FIELD_HELP["URN"]],
        ["담당자", detail.owner, FIELD_HELP["담당자"]],
        ["등록한 사람", detail.created_by && detail.created_by !== detail.owner ? detail.created_by : null, FIELD_HELP["등록한 사람"]],
        ["프레임워크", fw, FIELD_HELP["프레임워크"]],
        ["최신 버전", detail.max_version_number ? `v${detail.max_version_number}` : null, FIELD_HELP["최신 버전"]],
        ["저장 위치", detail.storage_location ? <span key="s" className="font-mono text-xs">{detail.storage_location}</span> : detail.storage_type, FIELD_HELP["저장 위치"]],
        ["내려받기", `${detail.download_count.toLocaleString()}회`, FIELD_HELP["내려받기"]],
        ["등록일", ymd(detail.created_at), FIELD_HELP["등록일"]],
        ["수정일", ymd(detail.updated_at), FIELD_HELP["수정일"]],
      ]} />

      <div role="tablist" aria-label="모델 상세" className="mb-6 mt-10 flex flex-wrap border-b border-[#cdd1d5]">
        {TABS.map((t) => (
          <Tip key={t.key} label={t.help}>
            <button
              type="button"
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => selectTab(t.key)}
              className={`min-h-12 cursor-pointer px-4 text-[15px] font-bold ${tab === t.key ? "text-[#063a74] shadow-[inset_0_-3px_0_#063a74]" : "text-[#464c53]"}`}
            >
              {t.label}{count(t.key)}
            </button>
          </Tip>
        ))}
      </div>

      {tab === "overview" && (
        <OverviewTab detail={detail} versions={versions} metrics={metrics} lineage={lineage} linked={linked} canEdit={false} onGoTab={selectTab} />
      )}
      {tab === "versions" && (
        <>
          <HubNote>모델은 다시 학습할 때마다 새 버전으로 등록됩니다. 서비스에는 <b>운영</b> 단계 버전을 쓰고, 버전마다 기록된 평가 지표로 어느 버전이 나은지 비교합니다.</HubNote>
          <HubModelVersions versions={versions} metrics={metrics} />
        </>
      )}
      {tab === "lineage" && (
        <>
          <HubNote>이 모델을 학습 · 평가하는 데 쓴 <b>데이터셋</b>, 이 모델을 변환해 배포한 <b>OCI 모델</b>, 이 모델을 쓰는 <b>AI 에이전트</b>입니다. 학습 데이터가 바뀌면 영향을 받는 모델을 찾는 데 씁니다.</HubNote>
          <LineageTab
            modelName={detail.name} lineage={lineage} linked={linked ?? []}
            versions={versions.map((v) => v.version).sort((a, b) => b - a)}
            canEdit={false} onChanged={() => {}}
          />
          {/* 이 모델을 기반 모델 · 리니지로 쓰는 AI 에이전트 — AI Agent 메뉴가 막힌 사람에게는 패널이 스스로 숨는다 */}
          <div className="mt-8"><AgentUsagePanel target={{ model_id: detail.id }} /></div>
        </>
      )}
      {tab === "usage" && (
        <>
          <HubNote>MLflow 클라이언트로 이 모델을 불러와 예측하는 순서입니다. 토큰은 카탈로그 로그인 계정이나 관리자에게 받은 API 키로 발급합니다.</HubNote>
          <UsageTab detail={detail} versions={versions} />
        </>
      )}
      {tab === "activity" && (
        <>
          <HubNote>이 모델을 내려받은 기록과 이용자 의견입니다. 쓰면서 겪은 문제나 개선 의견을 댓글로 남겨 주세요.</HubNote>
          <ActivityTab modelName={detail.name} canEdit={false} />
        </>
      )}

      <BackToList />
    </HubPageHead>
  )
}

function BackToList() {
  return (
    <div className="mt-10 flex justify-center">
      <Link href={`${HUB_AI_PATH}?tab=mlflow`} className="rounded-md border border-[#cdd1d5] px-6 py-3 text-[15px] font-bold">목록으로</Link>
    </div>
  )
}
