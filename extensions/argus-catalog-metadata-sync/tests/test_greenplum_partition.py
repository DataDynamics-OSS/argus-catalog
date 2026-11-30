# SPDX-License-Identifier: Apache-2.0
"""Greenplum 파티션 탐지 회귀 — GP7 에서는 GP6 카탈로그(pg_partition)를 조회하지 않는다.

예전에는 GP7 비파티션 테이블(GP7 쿼리 0건)에서 GP6 쿼리로 넘어가 오류가 났고, 그 오류를 삼키면서
커넥션 트랜잭션이 aborted 로 남아 같은 DB 의 이후 테이블이 전부 InFailedSqlTransaction 으로 실패했다.
"""

from contextlib import nullcontext

from sync.datasources.greenplum import sync as gp


class _Conn:
    def __init__(self, gp7_rows):
        self.gp7_rows = gp7_rows
        self.queries = []

    def begin_nested(self):
        return nullcontext()

    def execute(self, stmt, params=None):
        self.queries.append(stmt)
        if stmt is gp._SQL_PARTITION_GP6:
            raise RuntimeError('relation "pg_partition" does not exist')
        rows = self.gp7_rows

        class _R:
            def fetchall(self_inner):
                return rows
        return _R()


def _sync(gp7: bool):
    s = gp.GreenplumMetadataSync.__new__(gp.GreenplumMetadataSync)
    s._has_gp7_partitions = gp7
    return s


def test_gp7_non_partitioned_table_does_not_query_gp6_catalog():
    conn = _Conn(gp7_rows=[])
    assert _sync(True)._get_partition_info(conn, 1) == {}
    assert gp._SQL_PARTITION_GP6 not in conn.queries


def test_gp6_missing_catalog_is_swallowed():
    conn = _Conn(gp7_rows=[])
    assert _sync(False)._get_partition_info(conn, 1) == {}
