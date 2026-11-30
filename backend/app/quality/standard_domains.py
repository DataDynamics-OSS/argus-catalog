# SPDX-License-Identifier: Apache-2.0
"""데이터 표준(공통표준용어) → 품질 규칙의 도메인 (TODO-091).

규칙의 도메인(여부 · 코드 · 금액 · 수량 · 율)을 적지 않으면 컬럼 이름으로 정한다(``indicators.resolve_domain``). 데이터 표준
메뉴에 표준이 등록돼 있으면 그것을 먼저 보고, 없으면 끝 단어 표(``indicators._SUFFIX_DOMAINS``)로 되돌아간다.

- 표준 용어: 물리명이 컬럼 이름과 같은 용어(``StandardTerm.physical_name``)의 표준 도메인 이름 — "금액N15" → 금액
- 분류어: 컬럼 이름의 끝 단어가 영문약어인 표준 단어(``word_type = SUFFIX``)의 한글명 — AMT(금액) → 금액

한글 이름 → 도메인은 ``KOREAN_DOMAINS`` 로 정한다(표에 없는 이름은 쓰지 않는다). 사용 중(ACTIVE)인 사전 · 단어 · 용어 ·
도메인만 보고, 금칙어는 뺀다. 사전이 여럿이어서 같은 약어 · 물리명이 다른 도메인이면 먼저 만든 사전을 따른다.

도메인 판단은 동기 함수(응답 스키마 · 진단 계획 곳곳)에서 쓰므로, 표는 프로세스 메모리에 두고 백그라운드 루프가 주기적으로
(``REFRESH_SECONDS``) 다시 읽는다. 데이터 표준을 바꾸면 바로 다시 읽도록 깨운다(``request_refresh`` — 같은 프로세스만,
다른 프로세스는 다음 주기에).
"""

from __future__ import annotations

import asyncio
import logging
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.quality import indicators

logger = logging.getLogger(__name__)

REFRESH_SECONDS = 300
# 표준을 바꾼 요청의 커밋을 기다렸다가 읽는다
_SETTLE_SECONDS = 2.0

# 표준 도메인 · 분류어의 한글 이름 → 도메인 키. DATE · NUMBER 는 할당 후보 추천에만 쓴다
KOREAN_DOMAINS: dict[str, str] = {
    "여부": "YN", "유무": "YN",
    "코드": "CODE", "구분": "CODE",
    "금액": "AMOUNT", "가격": "AMOUNT", "단가": "AMOUNT", "요금": "AMOUNT", "비용": "AMOUNT", "수수료": "AMOUNT",
    "수": "QUANTITY", "수량": "QUANTITY", "건수": "QUANTITY", "개수": "QUANTITY", "면적": "QUANTITY",
    "나이": "QUANTITY", "연령": "QUANTITY",
    "율": "RATE", "률": "RATE", "비율": "RATE",
    "일자": "DATE", "일시": "DATE", "연월": "DATE", "년월": "DATE", "연월일": "DATE", "년월일": "DATE",
    "연도": "DATE", "년도": "DATE", "날짜": "DATE", "시각": "DATE",
    "번호": "NUMBER",
}
_HANGUL_HEAD = re.compile(r"^\s*([가-힣]+)")

_wake: asyncio.Event | None = None


def domain_of_name(name: str | None) -> str | None:
    """표준 도메인 · 단어의 한글 이름 → 도메인 키. 이름 앞의 한글만 본다("금액N15" → 금액). 모르면 None."""
    m = _HANGUL_HEAD.match(name or "")
    return KOREAN_DOMAINS.get(m.group(1)) if m else None


def build(
    suffix_words: list[tuple[str, str]], terms: list[tuple[str, str]],
) -> tuple[dict[str, str], dict[str, str]]:
    """(분류어 (약어, 한글명) 목록, 용어 (물리명, 도메인 이름) 목록) → (용어 표, 분류어 표). 앞에 나온 것이 이긴다."""
    term_map: dict[str, str] = {}
    for physical, domain_name in terms:
        domain = domain_of_name(domain_name)
        key = (physical or "").strip().upper()
        if domain and key:
            term_map.setdefault(key, domain)
    suffix_map: dict[str, str] = {}
    for abbr, word_name in suffix_words:
        domain = domain_of_name(word_name)
        key = (abbr or "").strip().upper()
        if domain and key:
            suffix_map.setdefault(key, domain)
    return term_map, suffix_map


async def load(session: AsyncSession) -> tuple[dict[str, str], dict[str, str]]:
    """데이터 표준을 읽어 (용어 표, 분류어 표)를 만든다."""
    from app.standard.models import StandardDictionary, StandardDomain, StandardTerm, StandardWord

    active_dicts = select(StandardDictionary.id).where(StandardDictionary.status == "ACTIVE")
    words = (await session.execute(
        select(StandardWord.word_abbr, StandardWord.word_name)
        .where(StandardWord.word_type == "SUFFIX", StandardWord.status == "ACTIVE",
               StandardWord.is_forbidden != "true", StandardWord.dictionary_id.in_(active_dicts))
        .order_by(StandardWord.dictionary_id, StandardWord.id)
    )).all()
    terms = (await session.execute(
        select(StandardTerm.physical_name, StandardDomain.domain_name)
        .join(StandardDomain, StandardDomain.id == StandardTerm.domain_id)
        .where(StandardTerm.status == "ACTIVE", StandardDomain.status == "ACTIVE",
               StandardTerm.dictionary_id.in_(active_dicts))
        .order_by(StandardTerm.dictionary_id, StandardTerm.id)
    )).all()
    return build([(a, n) for a, n in words], [(p, d) for p, d in terms])


async def refresh(session: AsyncSession) -> int:
    """데이터 표준을 다시 읽어 ``indicators`` 의 표를 바꿔 끼운다. 표에 든 항목 수."""
    term_map, suffix_map = await load(session)
    indicators.set_standard(term_map, suffix_map)
    return len(term_map) + len(suffix_map)


def request_refresh() -> None:
    """데이터 표준이 바뀌었다 — 백그라운드 루프를 깨워 곧 다시 읽게 한다(루프가 없으면 아무것도 하지 않는다)."""
    if _wake is not None:
        _wake.set()


async def standard_domain_loop(sessionmaker: async_sessionmaker | None = None) -> None:
    """lifespan 에서 기동되는 루프 — 시작할 때, ``REFRESH_SECONDS`` 마다, 표준이 바뀌었을 때 다시 읽는다."""
    global _wake
    if sessionmaker is None:
        from app.core.database import async_session as sessionmaker
    _wake = asyncio.Event()
    while True:
        try:
            async with sessionmaker() as session:
                count = await refresh(session)
            logger.debug("데이터 표준 → 품질 도메인 표 다시 읽음: %d개", count)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — 읽지 못하면 이전 표(또는 끝 단어 표)로 계속한다
            logger.warning("데이터 표준 → 품질 도메인 표를 읽지 못함: %r", e)
        try:
            await asyncio.wait_for(_wake.wait(), timeout=REFRESH_SECONDS)
            await asyncio.sleep(_SETTLE_SECONDS)
        except TimeoutError:
            pass
        _wake.clear()
