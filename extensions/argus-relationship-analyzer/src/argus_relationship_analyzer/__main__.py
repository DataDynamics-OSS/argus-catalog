# SPDX-License-Identifier: Apache-2.0
"""CLI — ``python -m argus_relationship_analyzer {analyze|rollup}``.

CronJob 으로 주기 실행한다. analyze 는 워터마크 증분, rollup 은 관측치 전체 재집계.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from argus_relationship_analyzer.analyzer import run_analyze
from argus_relationship_analyzer.config import AnalyzerSettings
from argus_relationship_analyzer.rollup import run_rollup


def main() -> None:
    """analyze/rollup 중 하나를 1회 실행하고 결과 JSON 을 표준 출력에 찍는다.

    실패한 파티션(``failed_partitions``)이 있으면 종료 코드 1.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    ap = argparse.ArgumentParser(prog="argus-relationship-analyzer")
    ap.add_argument("mode", choices=["analyze", "rollup"],
                    help="analyze: 쿼리→관측치(Stage1), rollup: 관측치→관계(Stage2)")
    args = ap.parse_args()

    settings = AnalyzerSettings()
    result = run_analyze(settings) if args.mode == "analyze" else run_rollup(settings)
    print(json.dumps(result, ensure_ascii=False))
    # 파티션 실패가 있으면 CronJob 이 실패로 인지하도록 비정상 종료.
    if result.get("failed_partitions"):
        sys.exit(1)


if __name__ == "__main__":
    main()
