# SPDX-License-Identifier: Apache-2.0
"""데이터셋 · 컬럼 일괄 등록 서식(.xlsx) — 서식 만들기 · 읽기 · 내보내기 (TODO-CAT-008).

설계: design/dataset-bulk-import-design.md 3장(서식) · 4.4(파일 검증) · 5장(내보내기).

- 시트: ``데이터셋``(한 행 = 데이터셋) · ``컬럼``(한 행 = 컬럼) · ``안내``(설명, 읽지 않음) · ``목록``(숨김, 드롭다운 값)
- 머리글(1행)은 한국어 라벨이고 라벨로 열을 찾는다 — 열 순서가 바뀌어도 되고, 모르는 열은 경고 후 무시한다.
- 읽기는 계산된 값을 쓰고(수식 셀은 경고), 병합 셀은 첫 칸 값으로 채운다.
- 내보내기는 문자열 셀을 문자열 형식으로 써 ``=`` 로 시작하는 값이 수식으로 실행되지 않게 한다.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime

TEMPLATE_ID = "dataset-bulk/1"

SHEET_DATASETS = "데이터셋"
SHEET_COLUMNS = "컬럼"
SHEET_GUIDE = "안내"
SHEET_LISTS = "목록"

# 파일 상한(설계 결정 7)
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024  # 압축 해제 크기 — 압축 폭탄 방지
MAX_DATASET_ROWS = 1000
MAX_COLUMN_ROWS = 50000

# 카탈로그 공통 타입(수동 데이터 소스의 스키마 편집기 · 수집 field_type 과 같은 값)
FIELD_TYPES = ["STRING", "NUMBER", "BOOLEAN", "DATE", "BYTES", "MAP", "ARRAY", "ENUM"]
ORIGINS = ["PROD", "DEV", "STAGING"]
MANUAL_TABLE_TYPES = ["TABLE", "VIEW", "FILE"]
YES_NO = ["Y", "N"]


@dataclass(frozen=True)
class Col:
    """서식의 열 하나 — 라벨(머리글), 키(내부 이름), 필수, 너비, 드롭다운 목록, 안내 문구."""
    label: str
    key: str
    required: bool = False
    width: int = 16
    choices: tuple[str, ...] = ()
    help: str = ""


DATASET_COLS: tuple[Col, ...] = (
    Col("경로", "path", True, 28, help="카탈로그 안 식별자. 예: sales.orders, 정산/월별매출.xlsx — 파일 안에서 유일"),
    Col("이름", "name", False, 20, help="비우면 경로의 마지막 마디"),
    Col("논리명", "display_name", False, 20),
    Col("요약", "summary", False, 30, help="200자 이하"),
    Col("설명", "description", False, 40, help="일반 텍스트 — 줄마다 한 문단"),
    Col("환경", "origin", False, 10, tuple(ORIGINS), "비우면 직접 등록 카탈로그는 PROD, 수집 카탈로그는 데이터 소스 환경"),
    Col("테이블 유형", "table_type", False, 12, tuple(MANUAL_TABLE_TYPES), "직접 등록 카탈로그: TABLE · VIEW · FILE, 비우면 TABLE"),
    Col("소유자", "owners", False, 18, help="사용자 이름, 여럿이면 ; 로 구분"),
    Col("태그", "tags", False, 18, help="등록된 태그 이름, 여럿이면 ; 로 구분 — 없는 태그는 빼고 진행"),
)

COLUMN_COLS: tuple[Col, ...] = (
    Col("데이터셋 경로", "dataset_path", True, 28, help="데이터셋 시트의 경로 또는 카탈로그에 이미 있는 데이터셋 경로"),
    Col("순서", "ordinal", False, 8, help="정수 — 비우면 시트에 나온 순서"),
    Col("컬럼명", "field_path", True, 22, help="데이터셋 안에서 유일"),
    Col("논리명", "display_name", False, 18),
    Col("타입", "field_type", True, 12, tuple(FIELD_TYPES), "카탈로그 공통 타입"),
    Col("원천 타입", "native_type", False, 16, help="자유 입력. 예: VARCHAR(50)"),
    Col("NULL 허용", "nullable", False, 10, tuple(YES_NO), "비우면 Y"),
    Col("PK", "is_primary_key", False, 6, tuple(YES_NO)),
    Col("고유", "is_unique", False, 6, tuple(YES_NO), "단일 PK 면 자동 Y"),
    Col("인덱스", "is_indexed", False, 8, tuple(YES_NO), "PK · 고유면 자동 Y"),
    Col("설명", "description", False, 40),
    Col("단위", "unit", False, 10, help="50자 이하"),
    Col("산정기준", "calculation", False, 30, help="2000자 이하"),
)


class BulkFileError(ValueError):
    """파일 전체를 받을 수 없음(형식 · 크기 · 필수 시트 · 머리글) — 라우터가 400 으로."""


@dataclass
class SheetRow:
    """읽은 행 하나 — 시트 · 엑셀 행 번호 · 키별 값(문자열, 비면 "")."""
    sheet: str
    row: int
    values: dict[str, str]
    formula_cols: list[str] = field(default_factory=list)  # 수식이었던 열의 라벨


@dataclass
class ParsedWorkbook:
    datasets: list[SheetRow]
    columns: list[SheetRow]
    warnings: list[dict]  # 파일 단위 경고(모르는 열 등) — {"sheet", "row", "column", "message"}


# ---------------------------------------------------------------------------
# 서식 · 내보내기
# ---------------------------------------------------------------------------

def _sheet(wb, title: str, cols: tuple[Col, ...], rows: list[dict], lists_ws):
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    ws = wb.create_sheet(title)
    req_fill = PatternFill("solid", fgColor="FDE68A")
    opt_fill = PatternFill("solid", fgColor="E5E7EB")
    for i, c in enumerate(cols, start=1):
        cell = ws.cell(row=1, column=i, value=c.label)
        cell.font = Font(bold=True)
        cell.fill = req_fill if c.required else opt_fill
        ws.column_dimensions[get_column_letter(i)].width = c.width
    ws.freeze_panes = "A2"
    for r, data in enumerate(rows, start=2):
        for i, c in enumerate(cols, start=1):
            v = data.get(c.key)
            if v is None or v == "":
                continue
            cell = ws.cell(row=r, column=i, value=v)
            if isinstance(v, str):
                # 수식 주입 방지 — "=…" 도 수식이 아닌 문자열로 쓴다(값은 그대로라 다시 올려도 같다)
                cell.data_type = "s"
    # 드롭다운 — 숨긴 목록 시트의 범위를 가리킨다
    for i, c in enumerate(cols, start=1):
        if not c.choices:
            continue
        ref = _list_ref(lists_ws, c.choices)
        dv = DataValidation(type="list", formula1=ref, allow_blank=True, showErrorMessage=True,
                            error=f"{c.label}: {', '.join(c.choices)} 중에서 고르세요.")
        letter = get_column_letter(i)
        dv.add(f"{letter}2:{letter}{max(len(rows) + 1, 1) + 1000}")
        ws.add_data_validation(dv)
    return ws


def _list_ref(lists_ws, choices: tuple[str, ...]) -> str:
    """목록 시트에 값 묶음을 한 열로 쓰고(같은 묶음은 재사용) 절대 참조를 돌려준다."""
    from openpyxl.utils import get_column_letter

    cache = lists_ws.__dict__.setdefault("_argus_lists", {})
    if choices in cache:
        return cache[choices]
    col = len(cache) + 1
    for r, v in enumerate(choices, start=1):
        lists_ws.cell(row=r, column=col, value=v)
    letter = get_column_letter(col)
    ref = f"'{SHEET_LISTS}'!${letter}$1:${letter}${len(choices)}"
    cache[choices] = ref
    return ref


def _guide(ws) -> None:
    from openpyxl.styles import Font

    lines: list[tuple[str, ...]] = [
        ("Argus Catalog 데이터셋 · 컬럼 일괄 등록 서식", ),
        ("",),
        ("1. '데이터셋' 시트에 한 행에 데이터셋 하나, '컬럼' 시트에 한 행에 컬럼 하나를 적습니다.",),
        ("2. 노란 머리글은 필수입니다. 머리글 이름은 바꾸지 마세요(열 순서는 바꿔도 됩니다).",),
        ("3. 카탈로그 › 카탈로그 상세 › 데이터셋 탭의 [Excel 가져오기]에서 올리면 저장 전에 검증 결과를 먼저 보여 줍니다.",),
        ("4. 이미 있는 데이터셋은 올릴 때 고른 방식(건너뛰기 · 빈 칸만 채우기 · 덮어쓰기)으로 처리합니다. 태그 · 소유자는 더하기만 합니다.",),
        ("5. 수집된 데이터셋은 논리명 · 요약 · 설명 · 컬럼의 논리명 · 설명 · 단위 · 산정기준만 바뀝니다(구조는 수집이 관리).",),
        ("",),
        ("시트", "열", "필수", "설명 · 허용 값"),
    ]
    for sheet, cols in ((SHEET_DATASETS, DATASET_COLS), (SHEET_COLUMNS, COLUMN_COLS)):
        for c in cols:
            allowed = " · ".join(c.choices)
            text = "; ".join(x for x in (c.help, f"허용 값: {allowed}" if allowed else "") if x)
            lines.append((sheet, c.label, "필수" if c.required else "", text))
    lines += [
        ("",),
        ("예시", "", "", ""),
        (SHEET_DATASETS, "경로 sales.orders · 논리명 주문 · 환경 PROD · 태그 매출", "", ""),
        (SHEET_COLUMNS, "sales.orders · 1 · order_id · 주문 ID · NUMBER · BIGINT · N · Y", "", ""),
        (SHEET_COLUMNS, "sales.orders · 2 · amount · 주문 금액 · NUMBER · DECIMAL(12,2) · N · N · … · 단위 원", "", ""),
    ]
    for r, line in enumerate(lines, start=1):
        for c, v in enumerate(line, start=1):
            ws.cell(row=r, column=c, value=v)
    ws["A1"].font = Font(bold=True, size=13)
    for c in "ABCD":
        ws.column_dimensions[c].width = {"A": 14, "B": 46, "C": 8, "D": 70}[c]


def build_workbook(datasets: list[dict] | None = None, columns: list[dict] | None = None) -> bytes:
    """서식(.xlsx) — 행을 주면 내보내기, 없으면 빈 서식. 행은 ``Col.key`` 를 키로 하는 dict."""
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    lists_ws = wb.create_sheet(SHEET_LISTS)
    _sheet(wb, SHEET_DATASETS, DATASET_COLS, datasets or [], lists_ws)
    _sheet(wb, SHEET_COLUMNS, COLUMN_COLS, columns or [], lists_ws)
    _guide(wb.create_sheet(SHEET_GUIDE))
    # 시트 순서: 데이터셋 · 컬럼 · 안내 · 목록(숨김)
    wb.move_sheet(lists_ws, offset=3)
    lists_ws.sheet_state = "hidden"
    wb.active = 0
    wb.properties.keywords = f"argus_template={TEMPLATE_ID}"
    wb.properties.title = "Argus Catalog 데이터셋 일괄 등록"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 읽기
# ---------------------------------------------------------------------------

def _norm_label(v) -> str:
    return "".join(str(v or "").replace("*", "").split())


def _cell_text(v) -> str:
    """셀 값 → 문자열. 정수로 떨어지는 실수는 정수로, 날짜는 ISO 로."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Y" if v else "N"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, datetime):
        return v.date().isoformat() if (v.hour, v.minute, v.second) == (0, 0, 0) else v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    return str(v).strip()


def _check_container(data: bytes) -> None:
    if len(data) > MAX_FILE_BYTES:
        raise BulkFileError(f"파일이 너무 큽니다({len(data) // 1024 // 1024} MB) — 10 MB 이하만 받습니다.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise BulkFileError("Excel(.xlsx) 파일이 아닙니다. 다른 형식(.xls · .csv)은 Excel 에서 .xlsx 로 저장해 올리세요.") from None
    with zf:
        names = zf.namelist()
        if "[Content_Types].xml" not in names or not any(n.startswith("xl/") for n in names):
            raise BulkFileError("Excel(.xlsx) 파일이 아닙니다.")
        if any(n.lower().endswith("vbaproject.bin") for n in names):
            raise BulkFileError("매크로가 든 파일(.xlsm)은 받지 않습니다 — 매크로 없는 .xlsx 로 저장해 올리세요.")
        if sum(i.file_size for i in zf.infolist()) > MAX_UNCOMPRESSED_BYTES:
            raise BulkFileError("압축을 푼 크기가 너무 큽니다 — 행 · 시트를 줄여 올리세요.")


def _read_sheet(ws, formula_ws, cols: tuple[Col, ...], max_rows: int, warnings: list[dict]) -> list[SheetRow]:
    by_label = {_norm_label(c.label): c for c in cols}
    header = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1), [])]
    colmap: dict[int, Col] = {}
    for idx, label in enumerate(header):
        if label is None or str(label).strip() == "":
            continue
        c = by_label.get(_norm_label(label))
        if c is None:
            warnings.append({"sheet": ws.title, "row": 1, "column": str(label),
                             "message": f"모르는 열 '{label}' — 읽지 않습니다."})
            continue
        colmap[idx] = c
    missing = [c.label for c in cols if c.required and c not in colmap.values()]
    if missing:
        raise BulkFileError(f"'{ws.title}' 시트에 필수 머리글이 없습니다: {', '.join(missing)}")

    # 병합 셀 — 첫 칸 값을 나머지 칸에 채운다
    merged: dict[tuple[int, int], object] = {}
    for rng in list(ws.merged_cells.ranges):
        top = ws.cell(row=rng.min_row, column=rng.min_col).value
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                merged[(r, c)] = top

    formula_cells: set[tuple[int, int]] = set()
    if formula_ws is not None:
        for r_idx, row in enumerate(formula_ws.iter_rows(min_row=2), start=2):
            for c_idx, cell in enumerate(row, start=1):
                if getattr(cell, "data_type", None) == "f":
                    formula_cells.add((r_idx, c_idx))

    rows: list[SheetRow] = []
    for r_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        values: dict[str, str] = {}
        formulas: list[str] = []
        for idx, c in colmap.items():
            v = row[idx] if idx < len(row) else None
            if v is None and (r_idx, idx + 1) in merged:
                v = merged[(r_idx, idx + 1)]
            values[c.key] = _cell_text(v)
            if (r_idx, idx + 1) in formula_cells:
                formulas.append(c.label)
        if not any(values.values()):
            continue
        rows.append(SheetRow(ws.title, r_idx, values, formulas))
        if len(rows) > max_rows:
            raise BulkFileError(f"'{ws.title}' 시트의 행이 너무 많습니다 — {max_rows:,}행 이하만 받습니다.")
    return rows


def read_workbook(data: bytes) -> ParsedWorkbook:
    """업로드한 .xlsx 를 읽는다. 형식 · 크기 · 필수 시트 · 머리글이 맞지 않으면 :class:`BulkFileError`."""
    from openpyxl import load_workbook

    _check_container(data)
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
        wb_f = load_workbook(io.BytesIO(data), data_only=False, read_only=True)
    except Exception as e:  # 손상된 파일 등
        raise BulkFileError(f"Excel 파일을 읽지 못했습니다: {e}") from None
    try:
        for name in (SHEET_DATASETS, SHEET_COLUMNS):
            if name not in wb.sheetnames:
                raise BulkFileError(f"'{name}' 시트가 없습니다 — 서식을 내려받아 그 시트에 적어 주세요.")
        warnings: list[dict] = []
        datasets = _read_sheet(wb[SHEET_DATASETS], wb_f[SHEET_DATASETS], DATASET_COLS, MAX_DATASET_ROWS, warnings)
        columns = _read_sheet(wb[SHEET_COLUMNS], wb_f[SHEET_COLUMNS], COLUMN_COLS, MAX_COLUMN_ROWS, warnings)
        return ParsedWorkbook(datasets, columns, warnings)
    finally:
        wb_f.close()
