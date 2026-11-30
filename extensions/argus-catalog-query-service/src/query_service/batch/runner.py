# SPDX-License-Identifier: Apache-2.0
"""배치 러너 — write-lineage + relationship 을 한 번에 수행.

- write-lineage: ``query_service.lineage.batch.run_lineage_batch`` (자체 워터마크)
- relationship: ``argus_relationship_analyzer`` 의 analyze(관측치)→rollup(집계) 재사용(자체 워터마크)

둘 다 query_history 를 증분으로 읽으므로 반복 실행이 멱등하다.
단, 같은 워터마크를 두 배치가 동시에 진행하면 중복 처리/경합이 나므로 프로세스 내에서는
``_RUN_LOCK`` 으로 한 번에 하나만 돌게 한다(스케줄러·수동 트리거 공통).
"""

from __future__ import annotations

import logging
import threading

from argus_relationship_analyzer import AnalyzerSettings, run_analyze, run_rollup

from query_service.config import settings as service_settings
from query_service.lineage.batch import run_lineage_batch

logger = logging.getLogger(__name__)

_RUN_LOCK = threading.Lock()


class BatchAlreadyRunning(RuntimeError):
    """다른 배치가 실행 중이라 이번 실행을 건너뜀."""


def run_all(settings=None, *, wait: bool = False) -> dict:
    """lineage 배치 → relationship analyze → rollup 순서로 1회 수행.

    다른 배치가 실행 중이면 ``wait=False``(기본)는 ``BatchAlreadyRunning`` 을 던지고,
    ``wait=True`` 는 끝날 때까지 기다린 뒤 실행한다.
    """
    if not _RUN_LOCK.acquire(blocking=wait):
        raise BatchAlreadyRunning("batch already running")
    try:
        s = settings or service_settings
        logger.info("배치 시작 — lineage → relationship analyze → rollup")
        lineage = run_lineage_batch(s)
        a_settings = AnalyzerSettings(database_url=s.database_url)
        analyzed = run_analyze(a_settings)
        rolled = run_rollup(a_settings)
        logger.info(
            "batch done — lineage=%s (failed rows=%s, skipped edges=%s), observations=%s, "
            "relationships=%s",
            lineage.get("lineage"), lineage.get("failed"), lineage.get("skipped_edges"),
            analyzed.get("observations"),
            rolled.get("relationships"),
        )
        return {"lineage": lineage, "analyze": analyzed, "rollup": rolled}
    finally:
        _RUN_LOCK.release()
