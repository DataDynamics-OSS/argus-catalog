# SPDX-License-Identifier: Apache-2.0
"""Temporal 워커 진입점.

별도 프로세스로 기동한다:

    python -m app.change_mgmt.worker

API 서버(FastAPI) 와 분리하여 워크플로우/액티비티 실행만 담당한다.
스케일은 워커 프로세스 수로 조절.
"""

from __future__ import annotations

import asyncio
import logging

from temporalio.worker import Worker

# ChangeRequest.dataset_id 는 catalog_datasets 를 FK 로 참조한다. 워커 프로세스가
# 액티비티에서 CR 을 flush/commit 할 때 FK 대상 테이블 메타데이터가 같은 Base 에
# 등록돼 있어야 하므로 catalog 모델을 먼저 로드한다 (FastAPI lifespan 과 동일 역할).
import app.access.models  # noqa: F401
import app.catalog.models  # noqa: F401
import app.change_mgmt.models  # noqa: F401
import app.notifications.models  # noqa: F401
from app.access.activities import access_finish, access_open_step, access_record_decision
from app.access.workflow import AccessRequestWorkflow
from app.change_mgmt import temporal_client
from app.change_mgmt.activities import (
    analyze_impact,
    apply_change,
    escalate_unacked_consumers,
    record_decision,
    send_notifications,
    update_cr_status,
    wait_acks_summary,
)
from app.change_mgmt.workflow import ChangeApprovalWorkflow
from app.core.secrets import check_required_secrets

logger = logging.getLogger(__name__)


async def main() -> None:
    """워커 프로세스 진입점 — Temporal 에 연결해 워크플로우·액티비티를 등록하고 폴링한다."""
    logging.basicConfig(level=logging.INFO)
    # 운영 시크릿 점검(서버와 동일) — 워커도 자격증명·토큰을 다룬다
    check_required_secrets()
    client = await temporal_client.connect()

    worker = Worker(
        client,
        task_queue=temporal_client.TASK_QUEUE,
        # 이용 신청 결재(TODO-083)도 같은 워커 · 태스크 큐에서 돈다
        workflows=[ChangeApprovalWorkflow, AccessRequestWorkflow],
        activities=[
            analyze_impact,
            record_decision,
            update_cr_status,
            send_notifications,
            wait_acks_summary,
            escalate_unacked_consumers,
            apply_change,
            access_open_step,
            access_record_decision,
            access_finish,
        ],
    )
    logger.info("변경관리 워커 시작: queue=%s", temporal_client.TASK_QUEUE)
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
