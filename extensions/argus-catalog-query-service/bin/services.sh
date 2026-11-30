# shellcheck shell=bash
# argus-catalog-query-service 의 서비스 목록입니다. bin/common.sh 가 source 합니다.
#
#   query-service   쿼리 수집 API + 내장 배치(lineage/관계)   config/env.sh(환경변수)   4620
NAME=argus-catalog-query-service
MODULE=query_service
PY_MIN="3, 10"
HEALTH_PATH=/health
ALL_SERVICES="query-service"
DEFAULT_SERVICES="query-service"

# python -m 으로 실행할 모듈입니다
service_main() {
  case $1 in
    query-service) echo query_service.main ;;
    *) return 1 ;;
  esac
}

# 모듈 인자입니다(공백 없는 값만). 설정은 환경변수(config/env.sh)로 받으므로 없습니다
service_args() {
  case $1 in
    query-service) echo "" ;;
  esac
}

service_config() {
  case $1 in
    query-service) echo "$APP_HOME/config/env.sh" ;;
  esac
}

# 서비스와 같은 코드로 설정을 읽어 "listen log_file" 을 출력합니다(log_file 이 없으면 -).
service_info() {
  py - <<'PY'
import sys

try:
    from query_service.config import settings
    from query_service.main import log_file_path
except Exception as e:  # noqa: BLE001
    print(f"설정을 읽지 못했습니다: {e}", file=sys.stderr)
    sys.exit(1)
log_file = log_file_path()
print(f"{settings.host}:{settings.port} {log_file if log_file else '-'}")
PY
}
