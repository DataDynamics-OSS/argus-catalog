# SPDX-License-Identifier: Apache-2.0
"""조사 TODO-170 — 다시 수집할 때 사용자 편집 Avro(``argus.avro_schema``)와 스키마 변경 처리, 실제 동작을 고정한다.

경로별로 지금 동작을 보인다(조사 결과는 design/todo.md TODO-170 본문의 표).

- 백엔드 직접 수집(``app.catalog.sync``): 데이터셋 속성을 건드리지 않아 편집본이 남는다. 테이블이 사라져 removed 가
  됐다가 다시 나타나도 남는다. 컬럼 추가 · 삭제 · 타입 변경은 스냅샷 · 알림에 잡히고,
  남은 컬럼의 설명 · 단위 · 개인정보 유형은 보존. 이름 변경은 삭제 + 추가라 값이 옮겨지지 않는다 — 삭제 1 · 추가 1 이
  같은 위치 · 같은 타입이면 "이름 변경 후보" 로 적고 사람이 [값 옮기기]로 옮긴다(TODO-DSET-001, tests/test_column_rename_resync.py).
  아래처럼 추가가 둘이면 모호해 후보도 아니다.
  **편집본은 그대로 남아 실제 스키마와 어긋난 채 외부 Avro API 로 나가고, 레지스트리에는 새 버전이 생기지 않는다.**
- metadata-sync 보고(``PUT /datasets/{id}/properties`` 전체 교체): payload 에 없는 ``argus.`` 키는 보존된다.
  payload 가 조회 때의 옛 편집본을 실어 보내면 그 값으로 되돌아간다 — metadata-sync 는 더 이상 ``argus.`` 키를 보내지 않는다
  (DEF-SYNC-002, extensions/argus-catalog-metadata-sync tests/test_medium_fixes.py).
- 편집본이 없으면 다시 수집의 스키마 변경이 Avro 와 레지스트리 새 버전으로 이어지고(호환성 검사 없음, NONE), 캐시가 지워진다.

실행:
    cd backend
    pytest tests/test_resync_avro_override.py
"""

from __future__ import annotations

import asyncio
import json

import pytest
from sqlalchemy import select

import app.catalog.models as cm
from app.alert.models import AlertNotification, AlertRule, LineageAlert
from app.catalog import service
from app.catalog import sync as catalog_sync
from app.catalog.schemas import DatasourceCreate
from app.external import service as external_service
from app.permissions.models import Permission
from app.schema_registry import changes as registry_changes
from app.schema_registry import service as registry
from app.schema_registry.models import SchemaRegistryVersion
from tests.test_datasource_stage2 import _make_session as _stage2_session

EDITED = {"type": "record", "name": "orders", "namespace": "edited", "doc": "사람이 고친 Avro",
          "fields": [{"name": "id", "type": "long"}, {"name": "amount", "type": "double"},
                     {"name": "old_name", "type": ["null", "string"], "default": None}]}


async def _make_session():
    make_db = await _stage2_session()
    engine = make_db.kw["bind"]
    async with engine.begin() as conn:
        for t in (cm.Base.metadata.tables["catalog_dataset_properties"], cm.Base.metadata.tables["catalog_tags"],
                  cm.Base.metadata.tables["catalog_dataset_tags"], cm.Base.metadata.tables["catalog_owners"],
                  cm.DatasetColumnMapping.__table__, LineageAlert.__table__, AlertNotification.__table__,
                  Permission.__table__, SchemaRegistryVersion.__table__):
            await conn.run_sync(lambda sc, tt=t: tt.create(sc, checkfirst=True))
    return make_db


def _col(name, native, data_type="NUMBER", ordinal=0, comment=""):
    return catalog_sync.ColumnInfo(name=name, data_type=data_type, native_type=native, nullable=True,
                                   ordinal=ordinal, comment=comment)


def _table(*cols):
    return catalog_sync.TableInfo(database="app", name="orders", table_type="BASE TABLE",
                                  table_comment="주문 원장", columns=list(cols))


ORIGINAL = _table(_col("id", "int"), _col("amount", "decimal(10,2)", ordinal=1),
                  _col("old_name", "varchar(20)", "STRING", 2))


@pytest.fixture
def env(monkeypatch):
    """mysql 데이터 소스 · app.orders 한 번 수집 → 큐레이션 · 편집본 · 사용자 속성 · 스키마 변경 규칙."""
    state = {"tables": [ORIGINAL]}

    async def fake_read(*_a, **_k):
        return list(state["tables"])

    async def no_sample(*_a, **_k):
        return None

    monkeypatch.setattr(catalog_sync, "_read_mysql_metadata", fake_read)
    monkeypatch.setattr(catalog_sync, "_fetch_sample_rows", no_sample)
    changed: list[int] = []
    real_on_changed = registry_changes.on_changed
    monkeypatch.setattr(registry_changes, "on_changed", lambda ids: (changed.extend(ids), real_on_changed(ids)))

    async def _init():
        make_db = await _make_session()
        async with make_db() as db:
            ds = await service.create_datasource(db, DatasourceCreate(name="m", type="mysql"))
            await service.save_datasource_configuration(db, ds.id, {"host": "h", "password": "pw"})
            dsid = ds.datasource_id
            db.add(AlertRule(rule_name="스키마 변경", scope_type="ALL", trigger_type="SCHEMA_CHANGE"))
            await db.commit()
        async with make_db() as db:
            res = await catalog_sync.sync_datasource_metadata(db, dsid)
            assert res.tables_created == 1, res
            orders = (await db.execute(select(cm.Dataset))).scalar_one()
            cols = {f.field_path: f for f in (await db.execute(
                select(cm.DatasetSchema).where(cm.DatasetSchema.dataset_id == orders.id))).scalars()}
            cols["id"].description = "주문 번호(사람이 씀)"
            cols["amount"].description = "주문 금액"
            cols["amount"].unit = "원"
            cols["old_name"].description = "구매자 이름"
            cols["old_name"].pii_type = "NAME"
            db.add_all([cm.DatasetProperty(dataset_id=orders.id, property_key="argus.avro_schema",
                                           property_value=json.dumps(EDITED, ensure_ascii=False)),
                        cm.DatasetProperty(dataset_id=orders.id, property_key="note", property_value="사용자 속성")])
            await db.commit()
            return make_db, dsid, orders.id

    make_db, dsid, ds_id = asyncio.run(_init())
    return make_db, dsid, ds_id, state, changed


def _run(coro):
    return asyncio.run(coro)


async def _props(db, ds_id) -> dict[str, str]:
    return {p.property_key: p.property_value for p in (await db.execute(
        select(cm.DatasetProperty).where(cm.DatasetProperty.dataset_id == ds_id))).scalars()}


def test_direct_ingest_keeps_override_and_diverges(env):
    make_db, dsid, ds_id, state, changed = env

    async def _go():
        async with make_db() as db:
            # 레지스트리 v1 = 편집본
            v1 = await registry.register_current(db, ds_id)
            assert v1["version"] == 1 and json.loads(v1["schema"]) == EDITED
            # 외부 Avro API 캐시를 채워 둔다
            avro, _hit = await external_service.get_dataset_avro_schema(db, ds_id)
            assert avro == EDITED
            assert (await external_service.get_dataset_avro_schema(db, ds_id))[1] is True

        # 원천 변경: id 타입 int→bigint, old_name → buyer_name(이름 변경), status 추가 — 추가가 둘이라 이름 변경 후보도 아니다
        state["tables"] = [_table(_col("id", "bigint"), _col("amount", "decimal(10,2)", ordinal=1),
                                  _col("buyer_name", "varchar(20)", "STRING", 2),
                                  _col("status", "varchar(10)", "STRING", 3, comment="주문 상태"))]
        changed.clear()
        async with make_db() as db:
            res = await catalog_sync.sync_datasource_metadata(db, dsid)
            assert res.tables_updated == 1 and not res.errors

        async with make_db() as db:
            # (1) 편집본 · 사용자 속성은 남는다
            props = await _props(db, ds_id)
            assert json.loads(props["argus.avro_schema"]) == EDITED and props["note"] == "사용자 속성"
            # (1) 남은 컬럼의 큐레이션은 보존, 모호한 이름 변경(삭제 1 · 추가 2)의 설명 · 개인정보 유형은 사라진다
            cols = {f.field_path: f for f in (await db.execute(
                select(cm.DatasetSchema).where(cm.DatasetSchema.dataset_id == ds_id))).scalars()}
            assert set(cols) == {"id", "amount", "buyer_name", "status"}
            assert cols["id"].description == "주문 번호(사람이 씀)" and cols["id"].native_type == "bigint"
            assert (cols["amount"].description, cols["amount"].unit) == ("주문 금액", "원")
            assert cols["buyer_name"].description is None and cols["buyer_name"].pii_type is None
            assert cols["status"].description == "주문 상태"   # 원천 코멘트

            # (2) 스냅샷: 추가 2 · 변경 1 · 삭제 1, 스키마 변경 규칙 알림 — 모호한 이름 변경은 삭제 + 추가로 보인다
            snap = (await db.execute(select(cm.SchemaSnapshot).where(cm.SchemaSnapshot.dataset_id == ds_id)
                                     .order_by(cm.SchemaSnapshot.id.desc()))).scalars().first()
            kinds = sorted((c["type"], c["field"]) for c in json.loads(snap.changes_json))
            assert kinds == [("ADD", "buyer_name"), ("ADD", "status"), ("DROP", "old_name"), ("MODIFY", "id")]
            assert snap.change_summary == "추가 2개, 변경 1개, 삭제 1개"

            # 캐시: 스키마 변경 커밋에서 이 데이터셋의 Avro 캐시가 지워졌다
            assert ds_id in changed
            avro, hit = await external_service.get_dataset_avro_schema(db, ds_id)
            assert hit is False
            # (3) 편집본이 그대로 나가 실제 스키마와 어긋난다 — 없는 old_name, 빠진 status · buyer_name
            assert avro == EDITED
            assert {f["name"] for f in avro["fields"]} != set(cols)
            # (4) 레지스트리: 지문이 같아 새 버전이 생기지 않는다(호환성 검사도 없다)
            again = await registry.register_current(db, ds_id)
            assert again["version"] == 1
            assert (await registry.versions(db, ds_id)) == [1]

    _run(_go())


def test_alert_on_schema_change(env):
    make_db, dsid, ds_id, state, _changed = env
    state["tables"] = [_table(_col("id", "int"), _col("amount", "decimal(10,2)", ordinal=1))]   # old_name 삭제

    async def _go():
        async with make_db() as db:
            await catalog_sync.sync_datasource_metadata(db, dsid)
        async with make_db() as db:
            alerts = (await db.execute(select(LineageAlert))).scalars().all()
            # 하위 데이터셋이 없어도 '모든 데이터셋 · 스키마 변경' 규칙은 이 데이터셋에 알림을 만든다
            assert [a.source_dataset_id for a in alerts] == [ds_id], [a.change_summary for a in alerts]
            assert alerts[0].change_summary == "스키마 변경: 컬럼 삭제 1개"

    _run(_go())


def test_first_ingest_is_baseline_not_change(env):
    """처음 수집한 테이블은 기준점 스냅샷(변경 없음) — 모든 컬럼 '추가'로 알림을 만들지 않는다(DEF-DSRC-001)."""
    make_db, _dsid, ds_id, _state, _changed = env

    async def _go():
        async with make_db() as db:
            snap = (await db.execute(select(cm.SchemaSnapshot).where(cm.SchemaSnapshot.dataset_id == ds_id))).scalar_one()
            assert snap.change_summary == "최초 동기화" and json.loads(snap.changes_json) == []
            assert (await db.execute(select(LineageAlert))).scalars().all() == []

    _run(_go())


def test_removed_and_restored_table_keeps_override(env):
    make_db, dsid, ds_id, state, _changed = env
    other = catalog_sync.TableInfo(database="app", name="other", table_type="BASE TABLE", table_comment="x",
                                   columns=[_col("k", "int")])

    async def _go():
        state["tables"] = [other]                       # app.orders 가 원천에서 사라짐
        async with make_db() as db:
            res = await catalog_sync.sync_datasource_metadata(db, dsid)
            assert res.tables_removed == 1
        async with make_db() as db:
            assert (await db.get(cm.Dataset, ds_id)).status == "removed"
            assert "argus.avro_schema" in await _props(db, ds_id)
        state["tables"] = [other, ORIGINAL]             # 다시 나타남
        async with make_db() as db:
            await catalog_sync.sync_datasource_metadata(db, dsid)
        async with make_db() as db:
            assert (await db.get(cm.Dataset, ds_id)).status == "active"
            assert json.loads((await _props(db, ds_id))["argus.avro_schema"]) == EDITED

    _run(_go())


def test_properties_replace_keeps_internal_keys_unless_sent(env):
    """metadata-sync 보고 경로(PUT /properties 전체 교체) — 보내지 않은 argus.* 는 보존, 보내면 그 값으로 덮인다."""
    make_db, _dsid, ds_id, _state, changed = env

    async def _go():
        async with make_db() as db:
            await service.update_dataset_properties(db, ds_id, [{"key": "mysql.engine", "value": "InnoDB"}])
            props = await _props(db, ds_id)
            assert json.loads(props["argus.avro_schema"]) == EDITED
            assert "note" not in props     # 사용자 속성(접두어 없음)은 metadata-sync 가 실어 보내야 남는다
            # 조회 뒤 사용자가 편집본을 고쳤는데 수집이 조회 때 값을 실어 보내면 옛 값으로 되돌아간다
            # — metadata-sync 가 argus.* 를 보내지 않게 고친 이유(DEF-SYNC-002)
            stale = {**EDITED, "doc": "옛 편집본"}
            changed.clear()
            await service.update_dataset_properties(db, ds_id, [
                {"key": "argus.avro_schema", "value": json.dumps(stale, ensure_ascii=False)}])
            assert json.loads((await _props(db, ds_id))["argus.avro_schema"])["doc"] == "옛 편집본"
            assert ds_id in changed          # 대량 DELETE 라도 Avro 캐시를 지운다

    _run(_go())


def test_without_override_resync_registers_new_version(env):
    make_db, dsid, ds_id, state, _changed = env

    async def _go():
        async with make_db() as db:
            await service.update_dataset_properties(db, ds_id, [{"key": "argus.avro_schema", "value": ""}])
            v1 = await registry.register_current(db, ds_id)
            assert {f["name"] for f in json.loads(v1["schema"])["fields"]} == {"id", "amount", "old_name"}
        state["tables"] = [_table(_col("id", "int"), _col("amount", "decimal(10,2)", ordinal=1))]
        async with make_db() as db:
            await catalog_sync.sync_datasource_metadata(db, dsid)
        async with make_db() as db:
            avro, _ = await external_service.get_dataset_avro_schema(db, ds_id)
            assert [f["name"] for f in avro["fields"]] == ["id", "amount"]
            v2 = await registry.register_current(db, ds_id)
            # 컬럼 삭제(하위 호환이 깨질 수 있는 변경)도 검사 없이 새 버전 — 레지스트리 호환성 수준은 NONE
            assert v2["version"] == v1["version"] + 1

    _run(_go())
