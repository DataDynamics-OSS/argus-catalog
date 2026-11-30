# Airgap 설치 패키지 (offline wheels)

인터넷이 차단된(airgap) 서버에서 `argus-catalog-metadata-sync` 을 실행하기 위한 pip wheel 모음입니다.
Python 버전별 디렉토리 없이 이 디렉토리에 바로 둡니다.

- 대상: CPython **3.11**, x86_64, RHEL 9(glibc 2.34) — `manylinux2014`·`manylinux_2_28` wheel
- `requirements.txt`: 실행 의존성(`pyproject.toml` 의 dependencies)
- `requirements-extras.txt`: 선택 데이터소스 드라이버(Oracle·MSSQL·Trino·Iceberg REST). 크기(pyarrow 등 약 80MB) 때문에
  기본으로는 받지 않으며 `./build.sh --extras` 로 받습니다. Kudu(`kudu-python`)·Kerberos(`kerberos`)는 manylinux
  wheel 이 없어 포함하지 않습니다(서버에서 컴파일해 설치).
- 모노레포 패키지(`argus-catalog-sqlglot-impala`·`argus-sql-parse`·`argus-relationship-analyzer`)는 PyPI 에 없어
  `build.sh` 가 저장소의 소스에서 wheel 을 만들어 함께 둡니다.
- 서버에 컴파일러가 필요 없습니다(모두 바이너리 또는 순수 Python wheel).

## 설치 방법

설치 디렉토리(`bin/ config/ logs/ src/ packages/`)를 서버에 복사한 뒤 둘 중 하나로 의존 라이브러리를 둡니다.
`bin/*.sh` 는 `.venv/bin/python` 이 있으면 그것을, 없으면 `python3` + `lib/` 을 씁니다(`config/env.sh` 의 `PYTHON`).

### A. lib/ 에 설치 (venv 없이)

```bash
cd /opt/argus-catalog-metadata-sync
python3.11 -m pip install --no-index --find-links packages --target lib -r packages/requirements.txt
echo 'PYTHON=python3.11' >> config/env.sh      # 서버 기본 python3 가 3.11 이 아니면
```

### B. venv 에 설치

```bash
cd /opt/argus-catalog-metadata-sync
python3.11 -m venv .venv
.venv/bin/pip install --no-index --find-links packages -r packages/requirements.txt
```

### 선택 드라이버

`./build.sh --extras` 로 받은 경우, 쓰는 데이터소스의 드라이버만 같은 방식으로 추가합니다.

```bash
python3.11 -m pip install --no-index --find-links packages --target lib oracledb      # A 방식
.venv/bin/pip install --no-index --find-links packages oracledb                      # B 방식
# pymssql(MSSQL) · trino(Trino) · 'pyiceberg[pyarrow]'(Iceberg REST)
```

### 확인

```bash
bin/check-config.sh     # 모듈을 불러오고 설정을 읽어 listen·로그 파일을 출력합니다
bin/start.sh && bin/status.sh
```

## wheel 다시 받기

인터넷이 되는 PC 에서 실행합니다(PC 의 OS·Python 버전은 상관없고 pip 만 있으면 됩니다). 기존 `*.whl` 을 지우고
다시 받습니다. 의존성 버전을 바꾸면 `requirements.txt` 와 `pyproject.toml` 을 함께 고칩니다.

```bash
packages/build.sh                      # requirements.txt
packages/build.sh --extras             # + requirements-extras.txt(선택 드라이버)
PY_VERSION=3.12 packages/build.sh     # 대상 서버 Python 이 3.11 이 아닐 때
```

`build.sh` 가 하는 일은 아래 pip 명령과 같습니다.

```bash
cd packages
pip wheel --no-deps --wheel-dir . ../../argus-catalog-sqlglot-impala ../../argus-sql-parse ../../argus-relationship-analyzer
pip download -r requirements.txt --dest . --find-links . --only-binary=:all: \
    --python-version 3.11 --implementation cp --abi cp311 \
    --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 --platform manylinux_2_34_x86_64
```
