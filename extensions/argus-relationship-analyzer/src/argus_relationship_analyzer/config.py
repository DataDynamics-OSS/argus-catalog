# SPDX-License-Identifier: Apache-2.0
"""analyzer 설정 — DB 연결만 필요(카탈로그 HTTP/소스 어댑터 불필요).

독립 실행 시 env(ARGUS_DB_*)에서 읽고, 임베드 호출(metadata-sync 의 recompute)에서는
database_url 을 직접 주입한다. ``ARGUS_DB_TYPE`` = postgresql(기본) | mariadb | mysql.
"""

from __future__ import annotations

import os
from urllib.parse import quote


class AnalyzerSettings:
    """analyzer 설정 — ``database_url`` 을 주면 그것을, 없으면 ``ARGUS_DB_*`` 환경변수로 조립한다."""

    def __init__(self, database_url: str | None = None):
        self._url = database_url
        self.db_type = os.environ.get("ARGUS_DB_TYPE", "postgresql").strip().lower()
        self.db_host = os.environ.get("ARGUS_DB_HOST", "localhost")
        default_port = "3306" if self.db_type in ("mariadb", "mysql") else "5432"
        self.db_port = os.environ.get("ARGUS_DB_PORT", default_port)
        self.db_name = os.environ.get("ARGUS_DB_NAME", "argus_catalog")
        self.db_username = os.environ.get("ARGUS_DB_USER", "argus")
        self.db_password = os.environ.get("ARGUS_DB_PASSWORD", "argus")
        # analyze 안전 지연(초) — received_at 이 이 시간 이상 지난 이벤트만 읽는다(커밋 순서 역전 대비).
        self.ingest_grace_seconds = int(os.environ.get("ARGUS_RELATIONSHIP_INGEST_GRACE_SECONDS", "120"))
        # 진행 중(Hive RUNNING) 쿼리를 기다리는 최대 시간(초). 넘으면 종료 이벤트 유실로 보고 건너뛴다(DEF-006).
        self.running_grace_seconds = int(
            os.environ.get("ARGUS_RELATIONSHIP_RUNNING_GRACE_SECONDS", str(24 * 3600)))
        # 관측치 보존 기간(일). rollup 시작 시 observed_at 이 이보다 오래된 관측치를 삭제한다
        # (append-only staging 무한 증가 방지). 0 이하 = 비활성(무기한 보존).
        # 관계(join_count 등)는 "보존 기간 내 관측" 기준이 되며, first_seen_at 은 기존 값이 유지된다.
        self.observation_retention_days = int(
            os.environ.get("ARGUS_RELATIONSHIP_OBSERVATION_RETENTION_DAYS", "90"))

    @property
    def database_url(self) -> str:
        """SQLAlchemy URL — mariadb/mysql 이 아니면 모두 PostgreSQL 로 본다(비밀번호 포함, 로그 금지)."""
        if self._url:
            return self._url
        user = quote(str(self.db_username), safe="")
        pwd = quote(str(self.db_password), safe="")
        if self.db_type in ("mariadb", "mysql"):
            return f"mysql+pymysql://{user}:{pwd}@{self.db_host}:{self.db_port}/{self.db_name}"
        return f"postgresql+psycopg2://{user}:{pwd}@{self.db_host}:{self.db_port}/{self.db_name}"
