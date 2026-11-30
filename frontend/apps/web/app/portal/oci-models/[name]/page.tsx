"use client"

import Link from "next/link"
import { useParams, useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"
import { ExternalLink, LayoutDashboard } from "lucide-react"

import { CommentSection } from "@/components/comments"
import { RichTextViewer } from "@/components/comments/rich-text-viewer"
import { Tip } from "@/components/tip"
import { useAuth } from "@/features/auth/auth-context"
import { descriptionToHtml } from "@/features/datasets/description"
import { BADGE_CLASS, hubModelHref, ymd } from "@/features/hub/format"
import { InfoTable, SectionTitle } from "@/features/hub/hub-detail"
import { HubNote, Metric, Pill, type Tone } from "@/features/hub/dataset-views"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HubOciVersions } from "@/features/hub/model-views"
import { HUB_AI_PATH, HUB_OCI_MODELS_PATH } from "@/features/hub/menu"
import {
  fetchOciModel,
  fetchVersions,
  OCI_STATUS_LABELS,
  type OciModelDetail,
  type OciModelVersion,
} from "@/features/oci-hub/api"
import { OciFilesTab } from "@/features/oci-hub/components/oci-files-tab"
import { OciUsageGuide } from "@/features/oci-hub/components/oci-guides"
import { OciLineageTab } from "@/features/oci-hub/components/oci-lineage"
import { ReadmeTab } from "@/features/oci-hub/components/oci-model-detail"
import { usePermissions } from "@/features/permissions/use-permissions"
import { errorMessage } from "@/lib/notify"

const TRAIL = ["AI 모델·에이전트", "AI 모델", "OCI 모델 상세"]

type Tab = "overview" | "versions" | "files" | "lineage" | "usage" | "activity"
const TABS: { key: Tab; label: string; help: string }[] = [
  { key: "overview", label: "개요", help: "모델 설명서(README) — 용도 · 사용법 · 한계" },
  { key: "versions", label: "버전", help: "게시된 버전마다 크기 · 파일 수 · 다이제스트(내용 지문) · 매니페스트" },
  { key: "files", label: "파일", help: "버전에 들어 있는 파일 목록 — 권한이 있으면 내려받기" },
  { key: "lineage", label: "리니지", help: "학습 데이터 · 원본 모델 등 이 모델이 어디서 왔는지와 이 모델로 만든 것" },
  { key: "usage", label: "사용 방법", help: "CLI · SDK 로 모델을 내려받아 쓰는 방법" },
  { key: "activity", label: "활동", help: "내려받기 · 수정 현황과 댓글" },
]

const SOURCE_LABEL: Record<string, string> = { huggingface: "HuggingFace", mlflow: "MLflow", upload: "직접 업로드", local: "직접 업로드" }

const FIELD_HELP: Record<string, string> = {
  "이름": "OCI 모델 허브 안에서 모델을 가리키는 고유 이름 — 내려받을 때 씁니다",
  "상태": "초안 · 검토 · 승인 · 운영 · 사용 중단 · 보관",
  "출처": "모델을 어디서 가져왔는지(HuggingFace · MLflow · 직접 업로드)",
  "태스크": "모델이 푸는 문제(텍스트 생성 · 분류 · 임베딩 등)",
  "프레임워크": "모델 형식 · 라이브러리(transformers · PyTorch · ONNX 등)",
  "언어": "모델이 다루는 언어",
  "라이선스": "모델 사용 조건 — 상업적 이용 가능 여부 등을 확인하세요",
  "담당자": "모델을 책임지는 사람(사용자 이름)",
  "등록한 사람": "모델을 처음 등록한 사용자",
  "최신 버전": "준비된 가장 최근 버전과 크기 · 파일 수",
  "전체 용량": "준비된 모든 버전의 저장 용량 합",
  "내려받기": "내려받기 주소를 발급한 누적 횟수",
  "태그": "검색 · 분류용 라벨",
  "등록일": "모델을 처음 등록한 날",
  "수정일": "모델 정보가 마지막으로 바뀐 날",
}

/** 모델 상태 톤 — 운영 · 승인 초록, 검토 · 사용 중단 주황, 초안 · 보관 회색(TODO-UI-018) */
const STATUS_TONE: Record<string, Tone> = { production: "good", approved: "good", review: "warn", deprecated: "warn" }
function StatusPill({ status }: { status: string }) {
  return <Pill tone={STATUS_TONE[status] ?? "none"}>{OCI_STATUS_LABELS[status] ?? status}</Pill>
}

function formatSize(bytes: number): string {
  if (!bytes) return "0 B"
  const units = ["B", "KB", "MB", "GB", "TB"]
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  return `${(bytes / 1024 ** i).toFixed(i === 0 ? 0 : 1)} ${units[i]}`
}

export default function HubOciModelDetailPage() {
  return (
    <Suspense>
      <HubOciModelDetailInner />
    </Suspense>
  )
}

/**
 * OCI 모델 허브 모델 상세 — 관리 콘솔과 같은 정보를 읽기 전용으로(TODO-UI-003). README 편집 · 버전 삭제는 관리 콘솔.
 * 데이터셋 · API 상세와 같은 포털 문법(TODO-UI-013): 할 일 줄, 탭마다 안내 상자, 버전은 포털 표.
 * TODO-UI-018: 모델 정보 · 아키텍처를 개요 탭 안으로(다른 탭에 따라다니지 않게), 개요 · 활동 숫자 카드, 상태 Pill.
 */
function HubOciModelDetailInner() {
  const params = useParams<{ name: string }>()
  const name = decodeURIComponent(params?.name ?? "")
  const router = useRouter()
  const search = useSearchParams()
  const { isMenuAllowed, canUseFeature, loaded } = usePermissions()
  const allowed = isMenuAllowed("oci-hub")
  const { user } = useAuth()

  const [detail, setDetail] = useState<OciModelDetail | null>(null)
  const [versions, setVersions] = useState<OciModelVersion[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!loaded || !allowed || !name) return
    let alive = true
    setDetail(null)
    setError(null)
    Promise.all([fetchOciModel(name), fetchVersions(name)])
      .then(([d, v]) => {
        if (!alive) return
        setDetail(d)
        setVersions(v)
      })
      .catch((e) => alive && setError(errorMessage(e) ?? "모델 정보를 불러오지 못했습니다."))
    return () => { alive = false }
  }, [loaded, allowed, name])

  if (loaded && !allowed) {
    return (
      <HubPageHead trail={TRAIL} title="OCI 모델 상세">
        <p className="rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px]">OCI 모델 허브 메뉴를 쓸 수 있는 권한이 없습니다. 관리자에게 문의해 주세요.</p>
      </HubPageHead>
    )
  }
  if (error) {
    return (
      <HubPageHead trail={TRAIL} title="OCI 모델 상세">
        <p className="rounded-lg border border-[#fde2e2] bg-[#fff6f6] px-6 py-5 text-[15px] text-[#8f1d1d]">{error}</p>
        <BackToList />
      </HubPageHead>
    )
  }
  if (!detail) {
    return (
      <HubPageHead trail={TRAIL} title="OCI 모델 상세">
        <p className="py-16 text-center text-sm text-[#464c53]">불러오는 중…</p>
      </HubPageHead>
    )
  }

  const asked = search.get("tab") as Tab | null
  const tab: Tab = asked && TABS.some((t) => t.key === asked) ? asked : "overview"
  const ready = versions.filter((v) => v.status === "ready")
  const latest = ready[0] ?? null
  const versionParam = Number(search.get("version")) || null
  const fileVersion = ready.some((v) => v.version === versionParam) ? versionParam : (latest?.version ?? null)
  const go = (t: Tab, version?: number | null) => {
    const sp = new URLSearchParams()
    if (t !== "overview") sp.set("tab", t)
    if (version && version !== latest?.version) sp.set("version", String(version))
    const qs = sp.toString()
    router.replace(`${HUB_OCI_MODELS_PATH}/${encodeURIComponent(detail.name)}${qs ? `?${qs}` : ""}`, { scroll: false })
  }
  const html = descriptionToHtml(detail.description)
  const canEditConsole = !!user && (user.is_admin || [detail.owner, detail.created_by].includes(user.username)) && canUseFeature("oci.edit")
  const source = detail.source_type === "huggingface" && detail.source_id
    ? <a key="s" href={`https://huggingface.co/${detail.source_id}`} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[#063a74] hover:underline">HuggingFace · {detail.source_id} <ExternalLink className="size-3.5" aria-hidden /></a>
    : detail.source_type === "mlflow" && detail.source_id
      ? <Link key="s" href={hubModelHref(detail.source_id)} className="font-bold text-[#063a74] hover:underline">MLflow 모델 · {detail.source_id} ›</Link>
      : detail.source_type ? (SOURCE_LABEL[detail.source_type] ?? detail.source_type) : null
  const arch = Object.entries(latest?.extra_metadata ?? {})
    .filter(([k, v]) => k !== "error" && v != null && (typeof v !== "object" || Array.isArray(v)))
    .slice(0, 8)
  const count = (t: Tab) => (t === "versions" ? ` (${versions.length})` : t === "lineage" ? ` (${detail.lineage.length})` : "")

  return (
    <HubPageHead trail={TRAIL} title={detail.display_name || detail.name}>
      <div className="-mt-2 mb-4 flex flex-wrap items-center gap-1.5">
        <Tip label="OCI 레지스트리 형식으로 저장된 모델 — CLI · SDK 로 내려받아 씁니다"><span className={`rounded px-2 py-0.5 text-xs font-medium ${BADGE_CLASS.model}`}>OCI 모델</span></Tip>
        <Tip label={FIELD_HELP["상태"]}><span><StatusPill status={detail.status} /></span></Tip>
        {detail.source_type && <Tip label={FIELD_HELP["출처"]}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{SOURCE_LABEL[detail.source_type] ?? detail.source_type}</span></Tip>}
        {detail.task && <Tip label={FIELD_HELP["태스크"]}><span className={`rounded px-2 py-0.5 text-xs ${BADGE_CLASS.model}`}>{detail.task}</span></Tip>}
        {detail.display_name && detail.display_name !== detail.name && <span className="ml-1 font-mono text-[13px] text-[#464c53]">{detail.name}</span>}
      </div>

      {html && (
        <div className="mb-5 flex flex-col gap-3 rounded-xl bg-[#ecf2fe] px-6 py-5 md:flex-row md:gap-5">
          <span className="shrink-0 text-lg font-extrabold leading-tight text-[#063a74]">소개</span>
          <div className="min-w-0 text-[15px] leading-relaxed"><RichTextViewer html={html} /></div>
        </div>
      )}

      {versions.some((v) => v.status === "importing") && (
        <p className="mb-4 rounded-lg bg-[#ecf2fe] px-5 py-3 text-sm text-[#063a74]">가져오는 중인 버전이 있습니다 — 끝나면 새로 고쳐 확인하세요.</p>
      )}

      {/* 할 수 있는 일 — 데이터셋 · API 상세와 같은 줄(TODO-UI-013). 관심 데이터는 OCI 모델을 아직 담지 않는다 */}
      <div className="mb-8 flex flex-wrap items-center gap-2">
        {canEditConsole && (
          <Link href={`/console/oci-hub/${encodeURIComponent(detail.name)}`} className="flex items-center gap-1.5 rounded-md bg-[#063a74] px-4 py-2.5 text-sm font-bold text-white">
            <LayoutDashboard className="size-4" aria-hidden /> 관리 콘솔에서 열기
          </Link>
        )}
        {ready.length > 0 && canUseFeature("oci.download") && (
          <button type="button" onClick={() => go("usage")} className="cursor-pointer rounded-md border border-[#cdd1d5] px-4 py-2.5 text-sm font-bold hover:bg-[#f4f5f6]">내려받는 방법</button>
        )}
        <span className="ml-auto text-sm text-[#464c53]">
          {latest ? <>최신 <b className="text-[#1e2124]">v{latest.version}</b> · {formatSize(latest.total_size)} · </> : null}내려받기 <b className="text-[#1e2124]">{detail.download_count.toLocaleString()}</b>회
        </span>
      </div>

      <div role="tablist" aria-label="OCI 모델 상세" className="mb-6 flex flex-wrap border-b border-[#cdd1d5]">
        {TABS.map((t) => (
          <Tip key={t.key} label={t.help}>
            <button
              type="button"
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => go(t.key)}
              className={`min-h-12 cursor-pointer px-4 text-[15px] font-bold ${tab === t.key ? "text-[#063a74] shadow-[inset_0_-3px_0_#063a74]" : "text-[#464c53]"}`}
            >
              {t.label}{count(t.key)}
            </button>
          </Tip>
        ))}
      </div>

      {tab === "overview" && (
        <>
          <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Metric label="최신 버전" value={latest ? `v${latest.version}` : "–"} note={latest ? `${ymd(latest.created_at)} 게시 · 파일 ${latest.file_count}개` : "준비된 버전 없음"} />
            <Metric label="버전" value={ready.length.toLocaleString()} unit="개" note={versions.length > ready.length ? `준비 안 된 버전 ${versions.length - ready.length}개` : "모두 내려받을 수 있음"} />
            <Metric label="전체 용량" value={formatSize(detail.total_size)} note={latest ? `최신 ${formatSize(latest.total_size)}` : undefined} />
            <Metric label="내려받기" value={detail.download_count.toLocaleString()} unit="회" note="내려받기 주소 발급 기준" />
          </div>
          <SectionTitle>모델 정보</SectionTitle>
          <InfoTable rows={[
            ["이름", <span key="n" className="font-mono text-[13px]">{detail.name}</span>, FIELD_HELP["이름"]],
            ["상태", <StatusPill key="s" status={detail.status} />, FIELD_HELP["상태"]],
            ["출처", source, FIELD_HELP["출처"]],
            ["태스크", detail.task, FIELD_HELP["태스크"]],
            ["프레임워크", detail.framework, FIELD_HELP["프레임워크"]],
            ["언어", detail.language, FIELD_HELP["언어"]],
            ["라이선스", detail.license, FIELD_HELP["라이선스"]],
            ["담당자", detail.owner, FIELD_HELP["담당자"]],
            ["등록한 사람", detail.created_by && detail.created_by !== detail.owner ? detail.created_by : null, FIELD_HELP["등록한 사람"]],
            ["최신 버전", latest ? `v${latest.version} · ${formatSize(latest.total_size)} · 파일 ${latest.file_count}개 (${ymd(latest.created_at)} 게시)` : "준비된 버전 없음", FIELD_HELP["최신 버전"]],
            ["전체 용량", formatSize(detail.total_size), FIELD_HELP["전체 용량"]],
            ["내려받기", `${detail.download_count.toLocaleString()}회`, FIELD_HELP["내려받기"]],
            ["태그", detail.tags.length ? (
              <span key="t" className="flex flex-wrap gap-1">{detail.tags.map((t) => <span key={t.id} className={`rounded-full px-2.5 py-0.5 text-xs ${BADGE_CLASS.plain}`}>{t.name}</span>)}</span>
            ) : null, FIELD_HELP["태그"]],
            ["등록일", ymd(detail.created_at), FIELD_HELP["등록일"]],
            ["수정일", ymd(detail.updated_at), FIELD_HELP["수정일"]],
          ]} />
          {detail.source_revision && detail.source_revision !== "main" && <p className="mt-2 text-[13px] text-[#464c53]">출처 리비전 {detail.source_revision}</p>}

          {arch.length > 0 && (
            <>
              <SectionTitle>아키텍처 (v{latest?.version})</SectionTitle>
              <InfoTable rows={arch.map(([k, v]) => [
                k.replace(/_/g, " "),
                <span key={k} className="font-mono text-xs">{Array.isArray(v) ? v.join(", ") : String(v)}</span>,
                "모델 설정 파일(config.json 등)에서 읽은 구조 정보",
              ])} />
            </>
          )}
          <div className="mt-10"><ReadmeTab model={detail} canEdit={false} onSaved={() => {}} /></div>
        </>
      )}
      {tab === "versions" && (
        <>
          <HubNote>OCI 모델은 버전마다 파일 묶음으로 저장됩니다. <b>준비됨</b> 버전만 내려받을 수 있고, 다이제스트로 내려받은 파일이 원본과 같은지 확인합니다.</HubNote>
          <HubOciVersions versions={versions} onShowFiles={(v) => go("files", v)} />
        </>
      )}
      {tab === "files" && (
        <>
        <HubNote>버전에 들어 있는 파일입니다. 내려받기 권한이 있으면 파일을 하나씩 받을 수 있고, 전체는 사용 방법 탭의 CLI · SDK 로 받습니다.</HubNote>
        <OciFilesTab
          modelName={detail.name}
          versions={versions}
          version={fileVersion}
          onVersionChange={(v) => go("files", v)}
          canDownload={canUseFeature("oci.download")}
        />
        </>
      )}
      {tab === "lineage" && (
        <>
          <HubNote>이 모델을 만드는 데 쓴 <b>학습 데이터</b>와 <b>원본 모델</b>(예: MLflow 모델을 ONNX 로 변환), 이 모델로 만든 것입니다.</HubNote>
          <OciLineageTab modelName={detail.name} lineage={detail.lineage} canEdit={false} onChanged={() => {}} />
        </>
      )}
      {tab === "usage" && (
        <>
          <HubNote>CLI · 파이썬 SDK 로 이 모델을 내려받아 쓰는 순서입니다. 토큰은 카탈로그 로그인 계정이나 관리자에게 받은 API 키로 발급합니다.</HubNote>
          <OciUsageGuide name={detail.name} version={latest?.version ?? 0} framework={detail.framework} />
        </>
      )}
      {tab === "activity" && (
        <>
        <HubNote>이 모델을 얼마나 내려받았는지와 이용자 <b>댓글</b>입니다. 쓰면서 알게 된 점이나 문제를 남기면 모델 담당자가 확인합니다.</HubNote>
        <div className="flex flex-col gap-8">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <Metric label="내려받기 (누적)" value={detail.download_count.toLocaleString()} unit="회" note="내려받기 주소 발급 기준" />
            <Metric label="게시된 버전" value={ready.length.toLocaleString()} unit="개" note={latest ? `최신 v${latest.version}` : undefined} />
            <Metric label="최근 수정" value={ymd(detail.updated_at) || "–"} note={`등록 ${ymd(detail.created_at)}`} />
          </div>
          <CommentSection entityType="oci-model" entityId={detail.name} />
        </div>
        </>
      )}

      <BackToList />
    </HubPageHead>
  )
}

function BackToList() {
  return (
    <div className="mt-10 flex justify-center">
      <Link href={`${HUB_AI_PATH}?tab=oci`} className="rounded-md border border-[#cdd1d5] px-6 py-3 text-[15px] font-bold">목록으로</Link>
    </div>
  )
}
