#!/usr/bin/env bash
# 서비스 하나를 전경(foreground)으로 실행합니다. systemd 의 ExecStart 와 컨테이너 엔트리포인트가 씁니다.
#
#   bin/run.sh <svc>
#
# config/env.sh 를 읽고 start.sh 와 같은 명령을 exec 하므로 로그는 설정한 로그 파일(logs/) 또는
# stdout(journald)으로 갑니다. pid 파일은 만들지 않습니다(systemd 가 관리합니다).
# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

[ $# -eq 1 ] || die "usage: bin/run.sh <svc>   ($ALL_SERVICES)"
svc=$1
service_main "$svc" >/dev/null || die "알 수 없는 서비스입니다: $svc ($ALL_SERVICES)"
require_runtime
conf=$(service_config "$svc")
[ -f "$conf" ] || die "$svc: 설정 파일이 없습니다: $conf"
mkdir -p "$APP_HOME/logs"
service_cmd "$svc"
exec "${CMD[@]}"
