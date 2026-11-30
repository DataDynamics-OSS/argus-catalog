# shellcheck shell=bash
# bin/*.sh 와 systemd(bin/run.sh) 가 읽는 실행 환경입니다(셸 문법).
# query-service 는 설정을 환경변수로 받으므로 서비스 설정도 이 파일에 둡니다(README.md 의 "설정" 표).

# Python 3.10 이상입니다. 기본값은 설치 디렉토리의 .venv/bin/python(있으면), 없으면 python3 입니다.
# 의존 라이브러리가 설치된 venv 를 가리키거나, lib/ 에 미리 채워 둡니다:
#   pip install --target lib -r requirements.txt
# PYTHON=/opt/argus-catalog-query-service/.venv/bin/python

# 모노레포 로컬 패키지를 설치하지 않고 소스로 쓸 때 PYTHONPATH 에 덧붙입니다(콜론 구분)
# EXTRA_PYTHONPATH=../argus-sql-parse/src:../argus-relationship-analyzer/src:../argus-catalog-sqlglot-impala/src

# 인자 없이 또는 all 로 실행할 서비스입니다
#   query-service   config/env.sh   (4620)
SERVICES="query-service"

STOP_TIMEOUT=30 # 정상 종료를 기다리는 시간(초)입니다. 넘으면 강제 종료합니다
START_WAIT=15   # 시작 후 /health 응답을 기다리는 시간(초)입니다
ALLOW_ROOT=no   # root 실행을 허용하려면 yes 로 둡니다

# ---------------------------------------------------------------------------
# 서비스 설정 — 이미 환경에 있으면 그 값을 씁니다
# ---------------------------------------------------------------------------
# HTTP
export ARGUS_QS_HOST=${ARGUS_QS_HOST:-0.0.0.0}
export ARGUS_QS_PORT=${ARGUS_QS_PORT:-4620}

# 로그 — 상대 경로는 설치 디렉토리 기준입니다. 비우면 콘솔(stdout, systemd 는 journald)에 씁니다
export ARGUS_QS_LOG_LEVEL=${ARGUS_QS_LOG_LEVEL:-INFO}
export ARGUS_QS_LOG_FILE=${ARGUS_QS_LOG_FILE-logs/argus-catalog-query-service.log}
export ARGUS_QS_LOG_BACKUP_COUNT=${ARGUS_QS_LOG_BACKUP_COUNT:-30}

# 카탈로그 DB (argus-relationship-analyzer 와 같은 DB)
export ARGUS_DB_TYPE=${ARGUS_DB_TYPE:-postgresql}   # postgresql | mariadb | mysql
export ARGUS_DB_HOST=${ARGUS_DB_HOST:-localhost}
export ARGUS_DB_PORT=${ARGUS_DB_PORT:-5432}
export ARGUS_DB_NAME=${ARGUS_DB_NAME:-argus_catalog}
export ARGUS_DB_USER=${ARGUS_DB_USER:-argus}
export ARGUS_DB_PASSWORD=${ARGUS_DB_PASSWORD:-argus}

# 인증 토큰 — 비우면 해당 범위는 무인증(기동 시 경고)
export ARGUS_QS_COLLECTOR_TOKEN=${ARGUS_QS_COLLECTOR_TOKEN:-}
export ARGUS_QS_API_TOKEN=${ARGUS_QS_API_TOKEN:-}

# 수집·배치
export ARGUS_QS_STORE_QUERY_HISTORY=${ARGUS_QS_STORE_QUERY_HISTORY:-true}
export ARGUS_QS_BATCH_ENABLED=${ARGUS_QS_BATCH_ENABLED:-true}
export ARGUS_QS_BATCH_INTERVAL_MINUTES=${ARGUS_QS_BATCH_INTERVAL_MINUTES:-10}
# export ARGUS_QS_LINEAGE_INGEST_GRACE_SEC=120
# export ARGUS_QS_LINEAGE_RUNNING_GRACE_SEC=86400

# Impala Cloudera Manager 폴러(선택) — Java Agent 와 같은 Impala 에 함께 켜지 않습니다
# export ARGUS_QS_IMPALA_CM_ENABLED=false
# export ARGUS_QS_IMPALA_CM_HOST=localhost
# export ARGUS_QS_IMPALA_CM_PORT=7180
# export ARGUS_QS_IMPALA_CM_USERNAME=admin
# export ARGUS_QS_IMPALA_CM_PASSWORD=admin
# export ARGUS_QS_IMPALA_CM_DATASOURCE_ID=
