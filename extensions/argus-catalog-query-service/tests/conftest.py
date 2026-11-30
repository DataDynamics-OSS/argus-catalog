# SPDX-License-Identifier: Apache-2.0
"""테스트는 sqlite 파일 DB 로 격리한다. query_service import 전에 env 를 설정해야
config.settings 싱글톤이 sqlite 를 보도록 한다.
"""

import os
import tempfile

_fd, _path = tempfile.mkstemp(suffix=".db")
os.close(_fd)
os.environ["ARGUS_DB_TYPE"] = "sqlite"
os.environ["ARGUS_DB_NAME"] = _path

import pytest  # noqa: E402

from query_service.config import settings  # noqa: E402
from query_service.database import init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _db():
    # 테스트는 방금 넣은 행을 바로 처리해야 하므로 lineage 수집 grace 를 끈다(grace 자체는 별도 테스트)
    settings.lineage_ingest_grace_sec = 0
    init_db(settings, create_all=True)
    yield
    try:
        os.unlink(_path)
    except OSError:
        pass
