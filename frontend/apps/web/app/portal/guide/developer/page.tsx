"use client"

import Link from "next/link"
import { useEffect, useState } from "react"

import { FitCodeViewer } from "@/components/fit-code-viewer"
import { useAuth } from "@/features/auth/auth-context"
import { HubPageHead } from "@/features/hub/hub-page-head"
import { HUB_APIS_PATH, HUB_GUIDE_PATH } from "@/features/hub/menu"

const SECTIONS = [["address", "접속 주소"], ["auth", "인증"], ["rest", "REST API"], ["sdk", "파이썬 SDK"], ["mlflow", "MLflow 클라이언트"]] as const

/** 개발자 가이드 — 프로그램에서 데이터 허브를 쓰는 법: 주소 · 인증 · REST · SDK · MLflow(TODO-UI-005). */
export default function HubDeveloperGuidePage() {
  const { user } = useAuth()
  const [origin, setOrigin] = useState("https://<포털 주소>")
  useEffect(() => setOrigin(window.location.origin), [])
  const me = user?.username ?? "<사용자>"

  const login = `curl -s -X POST "${origin}/api/v1/auth/login" \\
  -H "Content-Type: application/json" \\
  -d '{"username": "${me}", "password": "<비밀번호>"}'
# 응답의 access_token 을 아래 요청의 Authorization 헤더에 넣습니다`

  const rest = `# 데이터 찾기 — 데이터 목록 화면과 같은 검색
curl -s "${origin}/api/v1/hub/search?q=매출&tab=dataset&page_size=5" \\
  -H "Authorization: Bearer $ARGUS_TOKEN"

# 데이터셋 상세(메타데이터) — id 는 상세 화면 주소의 숫자
curl -s "${origin}/api/v1/catalog/datasets/<id>" \\
  -H "Authorization: Bearer $ARGUS_TOKEN"`

  const sdk = `pip install argus-catalog-sdk`
  const sdkUse = `from argus_catalog_sdk import ModelClient

# 프로그램은 API 키, 사람이 쓸 때는 로그인 토큰이나 계정으로
with ModelClient("${origin}", api_key="argus_sk_...") as client:
    # MLflow 등록 모델 목록
    for m in client.list_models(search="수요")["items"]:
        print(m["name"], m.get("max_version_number"))

    # 모델 파일 내려받기(OCI 모델 허브 · MLflow 모두) — 모델 이름, 버전, 받을 폴더
    client.pull("demand-forecast", 1, "./models/demand-forecast")`

  const mlflow = `pip install mlflow

export MLFLOW_UC_OSS_TOKEN=<access_token>   # 로그인 응답의 access_token`
  const mlflowUse = `import mlflow

mlflow.set_registry_uri("uc:${origin}")
model = mlflow.pyfunc.load_model("models:/<모델 이름>/<버전>")
print(model.predict(input_df))`

  return (
    <HubPageHead trail={["이용안내", "개발자 가이드"]} title="개발자 가이드">
      <div className="mx-auto grid max-w-[1200px] gap-10 pb-6 lg:grid-cols-[200px_1fr]">
        <nav aria-label="목차" className="lg:sticky lg:top-24 lg:self-start">
          <ol className="flex flex-wrap gap-2 lg:flex-col lg:gap-1">
            {SECTIONS.map(([id, label], i) => (
              <li key={id}><a href={`#${id}`} className="block rounded-md px-3 py-1.5 text-[15px] text-[#33363d] hover:bg-[#f4f5f6]">{i + 1}. {label}</a></li>
            ))}
          </ol>
        </nav>

        <div className="min-w-0">
          <p className="mb-8 rounded-lg bg-[#f4f5f6] px-6 py-5 text-[15px] leading-relaxed text-[#33363d]">
            스크립트 · 파이프라인 · 노트북에서 포털의 메타데이터를 읽고 AI 모델을 내려받는 방법입니다. 화면으로 쓰는 법은
            {" "}<Link href={HUB_GUIDE_PATH} className="font-bold text-[#063a74] underline">이용가이드</Link>를 보세요.
            실제 데이터 조회는 이용 신청이 승인된 뒤 원천 시스템에서 합니다.
          </p>

          <Section id="address" title="1. 접속 주소">
            <p>포털 주소를 그대로 씁니다. <code className="rounded bg-[#f4f5f6] px-1">/api/v1</code> 과 MLflow 호환 경로
              <code className="mx-1 rounded bg-[#f4f5f6] px-1">/api/2.1</code>은 포털 서버가 카탈로그 서버로 넘겨 줍니다.</p>
            <FitCodeViewer text={origin} language="plaintext" />
          </Section>

          <Section id="auth" title="2. 인증">
            <p>모든 호출에 인증이 필요합니다(없으면 401). 쓰는 주체에 따라 둘 중 하나를 씁니다.</p>
            <ul className="mb-4 list-disc pl-5">
              <li><b>사람이 잠깐 쓸 때</b> — 내 계정으로 로그인해 받은 토큰(<code>access_token</code>). 일정 시간이 지나면 만료됩니다.</li>
              <li><b>프로그램 · 파이프라인</b> — API 키(<code>argus_sk_…</code>). 관리자가 관리 콘솔 설정 › API 키에서 발급하므로, 쓸 곳과 필요한 범위를 적어 관리자에게 요청하세요.</li>
            </ul>
            <p>두 가지 모두 <code className="rounded bg-[#f4f5f6] px-1">Authorization: Bearer &lt;토큰 또는 키&gt;</code> 헤더로 보냅니다. 권한은 그 계정 · 키의 역할을 따릅니다.</p>
            <FitCodeViewer text={login} language="shell" />
          </Section>

          <Section id="rest" title="3. REST API">
            <p>화면이 쓰는 API를 그대로 부를 수 있습니다. 자주 쓰는 것은 검색과 데이터셋 상세입니다.</p>
            <FitCodeViewer text={rest} language="shell" />
            <p className="mt-3">사내 오픈 API(업무 시스템이 제공하는 API)는 <Link href={HUB_APIS_PATH} className="font-bold text-[#063a74] underline">API 목록</Link>의
              각 상세에서 스펙 원문을 내려받고 호출 예를 확인하세요.</p>
          </Section>

          <Section id="sdk" title="4. 파이썬 SDK">
            <p>Argus SDK는 모델 저장소를 다룹니다 — 모델 목록 조회, 파일 내려받기(<code>pull</code>) · 올리기(<code>push</code>), Hugging Face 가져오기.</p>
            <FitCodeViewer text={sdk} language="shell" />
            <FitCodeViewer text={sdkUse} language="python" />
            <p className="mt-3 text-[14px] text-[#464c53]">인자를 빼면 환경 변수 <code>ARGUS_CATALOG_API_KEY</code> 를 읽습니다. 모델을 올리거나 지우는 것은 그 모델의 소유자 · 관리자만 할 수 있습니다.</p>
          </Section>

          <Section id="mlflow" title="5. MLflow 클라이언트">
            <p>MLflow로 학습 · 등록한 모델은 MLflow 클라이언트로 그대로 불러옵니다(Unity Catalog 호환). 모델 상세의 <b>사용 방법</b>에 그 모델 이름 · 버전이 채워진 코드가 있습니다.</p>
            <FitCodeViewer text={mlflow} language="shell" />
            <FitCodeViewer text={mlflowUse} language="python" />
          </Section>
        </div>
      </div>
    </HubPageHead>
  )
}

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section id={id} className="mb-12 scroll-mt-24 text-[16px] leading-relaxed text-[#33363d] [&_p]:mb-3">
      <h2 className="mb-4 text-[24px] font-extrabold text-[#1e2124]">{title}</h2>
      <div className="flex flex-col gap-3">{children}</div>
    </section>
  )
}
