# SPDX-License-Identifier: Apache-2.0
"""카탈로그 안 실데이터 통제 1-c(TODO-083) — 판정 함수 · 마스킹 · 샘플 API · 품질 위반 샘플.

``tests/test_access_request.py`` 의 in-memory SQLite 환경(env)을 그대로 쓴다.

실행:
    cd backend
    pytest tests/test_access_enforce.py
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace

from sqlalchemy import delete, select

import app.catalog.models as cm
from app.access import enforce, models
from app.access.policy import AccessPolicy
from app.audit.models import AdminAuditLog
from app.settings.models import CatalogConfiguration
from tests.test_access_request import V1, _tu, env  # noqa: F401 — env 는 pytest 픽스처


def _policy(mode: str, **kw) -> AccessPolicy:
    p = AccessPolicy(**kw)
    p.enforce = mode
    return p


def _set(factory, **cfg):
    async def run():
        async with factory() as db:
            for k, v in cfg.items():
                db.add(CatalogConfiguration(category="access", config_key=k, config_value=v))
            await db.commit()
    asyncio.run(run())


def _grant(factory, ds_id: int, who: str, level: str, columns: str | None = None, status: str = "ACTIVE"):
    async def run():
        async with factory() as db:
            db.add(models.DatasetGrant(dataset_id=ds_id, grantee=who, access_level=level, columns=columns,
                                       valid_from=date.today() - timedelta(days=1),
                                       valid_until=date.today() + timedelta(days=30), status=status))
            await db.commit()
    asyncio.run(run())


def _decide(factory, user, ds_id: int, policy: AccessPolicy, client: str | None = None):
    async def run():
        async with factory() as db:
            return await enforce.check_dataset_access(db, user, SimpleNamespace(id=ds_id), "READ",
                                                      client=client, policy=policy, path="/t")
    return asyncio.run(run())


def _drop_pii(factory, ds_id: int):
    async def run():
        async with factory() as db:
            await db.execute(delete(cm.DatasetSchema).where(cm.DatasetSchema.dataset_id == ds_id,
                                                            cm.DatasetSchema.field_path == "email"))
            await db.commit()
    asyncio.run(run())


def _audit(factory) -> list[str]:
    async def run():
        async with factory() as db:
            return [a.action for a in (await db.execute(select(AdminAuditLog))).scalars()]
    return asyncio.run(run())


def test_mask_helpers() -> None:
    assert enforce.mask_rows(["a", "b"], [["1", "x"], ["2", None]], {"b"}) == [["1", "***"], ["2", None]]
    assert enforce.mask_rows(["a"], [["1"]], set()) == [["1"]]
    assert enforce.mask_dicts([{"a": 1, "b": None}], {"a", "b"}) == [{"a": "***", "b": None}]


def test_decision_order(env) -> None:  # noqa: F811
    _c, _who, ids, factory, _fake, _up = env
    alice, owner, admin = _tu("alice"), _tu("owner1"), _tu("root", admin=True)
    internal = ids["internal"]          # INTERNAL 이지만 email(개인정보) 컬럼이 있어 열린 데이터셋이 아니다

    assert _decide(factory, alice, internal, _policy("off")).reason == "OFF"
    on = _policy("on")
    d = _decide(factory, alice, internal, on)
    assert not d.allowed and d.reason == "NO_GRANT"
    assert _decide(factory, admin, internal, on).reason == "ADMIN"
    assert _decide(factory, owner, internal, on).reason == "OWNER"

    # 마스킹 조회 권한 → 개인정보 컬럼만 가림, 컬럼 범위가 있으면 범위 밖도 가림
    _grant(factory, internal, "alice", "READ_MASKED")
    d = _decide(factory, alice, internal, on)
    assert d.allowed and d.reason == "GRANT" and d.masked == {"email"}
    _grant(factory, internal, "alice", "READ")       # 더 나은 권한이 있으면 그것
    assert _decide(factory, alice, internal, on).masked == set()
    _grant(factory, internal, "bob", "READ", columns='["amt"]')
    assert _decide(factory, _tu("bob"), internal, on).masked == {"email"}
    # 이행 대기 · 만료 권한은 안 된다
    _grant(factory, internal, "carol", "READ", status="PENDING_FULFILLMENT")
    assert not _decide(factory, _tu("carol"), internal, on).allowed

    # 개인정보가 없는 INTERNAL 은 열린 데이터셋, 열린 민감도에서 빼면 권한 필요
    _drop_pii(factory, ids["unset"])                  # 민감도 미지정 → INTERNAL
    assert _decide(factory, _tu("dave"), ids["unset"], on).reason == "OPEN"
    assert not _decide(factory, _tu("dave"), ids["unset"], _policy("on", open_sensitivities={"PUBLIC"})).allowed

    # 어시스턴트 — 관리자 계정이어도 열린 데이터셋만
    assert not _decide(factory, admin, internal, on, client="assistant").allowed
    assert _decide(factory, admin, ids["unset"], on, client="assistant").allowed

    assert _audit(factory).count("ACCESS_DENIED") >= 3


def test_audit_mode_observes(env) -> None:  # noqa: F811
    _c, _who, ids, factory, _fake, _up = env
    d = _decide(factory, _tu("alice"), ids["internal"], _policy("audit"))
    assert d.allowed and d.observed_deny and d.reason == "NO_GRANT"
    assert _audit(factory) == ["ACCESS_DENY_OBSERVED"]


def test_masked_csv(tmp_path) -> None:
    from app.catalog.router import _masked_csv

    p = tmp_path / "sample.csv"
    p.write_text('id,email,amt\n1,a@x.com,"1,000"\n2,,30\n', encoding="utf-8")
    assert _masked_csv(p, {"email"}) == 'id,email,amt\n1,***,"1,000"\n2,,30\n'
    (tmp_path / "delimiter.json").write_text('{"delimiter": "|", "has_header": false}', encoding="utf-8")
    p.write_text("1|a@x.com\n", encoding="utf-8")
    assert _masked_csv(p, {"email"}) == "***|***\n"


def test_sample_api(env, tmp_path, monkeypatch) -> None:  # noqa: F811
    """샘플 API — 통제를 켜면 403(access_request), 마스킹 권한이면 *** 로, 끄면 지금처럼."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.catalog import router as catalog_router
    from app.core.auth import get_current_user
    from app.core.database import get_session

    _c, who, ids, factory, _fake, _up = env
    ds = ids["internal"]

    async def _tables():     # 데이터셋 응답(태그 · 용어 · 속성 등)에 필요한 카탈로그 표
        engine = factory.kw["bind"]
        async with engine.begin() as conn:
            for t in cm.Base.metadata.sorted_tables:
                if t.name.startswith("catalog_"):
                    await conn.run_sync(lambda sc, t=t: t.create(sc, checkfirst=True))
    asyncio.run(_tables())
    pq.write_table(pa.table({"amt": ["10", "20"], "email": ["a@x.com", None]}), tmp_path / "sample.parquet")
    monkeypatch.setattr(catalog_router, "_sample_dir_by_datasource_or_400", lambda *_a: tmp_path)

    app = FastAPI()
    app.include_router(catalog_router.router, prefix=V1)

    async def _session():
        async with factory() as db:
            yield db

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_current_user] = lambda: who["user"]
    c = TestClient(app)
    url = f"{V1}/catalog/datasets/{ds}/sample"

    who["user"] = _tu("alice")
    assert c.get(url).json()["rows"] == [["10", "a@x.com"], ["20", None]]       # 통제 꺼짐(기본)
    _set(factory, access_request_enforce="on")
    r = c.get(url)
    assert r.status_code == 403 and r.json()["access_request"] is True
    _grant(factory, ds, "alice", "READ_MASKED")
    body = c.get(url).json()
    assert body["rows"] == [["10", "***"], ["20", None]] and body["masked_columns"] == ["email"]
    who["user"] = _tu("owner1")
    assert c.get(url).json()["rows"][0] == ["10", "a@x.com"]
    who["user"] = _tu("root", admin=True)
    assert c.get(url, headers={"X-Argus-Client": "assistant"}).status_code == 403

    # 있는지만 알려 주는 API — 이용 권한 통제와 무관, 파일이 없으면 False
    who["user"] = _tu("alice")
    assert c.get(f"{url}/exists").json() == {"exists": True}
    (tmp_path / "sample.parquet").unlink()
    assert c.get(f"{url}/exists").json() == {"exists": False}
    assert c.get(f"{V1}/catalog/datasets/99999/sample/exists").status_code == 404
