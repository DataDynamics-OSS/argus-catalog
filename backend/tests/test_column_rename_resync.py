# SPDX-License-Identifier: Apache-2.0
"""TODO-DSET-001 — 다시 수집 때 컬럼 "이름 변경 후보" 를 적고, 사람이 [값 옮기기]로 큐레이션 값을 옮긴다.

후보 조건(``service.find_column_rename``): 한 번의 변경에서 삭제 1 · 추가 1, 두 컬럼의 위치(ordinal) · 논리 타입이 같고,
원천 타입은 둘 다 있으면 같다. 후보여도 **자동으로 옮기지 않는다**(같은 자리 · 같은 타입의 다른 컬럼일 수 있음 — 예:
``phone`` 삭제 · ``email`` 추가). 변경 종류는 그대로 삭제 + 추가이고, DROP · ADD 항목에 ``rename_candidate`` 표시와
옛 컬럼 값의 사본(설명 · 논리명 · 개인정보 유형 · 단위 · 산정기준 · 표준 용어 매핑)을 담는다. 알림 문구에 후보를 보인다.

[값 옮기기](``POST /catalog/datasets/{id}/schema/rename-candidates/{snapshot_id}/apply``)는 새 컬럼의 빈 칸에만 채우고
용어 매핑을 되살린 뒤 후보를 ``applied`` 로 닫는다(다시 부르면 409). 권한은 스키마 편집과 같다.

경로: 백엔드 직접 수집(``catalog.sync``)과 metadata-sync 보고(``PUT /datasets/{id}/schema`` → ``update_schema_fields``)는
모두 ``save_schema_snapshot`` · ``apply_schema_fields`` 를 쓴다(외부 카탈로그 미러는 metadata-sync 경로).
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

import app.catalog.models as cm
from app.alert.models import LineageAlert
from app.catalog import service
from app.catalog import sync as catalog_sync
from app.embedding import service as embedding_service
from app.standard import models as sm
from tests.test_datasets_remaining_fixes import _client, _tu
from tests.test_datasets_remaining_fixes import _make_session as _ds_session
from tests.test_resync_avro_override import _col, _run, _table, env  # noqa: F401 — env 는 fixture

ID, AMOUNT = _col("id", "int"), _col("amount", "decimal(10,2)", ordinal=1)


@pytest.fixture(autouse=True)
def _no_embed(monkeypatch):
    async def _noop(*_a, **_k):
        return None
    monkeypatch.setattr(embedding_service, "embed_dataset_background", _noop)


async def _cols(db, ds_id) -> dict[str, cm.DatasetSchema]:
    return {f.field_path: f for f in (await db.execute(
        select(cm.DatasetSchema).where(cm.DatasetSchema.dataset_id == ds_id))).scalars()}


async def _last_snapshot(db, ds_id) -> cm.SchemaSnapshot:
    return (await db.execute(select(cm.SchemaSnapshot).where(cm.SchemaSnapshot.dataset_id == ds_id)
                             .order_by(cm.SchemaSnapshot.id.desc()))).scalars().first()


def _candidates(snap) -> list[tuple[str, str, dict]]:
    return [(c["type"], c["field"], c["rename_candidate"]) for c in json.loads(snap.changes_json)
            if c.get("rename_candidate")]


def _resync(make_db, dsid, state, *cols):
    state["tables"] = [_table(*cols)]

    async def _go():
        async with make_db() as db:
            res = await catalog_sync.sync_datasource_metadata(db, dsid)
            assert not res.errors, res
    _run(_go())


# ---------------------------------------------------------------------------
# 판단 규칙
# ---------------------------------------------------------------------------

def test_find_column_rename_rules() -> None:
    old = [("id", "NUMBER", "int", 0), ("a", "STRING", "varchar(20)", 1)]
    assert service.find_column_rename(old, [("id", "NUMBER", "int", 0), ("b", "string ", "VARCHAR(20)", 1)]) == ("a", "b")
    # 원천 타입을 모르는 쪽이 있으면 논리 타입만 본다
    assert service.find_column_rename(old, [("id", "NUMBER", "int", 0), ("b", "STRING", None, 1)]) == ("a", "b")
    # 위치 다름 · 논리 타입 다름 · 원천 타입 다름 · 위치 모름
    assert service.find_column_rename(old, [("id", "NUMBER", "int", 0), ("b", "STRING", "varchar(20)", 2)]) is None
    assert service.find_column_rename(old, [("id", "NUMBER", "int", 0), ("b", "NUMBER", "varchar(20)", 1)]) is None
    assert service.find_column_rename(old, [("id", "NUMBER", "int", 0), ("b", "STRING", "varchar(50)", 1)]) is None
    assert service.find_column_rename(old, [("id", "NUMBER", "int", 0), ("b", "STRING", "varchar(20)", None)]) is None
    # 모호: 삭제 2 · 추가 1, 삭제 1 · 추가 2, 변경 없음
    assert service.find_column_rename(old, [("b", "STRING", "varchar(20)", 1)]) is None
    assert service.find_column_rename(old, [("id", "NUMBER", "int", 0), ("b", "STRING", "varchar(20)", 1),
                                            ("c", "STRING", "varchar(20)", 2)]) is None
    assert service.find_column_rename(old, old) is None


def test_detect_changes_non_sync_mode_marks_pair() -> None:
    """화면 편집 · 비교 경로(from_sync=False, ORM 객체끼리)도 같은 규칙 — 종류는 DROP · ADD 그대로."""
    def f(path, ordinal, ftype="STRING", native="varchar(20)"):
        return SimpleNamespace(field_path=path, field_type=ftype, native_type=native, nullable="true",
                               is_primary_key="false", is_unique="false", is_indexed="false",
                               is_partition_key="false", is_distribution_key="false", ordinal=ordinal)

    changes = service.detect_schema_changes([f("id", 0, "NUMBER", "int"), f("a", 1)],
                                            [f("id", 0, "NUMBER", "int"), f("b", 1)])
    assert sorted((c["type"], c["field"], c.get("rename_candidate")) for c in changes) == [
        ("ADD", "b", {"from": "a", "status": "pending"}), ("DROP", "a", {"to": "b"})]


# ---------------------------------------------------------------------------
# 백엔드 직접 수집 — 후보만 적고 값은 옮기지 않는다
# ---------------------------------------------------------------------------

def test_clean_rename_records_candidate_without_carry_over(env):  # noqa: F811
    make_db, dsid, ds_id, state, _changed = env

    async def _before():
        async with make_db() as db:
            row = (await _cols(db, ds_id))["old_name"]
            row.unit, row.calculation, row.display_name = "자", "성 + 이름", "구매자명"
            await db.commit()
    _run(_before())

    # old_name → buyer_name: 같은 위치(2) · 같은 타입(STRING, varchar(20))
    _resync(make_db, dsid, state, ID, AMOUNT, _col("buyer_name", "varchar(20)", "STRING", 2))

    async def _go():
        async with make_db() as db:
            cols = await _cols(db, ds_id)
            assert set(cols) == {"id", "amount", "buyer_name"}
            b = cols["buyer_name"]
            # 자동으로 옮기지 않는다 — 새 컬럼은 빈 값
            assert (b.description, b.pii_type, b.unit, b.calculation, b.display_name) == (None,) * 5

            snap = await _last_snapshot(db, ds_id)
            assert snap.change_summary == "추가 1개, 삭제 1개 · 이름 변경 후보 old_name → buyer_name"
            assert _candidates(snap) == [
                ("ADD", "buyer_name", {"from": "old_name", "status": "pending", "terms": [], "curated": {
                    "display_name": "구매자명", "description": "구매자 이름", "pii_type": "NAME",
                    "unit": "자", "calculation": "성 + 이름"}}),
                ("DROP", "old_name", {"to": "buyer_name"}),
            ]
            # 이력 API 응답에도 후보가 실린다
            history = (await service.get_schema_history(db, ds_id)).items
            assert any(c.rename_candidate and c.rename_candidate.get("from") == "old_name"
                       for e in history for c in e.changes)
            # 알림은 삭제 + 추가로 평가(BREAKING) — 문구에 후보, 상세에 옮길 값 사본은 싣지 않는다
            alerts = (await db.execute(select(LineageAlert))).scalars().all()
            assert [a.change_summary for a in alerts] == [
                "스키마 변경: 컬럼 삭제 1개, 추가 1개 (이름 변경 후보: old_name → buyer_name)"]
            assert alerts[0].severity == "BREAKING"
            assert "curated" not in alerts[0].change_detail and "구매자 이름" not in alerts[0].change_detail

    _run(_go())


def test_two_dropped_one_added_is_not_candidate(env):  # noqa: F811
    make_db, dsid, ds_id, state, _changed = env
    # amount · old_name 이 사라지고 buyer_name 하나만 생김(위치 1) — 어느 컬럼의 이름이 바뀐 건지 모호
    _resync(make_db, dsid, state, ID, _col("buyer_name", "varchar(20)", "STRING", 1))

    async def _go():
        async with make_db() as db:
            snap = await _last_snapshot(db, ds_id)
            kinds = sorted((c["type"], c["field"]) for c in json.loads(snap.changes_json))
            assert kinds == [("ADD", "buyer_name"), ("DROP", "amount"), ("DROP", "old_name")]
            assert _candidates(snap) == [] and "후보" not in snap.change_summary

    _run(_go())


def test_type_change_is_not_candidate(env):  # noqa: F811
    make_db, dsid, ds_id, state, _changed = env
    # 같은 위치지만 원천 타입이 다르다(varchar(20) → varchar(50))
    _resync(make_db, dsid, state, ID, AMOUNT, _col("buyer_name", "varchar(50)", "STRING", 2))

    async def _go():
        async with make_db() as db:
            snap = await _last_snapshot(db, ds_id)
            assert _candidates(snap) == [] and snap.change_summary == "추가 1개, 삭제 1개"

    _run(_go())


def test_moved_column_is_not_candidate(env):  # noqa: F811
    make_db, dsid, ds_id, state, _changed = env
    # 같은 타입이지만 위치가 다르다(old_name 은 2, buyer_name 은 3)
    _resync(make_db, dsid, state, ID, AMOUNT, _col("buyer_name", "varchar(20)", "STRING", 3))

    async def _go():
        async with make_db() as db:
            assert _candidates(await _last_snapshot(db, ds_id)) == []

    _run(_go())


def test_metadata_sync_schema_put_records_candidate(env):  # noqa: F811
    make_db, _dsid, ds_id, _state, _changed = env

    async def _go():
        async with make_db() as db:
            # metadata-sync 는 ordinal 을 함께 보낸다(없으면 목록 순서)
            await service.update_schema_fields(db, ds_id, [
                {"field_path": "id", "field_type": "NUMBER", "native_type": "int", "ordinal": 0},
                {"field_path": "amount", "field_type": "NUMBER", "native_type": "decimal(10,2)", "ordinal": 1},
                {"field_path": "buyer_name", "field_type": "STRING", "native_type": "varchar(20)", "ordinal": 2},
            ])
        async with make_db() as db:
            assert (await _cols(db, ds_id))["buyer_name"].pii_type is None   # 옮기지 않음
            cands = _candidates(await _last_snapshot(db, ds_id))
            assert [(t, f, c.get("from") or c.get("to")) for t, f, c in cands] == [
                ("ADD", "buyer_name", "old_name"), ("DROP", "old_name", "buyer_name")]
            assert cands[0][2]["curated"] == {"description": "구매자 이름", "pii_type": "NAME"}

    _run(_go())


# ---------------------------------------------------------------------------
# [값 옮기기] · [무시] API
# ---------------------------------------------------------------------------

async def _apply_env():
    """alice 소유 데이터셋 — phone(설명 · 개인정보 · 단위 · 용어 매핑) → mobile 이름 변경 후보."""
    factory = await _ds_session()
    engine = factory.kw["bind"]
    async with engine.begin() as conn:
        for t in (sm.StandardDictionary.__table__, sm.CodeGroup.__table__, sm.StandardDomain.__table__,
                  sm.StandardTerm.__table__, sm.TermColumnMapping.__table__):
            await conn.run_sync(lambda sc, tt=t: tt.create(sc, checkfirst=True))
    async with factory() as db:
        src = cm.Datasource(datasource_id="m", name="m", type="mysql", origin="DEV")
        db.add(src)
        await db.flush()
        ds = cm.Dataset(urn="m.db.t.dataset", name="db.t", datasource_id=src.id, qualified_name="m.db.t",
                        origin="DEV", created_by="alice")
        dic = sm.StandardDictionary(dict_name="표준")
        db.add_all([ds, dic])
        await db.flush()
        phone = cm.DatasetSchema(dataset_id=ds.id, field_path="phone", field_type="STRING", native_type="varchar(20)",
                                 ordinal=1, description="연락처", display_name="전화번호", pii_type="PHONE", unit="자리")
        term = sm.StandardTerm(dictionary_id=dic.id, term_name="전화번호", term_english="Phone", term_abbr="TEL",
                               physical_name="tel_no")
        db.add_all([cm.DatasetSchema(dataset_id=ds.id, field_path="id", field_type="NUMBER", native_type="int",
                                     ordinal=0), phone, term])
        await db.flush()
        db.add(sm.TermColumnMapping(term_id=term.id, dataset_id=ds.id, schema_id=phone.id, mapping_type="SIMILAR"))
        await db.commit()
        ds_id, term_id = ds.id, term.id
    async with factory() as db:
        # 기준 스냅샷 한 번, 그다음 phone → mobile
        fields = [{"field_path": "id", "field_type": "NUMBER", "native_type": "int", "ordinal": 0}]
        await service.update_schema_fields(db, ds_id, fields + [
            {"field_path": "phone", "field_type": "STRING", "native_type": "varchar(20)", "ordinal": 1}])
        await service.update_schema_fields(db, ds_id, fields + [
            {"field_path": "mobile", "field_type": "STRING", "native_type": "varchar(20)", "ordinal": 1}])
    async with factory() as db:
        snap = await _last_snapshot(db, ds_id)
        assert (await db.execute(select(sm.TermColumnMapping))).scalars().all() == []   # 옛 행과 함께 지워짐(CASCADE)
        mobile = (await _cols(db, ds_id))["mobile"]
        mobile.description = "사람이 이미 쓴 설명"   # 이미 채운 칸은 덮지 않는다
        await db.commit()
    return factory, ds_id, snap.id, term_id


def test_apply_candidate_endpoint() -> None:
    factory, ds_id, snap_id, term_id = asyncio.run(_apply_env())
    c, who = _client(factory)
    url = f"/api/v1/catalog/datasets/{ds_id}/schema/rename-candidates/{snap_id}"

    who["user"] = _tu("bob")                      # 소유자 · 관리자가 아님
    assert c.post(f"{url}/apply").status_code == 403

    who["user"] = _tu("alice")
    assert c.post(f"/api/v1/catalog/datasets/{ds_id}/schema/rename-candidates/999999/apply").status_code == 404
    r = c.post(f"{url}/apply")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["from"], body["to"]) == ("phone", "mobile")
    assert sorted(body["applied"]) == ["display_name", "pii_type", "unit"]
    assert body["skipped"] == ["description"]
    assert body["terms_restored"] == [term_id]
    # 두 번째 호출은 409(이미 처리), 무시도 409
    assert c.post(f"{url}/apply").status_code == 409
    assert c.post(f"{url}/dismiss").status_code == 409

    async def _check():
        async with factory() as db:
            m = (await _cols(db, ds_id))["mobile"]
            assert (m.description, m.display_name, m.pii_type, m.unit) == ("사람이 이미 쓴 설명", "전화번호", "PHONE", "자리")
            maps = (await db.execute(select(sm.TermColumnMapping))).scalars().all()
            assert [(x.term_id, x.schema_id, x.mapping_type) for x in maps] == [(term_id, m.id, "SIMILAR")]
            cand = next(x for x in _candidates(await _last_snapshot(db, ds_id)) if x[0] == "ADD")[2]
            assert (cand["status"], cand["by"]) == ("applied", "alice") and cand["at"]
            assert cand["skipped"] == ["description"]
    asyncio.run(_check())


def test_dismiss_candidate_endpoint() -> None:
    factory, ds_id, snap_id, _term_id = asyncio.run(_apply_env())
    c, who = _client(factory)
    url = f"/api/v1/catalog/datasets/{ds_id}/schema/rename-candidates/{snap_id}"
    who["user"] = _tu("admin", admin=True)        # 관리자는 소유자가 아니어도 된다
    r = c.post(f"{url}/dismiss")
    assert r.status_code == 200 and r.json()["status"] == "dismissed"
    assert c.post(f"{url}/apply").status_code == 409

    async def _check():
        async with factory() as db:
            assert (await _cols(db, ds_id))["mobile"].pii_type is None
            assert (await db.execute(select(sm.TermColumnMapping))).scalars().all() == []
    asyncio.run(_check())
