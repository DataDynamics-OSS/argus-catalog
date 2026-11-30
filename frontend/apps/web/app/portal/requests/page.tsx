"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"
import {
  ArrowRight, ClipboardCheck, FileSearch, Flag, KeyRound, Lock, type LucideIcon, Search, UsersRound,
} from "lucide-react"

import { HUB_MY_REQUESTS } from "@/features/access/labels"
import { fetchDataset } from "@/features/datasets/api"
import { IntroBox, LoadingBox } from "@/features/hub/board-ui"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HUB_DATASETS_PATH, HUB_GUIDE_PATH } from "@/features/hub/menu"
import { parseSupportTab, SUPPORT_TAB_LABEL, SUPPORT_TABS } from "@/features/hub/support-format"
import { IssueForm, type PickedDataset, ProvideForm, RecentMine } from "@/features/hub/support-ui"

/**
 * 데이터 요청 지원센터(목업 07, TODO-UI-007) — 데이터 제공 요청 · 이용(접근 권한) 신청 · 오류 신고 · 개선 요청.
 * 오류 신고는 데이터셋 댓글 신고(TODO-096 4단계)로 남는다 — 기한 · 소유자 알림 · 처리 상태는 그쪽이 맡는다.
 */
export default function HubRequestCenterPage() {
  return (
    <Suspense fallback={<HubPageHead trail={["데이터 요청 지원센터"]} title="데이터 요청 지원센터"><LoadingBox /></HubPageHead>}>
      <RequestCenter />
    </Suspense>
  )
}

function RequestCenter() {
  const router = useRouter()
  const sp = useSearchParams()
  const tab = parseSupportTab(sp.get("tab"))
  const datasetId = Number(sp.get("dataset")) || null

  return (
    <HubPageHead trail={["데이터 요청 지원센터", SUPPORT_TAB_LABEL[tab]]} title="데이터 요청 지원센터">
      <div className="mx-auto max-w-[1100px]">
        <div role="tablist" aria-label="신청 종류" className="mb-8 grid grid-cols-1 sm:grid-cols-3">
          {SUPPORT_TABS.map((t) => (
            <button key={t} type="button" role="tab" aria-selected={t === tab} onClick={() => router.push(`/portal/requests?tab=${t}`)}
              className={`flex min-h-12 cursor-pointer items-center justify-center border text-[15px] ${t === tab ? "border-[#063a74] bg-[#063a74] font-bold text-white" : "border-[#cdd1d5] bg-white hover:border-[#063a74]"}`}>
              {SUPPORT_TAB_LABEL[t]}
            </button>
          ))}
        </div>
        {tab === "access" ? <AccessTab /> : <TicketTab tab={tab} datasetId={datasetId} />}
      </div>
    </HubPageHead>
  )
}

// ---------------------------------------------------------------------------- 제공 요청 · 오류 신고

type Card = { icon: LucideIcon; title: string; body: string; link: string; href: string }
type Step = { title: string; lines: string[]; note?: string }

const CONTENT: Record<"provide" | "issue", {
  intro: string; about: string; precheck: string; cards: Card[]; steps: Step[]; flow: string[]; formTitle: string
}> = {
  provide: {
    intro: "포털에 등록되지 않은 사내 데이터를 요청하시면 데이터를 가진 부서가 검토한 뒤 등록 · 제공 여부를 알려 드립니다.",
    about: "데이터 제공 요청은 업무에 필요한 데이터가 카탈로그에 없을 때, 데이터를 보유한 부서에 등록과 공개를 요청하는 제도입니다. 요청 관리자가 담당자를 정하고, 담당자가 제공 가능 여부와 제공 형태를 정해 답합니다.",
    precheck: "먼저 데이터 목록에서 이미 등록된 데이터가 없는지 확인해 주세요. 원천 시스템 화면에서 볼 수 있는 정보도 데이터로 등록되지 않았다면 요청할 수 있습니다.",
    cards: [
      { icon: Search, title: "이미 있는 데이터인지 검색", body: "이름이 달라도 같은 데이터가 있을 수 있습니다. 업무 용어 · 컬럼 이름으로도 찾아 보세요.", link: "데이터 찾기", href: HUB_DATASETS_PATH },
      { icon: Lock, title: "민감 데이터는 결재 필요", body: "개인정보 · 인사 · 재무 데이터는 등록된 뒤에도 이용 신청 결재를 거쳐 쓸 수 있습니다.", link: "결재 기준 보기", href: "/portal/requests?tab=access" },
      { icon: UsersRound, title: "데이터 소유 부서 확인", body: "어느 부서 데이터인지 알면 처리가 빨라집니다. 모르시면 비워 두셔도 담당자가 배정됩니다.", link: "이용가이드", href: HUB_GUIDE_PATH },
    ],
    steps: [
      { title: "제공 요청 데이터 확인", lines: ["포털에서 요청하려는 데이터가 이미 있는지 확인합니다.", "이미 있는 데이터는 바로 이용 신청할 수 있습니다."] },
      { title: "제공 요청서 제출", lines: ["요청 데이터, 이용 목적, 필요한 항목과 기간을 적어 제출합니다.", "접수되면 요청 관리자가 담당자(소유 부서)를 정합니다."], note: "개인을 식별할 수 있는 항목이 필요하면 근거(내부 규정 · 동의 여부)를 함께 적어 주세요. 근거가 없으면 비식별 형태로 제공됩니다." },
      { title: "소유 부서 검토 (5영업일)", lines: ["담당자가 제공 가능 여부와 제공 형태(데이터셋 · API · 정기 추출)를 정합니다.", "진행 상황과 답변은 알림으로 안내합니다."] },
      { title: "데이터 등록 · 제공", lines: ["등록되면 요청 상세에 등록된 데이터 바로가기가 생깁니다 — 상세에서 이용 신청하세요.", "제공이 어려운 경우 사유와 대체 데이터를 안내합니다."] },
    ],
    flow: ["신청서 작성", "요청 접수", "담당 지정 · 검토", "데이터 등록 · 제공"],
    formTitle: "데이터 제공 요청서 작성",
  },
  issue: {
    intro: "데이터 값이 이상하거나 설명이 실제와 다르면 신고해 주세요. 데이터 소유자가 확인하고 처리 결과를 알려 드립니다.",
    about: "오류 신고는 값 누락 · 중복 · 잘못된 코드, 적재 지연, 설명과 다른 스키마를 소유자에게 알리는 제도입니다. 개선 요청은 컬럼 설명 보강, 갱신 주기 단축처럼 오류는 아니지만 바꾸면 좋은 점을 제안합니다. 신고에는 처리 기한이 붙고, 기한을 넘기면 소유자에게 다시 알림이 갑니다.",
    precheck: "데이터셋 상세의 [오류 신고 · 개선 요청]으로 오면 대상 데이터가 자동으로 채워집니다. 같은 내용의 신고가 이미 있는지 데이터셋 상세의 평가 · 의견 탭에서 확인해 주세요. 신고는 그 데이터셋의 댓글로도 보입니다.",
    cards: [
      { icon: Flag, title: "데이터 상세에서 바로 신고", body: "문제가 있는 컬럼 · 행을 함께 적으면 처리가 빨라집니다. 쿼리와 결과 캡처를 붙여 주세요.", link: "데이터 찾기", href: HUB_DATASETS_PATH },
      { icon: Search, title: "이미 신고된 내용인지 확인", body: "같은 오류가 접수되어 있으면 그 신고에 답글로 상황을 더해 주세요. 소유자가 한 번에 처리합니다.", link: "데이터 찾기", href: HUB_DATASETS_PATH },
      { icon: UsersRound, title: "처리 결과에 이견이 있다면", body: "신고 댓글에 답글로 다시 알려 주세요. 소유자가 상태를 다시 처리 중으로 돌릴 수 있습니다.", link: "내 요청 · 신고", href: "/portal/my/tickets?kind=issue" },
    ],
    steps: [
      { title: "오류 신고 접수", lines: ["대상 데이터, 오류 유형, 확인 방법을 적어 접수합니다.", "데이터 소유자에게 바로 알림이 가고, 처리 기한이 정해집니다."] },
      { title: "소유자 확인", lines: ["데이터 소유자가 원인을 확인하고 처리 중으로 바꾼 뒤 답글로 계획을 알립니다.", "기한을 넘기면 소유자에게 다시 알림이 갑니다."] },
      { title: "수정 · 재적재", lines: ["진행 내용은 신고 댓글의 답글로 남습니다."], note: "오류가 확인된 기간의 데이터를 이미 쓴 리포트 · 모델이 있으면 데이터셋 상세의 리니지로 영향 범위를 확인해 주세요." },
      { title: "해결 · 소명", lines: ["소유자가 해결(또는 소명 — 오류가 아닌 이유)로 처리하면 알림으로 안내합니다.", "결과에 이견이 있으면 신고 댓글에 답글로 알려 주세요."] },
    ],
    flow: ["신고서 작성", "신고 접수 · 기한 지정", "소유자 확인", "해결 · 소명"],
    formTitle: "오류 신고 · 개선 요청서 작성",
  },
}

const TINT = ["bg-[#ecf2fe] text-[#063a74]", "bg-[#fff6dc] text-[#7a4f00]", "bg-[#ecfeef] text-[#1b5e20]"]

function TicketTab({ tab, datasetId }: { tab: "provide" | "issue"; datasetId: number | null }) {
  const c = CONTENT[tab]
  const [target, setTarget] = useState<PickedDataset | null>(null)

  useEffect(() => {
    if (tab !== "issue" || !datasetId) return
    let alive = true
    fetchDataset(datasetId)
      .then((d) => alive && setTarget({ id: d.id, name: d.display_name || d.name }))
      .catch(() => undefined)
    return () => { alive = false }
  }, [tab, datasetId])

  return (
    <>
      <IntroBox>{c.intro}</IntroBox>

      <h2 className="mb-3 text-2xl font-extrabold">{SUPPORT_TAB_LABEL[tab]} 제도</h2>
      <p className="mb-8 text-[15px] leading-relaxed text-[#33363d]">{c.about}</p>

      <h3 className="mb-2 text-lg font-bold">신청 전 확인사항</h3>
      <p className="mb-4 text-[15px] text-[#33363d]">• {c.precheck}</p>
      <ul className="mb-12 grid gap-4 md:grid-cols-3">
        {c.cards.map((card, i) => (
          <li key={card.title} className="overflow-hidden rounded-xl border border-[#cdd1d5]">
            <div className={`flex h-24 items-center justify-center ${TINT[i]}`}><card.icon className="size-9" strokeWidth={1.6} aria-hidden /></div>
            <div className="px-5 py-4">
              <b className="text-[17px]">{card.title}</b>
              <p className="mt-1.5 text-sm leading-relaxed text-[#464c53]">{card.body}</p>
              <Link href={card.href} className="mt-2 inline-flex items-center gap-1 text-sm font-bold text-[#063a74] hover:underline">
                {card.link} <ArrowRight className="size-3.5" aria-hidden />
              </Link>
            </div>
          </li>
        ))}
      </ul>

      <h2 className="mb-4 text-2xl font-extrabold">처리 절차</h2>
      <ol className="mb-10 flex flex-col gap-5 rounded-xl border border-[#cdd1d5] px-6 py-6">
        {c.steps.map((s, i) => (
          <li key={s.title}>
            <p className="flex items-center gap-2 text-[17px] font-bold text-[#063a74]">
              <span className="flex size-7 items-center justify-center rounded bg-[#063a74] text-sm text-white">{i + 1}</span>{s.title}
            </p>
            <ol className="mt-1.5 list-decimal pl-14 text-[15px] leading-relaxed text-[#33363d]">
              {s.lines.map((l) => <li key={l}>{l}</li>)}
            </ol>
            {s.note && <p className="mt-1.5 pl-9 text-sm text-[#b3261e]">※ {s.note}</p>}
          </li>
        ))}
      </ol>

      <h3 className="mb-3 text-lg font-bold">처리 흐름</h3>
      <div className="mb-14 rounded-xl bg-[#f4f5f6] px-6 py-6">
        <ol className="flex flex-wrap items-center gap-2">
          {c.flow.map((f, i) => (
            <li key={f} className="flex items-center gap-2">
              <span className={`rounded-md px-4 py-2.5 text-sm font-bold ${i === 0 ? "border border-[#063a74] bg-white text-[#063a74]" : "bg-[#063a74] text-white"}`}>{f}</span>
              {i < c.flow.length - 1 && <ArrowRight className="size-4 text-[#464c53]" aria-hidden />}
            </li>
          ))}
        </ol>
        <p className="mt-4 text-sm text-[#464c53]">↳ {tab === "provide" ? "반려되면 사유를 안내하고, 14일 안에 재검토를 요청하거나 내용을 보완해 다시 신청할 수 있습니다." : "소명(오류 아님)으로 처리되면 이유를 안내합니다. 이견은 신고 댓글의 답글로 알려 주세요."}</p>
        <p className="mt-1 text-sm text-[#464c53]">처리 상태는 마이페이지 › 내 요청 · 신고와 알림으로 안내됩니다.</p>
      </div>

      <h2 className="mb-2 text-2xl font-extrabold">{c.formTitle}</h2>
      <p className="mb-3 text-sm text-[#464c53]"><span className="text-[#b3261e]">*</span> 표시는 필수 입력 항목입니다.</p>
      {tab === "provide" ? <ProvideForm /> : <IssueForm initialDataset={target} />}

      <RecentMine kind={tab} />
    </>
  )
}

// ---------------------------------------------------------------------------- 이용 신청(TODO-083 — 내용 그대로)

const ACCESS_STEPS = [
  { icon: Search, title: "데이터 찾기", body: "데이터 목록 · 검색에서 필요한 데이터셋을 찾고 상세에서 스키마 · 품질을 확인합니다." },
  { icon: FileSearch, title: "이용 신청", body: "데이터셋 상세의 [이용 신청]에서 목적 · 접근 수준 · 기간 · 컬럼 범위를 적습니다." },
  { icon: ClipboardCheck, title: "결재", body: "민감도에 따라 데이터 소유자 → 스튜어드 → 보안 담당이 차례로 결재합니다. 단계마다 처리 기한이 있습니다." },
  { icon: KeyRound, title: "이용", body: "승인되면 담당자가 원천 시스템 권한을 부여하고, 마이페이지 보유 권한에서 기간을 확인 · 연장합니다." },
]

function AccessTab() {
  return (
    <>
      <p className="mb-10 rounded-lg bg-[#f4f5f6] px-6 py-4 text-[15px]">
        카탈로그에 등록된 데이터셋을 쓰려면 이용 신청을 합니다. 신청 내용과 결재 결과는 이용 기록으로 남고, 승인된 권한은 기간이 지나면 자동으로 만료됩니다.
      </p>

      <h2 className="mb-4 text-2xl font-extrabold">처리 절차</h2>
      <ol className="mb-10 grid grid-cols-1 gap-4 md:grid-cols-4">
        {ACCESS_STEPS.map((s, i) => (
          <li key={s.title} className="flex flex-col gap-2 rounded-xl border border-[#cdd1d5] p-5">
            <span className="flex items-center gap-2">
              <span className="flex size-7 items-center justify-center rounded bg-[#063a74] text-sm font-bold text-white">{i + 1}</span>
              <s.icon className="size-5 text-[#063a74]" aria-hidden />
              <b className="text-base">{s.title}</b>
            </span>
            <p className="text-sm leading-relaxed text-[#464c53]">{s.body}</p>
          </li>
        ))}
      </ol>

      <h2 className="mb-4 text-2xl font-extrabold">결재 단계</h2>
      <div className="mb-10 overflow-x-auto">
        <table className="w-full min-w-[600px] border-t-2 border-[#1e2124] text-sm">
          <thead className="bg-[#f4f5f6] text-left">
            <tr><th className="px-4 py-3 font-bold">데이터 · 신청</th><th className="px-4 py-3 font-bold">결재</th><th className="px-4 py-3 font-bold">최대 기간</th></tr>
          </thead>
          <tbody>
            {[
              ["공개(PUBLIC), 개인정보 컬럼 없이 조회", "결재 없이 바로 승인", "365일"],
              ["내부(INTERNAL) — 민감도 미지정 포함", "데이터 소유자", "365일"],
              ["기밀(CONFIDENTIAL)", "데이터 소유자 → 스튜어드", "180일"],
              ["제한(RESTRICTED) · 개인정보 컬럼 포함 · 반출", "데이터 소유자 → 스튜어드 → 보안 담당", "90일"],
            ].map(([a, b, c]) => (
              <tr key={a} className="border-b border-[#e6e8ea]"><td className="px-4 py-3">{a}</td><td className="px-4 py-3">{b}</td><td className="px-4 py-3">{c}</td></tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-[13px] text-[#464c53]">※ 기간 · 자동 승인 기준은 관리자가 설정에서 바꿀 수 있습니다. 결재 후보가 없는 단계는 관리자가 대신 결재합니다.</p>
      </div>

      <div className="flex flex-wrap justify-center gap-3">
        <Link href={HUB_DATASETS_PATH} className="flex items-center gap-1.5 rounded-md bg-[#063a74] px-6 py-3 text-[15px] font-bold text-white">
          데이터 찾아서 신청하기 <ArrowRight className="size-4" aria-hidden />
        </Link>
        <Link href={HUB_MY_REQUESTS} className="rounded-md border border-[#cdd1d5] px-6 py-3 text-[15px] font-bold">내 신청 현황</Link>
      </div>
    </>
  )
}
