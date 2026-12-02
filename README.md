# Argus Catalog

[![CI](https://github.com/DataDynamics-OSS/argus-catalog/actions/workflows/ci.yml/badge.svg)](https://github.com/DataDynamics-OSS/argus-catalog/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)
[![Community](https://img.shields.io/badge/community-Facebook%20Group-1877F2.svg?logo=facebook&logoColor=white)](https://www.facebook.com/groups/1171954241854408/)

**Argus Catalog** 는 회사 안에 흩어진 데이터·ML 모델·API·AI 에이전트를 **한 곳에서 찾고, 이해하고, 관리하는**
오픈소스 메타데이터 플랫폼입니다. 데이터 카탈로그와 MLflow 호환 모델 레지스트리를 한 제품으로 묶었고,
인터넷이 차단된 **폐쇄망(에어갭)** 에서도 그대로 동작합니다.

- **찾기** — 이름·설명·의미로 검색(키워드 + 임베딩 시맨틱 검색), 분류 체계·태그·용어집으로 탐색
- **이해하기** — 스키마·DDL·샘플·리니지·ER 다이어그램·데이터 품질 점수를 한 화면에서
- **관리하기** — 소유자·표준·변경 관리(결재)·메뉴/기능 권한·알림
- **모델과 AI 자산까지** — MLflow·OCI 모델, OpenAPI, AI Agent, MCP Server 를 같은 카탈로그에서
- **쓰기** — 데이터를 찾아 쓰는 사람을 위한 **사용자 포털**에서 이용 신청 · 결재 · 데이터 요청 · 오류 신고까지

<p align="center">
  <img src=".github/images/dataset.png" width="720" alt="관리 콘솔 데이터셋 상세 — URN, 분류 체계·용어집·태그·소유자·품질 점수 등 메타데이터">
  <br><sub>관리 콘솔 데이터셋 상세 — 분류·용어집·태그·소유자·품질 점수를 한 화면에서</sub>
</p>

<p align="center">
  <img src=".github/images/pyspark.png" width="720" alt="데이터셋 상세의 PySpark 탭 — 원천 DB 에서 S3 데이터레이크로 옮기는 코드 자동 생성">
  <br><sub>PySpark 탭 — 원천 테이블을 데이터레이크로 옮기는 적재 코드를 자동으로 만들어 줍니다</sub>
</p>

## 5분 만에 띄워 보기

Docker 만 있으면 됩니다. 저장소 루트에서:

```bash
docker compose -f deploy/docker-compose.yml up -d --build
```

| 접속 | 주소 |
|------|------|
| 웹 화면 | http://localhost:3000 |
| API 문서 (Swagger) | http://localhost:4600/docs |

처음 로그인은 `admin` / `admin` 입니다. 로그인하면 **비밀번호 변경 화면**이 먼저 나오니 새 비밀번호로 바꾸세요.
그다음 *데이터 카탈로그 → 데이터 소스* 에서 사내 DB 를 등록하고 메타데이터를 동기화하면 데이터셋이 채워집니다.
샘플 데이터(Sakila)와 다른 구성은 [`deploy/README.md`](deploy/README.md) 를 참고하세요.

화면은 두 가지입니다. 관리자는 로그인하면 **관리 콘솔**(`/console`)로, 그 밖의 사용자는 **사용자 포털**(`/portal`)로 들어갑니다.
두 화면은 같은 계정 · 같은 데이터를 쓰고 머리의 링크로 오갑니다.

> 기본 계정·비밀번호는 로컬 데모용입니다. 운영에 올리기 전에 [운영 환경 보안 설정](#운영-환경-보안-설정-️)을 꼭 확인하세요.

## 무엇을 할 수 있나요

기능을 대분류 → 중분류 → 소분류(세부 기능)로 정리했습니다.

| 대분류 | 중분류 | 소분류 |
|--------|--------|--------|
| **데이터 카탈로그** | 카탈로그 | 데이터 소스와 함께 생기는 카탈로그 · 직접 등록 카탈로그(데이터 소스 없이 만들고 시스템 · 소관기관 지정) · 수집(SYNC) · 조회 엔진(QUERY) 연결 |
| | 데이터 소스 | 조직 → 시스템 → 데이터 소스 트리 · 12종 데이터 소스(MySQL·PostgreSQL·Oracle·SQL Server·Hive·Impala·Trino·StarRocks·Greenplum·Kudu·Iceberg REST·Iceberg Hadoop) 등록 · 식별자(데이터셋 URN 범위) 지정 · 연결 테스트 · 메타데이터 동기화 · 데이터 소스 전체 ER 다이어그램 · 삭제 전 영향 확인 |
| | 데이터셋 | 목록 · 검색 · 필터(표 · 카드 보기) · 개요 · 스키마 · DDL · 샘플 데이터 · 스키마 편집과 변경 이력 · 컬럼 단위 · 산정기준(데이터 사전) · 수동 데이터셋 직접 등록과 원천 매핑(겹침 · 스키마 확인, 원천 스키마 가져오기) · 엑셀로 데이터셋 · 컬럼 일괄 등록 · URN(`urn:argus:dataset:{카탈로그 키}:{경로}`) · 확장 메타데이터(민감도 · 보존 · 규제 태그 등) · 소유자 · 태그 · 용어 연결 · 커스텀 속성 · 댓글 |
| | 리니지 · 관계 | 리니지 그래프(컬럼 매핑 · 파이프라인) · 조인 관계 그래프 · ER 다이어그램(FK) · 쿼리 수집기(Hive·Impala·Trino·StarRocks) 기반 관계 분석 |
| | 분류 체계 | 분류체계 · 분류 트리(드래그 정렬) · 데이터셋 매핑 · 데이터셋 여러 개를 분류로 끌어 놓기(이동 · 복사) · 분류에서 바로 데이터셋 등록 · 분류별 / 미분류 데이터셋 |
| | 검색 | 통합 검색(데이터셋 · 용어 · AI Agent · API · MCP) · 키워드 + 임베딩 시맨틱(하이브리드) 검색 · 임베딩 재계산 |
| | 스키마 · 적재 코드 | Avro 스키마(편집 · 외부 조회 API) · Confluent 호환 스키마 레지스트리 · 적재 코드 자동 생성(PySpark · Kestra · Airflow) |
| | 대시보드 | 핵심 지표 카드 · 데이터 소스 유형 · 환경별 분포 · 신규 데이터셋 추이 · 최근 데이터셋 |
| **사용자 포털** | 데이터 찾기 | 포털 홈(검색 · 최신 데이터 & API & AI · 공지 · 활용 사례 · 자산 통계) · 데이터 목록 · 통합 검색 · 분류별 둘러보기 · API 목록 · 데이터 표준 · 용어집 · AI 모델 · 에이전트 · MCP 서버 · 휴대폰 화면 |
| | 데이터셋 상세 | 기본 정보 · 스키마 · 품질 · AI-Ready · 샘플 데이터 · 연결 · 평가 · 이력 · 관심 데이터 · 오류 신고 |
| | 데이터 요청 지원센터 | 이용(접근 권한) 신청 — 수준 · 범위 · 기간, 민감도별 순차 결재(소유자 · 스튜어드 · 관리자), 이행 · 연장 · 회수 · 데이터 제공 요청 · 오류 신고 · 개선 요청 |
| | 마이페이지 | 관심 데이터 · 이용 신청 현황 · 보유 이용 권한 · 내 요청 · 신고 · 알림 · 회원 정보 |
| | 내 데이터 관리 | 데이터 소유자 · 결재자용 — 받은 이용 신청 결재 · 이행 · 회수 확인 · 권한 보유자 · 받은 오류 신고 · 요청 · 변경 요청 결재 · 내가 소유한 데이터(품질 · AI-Ready · 이용자 수) |
| | 정보공유 · 이용안내 | 공지사항(상단 고정 · 중요 공지 알림) · 활용 사례 · 자주 묻는 질문 · 이용가이드 · 개발자 가이드, 관리 콘솔의 포털 운영(게시 · 숨김 · 고정 · 일괄 정리 · FAQ 순서) |
| **데이터 품질** | 프로파일링 | 컬럼 통계(행 수 · NULL · 고유값 · 최소/최대 · 최빈값) — 품질 워커가 수집 |
| | 품질 규칙 | 필수값 · 중복 · 여러 컬럼 키 고유값 · 범위 · 허용 값(표준 코드 그룹 참조) · 값 분포 다양성 · 정규식 · 날짜 형식 · 글자 깨짐 · 공백 · 더미 값 · 연속성 · 컬럼 간 비교 · 논리관계 · 참조관계 · 최신성 · Trino 함수 · 커스텀 SQL / Python · 규칙 추천 · 진단 쿼리 보기 |
| | 정밀 진단 | 품질 워커의 전수 진단 — Trino 경로 또는 원천 직접(PostgreSQL · MySQL · Oracle · SQL Server) · 위반 샘플 · 실행 현황 · 취소 · 다시 실행 |
| | 품질 지표 | 공공데이터 품질관리 지침 진단 기준 16개 · AI-Ready 품질 지표(완전성 · 일관성 · 적시성 · 유효성 등) · 기본 지표 · 컬럼 할당 |
| | 품질 진단 작업 | 데이터셋 · 지표 단위 작업 · 주기 실행(매시간 · 매일 · 매주 · 매월) · 프로파일 함께 수집 · 작업 이력 |
| | 리포트 · 점수 | 오류율 · 진단 기준별 · 지표별 · 규칙별 리포트 · 엑셀 · PDF 내려받기 · 품질 점수와 추이 · 업스트림 품질 경고 |
| **AI-Ready 공공데이터** | AI 활용 메타데이터 | 행정안전부 「공공데이터의 인공지능 친화적 관리 가이드라인」 항목(제공기관 · 라이선스 · 허용 용도 · 시간 · 공간 범위 · 편향 · 한계 · 사회적 영향 · 리스크 완화 · 개인정보 조치 등) · 기관 기본값 · 데이터 버전 이력 |
| | AI-Ready 점검 | 부록 4 체크리스트 자동 판정 · 수동 판정 · 필수 / 권장 충족률 · 전체 데이터셋 점검 목록 |
| | 배포 · 내보내기 | 배포본(접근 주소 · 형식 · 체크섬 · 순서) · DCAT · Croissant 1.0 · 데이터 카드(Markdown) · 외부 공개 주소 설정 |
| | 이용자 피드백 | 오류 신고 · 개선 요청 접수 · 처리 기한 · 처리 상태(처리 중 · 해결 · 소명) · 오류 신고 처리 화면(내 데이터셋 · 내가 낸 신고) · 신고 처리 결과 알림 |
| | AI-Ready 알림 · 초안 | 최소 요건 미충족 · 신고 접수 · 처리 기한 알림 · LLM 초안(편향 · 한계 · 관련법령 · 개인정보 보호조치 · 허용 이용 유형, 근거 표시) |
| **거버넌스** | 데이터 표준 | 표준 사전 · 단어 · 도메인 · 용어(형태소 분석으로 영문명 · 물리명 자동) · 코드 그룹 · 코드 값 · 준수율 · 데이터셋 표준 매핑 |
| | 용어집 · 태그 | 용어집 분류 트리 · 용어 · 데이터셋 연결 · 태그(색상 · 사용처) |
| | 변경 관리 | 변경 요청(스키마 변경 · 유형 · 우선순위) · 영향 분석(다운스트림 · 소비자) · 순차 결재(승인 · 반려 · 위임) · 예약 적용 · 소비자 통지 · 내 결재함 |
| | 알림 | 알림 규칙(범위 · 트리거: 스키마 변경 · 컬럼 감시 · 품질 실패 · 수집 실패 · AI-Ready · 신고 처리 결과) · 채널(화면 · Webhook · 이메일 · Slack/Mattermost) · 헤더 알림 벨 |
| **API · AI 자산** | API 카탈로그 | OpenAPI 3 / Swagger 2 스펙 등록 · 수동 등록(GraphQL · gRPC · SOAP · Webhook · 이벤트) · 버전 비교(Breaking 경고) · 린팅 · 시험 호출 · 사용량 · 즐겨찾기 · 리니지 · 자격증명 암호화 보관 |
| | AI Agent | 에이전트 등록 · 버전 · 상태 이력 · 평가와 평판 점수 · 에이전트 카드(A2A) · 정의 파일 일괄 반영 · 미등록 에이전트 발견 · 실행 계층 연동(정책 번들 · 훅 이벤트) |
| | MCP Server | 서버 정의 · 배포 · 도구 수집(manifest · MCP 프로토콜) · 승인 정책 · 정책 번들 배포 · 감사 이벤트 · 통제 현황 · 보안 finding |
| **ML 모델** | MLflow 모델 | MLflow 호환 모델 레지스트리(Unity Catalog 호환 REST) · 버전 · Stage · 성능 비교 · 모델 카드 · 리니지 · 아티팩트 업로드 / 다운로드 |
| | OCI 모델 허브 | HuggingFace 가져오기 · 수동 푸시 · README · 태그 · 리니지 · MLflow 모델 연결 · 에어갭 반입 |
| | 파일 · SDK | MLflow · OCI 모델 파일 브라우저 · Python SDK · `argus-model` CLI(반입 · 조회 · 정의 파일) |
| **AI** | 메타데이터 생성 | LLM(OpenAI · Anthropic · Ollama)으로 요약 · 설명 · 컬럼 설명 · 태그 · PII 감지 · 미리보기 후 적용 · 일괄 생성 |
| | AI 어시스턴트 | 대화형 질의 · 카탈로그 도구(검색 · 스키마 · ER · 품질 · 리니지 · 용어 · 표준 준수 · SQL 검증) · 사용자 권한 그대로 조회 |
| **페더레이션** | 인스턴스 연합 | 인스턴스 등록(HARVEST · HYBRID · LIVE) · 가져오기(증분 · 전체) · 상태 점검 |
| | 탐색 · 승격 | 통합 검색 · 탐색 · 원격 데이터셋 상세(스키마 · 샘플 · DDL · 리니지 · 배포본) · 로컬로 가져오기 · 노출 정책 · 관측(서킷 브레이커) |
| **운영 · 보안** | 인증 · 사용자 | 로컬 · Keycloak(OIDC) 인증 · 비밀번호 정책 · 로그인 잠금 · API 키(역할 · 범위 · 만료) · 사용자 관리 · LDAP 사용자 동기화 |
| | 권한 | 메뉴 · 기능 권한(역할별) · 사용자 정의 역할 · 메뉴 보기 전용 · 관리 기능 위임 · 권한 거부 감사 |
| | 배포 · 확장 | 프로세스 역할 분리(API · 워커) · API 다중 워커 · 백그라운드 작업 잠금(여러 대 운영) · 폐쇄망 설치 묶음(tar.gz · RPM) |
| | 설정 · 감사 | 오브젝트 스토리지 · 임베딩 · LLM · 이메일 · 알림 채널 · CORS · 외부 API 캐시 · 설정 값 출처 · 설정 변경 이력 · 감사 로그 화면(사용자 · 설정 · 권한 · 운영 — 범주 · 작업자 · 기간, 보기 권한 위임) |

화면별 사용법은 사용자 매뉴얼([`docs/`](docs), Antora)에 정리돼 있습니다.
모델 반입·조회는 Python SDK 와 `argus-model` CLI([`sdk/`](sdk))로도 할 수 있습니다.

## 관리 콘솔 둘러보기

<table>
  <tr>
    <td align="center" width="50%">
      <img src=".github/images/dashboard.png" alt="대시보드 — 데이터셋·데이터 소스·태그·용어집 현황과 신규 데이터셋 추이"><br>
      <sub><b>대시보드</b> — 데이터셋·데이터 소스·태그·용어집 현황과 신규 데이터셋 추이</sub>
    </td>
    <td align="center" width="50%">
      <img src=".github/images/search-hybrid.png" alt="통합 검색 — 키워드 + 임베딩 시맨틱(하이브리드) 검색 — 데이터셋·용어·API·에이전트를 한 번에"><br>
      <sub><b>통합 검색</b> — 키워드 + 임베딩 시맨틱(하이브리드) 검색 — 데이터셋·용어·API·에이전트를 한 번에</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src=".github/images/lineage.png" alt="리니지 — 테이블 간 데이터 흐름과 쿼리 기반 관계를 그래프로"><br>
      <sub><b>리니지</b> — 테이블 간 데이터 흐름과 쿼리 기반 관계를 그래프로</sub>
    </td>
    <td align="center" width="50%">
      <img src=".github/images/quality-report.png" alt="데이터 품질 리포트 — 품질 점수·오류율, 관리지침 진단 영역·기준·규칙별 결과, PDF·엑셀 내려받기"><br>
      <sub><b>데이터 품질 리포트</b> — 품질 점수·오류율, 관리지침 진단 영역·기준·규칙별 결과, PDF·엑셀 내려받기</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src=".github/images/ai-ready.png" alt="AI-Ready 점검 — 공공데이터 AI 친화 가이드라인 체크리스트 자동 판정과 충족률"><br>
      <sub><b>AI-Ready 점검</b> — 공공데이터 AI 친화 가이드라인 체크리스트 자동 판정과 충족률</sub>
    </td>
    <td align="center" width="50%">
      <img src=".github/images/ai-column-description.png" alt="AI 메타데이터 생성 — LLM 이 만든 컬럼 설명을 미리 보고 골라 적용"><br>
      <sub><b>AI 메타데이터 생성</b> — LLM 이 만든 컬럼 설명을 미리 보고 골라 적용</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src=".github/images/taxonomy-drag.png" alt="분류 체계 — 데이터셋 여러 개를 골라 분류로 끌어 놓기(이동 · Ctrl 복사)"><br>
      <sub><b>분류 체계</b> — 데이터셋 여러 개를 골라 분류로 끌어 놓기(이동 · Ctrl 복사)</sub>
    </td>
    <td align="center" width="50%">
      <img src=".github/images/api-catalog.png" alt="API 카탈로그 — OpenAPI·GraphQL·Webhook 등 API 를 카드로 탐색, 상태·버전·엔드포인트 수"><br>
      <sub><b>API 카탈로그</b> — OpenAPI·GraphQL·Webhook 등 API 를 카드로 탐색, 상태·버전·엔드포인트 수</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src=".github/images/ai-agents.png" alt="AI Agent 카탈로그 — 에이전트 목록·위험 등급·정보 완성도와 거버넌스 지표"><br>
      <sub><b>AI Agent 카탈로그</b> — 에이전트 목록·위험 등급·정보 완성도와 거버넌스 지표</sub>
    </td>
    <td align="center" width="50%">
      <img src=".github/images/ai-assistant.png" alt="AI 어시스턴트 — 카탈로그를 대화로 조회 — SQL 검증으로 조회 쿼리만 허용"><br>
      <sub><b>AI 어시스턴트</b> — 카탈로그를 대화로 조회 — SQL 검증으로 조회 쿼리만 허용</sub>
    </td>
  </tr>
</table>

## 사용자 포털 둘러보기

데이터를 찾아 쓰기만 하는 사람은 **사용자 포털**(`/portal`)을 씁니다. 사용법은 매뉴얼의 *사용자 포털* 장에 있습니다.

<table>
  <tr>
    <td align="center" width="50%">
      <img src=".github/images/portal-home.png" alt="사용자 포털 홈 — 검색과 최신 데이터 · API · AI 모델 · 에이전트 · MCP 서버"><br>
      <sub><b>포털 홈</b> — 검색 한 줄과 최신 데이터 · API · AI 모델 · 에이전트 · MCP 서버</sub>
    </td>
    <td align="center" width="50%">
      <img src=".github/images/portal-megamenu.png" alt="전체 메뉴 — 데이터 찾기 · AI 모델·에이전트 · 데이터 요청 지원센터 · 정보공유 · 이용안내"><br>
      <sub><b>전체 메뉴</b> — 데이터 찾기 · AI 모델·에이전트 · 데이터 요청 지원센터 · 정보공유 · 이용안내</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src=".github/images/portal-dataset-detail.png" alt="포털 데이터셋 상세 — 요약, 이용 신청, 관심 데이터, 오류 신고와 기본 정보 · 스키마 · 품질 탭"><br>
      <sub><b>데이터셋 상세</b> — 이용 신청 · 관심 데이터 · 오류 신고, 스키마 · 품질 · AI-Ready · 샘플</sub>
    </td>
    <td align="center" width="50%">
      <img src=".github/images/portal-request-center.png" alt="데이터 요청 지원센터 — 데이터 제공 요청 · 이용(접근 권한) 신청 · 오류 신고 · 개선 요청"><br>
      <sub><b>데이터 요청 지원센터</b> — 데이터 제공 요청 · 이용(접근 권한) 신청 · 오류 신고 · 개선 요청</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src=".github/images/portal-my-home.png" alt="마이페이지 — 관심 데이터 · 이용 신청 진행 · 보유 이용 권한 · 요청과 알림"><br>
      <sub><b>마이페이지</b> — 관심 데이터 · 이용 신청 진행 · 보유 이용 권한 · 알림</sub>
    </td>
    <td align="center" width="50%">
      <img src=".github/images/portal-my-data-home.png" alt="내 데이터 관리 — 데이터 소유자의 결재함 · 소유한 데이터 · 받은 오류 신고"><br>
      <sub><b>내 데이터 관리</b> — 데이터 소유자가 결재 · 오류 신고 · 소유 데이터를 포털에서 바로 처리</sub>
    </td>
  </tr>
</table>

## 성능 시험

AI 에이전트 대량 접속과 AI · API 카탈로그 대용량 데이터를 가정해 측정한 결과입니다(2026-11-30 \~ 12-03).

- **조건** — PostgreSQL 16 · 백엔드 · 부하기를 **같은 2코어**에 묶어 "작은 서버 한 대"를 재현했습니다(다중 프로세스 비교만 8코어도).
  사양이 작은 조건이라 더 큰 서버에서는 수치가 올라갑니다. 시나리오당 20초, 폐루프, API 키 인증. 단위는 초당 요청 수(rps)와 p95 응답 시간입니다.
- **스크립트** — [`tools/loadtest/`](tools/loadtest) 로 같은 시험을 실행해 볼 수 있습니다(운영 DB 에는 실행하지 마세요).
- **장비** — 모든 시험은 장비 한 대에서 코어를 나눠 실행했습니다: Intel Xeon Silver 4216 2.1GHz × 2(물리 32코어 · 64스레드), 메모리 376GB,
  SATA SSD(Samsung 870 EVO 1TB). 아래에서 "코어"는 서로 다른 물리 코어의 스레드 하나씩입니다. 다른 작업과 함께 쓰는 장비입니다.

**시험별 PostgreSQL 사양** — 모든 시험이 PostgreSQL 16(`pgvector/pgvector:pg16` 컨테이너) 한 대를 씁니다

| 시험 | PostgreSQL 코어 | 메모리 상한 | `max_connections` | 그 밖의 설정 | 저장 장치 |
|---|---|---|---|---|---|
| AI 에이전트 연동 API · AI · API 카탈로그 (11-30) | 백엔드 · 부하기와 **같은 2코어** (프로세스 비교의 8코어 행은 같은 8코어) | 기록 없음 | 기록 없음 | 기록 없음 | SATA SSD |
| 멀티유저 × 멀티 에이전트, 한 대를 키움 (12-02) | 백엔드와 **같은 2 · 4 · 8 · 16코어** | 4 · 8 · 16 · 32GB | 180 · 260 · 420 · 740 (API 프로세스 × 40 + 100) | 이미지 기본값 (`shared_buffers` 128MB, `synchronous_commit` on) | SATA SSD |
| 멀티유저 × 멀티 에이전트, 노드를 늘림 (12-03) | API 노드와 **분리한 4코어** — 모든 노드가 이 한 대를 함께 씀 | 16GB | 180 · 260 · 420 · 740 (API 프로세스 × 40 + 100) | 이미지 기본값 (`shared_buffers` 128MB, `synchronous_commit` on) | SATA SSD |

PostgreSQL 은 따로 튜닝하지 않았습니다. 메모리 상한은 컨테이너에 건 값이고, 연결 수 말고는 설정을 바꾸지 않았습니다.

**AI 에이전트 연동 API** — 에이전트 6개, 호출 기록 최대 100만 건 누적

| 시나리오 | 처리량 · p95 |
|---|---|
| 정책 받기 동시 10 | 662 rps · 0.018초 |
| 정책 받기 동시 200 | 475 rps · 1.57초 |
| 호출 기록 수집 동시 10 · 누적 0건 | 187 rps · 0.066초 |
| 호출 기록 수집 동시 10 · 누적 100만 건 | 188 rps · 0.065초 |
| 수집 중 정책 받기(누적 100만 건 수집 2 + 정책 10) | 514 rps · 0.024초 |
| 미터링 조회 · 누적 100만 건 | 141 rps · 0.017초 |
| 묶음 수집 100건 × 동시 4 | 약 9,800건/초 · 0.055초 |

<p align="center">
  <img src=".github/images/perf-agent-api.svg" width="820" alt="AI 에이전트 연동 API 시나리오별 처리량 — 정책 받기 동시 10 662 rps, 호출 기록 수집 187~188 rps, 미터링 조회 141 rps">
</p>

호출 기록이 0건이든 100만 건이든 수집 속도가 같습니다(일 단위 누적 표). 프로세스를 늘리면 그만큼 처리량이 늘어납니다
(`--role api --workers N` + `--role worker`):

| 코어 | API 프로세스 | 정책 받기 동시 200 | 호출 기록 수집 동시 50 |
|---|---:|---|---|
| 2 | 1 | 425 rps · 1.99초 | 158 rps · 0.60초 |
| 2 | 2 | 726 rps · 0.88초 | 267 rps · 0.45초 |
| 8 | 4 | **1,755 rps · 0.39초** | **639 rps · 0.19초** |

<p align="center">
  <img src=".github/images/perf-agent-procs.svg" width="820" alt="API 프로세스를 늘렸을 때 처리량 — 2코어 1프로세스 425 · 158 rps, 2코어 2프로세스 726 · 267 rps, 8코어 4프로세스 1,755 · 639 rps">
</p>

**AI · API 카탈로그** — MCP 감사 이벤트 100만 건, 에이전트 300개, MLflow 모델 300개 · 다운로드 로그 100만 건, OpenAPI 명세 2.4MB(경로 1,500개)

| 시나리오 | 처리량 · p95 |
|---|---|
| MCP 정책 번들 받기(ETag) 동시 20 | 428 rps · 0.054초 |
| MCP 감사 이벤트 수집 200건 × 동시 4 | 6,120건/초 · 0.19초 |
| MCP 통제 현황 동시 2 | 68 rps · 0.039초 |
| MCP 감사 이벤트 목록 동시 2 | 187 rps · 0.015초 |
| MLflow 모델 목록 동시 10 | 89.5 rps · 0.43초 |
| AI Agent 목록 동시 10 | 101 rps · 0.12초 |
| AI Agent 통계 동시 4 | 128 rps · 0.039초 |
| API 린트(2.4MB 명세) 동시 2 | 24.4 rps · 0.11초 |
| API 상세(2.4MB 명세) 동시 4 | 6.7 rps · 0.84초 |

<p align="center">
  <img src=".github/images/perf-catalog-api.svg" width="820" alt="AI · API 카탈로그 시나리오별 처리량 — MCP 정책 번들 428 rps 부터 API 상세 6.7 rps 까지">
</p>

MariaDB 11.4 에서도 같은 데이터로 모든 시나리오가 오류 없이 도는 것을 확인했습니다. 큰 명세의 API 상세와 MLflow 모델 통계(다운로드 차트)는
아직 응답 크기 · 로그 양에 비례해 느려지며 다음 개선 대상입니다.

**멀티유저 × 멀티 에이전트 부하** — 사용자가 여러 턴으로 대화하고, 턴마다 에이전트 여러 개가 도구를 부르는 상황(2026-12-02 \~ 12-03)

턴 하나가 훅 이벤트 · 호출 기록 약 29건을 따로따로 보내고, 런타임 1,000개가 30초마다 정책을 받으며, 10초마다 정책이 바뀌는 부하입니다.
에이전트 500개, 설정은 기본값, 부하기는 서버와 다른 코어에 뒀습니다.
"용량"은 텔레메트리 실패율 0.1% 미만 · 훅 수집 p95 200ms 미만 · 턴당 수집 대기 p95 1초 미만 · 정책 받기 p95 200ms 미만을 모두 지키는 가장 높은 부하입니다.

*한 대를 키울 때 (scale up)* — 서버와 PostgreSQL 16 을 **같은 코어 묶음**에 둔 한 대. API 프로세스 수 = 코어 수.
PostgreSQL 메모리 상한 4 · 8 · 16 · 32GB, 나머지는 이미지 기본값입니다.

| 서버 · DB 코어 | API 프로세스 | 1.0.1 용량 | 1.0.2 용량 | 1.0.2 용량 점의 훅 수집 p95 · 서버 CPU | 포화 때 저장되는 텔레메트리 (1.0.1 → 1.0.2) |
|---|---:|---|---|---|---|
| 2 | 2 | 7.5턴/초 | **12.5턴/초** | 0.03초 · 69\~70% | 약 340 → 480건/초 |
| 4 | 4 | 20턴/초 | **35턴/초** | 0.04\~0.05초 · 78\~82% | 약 625 → 1,050건/초 |
| 8 | 8 | 40턴/초 | **70턴/초** | 0.03\~0.04초 · 80\~83% | 약 1,350 → 1,850건/초 |
| 16 | 16 | 80턴/초 | **120턴/초** | 0.03\~0.04초 · 77\~79% | 약 2,500 → 3,590건/초 |

<p align="center">
  <img src=".github/images/perf-capacity-cores.svg" width="820" alt="사양별 용량 — 2 · 4 · 8 · 16코어에서 1.0.1 은 7.5 · 20 · 40 · 80턴/초, 1.0.2 는 12.5 · 35 · 70 · 120턴/초">
</p>

1.0.2 는 수집 요청마다 하던 에이전트 조회를 줄이고 호출 많은 경로를 먼저 찾게 해 용량이 1.5\~1.75배가 됐습니다. 4 · 8코어는 코어 수에 비례합니다
(코어당 8.75턴/초). 16코어는 140턴/초가 한 번 통과, 한 번 초과여서 120으로 표기했습니다. 한계는 모든 사양에서 서버 CPU 였습니다.
2코어는 경계가 넓어 용량 근처에서는 측정마다 판정이 달라집니다. 1.0.1 값은 하루 먼저 측정한 것이고(4코어만 같은 날 다시 측정해 확인), 4코어는 다른 코어 묶음에서 측정했습니다.

*밀려드는 과부하* — 응답과 무관하게 계속 들어오는 워크플로 부하. 서버와 PostgreSQL 16 을 같은 4코어에(메모리 상한 8GB):

| 부하 | 버전 | 500 오류 | 연결 끊김 | 503 거절 | 훅 수집 p95 | 정책 받기 p95 | 정책 받기 실패 | 저장/초 |
|---|---|---:|---:|---:|---|---|---:|---:|
| 40워크플로/초 | 1.0.0 | 10,792 | 7,955 | 0 | 27초 | 43초 | 172 | 586 |
| 40워크플로/초 | 1.0.1 | 0 | 0 | 57,575 | 2.8초 | 1.1초 | 0 | 456 |
| 40워크플로/초 | 1.0.2 | **0** | **0** | **0** | **1.1초** | **0.43초** | **0** | **1,048** |
| 60워크플로/초 | 1.0.1 | 0 | 0 | 117,740 | 2.8초 | 1.2초 | 0 | 336 |
| 60워크플로/초 | 1.0.2 | 0 | 0 | 59,290 | 2.3초 | 0.48초 | 0 | **963** |
| 80워크플로/초 | 1.0.2 | 0 | 0 | 117,295 | 2.3초 | 0.55초 | 0 | **867** |

<p align="center">
  <img src=".github/images/perf-overload-versions.svg" width="820" alt="4코어 40워크플로/초 과부하에서 버전별 동작 — 500 오류와 연결 끊김 18,747 · 0 · 0건, 정책 받기 p95 43 · 1.1 · 0.43초, 저장 586 · 456 · 1,048건/초">
</p>

<p align="center">
  <img src=".github/images/perf-overload-stored.svg" width="820" alt="4코어에서 과부하가 커질 때 저장되는 텔레메트리 — 40 · 60 · 80워크플로/초에서 1.0.1 은 546 · 336건/초, 1.0.2 는 1,048 · 963 · 867건/초">
</p>

1.0.1 부터 넘친 수집 요청을 503 + `Retry-After` 로 거절하고 정책 받기는 계속 응답합니다(500 오류 · 연결 끊김 0건). 1.0.2 는 넘친 요청을 로그인 확인보다
앞에서 돌려보내 거절에 쓰던 CPU 를 저장에 씁니다 — 부하가 용량의 두 배를 넘어도 저장량이 최대치의 8\~9할을 지킵니다.
표의 1.0.0 · 1.0.1 40워크플로/초 행은 사양별 시험 때, 나머지는 하루 뒤 다른 코어 묶음에서 측정한 값입니다(그날 1.0.1 의 40워크플로/초는 546건/초 — 두 번째 차트는 이 값).
8 · 16코어의 과부하 동작도 같습니다(16코어 320워크플로/초: 500 오류 · 끊김 · 정책 받기 실패 0건, 저장 2,920건/초).

*노드를 늘릴 때 (scale out)* — 2코어 · API 2프로세스짜리 노드를 1 · 2 · 4 · 8개로 늘리고, 모든 노드가 PostgreSQL 16 한 대를 함께 씁니다.
**PostgreSQL 은 API 노드와 분리한 4코어 · 메모리 상한 16GB**, 설정은 이미지 기본값(`shared_buffers` 128MB)이고 `max_connections` 만 맞췄습니다.
부하기는 프로세스마다 노드 하나를 맡아 요청을 보냈고(연결을 유지하는 부하 분산기와 같은 방식), 백그라운드 작업(worker)은 하나만 뒀습니다. 코드는 1.0.2 입니다.

| API 노드 (2코어) | API 총 코어 | 용량 | 포화 때 저장되는 텔레메트리 | 노드 1개 대비 | 포화 때 PostgreSQL CPU (4코어 중) | 포화 때 DB 디스크 사용률 |
|---:|---:|---|---|---|---|---|
| 1 | 2 | 12.5턴/초 (세 번 중 두 번 통과. 15 · 17.5도 한 번씩 통과) | 약 600건/초 | 1배 | 0.6\~0.7코어 | 45% |
| 2 | 4 | 30턴/초 | 약 1,250건/초 | 2.1배 | 0.9코어 | 64\~67% |
| 4 | 8 | 50턴/초 (60은 한 번 통과, 한 번 초과) | 약 2,320건/초 | 3.9배 | 1.3\~1.5코어 | 80\~81% |
| 8 | 16 | **80턴/초** (100은 한 번 통과 · 두 번 초과, 120은 한 번 통과) | **약 4,230건/초** | **7.0배** | 2.4\~2.8코어 | 79\~83% |

<p align="center">
  <img src=".github/images/perf-scale-out.svg" width="920" alt="노드를 늘렸을 때 — 2코어 노드 1 · 2 · 4 · 8개에서 용량 12.5 · 30 · 50 · 80턴/초, 포화 때 저장 600 · 1,250 · 2,320 · 4,230건/초">
</p>

노드를 늘리면 저장할 수 있는 양이 노드 수를 따라 늘어납니다(8노드에서 7.0배). 모든 단계에서 500 오류 · 연결 끊김 · 정책 받기 실패가 0건이었고,
한 노드로 보낸 정책 변경도 오류 없이 처리됐습니다. 8노드의 용량 점은 측정마다 판정이 달랐습니다(100턴/초가 세 번 중 한 번 통과) — 이 구간에서 노드 CPU 는 60\~73% 로
여유가 있었고 DB 디스크 사용률이 88\~92% 였습니다. 노드를 더 늘리면 PostgreSQL(포화 때 4코어 중 2.4\~2.8코어)과 디스크가 먼저 한계가 될 것으로 봅니다.
한 장비 안에서 코어를 나눠 여러 노드를 모의한 것이라 노드와 DB 사이 네트워크 지연, 부하 분산기는 포함하지 않았습니다. 다른 작업과 함께 쓰는 장비라 경계 근처는 실행마다 편차가 있습니다.

운영 시 알아 둘 점
- DB 연결 수 = 프로세스 수 × (`db.pool.size` + `db.pool.max_overflow`, 기본 40 + 0). PostgreSQL `max_connections` 를 맞추세요.
- 에이전트 목록 · 상세의 관측 값(호출 수 · p95 · 오류율 등)은 백그라운드 갱신(기본 15초)만큼 늦게 반영되고,
  미터링 `latency_p50` · `latency_p95` 는 약 10% 간격 구간으로 근사한 값입니다.
- 에이전트 런타임은 수집 요청에 503 · 429 를 받으면 `Retry-After` 만큼 쉬고 다시 보내야 합니다. 다시 보내지 않으면 거절된 기록은 빠집니다.
- 텔레메트리 수집 속도 제한(`agents.telemetry_rate_limit`, 기본 끔) · 동시 처리 상한(`agents.telemetry_admission`, 넘치면 503 + `Retry-After`)과 MCP 감사 수집 한 요청 최대 5천 건 · API 명세 10MiB 상한이 있습니다.

## 저장소 구성

| 디렉터리 | 역할 |
|----------|------|
| [`backend/`](backend) | 카탈로그·모델 레지스트리 서버 (FastAPI, 포트 4600) |
| [`frontend/`](frontend) | 웹 화면 (Next.js) |
| [`ai-service/`](ai-service) | AI 메타데이터 생성·AI 어시스턴트 서비스 (argus-catalog-ai-service, 선택) |
| [`sdk/`](sdk) | 모델 반입·조회용 Python SDK + `argus-model` CLI |
| [`extensions/`](extensions) | 확장 — 쿼리 수집기(Hive · Impala · Trino · StarRocks), Query Service, Metadata Sync, 품질 워커, LDAP User Sync, SQL 파서 · 관계 분석, Source Analyzer, 플러그인 예제 |
| [`deploy/`](deploy) | Docker Compose 스택 (데모·인프라·운영 오버라이드) |
| [`release/`](release) | 폐쇄망용 설치 묶음(tar.gz + systemd, RPM) 빌드 |
| [`docs/`](docs) | 사용자 매뉴얼 (Antora · PDF) |
| [`tests/`](tests) | 데이터 소스별 통합 테스트 |
| [`tools/`](tools) | 버전 동기화 · 부하 테스트 스크립트 |

## 개발 환경에서 직접 실행

백엔드를 고쳐 가며 개발할 때는 인프라만 컨테이너로 띄우고 서버와 화면은 로컬에서 실행합니다.

```bash
docker compose -f deploy/docker-compose.infra.yml up -d   # MinIO·Temporal·Keycloak·Sakila

cd backend && make dev && make run          # 백엔드 :4600 (uvicorn --reload)
cd frontend && pnpm install && pnpm dev     # 화면 :3000 (Next.js dev)
```

카탈로그 DB(PostgreSQL + pgvector)는 인프라 compose 에 들어 있지 않으니 따로 준비하고,
연결 정보는 `backend/packaging/config/config.properties` 에 적습니다(스키마 DDL 은 같은 폴더의 `argus-catalog-postgresql.sql`).
화면은 기본으로 `http://localhost:4600` 의 API 에 연결됩니다. AI 기능을 쓰려면 [`ai-service/`](ai-service) 를 함께 띄우고
LLM(Ollama 등)을 연결합니다 — 설정 예시는 [`ai-service/.env.example`](ai-service/.env.example).

## 외부 의존성

처음부터 전부 갖출 필요는 없습니다. **필수**가 아닌 항목은 그 기능을 쓸 때만 필요합니다.

| 서비스 | 구분 | 용도 |
|--------|------|------|
| **PostgreSQL** (pgvector) | 필수 | 카탈로그 저장소 + 시맨틱 검색 |
| **오브젝트 스토리지** (MinIO / S3 호환) | 필수 | 모델 파일 저장 (모델 레지스트리 · OCI 모델 허브) |
| **Temporal** | 기본 사용 | 변경 관리 결재 워크플로. 끄면(`temporal.enabled=false`) 변경 요청 제출만 막힘 |
| **Keycloak** | 선택 | OIDC/SSO 인증. 기본은 로컬 인증 |
| **OpenLDAP / AD** | 선택 | LDAP 사용자 동기화 (`extensions/ldap-user-sync`) |
| **LLM** (OpenAI / Anthropic / Ollama) | 선택 | AI 메타데이터 생성 · AI 어시스턴트 |
| **임베딩 모델** | 선택 | 시맨틱 검색. 로컬(sentence-transformers, 오프라인) / OpenAI / Ollama 중 선택 |

## 운영 환경 보안 설정 ⚠️

저장소에 들어 있는 기본값은 **로컬 개발용**입니다. 운영에 올리기 전에 반드시 바꾸세요.

| 항목 | 환경변수 / 위치 | 기본값(개발용) |
|------|-----------------|----------------|
| 관리자 계정 | 첫 로그인 시 변경 | `admin / admin` |
| 로컬 JWT 서명키 | `ARGUS_JWT_SECRET` | 미설정 시 개발용 키(경고 로그) |
| 자격증명 암호화 키 | `ARGUS_SECRET_KEY` | 미설정 시 개발용 패스프레이즈(경고 로그) |
| 카탈로그 DB 계정 | 설정 파일 | `argus / argus` |
| 오브젝트 스토리지 | 설정 파일 | `minioadmin / minioadmin` |
| Keycloak client secret | 설정 파일 | `argus-client-secret` |

`ARGUS_JWT_SECRET`·`ARGUS_SECRET_KEY` 는 충분히 긴 무작위 값으로 정하고, 모든 기본 계정을 교체하세요.
운영 배포 절차는 [`deploy/README.md`](deploy/README.md#운영-배포), 폐쇄망 설치 묶음은 [`release/README.md`](release/README.md) 를 참고하세요.

## 버전 관리

[Semantic Versioning](https://semver.org/lang/ko/) 을 따르며, 루트 `VERSION` 파일이 단일 기준입니다.
규칙과 릴리스 절차는 [VERSIONING.md](VERSIONING.md) 를 참고하세요.

## 커뮤니티

질문·사용 경험·새 소식은 Facebook 그룹 **[Argus Platform (Data & AI)](https://www.facebook.com/groups/1171954241854408/)** 에서 나눕니다.
버그와 기능 제안은 GitHub Issues 로 남겨 주세요.

## 라이선스

[Apache License 2.0](LICENSE) · Copyright 2026 Data Dynamics Inc. ([NOTICE](NOTICE))

`extensions/` 의 각 모듈도 같은 라이선스이며 모듈마다 `LICENSE` · `NOTICE` 가 있습니다.

## 후원

본 오픈소스는 **[Data Dynamics Inc](https://www.data-dynamics.io/)** 가 후원 및 기여하고 있습니다.
