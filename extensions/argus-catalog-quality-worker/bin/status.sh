#!/usr/bin/env bash
# 서비스 상태를 봅니다.
#
#   bin/status.sh                      config/env.sh 의 SERVICES
#   bin/status.sh all                  SERVICES 전체, 또는 서비스 이름
#
# 출력 예: query-service  RUNNING  pid=1234 uptime=03:12:45 listen=0.0.0.0:4620 health=ok log=logs/...
# 종료 코드: 0 모두 정상, 1 실행 중이지만 헬스 확인 실패, 3 멈춘 서비스가 있음
# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

rc=0
for svc in $(resolve_services "$@"); do
  if ! pid=$(running_pid "$svc"); then
    printf '%-14s STOPPED\n' "$svc"
    rc=3
    continue
  fi
  uptime=$(ps -o etime= -p "$pid" 2>/dev/null | tr -d ' ')
  if info=$(service_info "$svc" 2>/dev/null); then
    listen=${info% *}
    log_file=${info#* }
    [ "$log_file" = - ] && log_file=$(out_file "$svc")
    if healthz "$listen"; then
      health=ok
    else
      health=fail
      [ $rc = 0 ] && rc=1
    fi
  else
    listen=?
    log_file=?
    health="unknown(설정 파일을 읽지 못했습니다)"
    [ $rc = 0 ] && rc=1
  fi
  printf '%-14s RUNNING  pid=%s uptime=%s listen=%s health=%s log=%s\n' \
    "$svc" "$pid" "$uptime" "$listen" "$health" "$log_file"
done
exit $rc
