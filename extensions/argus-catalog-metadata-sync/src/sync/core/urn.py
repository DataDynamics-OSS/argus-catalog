# SPDX-License-Identifier: Apache-2.0
"""Argus URN — backend ``app/core/urn.py`` 의 사본(같은 규칙, design/urn-design.md). 고치면 둘 다 고친다.

형식::

    urn:argus:{종류}:{이름}                  데이터셋이 아닌 것 (model · api · agent · mcp)
    urn:argus:dataset:{카탈로그 키}:{경로}    데이터셋 — 경로 단계는 ``.`` 로 구분
    urn:argus:mcp-deployment:{배포 이름}:{환경}    MCP 배포

이스케이프: 데이터셋 경로의 각 단계는 ``%`` ``.`` ``:`` ``/`` 공백 · 제어 문자를 퍼센트 인코딩한다. 이름은 ``.`` 을
그대로 두고(모델의 UC 3단계 이름 등) 나머지만 인코딩한다. 비ASCII 문자는 인코딩하지 않는다. 대소문자는 원천 그대로.

같은 규칙의 사본: metadata-sync ``sync/core/urn.py``, 프런트 ``lib/urn.ts``. 공용 테스트 벡터 ``design/urn-vectors.json``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PREFIX = "urn:argus:"

DATASET = "dataset"
MODEL = "model"
API = "api"
AGENT = "agent"
MCP = "mcp"
MCP_DEPLOYMENT = "mcp-deployment"

KINDS = frozenset({DATASET, MODEL, API, AGENT, MCP, MCP_DEPLOYMENT})
_SCOPED = frozenset({DATASET, MCP_DEPLOYMENT})  # 범위(카탈로그 키 · 서버)를 갖는 종류

# 카탈로그 키 · 데이터 소스 식별자 — 소문자 · 숫자 · '-' · '_', 2~36자 (datasource_id VARCHAR(36))
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,35}$")
KEY_MAX = 36


class UrnError(ValueError):
    """형식에 맞지 않는 URN · 키."""


def _needs_escape(ch: str, keep_dot: bool) -> bool:
    if ch in "%:/" or (ch == "." and not keep_dot):
        return True
    return ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F


def _encode(value: str, keep_dot: bool) -> str:
    out = []
    for ch in value:
        if _needs_escape(ch, keep_dot):
            out.append("".join(f"%{b:02X}" for b in ch.encode("utf-8")))
        else:
            out.append(ch)
    return "".join(out)


_PCT = re.compile(r"(?:%[0-9A-Fa-f]{2})+")


def _decode(value: str) -> str:
    return _PCT.sub(lambda m: bytes.fromhex(m.group(0).replace("%", "")).decode("utf-8", errors="replace"), value)


def encode_segment(segment: str) -> str:
    """데이터셋 경로의 한 단계 → URN 조각 (``.`` 도 인코딩)."""
    if segment == "":
        raise UrnError("경로 단계가 비어 있습니다")
    return _encode(segment, keep_dot=False)


def decode_segment(segment: str) -> str:
    return _decode(segment)


def encode_name(name: str) -> str:
    """이름 → URN 조각 (``.`` 은 그대로)."""
    if not name:
        raise UrnError("이름이 비어 있습니다")
    return _encode(name, keep_dot=True)


def validate_key(key: str) -> str:
    """카탈로그 키 · 데이터 소스 식별자 형식 확인. 맞으면 그대로 반환."""
    if not isinstance(key, str) or not KEY_RE.match(key):
        raise UrnError(
            f"식별자 형식이 맞지 않습니다: {key!r} — 영문 소문자 · 숫자 · '-' · '_' 2~{KEY_MAX}자, 첫 글자는 영문 소문자나 숫자")
    return key


def dataset_urn(catalog_key: str, segments: list[str] | tuple[str, ...]) -> str:
    """``urn:argus:dataset:{catalog_key}:{seg1.seg2…}``."""
    validate_key(catalog_key)
    if not segments:
        raise UrnError("데이터셋 경로가 비어 있습니다")
    return f"{PREFIX}{DATASET}:{catalog_key}:{'.'.join(encode_segment(s) for s in segments)}"


def entity_urn(kind: str, name: str) -> str:
    """``urn:argus:{kind}:{name}`` — model · api · agent · mcp."""
    if kind not in KINDS or kind in _SCOPED:
        raise UrnError(f"이름만으로 만드는 URN 종류가 아닙니다: {kind}")
    return f"{PREFIX}{kind}:{encode_name(name)}"


def model_urn(name: str) -> str:
    return entity_urn(MODEL, name)


def api_urn(name: str) -> str:
    return entity_urn(API, name)


def agent_urn(name: str) -> str:
    return entity_urn(AGENT, name)


def mcp_urn(name: str) -> str:
    return entity_urn(MCP, name)


def mcp_deployment_urn(deployment: str, environment: str) -> str:
    return f"{PREFIX}{MCP_DEPLOYMENT}:{encode_name(deployment)}:{encode_name(environment)}"


def split_path(path: str) -> list[str]:
    """사람이 쓴 경로(``db.schema.table``) → 단계 목록. 빈 단계는 버린다."""
    return [p for p in (path or "").strip().split(".") if p.strip()]


def qualified_name(segments: list[str] | tuple[str, ...]) -> str:
    """경로 단계 → ``qualified_name`` (인코딩하지 않은 ``.`` 연결)."""
    return ".".join(segments)


@dataclass(frozen=True)
class Urn:
    kind: str
    scope: str | None          # 데이터셋: 카탈로그 키, MCP 배포: 배포 이름, 그 밖: None
    name: str                  # 데이터셋: qualified_name(디코딩), MCP 배포: 환경, 그 밖: 이름(디코딩)
    segments: tuple[str, ...] = ()   # 데이터셋 경로 단계(디코딩)

    @property
    def catalog_key(self) -> str | None:
        return self.scope if self.kind == DATASET else None

    def __str__(self) -> str:
        if self.kind == DATASET:
            return dataset_urn(self.scope or "", self.segments)
        if self.kind == MCP_DEPLOYMENT:
            return mcp_deployment_urn(self.scope or "", self.name)
        return entity_urn(self.kind, self.name)


def parse(urn: str) -> Urn:
    """URN 문자열 → :class:`Urn`. 형식이 맞지 않으면 :class:`UrnError`."""
    if not isinstance(urn, str) or not urn.startswith(PREFIX):
        raise UrnError(f"Argus URN 이 아닙니다: {urn!r}")
    kind, sep, rest = urn[len(PREFIX):].partition(":")
    if not sep or kind not in KINDS or not rest:
        raise UrnError(f"URN 종류 · 이름이 맞지 않습니다: {urn!r}")
    if kind in _SCOPED:
        scope, sep, body = rest.partition(":")
        if not sep or not scope or not body or ":" in body:
            raise UrnError(f"URN 범위 · 경로가 맞지 않습니다: {urn!r}")
        if kind == DATASET:
            validate_key(scope)
            raw = body.split(".")
            if any(not s for s in raw):
                raise UrnError(f"URN 경로에 빈 단계가 있습니다: {urn!r}")
            segs = tuple(decode_segment(s) for s in raw)
            return Urn(kind, scope, qualified_name(segs), segs)
        return Urn(kind, decode_segment(scope), decode_segment(body))
    if ":" in rest:
        raise UrnError(f"URN 이름에 ':' 가 있습니다: {urn!r}")
    return Urn(kind, None, decode_segment(rest))


def try_parse(urn: str | None) -> Urn | None:
    try:
        return parse(urn or "")
    except UrnError:
        return None


def is_dataset_urn(urn: str | None) -> bool:
    u = try_parse(urn)
    return u is not None and u.kind == DATASET


# ---------------------------------------------------------------------------
# 페더레이션 참조 키 — 허브 안에서 peer 의 엔티티를 가리킨다(URN 이 아님, design/urn-design.md 5장)
# ---------------------------------------------------------------------------

FEDERATED_SEP = "::"


def federated_key(instance_key: str, remote_urn: str) -> str:
    """``{인스턴스 키}::{원격 URN}``."""
    if not instance_key or FEDERATED_SEP in instance_key or not remote_urn:
        raise UrnError(f"페더레이션 키를 만들 수 없습니다: {instance_key!r}, {remote_urn!r}")
    return f"{instance_key}{FEDERATED_SEP}{remote_urn}"


def split_federated_key(key: str | None) -> tuple[str, str] | None:
    """``{인스턴스 키}::{원격 URN}`` → (인스턴스 키, 원격 URN). 형식이 아니면 None."""
    instance_key, sep, remote = (key or "").partition(FEDERATED_SEP)
    if not sep or not instance_key or not remote:
        return None
    return instance_key, remote


# ---------------------------------------------------------------------------
# 식별자 기본값 — 사용자가 정하지 않았을 때 (design/urn-design.md 4장)
# ---------------------------------------------------------------------------

_SLUG_BAD = re.compile(r"[^a-z0-9_-]+")


def slugify_key(name: str | None) -> str | None:
    """이름 → 식별자 후보. 비ASCII 문자가 있거나(한글 이름 등) 형식에 맞는 값을 못 만들면 None."""
    if not (name or "").isascii():
        return None
    s = _SLUG_BAD.sub("-", (name or "").strip().lower()).strip("-_")
    s = re.sub(r"-{2,}", "-", s)[:KEY_MAX].rstrip("-_")
    return s if KEY_RE.match(s) else None


def unique_key(base: str, taken: set[str]) -> str:
    """``base`` 가 이미 있으면 ``-2``, ``-3`` … 을 붙인다(길이 한도 안에서)."""
    if base not in taken:
        return base
    n = 2
    while True:
        suffix = f"-{n}"
        cand = base[:KEY_MAX - len(suffix)].rstrip("-_") + suffix
        if cand not in taken:
            return cand
        n += 1
