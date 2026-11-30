#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""물류 표준사전 · 용어집 시드 (TODO-053).

같은 폴더의 JSON(사전 · 단어 · 도메인 · 용어 · 코드 그룹 · 용어집)을 카탈로그 API 로 적재한다. 형식 · 인증 · 옵션은
반도체 시드(``../semiconductor/seed_semiconductor.py``)와 같고, 공용 로더는 ``../domain_seed.py`` 다. 다시 실행해도
이미 있는 항목은 건너뛴다(멱등).

Usage:
    ARGUS_CATALOG_API_KEY=argus_sk_... python seed_logistics.py   # API 키(권장)
    python seed_logistics.py --base-url http://localhost:4600 --username admin
    python seed_logistics.py --dry-run                             # API 호출 없이 데이터 검증만
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from domain_seed import main  # noqa: E402

if __name__ == "__main__":
    main("logistics", "물류")
