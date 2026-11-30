# SPDX-License-Identifier: Apache-2.0
"""원천 직접 진단 — Trino 연결이 없는 데이터셋은 원천 DB 를 직접 읽어 Python 으로 평가한다.

카탈로그가 준 단계(step)에는 원천에 낼 읽기 쿼리(``sql``), 그 쿼리가 읽는 컬럼(``columns``), 규칙마다의
명세(``probes``)가 들어 있다. 테이블을 한 번 읽으며(서버 쪽 커서로 조금씩) 모든 명세를 함께 계산한다.

명세의 값은 Trino 경로의 집계 식과 같은 모양이다(카탈로그 ``app/quality/rule_direct.py`` 참고) — 판정은 카탈로그가
두 경로에 같은 기준으로 한다. 그래서 여기의 계산은 Trino SQL 의 뜻을 따른다: 값이 없는(NULL) 행은 도메인·정합성
검사에서 오류로 세지 않고, 조건은 3값 논리(참·거짓·모름)로, 정수끼리 나누면 몫만 남긴다.

원천에는 ``SELECT`` 만 낸다(읽기 하나, 참조관계마다 조인 쿼리 하나, 프로파일은 집계 쿼리) — PostgreSQL · MySQL · MariaDB ·
Oracle 은 읽기 전용 트랜잭션으로, 읽기 전용 트랜잭션이 없는 SQL Server 는 읽기 권한만 있는 계정에 맡긴다. 접속 정보(비밀번호
포함)는 카탈로그가 실행마다 주며 로그에 남기지 않는다.

커스텀 Python 규칙이 있으면 읽은 행을 모아 pandas DataFrame 으로 만들어 플러그인 ``fn(df, params)`` 를 부른다 — 플러그인은
``direct.checks_dir`` 의 ``<module>.py`` 이고, 판정(통과·실제값·설명)은 플러그인이 한다.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import importlib.util
import logging
import re
import ssl as _ssl
import time
from collections.abc import Awaitable, Callable
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_UP, Decimal, DivisionByZero, InvalidOperation
from pathlib import Path

logger = logging.getLogger(__name__)

APPLICATION_NAME = "argus-dq"
META_KEY = "direct"


class DirectError(Exception):
    """원천을 읽지 못했다(접속·권한·테이블·시간 초과).

    ``error_type`` 이 ``USER_ERROR`` 면 쿼리가 잘못된 것(없는 테이블·컬럼, 문법) — 카탈로그가 그 규칙의 실패로 저장한다.
    그 밖(접속·권한·시간 초과)은 진단하지 못한 것으로 본다(직전 결과 유지).
    """

    def __init__(self, message: str, error_type: str | None = None):
        super().__init__(message)
        self.error_type = error_type


class Stopped(Exception):
    """취소 요청이나 실행 회수로 읽기를 멈췄다."""


class ProbeError(Exception):
    """규칙이 데이터에 맞지 않아 평가하지 못했다(비교할 수 없는 타입·잘못된 정규식 등) — 그 규칙의 실패."""


# ---------------------------------------------------------------------------
# 값 다루기 — Trino 의 뜻에 맞춘다
# ---------------------------------------------------------------------------

def _is_number(v) -> bool:
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)


def text_of(v) -> str:
    """``CAST(v AS varchar)`` 에 해당하는 문자열."""
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).decode("utf-8", "replace")
    return str(v)


def number_of(v) -> float | None:
    """``TRY_CAST(v AS double)`` — 숫자로 읽을 수 없으면 None."""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if _is_number(v):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def _pair(a, b):
    """비교·계산할 두 값을 같은 종류로 맞춘다. 맞출 수 없으면 ``ProbeError``(Trino 에서는 쿼리 오류)."""
    if _is_number(a) and _is_number(b):
        if isinstance(a, float) or isinstance(b, float):
            return float(a), float(b)
        return a, b
    if isinstance(a, str) and isinstance(b, str):
        return a, b
    if isinstance(a, dt.date) and isinstance(b, dt.date):
        # 날짜와 시각을 비교하면 Trino 는 날짜를 그날 0시로 본다
        if isinstance(a, dt.datetime) != isinstance(b, dt.datetime):
            a, b = (dt.datetime.combine(x, dt.time()) if not isinstance(x, dt.datetime) else x for x in (a, b))
        # 날짜끼리는 시간대가 없다(date 에는 tzinfo 가 없다)
        if isinstance(a, dt.datetime) and (a.tzinfo is None) != (b.tzinfo is None):  # type: ignore[union-attr]
            raise ProbeError("시간대가 있는 값과 없는 값은 비교할 수 없습니다")
        return a, b
    if isinstance(a, bool) and isinstance(b, bool):
        return a, b
    if isinstance(a, dt.time) and isinstance(b, dt.time):
        return a, b
    raise ProbeError(f"비교할 수 없는 타입입니다: {type(a).__name__} 와 {type(b).__name__}")


_OPS: dict[str, Callable] = {
    "=": lambda a, b: a == b, "<>": lambda a, b: a != b,
    "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
}


def compare(a, op: str, b) -> bool | None:
    """SQL 비교 — 한쪽이라도 NULL 이면 None(모름)."""
    if a is None or b is None:
        return None
    a, b = _pair(a, b)
    try:
        return bool(_OPS[op](a, b))
    except TypeError as e:
        raise ProbeError(f"비교할 수 없는 값입니다: {e}") from e


def literal_for(value, lit: dict):
    """조건의 상수를 컬럼 값과 비교할 수 있게 바꾼다. 타입이 맞지 않으면 ``ProbeError``.

    Trino 와 같게 문자열 상수는 문자열 컬럼하고만, 숫자 상수는 숫자 컬럼하고만, 날짜 · 시각 상수는 날짜 · 시각 컬럼하고만
    비교한다 — Trino 는 날짜·시각 컬럼과 문자열 상수의 비교(``paid_at >= '2024-01-01'``)도 "Cannot apply operator" 로
    거부한다(날짜 조건은 ``paid_at >= DATE '2024-01-01'``). 같은 규칙이 경로에 따라 다르게 판정되지 않게 여기서도 규칙 오류로 본다.
    """
    if "str" in lit:
        text = lit["str"]
        if isinstance(value, str) or value is None:
            return text
        raise ProbeError(f"{type(value).__name__} 컬럼을 문자열 '{text}' 과 비교할 수 없습니다")
    if "date" in lit or "timestamp" in lit:
        # 날짜 · 시각 상수(DATE '…' · TIMESTAMP '…') — 날짜 · 시각 컬럼하고만 비교한다(Trino 와 같다)
        word = "date" if "date" in lit else "timestamp"
        if value is not None and not isinstance(value, dt.date):
            raise ProbeError(f"{type(value).__name__} 컬럼을 {word.upper()} '{lit[word]}' 과 비교할 수 없습니다")
        zoned = isinstance(value, dt.datetime) and value.tzinfo is not None
        if word == "date":
            day = dt.date.fromisoformat(lit["date"])
            return dt.datetime.combine(day, dt.time(), tzinfo=dt.timezone.utc) if zoned else day
        stamp = dt.datetime.fromisoformat(lit["timestamp"])
        if zoned:
            # 시간대가 있는 컬럼(timestamptz 등)은 상수를 UTC 시각으로 본다 — Trino 경로의 세션 시간대(UTC)와 같다
            stamp = stamp.replace(tzinfo=dt.timezone.utc)
        return stamp
    number = lit["num"]
    if value is not None and not _is_number(value):
        raise ProbeError(f"{type(value).__name__} 컬럼을 숫자 {number} 와 비교할 수 없습니다")
    if isinstance(value, float):
        return float(number)
    return Decimal(number) if "." in number else int(number)


# ---------------------------------------------------------------------------
# 조건 · 계산식
# ---------------------------------------------------------------------------

def _and(values: list[bool | None]) -> bool | None:
    if any(v is False for v in values):
        return False
    return None if any(v is None for v in values) else True


def _or(values: list[bool | None]) -> bool | None:
    if any(v is True for v in values):
        return True
    return None if any(v is None for v in values) else False


def _clause(node: dict, row: dict) -> bool | None:
    if "or" in node:  # 괄호로 묶은 조건
        return condition(node, row)
    value = row[node["col"]]
    op = node["op"]
    if op == "IS NULL":
        return value is None
    if op == "IS NOT NULL":
        return value is not None
    if op in ("IN", "NOT IN"):
        if value is None:
            return None
        found = any(compare(value, "=", literal_for(value, lit)) for lit in node["values"])
        return found if op == "IN" else not found
    right = node["right"]
    other = row[right["col"]] if "col" in right else literal_for(value, right)
    return compare(value, op, other)


def condition(tree: dict, row: dict) -> bool | None:
    """조건 트리(``{"or": [{"and": [...]}, …]}``)를 3값 논리로 평가한다."""
    return _or([_and([_clause(c, row) for c in group["and"]]) for group in tree["or"]])


def _arith(op: str, a, b):
    if a is None or b is None:
        return None
    if not (_is_number(a) and _is_number(b)):
        raise ProbeError("계산식에는 숫자 컬럼만 쓸 수 있습니다")
    a, b = _pair(a, b)
    try:
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if b == 0:
            return None  # try(): 0 으로 나누면 NULL
        if isinstance(a, int) and isinstance(b, int):
            q = abs(a) // abs(b)  # 정수 나눗셈은 0 쪽으로 버린다(Trino)
            return q if (a >= 0) == (b >= 0) else -q
        return a / b
    except (ArithmeticError, InvalidOperation, DivisionByZero):
        return None


_ROUNDING = {"round": ROUND_HALF_UP, "trunc": ROUND_DOWN, "floor": ROUND_FLOOR, "ceil": ROUND_CEILING}


def _function(name: str, args: list):
    """계산식의 함수 — Trino 의 ``round`` · ``truncate`` · ``floor`` · ``ceiling`` · ``abs`` 와 같은 뜻.

    정수는 정수로, decimal 은 Decimal 로, 실수는 실수로 돌려준다. ``round`` 는 0.5 를 0 에서 먼 쪽으로, ``trunc`` 는 0 쪽으로.
    둘째 인자는 자릿수(음수면 정수 자리 — ``round(15, -1)`` = 20)."""
    value = args[0]
    if value is None:
        return None
    if not _is_number(value):
        raise ProbeError("계산식에는 숫자 컬럼만 쓸 수 있습니다")
    if name == "abs":
        return abs(value)
    mode = _ROUNDING.get(name)
    if mode is None:
        raise ProbeError(f"이 워커가 모르는 계산식 함수입니다: {name} — 워커를 업데이트하세요")
    digits = int(args[1]) if len(args) > 1 and args[1] is not None else 0
    if name in ("floor", "ceil"):
        digits = 0
    if isinstance(value, int) and digits >= 0:
        return value
    quantum = Decimal(1).scaleb(-digits)
    try:
        if isinstance(value, float):
            return float(Decimal(repr(value)).quantize(quantum, rounding=mode))
        out = Decimal(value).quantize(quantum, rounding=mode)
    except (ArithmeticError, InvalidOperation):
        return None
    return int(out) if isinstance(value, int) else out


def formula(tree: dict, row: dict):
    """계산 트리를 평가한다 — NULL 이 섞이거나 계산 오류면 None(Trino 의 ``try``)."""
    if "fn" in tree:
        return _function(tree["fn"], [formula(a, row) for a in tree["args"]])
    if "col" in tree:
        return row[tree["col"]]
    if "num" in tree:
        return Decimal(tree["num"]) if "." in tree["num"] else int(tree["num"])
    if "neg" in tree:
        v = formula(tree["neg"], row)
        if v is None:
            return None
        if not _is_number(v):
            raise ProbeError("계산식에는 숫자 컬럼만 쓸 수 있습니다")
        return -v
    return _arith(tree["op"], formula(tree["l"], row), formula(tree["r"], row))


# ---------------------------------------------------------------------------
# 명세별 계산
# ---------------------------------------------------------------------------

def _regex(pattern: str) -> re.Pattern:
    try:
        return re.compile(pattern)
    except re.error as e:
        raise ProbeError(f"정규식을 읽을 수 없습니다: {e}") from e


class Probe:
    """규칙 하나의 계산 — 행마다 ``add``, 끝에 ``values`` (Trino 집계 식과 같은 순서·개수)."""

    def __init__(self, spec: dict):
        self.spec = spec
        self.key = spec["key"]
        self.kind = spec["kind"]
        self.column = spec.get("column")
        self.counts = [0, 0]
        self.extreme = None
        self.distinct: set = set()
        self.duplicates = 0
        # 위반 샘플 — 오류로 센 행을 이만큼 모아 둔다(카탈로그가 ``samples`` 로 요청)
        self.keep = max(0, int(spec.get("samples") or 0))
        self.samples: list[dict] = []
        if self.kind == "text":
            self.accepted = set(spec["accepted"]) if spec.get("accepted") is not None else None
            self.match = _regex(spec["match"]) if spec.get("match") is not None else None
            self.forbid = [_regex(p) for p in spec.get("forbid") or []]
            self.valid = bool(spec.get("valid"))
            date = spec.get("date")
            self.date_shape = re.compile(re.sub(r"\$$", r"\\Z", date["shape"]), re.ASCII) if date else None
            self.date_format = date.get("format") if date else None
            self.date_suffix = (date.get("suffix") or "") if date else ""
        elif self.kind == "bound":
            self.is_min = spec["agg"] == "min"
            self.bound = float(spec["bound"])
        elif self.kind == "daterange":
            date = spec.get("date")
            self.date_shape = re.compile(re.sub(r"\$$", r"\\Z", date["shape"]), re.ASCII) if date else None
            self.date_format = date.get("format") if date else None
            self.date_suffix = (date.get("suffix") or "") if date else ""
            self.lower = dt.date.fromisoformat(spec["lower"]) if spec.get("lower") else None
            self.upper = dt.date.fromisoformat(spec["upper"]) if spec.get("upper") else None
        elif self.kind in ("logical", "formula"):
            pass
        elif self.kind not in ("rows", "nulls", "distinct", "compare"):
            raise ProbeError(f"이 워커가 모르는 명세입니다: {self.kind} — 워커를 업데이트하세요")

    def _errors(self) -> int:
        if self.kind == "nulls":
            return self.counts[0]
        if self.kind == "distinct":
            return self.duplicates
        return self.counts[1]

    def add(self, row: dict) -> None:
        if self.keep and len(self.samples) < self.keep:
            before = self._errors()
            self._add(row)
            if self._errors() > before:
                self.samples.append(row)
            return
        self._add(row)

    def _add(self, row: dict) -> None:
        kind = self.kind
        if kind == "rows":
            return
        if kind == "logical":
            if condition(self.spec["when"], row) is True:
                self.counts[0] += 1
                if condition(self.spec["then"], row) is False:
                    self.counts[1] += 1
            return
        value = row[self.column]
        if kind == "nulls":
            self.counts[0] += value is None
        elif kind == "distinct":
            if value is not None:
                try:
                    hash(value)
                except TypeError:  # 목록·JSON 처럼 해시할 수 없는 값
                    value = repr(value)
                if value in self.distinct:
                    self.duplicates += 1  # 앞에 나온 값과 같은 행 — 위반 샘플용(값은 고유값 수로 판정한다)
                else:
                    self.distinct.add(value)
        elif kind == "bound":
            if value is None:
                return
            self.counts[0] += 1
            number = number_of(value)
            if number is None:
                return
            if self.extreme is None or (number < self.extreme if self.is_min else number > self.extreme):
                self.extreme = number
            if number < self.bound if self.is_min else number > self.bound:
                self.counts[1] += 1
        elif kind == "compare":
            other = row[self.spec["other"]]
            if value is None or other is None:
                return
            self.counts[0] += 1
            if compare(value, self.spec["op"], other) is False:
                self.counts[1] += 1
        elif kind == "daterange":
            day = self._day(value)
            if day is None:
                return
            self.counts[0] += 1
            if (self.lower is not None and day < self.lower) or (self.upper is not None and day > self.upper):
                self.counts[1] += 1
        elif kind == "formula":
            if value is not None and not _is_number(value):
                raise ProbeError(f"계산식을 비교할 컬럼 '{self.column}' 이 숫자가 아닙니다")
            result = formula(self.spec["formula"], row)
            if value is None or result is None:
                return
            self.counts[0] += 1
            tolerance = float(self.spec.get("tolerance") or 0)
            if tolerance:
                differs = abs(float(value) - float(result)) > tolerance
            else:
                differs = compare(value, "<>", result) is True
            self.counts[1] += differs
        else:  # text
            if value is None:
                return
            self.counts[0] += 1
            if not self.valid and self._bad_text(text_of(value)):
                self.counts[1] += 1

    def _day(self, value) -> dt.date | None:
        """날짜 범위의 값 → 날짜. 날짜 · 시각 값은 그날, 문자열은 형식대로 읽는다(형식에 맞지 않거나 달력에 없으면 None —
        날짜 형식 규칙의 몫이라 세지 않는다)."""
        if value is None:
            return None
        if isinstance(value, dt.datetime):
            return value.date()
        if isinstance(value, dt.date):
            return value
        if self.date_shape is None or self.date_format is None:
            return None
        text = text_of(value)
        if not self.date_shape.match(text):
            return None
        try:
            return dt.datetime.strptime(text + self.date_suffix, self.date_format).date()
        except ValueError:
            return None

    def _bad_text(self, text: str) -> bool:
        if self.accepted is not None:
            return text not in self.accepted
        if self.match is not None:
            return self.match.search(text) is None
        if self.forbid:
            return any(p.search(text) for p in self.forbid)
        if self.date_shape is not None:
            if not self.date_shape.match(text):
                return True
            if self.date_format:
                try:
                    dt.datetime.strptime(text + self.date_suffix, self.date_format)
                except ValueError:
                    return True
        return False

    def values(self) -> list:
        kind = self.kind
        if kind == "rows":
            return []
        if kind == "nulls":
            return [self.counts[0]]
        if kind == "distinct":
            return [len(self.distinct)]
        if kind == "bound":
            return [self.extreme, self.counts[0], self.counts[1]]
        return list(self.counts)


def evaluate(step: dict, rows) -> tuple[list[dict], int]:
    """행들(동기 반복자, 테스트용)로 단계를 계산한다. 반환: (결과 목록, 읽은 행 수)."""
    evaluator = Evaluator(step)
    for row in rows:
        evaluator.add(row)
    return evaluator.results(), evaluator.rows


class Evaluator:
    """한 단계의 모든 명세를 한 번의 읽기로 계산한다. 한 명세가 실패해도 나머지는 계속한다.

    ``keep_rows`` 면 읽은 행을 모아 둔다 — 커스텀 Python 플러그인에 줄 DataFrame 용(행 수 상한까지).
    """

    def __init__(self, step: dict, keep_rows: bool = False):
        self.columns: list[str] = list(step.get("columns") or [])
        self.char = {self.columns.index(c) for c in step.get("char_columns") or [] if c in self.columns}
        self.kept: list[list] | None = [] if keep_rows else None
        self.rows = 0
        self.probes: list[Probe] = []
        self.errors: dict[str, str] = {}
        for spec in step.get("probes") or []:
            try:
                self.probes.append(Probe(spec))
            except ProbeError as e:
                self.errors[spec["key"]] = str(e)

    def add(self, raw) -> None:
        values = list(raw)
        for i in self.char:
            if isinstance(values[i], str):
                values[i] = values[i].rstrip()  # CHAR(n) 뒤의 채움 공백 — Trino 경로의 rtrim 과 같다
        row = dict(zip(self.columns, values))
        self.rows += 1
        if self.kept is not None:
            self.kept.append(values)
        for probe in self.probes:
            if probe.key in self.errors:
                continue
            try:
                probe.add(row)
            except (ProbeError, TypeError, ValueError, ArithmeticError) as e:
                self.errors[probe.key] = str(e) if isinstance(e, ProbeError) else f"{type(e).__name__}: {e}"

    def run_python(self, checks: list[dict], checks_dir: str) -> list[dict]:
        """모아 둔 행으로 커스텀 Python 플러그인을 부른다. 결과: ``{key, outcome}`` 또는 규칙 오류(``USER_ERROR``)."""
        try:
            import pandas as pd
        except ImportError:
            return [{"key": c["key"], "error": "커스텀 Python 에 필요한 pandas 가 워커에 설치되어 있지 않습니다 — "
                     "pip install 'argus-catalog-quality-worker[direct]'", "error_type": None} for c in checks]
        frame = pd.DataFrame(self.kept or [], columns=self.columns)
        out = []
        for check in checks:
            try:
                passed, actual, detail = call_plugin(checks_dir, check, frame)
            except ProbeError as e:
                out.append({"key": check["key"], "error": str(e), "error_type": "USER_ERROR"})
                continue
            out.append({"key": check["key"], "outcome": {"passed": passed, "actual": actual, "detail": detail}})
        return out

    def results(self) -> list[dict]:
        out = []
        for spec_key, message in self.errors.items():
            out.append({"key": spec_key, "error": message, "error_type": "USER_ERROR"})
        for probe in self.probes:
            if probe.key not in self.errors:
                result = {"key": probe.key, "row": [self.rows, *probe.values()]}
                if probe.samples:
                    result["sample_columns"] = list(self.columns)
                    result["samples"] = [[_sample_text(r.get(c)) for c in self.columns] for r in probe.samples]
                out.append(result)
        return out


def _sample_text(v) -> str | None:
    return None if v is None else text_of(v)[:200]


def call_plugin(checks_dir: str, check: dict, frame) -> tuple[bool, str, str]:
    """플러그인 ``<checks_dir>/<module>.py`` 의 ``fn(df, params)`` 를 부른다. 틀리면 ``ProbeError``(그 규칙의 실패).

    모듈·함수 이름은 카탈로그가 식별자만 받아 보낸다 — 디렉터리 밖의 파일을 불러오지 않는다. 플러그인은 워커 관리자가
    설치하는 신뢰 코드라는 전제다(규약은 custom_checks/ 의 예시 모듈 참고).
    """
    module, fn_name = str(check.get("module") or ""), str(check.get("fn") or "")
    if not (module.isidentifier() and fn_name.isidentifier()):
        raise ProbeError(f"플러그인 이름이 올바르지 않습니다: {module}.{fn_name}")
    path = Path(checks_dir) / f"{module}.py"
    if not path.is_file():
        raise ProbeError(f"플러그인 모듈이 없습니다: {path} (품질 워커의 direct.checks_dir)")
    try:
        spec = importlib.util.spec_from_file_location(f"argus_custom_checks.{module}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
    except Exception as e:  # noqa: BLE001 — 모듈 오류는 그 규칙의 실패
        raise ProbeError(f"플러그인 모듈을 불러오지 못했습니다: {type(e).__name__}: {e}") from e
    fn = getattr(mod, fn_name, None)
    if not callable(fn):
        raise ProbeError(f"플러그인 함수가 없습니다: {module}.{fn_name}")
    try:
        result = fn(frame, dict(check.get("params") or {}))
    except Exception as e:  # noqa: BLE001 — 플러그인 오류는 그 규칙의 실패
        raise ProbeError(f"플러그인 실행 오류: {type(e).__name__}: {e}") from e
    if not (isinstance(result, tuple) and len(result) == 3):
        raise ProbeError("플러그인 함수는 (passed, actual, detail) 세 값을 돌려줘야 합니다")
    passed, actual, detail = result
    return bool(passed), str(actual), str(detail)


# ---------------------------------------------------------------------------
# 원천 읽기
# ---------------------------------------------------------------------------

# 쿼리가 잘못된 것(없는 테이블·컬럼, 문법, 타입 · 데이터 오류)으로 보는 드라이버 오류 번호
_MYSQL_USER_ERRORS = frozenset({1054, 1064, 1146, 1052, 1305, 1366, 1292})
# ORA-00942 테이블 없음 · 00904 식별자 · 00932 타입 · 01722 숫자 · 00936/00933 문법 · 01843/01861 날짜 · 00918 모호한 컬럼
_ORACLE_USER_ERRORS = frozenset({942, 904, 932, 1722, 936, 933, 1843, 1861, 918})
# SQL Server 208 개체 없음 · 207 컬럼 · 102 문법 · 245/8114 변환 · 4145 식 · 8117 집계 타입 · 306 비교 불가 타입 · 209 모호한 컬럼
_MSSQL_USER_ERRORS = frozenset({208, 207, 102, 245, 8114, 4145, 8117, 306, 209})


def _driver_error(e: Exception) -> DirectError:
    """드라이버 예외 → ``DirectError``. 쿼리가 잘못된 것(없는 테이블·컬럼, 문법, 데이터 오류)만 ``USER_ERROR``."""
    package = type(e).__module__.split(".")[0]
    first = e.args[0] if e.args else None
    if package == "oracledb":
        user = getattr(first, "code", None) in _ORACLE_USER_ERRORS  # args[0] 은 오류 객체(``code`` = ORA 번호)
    elif package in ("pymssql", "_mssql"):
        user = first in _MSSQL_USER_ERRORS  # args = (오류 번호, 메시지)
    else:
        sqlstate = str(getattr(e, "sqlstate", "") or "")
        errno = first if isinstance(first, int) else None
        user = sqlstate[:2] in ("42", "22", "21") or errno in _MYSQL_USER_ERRORS
    return DirectError(f"원천 쿼리가 실패했습니다: {type(e).__name__}: {str(e)[:500]}", "USER_ERROR" if user else None)


def _is_driver_error(e: Exception) -> bool:
    return type(e).__module__.split(".")[0] in ("asyncpg", "aiomysql", "pymysql", "oracledb", "pymssql", "_mssql")


# 원천 직접 진단을 지원하는 유형
SOURCE_TYPES = ("postgresql", "mysql", "mariadb", "oracle", "mssql")


def _source_kind(source: dict) -> str:
    kind = (source.get("type") or "").lower()
    if kind not in SOURCE_TYPES:
        raise DirectError(f"원천 직접 진단을 지원하지 않는 데이터 소스 유형입니다: {kind or '(없음)'}")
    return kind


def limited(kind: str, sql: str, limit: int) -> str:
    """``sql``(``SELECT …``)의 앞 ``limit`` 행만 읽는 쿼리 — 유형마다 문법이 다르다."""
    n = int(limit)
    if kind == "oracle":
        return f"{sql} FETCH FIRST {n} ROWS ONLY"  # Oracle 12c 부터
    if kind == "mssql":
        if sql[:7].upper() == "SELECT ":
            return f"SELECT TOP ({n}) {sql[7:]}"
        return f"SELECT TOP ({n}) * FROM ({sql}) AS argus_q"
    return f"{sql} LIMIT {n}"


def json_value(v):
    """드라이버 값 → 카탈로그에 JSON 으로 보낼 값. 소수 자리가 없는 Decimal(MySQL 의 COUNT · SUM)은 정수, 소수 자리가
    있는 Decimal 은 자리를 지키는 문자열(``0.00`` — Trino 가 돌려주는 decimal 과 같은 모양), 날짜 · 시각은 문자열."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, Decimal):
        if v.is_finite() and v.as_tuple().exponent >= 0:
            return int(v)
        return str(v)
    return text_of(v)


# 원본 쿼리 하나를 도는 동안 취소 요청을 확인하는 간격(초)
STOP_POLL_SECONDS = 1.0

ShouldStop = Callable[[], Awaitable[bool]]


async def fetch_rows(source: dict, sql: str, *, limit: int, connect_timeout: float, query_timeout: float,
                     should_stop: ShouldStop | None = None) -> list[list]:
    """원천에 쿼리 하나를 내 앞 ``limit`` 행을 돌려준다(값은 ``json_value``). 실패는 ``DirectError``."""
    return (await fetch_table(source, sql, limit=limit, connect_timeout=connect_timeout,
                              query_timeout=query_timeout, should_stop=should_stop))[1]


async def fetch_table(source: dict, sql: str, *, limit: int, connect_timeout: float,
                      query_timeout: float, should_stop: ShouldStop | None = None) -> tuple[list[str], list[list]]:
    """원천에 쿼리 하나를 내 (컬럼 이름, 앞 ``limit`` 행)을 돌려준다(값은 ``json_value``). 실패는 ``DirectError``.

    ``should_stop`` 을 주면 쿼리가 도는 동안 ``STOP_POLL_SECONDS`` 마다 묻고, True 면 원본에서 쿼리를 멈추고 ``Stopped`` —
    집계 · 조인 쿼리는 결과 한 행이 나올 때까지 오래 걸릴 수 있다(TODO-097). PostgreSQL 은 드라이버가 취소 요청을 보내고,
    MySQL · MariaDB 는 다른 연결로 ``KILL QUERY <연결 ID>`` 를, Oracle · SQL Server 는 드라이버의 취소(break)를 보낸다.
    """
    kind = _source_kind(source)
    columns: list[str] = []
    mysql_thread: list[int] = []
    cancel: list[Callable[[], None]] = []  # Oracle · SQL Server — 도는 쿼리를 끊는 드라이버 호출

    async def run() -> list:
        nonlocal columns
        if kind == "oracle":
            conn = await _connect_oracle(source, connect_timeout, query_timeout)
            cancel.append(conn.cancel)
            try:
                with conn.cursor() as cur:
                    await cur.execute("SET TRANSACTION READ ONLY")
                    await cur.execute(sql)
                    rows = await cur.fetchmany(limit)
                    columns = [d[0] for d in cur.description or ()]
            finally:
                await _close_oracle(conn)
            return list(rows)
        if kind == "mssql":
            conn = await _connect_mssql(source, connect_timeout, query_timeout)

            def read() -> list:
                nonlocal columns
                cur = conn.cursor()
                cur.execute(sql)
                columns = [d[0] for d in cur.description or ()]
                return cur.fetchmany(limit)
            try:
                return list(await _mssql_call(conn, read))
            finally:
                await asyncio.to_thread(_close_quietly, conn)
        if kind == "postgresql":
            conn = await _connect_postgresql(source, connect_timeout, query_timeout)
            try:
                async with conn.transaction(readonly=True):
                    rows = await conn.fetch(sql)
                    if rows:
                        columns = list(rows[0].keys())
            finally:
                conn.terminate()
            return list(rows)
        conn = await _connect_mysql(source, connect_timeout)
        try:
            mysql_thread.append(conn.thread_id())
            async with conn.cursor() as cur:
                await cur.execute("START TRANSACTION READ ONLY")
                await cur.execute(sql)
                rows = await cur.fetchmany(limit)
                columns = [d[0] for d in cur.description or ()]
        finally:
            conn.close()
        return list(rows)

    async def kill() -> None:
        await _kill_mysql(source, mysql_thread, connect_timeout)
        _cancel_quietly(cancel)

    try:
        rows = await _until_stopped(run(), should_stop, kill)
    except (DirectError, Stopped):
        raise
    except (OSError, TimeoutError) as e:
        raise DirectError(f"원천에 접속하지 못했습니다: {type(e).__name__}: {str(e)[:300]}") from e
    except Exception as e:  # noqa: BLE001
        if _is_driver_error(e):
            raise _driver_error(e) from e
        raise
    return columns, [[json_value(v) for v in row] for row in rows[:limit]]


async def _until_stopped(work: Awaitable, should_stop: ShouldStop | None, kill: Callable[[], Awaitable[None]]):
    """``work`` 를 기다리며 ``should_stop`` 을 묻는다. 멈추라면 ``kill`` 로 원본 쿼리를 끊고 작업을 취소해 ``Stopped``."""
    task = asyncio.ensure_future(work)
    if should_stop is None:
        return await task
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=STOP_POLL_SECONDS)
            if done:
                return task.result()
            if await should_stop():
                logger.info("원본 쿼리 취소 — 취소 요청")
                await kill()
                task.cancel()  # asyncpg 는 취소되면 서버에 취소 요청을 보낸다
                try:
                    await task
                except BaseException:  # noqa: BLE001 — 취소 · 끊긴 연결의 오류는 버린다
                    pass
                raise Stopped()
    finally:
        if not task.done():
            task.cancel()


async def _kill_mysql(source: dict, thread: list[int], connect_timeout: float) -> None:
    """MySQL · MariaDB 의 실행 중인 쿼리를 다른 연결로 멈춘다(``KILL QUERY``). 실패해도 연결을 닫으면 결국 멈춘다."""
    if not thread or (source.get("type") or "").lower() not in ("mysql", "mariadb"):
        return
    try:
        conn = await _connect_mysql(source, connect_timeout)
        try:
            async with conn.cursor() as cur:
                await cur.execute(f"KILL QUERY {int(thread[0])}")
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        logger.warning("원본 쿼리를 멈추지 못했습니다(KILL QUERY): %s", type(e).__name__)


def _cancel_quietly(cancel: list[Callable[[], None]]) -> None:
    """Oracle · SQL Server 의 도는 쿼리를 드라이버로 끊는다(다른 스레드에서 불러도 된다). 실패해도 연결을 닫으면 멈춘다."""
    for fn in cancel:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            logger.warning("원본 쿼리를 멈추지 못했습니다(cancel): %s", type(e).__name__)


def _close_quietly(conn) -> None:
    try:
        conn.close()
    except Exception:  # noqa: BLE001 — 끊긴 연결을 닫는 오류는 버린다
        pass


async def fetch_row(source: dict, sql: str, *, connect_timeout: float, query_timeout: float,
                    should_stop: ShouldStop | None = None) -> list:
    """원천에 쿼리 하나를 내 첫 행을 돌려준다(원천 집계 · 참조관계 · 프로파일). 실패는 ``DirectError``, 취소는 ``Stopped``."""
    rows = await fetch_rows(source, sql, limit=1, connect_timeout=connect_timeout, query_timeout=query_timeout,
                            should_stop=should_stop)
    if not rows:
        raise DirectError("원천 쿼리가 결과 행을 돌려주지 않았습니다")
    return rows[0]

# 드라이버 → 그 드라이버를 넣는 extra(pyproject 의 optional-dependencies) — DEF-DQ-004
_DRIVER_EXTRAS = {"asyncpg": "direct", "aiomysql": "direct", "oracledb": "oracle", "pymssql": "mssql"}


def _driver(name: str):
    try:
        return __import__(name)
    except ImportError as e:
        extra = _DRIVER_EXTRAS.get(name, "direct")
        raise DirectError(
            f"원천 직접 진단에 필요한 드라이버 {name} 가 품질 워커에 설치되어 있지 않습니다 — "
            f"워커에서 pip install 'argus-catalog-quality-worker[{extra}]' 로 설치하세요") from e


def _no_verify_ssl() -> _ssl.SSLContext:
    """암호화만 강제하고 서버 인증서는 검증하지 않는다 — 카탈로그의 원천 접속과 같은 수준."""
    ctx = _ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = _ssl.CERT_NONE
    return ctx


OnBatch = Callable[[int], Awaitable[bool]]


async def scan(source: dict, sql: str, evaluator: Evaluator, *, max_rows: int, fetch_size: int,
               connect_timeout: float, query_timeout: float, on_batch: OnBatch) -> tuple[int, bool]:
    """원천에 ``sql`` 을 내고 행을 ``evaluator`` 에 넣는다. 반환: (읽은 행 수, 상한에 걸렸는가).

    ``on_batch(읽은 행 수)`` 가 True 를 돌려주면 읽기를 멈추고 ``Stopped``. 접속·쿼리 실패는 ``DirectError``.
    """
    kind = _source_kind(source)
    query = limited(kind, sql, int(max_rows) + 1)  # 상한 + 1 행 — 넘쳤는지 알 수 있게
    deadline = time.monotonic() + query_timeout
    read = {"postgresql": _scan_postgresql, "mysql": _scan_mysql, "mariadb": _scan_mysql,
            "oracle": _scan_oracle, "mssql": _scan_mssql}[kind]
    truncated = False

    async def feed(batch) -> bool:
        """행 묶음을 넣는다. 더 읽어야 하면 True."""
        nonlocal truncated
        for raw in batch:
            if evaluator.rows >= max_rows:
                truncated = True
                return False
            evaluator.add(raw)
        if time.monotonic() > deadline:
            raise DirectError(f"원천 읽기가 제한 시간({query_timeout:g}초)을 넘었습니다 — {evaluator.rows:,}행 읽음")
        if await on_batch(evaluator.rows):
            raise Stopped()
        return True

    try:
        await read(source, query, feed, fetch_size=fetch_size, connect_timeout=connect_timeout,
                   query_timeout=query_timeout)
    except (Stopped, DirectError):
        raise
    except (OSError, TimeoutError) as e:
        raise DirectError(f"원천에 접속하지 못했습니다: {type(e).__name__}: {str(e)[:300]}") from e
    except Exception as e:  # noqa: BLE001 — 드라이버마다 예외가 달라 여기서 한 가지로 바꾼다
        if _is_driver_error(e):
            raise _driver_error(e) from e
        raise
    return evaluator.rows, truncated


async def _connect_postgresql(source: dict, connect_timeout: float, query_timeout: float):
    asyncpg = _driver("asyncpg")
    return await asyncpg.connect(
        host=source["host"], port=int(source["port"]), user=source.get("user") or None,
        password=source.get("password") or None, database=source.get("database") or "postgres",
        ssl="require" if source.get("ssl") else None, timeout=connect_timeout, command_timeout=query_timeout,
        server_settings={"application_name": APPLICATION_NAME},
    )


async def _connect_mysql(source: dict, connect_timeout: float):
    aiomysql = _driver("aiomysql")
    return await aiomysql.connect(
        host=source["host"], port=int(source["port"]), user=source.get("user") or "",
        password=source.get("password") or "", db=source.get("database") or None, charset="utf8mb4",
        connect_timeout=int(connect_timeout), autocommit=True,
        ssl=_no_verify_ssl() if source.get("ssl") else None,
    )


async def _scan_postgresql(source: dict, sql: str, feed, *, fetch_size: int, connect_timeout: float,
                           query_timeout: float) -> None:
    conn = await _connect_postgresql(source, connect_timeout, query_timeout)
    try:
        async with conn.transaction(readonly=True):
            cursor = await conn.cursor(sql)
            while True:
                batch = await cursor.fetch(fetch_size)
                if not batch or not await feed(batch):
                    break
    finally:
        # 상한에 걸려 멈췄으면 남은 행을 읽지 않고 끊는다
        conn.terminate()


async def _scan_mysql(source: dict, sql: str, feed, *, fetch_size: int, connect_timeout: float,
                      query_timeout: float) -> None:
    aiomysql = _driver("aiomysql")
    conn = await _connect_mysql(source, connect_timeout)
    try:
        async with conn.cursor() as cur:
            await cur.execute("START TRANSACTION READ ONLY")
        cur = await conn.cursor(aiomysql.SSCursor)  # 서버 쪽 커서 — 결과를 조금씩 받는다
        await cur.execute(sql)
        while True:
            batch = await cur.fetchmany(fetch_size)
            if not batch or not await feed(batch):
                break
    finally:
        # SSCursor 는 닫을 때 남은 행을 모두 받아 버리므로 연결을 바로 끊는다
        conn.close()


async def _connect_oracle(source: dict, connect_timeout: float, query_timeout: float):
    """Oracle 에 thin 모드(Oracle Client 없이)로 접속한다. Service Name 이 있으면 그것, 없으면 SID."""
    oracledb = _driver("oracledb")
    # LOB 은 문자열 · 바이트로, NUMBER 는 Decimal 로 받는다(소수 자리를 잃지 않게 — 다른 원천의 numeric 과 같다)
    oracledb.defaults.fetch_lobs = False
    oracledb.defaults.fetch_decimals = True
    conn = await oracledb.connect_async(**oracle_connect_args(source, connect_timeout))
    conn.call_timeout = int(query_timeout * 1000)  # 서버 왕복 하나의 제한(밀리초)
    return conn


def oracle_connect_args(source: dict, connect_timeout: float) -> dict:
    """python-oracledb(thin) 접속 인자. Service Name 이 있으면 그것, 없으면 SID.

    SSL 을 켠 데이터 소스는 TCPS 로 접속한다(포트는 데이터 소스의 포트 — 보통 2484). 다른 원천의 SSL 과 같은 수준으로
    암호화만 강제하고 서버 인증서 · DN 은 검증하지 않는다(지갑 없이 — 인증서 검증용 CA 설정 항목이 없다). TLS 를 못 하는
    리스너면 접속이 실패한다(평문으로 내려가지 않는다)."""
    target = {"service_name": source["service_name"]} if source.get("service_name") else {"sid": source.get("sid") or ""}
    args = {
        "user": source.get("user") or None, "password": source.get("password") or None,
        "host": source["host"], "port": int(source["port"]), "tcp_connect_timeout": float(connect_timeout),
        "program": APPLICATION_NAME, **target,
    }
    if source.get("ssl"):
        args.update(protocol="tcps", ssl_server_dn_match=False, ssl_context=_no_verify_ssl())
    return args


async def _close_oracle(conn) -> None:
    try:
        await conn.close()
    except Exception:  # noqa: BLE001 — 끊긴 연결을 닫는 오류는 버린다
        pass


async def _connect_mssql(source: dict, connect_timeout: float, query_timeout: float):
    """SQL Server 에 pymssql(FreeTDS)로 접속한다 — 동기 드라이버라 스레드에서 부른다."""
    pymssql = _driver("pymssql")
    return await asyncio.to_thread(pymssql.connect, **mssql_connect_args(source, connect_timeout, query_timeout))


def mssql_connect_args(source: dict, connect_timeout: float, query_timeout: float) -> dict:
    """pymssql(FreeTDS) 접속 인자.

    SSL 을 켠 데이터 소스는 ``encryption="require"`` — 로그인부터 끝까지 암호화하고, 서버가 TLS 를 못 하면 접속이 실패한다
    (평문으로 내려가지 않는다). 다른 원천의 SSL 과 같은 수준으로 서버 인증서는 검증하지 않는다(FreeTDS 는 ``ca file`` 이
    없으면 검증하지 않는다). 끄면 드라이버 기본값(서버가 요구할 때만 암호화)."""
    args = {
        "server": source["host"], "port": str(int(source["port"])), "user": source.get("user") or None,
        "password": source.get("password") or None, "database": source.get("database") or "master",
        "timeout": max(1, int(query_timeout)), "login_timeout": max(1, int(connect_timeout)),
        "appname": APPLICATION_NAME, "tds_version": "7.4", "autocommit": True,
    }
    if source.get("ssl"):
        args["encryption"] = "require"
    return args


async def _mssql_call(conn, fn: Callable[[], object]):
    """``fn`` 을 스레드에서 부른다. 기다리다 취소되면 쿼리를 끊고(``cancel``) 스레드가 끝나기를 기다린 뒤 취소를 잇는다 —
    같은 연결을 두 스레드가 함께 쓰지 않게(연결은 그 뒤에 닫는다)."""
    future = asyncio.ensure_future(asyncio.to_thread(fn))
    try:
        return await asyncio.shield(future)
    except asyncio.CancelledError:
        _cancel_quietly([conn._conn.cancel])
        await asyncio.wait({future})
        if not future.cancelled():
            future.exception()  # 끊긴 쿼리의 오류(pymssql 은 (0, 'Unknown error'))는 버린다 — 꺼내지 않으면 asyncio 가 로그에 남긴다
        raise


async def _scan_oracle(source: dict, sql: str, feed, *, fetch_size: int, connect_timeout: float,
                       query_timeout: float) -> None:
    conn = await _connect_oracle(source, connect_timeout, query_timeout)
    try:
        with conn.cursor() as cur:
            await cur.execute("SET TRANSACTION READ ONLY")
            cur.arraysize = fetch_size  # 한 번에 받는 행 수 — 결과를 조금씩 받는다
            await cur.execute(sql)
            while True:
                batch = await cur.fetchmany(fetch_size)
                if not batch or not await feed(batch):
                    break
    finally:
        await _close_oracle(conn)


async def _scan_mssql(source: dict, sql: str, feed, *, fetch_size: int, connect_timeout: float,
                      query_timeout: float) -> None:
    # SQL Server 에는 읽기 전용 트랜잭션이 없다 — SELECT 만 내고, 쓰기를 막는 것은 접속 계정의 권한에 맡긴다
    conn = await _connect_mssql(source, connect_timeout, query_timeout)
    try:
        cur = conn.cursor()
        await _mssql_call(conn, lambda: cur.execute(sql))  # FreeTDS 는 결과를 흘려 받는다(fetchmany 가 조금씩 읽는다)
        while True:
            batch = await _mssql_call(conn, lambda: cur.fetchmany(fetch_size))
            if not batch or not await feed(batch):
                break
    finally:
        # 남은 행을 읽지 않고 끊는다
        await asyncio.to_thread(_close_quietly, conn)
