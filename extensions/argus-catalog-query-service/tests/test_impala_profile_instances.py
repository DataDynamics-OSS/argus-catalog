# SPDX-License-Identifier: Apache-2.0
"""Impala 프로파일 파서 회귀 — Instance 블록 노드를 평균 노드 instances 로 연결(중복 집계 없음, 스큐 탐지)."""

from query_service.collectors.impala_profile_parser import ImpalaProfileParser
from query_service.collectors.impala_bottleneck import BottleneckDetector

_PROFILE = """Query (id=abc:def):
  Summary:
    Query Type: QUERY
    TotalTime: 10s000ms
Execution Profile abc:def:(Total: 10s)
  Averaged Fragment F00:(Total: 5s)
    00:SCAN HDFS_NODE (id=0):(Total: 5s)
       - RowsReturned: 100
       - TotalTime: 5s000ms
  Fragment F00:
    Instance a1:b1 (host=node1:22000):(Total: 9s)
      00:SCAN HDFS_NODE (id=0):(Total: 9s)
         - RowsReturned: 190
         - TotalTime: 9s000ms
    Instance a2:b2 (host=node2:22000):(Total: 1s)
      00:SCAN HDFS_NODE (id=0):(Total: 1s)
         - RowsReturned: 10
         - TotalTime: 1s000ms
    Instance a3:b3 (host=node3:22000):(Total: 1s)
      00:SCAN HDFS_NODE (id=0):(Total: 1s)
         - RowsReturned: 10
         - TotalTime: 1s000ms
    Instance a4:b4 (host=node4:22000):(Total: 1s)
      00:SCAN HDFS_NODE (id=0):(Total: 1s)
         - RowsReturned: 10
         - TotalTime: 1s000ms
    Instance a5:b5 (host=node5:22000):(Total: 1s)
      00:SCAN HDFS_NODE (id=0):(Total: 1s)
         - RowsReturned: 10
         - TotalTime: 1s000ms
"""


def test_instances_attached_to_averaged_node_without_duplicates():
    p = ImpalaProfileParser().parse(_PROFILE)
    # 평균 노드 1개만 all_nodes 에 — 인스턴스 노드는 중복 집계하지 않는다
    assert len(p.all_nodes) == 1
    avg = p.all_nodes[0]
    assert avg.node_id == 0
    assert avg.metric_ns("TotalTime") == 5_000_000_000
    assert len(avg.instances) == 5
    assert [i.metric_ns("TotalTime") for i in avg.instances] == [9e9, 1e9, 1e9, 1e9, 1e9]
    assert "host=node1:22000" in avg.instances[0].detail
    # 비평균 Fragment 트리에는 노드가 붙지 않는다
    non_avg = [f for f in p.fragments if not f.label.startswith("Averaged")]
    assert all(not f.children for f in non_avg)


def test_data_skew_detected_from_instances():
    # 최대 9s / 평균 2.6s ≈ 3.5배 ≥ 기본 skew_ratio(3.0)
    report = BottleneckDetector().analyze(ImpalaProfileParser().parse(_PROFILE))
    assert any(b.category == "data_skew" and b.node_id == 0 for b in report.bottlenecks)
    # node_summary 에도 노드가 한 번만 나온다
    assert len([s for s in report.node_summary if s.node_id == 0]) == 1


def test_instance_without_averaged_fragment_keeps_old_tree():
    text = """Query (id=x:y):
  Summary:
    TotalTime: 1s000ms
Execution Profile x:y:(Total: 1s)
  Fragment F01:
    Instance a1:b1 (host=node1:22000):(Total: 1s)
      01:SCAN HDFS_NODE (id=1):(Total: 1s)
         - TotalTime: 1s000ms
"""
    p = ImpalaProfileParser().parse(text)
    # 대응하는 Averaged Fragment 가 없으면 예전처럼 fragment 트리에 붙는다
    assert [n.node_id for n in p.all_nodes] == [1]
    assert p.fragments[0].children[0].node_id == 1
