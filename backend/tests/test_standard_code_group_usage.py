# SPDX-License-Identifier: Apache-2.0
"""표준 코드 그룹 사용처에 품질 지표 · 규칙이 잡힌다(TODO-160).

허용 값 규칙 · 지표의 ``{"code_group_id": N}`` 연결은 그룹 사용처(``code_group_usage``)에 나와야 그룹을 지울 때 경고할 수 있다.
지표에 할당된 규칙은 지표를 따르므로 규칙 목록에는 넣지 않는다(지표 쪽에 잡힘).
"""

from __future__ import annotations

import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.catalog.models as cm
import app.quality.models as qm
import app.standard.models as sm
from app.quality.rule_sql import code_group_expected
from app.standard import service


async def _run() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [cm.Base.metadata.tables[n] for n in (
        "catalog_datasources", "catalog_datasets", "catalog_quality_definition", "catalog_quality_rule")]
    tables += [sm.StandardDictionary.__table__, sm.CodeGroup.__table__, sm.CodeValue.__table__,
               sm.StandardDomain.__table__, sm.StandardChangeLog.__table__]
    pending, seen = list(tables), set()
    while pending:
        t = pending.pop()
        if t.name in seen:
            continue
        seen.add(t.name)
        if t not in tables:
            tables.append(t)
        pending.extend(fk.column.table for fk in t.foreign_keys)
    async with engine.begin() as conn:
        await conn.run_sync(lambda sc: cm.Base.metadata.create_all(sc, tables=tables))
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as db:
        d = sm.StandardDictionary(dict_name="공통")
        db.add(d)
        await db.flush()
        g, other = sm.CodeGroup(dictionary_id=d.id, group_name="사용여부"), sm.CodeGroup(dictionary_id=d.id, group_name="성별")
        db.add_all([g, other])
        await db.flush()
        src = cm.Datasource(datasource_id="s1", name="src", type="trino", origin="PROD")
        db.add(src)
        await db.flush()
        ds = cm.Dataset(urn="x.1.dataset", name="orders", datasource_id=src.id, origin="PROD", status="active")
        db.add(ds)
        await db.flush()
        ref = code_group_expected(g.id)
        linked = qm.QualityDefinition(name="사용여부 코드", category="CODE", check_type="ACCEPTED_VALUES", expected_value=ref)
        db.add_all([
            linked,
            qm.QualityDefinition(name="성별 코드", category="CODE", check_type="ACCEPTED_VALUES",
                                 expected_value=code_group_expected(other.id)),
            qm.QualityDefinition(name="여부 목록", category="YN", check_type="ACCEPTED_VALUES", expected_value='["Y","N"]'),
        ])
        await db.flush()
        db.add_all([
            qm.QualityRule(dataset_id=ds.id, rule_name="use_yn 허용 값", check_type="ACCEPTED_VALUES",
                           column_name="use_yn", expected_value=ref),
            # 지표에 할당된 규칙 — 지표 쪽에 잡히므로 규칙 목록에는 없다
            qm.QualityRule(dataset_id=ds.id, rule_name="del_yn 허용 값", check_type="ACCEPTED_VALUES",
                           column_name="del_yn", expected_value=ref, definition_id=linked.id),
            # 그룹 번호 12 가 다른 그룹(1x)과 문자열로 겹쳐도 정확히 맞춘다
            qm.QualityRule(dataset_id=ds.id, rule_name="다른 그룹", check_type="ACCEPTED_VALUES",
                           column_name="sex", expected_value=code_group_expected(other.id)),
            qm.QualityRule(dataset_id=ds.id, rule_name="정규식", check_type="REGEX", column_name="x",
                           expected_value=ref),
        ])
        await db.flush()

        usage = await service.code_group_usage(db, g.id)
        assert usage is not None
        assert [u.name for u in usage.quality_definitions] == ["사용여부 코드"]
        assert [u.name for u in usage.quality_rules] == ["orders · use_yn 허용 값"]
        other_usage = await service.code_group_usage(db, other.id)
        assert [u.name for u in other_usage.quality_definitions] == ["성별 코드"]
        assert [u.name for u in other_usage.quality_rules] == ["orders · 다른 그룹"]
    await engine.dispose()


def test_code_group_usage_lists_quality_refs() -> None:
    asyncio.run(_run())
