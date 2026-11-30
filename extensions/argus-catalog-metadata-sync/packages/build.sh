#!/usr/bin/env bash
# 폐쇄망(airgap) 서버용 의존 wheel 을 이 디렉토리(packages/)에 받습니다.
# 인터넷이 되는 PC 에서 실행합니다(PC 의 OS·Python 버전은 상관없고 pip 만 있으면 됩니다).
#
#   ./build.sh                  requirements.txt 의 wheel 을 다시 받습니다(기존 *.whl 은 지웁니다)
#   ./build.sh --extras         requirements-extras.txt(선택 드라이버)도 함께 받습니다
#   PYTHON=python3 ./build.sh   다운로드에 쓸 pip 의 Python
#   PY_VERSION=3.11 ./build.sh  대상 서버 Python 버전
#   PLATFORMS="manylinux2014_x86_64 manylinux_2_28_x86_64" ./build.sh   받을 wheel 플랫폼(공백 구분)
#
# 대상 서버 기본값: CPython 3.11, x86_64, RHEL 9(glibc 2.34) — manylinux2014(glibc 2.17)·2_28·2_34 wheel.
# 대상 서버용 바이너리/순수 Python wheel 만 받으므로 서버에 컴파일러가 필요 없습니다.
# 모노레포 로컬 패키지(LOCAL_PACKAGES, PyPI 에 없음)는 ../ 의 소스에서 wheel 을 만들어 함께 둡니다.
set -euo pipefail
cd "$(dirname "$0")"

PYTHON=${PYTHON:-python3}
PY_VERSION=${PY_VERSION:-3.11}
# pip 는 지정한 태그만 받으므로(하위 glibc 태그로 넓히지 않음) 서버 glibc 이하의 태그를 모두 나열합니다
PLATFORMS=${PLATFORMS:-manylinux2014_x86_64 manylinux_2_28_x86_64 manylinux_2_34_x86_64}
# requirements.txt 가 이름으로 참조하는 모노레포 패키지입니다(packages/ 기준 상대 경로)
LOCAL_PACKAGES=(../../argus-catalog-sqlglot-impala ../../argus-sql-parse ../../argus-relationship-analyzer)

EXTRAS=no
while [ $# -gt 0 ]; do
  case $1 in
    --extras) EXTRAS=yes ;;
    -h | --help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

download() { # <requirement 인자>...
  local p platform_args=()
  for p in $PLATFORMS; do platform_args+=(--platform "$p"); done
  "$PYTHON" -m pip download --quiet --disable-pip-version-check --dest . --find-links . \
    --only-binary=:all: --python-version "$PY_VERSION" --implementation cp \
    --abi "cp${PY_VERSION/./}" "${platform_args[@]}" "$@"
}

find . -maxdepth 1 -name '*.whl' -delete

# 1) 모노레포 로컬 패키지 wheel (순수 Python). 의존성은 2) 에서 받습니다.
#    소스 디렉토리에 build/·*.egg-info 가 남지 않도록 임시 복사본에서 만듭니다
work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT
for dir in "${LOCAL_PACKAGES[@]}"; do
  [ -f "$dir/pyproject.toml" ] || { echo "로컬 패키지가 없습니다: $dir" >&2; exit 1; }
  name=$(basename "$dir")
  mkdir "$work/$name"
  cp -r "$dir/pyproject.toml" "$dir/src" "$work/$name/"
  "$PYTHON" -m pip wheel --quiet --disable-pip-version-check --no-deps --wheel-dir . "$work/$name"
done

# 2) 실행 의존성(requirements.txt)과 전이 의존성. --find-links . 로 1) 의 wheel 을 해석합니다
download -r requirements.txt
# 3) 선택 드라이버
if [ "$EXTRAS" = yes ] && [ -f requirements-extras.txt ]; then
  download -r requirements-extras.txt
fi

ls -1 ./*.whl | sed 's|^\./|  |'
echo "  wheel $(ls -1 ./*.whl | wc -l)개, 합계 $(du -ch ./*.whl | tail -1 | cut -f1) (cp${PY_VERSION/./}, $PLATFORMS)"
