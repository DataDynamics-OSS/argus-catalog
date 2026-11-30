.PHONY: dev run test lint format

LOCAL_DEPS = -e ../argus-catalog-sqlglot-impala -e ../argus-sql-parse -e ../argus-relationship-analyzer

# argus-sql-parse 등은 PyPI 에 없는 모노레포 로컬 패키지 — 같은 pip 호출에서 경로로 함께 설치해야 해석된다.
dev:
	pip install $(LOCAL_DEPS) -e ".[dev,kerberos]"

run:
	metadata-sync

server:
	uvicorn sync.api:app --host 0.0.0.0 --port 4610 --reload

test:
	pytest tests/ -v

lint:
	ruff check src/ tests/

format:
	ruff format src/ tests/
