# SPDX-License-Identifier: Apache-2.0
"""컬럼 lineage 엔트리 → 테이블 엣지(source_table → target_table) 매칭.

컬럼 매핑은 **그 컬럼이 실제로 온 소스 테이블의 엣지**에 붙어야 한다. 백엔드는
``argus_column_lineage`` 를 ``query_lineage.source_dataset_id`` 로 묶어 보여주므로, ``A JOIN B → T``
에서 B 컬럼을 A→T 엣지에 붙이면 UI 가 B 컬럼을 A 데이터셋 아래에 그린다.

엣지 테이블명(hook 권위 io 또는 파서 결과)과 파서 컬럼의 테이블명은 표기가 다를 수 있어
대소문자·따옴표를 무시하고, db 미지정 이름은 테이블명 접미 일치가 **유일할 때만** 인정한다.
"""

from __future__ import annotations

from typing import Sequence


def _norm(name: str | None) -> str:
    """비교용 정규화 — 소문자화하고 각 파트의 백틱·따옴표·대괄호·공백을 벗긴다."""
    return ".".join(p.strip('`"[] ') for p in (name or "").strip().lower().split("."))


def _match(candidates: list[int], names: Sequence[str], wanted: str) -> list[int]:
    """``candidates`` 중 ``names[i]`` 가 ``wanted`` 와 일치하는 인덱스(정확 일치 우선)."""
    w = _norm(wanted)
    exact = [i for i in candidates if _norm(names[i]) == w]
    if exact:
        return exact
    # 한쪽만 db 한정(``a`` vs ``db.a``) — 마지막 파트(테이블명)가 같고 그게 유일할 때만
    tail = w.rsplit(".", 1)[-1]
    loose = [i for i in candidates
             if ("." not in w or "." not in _norm(names[i]))
             and _norm(names[i]).rsplit(".", 1)[-1] == tail]
    return loose if len({_norm(names[i]) for i in loose}) == 1 else []


def pick_edge(edges: Sequence[tuple[str, str]], source_table: str, target_table: str) -> int | None:
    """``edges[i] = (source_table, target_table)`` 중 컬럼 엔트리가 붙을 엣지 인덱스.

    - 타깃: 엔트리 타깃이 비었고 엣지 타깃이 하나뿐이면 그것, 아니면 이름 매칭(없으면 ``None``
      — 예: 조인키 엔트리의 '타깃'은 소스 테이블이라 어떤 엣지에도 속하지 않음).
    - 소스: 엔트리 소스가 비었으면(상수/미해결) 후보 엣지가 하나일 때만, 아니면 이름 매칭.
    애매하면 ``None`` — 엉뚱한 엣지에 붙이느니 버린다.
    """
    all_idx = list(range(len(edges)))
    tgt_names = [e[1] for e in edges]
    src_names = [e[0] for e in edges]
    if _norm(target_table):
        cands = _match(all_idx, tgt_names, target_table)
    else:
        cands = all_idx if len({_norm(t) for t in tgt_names}) == 1 else []
    if not cands:
        return None
    if not _norm(source_table):
        return cands[0] if len(cands) == 1 else None
    hit = _match(cands, src_names, source_table)
    return hit[0] if hit else None
