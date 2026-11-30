# shellcheck shell=bash
# bin/*.sh 가 source 하는 공통 함수입니다. 직접 실행하지 않습니다. extensions 의 상시 서비스마다 같은
# 파일이며, 서비스마다 다른 것(서비스 목록·모듈·설정 파일·listen 확인 방법)은 bin/services.sh 에 있습니다.
#
# 설치(pip install) 없이 src/ 와 lib/ 를 PYTHONPATH 로 지정해 실행합니다. 의존 라이브러리는
#   - config/env.sh 의 PYTHON 이 가리키는 venv(기본: 설치 디렉토리의 .venv 가 있으면 그것), 또는
#   - lib/ (pip install --target lib -r requirements.txt 로 미리 채운 디렉토리)
# 에서 읽습니다. 모노레포 로컬 패키지(argus-sql-parse 등)는 lib/ 에 넣거나 EXTRA_PYTHONPATH 로 지정합니다.
set -u

APP_HOME=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
# 설정 파일의 상대 경로(logs/...)는 APP_HOME 기준입니다
cd "$APP_HOME" || exit 1

# 기본값입니다. config/env.sh 가 덮어씁니다
if [ -x "$APP_HOME/.venv/bin/python" ]; then PYTHON="$APP_HOME/.venv/bin/python"; else PYTHON=python3; fi
EXTRA_PYTHONPATH=""
SERVICES=""
STOP_TIMEOUT=30
START_WAIT=15
ALLOW_ROOT=no
# shellcheck source=/dev/null
[ -f config/env.sh ] && . config/env.sh
# shellcheck source=services.sh
. "$APP_HOME/bin/services.sh"
[ -n "$SERVICES" ] || SERVICES=$DEFAULT_SERVICES

export PYTHONPATH="$APP_HOME/src:$APP_HOME/lib${EXTRA_PYTHONPATH:+:$EXTRA_PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1

die() {
  echo "$*" >&2
  exit 1
}

py() { "$PYTHON" "$@"; }

# 서비스의 실행 명령을 배열 CMD 에 넣습니다. 인자는 bin/services.sh 의 service_args 입니다.
service_cmd() {
  local svc=$1
  # shellcheck disable=SC2207 # service_args 는 공백 없는 인자만 출력합니다
  CMD=("$PYTHON" -m "$(service_main "$svc")" $(service_args "$svc"))
}

first_service() {
  # shellcheck disable=SC2086
  set -- $ALL_SERVICES
  echo "$1"
}

require_runtime() {
  local err
  command -v "$PYTHON" >/dev/null 2>&1 || die "Python 을 찾을 수 없습니다: $PYTHON (config/env.sh 의 PYTHON)"
  py -c "import sys; sys.exit(sys.version_info < ($PY_MIN))" ||
    die "Python ${PY_MIN/, /.} 이상이 필요합니다: $("$PYTHON" -V 2>&1) (config/env.sh 의 PYTHON)"
  [ -d "src/$MODULE" ] || die "src/$MODULE 가 없습니다: $APP_HOME/src"
  err=$(py -c "import $(service_main "$(first_service)")" 2>&1 >/dev/null) ||
    die "모듈을 불러오지 못했습니다. 의존 라이브러리를 확인합니다(PYTHON=$PYTHON, lib/, EXTRA_PYTHONPATH):
$(echo "$err" | tail -n 3)"
}

require_user() {
  if [ "$(id -u)" = 0 ] && [ "$ALLOW_ROOT" != yes ]; then
    die "root 로 실행하지 않습니다. 실행 계정으로 바꾸거나 config/env.sh 에서 ALLOW_ROOT=yes 로 둡니다"
  fi
}

pid_file() { echo "$APP_HOME/logs/$1.pid"; }

remove_pid() { rm -f "${APP_HOME:?}/logs/${1:?}.pid"; }

# stdout/stderr 입니다. 로그 파일을 설정하면 시작 실패·트레이스백·uvicorn 로그만 남습니다
out_file() { echo "$APP_HOME/logs/$1.out"; }

# 인자로 받은 서비스 이름을 검사해 출력합니다. 인자가 없거나 all 이면 SERVICES 를 씁니다.
resolve_services() {
  local list="$*" s
  if [ -z "$list" ] || [ "$list" = all ]; then list=$SERVICES; fi
  for s in $list; do
    service_main "$s" >/dev/null || die "알 수 없는 서비스입니다: $s ($ALL_SERVICES | all)"
  done
  echo "$list"
}

# 실행 중이면 pid 를 출력하고 0 을 돌려줍니다. pid 가 재사용되어 다른 프로세스를 가리키면
# (명령행에 이 서비스의 모듈과 인자가 없으면) 남은 pid 파일로 보고 지웁니다.
running_pid() {
  local svc=$1 f pid args
  f=$(pid_file "$svc")
  [ -f "$f" ] || return 1
  pid=$(cat "$f" 2>/dev/null)
  case $pid in '' | *[!0-9]*)
    remove_pid "$svc"
    return 1
    ;;
  esac
  if [ -r "/proc/$pid/cmdline" ]; then
    args=$(tr '\0' ' ' <"/proc/$pid/cmdline")
  else
    args=$(ps -ww -o args= -p "$pid" 2>/dev/null)
  fi
  case $args in
    *"-m $(service_main "$svc") $(service_args "$svc")"*)
      echo "$pid"
      return 0
      ;;
  esac
  remove_pid "$svc"
  return 1
}

# listen 주소의 헬스 엔드포인트(HEALTH_PATH)가 200 이면 0 입니다. 0.0.0.0 등 모든 주소면 127.0.0.1 로 부릅니다.
healthz() {
  local host=${1%:*} port=${1##*:}
  case $host in '' | 0.0.0.0 | '[::]' | :: | '*') host=127.0.0.1 ;; esac
  if ! command -v "$PYTHON" >/dev/null 2>&1; then
    curl -fsS -m 3 --noproxy '*' -o /dev/null "http://$host:$port$HEALTH_PATH" 2>/dev/null
    return
  fi
  py - "http://$host:$port$HEALTH_PATH" <<'PY'
import sys
import urllib.request

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # http_proxy 를 타지 않습니다
try:
    sys.exit(0 if opener.open(sys.argv[1], timeout=3).status == 200 else 1)
except Exception:
    sys.exit(1)
PY
}
