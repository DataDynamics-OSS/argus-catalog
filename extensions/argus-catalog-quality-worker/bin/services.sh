# shellcheck shell=bash
# argus-catalog-quality-worker 의 서비스 목록입니다. bin/common.sh 가 source 합니다.
#
#   quality-worker   품질 진단 워커(카탈로그의 진단 대기열 → Trino)   config/config.yml   4630(상태 확인용)
#
# 대기 중인 실행 하나만 처리하고 끝내려면 서비스로 띄우지 않고 직접 실행합니다:
#   PYTHONPATH=src python -m quality_worker.main --config config --once
NAME=argus-catalog-quality-worker
MODULE=quality_worker
PY_MIN="3, 11"
HEALTH_PATH=/health
ALL_SERVICES="quality-worker"
DEFAULT_SERVICES="quality-worker"

# python -m 으로 실행할 모듈입니다
service_main() {
  case $1 in
    quality-worker) echo quality_worker.main ;;
    *) return 1 ;;
  esac
}

# 모듈 인자입니다(공백 없는 값만). running_pid 가 명령행 비교에도 씁니다
service_args() {
  case $1 in
    quality-worker) echo "--config $APP_HOME/config" ;;
  esac
}

service_config() {
  case $1 in
    quality-worker) echo "$APP_HOME/config/config.yml" ;;
  esac
}

# 서비스와 같은 코드로 설정을 읽어 "listen log_file" 을 출력합니다(log_file 이 없으면 -).
# config.properties 의 ${...} 치환을 반영합니다. 설정을 읽지 못하면 0 이 아닌 값을 돌려줍니다.
service_info() {
  py - "$APP_HOME/config" <<'PY'
import logging
import sys

logging.disable(logging.CRITICAL)
try:
    from quality_worker.config import load_settings

    settings = load_settings(sys.argv[1])
    settings.validate()
except Exception as e:  # noqa: BLE001
    print(f"설정을 읽지 못했습니다: {e}", file=sys.stderr)
    sys.exit(1)
log_file = settings.log_file()
print(f"{settings.health_host}:{settings.health_port} {log_file if log_file else '-'}")
PY
}
