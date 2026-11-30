# argus-plugin-acme — 백엔드 플러그인 예제

코어 코드를 고치지 않고 고객사 전용 API 를 붙이는 **백엔드 플러그인 작성 예시**입니다. 가상의 고객사 ACME 의
"정산 요약" API(`GET /api/v1/acme/billing/summary`, 데모용 정적 응답)를 추가합니다.
짝이 되는 화면 예시는 [`frontend/apps/web/plugins/acme/`](../../frontend/apps/web/plugins/acme) 에 있습니다.

기본 설치에는 들어 있지 않으며, 설치하고 설정에서 켜야만 로드됩니다.

## 동작 방식

1. 패키지가 entry point 그룹 `argus.plugins` 에 `acme = "argus_plugin_acme:plugin"` 을 등록합니다(`pyproject.toml`).
2. 백엔드(`backend/app/plugins.py`)는 기동할 때 이 그룹에서 `plugins.enabled` 에 적힌 이름만 찾아
   `plugin.router`(FastAPI `APIRouter`)를 `/api/v1` 아래에 붙입니다.
3. 라우터 전체에 `get_current_user` 의존성을 걸어 코어와 같은 로그인 · API 키 인증을 거칩니다.
   관리자 전용이면 `require_admin`, 기능 권한 단위면 `require_feature("<key>")` 를 라우트에 더합니다.

```
src/argus_plugin_acme/
├── __init__.py   # plugin = SimpleNamespace(router=router)  — 로더가 찾는 객체
└── router.py     # APIRouter(prefix="/acme") — 엔드포인트
```

## 설치 · 켜기

백엔드가 실행되는 **같은 Python 환경**에 설치합니다.

```bash
pip install -e extensions/argus-plugin-acme          # 개발
# 운영: python -m build 로 wheel 을 만들어 서버 venv(/opt/argus-catalog-server/venv)의 pip 로 설치
```

백엔드 `config.yml` 에 켤 플러그인을 적고 서버를 다시 시작합니다(적지 않으면 설치돼 있어도 로드하지 않음).

```yaml
plugins:
  enabled: acme
```

```bash
curl -H "X-API-Key: <API 키>" http://localhost:4600/api/v1/acme/billing/summary
```

## 내 플러그인 만들기

이 폴더를 복사해 패키지 이름 · entry point 이름 · 라우터 `prefix` 를 바꾸면 됩니다.
프론트 화면도 붙인다면 프론트 플러그인 `id` 와 entry point 이름을 같게 두세요.
자세한 내용은 매뉴얼 *플러그인 개발*(`docs/modules/ROOT/pages/plugin/`)을 보세요.

## 라이선스

Apache License 2.0 — [LICENSE](LICENSE), [NOTICE](NOTICE). Copyright 2026 Data Dynamics Inc.
