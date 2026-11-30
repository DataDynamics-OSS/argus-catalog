# SPDX-License-Identifier: Apache-2.0
"""Impala 쿼리 프로파일 병목 탐지기.

파싱된 Impala 런타임 프로파일에 휴리스틱 규칙을 적용해, 성능 병목일 가능성이 높은 실행 노드를
찾아낸다. 각 규칙은 심각도·범주·근거 메트릭·실행 가능한 권고가 담긴 ``Bottleneck`` 목록을 만든다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from query_service.collectors.impala_profile_parser import ParsedProfile, ProfileNode

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 자료 구조
# ---------------------------------------------------------------------------

@dataclass
class Bottleneck:
    """병목 발견 한 건."""

    severity: str  # "critical", "warning", "info"
    category: str  # 탐지 규칙 범주
    node_id: int | None
    node_type: str
    fragment: str
    description: str
    metrics: dict[str, object] = field(default_factory=dict)
    recommendation: str = ""

    def to_dict(self) -> dict:
        return {
            "severity": self.severity,
            "category": self.category,
            "node_id": self.node_id,
            "node_type": self.node_type,
            "fragment": self.fragment,
            "description": self.description,
            "metrics": self.metrics,
            "recommendation": self.recommendation,
        }


@dataclass
class NodeTimeSummary:
    """노드 한 개의 시간 기여 요약."""

    node_id: int | None
    node_type: str
    fragment: str
    exec_time_ms: float
    pct_of_total: float

    def to_dict(self) -> dict:
        return {
            "node_id": self.node_id,
            "node_type": self.node_type,
            "fragment": self.fragment,
            "exec_time_ms": round(self.exec_time_ms, 3),
            "pct_of_total": round(self.pct_of_total, 2),
        }


@dataclass
class BottleneckReport:
    """병목 분석 보고서 전체."""

    query_id: str
    total_time_ms: float | None
    bottlenecks: list[Bottleneck] = field(default_factory=list)
    node_summary: list[NodeTimeSummary] = field(default_factory=list)
    analyzed_at: str = ""

    def to_dict(self) -> dict:
        return {
            "query_id": self.query_id,
            "total_time_ms": round(self.total_time_ms, 3) if self.total_time_ms else None,
            "bottleneck_count": len(self.bottlenecks),
            "bottlenecks": [b.to_dict() for b in self.bottlenecks],
            "node_summary": [n.to_dict() for n in self.node_summary],
            "analyzed_at": self.analyzed_at,
        }


# ---------------------------------------------------------------------------
# 탐지 임계값
# ---------------------------------------------------------------------------

@dataclass
class DetectionThresholds:
    """병목 탐지 규칙의 조정 가능한 임계값."""

    # 노드 시간(TotalTime→ExecTime→… 순 첫 양수 값)이 전체 쿼리 시간에서 차지하는 비율 — "시간 지배" 판정 기준
    time_dominant_pct: float = 0.30
    # 최대/평균 인스턴스 시간 비율 — "데이터 스큐" 판정 기준
    skew_ratio: float = 3.0
    # 반환 행/읽은 행 비율이 이 값보다 낮으면 스캔이 "저선택도"
    selectivity_threshold: float = 0.01
    # 선택도 검사를 적용할 최소 읽기 바이트
    scan_bytes_min: int = 100 * 1024 * 1024  # 100 MB
    # Exchange DequeueTime 이 노드 전체 시간에서 차지하는 비율 — "네트워크 대기"
    network_wait_pct: float = 0.30
    # 조인 출력/입력 비율이 이 값 이상이면 "행 폭발"
    row_explosion_factor: float = 10.0
    # 실제/추정 행 비율이 이 배수를 넘으면 "카디널리티 오차"
    cardinality_error_factor: float = 10.0
    # PeakMemory / MemoryLimit 비율 — "메모리 압박"
    memory_pressure_pct: float = 0.80


# ---------------------------------------------------------------------------
# 탐지기
# ---------------------------------------------------------------------------

# Impala 버전별로 다른 시간 메트릭 이름 후보
_TIME_METRIC_NAMES = ["TotalTime", "ExecTime", "LocalTime", "TotalWallClockTime"]

# 행 수 메트릭 이름 후보
_ROWS_RETURNED_NAMES = ["RowsReturned", "RowsProduced"]
_ROWS_READ_NAMES = ["RowsRead", "NumRowsFetched"]
_ROWS_ESTIMATED_NAMES = ["EstimatedRows", "Cardinality"]


def _get_node_time_ns(node: ProfileNode) -> int | None:
    """노드에서 가용한 최선의 시간 메트릭을 나노초로 반환."""
    for name in _TIME_METRIC_NAMES:
        val = node.metric_ns(name)
        if val is not None and val > 0:
            return val
    return None


def _get_count(node: ProfileNode, candidates: list[str]) -> int | None:
    """후보 이름들 중 처음으로 존재하는 카운트 메트릭을 반환."""
    for name in candidates:
        val = node.metric_count(name)
        if val is not None:
            return val
    return None


def _find_fragment_label(profile: ParsedProfile, node: ProfileNode) -> str:
    """노드가 어느 프래그먼트에 속하는지 찾는다."""
    for frag in profile.fragments:
        if _node_in_tree(frag, node):
            return frag.detail or frag.label
    return "unknown"


def _node_in_tree(root: ProfileNode, target: ProfileNode) -> bool:
    """target 노드가 root 의 서브트리에 있는지 확인."""
    for child in root.children:
        if child is target:
            return True
        if _node_in_tree(child, target):
            return True
    return False


class BottleneckDetector:
    """파싱된 Impala 프로파일을 분석해 성능 병목을 탐지한다."""

    def __init__(self, thresholds: DetectionThresholds | None = None) -> None:
        self.t = thresholds or DetectionThresholds()

    def analyze(self, profile: ParsedProfile) -> BottleneckReport:
        """모든 탐지 규칙을 실행해 보고서를 생성한다."""
        total_time_ns = profile.total_time_ns
        total_time_ms = total_time_ns / 1_000_000 if total_time_ns else None

        report = BottleneckReport(
            query_id=profile.query_id,
            total_time_ms=total_time_ms,
            analyzed_at=datetime.now(timezone.utc).isoformat(),
        )

        # 노드별 시간 요약 구성
        for node in profile.all_nodes:
            node_time_ns = _get_node_time_ns(node)
            if node_time_ns is None:
                continue
            node_time_ms = node_time_ns / 1_000_000
            pct = (node_time_ns / total_time_ns * 100) if total_time_ns else 0

            frag_label = _find_fragment_label(profile, node)
            report.node_summary.append(NodeTimeSummary(
                node_id=node.node_id,
                node_type=node.node_type,
                fragment=frag_label,
                exec_time_ms=node_time_ms,
                pct_of_total=pct,
            ))

        # 시간 내림차순 정렬
        report.node_summary.sort(key=lambda n: n.exec_time_ms, reverse=True)

        # 모든 탐지 규칙 실행
        for node in profile.all_nodes:
            frag_label = _find_fragment_label(profile, node)
            report.bottlenecks.extend(self._check_time_dominant(node, total_time_ns, frag_label))
            report.bottlenecks.extend(self._check_data_skew(node, frag_label))
            report.bottlenecks.extend(self._check_spill(node, frag_label))
            report.bottlenecks.extend(self._check_low_selectivity(node, frag_label))
            report.bottlenecks.extend(self._check_network_wait(node, frag_label))
            report.bottlenecks.extend(self._check_row_explosion(node, frag_label))
            report.bottlenecks.extend(self._check_cardinality_error(node, frag_label))
            report.bottlenecks.extend(self._check_memory_pressure(node, frag_label))

        # 병목 정렬: critical → warning → info
        severity_order = {"critical": 0, "warning": 1, "info": 2}
        report.bottlenecks.sort(key=lambda b: severity_order.get(b.severity, 9))
        logger.debug("병목 분석 완료: query_id=%s nodes=%d timed_nodes=%d bottlenecks=%d",
                     profile.query_id, len(profile.all_nodes), len(report.node_summary),
                     len(report.bottlenecks))

        return report

    # ----- 탐지 규칙 -----

    def _check_time_dominant(
        self, node: ProfileNode, total_time_ns: int | None, fragment: str,
    ) -> list[Bottleneck]:
        """전체 쿼리 시간 중 과도한 비중을 차지하는 노드를 표시한다."""
        if not total_time_ns or total_time_ns == 0:
            return []
        node_time_ns = _get_node_time_ns(node)
        if node_time_ns is None:
            return []

        ratio = node_time_ns / total_time_ns
        if ratio < self.t.time_dominant_pct:
            return []

        pct = round(ratio * 100, 1)
        node_ms = round(node_time_ns / 1_000_000, 1)
        total_ms = round(total_time_ns / 1_000_000, 1)

        severity = "critical" if ratio >= 0.50 else "warning"

        return [Bottleneck(
            severity=severity,
            category="time_dominant",
            node_id=node.node_id,
            node_type=node.node_type,
            fragment=fragment,
            description=(
                f"노드 {node.node_id}:{node.node_type} 가 전체 쿼리 시간의 {pct}% 를 "
                f"차지({node_ms}ms / {total_ms}ms)"
            ),
            metrics={"exec_time_ms": node_ms, "total_time_ms": total_ms, "pct": pct},
            recommendation=_time_dominant_recommendation(node),
        )]

    def _check_data_skew(
        self, node: ProfileNode, fragment: str,
    ) -> list[Bottleneck]:
        """인스턴스 간 데이터 분포 불균형(스큐)을 탐지한다.

        ``node.instances`` 가 2개 이상일 때만 동작한다(파서가 Averaged Fragment 노드에 Instance 블록 노드를 연결).
        """
        if len(node.instances) < 2:
            return []

        times = []
        for inst in node.instances:
            t = _get_node_time_ns(inst)
            if t is not None:
                times.append(t)

        if len(times) < 2:
            return []

        avg_time = sum(times) / len(times)
        max_time = max(times)

        if avg_time == 0:
            return []

        ratio = max_time / avg_time
        if ratio < self.t.skew_ratio:
            return []

        return [Bottleneck(
            severity="critical",
            category="data_skew",
            node_id=node.node_id,
            node_type=node.node_type,
            fragment=fragment,
            description=(
                f"노드 {node.node_id}:{node.node_type} 데이터 스큐 — "
                f"가장 느린 인스턴스가 평균의 {ratio:.1f}배 "
                f"(max={max_time / 1_000_000:.1f}ms, avg={avg_time / 1_000_000:.1f}ms)"
            ),
            metrics={
                "max_instance_ms": round(max_time / 1_000_000, 1),
                "avg_instance_ms": round(avg_time / 1_000_000, 1),
                "skew_ratio": round(ratio, 2),
                "instance_count": len(times),
            },
            recommendation=(
                "데이터가 인스턴스 간 고르게 분산되지 않았습니다. 검토: "
                "(1) 조인 키/파티션 키가 한쪽으로 쏠렸는지 확인, "
                "(2) COMPUTE STATS 로 테이블 통계 갱신, "
                "(3) 데이터 재분배(repartition) 검토."
            ),
        )]

    def _check_spill(
        self, node: ProfileNode, fragment: str,
    ) -> list[Bottleneck]:
        """메모리 압박으로 연산자가 디스크로 spill 하는 경우를 탐지한다."""
        spill_count = _get_count(node, ["SpilledPartitions", "SpillCount", "NumSpilledPartitions"])
        if spill_count is None or spill_count == 0:
            return []

        spill_bytes = node.metric_bytes("SpilledBytes") or node.metric_bytes("SpillBytes")
        spill_mb = round(spill_bytes / 1_024 / 1_024, 1) if spill_bytes else None

        desc_parts = [
            f"노드 {node.node_id}:{node.node_type} 가 {spill_count}개 파티션을 디스크로 spill"
        ]
        if spill_mb:
            desc_parts.append(f"({spill_mb} MB)")

        return [Bottleneck(
            severity="warning",
            category="spill",
            node_id=node.node_id,
            node_type=node.node_type,
            fragment=fragment,
            description=" ".join(desc_parts),
            metrics={"spill_count": spill_count, "spill_mb": spill_mb},
            recommendation=(
                "연산자가 메모리 부족으로 디스크에 spill 했습니다. 검토: "
                "(1) 이 쿼리의 MEM_LIMIT 상향, "
                "(2) COMPUTE STATS 최신 여부 확인, "
                "(3) 쿼리 동시성 축소, "
                "(4) 더 선택적인 조건으로 데이터량 감소."
            ),
        )]

    def _check_low_selectivity(
        self, node: ProfileNode, fragment: str,
    ) -> list[Bottleneck]:
        """반환량 대비 훨씬 많은 데이터를 읽는 스캔 노드를 탐지한다."""
        if "SCAN" not in node.node_type:
            return []

        bytes_read = node.metric_bytes("BytesRead") or node.metric_bytes("TotalBytesRead")
        if bytes_read is None or bytes_read < self.t.scan_bytes_min:
            return []

        rows_returned = _get_count(node, _ROWS_RETURNED_NAMES)
        rows_read = _get_count(node, _ROWS_READ_NAMES)

        if rows_read is None or rows_read == 0 or rows_returned is None:
            return []

        selectivity = rows_returned / rows_read
        if selectivity >= self.t.selectivity_threshold:
            return []

        pct = round(selectivity * 100, 4)
        read_mb = round(bytes_read / 1_024 / 1_024, 1)

        return [Bottleneck(
            severity="warning",
            category="low_selectivity",
            node_id=node.node_id,
            node_type=node.node_type,
            fragment=fragment,
            description=(
                f"노드 {node.node_id}:{node.node_type} 가 {read_mb}MB 를 읽었지만 "
                f"행의 {pct}% 만 반환 "
                f"({rows_returned:,} / {rows_read:,})"
            ),
            metrics={
                "bytes_read_mb": read_mb,
                "rows_returned": rows_returned,
                "rows_read": rows_read,
                "selectivity_pct": pct,
            },
            recommendation=(
                "스캔이 필요량보다 훨씬 많은 데이터를 읽습니다. 검토: "
                "(1) 파티션 프루닝 조건 추가(WHERE partition_col = ...), "
                "(2) 조건을 스캔에 더 가깝게 푸시다운, "
                "(3) Parquet/ORC 컬럼 포맷으로 조건 푸시다운 강화, "
                "(4) 테이블 통계 최신화."
            ),
        )]

    def _check_network_wait(
        self, node: ProfileNode, fragment: str,
    ) -> list[Bottleneck]:
        """데이터 대기에 과도한 시간을 쓰는 exchange 노드를 탐지한다."""
        if "EXCHANGE" not in node.node_type:
            return []

        node_time_ns = _get_node_time_ns(node)
        dequeue_ns = node.metric_ns("DequeueTime") or node.metric_ns("DataArrivalWaitTime")
        if not node_time_ns or not dequeue_ns or node_time_ns == 0:
            return []

        ratio = dequeue_ns / node_time_ns
        if ratio < self.t.network_wait_pct:
            return []

        pct = round(ratio * 100, 1)
        wait_ms = round(dequeue_ns / 1_000_000, 1)

        return [Bottleneck(
            severity="warning",
            category="network_wait",
            node_id=node.node_id,
            node_type=node.node_type,
            fragment=fragment,
            description=(
                f"노드 {node.node_id}:{node.node_type} 가 시간의 {pct}% 를 "
                f"데이터 대기에 소비({wait_ms}ms)"
            ),
            metrics={"dequeue_time_ms": wait_ms, "wait_pct": pct},
            recommendation=(
                "Exchange 노드가 상류(upstream) 데이터를 기다리며 멈춰 있습니다. "
                "병목은 보내는 쪽 프래그먼트에 있을 가능성이 큽니다 — "
                "상류 노드의 느린 연산을 확인하세요."
            ),
        )]

    def _check_row_explosion(
        self, node: ProfileNode, fragment: str,
    ) -> list[Bottleneck]:
        """입력보다 훨씬 많은 행을 만드는 조인(행 폭발)을 탐지한다."""
        if "JOIN" not in node.node_type:
            return []

        rows_returned = _get_count(node, _ROWS_RETURNED_NAMES)
        if rows_returned is None:
            return []

        # probe / build 쪽 행 수
        probe_rows = _get_count(node, ["ProbeRows", "LeftChildRows"])
        build_rows = _get_count(node, ["BuildRows", "RightChildRows"])

        if probe_rows is None and build_rows is None:
            # 자식 노드에서 유추 시도
            if len(node.children) >= 2:
                probe_rows = _get_count(node.children[0], _ROWS_RETURNED_NAMES)
                build_rows = _get_count(node.children[1], _ROWS_RETURNED_NAMES)

        max_input = max(filter(None, [probe_rows, build_rows]), default=None)
        if max_input is None or max_input == 0:
            return []

        ratio = rows_returned / max_input
        if ratio < self.t.row_explosion_factor:
            return []

        return [Bottleneck(
            severity="warning",
            category="row_explosion",
            node_id=node.node_id,
            node_type=node.node_type,
            fragment=fragment,
            description=(
                f"노드 {node.node_id}:{node.node_type} 가 최대 입력보다 {ratio:.1f}배 많은 행 생성 "
                f"(출력 {rows_returned:,} vs 입력 {max_input:,})"
            ),
            metrics={
                "rows_returned": rows_returned,
                "max_input_rows": max_input,
                "explosion_ratio": round(ratio, 2),
            },
            recommendation=(
                "조인이 카테시안에 가까운 폭발을 일으킵니다. 검토: "
                "(1) 조인 조건 추가/정교화, "
                "(2) 다대다(M:N) 관계 여부 확인, "
                "(3) 조인 전에 한쪽을 필터링해 조합 수 감소."
            ),
        )]

    def _check_cardinality_error(
        self, node: ProfileNode, fragment: str,
    ) -> list[Bottleneck]:
        """추정 행 수와 실제 행 수의 큰 괴리를 탐지한다."""
        actual = _get_count(node, _ROWS_RETURNED_NAMES)
        estimated = _get_count(node, _ROWS_ESTIMATED_NAMES)

        if actual is None or estimated is None or estimated == 0:
            return []

        ratio = actual / estimated
        if (1 / self.t.cardinality_error_factor) <= ratio <= self.t.cardinality_error_factor:
            return []

        if ratio > 1:
            direction = "과소추정"
            factor = round(ratio, 1)
        else:
            direction = "과대추정"
            factor = round(1 / ratio, 1)

        return [Bottleneck(
            severity="info",
            category="cardinality_error",
            node_id=node.node_id,
            node_type=node.node_type,
            fragment=fragment,
            description=(
                f"노드 {node.node_id}:{node.node_type} — 옵티마이저가 행 수를 "
                f"{factor}배 {direction}(실제={actual:,}, 추정={estimated:,})"
            ),
            metrics={
                "actual_rows": actual,
                "estimated_rows": estimated,
                "error_ratio": round(ratio, 2),
            },
            recommendation=(
                "카디널리티 추정이 크게 어긋났습니다. 관련 테이블에 COMPUTE STATS 또는 "
                "COMPUTE INCREMENTAL STATS 를 실행해 옵티마이저에 더 정확한 통계를 주세요."
            ),
        )]

    def _check_memory_pressure(
        self, node: ProfileNode, fragment: str,
    ) -> list[Bottleneck]:
        """메모리 한도에 근접한 노드를 탐지한다."""
        peak_mem = node.metric_bytes("PeakMemoryUsage") or node.metric_bytes("PeakMemUsage")
        mem_limit = node.metric_bytes("MemoryLimit") or node.metric_bytes("MemLimit")

        if peak_mem is None or mem_limit is None or mem_limit == 0:
            return []

        ratio = peak_mem / mem_limit
        if ratio < self.t.memory_pressure_pct:
            return []

        peak_mb = round(peak_mem / 1_024 / 1_024, 1)
        limit_mb = round(mem_limit / 1_024 / 1_024, 1)
        pct = round(ratio * 100, 1)

        return [Bottleneck(
            severity="warning",
            category="memory_pressure",
            node_id=node.node_id,
            node_type=node.node_type,
            fragment=fragment,
            description=(
                f"노드 {node.node_id}:{node.node_type} 가 메모리 한도의 {pct}% 사용 "
                f"({peak_mb}MB / {limit_mb}MB)"
            ),
            metrics={"peak_memory_mb": peak_mb, "memory_limit_mb": limit_mb, "usage_pct": pct},
            recommendation=(
                "노드가 메모리 한도에 근접해 spill 하거나 실패할 수 있습니다. 검토: "
                "(1) MEM_LIMIT 상향, "
                "(2) 테이블 통계 최신 여부 확인, "
                "(3) 쿼리를 더 작은 단위로 분할, "
                "(4) 더 선택적인 조건 추가."
            ),
        )]


# ---------------------------------------------------------------------------
# 권고 헬퍼
# ---------------------------------------------------------------------------

def _time_dominant_recommendation(node: ProfileNode) -> str:
    """시간 지배 노드에 대해 노드 타입별 맞춤 권고를 생성한다."""
    nt = node.node_type

    if "SCAN" in nt:
        return (
            "스캔 노드가 병목입니다. 검토: "
            "(1) 파티션 프루닝 조건 추가, "
            "(2) 컬럼 포맷(Parquet/ORC) 사용, "
            "(3) COMPUTE STATS 최신화, "
            "(4) 스몰 파일 문제(작은 파일 과다) 확인."
        )
    if "JOIN" in nt:
        return (
            "조인 노드가 병목입니다. 검토: "
            "(1) 조인 순서 확인(작은 테이블을 build 쪽으로), "
            "(2) COMPUTE STATS 로 카디널리티 추정 정확화, "
            "(3) 옵티마이저가 순서를 잘못 고르면 STRAIGHT_JOIN 힌트 적용, "
            "(4) 조인 키의 데이터 스큐 확인."
        )
    if "AGGREGATE" in nt or "GROUP" in nt:
        return (
            "집계 노드가 병목입니다. 검토: "
            "(1) GROUP BY 컬럼 수 축소, "
            "(2) 집계 전 데이터 사전 필터링, "
            "(3) 고카디널리티 그룹핑 컬럼 여부 확인."
        )
    if "SORT" in nt:
        return (
            "정렬 노드가 병목입니다. 검토: "
            "(1) 전체 정렬이 불필요하면 LIMIT 추가, "
            "(2) spill 방지를 위해 메모리 증대, "
            "(3) ORDER BY 가 정말 필요한지 확인."
        )
    if "EXCHANGE" in nt:
        return (
            "Exchange(데이터 셔플)가 병목입니다. 검토: "
            "(1) 상류 노드의 느린 연산 확인, "
            "(2) 작은 테이블은 broadcast 조인 힌트 검토, "
            "(3) 노드 간 네트워크 대역폭 확인."
        )

    return (
        "이 노드가 쿼리 실행 시간을 지배합니다. "
        "노드의 입력 데이터량을 검토하고 상류 연산 최적화를 고려하세요."
    )
