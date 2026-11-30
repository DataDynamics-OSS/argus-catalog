.PHONY: dev run once test lint format

dev:
	pip install -e ".[dev]"

# 서비스로 띄우려면 bin/start.sh 를 씁니다. 아래는 전경 실행입니다.
run:
	PYTHONPATH=src python -m quality_worker.main --config config

once:
	PYTHONPATH=src python -m quality_worker.main --config config --once

test:
	pytest tests/ -v

lint:
	ruff check src/ tests/

format:
	ruff format src/ tests/
