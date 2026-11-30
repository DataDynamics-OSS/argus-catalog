# SPDX-License-Identifier: Apache-2.0
"""스키마 키 플래그 자동 계산 — 화면 ``features/datasets/schema-key-flags.ts`` 의 ``applyKeyFlags`` 와 같은 규칙.

- 고유(is_unique): 단일 컬럼 PK 면 true 로 채운다. 복합 PK 의 일부 컬럼은 단독으로 유일하지 않으므로 채우지 않는다
  (ERD 가 is_unique 로 1:1 을 판정 — 수집 ``sync.py`` 와 같은 기준).
- 인덱스(is_indexed): PK · 고유면 true. 그 밖에 인덱스라고 적힌 컬럼(``index_from_source``)은 유지한다(DEF-DSET-002).

Excel 일괄 등록(TODO-CAT-008, design/dataset-bulk-import-design.md 4.5)이 쓴다. 규칙을 바꾸면 화면 쪽도 함께 바꾼다.
"""

from __future__ import annotations


def apply_key_flags(rows: list[dict]) -> list[dict]:
    """``is_primary_key`` · ``is_unique`` · ``is_indexed``("true"/"false") 를 채운 새 목록. 입력은 바꾸지 않는다.

    행의 ``index_from_source``(bool)가 참이면 PK · 고유가 아니어도 인덱스로 둔다. 결과 행에서는 이 키를 뺀다.
    """
    pk_count = sum(1 for r in rows if r.get("is_primary_key") == "true")
    out: list[dict] = []
    for r in rows:
        row = dict(r)
        explicit_index = bool(row.pop("index_from_source", False))
        if row.get("is_primary_key") == "true" and pk_count == 1:
            row["is_unique"] = "true"
        keyed = row.get("is_primary_key") == "true" or row.get("is_unique") == "true"
        row["is_indexed"] = "true" if keyed or explicit_index else "false"
        out.append(row)
    return out
