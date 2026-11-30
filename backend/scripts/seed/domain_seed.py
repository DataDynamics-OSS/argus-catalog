#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""도메인 표준사전 · 용어집 시드 공용 로더 (TODO-053).

``backend/scripts/seed/<도메인>/`` 의 JSON 을 카탈로그 API 로 적재한다. 표준사전(사전 → 단어 → 도메인 → 코드 그룹 ·
코드 값 → 용어)은 반도체 시드 ``semiconductor/seed_semiconductor.py`` 의 함수를 그대로 쓰고(같은 형식 · 같은 인증 ·
같은 멱등 처리), 반도체 시드에 없는 용어집(``glossary.json``, 분류 트리)만 여기서 더한다.

멱등: 사전은 이름, 단어 · 도메인 · 용어 · 코드 그룹은 사전 안의 이름, 코드 값은 그룹 안의 값, 용어집 항목은
(유형, 이름)으로 이미 있는지 보고 있으면 건너뛴다. 다시 실행해도 중복이 생기지 않는다.

각 도메인 폴더의 ``seed_<도메인>.py`` 가 이 모듈의 ``main`` 을 부른다. 인증 · 옵션은 반도체 시드와 같다.

    ARGUS_CATALOG_API_KEY=argus_sk_... python seed/commerce/seed_commerce.py
    python seed/commerce/seed_commerce.py --dry-run          # API 호출 없이 데이터 검증만
"""

from __future__ import annotations

import sys
from pathlib import Path

SEED_ROOT = Path(__file__).resolve().parent
DOMAINS = ("common", "commerce", "finance", "logistics")
GLOSSARY_PREFIX = "/api/v1/catalog"

sys.path.insert(0, str(SEED_ROOT / "semiconductor"))
import seed_semiconductor as base  # noqa: E402  반도체 시드의 로더 · 인증을 그대로 쓴다


def catalog_call(base_url: str, method: str, path: str, data: dict | None = None):
    """카탈로그 API(``/api/v1/catalog``) 호출 — 오류 처리 · 인증 헤더는 반도체 시드의 ``api_call`` 과 같다."""
    saved = base.API_PREFIX
    base.API_PREFIX = GLOSSARY_PREFIX
    try:
        return base.api_call(base_url, method, path, data)
    finally:
        base.API_PREFIX = saved


def iter_glossary(nodes: list[dict], parent: str | None = None):
    """용어집 트리를 위에서부터 (항목, 상위 분류 이름) 으로 펼친다 — 상위가 먼저 나온다."""
    for node in nodes:
        yield node, parent
        yield from iter_glossary(node.get("children", []), node["name"] if node["term_type"] == "CATEGORY" else parent)


def seed_glossary(base_url: str, dry_run: bool) -> int:
    """용어집 분류 · 용어를 트리 순서로 만든다. 반환: 새로 만든 항목 수."""
    tree = base.load_json("glossary.json")
    items = list(iter_glossary(tree))
    print(f"\n{'='*60}")
    print(f"[6] Glossary: {len(items)} entries")
    print(f"{'='*60}")

    if dry_run:
        for node, parent in items:
            print(f"  (dry-run) {node['term_type']:8s} {node['name']}  ← {parent or '(최상위)'}")
        return 0

    # 용어집 이름은 (유형, 이름) 으로 유일하다 — 도메인 사이에서도 겹치지 않아야 한다
    ids: dict[tuple[str, str], int] = {}
    for t in catalog_call(base_url, "GET", "/glossary") or []:
        ids[(t["term_type"], t["name"])] = t["id"]

    created = skipped = errors = 0
    for node, parent in items:
        key = (node["term_type"], node["name"])
        if key in ids:
            skipped += 1
            continue
        parent_id = ids.get(("CATEGORY", parent)) if parent else None
        if parent and parent_id is None:
            print(f"  SKIP {node['name']}: 상위 분류 '{parent}' 를 만들지 못했습니다")
            errors += 1
            continue
        payload = {"name": node["name"], "description": node.get("description"),
                   "parent_id": parent_id, "term_type": node["term_type"]}
        result = catalog_call(base_url, "POST", "/glossary", payload)
        if result:
            ids[key] = result["id"]
            created += 1
        else:
            errors += 1

    print(f"  Created: {created}, Skipped: {skipped}, Errors: {errors}")
    return created


def main(domain: str, title: str) -> None:
    """반도체 시드의 인자 · 인증으로 ``<도메인>/`` 의 표준사전과 용어집을 적재한다."""
    import argparse
    import os
    import time

    seed_dir = SEED_ROOT / domain
    base.SEED_DIR = seed_dir  # load_json 이 읽는 폴더

    parser = argparse.ArgumentParser(description=f"{title} 표준사전 · 용어집 시드 데이터 로딩")
    parser.add_argument("--base-url", default="http://localhost:4600",
                        help="Catalog Server base URL (default: http://localhost:4600)")
    parser.add_argument("--dry-run", action="store_true", help="API 호출 없이 데이터 검증만 수행")
    parser.add_argument("--username", default=os.environ.get("ARGUS_USERNAME", "admin"),
                        help="로그인 사용자 (env ARGUS_USERNAME, 기본 admin)")
    parser.add_argument("--password", default=os.environ.get("ARGUS_PASSWORD"),
                        help="로그인 비밀번호 (env ARGUS_PASSWORD, 없으면 입력 프롬프트)")
    parser.add_argument("--api-key", default=os.environ.get("ARGUS_CATALOG_API_KEY"),
                        help="카탈로그 API 키 (env ARGUS_CATALOG_API_KEY, 권장 — 표준사전 · 용어집 편집 권한)")
    parser.add_argument("--token", default=os.environ.get("ARGUS_TOKEN"),
                        help="이미 받은 액세스 토큰 (env ARGUS_TOKEN, 주면 로그인 생략)")
    parser.add_argument("--skip-glossary", action="store_true", help="표준사전만 적재하고 용어집은 건너뜀")
    args = parser.parse_args()
    args.base_url = args.base_url.rstrip("/")

    print("=" * 60)
    print(f"  Argus Catalog - {title} Standard Dictionary · Glossary Seeder")
    print("=" * 60)
    print(f"  Server:  {args.base_url}")
    print(f"  Dry-run: {args.dry_run}")
    print(f"  Data:    {seed_dir}")

    if not args.dry_run:
        base.authenticate(args)

    start = time.time()
    dict_id = base.seed_dictionary(args.base_url, args.dry_run)
    if dict_id is None:
        print("\nFATAL: Failed to create dictionary. Aborting.")
        sys.exit(1)
    word_map = base.seed_words(args.base_url, dict_id, args.dry_run)
    domain_map = base.seed_domains(args.base_url, dict_id, args.dry_run)
    base.seed_code_groups(args.base_url, dict_id, args.dry_run)
    base.seed_terms(args.base_url, dict_id, word_map, domain_map, args.dry_run)
    if not args.skip_glossary:
        seed_glossary(args.base_url, args.dry_run)

    print(f"\n{'='*60}")
    print(f"  Completed in {time.time() - start:.1f}s")
    print(f"{'='*60}")
