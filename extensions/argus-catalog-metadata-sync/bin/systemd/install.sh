#!/usr/bin/env bash
# systemd 유닛을 설치하거나 제거합니다. root 로 실행합니다.
#
#   sudo bin/systemd/install.sh --user argus [--group argus] [--home /opt/<설치 디렉토리>] [--enable]
#   sudo bin/systemd/install.sh --uninstall
#
# bin/systemd/*.service, *.target 의 @HOME@ @USER@ @GROUP@ 을 채워 /etc/systemd/system 에 복사하고
# daemon-reload 합니다. --enable 이면 target 을 enable 합니다. 홈 디렉토리 기본값은 이 디렉토리(설치
# 디렉토리) 위치입니다. 설정(config/)과 로그(logs/) 의 소유자를 실행 계정으로 맞춥니다.
set -euo pipefail
HERE=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HOME_DIR=$(cd -P "$HERE/../.." && pwd)
USER_NAME=""
GROUP_NAME=""
PREFIX=/etc/systemd/system
ENABLE=no
UNINSTALL=no
while [ $# -gt 0 ]; do
  case $1 in
    --user) USER_NAME=$2; shift ;;
    --group) GROUP_NAME=$2; shift ;;
    --home) HOME_DIR=$(cd -P "$2" && pwd); shift ;;
    --prefix) PREFIX=$2; shift ;;
    --enable) ENABLE=yes ;;
    --uninstall) UNINSTALL=yes ;;
    -h | --help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

units=("$HERE"/*.service)
targets=("$HERE"/*.target)
[ "$(id -u)" = 0 ] || { echo "root 로 실행합니다 (sudo)" >&2; exit 1; }

if [ "$UNINSTALL" = yes ]; then
  for f in "${targets[@]}" "${units[@]}"; do
    u=$(basename "$f")
    systemctl disable --now "$u" 2>/dev/null || true
    rm -f "${PREFIX:?}/${u:?}"
  done
  systemctl daemon-reload
  echo "removed: $(for f in "${targets[@]}" "${units[@]}"; do basename "$f"; done | tr '\n' ' ')"
  exit 0
fi

[ -n "$USER_NAME" ] || { echo "--user <실행 계정> 이 필요합니다" >&2; exit 2; }
id "$USER_NAME" >/dev/null 2>&1 || { echo "계정이 없습니다: $USER_NAME (useradd -r -s /sbin/nologin $USER_NAME)" >&2; exit 1; }
[ -n "$GROUP_NAME" ] || GROUP_NAME=$(id -gn "$USER_NAME")

for f in "${units[@]}" "${targets[@]}"; do
  u=$(basename "$f")
  sed -e "s|@HOME@|$HOME_DIR|g" -e "s|@USER@|$USER_NAME|g" -e "s|@GROUP@|$GROUP_NAME|g" "$f" >"$PREFIX/$u"
  chmod 644 "$PREFIX/$u"
done
# 실행 계정이 쓰는 디렉토리입니다
mkdir -p "$HOME_DIR/logs"
for d in logs config; do
  [ -d "$HOME_DIR/$d" ] && chown -R "$USER_NAME:$GROUP_NAME" "$HOME_DIR/$d"
done
# 설정에 DB 비밀번호·API 토큰이 있으므로 실행 계정만 읽게 합니다
chmod 700 "$HOME_DIR/config"
systemctl daemon-reload
echo "installed to $PREFIX: $(for f in "${units[@]}" "${targets[@]}"; do basename "$f"; done | tr '\n' ' ')"
if [ "$ENABLE" = yes ]; then
  for f in "${targets[@]}"; do systemctl enable "$(basename "$f")"; done
fi
echo "start:  systemctl start $(basename "${targets[0]}")   (또는 개별 .service)"
echo "status: systemctl status $(for f in "${units[@]}"; do basename "$f"; done | tr '\n' ' ')"
