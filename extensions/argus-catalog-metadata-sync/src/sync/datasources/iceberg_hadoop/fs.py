# SPDX-License-Identifier: Apache-2.0
"""Iceberg Hadoop Catalog 웨어하우스를 읽는 최소 파일 시스템 — 디렉터리 나열과 작은 파일 읽기만 한다.

Hadoop Catalog 는 메타스토어 없이 웨어하우스 경로 아래 디렉터리 구조가 곧 카탈로그다. 수집에 필요한 것은
하위 디렉터리 이름과 ``metadata/`` 안의 파일 이름, 그리고 ``version-hint.text``·``vN.metadata.json`` 내용뿐이라
Hadoop 클라이언트 없이 다음 세 가지로 읽는다.

- ``s3://`` · ``s3a://`` · ``s3n://`` — pyarrow ``S3FileSystem`` (pyiceberg[pyarrow] 에 포함). MinIO 등 호환 저장소는
  엔드포인트를 지정한다(엔드포인트를 지정하면 path-style 주소)
- ``hdfs://`` · ``webhdfs://`` — WebHDFS REST(``LISTSTATUS``·``OPEN``). 단순 인증은 ``user.name``,
  Kerberos 는 keytab 으로 kinit 한 뒤 SPNEGO(선택 패키지 ``kerberos``)
- ``file://`` 또는 절대 경로 — 로컬·NFS 마운트
"""

from __future__ import annotations

import logging
import os
import subprocess
from dataclasses import dataclass
from urllib.parse import quote, urlparse

import requests

logger = logging.getLogger(__name__)

#: 메타데이터 JSON 한 개의 최대 크기 — 스냅샷이 아주 많은 테이블도 수십 MB 를 넘지 않는다
MAX_READ_BYTES = 256 * 1024 * 1024


class WarehouseError(RuntimeError):
    """웨어하우스 접근 실패 — 메시지는 화면에 그대로 보일 수 있으므로 비밀값을 넣지 않는다."""


@dataclass
class Entry:
    name: str
    is_dir: bool


class WarehouseFS:
    """웨어하우스 루트 기준 상대 경로(``a/b/c``)로 나열·읽기."""

    def list(self, rel: str) -> list[Entry]:  # pragma: no cover - 인터페이스
        raise NotImplementedError

    def read(self, rel: str) -> bytes:  # pragma: no cover - 인터페이스
        raise NotImplementedError

    def exists(self, rel: str) -> bool:
        try:
            self.read(rel)
            return True
        except FileNotFoundError:
            return False

    def location(self, rel: str) -> str:  # pragma: no cover - 인터페이스
        raise NotImplementedError


def _join(*parts: str) -> str:
    return "/".join(p.strip("/") for p in parts if p and p.strip("/"))


# ---------------------------------------------------------------------------
# 로컬
# ---------------------------------------------------------------------------

class LocalFS(WarehouseFS):
    def __init__(self, root: str):
        self.root = root.rstrip("/") or "/"

    def _abs(self, rel: str) -> str:
        return os.path.join(self.root, rel) if rel else self.root

    def list(self, rel: str) -> list[Entry]:
        path = self._abs(rel)
        if not os.path.isdir(path):
            raise FileNotFoundError(rel or "/")
        return [Entry(e.name, e.is_dir()) for e in os.scandir(path)]

    def read(self, rel: str) -> bytes:
        path = self._abs(rel)
        if not os.path.isfile(path):
            raise FileNotFoundError(rel)
        with open(path, "rb") as f:
            return f.read(MAX_READ_BYTES)

    def location(self, rel: str) -> str:
        return "file://" + self._abs(rel)


# ---------------------------------------------------------------------------
# S3 (pyarrow)
# ---------------------------------------------------------------------------

class S3FS(WarehouseFS):
    def __init__(self, scheme: str, bucket: str, prefix: str, *, endpoint: str = "", region: str = "",
                 access_key: str = "", secret_key: str = ""):
        try:
            from pyarrow import fs as pafs
        except ImportError as e:  # pragma: no cover - 설치 환경 문제
            raise WarehouseError("pyarrow 가 설치되어 있지 않습니다 — pip install 'pyiceberg[pyarrow]'") from e
        kwargs: dict = {"connect_timeout": 10, "request_timeout": 30}
        if endpoint:
            u = urlparse(endpoint if "://" in endpoint else f"http://{endpoint}")
            kwargs["endpoint_override"] = u.netloc
            kwargs["scheme"] = u.scheme or "http"
        if region:
            kwargs["region"] = region
        if access_key:
            kwargs["access_key"] = access_key
            kwargs["secret_key"] = secret_key
        self._fs = pafs.S3FileSystem(**kwargs)
        self._pafs = pafs
        self.scheme, self.bucket, self.prefix = scheme, bucket, prefix.strip("/")

    def _key(self, rel: str) -> str:
        return _join(self.bucket, self.prefix, rel)

    def list(self, rel: str) -> list[Entry]:
        sel = self._pafs.FileSelector(self._key(rel), allow_not_found=False, recursive=False)
        try:
            infos = self._fs.get_file_info(sel)
        except FileNotFoundError:
            raise
        except OSError as e:
            raise _s3_error(e) from None
        return [Entry(i.base_name, i.type == self._pafs.FileType.Directory) for i in infos]

    def read(self, rel: str) -> bytes:
        try:
            with self._fs.open_input_stream(self._key(rel)) as f:
                return f.read(MAX_READ_BYTES)
        except FileNotFoundError:
            raise
        except OSError as e:
            if "NoSuchKey" in str(e) or "not found" in str(e).lower():
                raise FileNotFoundError(rel) from None
            raise _s3_error(e) from None

    def location(self, rel: str) -> str:
        return f"{self.scheme}://{self._key(rel)}"


def _s3_error(e: OSError) -> WarehouseError:
    # pyarrow 는 AWS 오류 코드를 ``SIGNATURE_DOES_NOT_MATCH`` 처럼, 원문은 ``SignatureDoesNotMatch`` 처럼 준다 — 둘 다 비교
    text = str(e).replace("_", "").lower()
    if any(k in text for k in ("accessdenied", "invalidaccesskeyid", "signaturedoesnotmatch", " 403")):
        return WarehouseError("S3 접근이 거부되었습니다 — Access Key·Secret 과 버킷 권한을 확인하세요.")
    if "nosuchbucket" in text:
        return WarehouseError("S3 버킷을 찾을 수 없습니다 — Warehouse 경로의 버킷 이름을 확인하세요.")
    if any(k in text for k in ("networkconnection", "resolve", "could not connect", "curlcode", "timed out")):
        return WarehouseError("S3 엔드포인트에 연결할 수 없습니다 — S3 Endpoint 를 확인하세요.")
    return WarehouseError(f"S3 를 읽지 못했습니다 ({type(e).__name__}).")


# ---------------------------------------------------------------------------
# WebHDFS
# ---------------------------------------------------------------------------

class WebHdfsFS(WarehouseFS):
    def __init__(self, scheme: str, authority: str, root: str, *, webhdfs_url: str, user: str = "",
                 kerberos: bool = False, principal: str = "", keytab: str = "", timeout: float = 30.0):
        if not webhdfs_url:
            raise WarehouseError("hdfs:// 웨어하우스는 WebHDFS URL 이 필요합니다(예: http://namenode:9870).")
        self.base = webhdfs_url.rstrip("/")
        if not self.base.endswith("/webhdfs/v1"):
            self.base += "/webhdfs/v1"
        self.scheme, self.authority, self.root = scheme, authority, "/" + root.strip("/")
        self.user, self.kerberos, self.timeout = user, kerberos, timeout
        self._session = requests.Session()
        if kerberos:
            if not principal or not keytab:
                raise WarehouseError("Kerberos 인증에는 Principal 과 Keytab 이 필요합니다.")
            _kinit(principal, keytab)

    def _url(self, rel: str) -> str:
        path = self.root.rstrip("/") + ("/" + rel.strip("/") if rel else "")
        return self.base + quote(path or "/")

    def _negotiate(self, url: str) -> dict:
        try:
            import kerberos  # type: ignore[import-not-found]
        except ImportError as e:
            raise WarehouseError("WebHDFS Kerberos 인증에는 kerberos 패키지가 필요합니다 — "
                                 "pip install 'argus-catalog-metadata-sync[kerberos]'") from e
        host = urlparse(url).hostname or ""
        _, ctx = kerberos.authGSSClientInit(f"HTTP@{host}")
        kerberos.authGSSClientStep(ctx, "")
        return {"Authorization": "Negotiate " + kerberos.authGSSClientResponse(ctx)}

    def _get(self, rel: str, op: str, stream: bool = False) -> requests.Response:
        url = self._url(rel)
        params = {"op": op}
        if self.user and not self.kerberos:
            params["user.name"] = self.user
        headers = self._negotiate(url) if self.kerberos else {}
        try:
            resp = self._session.get(url, params=params, headers=headers, timeout=self.timeout,
                                     allow_redirects=False, stream=stream)
            # OPEN 은 데이터노드로 리다이렉트 — 인증 헤더는 데이터노드 호스트 기준으로 다시 만든다
            hops = 0
            while resp.status_code in (301, 302, 307, 308) and hops < 3:
                loc = resp.headers.get("Location", "")
                headers = self._negotiate(loc) if self.kerberos else {}
                resp = self._session.get(loc, headers=headers, timeout=self.timeout,
                                         allow_redirects=False, stream=stream)
                hops += 1
        except requests.RequestException as e:
            raise WarehouseError(f"WebHDFS 에 연결할 수 없습니다 — WebHDFS URL 을 확인하세요 ({type(e).__name__}).") from None
        if resp.status_code == 404:
            raise FileNotFoundError(rel or "/")
        if resp.status_code in (401, 403):
            raise WarehouseError("WebHDFS 인증·권한 오류입니다 — HDFS 사용자나 Kerberos 설정을 확인하세요.")
        if resp.status_code >= 400:
            msg = ""
            try:
                msg = resp.json().get("RemoteException", {}).get("exception", "")
            except ValueError:
                pass
            if msg == "FileNotFoundException":
                raise FileNotFoundError(rel or "/")
            raise WarehouseError(f"WebHDFS 요청이 실패했습니다 (HTTP {resp.status_code}{', ' + msg if msg else ''}).")
        return resp

    def list(self, rel: str) -> list[Entry]:
        data = self._get(rel, "LISTSTATUS").json()
        items = (data.get("FileStatuses") or {}).get("FileStatus") or []
        return [Entry(i.get("pathSuffix", ""), i.get("type") == "DIRECTORY") for i in items if i.get("pathSuffix")]

    def read(self, rel: str) -> bytes:
        resp = self._get(rel, "OPEN", stream=True)
        data = resp.raw.read(MAX_READ_BYTES, decode_content=True) if resp.raw is not None else resp.content
        return data

    def location(self, rel: str) -> str:
        path = self.root.rstrip("/") + ("/" + rel.strip("/") if rel else "")
        return f"{self.scheme}://{self.authority}{path}"


def _kinit(principal: str, keytab: str) -> None:
    logger.info("Executing kinit for principal: %s", principal)
    try:
        r = subprocess.run(["kinit", "-kt", keytab, principal], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        raise WarehouseError("kinit 을 찾을 수 없습니다 — Kerberos 클라이언트(krb5)를 설치하세요.") from None
    if r.returncode != 0:
        raise WarehouseError(f"kinit 이 실패했습니다 (exit {r.returncode}) — Principal·Keytab 을 확인하세요.")


# ---------------------------------------------------------------------------
# 생성
# ---------------------------------------------------------------------------

def open_warehouse(warehouse: str, *, s3_endpoint: str = "", s3_region: str = "", s3_access_key: str = "",
                   s3_secret_key: str = "", webhdfs_url: str = "",
                   hdfs_user: str = "", kerberos: bool = False, principal: str = "",
                   keytab: str = "") -> WarehouseFS:
    """웨어하우스 URI 의 스킴으로 파일 시스템을 고른다."""
    w = (warehouse or "").strip()
    if not w:
        raise WarehouseError("Warehouse 경로를 입력하세요(예: s3://bucket/warehouse, hdfs://namenode:8020/warehouse).")
    if w.startswith("/"):
        return LocalFS(w)
    u = urlparse(w)
    scheme = u.scheme.lower()
    if scheme == "file":
        return LocalFS(u.path)
    if scheme in ("s3", "s3a", "s3n"):
        if not u.netloc:
            raise WarehouseError("S3 웨어하우스에 버킷 이름이 없습니다(예: s3://bucket/warehouse).")
        return S3FS(scheme, u.netloc, u.path, endpoint=s3_endpoint, region=s3_region, access_key=s3_access_key,
                    secret_key=s3_secret_key)
    if scheme in ("hdfs", "webhdfs", "viewfs"):
        return WebHdfsFS(scheme, u.netloc, u.path, webhdfs_url=webhdfs_url, user=hdfs_user,
                         kerberos=kerberos, principal=principal, keytab=keytab)
    raise WarehouseError(f"지원하지 않는 웨어하우스 스킴입니다: {scheme or '(없음)'} — s3://, hdfs://, file:// 중 하나를 쓰세요.")
