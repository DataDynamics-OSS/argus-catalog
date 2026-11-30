# SPDX-License-Identifier: Apache-2.0
"""Impala 런타임 프로파일 파서.

Impala 가 생성하는 텍스트 런타임 프로파일을, 타입이 부여된 메트릭을 가진 **실행 노드 트리**로
구조화한다. 프로파일은 다음에서 얻을 수 있다(``impala_profile_fetcher`` 참고):
  - Impala daemon 웹 UI: GET http://<host>:25000/query_profile?query_id=<qid>&format=text
  - Cloudera Manager API:  GET /api/v{ver}/clusters/{c}/services/{s}/impalaQueries/{qid}?format=text

파서는 일부러 관대하게 동작한다 — 모르는 섹션/메트릭은 조용히 건너뛴다. 그래야 Impala/CDH/CDP
버전이 달라도 깨지지 않는다.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 자료 구조
# ---------------------------------------------------------------------------

# 시간 단위 → 나노초 환산 계수
_TIME_UNITS = {
    "h": 3_600_000_000_000,
    "m": 60_000_000_000,
    "s": 1_000_000_000,
    "ms": 1_000_000,
    "us": 1_000,
    "ns": 1,
}

# 바이트 단위 → 바이트 환산 계수
_BYTE_UNITS = {
    "B": 1,
    "KB": 1_024,
    "MB": 1_024**2,
    "GB": 1_024**3,
    "TB": 1_024**4,
}


@dataclass
class ProfileMetric:
    """프로파일 노드에서 추출한 메트릭 한 개."""

    name: str
    raw_value: str
    numeric_value: float | None = None
    unit: str | None = None  # "ns", "bytes", "count", "pct"

    def to_dict(self) -> dict:
        """API 응답용 dict — 수치·단위는 해석된 경우에만 포함."""
        d: dict = {"name": self.name, "raw_value": self.raw_value}
        if self.numeric_value is not None:
            d["numeric_value"] = self.numeric_value
        if self.unit:
            d["unit"] = self.unit
        return d


@dataclass
class ProfileNode:
    """프로파일 트리의 실행 노드 한 개."""

    node_type: str  # HDFS_SCAN_NODE, HASH_JOIN_NODE, EXCHANGE_NODE 등
    node_id: int | None = None
    label: str = ""
    detail: str = ""  # 부가 정보(예: 조인 타입, 테이블명)
    metrics: dict[str, ProfileMetric] = field(default_factory=dict)
    children: list[ProfileNode] = field(default_factory=list)
    # 인스턴스 단위 세부(평균 vs 개별 비교용). Averaged Fragment 의 노드에만 채워지며, 원소는
    # 비평균 Fragment 의 Instance 블록에서 같은 node_id 를 가진 노드(자식 없음, detail 에 host)다.
    instances: list[ProfileNode] = field(default_factory=list)

    # 편의 접근자
    def metric_ns(self, name: str) -> int | None:
        """시간 메트릭 값을 나노초(int)로 반환."""
        m = self.metrics.get(name)
        if m and m.unit == "ns" and m.numeric_value is not None:
            return int(m.numeric_value)
        return None

    def metric_bytes(self, name: str) -> int | None:
        """바이트 메트릭 값을 반환."""
        m = self.metrics.get(name)
        if m and m.unit == "bytes" and m.numeric_value is not None:
            return int(m.numeric_value)
        return None

    def metric_count(self, name: str) -> int | None:
        """카운트 메트릭 값을 반환."""
        m = self.metrics.get(name)
        if m and m.unit == "count" and m.numeric_value is not None:
            return int(m.numeric_value)
        return None

    def to_dict(self) -> dict:
        """노드와 하위 트리(children·instances)를 재귀적으로 dict 로 변환."""
        d: dict = {
            "node_type": self.node_type,
            "label": self.label,
        }
        if self.node_id is not None:
            d["node_id"] = self.node_id
        if self.detail:
            d["detail"] = self.detail
        if self.metrics:
            d["metrics"] = {k: v.to_dict() for k, v in self.metrics.items()}
        if self.children:
            d["children"] = [c.to_dict() for c in self.children]
        if self.instances:
            d["instances"] = [i.to_dict() for i in self.instances]
        return d


@dataclass
class ParsedProfile:
    """파싱 완료된 Impala 쿼리 프로파일 전체."""

    query_id: str = ""
    query_type: str | None = None
    query_state: str | None = None
    total_time_ns: int | None = None
    planning_time_ns: int | None = None
    fragments: list[ProfileNode] = field(default_factory=list)
    summary: dict[str, str] = field(default_factory=dict)
    raw_text: str = ""
    # 모든 실행 노드를 평탄화한 목록(순회 편의용)
    all_nodes: list[ProfileNode] = field(default_factory=list)

    def to_dict(self) -> dict:
        """API 응답용 dict — 시간은 ms 로 환산(소수 3자리), raw_text·all_nodes 는 제외."""
        d: dict = {"query_id": self.query_id}
        if self.query_type:
            d["query_type"] = self.query_type
        if self.query_state:
            d["query_state"] = self.query_state
        if self.total_time_ns is not None:
            d["total_time_ms"] = round(self.total_time_ns / 1_000_000, 3)
        if self.planning_time_ns is not None:
            d["planning_time_ms"] = round(self.planning_time_ns / 1_000_000, 3)
        if self.summary:
            d["summary"] = self.summary
        if self.fragments:
            d["fragments"] = [f.to_dict() for f in self.fragments]
        return d


# ---------------------------------------------------------------------------
# 메트릭 값 파서
# ---------------------------------------------------------------------------

# 시간 값 패턴 — "1h2m3s456ms", "123.456ms", "1s234ms", "0.000ns" 등.
# 그룹 순서: 시·분·초·ms·us·ns. 분 뒤의 (?!s) 는 "ms" 의 m 을 분으로 오인하지 않게 한다.
_RE_TIME = re.compile(
    r"(?:(\d+)h)?\s*(?:(\d+)m(?!s))?\s*(?:(\d+(?:\.\d+)?)s)?\s*"
    r"(?:(\d+(?:\.\d+)?)ms)?\s*(?:(\d+(?:\.\d+)?)us)?\s*(?:(\d+(?:\.\d+)?)ns)?",
)

# 바이트 값 패턴 — "1.23 GB", "456 MB", "0 B", "1.23GB" 등
_RE_BYTES = re.compile(r"([\d.]+)\s*(TB|GB|MB|KB|B)\b")

# 퍼센트 값 패턴 — "12.34%"
_RE_PCT = re.compile(r"([\d.]+)%")

# 노드 라벨 패턴 — "03:HASH_JOIN_NODE [INNER JOIN, BROADCAST]"
_RE_NODE = re.compile(
    r"(\d+):(\w+(?:_NODE|_SINK|SCAN)?\w*)"
    r"(?:\s*\[([^\]]*)\])?"
    r"(?:\s*\[([^\]]*)\])?",
)

# 프래그먼트 헤더 패턴 — "Averaged Fragment F01"
_RE_FRAGMENT = re.compile(r"(?:Averaged\s+)?Fragment\s+(F\d+)")

# 인스턴스 헤더 패턴 — "Instance ... (host=node1:22000)"
_RE_INSTANCE = re.compile(r"Instance\s+\S+\s*\(host=([^)]+)\)")

# 메트릭 라인 — "   - MetricName: value" (이름에 공백 허용, 콜론 뒤 공백 필수)
_RE_METRIC = re.compile(r"^\s*-\s+(\w[\w\s]*\w|\w+):\s+(.+)$")

# 요약 키-값 — "  Key: Value"
_RE_SUMMARY_KV = re.compile(r"^\s{2,}(\w[\w\s]*\w|\w+):\s+(.+)$")

# 쿼리 ID 패턴
_RE_QUERY_ID = re.compile(r"Query\s*\(id=([^)]+)\)")


def parse_time_value(raw: str) -> tuple[float | None, str | None]:
    """시간 문자열을 나노초로 파싱한다.

    처리 예: "1h2m3s456ms", "123.456ms", "1s234ms", "0.000ns".
    반환: (나노초, "ns") 또는 (None, None).
    """
    raw = raw.strip()
    m = _RE_TIME.fullmatch(raw)
    if not m:
        # 부분 매치 시도
        m = _RE_TIME.search(raw)
        if not m or not any(m.groups()):
            return None, None

    total_ns: float = 0
    hours, mins, secs, ms, us, ns = m.groups()
    if hours:
        total_ns += float(hours) * _TIME_UNITS["h"]
    if mins:
        total_ns += float(mins) * _TIME_UNITS["m"]
    if secs:
        total_ns += float(secs) * _TIME_UNITS["s"]
    if ms:
        total_ns += float(ms) * _TIME_UNITS["ms"]
    if us:
        total_ns += float(us) * _TIME_UNITS["us"]
    if ns:
        total_ns += float(ns) * _TIME_UNITS["ns"]

    if total_ns == 0 and not any([hours, mins, secs, ms, us, ns]):
        return None, None

    return total_ns, "ns"


def parse_byte_value(raw: str) -> tuple[float | None, str | None]:
    """바이트 문자열을 바이트 수로 파싱한다.

    처리 예: "1.23 GB", "456 MB", "0 B".
    반환: (바이트, "bytes") 또는 (None, None).
    """
    m = _RE_BYTES.search(raw.strip())
    if not m:
        return None, None
    value = float(m.group(1))
    unit = m.group(2)
    return value * _BYTE_UNITS[unit], "bytes"


def parse_count_value(raw: str) -> tuple[float | None, str | None]:
    """수치 카운트 값을 파싱한다.

    처리 예: "1234", "1.23K", "1.23M", 콤마 포함 정수 "1,234,567".
    반환: (카운트, "count") 또는 (None, None).
    """
    raw = raw.strip()

    # K/M/B 접미사 처리
    m = re.match(r"^([\d.]+)\s*([KMB])$", raw)
    if m:
        value = float(m.group(1))
        suffix = m.group(2)
        multipliers = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}
        return value * multipliers[suffix], "count"

    # 일반 정수(콤마 포함 가능) 처리
    cleaned = raw.replace(",", "")
    try:
        return float(cleaned), "count"
    except ValueError:
        return None, None


def parse_metric_value(name: str, raw: str) -> ProfileMetric:
    """메트릭 값을 파싱한다 — 이름과 값 형태로 타입을 자동 추론."""
    raw = raw.strip()

    # 시간 메트릭(이름 힌트 또는 값 형태)
    time_hints = {"Time", "Latency", "Duration", "Wait", "Delay"}
    if any(h in name for h in time_hints) or re.search(r"\d+[hms]", raw):
        val, unit = parse_time_value(raw)
        if val is not None:
            return ProfileMetric(name=name, raw_value=raw, numeric_value=val, unit=unit)

    # 바이트 메트릭
    byte_hints = {"Bytes", "Memory", "Buffer", "Spill", "DataSize"}
    if any(h in name for h in byte_hints) or _RE_BYTES.search(raw):
        val, unit = parse_byte_value(raw)
        if val is not None:
            return ProfileMetric(name=name, raw_value=raw, numeric_value=val, unit=unit)

    # 퍼센트
    pct_match = _RE_PCT.fullmatch(raw)
    if pct_match:
        return ProfileMetric(
            name=name, raw_value=raw,
            numeric_value=float(pct_match.group(1)), unit="pct",
        )

    # 카운트(행 수, 파티션 수 등)
    val, unit = parse_count_value(raw)
    if val is not None:
        return ProfileMetric(name=name, raw_value=raw, numeric_value=val, unit=unit)

    # 폴백: 수치 해석 없이 원문 문자열만 보관
    return ProfileMetric(name=name, raw_value=raw)


# ---------------------------------------------------------------------------
# 프로파일 텍스트 파서
# ---------------------------------------------------------------------------

class ImpalaProfileParser:
    """Impala 텍스트 형식 런타임 프로파일을 구조화 데이터로 파싱한다."""

    def parse(self, profile_text: str) -> ParsedProfile:
        """Impala 런타임 프로파일 텍스트 전체를 파싱한다."""
        result = ParsedProfile(raw_text=profile_text)

        lines = profile_text.splitlines()
        idx = 0

        # 첫 줄에서 쿼리 ID 추출
        if lines:
            m = _RE_QUERY_ID.search(lines[0])
            if m:
                result.query_id = m.group(1)

        # Summary 섹션 파싱
        idx = self._parse_summary(lines, idx, result)

        # 실행 프로파일(프래그먼트/노드) 파싱
        pending_instances = self._parse_fragments(lines, idx, result)
        # Instance 블록 노드를 Averaged Fragment 의 같은 노드 instances 로 연결(중복 집계 방지)
        self._attach_instances(result, pending_instances)

        # Summary 에서 핵심 타이밍 추출
        if "TotalTime" in result.summary:
            val, _ = parse_time_value(result.summary["TotalTime"])
            if val is not None:
                result.total_time_ns = int(val)
        if "PlanningTime" in result.summary:
            val, _ = parse_time_value(result.summary["PlanningTime"])
            if val is not None:
                result.planning_time_ns = int(val)

        # Summary 에서 쿼리 타입/상태 추출
        result.query_type = result.summary.get("Query Type")
        result.query_state = result.summary.get("Query State")

        # 모든 노드를 all_nodes 로 평탄화
        result.all_nodes = self._flatten_nodes(result.fragments)
        logger.debug("Impala 프로파일 파싱: query_id=%s lines=%d summary_keys=%d fragments=%d nodes=%d",
                     result.query_id, len(lines), len(result.summary), len(result.fragments),
                     len(result.all_nodes))

        return result

    def _parse_summary(
        self, lines: list[str], start: int, result: ParsedProfile,
    ) -> int:
        """Summary 섹션을 파싱하고, 그 다음 줄 인덱스를 반환한다."""
        in_summary = False
        idx = start

        for idx, line in enumerate(lines[start:], start=start):
            stripped = line.strip()

            if stripped == "Summary:":
                in_summary = True
                continue

            if in_summary:
                # 실행 프로파일/프래그먼트 헤더를 만나면 Summary 종료(그 외 줄은 KV 패턴만 수집)
                if stripped.startswith("Execution Profile"):
                    return idx
                if _RE_FRAGMENT.match(stripped):
                    return idx

                m = _RE_SUMMARY_KV.match(line)
                if m:
                    result.summary[m.group(1).strip()] = m.group(2).strip()

        return idx

    def _parse_fragments(
        self, lines: list[str], start: int, result: ParsedProfile,
    ) -> list[tuple[ProfileNode, ProfileNode]]:
        """프로파일에서 프래그먼트/노드 섹션을 파싱한다(들여쓰기 깊이로 부모-자식 결정).

        ``Instance ... (host=...)`` 블록은 INSTANCE 의사 노드 아래에 모으고 프래그먼트 트리에는
        붙이지 않는다. 반환값은 (소속 프래그먼트, INSTANCE 의사 노드) 목록 — ``_attach_instances`` 가 처리.
        """
        current_fragment: ProfileNode | None = None
        node_stack: list[tuple[int, ProfileNode]] = []  # (들여쓰기, 노드)
        pending: list[tuple[ProfileNode, ProfileNode]] = []  # (프래그먼트, INSTANCE 의사 노드)

        for line in lines[start:]:
            if not line.strip():
                continue

            indent = len(line) - len(line.lstrip())
            stripped = line.strip()

            # 프래그먼트 헤더
            frag_match = _RE_FRAGMENT.match(stripped)
            if frag_match:
                current_fragment = ProfileNode(
                    node_type="FRAGMENT",
                    label=stripped,
                    detail=frag_match.group(1),
                )
                result.fragments.append(current_fragment)
                node_stack = []
                continue

            # 인스턴스 헤더: INSTANCE 의사 노드를 스택 루트로 두고 그 아래 노드·메트릭을 모은다
            # (프래그먼트 트리에는 붙이지 않음 — 파싱 후 _attach_instances 가 연결)
            inst_match = _RE_INSTANCE.match(stripped)
            if inst_match and current_fragment:
                inst = ProfileNode(node_type="INSTANCE", label=stripped,
                                   detail=f"host={inst_match.group(1)}")
                pending.append((current_fragment, inst))
                node_stack = [(indent, inst)]
                continue
            if inst_match:
                continue

            # 노드 라벨
            node_match = _RE_NODE.match(stripped)
            if node_match:
                node_id = int(node_match.group(1))
                node_type = node_match.group(2)
                detail_parts = []
                if node_match.group(3):
                    detail_parts.append(node_match.group(3))
                if node_match.group(4):
                    detail_parts.append(node_match.group(4))

                node = ProfileNode(
                    node_type=node_type,
                    node_id=node_id,
                    label=stripped,
                    detail=", ".join(detail_parts),
                )

                # 들여쓰기가 같거나 더 깊은 노드를 스택에서 제거
                while node_stack and node_stack[-1][0] >= indent:
                    node_stack.pop()

                if node_stack:
                    node_stack[-1][1].children.append(node)
                elif current_fragment:
                    current_fragment.children.append(node)

                node_stack.append((indent, node))
                continue

            # 메트릭 라인
            metric_match = _RE_METRIC.match(stripped)
            if metric_match and node_stack:
                name = metric_match.group(1).strip()
                raw_value = metric_match.group(2).strip()
                metric = parse_metric_value(name, raw_value)
                node_stack[-1][1].metrics[name] = metric
                continue

            # 프래그먼트 레벨 메트릭(스택에 노드가 없을 때)
            if metric_match and current_fragment and not node_stack:
                metric_m = metric_match
                name = metric_m.group(1).strip()
                raw_value = metric_m.group(2).strip()
                metric = parse_metric_value(name, raw_value)
                current_fragment.metrics[name] = metric

        return pending

    def _attach_instances(
        self, result: ParsedProfile, pending: list[tuple[ProfileNode, ProfileNode]],
    ) -> None:
        """Instance 블록 노드를 같은 Fragment ID 의 Averaged Fragment 노드(node_id 일치) instances 에 붙인다.

        붙인 노드는 자식을 비우고 detail 에 host 를 덧붙인다 — fragment 트리·all_nodes 에는 들어가지
        않으므로 같은 노드가 중복 집계되지 않는다. 대응하는 Averaged Fragment 가 없으면(단일 인스턴스
        프로파일 등) 예전처럼 인스턴스 아래 노드를 그 fragment 트리에 그대로 붙인다.
        """
        averaged: dict[str, ProfileNode] = {}
        for frag in result.fragments:
            if frag.label.startswith("Averaged"):
                averaged.setdefault(frag.detail, frag)

        def _collect(roots: list[ProfileNode]) -> list[ProfileNode]:
            out: list[ProfileNode] = []
            for n in roots:
                out.append(n)
                out.extend(_collect(n.children))
            return out

        linked = 0
        for frag, inst in pending:
            avg_frag = None if frag.label.startswith("Averaged") else averaged.get(frag.detail)
            if avg_frag is None:
                frag.children.extend(inst.children)
                continue
            by_id = {n.node_id: n for n in _collect(avg_frag.children) if n.node_id is not None}
            for node in _collect(inst.children):
                node.children = []
                target = by_id.get(node.node_id)
                if target is None:
                    logger.debug("Impala 인스턴스 노드에 대응하는 평균 노드 없음: fragment=%s node_id=%s",
                                 frag.detail, node.node_id)
                    continue
                node.detail = ", ".join(p for p in (node.detail, inst.detail) if p)
                target.instances.append(node)
                linked += 1
        if pending:
            logger.debug("Impala 인스턴스 연결: instance_blocks=%d linked_nodes=%d", len(pending), linked)

    def _flatten_nodes(self, fragments: list[ProfileNode]) -> list[ProfileNode]:
        """모든 프래그먼트의 실행 노드를 재귀적으로 모은다(instances 는 제외)."""
        nodes: list[ProfileNode] = []

        def _walk(node: ProfileNode) -> None:
            if node.node_type != "FRAGMENT":
                nodes.append(node)
            for child in node.children:
                _walk(child)
            # instances(인스턴스별 노드)는 평균 노드와 같은 노드이므로 all_nodes 에 넣지 않는다

        for frag in fragments:
            for child in frag.children:
                _walk(child)

        return nodes
