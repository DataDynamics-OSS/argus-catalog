# SPDX-License-Identifier: Apache-2.0
"""데이터셋 목록의 소유자 필터(TODO-084, in-memory SQLite).

``owner=<username>`` 은 생성자이거나 소유자 목록(``"이름 (username)"`` · ``"username"``)에 오른 데이터셋.
목록 화면의 "내 데이터셋" 바로가기도 자기 아이디로 이 필터를 쓴다.
"""

from __future__ import annotations

import asyncio

import app.catalog.models as cm
from app.catalog import service
from app.catalog.schemas import DatasourceCreate
from tests.test_datasource_stage2 import _make_session


async def _run() -> None:
    make_db = await _make_session()
    async with make_db() as db:
        conn = await db.connection()
        await conn.run_sync(lambda sc: [m.__table__.create(sc, checkfirst=True)
                                        for m in (cm.Tag, cm.DatasetTag, cm.Owner)])
        await db.commit()

    async with make_db() as db:
        src = await service.create_datasource(db, DatasourceCreate(name="s", type="mysql"))
        ds = {}
        for n, creator, status in (("a", "alice", "active"), ("b", "bob", "active"), ("c", None, "active"),
                                   ("d", "alice", "removed"), ("e", "bob", "active")):
            row = cm.Dataset(urn=f"urn:argus:dataset:{src.datasource_id}:{n}", name=n, datasource_id=src.id,
                             qualified_name=f"{src.datasource_id}.{n}", created_by=creator, status=status)
            db.add(row)
            ds[n] = row
        await db.flush()
        db.add_all([
            cm.Owner(dataset_id=ds["b"].id, owner_name="앨리스 (alice)"),
            cm.Owner(dataset_id=ds["c"].id, owner_name="alice"),
            # 아이디 일부만 같은 이름은 맞추지 않는다
            cm.Owner(dataset_id=ds["e"].id, owner_name="앨리스2 (alice2)"),
        ])
        await db.commit()

        async def names(**kw) -> set[str]:
            page = await service.list_datasets(db, page_size=100, **kw)
            return {d.name for d in page.items}

        # 생성자 + 소유자 목록(두 형식), removed 는 상태를 주지 않으면 제외
        assert await names(owner="alice") == {"a", "b", "c"}
        assert await names(owner="alice", status="active,removed") == {"a", "b", "c", "d"}
        assert await names(owner="bob") == {"b", "e"}
        # "이름 (username)" 을 넘겨도 괄호 안 아이디로
        assert await names(owner="앨리스 (alice)") == {"a", "b", "c"}
        # 없는 사용자 · 빈 값
        assert await names(owner="nobody") == set()
        assert await names(owner="") == {"a", "b", "c", "e"}
        # 다른 조건과 교집합 · 개수도 같은 조건
        page = await service.list_datasets(db, owner="alice", status="removed")
        assert ([d.name for d in page.items], page.total) == (["d"], 1)


def test_dataset_list_owner_filter() -> None:
    """pytest 진입점."""
    asyncio.run(_run())
