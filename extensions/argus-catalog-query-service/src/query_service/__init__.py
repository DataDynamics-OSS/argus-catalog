# SPDX-License-Identifier: Apache-2.0
"""argus-catalog-query-service — 쿼리 수집(저장 전용) + 배치(lineage/relationship) 서비스.

수집 API 는 엔진 collector(hook/agent/plugin)가 보낸 쿼리 이벤트를 query_history 에
저장만 한다. 모든 파싱(lineage, 관계)은 내장 스케줄러 배치가 query_history 를 읽어 수행한다.
"""

__version__ = "1.0.0"
