# SPDX-License-Identifier: Apache-2.0
"""argus-relationship-analyzer — 사용 기반 컬럼 관계 분석 잡(스케일러블 배치).

2단계: analyzer(쿼리→관측치, 무상태·멱등) → rollup(관측치→관계, authoritative 집계).
이벤트 소스는 EventSource 인터페이스(기본 DB-log)로 추상화 — Kafka 등 교체 가능.
argus-sql-parse(파서) + DB 만 의존하며 카탈로그 HTTP·소스 어댑터는 쓰지 않는다.
"""

from argus_relationship_analyzer.analyzer import run_analyze
from argus_relationship_analyzer.config import AnalyzerSettings
from argus_relationship_analyzer.rollup import run_rollup

__all__ = ["run_analyze", "run_rollup", "AnalyzerSettings"]
