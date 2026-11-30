# SPDX-License-Identifier: Apache-2.0
"""Excel 로 데이터셋 · 컬럼 정보 일괄 등록 — 검증 계획 · 반영 · 내보내기 행 (TODO-CAT-008).

설계: design/dataset-bulk-import-design.md 4장(처리 규칙) · 5장(내보내기) · 7장(권한 · 감사).

흐름: :func:`build_plan` (파일 행 → 데이터셋별 동작 · 변경 · 오류 · 경고, 저장 없음) →
:func:`apply_plan` (데이터셋 하나씩 한 트랜잭션으로 반영 — 하나가 실패해도 나머지는 반영).
미리 보기(dry_run)는 계획만 돌려주고, 등록은 같은 파일로 계획을 다시 세워 반영한다(서버에 업로드 상태를 두지 않음).
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.bulk_xlsx import (
    FIELD_TYPES,
    MANUAL_TABLE_TYPES,
    ORIGINS,
    SHEET_COLUMNS,
    SHEET_DATASETS,
    ParsedWorkbook,
    SheetRow,
)
from app.catalog.models import (
    Catalog,
    Dataset,
    DatasetSchema,
    DatasetTag,
    Datasource,
    Owner,
    Tag,
)
from app.catalog.schema_flags import apply_key_flags
from app.core.html_sanitize import html_to_plain, sanitize_rich_html

logger = logging.getLogger(__name__)

Mode = Literal["skip", "fill_empty", "overwrite"]
Action = Literal["created", "updated", "unchanged", "skipped", "failed"]

# 길이 상한 — 모델 컬럼 · 스키마 요청과 같음. 경로는 URN(500자)에 데이터 소스 키 · 접미사가 붙으므로 400자.
_MAX = {
    "path": 400, "name": 255, "display_name": 255, "summary": 200,
    "field_path": 500, "field_display_name": 255, "native_type": 255, "unit": 50, "calculation": 2000,
}
_YES = {"Y", "YES", "TRUE", "1", "예", "O", "○"}
_NO = {"N", "NO", "FALSE", "0", "아니오", "아니요", "X", ""}
_LIST_SPLIT = re.compile(r"[;\n]")
_MAX_CHANGES = 30  # 결과에 보일 변경 줄 상한

# 카탈로그별 등록 락(같은 프로세스) — 같은 카탈로그에 동시 등록은 409. 미리 보기는 막지 않는다.
_locks: dict[int, asyncio.Lock] = {}


def catalog_lock(catalog_id: int) -> asyncio.Lock:
    return _locks.setdefault(catalog_id, asyncio.Lock())


# ---------------------------------------------------------------------------
# 응답 모델
# ---------------------------------------------------------------------------

class Issue(BaseModel):
    sheet: str
    row: int | None = None
    column: str | None = None
    message: str


class DatasetResult(BaseModel):
    path: str
    action: Action
    dataset_id: int | None = None
    name: str | None = None
    columns: int = 0
    is_synced: bool = False
    changes: list[str] = []
    errors: list[Issue] = []
    warnings: list[Issue] = []


class ImportSummary(BaseModel):
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    failed: int = 0
    warnings: int = 0


class ImportResponse(BaseModel):
    dry_run: bool
    catalog_id: int
    mode: Mode
    summary: ImportSummary
    file_warnings: list[Issue] = []
    results: list[DatasetResult]


# ---------------------------------------------------------------------------
# 값 정리
# ---------------------------------------------------------------------------

def plain_to_html(text: str) -> str:
    """일반 텍스트 설명 → 리치 텍스트(줄마다 한 문단). 빈 줄은 버린다 — ``html_to_plain`` 과 왕복이 같다."""
    lines = [ln.strip() for ln in text.splitlines()]
    return "".join(f"<p>{html.escape(ln)}</p>" for ln in lines if ln)


def _plain(text: str | None) -> str:
    """비교용 평문 — 줄 앞뒤 공백 · 빈 줄 정리."""
    return html_to_plain(text or "")


_SIMPLE_HTML = re.compile(r"^(?:\s|<p>|</p>|<br\s*/?>|[^<])*$", re.IGNORECASE)


def _has_rich_format(value: str | None) -> bool:
    """문단 · 줄바꿈 말고 다른 서식(굵게 · 목록 · 링크 등)이 있는 설명인지."""
    return bool(value) and not _SIMPLE_HTML.match(value or "")


def _split_list(value: str) -> list[str]:
    seen: dict[str, str] = {}
    for part in _LIST_SPLIT.split(value or ""):
        p = part.strip()
        if p and p.lower() not in seen:
            seen[p.lower()] = p
    return list(seen.values())


def _yes_no(value: str, default: str) -> str | None:
    """Y/N → "true"/"false". 비면 기본값, 알 수 없는 값이면 None."""
    v = (value or "").strip().upper()
    if v == "":
        return default
    if v in _YES:
        return "true"
    if v in _NO:
        return "false"
    return None


def _last_segment(path: str) -> str:
    parts = [p for p in re.split(r"[./\\]", path) if p]
    return parts[-1] if parts else path


# ---------------------------------------------------------------------------
# 계획
# ---------------------------------------------------------------------------

@dataclass
class _Item:
    """데이터셋 하나의 계획 — 결과(응답) + 반영에 쓸 값."""
    path: str
    result: DatasetResult
    row: SheetRow | None = None              # 데이터셋 시트 행(없으면 컬럼만 갱신)
    columns: list[SheetRow] = field(default_factory=list)
    existing: Dataset | None = None
    # 반영 값
    attrs: dict = field(default_factory=dict)        # 새 데이터셋: 생성 값 / 기존: 바꿀 속성
    fields: list[dict] | None = None                 # 새 데이터셋 · 수동 덮어쓰기: 전체 컬럼 목록
    field_updates: dict[str, dict] = field(default_factory=dict)  # 기존 컬럼별 설명성 칸 갱신
    tag_ids: list[int] = field(default_factory=list)
    tag_names: dict[int, str] = field(default_factory=dict)
    owners: list[str] = field(default_factory=list)

    def error(self, row: SheetRow | None, column: str | None, message: str) -> None:
        self.result.errors.append(Issue(sheet=row.sheet if row else SHEET_DATASETS,
                                        row=row.row if row else None, column=column, message=message))

    def warn(self, row: SheetRow | None, column: str | None, message: str) -> None:
        self.result.warnings.append(Issue(sheet=row.sheet if row else SHEET_DATASETS,
                                          row=row.row if row else None, column=column, message=message))


@dataclass
class ImportPlan:
    # 카탈로그는 값으로 들고 있는다 — 반영 중 실패한 데이터셋의 rollback 이 세션 객체를 만료시키므로
    catalog_id: int
    catalog_key: str
    catalog_name: str
    datasource: Datasource | None   # 데이터셋을 담는(담을) 데이터 소스 — 수동 데이터 소스가 아직 없으면 None
    is_manual: bool
    mode: Mode
    items: list[_Item]
    file_warnings: list[Issue]

    def response(self, dry_run: bool) -> ImportResponse:
        summary = ImportSummary()
        for it in self.items:
            setattr(summary, it.result.action, getattr(summary, it.result.action) + 1)
            summary.warnings += len(it.result.warnings)
        summary.warnings += len(self.file_warnings)
        return ImportResponse(dry_run=dry_run, catalog_id=self.catalog_id, mode=self.mode, summary=summary,
                              file_warnings=self.file_warnings, results=[it.result for it in self.items])


class PlanError(ValueError):
    """카탈로그 단위로 진행할 수 없음(수집 데이터 소스 없는 카탈로그 등) — 라우터가 409."""


async def _target_datasource(session: AsyncSession, catalog: Catalog) -> tuple[Datasource | None, bool]:
    from app.catalog.catalogs_service import (
        CatalogConflictError,
        manual_datasource_of,
        resolve_dataset_datasource,
    )
    if catalog.source_type == "ARGUS":
        return await manual_datasource_of(session, catalog.id), True
    try:
        return await resolve_dataset_datasource(session, catalog.id), False
    except CatalogConflictError as e:
        raise PlanError(str(e)) from None


def _check_len(item: _Item, row: SheetRow, label: str, value: str, limit: int) -> None:
    if len(value) > limit:
        item.error(row, label, f"{label}은(는) {limit}자 이하여야 합니다({len(value)}자).")


def _dataset_values(item: _Item, row: SheetRow, is_manual: bool) -> dict:
    """데이터셋 시트 행 → 검증된 값(빈 칸은 키 없음)."""
    v = row.values
    out: dict = {}
    for key, label, limit in (("name", "이름", _MAX["name"]), ("display_name", "논리명", _MAX["display_name"]),
                              ("summary", "요약", _MAX["summary"])):
        if v.get(key):
            _check_len(item, row, label, v[key], limit)
            out[key] = v[key]
    if v.get("description"):
        out["description"] = v["description"]
    if v.get("origin"):
        origin = v["origin"].upper()
        if origin not in ORIGINS:
            item.error(row, "환경", f"환경 '{v['origin']}' 은(는) {' · '.join(ORIGINS)} 중 하나여야 합니다.")
        else:
            out["origin"] = origin
    if v.get("table_type"):
        tt = v["table_type"].upper()
        if is_manual and tt not in MANUAL_TABLE_TYPES:
            item.error(row, "테이블 유형", f"테이블 유형 '{v['table_type']}' 은(는) {' · '.join(MANUAL_TABLE_TYPES)} 중 하나여야 합니다.")
        else:
            out["table_type"] = tt
    for label in row.formula_cols:
        item.warn(row, label, "수식 셀 — 계산된 값을 씁니다.")
    return out


def _column_values(item: _Item, row: SheetRow, need_type: bool) -> dict | None:
    """컬럼 시트 행 → 스키마 필드 dict(``ordinal`` 은 정수 또는 None). 오류면 None."""
    v = row.values
    before = len(item.result.errors)
    fp = v.get("field_path", "")
    if not fp:
        item.error(row, "컬럼명", "컬럼명이 비어 있습니다.")
    else:
        _check_len(item, row, "컬럼명", fp, _MAX["field_path"])
    ftype = (v.get("field_type") or "").upper()
    if ftype and ftype not in FIELD_TYPES:
        item.error(row, "타입", f"타입 '{v['field_type']}' 은(는) 목록({' · '.join(FIELD_TYPES)})에 없습니다 — "
                                "원천 타입은 '원천 타입' 열에 적으세요.")
    elif not ftype and need_type:
        item.error(row, "타입", "타입이 비어 있습니다.")
    out: dict = {"field_path": fp, "field_type": ftype or None}
    for key, label in (("display_name", "논리명"), ("native_type", "원천 타입"), ("description", "설명"),
                       ("unit", "단위"), ("calculation", "산정기준")):
        val = v.get(key, "")
        limit = _MAX["field_display_name"] if key == "display_name" else _MAX.get(key)
        if val and limit:
            _check_len(item, row, label, val, limit)
        out[key] = val
    for key, label, default in (("nullable", "NULL 허용", "true"), ("is_primary_key", "PK", "false"),
                                ("is_unique", "고유", "false"), ("is_indexed", "인덱스", "false")):
        yn = _yes_no(v.get(key, ""), default)
        if yn is None:
            item.error(row, label, f"{label} 값 '{v.get(key)}' 은(는) Y 또는 N 이어야 합니다.")
        out[key] = yn or default
    ordinal = v.get("ordinal", "")
    out["ordinal"] = None
    if ordinal:
        try:
            out["ordinal"] = int(ordinal)
        except ValueError:
            item.error(row, "순서", f"순서 '{ordinal}' 은(는) 정수여야 합니다.")
    for label in row.formula_cols:
        item.warn(row, label, "수식 셀 — 계산된 값을 씁니다.")
    return None if len(item.result.errors) > before else out


def _ordered_fields(item: _Item, rows: list[tuple[SheetRow, dict]]) -> list[dict]:
    """컬럼 행 → 순서대로 정렬한 스키마 필드(키 플래그 계산 포함). 컬럼명 중복은 오류."""
    seen: dict[str, SheetRow] = {}
    for row, f in rows:
        prev = seen.get(f["field_path"].lower())
        if prev is not None:
            item.error(row, "컬럼명", f"컬럼명 '{f['field_path']}' 이(가) 중복됩니다({prev.row}행과 같음).")
        seen[f["field_path"].lower()] = row
    indexed = [(f["ordinal"] if f["ordinal"] is not None else 10**9, i, f) for i, (_r, f) in enumerate(rows)]
    indexed.sort(key=lambda t: (t[0], t[1]))
    fields = []
    for pos, (_o, _i, f) in enumerate(indexed):
        d = dict(f)
        d["ordinal"] = pos
        d["index_from_source"] = f["is_indexed"] == "true"
        fields.append(d)
    return apply_key_flags(fields)


def _change(item: _Item, text: str) -> None:
    if len(item.result.changes) < _MAX_CHANGES:
        item.result.changes.append(text)
    elif len(item.result.changes) == _MAX_CHANGES:
        item.result.changes.append("… (더 있음)")


def _short(v) -> str:
    s = str(v) if v not in (None, "") else "(없음)"
    s = s.replace("\n", " ")
    return s if len(s) <= 40 else s[:39] + "…"


async def build_plan(
    session: AsyncSession, catalog_id: int, parsed: ParsedWorkbook, mode: Mode, current,
) -> ImportPlan:
    """파일 행으로 데이터셋별 계획을 세운다(저장 없음). 카탈로그가 없으면 ``CatalogNotFoundError``."""
    from app.catalog.catalogs_service import _get_catalog_or_404
    from app.catalog.dataset_owner import managed_dataset_ids
    from app.catalog.service import dataset_identity
    from app.core.urn import UrnError
    from app.permissions.router import check_feature
    from app.usermgr.models import ArgusUser

    catalog = await _get_catalog_or_404(session, catalog_id)
    datasource, is_manual = await _target_datasource(session, catalog)
    file_warnings = [Issue(**w) for w in parsed.warnings]

    items: dict[str, _Item] = {}
    order: list[str] = []

    def item_for(path: str) -> _Item:
        key = path.lower()
        if key not in items:
            items[key] = _Item(path=path, result=DatasetResult(path=path, action="created"))
            order.append(key)
        return items[key]

    # 1) 데이터셋 시트
    for row in parsed.datasets:
        path = row.values.get("path", "").strip().strip("/")
        if not path:
            it = item_for(f"({SHEET_DATASETS} {row.row}행)")
            it.row = row
            it.error(row, "경로", "경로가 비어 있습니다.")
            continue
        it = item_for(path)
        if it.row is not None:
            it.error(row, "경로", f"경로 '{path}' 가 데이터셋 시트에 두 번 나옵니다({it.row.row}행과 같음).")
            continue
        it.row = row
        _check_len(it, row, "경로", path, _MAX["path"])

    # 2) 컬럼 시트 — 데이터셋 경로로 묶는다
    for row in parsed.columns:
        path = row.values.get("dataset_path", "").strip().strip("/")
        if not path:
            it = item_for(f"({SHEET_COLUMNS} {row.row}행)")
            it.error(row, "데이터셋 경로", "데이터셋 경로가 비어 있습니다.")
            continue
        item_for(path).columns.append(row)

    # 3) 기존 데이터셋 찾기(URN)
    # 데이터셋 URN 범위는 이 카탈로그의 키다(design/urn-design.md)
    by_urn: dict[str, _Item] = {}
    if datasource is not None:
        for key in order:
            it = items[key]
            if it.path.startswith("("):
                continue
            try:
                by_urn[dataset_identity(catalog.catalog_key, it.path)[0]] = it
            except UrnError:
                it.error(it.row, "경로", f"경로 '{it.path}' 를 URN 으로 만들 수 없습니다(빈 단계 등).")
        urns = list(by_urn)
        for i in range(0, len(urns), 500):
            for ds in (await session.execute(select(Dataset).where(Dataset.urn.in_(urns[i:i + 500])))).scalars():
                by_urn[ds.urn].existing = ds

    # 4) 태그 · 사용자 · 권한 미리 읽기
    tag_names = {t.lower() for it in items.values() if it.row for t in _split_list(it.row.values.get("tags", ""))}
    tags: dict[str, tuple[int, str]] = {}
    if tag_names:
        for tid, tname in (await session.execute(
                select(Tag.id, Tag.name).where(func.lower(Tag.name).in_(tag_names)))).all():
            tags[tname.lower()] = (tid, tname)
    owner_names = {o.lower() for it in items.values() if it.row for o in _split_list(it.row.values.get("owners", ""))}
    users: set[str] = set()
    if owner_names:
        users = {u.lower() for u in (await session.execute(
            select(ArgusUser.username).where(func.lower(ArgusUser.username).in_(owner_names)))).scalars()}
    existing_ids = {it.existing.id for it in items.values() if it.existing is not None}
    is_admin = bool(getattr(current, "is_admin", False))
    username = getattr(current, "username", None)
    managed = existing_ids if is_admin else await managed_dataset_ids(session, username, existing_ids)
    can_edit_schema = await check_feature(session, current, "datasets.schema-edit")

    # 5) 데이터셋별 계획
    for key in order:
        it = items[key]
        if it.result.errors:
            it.result.action = "failed"
            continue
        ex = it.existing
        if ex is None:
            _plan_new(it, is_manual, tags, users)
        elif ex.status == "removed":
            it.error(it.row, "경로", f"지워진(원천에서 사라진) 데이터셋(id={ex.id})과 경로가 같습니다 — 되살리기는 하지 않습니다.")
        elif mode == "skip":
            it.result.action = "skipped"
            it.result.dataset_id = ex.id
            it.result.name = ex.name
        else:
            await _plan_existing(session, it, mode, is_manual, tags, users,
                                 can_edit=ex.id in managed, can_edit_schema=can_edit_schema,
                                 can_add_owner=is_admin or (ex.created_by and ex.created_by == username))
        if it.result.errors:
            it.result.action = "failed"

    return ImportPlan(catalog.id, catalog.catalog_key, catalog.name, datasource, is_manual, mode,
                      [items[k] for k in order], file_warnings)


def _resolve_tags_owners(it: _Item, tags: dict[str, tuple[int, str]], users: set[str]) -> None:
    if it.row is None:
        return
    for name in _split_list(it.row.values.get("tags", "")):
        hit = tags.get(name.lower())
        if hit is None:
            it.warn(it.row, "태그", f"없는 태그 '{name}' — 빼고 진행합니다(태그 관리에서 먼저 만드세요).")
        elif hit[0] not in it.tag_ids:
            it.tag_ids.append(hit[0])
            it.tag_names[hit[0]] = hit[1]
    for name in _split_list(it.row.values.get("owners", "")):
        if len(name) > 200:
            it.error(it.row, "소유자", "소유자 이름은 200자 이하여야 합니다.")
            continue
        if name.lower() not in users:
            it.warn(it.row, "소유자", f"등록되지 않은 사용자 '{name}' — 이름 그대로 소유자로 둡니다.")
        it.owners.append(name)


def _plan_new(it: _Item, is_manual: bool, tags: dict[str, tuple[int, str]], users: set[str]) -> None:
    if it.row is None:
        it.error(it.columns[0] if it.columns else None, "데이터셋 경로",
                 f"데이터셋 '{it.path}' 이(가) 데이터셋 시트에도, 이 카탈로그에도 없습니다.")
        return
    values = _dataset_values(it, it.row, is_manual)
    name = values.get("name") or _last_segment(it.path)
    _check_len(it, it.row, "이름", name, _MAX["name"])
    attrs = {
        "name": name,
        "qualified_name": it.path,
        "display_name": values.get("display_name"),
        "summary": values.get("summary"),
        "description": plain_to_html(values["description"]) if values.get("description") else None,
        "origin": values.get("origin") or ("PROD" if is_manual else None),
        "table_type": values.get("table_type") or ("TABLE" if is_manual else None),
    }
    rows = [(r, f) for r in it.columns if (f := _column_values(it, r, need_type=True)) is not None]
    fields = _ordered_fields(it, rows)
    if not it.columns:
        it.warn(it.row, None, "컬럼이 없습니다 — 데이터셋만 만듭니다.")
    _resolve_tags_owners(it, tags, users)
    it.attrs = attrs
    it.fields = fields
    it.result.action = "created"
    it.result.name = name
    it.result.columns = len(fields)


async def _plan_existing(
    session: AsyncSession, it: _Item, mode: Mode, is_manual: bool, tags: dict[str, tuple[int, str]], users: set[str],
    *, can_edit: bool, can_edit_schema: bool, can_add_owner: bool,
) -> None:
    ex = it.existing
    assert ex is not None
    synced = (ex.is_synced or "false") == "true"
    it.result.dataset_id = ex.id
    it.result.name = ex.name
    it.result.is_synced = synced
    if not can_edit:
        it.error(it.row or (it.columns[0] if it.columns else None), None,
                 "이 데이터셋을 바꿀 권한이 없습니다 — 데이터셋의 생성자 · 소유자 또는 관리자만 수정합니다.")
        return

    # 데이터셋 항목
    if it.row is not None:
        values = _dataset_values(it, it.row, is_manual and not synced)
        allowed = ("display_name", "summary", "description") if synced else (
            "name", "display_name", "summary", "description", "origin", "table_type")
        for key in values:
            if key not in allowed and (getattr(ex, key) or "") != values[key]:
                label = {"name": "이름", "origin": "환경", "table_type": "테이블 유형"}.get(key, key)
                it.warn(it.row, label, f"수집된 데이터셋이라 {label}은(는) 바꾸지 않습니다.")
        for key in allowed:
            new = values.get(key)
            if not new:
                continue
            cur = getattr(ex, key)
            if key == "description":
                if _plain(cur) == _plain(plain_to_html(new)):
                    continue
                if mode == "fill_empty" and _plain(cur):
                    continue
                if _has_rich_format(cur):
                    it.warn(it.row, "설명", "기존 설명의 서식(굵게 · 목록 · 링크 등)이 일반 텍스트로 바뀝니다.")
                it.attrs["description"] = plain_to_html(new)
                _change(it, f"설명: {_short(_plain(cur))} → {_short(new)}")
                continue
            if (cur or "") == new:
                continue
            if mode == "fill_empty" and cur:
                continue
            it.attrs[key] = new
            label = {"name": "이름", "display_name": "논리명", "summary": "요약", "origin": "환경",
                     "table_type": "테이블 유형"}.get(key, key)
            _change(it, f"{label}: {_short(cur)} → {_short(new)}")

    # 컬럼
    if it.columns:
        existing_fields = list((await session.execute(
            select(DatasetSchema).where(DatasetSchema.dataset_id == ex.id).order_by(DatasetSchema.ordinal)
        )).scalars())
        by_path = {f.field_path.lower(): f for f in existing_fields}
        replace = mode == "overwrite" and not synced
        rows = [(r, f) for r in it.columns if (f := _column_values(it, r, need_type=replace)) is not None]
        if not can_edit_schema:
            it.error(it.columns[0], None, "컬럼을 바꿀 권한(스키마 편집 기능)이 없습니다.")
            return
        if replace:
            fields = _ordered_fields(it, rows)
            _plan_replace(it, existing_fields, fields)
        else:
            _plan_descriptive(it, rows, by_path, mode, synced)
        it.result.columns = len(rows)

    _resolve_tags_owners(it, tags, users)
    if it.tag_ids:
        have = set((await session.execute(
            select(DatasetTag.tag_id).where(DatasetTag.dataset_id == ex.id))).scalars())
        it.tag_ids = [t for t in it.tag_ids if t not in have]
        for t in it.tag_ids:
            _change(it, f"태그 추가: {it.tag_names.get(t, t)}")
    if it.owners:
        have_o = {o.lower() for o in (await session.execute(
            select(Owner.owner_name).where(Owner.dataset_id == ex.id))).scalars()}
        new_owners = [o for o in it.owners if o.lower() not in have_o]
        if new_owners and not can_add_owner:
            it.warn(it.row, "소유자", "소유자 추가는 데이터셋 생성자 · 관리자만 합니다 — 소유자는 건너뜁니다.")
            new_owners = []
        it.owners = new_owners
        for o in new_owners:
            _change(it, f"소유자 추가: {o}")

    if it.result.errors:
        return
    has_change = bool(it.attrs or it.fields is not None or it.field_updates or it.tag_ids or it.owners)
    it.result.action = "updated" if has_change else "unchanged"


_STRUCT_ATTRS = ("field_type", "native_type", "nullable", "is_primary_key", "is_unique", "is_indexed")
_DESC_ATTRS = ("display_name", "description", "unit", "calculation")
_LABELS = {"display_name": "논리명", "description": "설명", "unit": "단위", "calculation": "산정기준",
           "field_type": "타입", "native_type": "원천 타입", "nullable": "NULL 허용", "is_primary_key": "PK",
           "is_unique": "고유", "is_indexed": "인덱스", "ordinal": "순서"}


def _plan_replace(it: _Item, existing: list[DatasetSchema], fields: list[dict]) -> None:
    """수동 데이터셋 덮어쓰기 — 파일의 컬럼으로 교체. 파일의 빈 설명성 칸은 기존 값을 둔다."""
    by_path = {f.field_path: f for f in existing}
    new_paths = {f["field_path"] for f in fields}
    changed = False
    for f in fields:
        old = by_path.get(f["field_path"])
        if old is None:
            _change(it, f"컬럼 추가: {f['field_path']}")
            changed = True
            continue
        for attr in _STRUCT_ATTRS:
            if f.get(attr) is not None and str(getattr(old, attr) if getattr(old, attr) is not None else "") != str(f[attr] or ""):
                if attr == "native_type" and not f[attr]:
                    continue
                _change(it, f"컬럼 {f['field_path']} {_LABELS[attr]}: {_short(getattr(old, attr))} → {_short(f[attr])}")
                changed = True
        for attr in _DESC_ATTRS:
            if f.get(attr) and (getattr(old, attr) or "") != f[attr]:
                _change(it, f"컬럼 {f['field_path']} {_LABELS[attr]}: {_short(getattr(old, attr))} → {_short(f[attr])}")
                changed = True
    for old in existing:
        if old.field_path not in new_paths:
            _change(it, f"컬럼 삭제: {old.field_path}")
            changed = True
    # 순서는 값이 아니라 상대 순서로 비교한다(수집은 1부터, 화면 · 일괄 등록은 0부터 센다)
    kept_old = [f.field_path for f in sorted(existing, key=lambda x: (x.ordinal or 0, x.id or 0)) if f.field_path in new_paths]
    kept_new = [f["field_path"] for f in fields if f["field_path"] in by_path]
    if kept_old != kept_new:
        _change(it, "컬럼 순서 변경")
        changed = True
    if changed:
        it.fields = fields


def _plan_descriptive(it: _Item, rows: list[tuple[SheetRow, dict]], by_path: dict[str, DatasetSchema],
                      mode: Mode, synced: bool) -> None:
    """설명성 칸만 — 빈 칸만 채우기(수동 · 수집) 또는 수집 데이터셋 덮어쓰기. 컬럼을 더하거나 빼지 않는다."""
    seen: set[str] = set()
    for row, f in rows:
        key = f["field_path"].lower()
        if key in seen:
            it.error(row, "컬럼명", f"컬럼명 '{f['field_path']}' 이(가) 중복됩니다.")
            continue
        seen.add(key)
        old = by_path.get(key)
        if old is None:
            why = "수집된 데이터셋에는 컬럼을 더하지 않습니다" if synced else "빈 칸만 채우기는 컬럼을 더하지 않습니다"
            it.warn(row, "컬럼명", f"데이터셋에 없는 컬럼 '{f['field_path']}' — {why}.")
            continue
        if synced and f.get("field_type") and (old.field_type or "") != f["field_type"]:
            it.warn(row, "타입", f"수집된 타입과 다릅니다({old.field_type} ≠ {f['field_type']}) — 구조는 바꾸지 않습니다.")
        upd: dict = {}
        for attr in _DESC_ATTRS:
            new = f.get(attr)
            if not new:
                continue
            cur = getattr(old, attr) or ""
            if cur == new or (mode == "fill_empty" and cur):
                continue
            upd[attr] = new
            _change(it, f"컬럼 {old.field_path} {_LABELS[attr]}: {_short(cur)} → {_short(new)}")
        if upd:
            it.field_updates[old.field_path] = upd
    if synced:
        missing = [f.field_path for k, f in by_path.items() if k not in seen]
        if missing and seen:
            shown = ", ".join(missing[:5]) + (" …" if len(missing) > 5 else "")
            it.warn(it.columns[0], None, f"파일에 없는 수집 컬럼 {len(missing)}개({shown}) — 그대로 둡니다.")


# ---------------------------------------------------------------------------
# 반영
# ---------------------------------------------------------------------------

async def apply_plan(session: AsyncSession, plan: ImportPlan, current) -> None:
    """계획을 데이터셋 하나씩 반영한다. 실패한 데이터셋은 결과를 ``failed`` 로 바꾸고 다음으로 넘어간다."""
    from app.catalog.schemas import DatasetCreate, OwnerCreate, SchemaFieldCreate
    from app.catalog.service import create_dataset

    username = getattr(current, "username", None)
    for it in plan.items:
        r = it.result
        if r.action not in ("created", "updated"):
            continue
        try:
            if r.action == "created":
                req = DatasetCreate(
                    catalog_id=plan.catalog_id,
                    name=it.attrs["name"],
                    qualified_name=it.attrs["qualified_name"],
                    display_name=it.attrs.get("display_name"),
                    summary=it.attrs.get("summary"),
                    description=it.attrs.get("description"),
                    origin=it.attrs.get("origin"),
                    table_type=it.attrs.get("table_type"),
                    schema_fields=[SchemaFieldCreate(**_field_payload(f)) for f in (it.fields or [])],
                    tags=it.tag_ids,
                    owners=[OwnerCreate(owner_name=o) for o in it.owners],
                )
                created = await create_dataset(session, req, created_by=username)
                r.dataset_id = created.id
            else:
                await _apply_existing(session, it)
        except Exception as e:  # 데이터셋 하나의 실패는 결과로만 남긴다
            await session.rollback()
            logger.warning("일괄 등록 실패: catalog_id=%d path=%s err=%s", plan.catalog_id, it.path, e)
            r.action = "failed"
            msg = getattr(e, "detail", None) or str(e) or e.__class__.__name__
            r.errors.append(Issue(sheet=SHEET_DATASETS, row=it.row.row if it.row else None, column=None,
                                  message=f"저장하지 못했습니다: {msg}"))


def _field_payload(f: dict) -> dict:
    out = {k: f[k] for k in ("field_path", "field_type", "nullable", "is_primary_key", "is_unique",
                             "is_indexed", "ordinal")}
    out["field_type"] = out["field_type"] or "STRING"
    for k in ("display_name", "native_type", "description", "unit", "calculation"):
        if f.get(k):
            out[k] = f[k]
    return out


async def _apply_existing(session: AsyncSession, it: _Item) -> None:
    from types import SimpleNamespace

    from app.catalog.service import apply_schema_fields, save_schema_snapshot

    ds = (await session.execute(select(Dataset).where(Dataset.id == it.result.dataset_id))).scalars().one()
    for key, value in it.attrs.items():
        setattr(ds, key, sanitize_rich_html(value) if key == "description" else value)
    if it.fields is not None:
        old_fields = list((await session.execute(
            select(DatasetSchema).where(DatasetSchema.dataset_id == ds.id))).scalars())
        payload = [_field_payload(f) for f in it.fields]
        new_cols = [SimpleNamespace(
            name=f["field_path"], data_type=f["field_type"], native_type=f.get("native_type") or "",
            nullable=f["nullable"] == "true", is_primary_key=f["is_primary_key"] == "true",
            is_unique=f["is_unique"] == "true", is_indexed=f["is_indexed"] == "true", ordinal=f["ordinal"],
        ) for f in payload]
        try:
            async with session.begin_nested():
                await save_schema_snapshot(session, ds.id, old_fields, new_cols, from_sync=True)
        except Exception as e:
            logger.warning("스키마 스냅샷 저장 실패 dataset_id=%d: %s", ds.id, e)
        await apply_schema_fields(session, ds.id, old_fields, payload)
    if it.field_updates:
        rows = {f.field_path: f for f in (await session.execute(
            select(DatasetSchema).where(DatasetSchema.dataset_id == ds.id))).scalars()}
        for path, upd in it.field_updates.items():
            row = rows.get(path)
            if row is not None:
                for k, v in upd.items():
                    setattr(row, k, v)
    for tid in it.tag_ids:
        session.add(DatasetTag(dataset_id=ds.id, tag_id=tid))
    for name in it.owners:
        session.add(Owner(dataset_id=ds.id, owner_name=name, owner_type="TECHNICAL_OWNER"))
    await session.commit()
    from app.embedding.service import embed_dataset_background
    await embed_dataset_background(ds.id)


# ---------------------------------------------------------------------------
# 내보내기 행
# ---------------------------------------------------------------------------

async def export_rows(
    session: AsyncSession, catalog_id: int, *, manual_only: bool = False, ids: list[int] | None = None,
) -> tuple[list[dict], list[dict]]:
    """카탈로그 데이터셋(지워진 것 제외)을 서식 행으로. 경로는 URN 에서 데이터 소스 키를 뗀 값."""
    from app.catalog.catalogs_service import _get_catalog_or_404, is_manual_datasource

    await _get_catalog_or_404(session, catalog_id)
    q = (select(Dataset, Datasource).join(Datasource, Datasource.id == Dataset.datasource_id)
         .where(Dataset.catalog_id == catalog_id, Dataset.status != "removed")
         .order_by(Dataset.qualified_name, Dataset.id))
    if ids:
        q = q.where(Dataset.id.in_(ids))
    pairs = [(d, s) for d, s in (await session.execute(q)).all() if not manual_only or is_manual_datasource(s)]
    if not pairs:
        return [], []
    ds_ids = [d.id for d, _s in pairs]
    tags: dict[int, list[str]] = {}
    for did, tname in (await session.execute(
            select(DatasetTag.dataset_id, Tag.name).join(Tag, Tag.id == DatasetTag.tag_id)
            .where(DatasetTag.dataset_id.in_(ds_ids)).order_by(Tag.name))).all():
        tags.setdefault(did, []).append(tname)
    owners: dict[int, list[str]] = {}
    for did, oname in (await session.execute(
            select(Owner.dataset_id, Owner.owner_name).where(Owner.dataset_id.in_(ds_ids)).order_by(Owner.id))).all():
        owners.setdefault(did, []).append(oname)
    fields: dict[int, list[DatasetSchema]] = {}
    for f in (await session.execute(
            select(DatasetSchema).where(DatasetSchema.dataset_id.in_(ds_ids))
            .order_by(DatasetSchema.dataset_id, DatasetSchema.ordinal, DatasetSchema.id))).scalars():
        fields.setdefault(f.dataset_id, []).append(f)

    yn = lambda v: "Y" if (v or "false") == "true" else "N"  # noqa: E731
    d_rows: list[dict] = []
    c_rows: list[dict] = []
    for d, s in pairs:
        path = d.qualified_name or d.name
        d_rows.append({
            "path": path, "name": d.name, "display_name": d.display_name, "summary": d.summary,
            "description": _plain(d.description), "origin": d.origin, "table_type": d.table_type,
            "owners": "; ".join(owners.get(d.id, [])), "tags": "; ".join(tags.get(d.id, [])),
        })
        for i, f in enumerate(fields.get(d.id, []), start=1):
            c_rows.append({
                "dataset_path": path, "ordinal": i, "field_path": f.field_path, "display_name": f.display_name,
                "field_type": f.field_type, "native_type": f.native_type, "nullable": yn(f.nullable),
                "is_primary_key": yn(f.is_primary_key), "is_unique": yn(f.is_unique), "is_indexed": yn(f.is_indexed),
                "description": f.description, "unit": f.unit, "calculation": f.calculation,
            })
    return d_rows, c_rows
