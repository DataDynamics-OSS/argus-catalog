# SPDX-License-Identifier: Apache-2.0
"""원본 DB 접속 URL 생성·로그 마스킹 유틸.

자격증명을 f-string 으로 URL 에 그대로 넣으면 비밀번호의 ``@ : / ? #`` 등 특수문자가
URL 파싱을 깨뜨려 로그인이 실패하고, 비밀번호 일부가 host 로 해석돼 오류 로그에 노출된다.
``sqlalchemy.engine.URL.create`` 는 각 구성요소를 별도 필드로 받아 올바르게 인코딩하고,
``str(url)`` / ``repr(engine)`` 에서 비밀번호를 ``***`` 로 가린다.
"""

from __future__ import annotations

from urllib.parse import quote_plus

from sqlalchemy.engine import URL


def build_db_url(
    drivername: str,
    username: str | None,
    password: str | None,
    host: str | None,
    port: int | None = None,
    database: str | None = None,
    query: dict[str, str] | None = None,
) -> URL:
    """SQLAlchemy ``URL`` 객체를 만든다(자격증명은 인코딩, 빈 값은 생략)."""
    return URL.create(
        drivername=drivername,
        username=username or None,
        password=password or None,
        host=host or None,
        port=int(port) if port else None,
        database=database or None,
        query=query or {},
    )


def redact(message: object, *secrets: str | None) -> str:
    """로그용 문자열에서 비밀값(원문·URL 인코딩 형태)을 ``***`` 로 치환한다."""
    text = str(message)
    for secret in secrets:
        if not secret:
            continue
        for form in {secret, quote_plus(secret), quote_plus(secret).replace("+", "%20")}:
            if form:
                text = text.replace(form, "***")
    return text
