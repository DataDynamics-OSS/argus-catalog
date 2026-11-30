# SPDX-License-Identifier: Apache-2.0
"""HARVEST 미러의 배포본 (TODO-096 남은 일 3) — 자기완결형, in-memory SQLite, 네트워크 호출 없음.

- 노출자: export 목록(``build_export_datasets``)이 '배포본' 항목을 노출할 때만 ``distributions`` 를 싣는다(아니면 None).
- 허브: ``mirror_distributions`` 가 peer 값을 검사해 JSON 으로 저장, 틀린 항목은 버림, 비노출 · 표시 해제면 비움.
- 가져오기: 미러 행에 저장되고 둘러보기(browse)에 배포본 수가 보임. 허브가 표시에서 빼면 다음 가져오기에서 지움.
- 배포본을 바꾸면 데이터셋 수정 시각이 올라 증분 가져오기가 놓치지 않음.

실행:
    cd backend
    pytest tests/test_federation_mirror_distributions.py
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
import app.federation.models as fm
from app.catalog import ai_ready_export
from app.federation import client as fed_client
from app.federation import export_service, harvester, registry, service
from app.federation import schemas as s

SHA = "0123456789abcdef" * 4
GOOD = {"title": "전체 CSV", "format": "csv", "access_url": "https://x.go.kr/f", "download_url": "https://x.go.kr/f.csv",
        "byte_size": 10, "checksum": SHA}


def test_mirror_distributions_cleans_and_filters():
    raw = [GOOD, {"title": "주소 없음"}, {"access_url": "javascript:alert(1)"}, "not-a-dict",
           {"access_url": "https://x.go.kr/api", "byte_size": "big", "extra": "drop"}]
    out = json.loads(harvester.mirror_distributions(raw))
    assert len(out) == 2
    assert out[0]["format"] == "CSV" and out[0]["checksum_algorithm"] == "SHA-256"   # 로컬과 같은 다듬기
    assert out[1]["byte_size"] is None and "extra" not in out[1]
    assert set(out[0]) == set(ai_ready_export.DIST_FIELDS)
    # 비노출(None) · 빈 목록 · 표시 해제 → 저장하지 않음
    assert harvester.mirror_distributions(None) is None
    assert harvester.mirror_distributions([]) is None
    assert harvester.mirror_distributions([GOOD], keep=False) is None


async def _catalog_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        for t in ("catalog_datasources", "catalog_datasets", "catalog_dataset_schemas", "catalog_dataset_distribution"):
            await conn.run_sync(lambda sc, t=t: cm.Base.metadata.tables[t].create(sc, checkfirst=True))
    return async_sessionmaker(engine, expire_on_commit=False)


def test_export_list_carries_distributions_only_when_exposed(monkeypatch):
    async def run():
        session_factory = await _catalog_session()
        async with session_factory() as db:
            src = cm.Datasource(datasource_id="d1", name="ds", type="mysql", origin="PROD")
            db.add(src)
            await db.flush()
            a = cm.Dataset(urn="urn:argus:dataset:d1:a", name="a", datasource_id=src.id, origin="PROD", status="active")
            b = cm.Dataset(urn="urn:argus:dataset:d1:b", name="b", datasource_id=src.id, origin="PROD", status="active")
            db.add_all([a, b])
            await db.flush()
            db.add_all([
                cm.DatasetDistribution(dataset_id=a.id, title="둘째", access_url="https://x/2", ordinal=1),
                cm.DatasetDistribution(dataset_id=a.id, title="첫째", access_url="https://x/1", ordinal=0),
            ])
            await db.commit()

            exposed = {"v": ["description", "distributions"]}

            async def fake_exposed(_session):
                return exposed["v"]

            monkeypatch.setattr(export_service, "get_effective_exposed_fields", fake_exposed)
            page = await export_service.build_export_datasets(db, limit=10, offset=0)
            by = {i.urn: i for i in page.items}
            assert [d["title"] for d in by["urn:argus:dataset:d1:a"].distributions] == ["첫째", "둘째"]
            assert by["urn:argus:dataset:d1:b"].distributions == []               # 노출하지만 없음 → 빈 목록

            exposed["v"] = ["description"]                                # 저장된 정책에 '배포본'이 없으면
            page = await export_service.build_export_datasets(db, limit=10, offset=0)
            assert all(i.distributions is None for i in page.items)
    asyncio.run(run())


def test_distribution_change_touches_dataset_updated_at():
    async def run():
        session_factory = await _catalog_session()
        old = datetime(2020, 1, 1, tzinfo=timezone.utc)
        async with session_factory() as db:
            src = cm.Datasource(datasource_id="d1", name="ds", type="mysql", origin="PROD")
            db.add(src)
            await db.flush()
            d = cm.Dataset(urn="urn:argus:dataset:d1:a", name="a", datasource_id=src.id, origin="PROD", status="active",
                           updated_at=old)
            db.add(d)
            await db.commit()
            ds_id = d.id

        async def updated_at():
            async with session_factory() as db:
                v = (await db.execute(select(cm.Dataset.updated_at).where(cm.Dataset.id == ds_id))).scalar()
                return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v

        async with session_factory() as db:
            row = await ai_ready_export.create_distribution(db, ds_id, {"access_url": "https://x/1"})
            await db.commit()
            dist_id = row.id
        assert await updated_at() > old

        for op in ("update", "delete"):
            async with session_factory() as db:
                await db.execute(cm.Dataset.__table__.update().where(cm.Dataset.id == ds_id).values(updated_at=old))
                if op == "update":
                    await ai_ready_export.update_distribution(db, ds_id, dist_id, {"access_url": "https://x/2"})
                else:
                    await ai_ready_export.delete_distribution(db, ds_id, dist_id)
                await db.commit()
            assert await updated_at() > old, op
    asyncio.run(run())


async def _mirror_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [fm.Base.metadata.tables[t] for t in ("federation_instances", "federation_datasets", "federation_sync_runs")]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sc: fm.Base.metadata.create_all(sc, tables=tables))
    return async_sessionmaker(engine, expire_on_commit=False)


def _export_ds(urn: str, dists) -> s.FederatedExportDataset:
    return s.FederatedExportDataset(urn=urn, name=urn.split(".")[1], datasource_name="mysql-1",
                                    updated_at=datetime.now(timezone.utc), distributions=dists)


def test_harvest_stores_and_purges_distributions(monkeypatch):
    async def run():
        session_factory = await _mirror_session()
        async with session_factory() as db:
            peer = await service.create_instance(db, s.FederatedInstanceCreate(
                instance_key="team-a", name="Team A", base_url="https://a.internal", mode="HARVEST"))
            peer_id = peer.id

        items = {"v": [_export_ds("m.orders.dataset", [GOOD, {"title": "틀림"}]), _export_ds("m.users.dataset", None)]}

        async def fake_fetch(instance, limit=200, offset=0, updated_after=None, timeout=30.0):
            got = items["v"] if offset == 0 else []
            return s.FederatedExportDatasetsResponse(items=got, total=len(items["v"]), limit=limit, offset=offset)

        caps_calls: list[int] = []

        async def fake_caps(instance, timeout=10.0):
            caps_calls.append(1)
            return s.CapabilitiesResponse(exposed=["distributions"], items=[], groups=[])

        async def no_provider():
            return None

        monkeypatch.setattr(fed_client, "fetch_export_datasets", fake_fetch)
        monkeypatch.setattr(fed_client, "fetch_export_capabilities", fake_caps)
        monkeypatch.setattr(harvester, "get_provider", no_provider)

        async with session_factory() as db:
            assert (await harvester.harvest_instance(db, await service.get_instance(db, peer_id))).status == "SUCCESS"
        async with session_factory() as db:
            rows = {r.remote_urn: r for r in (await db.execute(select(fm.FederatedDataset))).scalars().all()}
            stored = json.loads(rows["m.orders.dataset"].distributions)
            assert [d["title"] for d in stored] == ["전체 CSV"]          # 틀린 항목은 버림
            assert rows["m.users.dataset"].distributions is None
            tree = await registry.browse_instance_datasets(db, await service.get_instance(db, peer_id))
            counts = {d.remote_urn: d.distribution_count for g in tree.datasources for d in g.datasets}
            assert counts == {"m.orders.dataset": 1, "m.users.dataset": 0}

        # 허브가 '배포본'을 표시에서 빼면 — 증분에서 다시 받지 않은 행까지 비운다(peer 에 묻지 않음)
        items["v"] = []
        async with session_factory() as db:
            inst = await service.get_instance(db, peer_id)
            inst.display_fields = json.dumps(["description"])
            await db.commit()
            caps_calls.clear()
            await harvester.harvest_instance(db, inst)
        async with session_factory() as db:
            vals = (await db.execute(select(fm.FederatedDataset.distributions))).scalars().all()
            assert all(v is None for v in vals)
        assert caps_calls == []
    asyncio.run(run())


def test_purge_when_peer_stops_exposing(monkeypatch):
    async def run():
        session_factory = await _mirror_session()
        async with session_factory() as db:
            peer = await service.create_instance(db, s.FederatedInstanceCreate(
                instance_key="team-b", name="Team B", base_url="https://b.internal", mode="HARVEST"))
            db.add(fm.FederatedDataset(instance_id=peer.id, remote_urn="m.x", federated_urn="team-b::m.x", name="x",
                                       distributions=json.dumps([GOOD])))
            await db.commit()
            peer_id = peer.id

        exposed = {"v": ["distributions"]}

        async def fake_caps(instance, timeout=10.0):
            return s.CapabilitiesResponse(exposed=exposed["v"], items=[], groups=[])

        monkeypatch.setattr(fed_client, "fetch_export_capabilities", fake_caps)
        async with session_factory() as db:
            inst = await service.get_instance(db, peer_id)
            assert await harvester._purge_hidden_distributions(db, inst) == 0     # 노출 중이면 그대로
            exposed["v"] = ["description"]
            assert await harvester._purge_hidden_distributions(db, inst) == 1

        async def broken_caps(instance, timeout=10.0):
            raise RuntimeError("down")

        async with session_factory() as db:
            row = (await db.execute(select(fm.FederatedDataset))).scalars().one()
            row.distributions = json.dumps([GOOD])
            await db.commit()
            monkeypatch.setattr(fed_client, "fetch_export_capabilities", broken_caps)
            # 판단 불가(조회 실패)면 지우지 않음
            assert await harvester._purge_hidden_distributions(db, await service.get_instance(db, peer_id)) == 0
    asyncio.run(run())
