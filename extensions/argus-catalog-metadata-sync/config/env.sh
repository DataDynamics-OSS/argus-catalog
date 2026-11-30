# shellcheck shell=bash
# bin/*.sh 와 systemd(bin/run.sh) 가 읽는 실행 환경입니다(셸 문법).
# 서비스 설정(포트·DB·카탈로그·데이터소스·로그)은 같은 디렉토리의 config.properties / config.yml 에 있습니다.

# Python 3.11 이상입니다. 기본값은 설치 디렉토리의 .venv/bin/python(있으면), 없으면 python3 입니다.
# 의존 라이브러리가 설치된 venv 를 가리키거나, lib/ 에 미리 채워 둡니다:
#   pip install --target lib ../argus-catalog-sqlglot-impala ../argus-sql-parse ../argus-relationship-analyzer .
# PYTHON=/opt/argus-catalog-metadata-sync/.venv/bin/python

# 모노레포 로컬 패키지를 설치하지 않고 소스로 쓸 때 PYTHONPATH 에 덧붙입니다(콜론 구분)
# EXTRA_PYTHONPATH=../argus-sql-parse/src:../argus-relationship-analyzer/src:../argus-catalog-sqlglot-impala/src

# 인자 없이 또는 all 로 실행할 서비스입니다
#   metadata-sync   config/config.yml + config/config.properties   (4610)
SERVICES="metadata-sync"

STOP_TIMEOUT=30 # 정상 종료를 기다리는 시간(초)입니다. 넘으면 강제 종료합니다
START_WAIT=15   # 시작 후 /health 응답을 기다리는 시간(초)입니다
ALLOW_ROOT=no   # root 실행을 허용하려면 yes 로 둡니다

# 설정 파일 값보다 우선하는 환경변수입니다
# export ARGUS_METADATA_SYNC_API_TOKEN=...
# export ARGUS_METADATA_SYNC_COLLECTOR_TOKEN=...
# export ARGUS_CATALOG_API_KEY=argus_sk_...   # 카탈로그 설정 > API 키 (권장)
# export ARGUS_CATALOG_USERNAME=...            # (이전 방식) API 키가 없을 때만
# export ARGUS_CATALOG_PASSWORD=...

# 설정 디렉토리입니다(모듈 import 시점의 기본 경로). 바꾸지 않습니다
export ARGUS_CATALOG_METADATA_SYNC_CONFIG_DIR="$APP_HOME/config"
