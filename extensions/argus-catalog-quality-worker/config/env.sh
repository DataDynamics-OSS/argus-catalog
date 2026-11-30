# shellcheck shell=bash
# bin/*.sh 와 systemd(bin/run.sh) 가 읽는 실행 환경입니다(셸 문법).
# 서비스 설정(카탈로그 주소·API 키·폴링 간격·로그)은 같은 디렉토리의 config.properties / config.yml 에 있습니다.

# Python 3.11 이상입니다. 기본값은 설치 디렉토리의 .venv/bin/python(있으면), 없으면 python3 입니다.
# 의존 라이브러리(httpx, pyyaml)가 설치된 venv 를 가리키거나, lib/ 에 미리 채워 둡니다:
#   pip install --target lib .
# PYTHON=/opt/argus-catalog-quality-worker/.venv/bin/python

# 설치하지 않은 소스를 PYTHONPATH 에 덧붙일 때 씁니다(콜론 구분)
# EXTRA_PYTHONPATH=

# 인자 없이 또는 all 로 실행할 서비스입니다
#   quality-worker   config/config.yml + config/config.properties   (상태 확인 4630)
SERVICES="quality-worker"

STOP_TIMEOUT=30 # 정상 종료를 기다리는 시간(초)입니다. 넘으면 강제 종료합니다
START_WAIT=15   # 시작 후 /health 응답을 기다리는 시간(초)입니다
ALLOW_ROOT=no   # root 실행을 허용하려면 yes 로 둡니다

# 설정 파일 값보다 우선하는 환경변수입니다
# export ARGUS_CATALOG_API_KEY=argus_sk_...   # 카탈로그 설정 > API 키 (범위 catalog:write, 역할 관리자)
# export ARGUS_CATALOG_BASE_URL=http://catalog:4600/api/v1

# 설정 디렉토리입니다(모듈 import 시점의 기본 경로). 바꾸지 않습니다
export ARGUS_CATALOG_QUALITY_WORKER_CONFIG_DIR="$APP_HOME/config"
