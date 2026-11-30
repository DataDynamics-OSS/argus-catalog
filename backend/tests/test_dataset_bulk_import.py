# SPDX-License-Identifier: Apache-2.0
"""Excel 로 데이터셋 · 컬럼 일괄 등록 (TODO-CAT-008, design/dataset-bulk-import-design.md) — in-memory SQLite.

- 서식: 빈 서식 읽기, 머리글 순서 무관, 필수 머리글 · 시트 없음, 매크로 · 비 .xlsx 거절, 수식 셀 · 병합 셀
- 새 데이터셋: 미리 보기는 DB 불변, 등록 → 수동 데이터 소스 · URN · 컬럼 순서 · 키 플래그 · 태그 · 소유자
- 오류는 그 데이터셋만 실패(타입 · 컬럼명 중복 · 경로 중복 · 고아 컬럼 행), 나머지 반영
- 기존 데이터셋: 건너뛰기 · 빈 칸만 채우기 · 덮어쓰기(컬럼 교체 · 순서 · 태그 더하기만), 두 번째는 변경 없음
- 수집 데이터셋: 설명성 칸만, 구조 차이는 경고
- 권한: 남의 데이터셋은 그 데이터셋만 실패
- 내보내기 → 다시 올리기는 변경 없음, "=" 로 시작하는 값은 문자열
- 라우터: 400 · 감사 로그

실행:
    cd backend
    PYTHONPATH=$(pwd) python -m tests.test_dataset_bulk_import
"""

from __future__ import annotations

import asyncio
import io
import zipfile

from fastapi import HTTPException
from sqlalchemy import func, select
from starlette.datastructures import UploadFile

import app.catalog.models as cm
from app.catalog import bulk_import, bulk_xlsx, catalogs_router, service
from app.catalog.bulk_xlsx import BulkFileError, build_workbook, read_workbook
from app.catalog.schema_flags import apply_key_flags
from app.catalog.schemas import DatasetCreate, DatasourceCreate, SchemaFieldCreate
from tests.test_catalog_registration import _argus_catalog
from tests.test_catalog_registration import _make_session as _reg_session


class _Admin:
    username = "admin"
    is_admin = True


class _Kim:
    username = "mjkim"
    is_admin = False


async def _make_session():
    from app.usermgr.models import ArgusUser
    make_db = await _reg_session()
    async with make_db() as db:
        conn = await db.connection()
        from app.usermgr.models import ArgusRole
        await conn.run_sync(lambda sc: ArgusRole.__table__.create(sc, checkfirst=True))
        await conn.run_sync(lambda sc: ArgusUser.__table__.create(sc, checkfirst=True))
        await db.commit()
    return make_db


def _xlsx(datasets: list[dict], columns: list[dict]) -> bytes:
    return build_workbook(datasets, columns)


async def _plan(db, catalog_id, data: bytes, mode="skip", user=_Admin()):
    return await bulk_import.build_plan(db, catalog_id, read_workbook(data), mode, user)


async def _run(db, catalog_id, data: bytes, mode="skip", user=_Admin()):
    plan = await _plan(db, catalog_id, data, mode, user)
    await bulk_import.apply_plan(db, plan, user)
    return plan.response(dry_run=False)


def _by_path(resp):
    return {r.path: r for r in resp.results}


async def _fields(db, dataset_id):
    return list((await db.execute(select(cm.DatasetSchema).where(cm.DatasetSchema.dataset_id == dataset_id)
                                  .order_by(cm.DatasetSchema.ordinal))).scalars())


# ---------------------------------------------------------------------------

def _test_key_flags() -> None:
    rows = apply_key_flags([
        {"is_primary_key": "true", "is_unique": "false", "is_indexed": "false"},
        {"is_primary_key": "false", "is_unique": "false", "is_indexed": "true", "index_from_source": True},
        {"is_primary_key": "false", "is_unique": "false", "is_indexed": "true"},
    ])
    assert [(r["is_unique"], r["is_indexed"]) for r in rows] == [("true", "true"), ("false", "true"), ("false", "false")]
    assert "index_from_source" not in rows[1]
    comp = apply_key_flags([{"is_primary_key": "true", "is_unique": "false", "is_indexed": "false"}] * 2)
    assert [(r["is_unique"], r["is_indexed"]) for r in comp] == [("false", "true")] * 2


def _test_workbook_read() -> None:
    # 빈 서식은 행이 없다(안내 시트의 예시는 읽지 않음)
    p = read_workbook(build_workbook())
    assert p.datasets == [] and p.columns == [] and p.warnings == []

    from openpyxl import Workbook, load_workbook
    # 머리글 순서를 바꾸고 모르는 열 · 수식 · 병합 셀
    wb = Workbook()
    ws = wb.active
    ws.title = "데이터셋"
    ws.append(["논리명", "비고", "경로"])
    ws.append(["주문", "x", "sales.orders"])
    ws.append(["=\"합\"&\"계\"", None, "sales.sum"])
    wc = wb.create_sheet("컬럼")
    wc.append(["데이터셋 경로", "컬럼명", "타입"])
    wc.append(["sales.orders", "id", "number"])
    wc.append([None, "amount", "NUMBER"])
    wc.merge_cells("A2:A3")
    buf = io.BytesIO()
    wb.save(buf)
    p = read_workbook(buf.getvalue())
    assert [r.values["path"] for r in p.datasets] == ["sales.orders", "sales.sum"]
    assert p.datasets[0].values["display_name"] == "주문"
    assert p.datasets[1].formula_cols == ["논리명"]  # 저장된 계산 값이 없어 빈 값 + 수식 표시
    assert [w["column"] for w in p.warnings] == ["비고"]
    assert [r.values["dataset_path"] for r in p.columns] == ["sales.orders", "sales.orders"]  # 병합 셀 채움

    # 필수 머리글 없음 · 시트 없음 · 비 xlsx · 매크로
    wb2 = load_workbook(io.BytesIO(buf.getvalue()))
    wb2["컬럼"].delete_cols(3)  # 타입 열 제거
    b2 = io.BytesIO()
    wb2.save(b2)
    for bad, needle in ((b2.getvalue(), "필수 머리글"), (b"a,b\n1,2\n", ".xlsx"),):
        try:
            read_workbook(bad)
        except BulkFileError as e:
            assert needle in str(e), e
        else:
            raise AssertionError("expected BulkFileError")
    wb3 = load_workbook(io.BytesIO(buf.getvalue()))
    del wb3["컬럼"]
    b3 = io.BytesIO()
    wb3.save(b3)
    try:
        read_workbook(b3.getvalue())
        raise AssertionError("expected missing sheet")
    except BulkFileError as e:
        assert "'컬럼' 시트" in str(e)
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z, zipfile.ZipFile(io.BytesIO(buf.getvalue())) as src:
        for n in src.namelist():
            z.writestr(n, src.read(n))
        z.writestr("xl/vbaProject.bin", b"x")
    try:
        read_workbook(zbuf.getvalue())
        raise AssertionError("expected macro reject")
    except BulkFileError as e:
        assert "매크로" in str(e)


_NEW_DS = [
    {"path": "sales.orders", "display_name": "주문", "summary": "주문 헤더", "description": "첫 줄\n둘째 줄",
     "tags": "매출; 없는태그", "owners": "mjkim; ghost"},
    {"path": "sales.items", "origin": "DEV", "table_type": "view"},
]
_NEW_COLS = [
    {"dataset_path": "sales.orders", "ordinal": 2, "field_path": "amount", "field_type": "NUMBER",
     "native_type": "DECIMAL(12,2)", "unit": "원", "display_name": "금액"},
    {"dataset_path": "sales.orders", "ordinal": 1, "field_path": "order_id", "field_type": "number",
     "is_primary_key": "Y", "nullable": "N"},
    {"dataset_path": "sales.orders", "ordinal": 3, "field_path": "customer_id", "field_type": "NUMBER",
     "is_indexed": "Y"},
    {"dataset_path": "sales.items", "field_path": "order_id", "field_type": "NUMBER", "is_primary_key": "Y"},
    {"dataset_path": "sales.items", "field_path": "line_no", "field_type": "NUMBER", "is_primary_key": "Y"},
]


async def _test_create_new() -> None:
    make_db = await _make_session()
    async with make_db() as db:
        cat = await _argus_catalog(db)
        db.add(cm.Tag(name="매출"))
        from app.usermgr.models import ArgusRole, ArgusUser
        role = ArgusRole(role_id="argus-user", name="User")
        db.add(role)
        await db.flush()
        db.add(ArgusUser(username="mjkim", email="mj@example.com", first_name="민준", last_name="김",
                         password_hash="x", role_id=role.id))
        await db.commit()
        data = _xlsx(_NEW_DS, _NEW_COLS)

        # 미리 보기 — DB 불변(수동 데이터 소스도 만들지 않음)
        before = await db.scalar(select(func.count()).select_from(cm.Dataset))
        resp = (await _plan(db, cat.id, data)).response(dry_run=True)
        assert resp.summary.created == 2 and resp.summary.failed == 0, resp
        assert await db.scalar(select(func.count()).select_from(cm.Dataset)) == before
        r = _by_path(resp)["sales.orders"]
        assert r.columns == 3 and r.name == "orders"
        msgs = " ".join(w.message for w in r.warnings)
        assert "없는태그" in msgs and "ghost" in msgs and "mjkim" not in msgs

        resp = await _run(db, cat.id, data)
        assert resp.summary.created == 2, resp
        r = _by_path(resp)
        orders = await service.get_dataset(db, r["sales.orders"].dataset_id)
        assert orders.urn.endswith(":sales.orders") and orders.qualified_name == "sales.orders" and orders.display_name == "주문"
        assert orders.description == "<p>첫 줄</p><p>둘째 줄</p>" and orders.origin == "PROD" and orders.table_type == "TABLE"
        assert [t.name for t in orders.tags] == ["매출"]
        assert sorted(o.owner_name for o in orders.owners) == ["ghost", "mjkim"]
        f = await _fields(db, orders.id)
        assert [x.field_path for x in f] == ["order_id", "amount", "customer_id"]
        assert [(x.is_primary_key, x.is_unique, x.is_indexed, x.nullable) for x in f] == [
            ("true", "true", "true", "false"), ("false", "false", "false", "true"), ("false", "false", "true", "true")]
        assert f[1].unit == "원" and f[1].native_type == "DECIMAL(12,2)" and f[1].display_name == "금액"
        items = await service.get_dataset(db, r["sales.items"].dataset_id)
        assert items.origin == "DEV" and items.table_type == "VIEW"
        fi = await _fields(db, items.id)
        assert [(x.is_unique, x.is_indexed) for x in fi] == [("false", "true"), ("false", "true")]  # 복합 PK

        # 같은 파일을 다시 — 건너뛰기 / 덮어쓰기는 변경 없음
        assert (await _run(db, cat.id, data)).summary.skipped == 2
        again = await _run(db, cat.id, data, mode="overwrite")
        assert again.summary.unchanged == 2, [(x.path, x.changes) for x in again.results]


async def _test_errors_isolated() -> None:
    make_db = await _make_session()
    async with make_db() as db:
        cat = await _argus_catalog(db)
        data = _xlsx(
            [{"path": "ok.one"}, {"path": "bad.type"}, {"path": "dup.path"}, {"path": "dup.path"},
             {"path": "bad.cols"}, {"path": "x" * 401}],
            [{"dataset_path": "ok.one", "field_path": "a", "field_type": "STRING"},
             {"dataset_path": "bad.type", "field_path": "a", "field_type": "VARCHAR"},
             {"dataset_path": "bad.cols", "field_path": "a", "field_type": "STRING"},
             {"dataset_path": "bad.cols", "field_path": "A", "field_type": "STRING"},
             {"dataset_path": "bad.cols", "field_path": "z", "field_type": "STRING", "nullable": "maybe"},
             {"dataset_path": "nowhere", "field_path": "a", "field_type": "STRING"}],
        )
        resp = await _run(db, cat.id, data)
        r = _by_path(resp)
        assert r["ok.one"].action == "created"
        for p in ("bad.type", "dup.path", "bad.cols", "nowhere", "x" * 401):
            assert r[p].action == "failed", (p, r[p])
        assert r["bad.type"].errors[0].sheet == "컬럼" and r["bad.type"].errors[0].row == 3
        assert "VARCHAR" in r["bad.type"].errors[0].message
        assert {e.column for e in r["bad.cols"].errors} == {"컬럼명", "NULL 허용"}
        assert "두 번" in r["dup.path"].errors[0].message
        assert resp.summary.created == 1 and resp.summary.failed == 5


async def _test_existing_modes() -> None:
    make_db = await _make_session()
    async with make_db() as db:
        cat = await _argus_catalog(db)
        db.add_all([cm.Tag(name="A"), cm.Tag(name="B")])
        await db.commit()
        await _run(db, cat.id, _xlsx(
            [{"path": "s.t", "display_name": "원래", "tags": "A"}],
            [{"dataset_path": "s.t", "field_path": "a", "field_type": "STRING", "description": "기존 설명"},
             {"dataset_path": "s.t", "field_path": "b", "field_type": "STRING"}]))
        ds_id = (await db.execute(select(cm.Dataset.id).where(cm.Dataset.name == "t"))).scalar_one()

        file2 = _xlsx(
            [{"path": "s.t", "display_name": "새 이름", "summary": "요약", "tags": "B"}],
            [{"dataset_path": "s.t", "field_path": "b", "field_type": "NUMBER", "description": "b 설명"},
             {"dataset_path": "s.t", "field_path": "a", "field_type": "STRING", "description": "새 설명"},
             {"dataset_path": "s.t", "field_path": "c", "field_type": "DATE"}])
        # 빈 칸만 채우기: 논리명은 그대로, 요약 · b 설명만, 컬럼 c 는 더하지 않음(경고)
        resp = await _run(db, cat.id, file2, mode="fill_empty")
        r = resp.results[0]
        assert r.action == "updated", r
        ds = await service.get_dataset(db, ds_id)
        assert ds.display_name == "원래" and ds.summary == "요약"
        f = {x.field_path: x for x in await _fields(db, ds_id)}
        assert set(f) == {"a", "b"} and f["a"].description == "기존 설명" and f["b"].description == "b 설명"
        assert f["b"].field_type == "STRING"
        assert any("'c'" in w.message for w in r.warnings)
        assert sorted(t.name for t in ds.tags) == ["A", "B"]  # 태그는 더하기만

        # 덮어쓰기: 컬럼 교체(순서 · 타입 · c 추가), 설명 갱신, 태그 A 는 그대로
        resp = await _run(db, cat.id, file2, mode="overwrite")
        r = resp.results[0]
        assert r.action == "updated" and any("컬럼 추가: c" in c for c in r.changes), r.changes
        ds = await service.get_dataset(db, ds_id)
        assert ds.display_name == "새 이름"
        f = await _fields(db, ds_id)
        assert [(x.field_path, x.field_type) for x in f] == [("b", "NUMBER"), ("a", "STRING"), ("c", "DATE")]
        assert f[1].description == "새 설명"
        assert sorted(t.name for t in ds.tags) == ["A", "B"]
        # 컬럼 삭제
        resp = await _run(db, cat.id, _xlsx([], [{"dataset_path": "s.t", "field_path": "c", "field_type": "DATE"}]),
                          mode="overwrite")
        assert "컬럼 삭제: a" in resp.results[0].changes
        assert [x.field_path for x in await _fields(db, ds_id)] == ["c"]


async def _test_synced_descriptive_only() -> None:
    make_db = await _make_session()
    async with make_db() as db:
        pg = await service.create_datasource(db, DatasourceCreate(name="pg", type="postgresql"))
        d = await service.create_dataset(db, DatasetCreate(
            name="orders", datasource_id=pg.id, qualified_name="sales.orders", is_synced=True,
            schema_fields=[SchemaFieldCreate(field_path="id", field_type="NUMBER", is_primary_key="true"),
                           SchemaFieldCreate(field_path="memo", field_type="STRING")]))
        data = _xlsx(
            [{"path": "sales.orders", "display_name": "주문", "name": "renamed", "origin": "STAGING"}],
            [{"dataset_path": "sales.orders", "field_path": "id", "field_type": "STRING", "display_name": "주문 ID"},
             {"dataset_path": "sales.orders", "field_path": "extra", "field_type": "STRING"}])
        resp = await _run(db, d.catalog_id, data, mode="overwrite")
        r = resp.results[0]
        assert r.action == "updated" and r.is_synced, r
        got = await service.get_dataset(db, d.id)
        assert got.display_name == "주문" and got.name == "orders"
        f = {x.field_path: x for x in await _fields(db, d.id)}
        assert set(f) == {"id", "memo"} and f["id"].display_name == "주문 ID" and f["id"].field_type == "NUMBER"
        msgs = " | ".join(w.message for w in r.warnings)
        assert "이름" in msgs and "환경" in msgs and "타입" in msgs and "'extra'" in msgs and "memo" in msgs, msgs


async def _test_permission_per_dataset() -> None:
    make_db = await _make_session()
    async with make_db() as db:
        cat = await _argus_catalog(db)
        await _run(db, cat.id, _xlsx([{"path": "a.mine"}, {"path": "a.other"}], []))
        await db.execute(cm.Dataset.__table__.update().where(cm.Dataset.name == "mine").values(created_by="mjkim"))
        await db.commit()
        import app.permissions.router as perm

        orig = perm.check_feature

        async def allow(*_a, **_k):
            return True
        perm.check_feature = allow
        try:
            resp = await _run(db, cat.id, _xlsx([{"path": "a.mine", "summary": "s"}, {"path": "a.other", "summary": "s"},
                                                 {"path": "a.new"}], []), mode="overwrite", user=_Kim())
        finally:
            perm.check_feature = orig
        r = _by_path(resp)
        assert r["a.mine"].action == "updated" and r["a.other"].action == "failed" and r["a.new"].action == "created"
        assert "권한" in r["a.other"].errors[0].message


async def _test_export_roundtrip() -> None:
    make_db = await _make_session()
    async with make_db() as db:
        cat = await _argus_catalog(db)
        db.add(cm.Tag(name="매출"))
        await db.commit()
        await _run(db, cat.id, _xlsx(
            [{"path": "sales.orders", "summary": "=SUM(A1)", "description": "한 줄\n두 줄", "tags": "매출"}],
            [{"dataset_path": "sales.orders", "field_path": "id", "field_type": "NUMBER", "is_primary_key": "Y"},
             {"dataset_path": "sales.orders", "field_path": "v", "field_type": "STRING", "description": "+1",
              "is_indexed": "Y"}]))
        d_rows, c_rows = await bulk_import.export_rows(db, cat.id)
        assert d_rows[0]["path"] == "sales.orders" and d_rows[0]["description"] == "한 줄\n두 줄"
        assert [c["ordinal"] for c in c_rows] == [1, 2] and c_rows[1]["is_indexed"] == "Y"
        data = build_workbook(d_rows, c_rows)
        parsed = read_workbook(data)
        assert parsed.datasets[0].values["summary"] == "=SUM(A1)" and parsed.datasets[0].formula_cols == []
        resp = await _run(db, cat.id, data, mode="overwrite")
        assert resp.summary.unchanged == 1, [(x.path, x.changes) for x in resp.results]
        assert (await bulk_import.export_rows(db, cat.id, manual_only=True))[0]
        assert (await bulk_import.export_rows(db, cat.id, ids=[999])) == ([], [])


async def _test_router_and_audit() -> None:
    from app.audit.models import AdminAuditLog
    make_db = await _make_session()
    async with make_db() as db:
        cat = await _argus_catalog(db)

        def upload(data: bytes, name="f.xlsx"):
            return UploadFile(file=io.BytesIO(data), filename=name)

        try:
            await catalogs_router.import_catalog_datasets(cat.id, _Admin(), None, upload(b"nope"), True, "skip", db)
            raise AssertionError("expected 400")
        except HTTPException as e:
            assert e.status_code == 400
        data = _xlsx([{"path": "r.one"}], [{"dataset_path": "r.one", "field_path": "a", "field_type": "STRING"}])
        resp = await catalogs_router.import_catalog_datasets(cat.id, _Admin(), None, upload(data), True, "skip", db)
        assert resp.dry_run and resp.summary.created == 1
        assert await db.scalar(select(func.count()).select_from(AdminAuditLog)
                               .where(AdminAuditLog.action == "datasets.bulk_import")) == 0
        resp = await catalogs_router.import_catalog_datasets(cat.id, _Admin(), None, upload(data), False, "skip", db)
        assert not resp.dry_run and resp.summary.created == 1
        log = (await db.execute(select(AdminAuditLog).where(AdminAuditLog.action == "datasets.bulk_import"))).scalar_one()
        assert "생성 1" in log.summary and "f.xlsx" in log.detail
        try:
            await catalogs_router.import_catalog_datasets(999, _Admin(), None, upload(data), True, "skip", db)
            raise AssertionError("expected 404")
        except HTTPException as e:
            assert e.status_code == 404
        tpl = await catalogs_router.bulk_dataset_template(_Admin())
        assert read_workbook(tpl.body).datasets == []
        exp = await catalogs_router.export_catalog_datasets(cat.id, _Admin(), db, False, None)
        assert [r.values["path"] for r in read_workbook(exp.body).datasets] == ["r.one"]
        assert "filename*=UTF-8''" in exp.headers["content-disposition"]
        assert bulk_xlsx.MAX_DATASET_ROWS == 1000


_CASES = (
    _test_create_new,
    _test_errors_isolated,
    _test_existing_modes,
    _test_synced_descriptive_only,
    _test_permission_per_dataset,
    _test_export_roundtrip,
    _test_router_and_audit,
)


def test_dataset_bulk_import() -> None:
    """pytest 진입점."""
    _test_key_flags()
    _test_workbook_read()
    for case in _CASES:
        asyncio.run(case())


if __name__ == "__main__":
    test_dataset_bulk_import()
    print("test_dataset_bulk_import OK")
