# SPDX-License-Identifier: Apache-2.0
"""카탈로그 서버용 S3 호환 오브젝트 스토리지 클라이언트.

aioboto3 를 통해 AWS S3 및 MinIO 와 호환되는 비동기 S3 작업을 제공한다.
설정은 기동 시 catalog_configuration DB 테이블에서 로드되어
전역 settings 객체에 저장된다.

클라이언트 재사용(DEF-MDL-002): S3 호출·presigned URL 마다 aioboto3 클라이언트(내부 HTTP 커넥션 풀 포함)를
새로 만들던 것을, 이벤트 루프 × 접속 설정(주소·키·리전·SSL)마다 하나씩 만들어 두고 다시 쓴다.
설정 화면에서 저장소 설정이 바뀌면 키가 달라져 새 클라이언트를 만들고 예전 것은 닫는다.
``ensure_bucket`` 도 확인된 버킷을 기억해 업로드마다 ``head_bucket`` 을 부르지 않는다(``strict`` 는 매번 확인).
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import aioboto3

from app.core.config import settings

logger = logging.getLogger(__name__)

_session: aioboto3.Session | None = None

# (이벤트 루프, 접속 설정) → (클라이언트 컨텍스트, 열린 클라이언트)
_clients: dict[tuple, tuple] = {}
# 이벤트 루프별 클라이언트 생성 잠금 — 동시에 처음 부른 요청들이 클라이언트를 여럿 만들지 않게
_client_locks: dict[int, asyncio.Lock] = {}
# 존재를 확인한 (접속 설정, 버킷)
_known_buckets: set[tuple] = set()


def _get_session() -> aioboto3.Session:
    """공유 aioboto3 세션을 가져오거나 생성한다 (지연 초기화)."""
    global _session
    if _session is None:
        _session = aioboto3.Session()
    return _session


def _conn_key(endpoint: str | None) -> tuple:
    """접속 설정 키 — 이 값이 같으면 같은 클라이언트를 쓴다."""
    return (endpoint, settings.os_access_key, settings.os_secret_key, settings.os_region, settings.os_use_ssl)


async def _cached_client(endpoint: str | None):
    """현재 이벤트 루프에서 ``endpoint`` 로 접속하는 공유 클라이언트를 돌려준다(없으면 만든다)."""
    loop = asyncio.get_running_loop()
    conn = _conn_key(endpoint)
    key = (id(loop), conn)
    entry = _clients.get(key)
    if entry is not None:
        return entry[1]
    lock = _client_locks.setdefault(id(loop), asyncio.Lock())
    async with lock:
        entry = _clients.get(key)
        if entry is not None:
            return entry[1]
        # 닫힌 루프(테스트 등)의 클라이언트와, 같은 루프·같은 주소의 예전 설정 클라이언트를 정리한다
        for k in list(_clients):
            stale_loop = k[0] != id(loop) and _clients[k][2].is_closed()
            replaced = k[0] == id(loop) and k[1][0] == endpoint and k[1] != conn
            if stale_loop or replaced:
                cm, _c, _l = _clients.pop(k)
                if replaced:
                    try:
                        await cm.__aexit__(None, None, None)
                    except Exception as e:  # noqa: BLE001 — 닫기 실패는 새 클라이언트를 막지 않는다
                        logger.debug("예전 S3 클라이언트 닫기 실패: %s", e)
        logger.debug("S3 클라이언트 생성(공유): endpoint=%s region=%s", endpoint, settings.os_region)
        cm = _get_session().client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=settings.os_access_key,
            aws_secret_access_key=settings.os_secret_key,
            region_name=settings.os_region,
            use_ssl=settings.os_use_ssl,
        )
        client = await cm.__aenter__()
        _clients[key] = (cm, client, loop)
        return client


async def close_s3_clients() -> None:
    """현재 이벤트 루프의 공유 S3 클라이언트를 모두 닫는다(종료 시)."""
    loop = asyncio.get_running_loop()
    for k in [k for k in _clients if k[0] == id(loop)]:
        cm, _c, _l = _clients.pop(k)
        try:
            await cm.__aexit__(None, None, None)
        except Exception as e:  # noqa: BLE001
            logger.debug("S3 클라이언트 닫기 실패: %s", e)
    _client_locks.pop(id(loop), None)


@asynccontextmanager
async def get_s3_client() -> AsyncGenerator:
    """settings 로 구성된 비동기 S3 클라이언트를 yield 한다(프로세스 공유 — 블록을 나가도 닫지 않는다).

    사용 예::
        async with get_s3_client() as s3:
            await s3.list_objects_v2(Bucket="my-bucket")
    """
    yield await _cached_client(settings.os_endpoint)


def presign_endpoint() -> str:
    """presigned URL 에 넣을 주소 — 외부용 주소가 있으면 그것, 없으면 서버가 붙는 주소."""
    return (settings.os_public_endpoint or "").strip() or settings.os_endpoint


async def presigned_url(method: str, bucket: str, key: str, expires_in: int) -> str:
    """presigned URL 을 외부용 주소로 서명해 만든다.

    서명에는 호스트가 들어가므로 서버가 붙는 내부 주소(예: ``http://minio:9000``)로 만든 URL 은
    호스트만 바꿔 쓸 수 없다. 서명은 로컬 계산이라 외부용 주소에 실제로 연결하지 않는다.
    외부용 주소의 공유 클라이언트로 서명한다(파일마다 클라이언트를 만들지 않음).
    """
    logger.debug("presigned URL 생성: method=%s bucket=%s key=%s expires_in=%d",
                 method, bucket, key, expires_in)
    client = await _cached_client(presign_endpoint())
    return await client.generate_presigned_url(
        method, Params={"Bucket": bucket, "Key": key}, ExpiresIn=expires_in)


async def ensure_bucket(bucket: str | None = None, *, strict: bool = False) -> None:
    """버킷이 존재하지 않으면 생성한다.

    head_bucket 으로 버킷 존재 여부를 확인하고, 없으면 생성한다. 한 번 확인(또는 생성)한 버킷은
    접속 설정이 같은 동안 기억해 다시 묻지 않는다 — 업로드마다 ``head_bucket`` 을 부르지 않게.
    생성 실패 시 기본은 예외를 올리지 않고 경고만 로깅한다(기동 시 등).
    ``strict=True`` 면 기억한 결과를 쓰지 않고 매번 확인하며, 생성 실패(저장소에 닿지 않는 경우 포함)를 그대로
    올린다 — presigned URL 처럼 저장소에 묻지 않고 만들어지는 결과를 장애 중에 내주지 않도록, 호출자가 503 으로
    바꿀 수 있게 한다.
    """
    bucket = bucket or settings.os_bucket
    known = (_conn_key(settings.os_endpoint), bucket)
    if not strict and known in _known_buckets:
        return
    async with get_s3_client() as s3:
        try:
            await s3.head_bucket(Bucket=bucket)
            logger.debug("버킷 '%s' 존재 확인", bucket)
            _known_buckets.add(known)
        except Exception:
            # head_bucket 실패(없음·권한·연결 오류 모두) → 생성 시도로 판별한다
            try:
                logger.info("버킷 '%s' 없음 — 생성 중...", bucket)
                await s3.create_bucket(Bucket=bucket)
                logger.info("버킷 '%s' 생성 완료", bucket)
                _known_buckets.add(known)
            except Exception as create_err:
                logger.warning("버킷 '%s' 생성 실패: %s", bucket, create_err)
                if strict:
                    raise
