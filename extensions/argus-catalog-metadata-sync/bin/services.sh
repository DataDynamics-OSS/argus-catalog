# shellcheck shell=bash
# argus-catalog-metadata-sync 의 서비스 목록입니다. bin/common.sh 가 source 합니다.
#
#   metadata-sync   메타데이터 동기화 API 서버(--mode server, 내장 스케줄러)   config/config.yml   4610
#
# 1회 batch 동기화는 서비스가 아닙니다. cron 등에서 직접 실행합니다:
#   PYTHONPATH=src python -m sync.main --mode batch --config config [--datasource hive]
NAME=argus-catalog-metadata-sync
MODULE=sync
PY_MIN="3, 11"
HEALTH_PATH=/health
ALL_SERVICES="metadata-sync"
DEFAULT_SERVICES="metadata-sync"

# python -m 으로 실행할 모듈입니다
service_main() {
  case $1 in
    metadata-sync) echo sync.main ;;
    *) return 1 ;;
  esac
}

# 모듈 인자입니다(공백 없는 값만). running_pid 가 명령행 비교에도 씁니다
service_args() {
  case $1 in
    metadata-sync) echo "--mode server --config $APP_HOME/config" ;;
  esac
}

service_config() {
  case $1 in
    metadata-sync) echo "$APP_HOME/config/config.yml" ;;
  esac
}

# 서비스와 같은 코드로 설정을 읽어 "listen log_file" 을 출력합니다(log_file 이 없으면 -).
# config.properties 의 ${...} 치환을 반영합니다. 설정을 읽지 못하면 0 이 아닌 값을 돌려줍니다.
service_info() {
  ARGUS_CATALOG_METADATA_SYNC_CONFIG_DIR="$APP_HOME/config" py - <<'PY'
import logging
import sys

logging.disable(logging.CRITICAL)
try:
    from sync.core.config import settings
    from sync.main import server_log_file
except Exception as e:  # noqa: BLE001
    print(f"설정을 읽지 못했습니다: {e}", file=sys.stderr)
    sys.exit(1)
log_file = server_log_file()
print(f"{settings.host}:{settings.port} {log_file if log_file else '-'}")
PY
}
