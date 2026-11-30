"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"
import { ArrowRight, Bot, Cpu, Database, Plug } from "lucide-react"

import { HUB_MY_GRANTS, HUB_MY_REQUESTS } from "@/features/access/labels"
import { fetchHubSearch, type HubTab } from "@/features/hub/api"
import { hubListHref } from "@/features/hub/format"
import { HubPageHead } from "@/features/hub/hub-page-head"
import {
  HUB_APIS_PATH, HUB_CATEGORIES_PATH, HUB_DATASETS_PATH, HUB_DEV_GUIDE_PATH, HUB_FAQ_PATH, HUB_GLOSSARY_PATH, HUB_GUIDE_PATH,
  HUB_REQUESTS_PATH, HUB_STANDARDS_PATH, HUB_USE_CASES_PATH,
} from "@/features/hub/menu"
import { usePermissions } from "@/features/permissions/use-permissions"

const TABS = [
  { key: "intro", label: "포털 소개", sections: [["hub", "포털 개요"], ["assets", "자산 유형"], ["steps", "이용 절차"]] },
  { key: "find", label: "데이터 검색", sections: [["search", "목록 검색"], ["detail", "상세 화면"], ["request", "이용 신청"], ["report", "오류 신고"]] },
  { key: "use", label: "데이터 활용 방법", sections: [["sql", "SQL로 조회"], ["api", "API 호출"], ["model", "AI 모델 쓰기"], ["share", "활용 사례 나누기"]] },
] as const
type TabKey = (typeof TABS)[number]["key"]

/** 이용가이드(목업 11) — 데이터 허브 소개 · 데이터 검색 · 데이터 활용 방법(TODO-UI-005). */
export default function HubGuidePage() {
  return (
    <Suspense fallback={null}>
      <GuideView />
    </Suspense>
  )
}

function GuideView() {
  const router = useRouter()
  const sp = useSearchParams()
  const tab: TabKey = (TABS.find((t) => t.key === sp.get("tab"))?.key ?? "intro")
  const current = TABS.find((t) => t.key === tab)!

  return (
    <HubPageHead trail={["이용안내", "이용가이드"]} title="이용가이드">
      <div className="mx-auto max-w-[1060px] pb-6">
        <div role="tablist" aria-label="안내 구분" className="grid grid-cols-3">
          {TABS.map((t) => {
            const on = t.key === tab
            return (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={on}
                onClick={() => router.push(t.key === "intro" ? HUB_GUIDE_PATH : `${HUB_GUIDE_PATH}?tab=${t.key}`)}
                className={`h-[52px] cursor-pointer border text-[15px] font-bold md:text-[17px] ${on ? "border-[#063a74] bg-[#063a74] text-white" : "border-[#cdd1d5] bg-white text-[#1e2124] hover:border-[#063a74]"}`}
              >
                {t.label}
              </button>
            )
          })}
        </div>
        <nav aria-label="이 탭의 내용" className="mb-10 mt-4 flex flex-wrap gap-2">
          {current.sections.map(([id, label], i) => (
            <a key={id} href={`#${id}`} className={`rounded-md px-3.5 py-1.5 text-[15px] ${i === 0 ? "bg-[#063a74] font-bold text-white" : "text-[#33363d] hover:bg-[#f4f5f6]"}`}>{label}</a>
          ))}
        </nav>
        {tab === "intro" && <IntroTab />}
        {tab === "find" && <FindTab />}
        {tab === "use" && <UseTab />}
        <p className="mt-14 rounded-lg border border-[#cdd1d5] px-6 py-5 text-[15px]">
          더 궁금한 점은 <Link href={HUB_FAQ_PATH} className="font-bold text-[#063a74] underline">자주 묻는 질문</Link>을 보거나,
          프로그램으로 쓰려면 <Link href={HUB_DEV_GUIDE_PATH} className="font-bold text-[#063a74] underline">개발자 가이드</Link>를 보세요.
        </p>
      </div>
    </HubPageHead>
  )
}

// ---------------------------------------------------------------------------- 공통 조각

function H2({ id, children }: { id: string; children: React.ReactNode }) {
  return <h2 id={id} className="mb-4 mt-12 scroll-mt-24 text-[24px] font-extrabold first:mt-0">{children}</h2>
}

function P({ children }: { children: React.ReactNode }) {
  return <p className="mb-4 text-[16px] leading-relaxed text-[#33363d]">{children}</p>
}

function TipBox({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="mb-6 rounded-lg bg-[#f4f5f6] px-6 py-5">
      <p className="mb-1.5 flex items-center gap-2 font-bold">
        <span className="rounded bg-[#f2b705] px-1.5 py-0.5 text-[11px] font-extrabold text-[#1e2124]">TIP</span>{title}
      </p>
      <p className="text-[15px] leading-relaxed text-[#33363d]">{children}</p>
    </div>
  )
}

function Go({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link href={href} className="inline-flex items-center gap-1 font-bold text-[#063a74] hover:underline">
      {children} <ArrowRight className="size-3.5" aria-hidden />
    </Link>
  )
}

/** 이름 · 설명 · 바로가기 줄(설명 목록). */
function Items({ rows }: { rows: [string, React.ReactNode, React.ReactNode?][] }) {
  return (
    <dl className="mb-6 border-t-2 border-[#1e2124]">
      {rows.map(([k, v, go]) => (
        <div key={k} className="grid gap-1 border-b border-[#e6e8ea] px-2 py-4 md:grid-cols-[200px_1fr_auto] md:gap-6">
          <dt className="font-bold">{k}</dt>
          <dd className="text-[15px] leading-relaxed text-[#33363d]">{v}</dd>
          {go && <dd className="text-[15px]">{go}</dd>}
        </div>
      ))}
    </dl>
  )
}

// ---------------------------------------------------------------------------- 데이터 허브 소개

const ASSETS: { key: HubTab; menu: string; icon: React.ElementType; title: string; body: string; example: string; href: string }[] = [
  { key: "dataset", menu: "datasets", icon: Database, title: "데이터셋", body: "테이블 · 파일 형태의 데이터. 스키마, 샘플, 품질, 리니지를 함께 봅니다.", example: "예: 월별 매출 실적 집계", href: hubListHref({ tab: "dataset" }) },
  { key: "api", menu: "apis", icon: Plug, title: "오픈 API", body: "다른 시스템이 호출하는 API. 엔드포인트와 요청 · 응답 형식을 확인하고 바로 호출해 봅니다.", example: "예: 고객 조회 API v2", href: HUB_APIS_PATH },
  { key: "model", menu: "models", icon: Cpu, title: "AI 모델", body: "MLflow · OCI 모델 허브에 등록된 모델. 모델 카드, 평가 지표, 버전을 봅니다.", example: "예: 주간 수요 예측", href: hubListHref({ tab: "model" }) },
  { key: "agent", menu: "ai-agents", icon: Bot, title: "AI Agent · MCP", body: "사내 에이전트와 MCP 서버. 제공 도구와 데이터 접근 범위를 확인합니다.", example: "예: 데이터 질의 도우미", href: hubListHref({ tab: "agent" }) },
]

const STEPS = [
  ["검색", "데이터 목록 · 분류별 둘러보기에서 필요한 데이터를 찾습니다."],
  ["상세 확인", "설명 · 스키마 · 품질 · 이용 조건을 확인합니다."],
  ["이용 신청 · 승인", "목적과 기간을 적어 신청하면 소유자가 승인합니다."],
  ["활용", "SQL 조회, API 호출, SDK로 데이터와 모델을 씁니다."],
] as const

function IntroTab() {
  const { isMenuAllowed } = usePermissions()
  const [counts, setCounts] = useState<Record<string, number> | null>(null)
  useEffect(() => {
    let alive = true
    fetchHubSearch({ tab: "all", sort: "updated", page: 1, pageSize: 1 }).then((r) => alive && setCounts(r.counts)).catch(() => undefined)
    return () => { alive = false }
  }, [])

  return (
    <>
      <H2 id="hub">포털 개요</H2>
      <P>
        이 포털은 사내 데이터 카탈로그 Argus에 등록된 데이터셋 · 오픈 API · AI 모델 · AI Agent를 직원 누구나 찾고 이해하고 신청해서 쓸 수 있게 만든
        사용자 포털입니다. 각 부서가 관리하는 데이터의 설명, 스키마, 품질, 리니지, 이용 조건을 한 곳에서 확인할 수 있습니다.
      </P>
      <TipBox title="누구나 이용할 수 있나요?">
        사내 계정이 있으면 검색과 상세 정보 조회는 누구나 할 수 있습니다(역할에 따라 일부 메뉴는 보이지 않을 수 있습니다).
        실제 데이터 조회 · 내려받기는 이용 신청이 승인된 뒤에 할 수 있습니다.
      </TipBox>

      <H2 id="assets">포털에서 찾을 수 있는 자산</H2>
      <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {ASSETS.map((a) => {
          const open = isMenuAllowed(a.menu)
          const n = counts?.[a.key]
          const Icon = a.icon
          const body = (
            <>
              <span className="mb-4 flex size-12 items-center justify-center rounded-lg bg-[#ecf2fe]"><Icon className="size-6 text-[#063a74]" aria-hidden /></span>
              <span className="mb-2 flex items-baseline justify-between gap-2">
                <span className="text-[19px] font-bold">{a.title}</span>
                {open && n != null && <span className="text-sm font-bold text-[#063a74]">{n.toLocaleString()}건</span>}
              </span>
              <span className="mb-3 block text-[15px] leading-relaxed text-[#464c53]">{a.body}</span>
              <span className="mt-auto block text-sm font-bold text-[#063a74]">{a.example}</span>
            </>
          )
          return (
            <li key={a.key}>
              {open ? (
                <Link href={a.href} className="flex h-full flex-col rounded-xl border border-[#cdd1d5] px-5 py-5 hover:border-[#063a74]">{body}</Link>
              ) : (
                <div className="flex h-full flex-col rounded-xl border border-[#cdd1d5] px-5 py-5 opacity-70" title="이 자산 메뉴를 쓸 권한이 없습니다">{body}</div>
              )}
            </li>
          )
        })}
      </ul>

      <H2 id="steps">이용 절차</H2>
      <ol className="grid gap-4 md:grid-cols-4">
        {STEPS.map(([title, body], i) => (
          <li key={title} className="relative rounded-xl border border-[#cdd1d5] px-5 py-5">
            <span className="mb-3 flex size-8 items-center justify-center rounded-full bg-[#063a74] font-bold text-white">{i + 1}</span>
            <span className="mb-2 block text-[17px] font-bold">{title}</span>
            <span className="block text-[15px] leading-relaxed text-[#464c53]">{body}</span>
            {i < STEPS.length - 1 && <ArrowRight className="absolute -right-[14px] top-1/2 hidden size-5 -translate-y-1/2 bg-white text-[#063a74] md:block" aria-hidden />}
          </li>
        ))}
      </ol>
    </>
  )
}

// ---------------------------------------------------------------------------- 데이터 검색

function FindTab() {
  return (
    <>
      <H2 id="search">목록에서 찾기</H2>
      <P>상단 메뉴 <b>데이터 찾기</b>에서 데이터셋 · API · AI 모델 · 에이전트를 한 번에 찾습니다. 검색어는 이름 · 설명에 그대로 들어 있어야 하므로 짧은 낱말로 찾아 보세요.</P>
      <Items rows={[
        ["검색어", "데이터 이름 · 설명 · 컬럼 · 태그에서 찾습니다. 결과는 연관도 · 조회수 · 최신순 · 평점순으로 늘어놓을 수 있습니다.", <Go key="l" href={HUB_DATASETS_PATH}>데이터 목록</Go>],
        ["검색 조건", "분류(하위 분류 포함) · 데이터 소스 · 형식 · 소유 부서 · AI-Ready로 좁힙니다. 고른 조건은 주소에 남아 링크로 나눌 수 있습니다."],
        ["분류별 둘러보기", "검색어 없이 업무 분류 트리를 따라 들어가며 찾습니다. 분류마다 데이터 수가 보입니다.", <Go key="c" href={HUB_CATEGORIES_PATH}>분류별 둘러보기</Go>],
        ["데이터 표준 · 용어집", "컬럼 이름 · 업무 용어의 뜻과 표준 표기를 찾습니다.", <span key="s" className="flex flex-col gap-1"><Go href={HUB_STANDARDS_PATH}>데이터 표준</Go><Go href={HUB_GLOSSARY_PATH}>용어집</Go></span>],
      ]} />
      <TipBox title="찾는 데이터가 없다면?">낱말을 바꾸거나 짧게 줄여 보세요. 그래도 없으면 등록되지 않은 데이터일 수 있으니 데이터 담당 부서에 문의해 주세요.</TipBox>

      <H2 id="detail">상세 화면에서 볼 것</H2>
      <Items rows={[
        ["개요", "AI 요약 · 설명, 분류, 소유 부서와 담당자, 데이터 소스, 적재 방식 · 주기, 민감도."],
        ["스키마 · DDL", "컬럼 이름 · 타입 · 설명, 기본 키 · 인덱스 · 파티션, 단위 · 산정 기준. 머리글에 마우스를 올리면 뜻이 보입니다."],
        ["표준 용어", "컬럼에 매핑된 표준 용어와 표준 여부."],
        ["품질 · AI-Ready", "품질 규칙 점검 결과와 점수, AI 학습 · 활용 준비 점검 결과."],
        ["샘플", "앞부분 몇 줄(소유자가 허용한 경우, 민감 컬럼은 가려짐)."],
        ["리니지 · 관계", "이 데이터를 만드는 원천과 이 데이터를 쓰는 곳, 다른 데이터셋과 이어지는 컬럼."],
        ["평가 · 의견", "이용자 별점 · 사용 사례, 이 데이터를 쓴 활용 사례, 댓글 · 오류 신고."],
      ]} />

      <H2 id="request">이용 신청</H2>
      <P>
        데이터셋 상세의 <b>이용 신청</b> 단추로 목적 · 수준 · 기간을 적어 신청합니다. 소유자와 결재선이 승인하면 원천 시스템 권한이 열립니다.
        진행 상황은 마이페이지에서 봅니다.
      </P>
      <Items rows={[
        ["이용 신청 안내", "신청 전에 알아 둘 것 — 승인 기준 · 걸리는 시간 · 이용 수준.", <Go key="r" href={`${HUB_REQUESTS_PATH}?tab=access`}>데이터 요청 지원센터</Go>],
        ["내 신청 현황", "제출 · 결재 중 · 승인 · 반려 상태와 결재 의견.", <Go key="m" href={HUB_MY_REQUESTS}>이용 신청 현황</Go>],
        ["보유 이용 권한", "승인되어 쓸 수 있는 데이터와 만료일.", <Go key="g" href={HUB_MY_GRANTS}>보유 이용 권한</Go>],
      ]} />

      <H2 id="report">오류 신고 · 개선 요청</H2>
      <P>
        값이 이상하거나 설명이 틀렸으면 데이터셋 상세 <b>평가 · 의견</b> 탭의 댓글에서 분류를 &lsquo;오류 신고&rsquo; 또는 &lsquo;개선 요청&rsquo;으로 골라 남깁니다.
        데이터 소유자에게 알림이 가고, 처리 상태(접수 · 처리 중 · 해결)가 댓글에 표시됩니다.
      </P>
    </>
  )
}

// ---------------------------------------------------------------------------- 데이터 활용 방법

function UseTab() {
  return (
    <>
      <H2 id="sql">SQL로 조회</H2>
      <P>
        이용 신청이 승인된 데이터셋은 원천 데이터베이스나 분석 플랫폼의 쿼리 도구에서 바로 조회합니다. 접속할 시스템과 테이블 이름은 상세 화면
        개요의 데이터 소스 · 물리 이름에 있고, 열린 권한과 만료일은 <Link href={HUB_MY_GRANTS} className="font-bold text-[#063a74] underline">보유 이용 권한</Link>에서 봅니다.
      </P>
      <TipBox title="컬럼 뜻이 헷갈리면">스키마 탭의 설명 · 단위 · 산정 기준과 표준 용어를 먼저 확인하세요. 같은 이름이라도 데이터셋마다 기준이 다를 수 있습니다.</TipBox>

      <H2 id="api">API 호출</H2>
      <P>
        오픈 API 상세에서 엔드포인트 · 요청 · 응답 형식과 인증 방식을 확인합니다. 권한이 있으면 상세 화면에서 바로 호출해 볼 수 있고(Try-it),
        프로그램에서는 API 키를 요청 헤더에 넣어 부릅니다.
      </P>
      <p className="mb-4 flex flex-wrap gap-5 text-[15px]"><Go href={HUB_APIS_PATH}>API 목록</Go><Go href={HUB_DEV_GUIDE_PATH}>개발자 가이드 — 인증 · 호출 예</Go></p>

      <H2 id="model">AI 모델 쓰기</H2>
      <P>
        MLflow 모델은 MLflow 클라이언트로 불러오고, OCI 모델 허브의 모델은 Argus SDK(<code className="rounded bg-[#f4f5f6] px-1">argus-catalog-sdk</code>)로 파일을 내려받습니다.
        모델 상세의 <b>사용 방법</b>에 그 모델에 맞춘 코드가 있습니다.
      </P>
      <p className="mb-4 text-[15px]"><Go href={`${HUB_DEV_GUIDE_PATH}#sdk`}>SDK 빠른 시작</Go></p>

      <H2 id="share">활용 사례 나누기</H2>
      <P>데이터로 만든 서비스 · 대시보드 · 리포트 · 모델은 활용 사례로 올려 주세요. 쓴 데이터를 함께 적으면 그 데이터 상세에도 사례가 보여 다른 사람이 참고할 수 있습니다.</P>
      <p className="text-[15px]"><Go href={HUB_USE_CASES_PATH}>활용 사례</Go></p>
    </>
  )
}
