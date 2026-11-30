# SPDX-License-Identifier: Apache-2.0
"""일회성 — 0.x 내부 환경의 URN 을 1.0 형식으로 바꾼다(design/urn-design.md 8장). 릴리스 패키지에는 넣지 않는다.

1.0 은 처음 설치 기준이라 업그레이드 경로가 없다. 이미 데이터가 쌓인 내부 환경(통합 테스트 스택 · 데모 · 개발 서버)만
이 도구로 옮긴다. PostgreSQL 전용. 서버 설정(config.yml)으로 DB 에 붙으므로 백엔드 실행 환경에서 돌린다.

    cd backend && python -m scripts.urn_v1_convert             # 미리 보기(바꾸지 않음)
    cd backend && python -m scripts.urn_v1_convert --apply     # 한 트랜잭션으로 바꾸기

바꾸는 것
- 데이터셋 ``urn`` · ``qualified_name`` — 범위는 데이터셋 카탈로그의 키(없으면 데이터 소스 SYNC 카탈로그 키 → 데이터 소스 식별자),
  경로는 옛 ``qualified_name`` 에서 데이터 소스 식별자 접두사를 뗀 것. 내장 수집 PostgreSQL 데이터셋(경로 2단계)은
  접속 데이터베이스 이름을 앞에 붙인다.
- 모델 · API · 에이전트 · MCP 서버 · MCP 배포 ``urn``.
- URN 을 문자열로 담은 참조 칸 — API · 에이전트 리니지 ``target_ref``, OCI 모델 리니지 ``source_id``, 에이전트 평가 ``dataset_ref``.
- ``--reset-federation``: 페더레이션 미러(원격 URN 이 옛 형식)를 지운다 — peer 를 1.0 으로 올린 뒤 다시 harvest.

새 URN 이 겹치거나 카탈로그 키가 형식에 맞지 않으면 아무것도 바꾸지 않고 끝낸다(종료 코드 2).
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from collections import Counter

from sqlalchemy import text

from app.catalog.datasource_secrets import unseal_config
from app.core import urn as urn_mod
from app.core.database import async_session

_ENV = re.compile(r"\.(DEV|STAGING|PROD)$")


def _old_path(urn: str | None, qn: str | None, name: str, ds_key: str | None) -> str:
    """옛 qualified_name/URN → 경로(데이터 소스 식별자 접두사 · 환경 · ``.dataset`` 제거)."""
    if urn_mod.is_dataset_urn(urn):
        return urn_mod.parse(urn).name  # 이미 1.0 형식
    path = qn or name or ""
    if ds_key and path.startswith(ds_key + "."):
        path = path[len(ds_key) + 1:]
    elif not qn and urn:
        body = urn[:-len(".dataset")] if urn.endswith(".dataset") else urn
        body = _ENV.sub("", body)
        path = body.split(".", 1)[1] if ds_key and body.startswith(ds_key + ".") else body
    return path


def _pg_database(config_json: str | None) -> str:
    """내장 수집과 같은 규칙 — 접속 설정의 database, 없으면 postgres (catalog/sync.py)."""
    try:
        return str(unseal_config(config_json).get("database") or "postgres")
    except Exception:  # noqa: BLE001 — 설정이 깨졌으면 기본값
        return "postgres"


async def _rows(s, sql: str, **params):
    return (await s.execute(text(sql), params)).mappings().all()


async def run(apply: bool, reset_federation: bool) -> int:
    async with async_session() as s:
        sources = {r["id"]: r for r in await _rows(s, """
            SELECT d.id, d.datasource_id, d.type, c.config_json
            FROM catalog_datasources d LEFT JOIN catalog_datasource_configurations c ON c.datasource_id = d.id""")}
        catalogs = {r["id"]: r["catalog_key"] for r in await _rows(s, "SELECT id, catalog_key FROM catalog_catalogs")}
        sync_cat = {r["datasource_id"]: r["catalog_id"] for r in await _rows(
            s, "SELECT datasource_id, catalog_id FROM catalog_catalog_connections WHERE role = 'SYNC'")}

        problems: list[str] = []
        bad_keys = sorted(k for k in catalogs.values() if not urn_mod.KEY_RE.match(k))
        problems += [f"카탈로그 키 형식이 맞지 않음: {k}" for k in bad_keys]

        mapping: dict[str, str] = {}      # 옛 URN → 새 URN (참조 칸 변환용)
        ds_updates: list[dict] = []
        for r in await _rows(s, "SELECT id, urn, name, qualified_name, datasource_id, catalog_id, is_synced FROM catalog_datasets"):
            src = sources.get(r["datasource_id"]) or {}
            ds_key = src.get("datasource_id")
            cid = r["catalog_id"] or sync_cat.get(r["datasource_id"])
            key = catalogs.get(cid) if cid else ds_key
            segs = urn_mod.split_path(_old_path(r["urn"], r["qualified_name"], r["name"], ds_key))
            if (src.get("type") == "postgresql" and r["is_synced"] == "true" and len(segs) == 2
                    and not urn_mod.is_dataset_urn(r["urn"])):
                segs = [_pg_database(src.get("config_json")), *segs]
            try:
                new = urn_mod.dataset_urn(key or "", segs)
            except urn_mod.UrnError as e:
                problems.append(f"데이터셋 id={r['id']} ({r['urn']}): {e}")
                continue
            mapping[r["urn"]] = new
            if new != r["urn"] or urn_mod.qualified_name(segs) != r["qualified_name"]:
                ds_updates.append({"id": r["id"], "urn": new, "qn": urn_mod.qualified_name(segs), "old": r["urn"]})
        dup = [u for u, n in Counter(mapping.values()).items() if n > 1]
        problems += [f"새 URN 이 겹침: {u}" for u in dup]

        entity_updates: list[tuple[str, int, str, str]] = []
        for table, build in (("catalog_registered_models", lambda r: urn_mod.model_urn(r["name"])),
                             ("catalog_apis", lambda r: urn_mod.api_urn(r["name"])),
                             ("catalog_ai_agents", lambda r: urn_mod.agent_urn(r["name"])),
                             ("catalog_mcp_servers", lambda r: urn_mod.mcp_urn(r["name"]))):
            for r in await _rows(s, f"SELECT id, name, urn FROM {table}"):
                new = build(r)
                mapping[r["urn"]] = new
                if new != r["urn"]:
                    entity_updates.append((table, r["id"], r["urn"], new))
        for r in await _rows(s, "SELECT id, name, environment, urn FROM catalog_mcp_deployments"):
            new = urn_mod.mcp_deployment_urn(r["name"], r["environment"])
            if new != r["urn"]:
                entity_updates.append(("catalog_mcp_deployments", r["id"], r["urn"], new))

        ref_updates: list[tuple[str, str, int, str, str]] = []
        for table, col in (("catalog_api_lineage", "target_ref"), ("catalog_ai_agent_lineage", "target_ref"),
                           ("catalog_oci_model_lineage", "source_id"), ("catalog_ai_agent_evals", "dataset_ref")):
            for r in await _rows(s, f"SELECT id, {col} AS v FROM {table} WHERE {col} IS NOT NULL"):
                new = mapping.get(r["v"])
                if new and new != r["v"]:
                    ref_updates.append((table, col, r["id"], r["v"], new))

        fed = (await s.execute(text("SELECT count(*) FROM federation_datasets"))).scalar_one()
        fed_lin = (await s.execute(text("SELECT count(*) FROM federation_lineage"))).scalar_one()

        print(f"데이터셋 {len(ds_updates)}건, 모델 · API · 에이전트 · MCP {len(entity_updates)}건, 참조 칸 {len(ref_updates)}건을 바꿉니다.")
        for u in ds_updates[:10]:
            print(f"  {u['old']}  →  {u['urn']}")
        if len(ds_updates) > 10:
            print(f"  … 외 {len(ds_updates) - 10}건")
        for t, _i, old, new in entity_updates[:5]:
            print(f"  [{t}] {old}  →  {new}")
        print(f"페더레이션 미러 {fed}건 · 리니지 {fed_lin}건 — "
              + ("지웁니다(다시 harvest)." if reset_federation else "그대로 둡니다(--reset-federation 으로 지우고 다시 harvest)."))
        if problems:
            print("\n바꿀 수 없습니다 — 먼저 고치세요:")
            for p in problems[:50]:
                print(f"  - {p}")
            return 2
        if not apply:
            print("\n미리 보기입니다. 바꾸려면 --apply 를 붙이세요.")
            return 0

        # 유일 제약 충돌을 피하려고 데이터셋 URN 은 임시 값을 거쳐 바꾼다
        for u in ds_updates:
            await s.execute(text("UPDATE catalog_datasets SET urn = :tmp WHERE id = :id"),
                            {"tmp": f"tmp:urn-v1:{u['id']}", "id": u["id"]})
        for u in ds_updates:
            await s.execute(text("UPDATE catalog_datasets SET urn = :urn, qualified_name = :qn WHERE id = :id"), u)
        for table, i, _old, new in entity_updates:
            await s.execute(text(f"UPDATE {table} SET urn = :urn WHERE id = :id"), {"urn": new, "id": i})
        for table, col, i, _old, new in ref_updates:
            await s.execute(text(f"UPDATE {table} SET {col} = :v WHERE id = :id"), {"v": new, "id": i})
        if reset_federation:
            await s.execute(text("DELETE FROM federation_lineage"))
            await s.execute(text("DELETE FROM federation_datasets"))
        await s.commit()
        print("\n바꿨습니다. 외부 API 캐시를 비우려면 서버를 다시 시작하고, 검색 색인(임베딩)을 다시 만드세요.")
        return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="0.x 내부 환경의 URN 을 1.0 형식으로 (design/urn-design.md)")
    ap.add_argument("--apply", action="store_true", help="실제로 바꾼다(없으면 미리 보기)")
    ap.add_argument("--reset-federation", action="store_true", help="페더레이션 미러 · 리니지를 지운다")
    a = ap.parse_args()
    sys.exit(asyncio.run(run(a.apply, a.reset_federation)))


if __name__ == "__main__":
    main()
