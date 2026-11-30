# SPDX-License-Identifier: Apache-2.0
"""Argus Catalog Server REST API 호출 클라이언트.

metadata sync 어댑터(Hive/MySQL/PostgreSQL 등) 가 dataset/datasource/schema/property 를
카탈로그 서버에 푸시할 때 사용하는 얇은 wrapper 다. 인증은 ``sync.core.auth`` 의 토큰
프로바이더가 담당한다 — 자격증명(``catalog_username``/``catalog_password``)이 있으면 로그인·refresh
로 자동 갱신하고, 없으면 환경변수 ``ARGUS_CATALOG_TOKEN`` 또는 ``settings.catalog_token`` 정적 토큰을 쓴다.
"""

import hashlib
import logging
from urllib.parse import quote

import requests

logger = logging.getLogger(__name__)

# 카탈로그 ``argus_dataset_properties.property_key`` 컬럼 길이(VARCHAR(100)) — 백엔드가 초과 키를 422 로 거절한다.
PROPERTY_KEY_MAX = 100


class ManualMappedSkipError(Exception):
    """카탈로그가 이 테이블을 수집하지 않는다고 답함(409 ``MANUAL_MAPPED``) — 수동 데이터셋에 원천 매핑된 테이블.

    어댑터는 실패가 아니라 건너뜀(``SyncResult.skipped``)으로 센다(``BaseDatasourceSync._skip_manual_mapped``).
    카탈로그의 TODO-CAT-001(design/catalog-registration-design.md 6장).
    """


def _manual_mapped_message(res) -> str | None:
    """409 응답이 ``{"detail": {"code": "MANUAL_MAPPED", "message": ...}}`` 이면 메시지, 아니면 None."""
    if res.status_code != 409:
        return None
    try:
        detail = res.json().get("detail")
    except ValueError:
        return None
    if isinstance(detail, dict) and detail.get("code") == "MANUAL_MAPPED":
        return str(detail.get("message") or "수동 데이터셋에 매핑된 테이블")
    return None


def fit_property_key(key: str) -> str:
    """100자 초과 키를 ``앞부분~해시8`` 로 줄인다. 같은 키는 항상 같은 결과(재동기화 시 안정)."""
    if len(key) <= PROPERTY_KEY_MAX:
        return key
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]
    return f"{key[:PROPERTY_KEY_MAX - 9]}~{digest}"


def fit_properties(properties: list[dict] | None) -> list[dict]:
    """속성 목록을 카탈로그 제약에 맞춘다 — 긴 키 축약, 빈 키·None 값 제거, 키 중복은 마지막 값.

    사용자 TBLPROPERTIES/Iceberg 속성처럼 키가 임의 길이일 수 있어, 한 키 때문에 데이터셋 생성·
    갱신 전체가 422 로 실패하지 않게 한다.
    """
    out: dict[str, dict] = {}
    for prop in properties or []:
        key = prop.get("key")
        if not key or prop.get("value") is None:
            continue
        fitted = fit_property_key(str(key))
        if fitted != key:
            logger.info("Property key longer than %d chars shortened: %s -> %s",
                        PROPERTY_KEY_MAX, key, fitted)
        out[fitted] = {**prop, "key": fitted}
    return list(out.values())


# 카탈로그 ``catalog_dataset_schemas.field_type`` / ``native_type`` 컬럼 길이(VARCHAR(100)).
# field_type 은 백엔드 ``SchemaFieldCreate`` 가 초과 시 422 로, native_type 은 DB 가 오류로 거절해
# 컬럼 하나 때문에 테이블 전체 생성·스키마 갱신이 실패한다(Hive struct / Trino row / MySQL enum 등).
SCHEMA_TYPE_MAX = 100


def _shorten_with_hash(text: str, limit: int) -> str:
    """``앞부분…~해시8`` 로 축약. 같은 입력은 항상 같은 결과."""
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    return f"{text[:limit - 10]}…~{digest}"


def fit_field_type(value: str) -> str:
    """field_type(논리 타입)을 100자 이내로 — 최상위 타입만 남긴 읽기 쉬운 형태로 줄인다.

    예) ``STRUCT<a:INT,b:STRUCT<...>>`` → ``STRUCT<...>``, ``ENUM('A','B',...)`` → ``ENUM(...)``.
    괄호가 없는데도 길면 해시 축약.
    """
    if len(value) <= SCHEMA_TYPE_MAX:
        return value
    cut = min((i for i in (value.find("<"), value.find("(")) if i > 0), default=-1)
    if cut > 0:
        opener = value[cut]
        short = f"{value[:cut].rstrip()}{opener}...{'>' if opener == '<' else ')'}"
        if len(short) <= SCHEMA_TYPE_MAX:
            return short
    return _shorten_with_hash(value, SCHEMA_TYPE_MAX)


def fit_native_type(value: str) -> str:
    """native_type(원본 타입 문자열)을 100자 이내로 — 앞부분 보존 + 해시(원본 구분 가능)."""
    if len(value) <= SCHEMA_TYPE_MAX:
        return value
    return _shorten_with_hash(value, SCHEMA_TYPE_MAX)


def fit_schema_fields(fields: list[dict] | None) -> list[dict]:
    """스키마 필드의 field_type / native_type 을 카탈로그 컬럼 길이에 맞춘다(원본 dict 는 불변)."""
    out: list[dict] = []
    for f in fields or []:
        fitted = dict(f)
        ft = fitted.get("field_type")
        if isinstance(ft, str) and len(ft) > SCHEMA_TYPE_MAX:
            fitted["field_type"] = fit_field_type(ft)
        nt = fitted.get("native_type")
        if isinstance(nt, str) and len(nt) > SCHEMA_TYPE_MAX:
            fitted["native_type"] = fit_native_type(nt)
            logger.info("Column type longer than %d chars shortened: %s.%s",
                        SCHEMA_TYPE_MAX, fitted.get("field_path"), fitted["native_type"])
        out.append(fitted)
    return out


class CatalogClient:
    """Argus Catalog Server REST API 의 얇은 wrapper. 세션 단위로 토큰을 공유한다."""

    def __init__(self, settings):
        self.base_url = settings.catalog_base_url.rstrip("/")
        self.timeout = settings.catalog_timeout
        self.session = requests.Session()
        # 인증: 요청마다 프로바이더에서 최신(자동 갱신) 토큰을 주입한다. 자격증명이 있으면
        # 로그인+refresh 로 만료를 자동 처리하고, 없으면 정적 ARGUS_CATALOG_TOKEN 을 쓴다.
        from sync.core.auth import BearerAuth, get_token_provider
        self._provider = get_token_provider(settings)
        self.session.auth = BearerAuth(self._provider)
        # 401 이면 토큰 무효화 → 다음 요청에서 재인증.
        self.session.hooks["response"].append(self._on_response)
        logger.info("CatalogClient initialized (auto-refresh auth): base_url=%s", self.base_url)

    def _on_response(self, resp, *args, **kwargs):
        """requests 응답 훅 — 401 이면 캐시 토큰을 무효화해 다음 요청에서 재인증하게 한다."""
        if resp.status_code == 401:
            logger.warning("카탈로그 API 인증 실패(401) — 토큰 무효화 후 재인증 예정: url=%s",
                           resp.url)
            try:
                self._provider.invalidate()
            except Exception:
                pass

    # ----- Datasources -----

    def get_datasources(self) -> list[dict]:
        """카탈로그에 등록된 데이터 소스 목록(``GET /datasources``). HTTP 오류는 예외."""
        res = self.session.get(f"{self.base_url}/datasources", timeout=self.timeout)
        res.raise_for_status()
        return res.json()

    def get_datasource_by_name(self, name: str) -> dict | None:
        """데이터 소스을 ``datasource_id`` → ``name`` → ``type`` 순으로 fallback 조회.

        sync 어댑터들은 ``self.datasource_name = "postgresql"`` 같은 짧은 키를 넘긴다.
        catalog 시드는 보통 ``datasource_id`` 가 UUID 가 섞인 형태(``postgresql-xxx``)
        라 이름·식별자가 한 번에 매칭 안 될 수 있어 ``type`` 까지 본다.
        """
        datasources = self.get_datasources()
        for p in datasources:
            if p.get("datasource_id") == name:
                return p
        for p in datasources:
            if p.get("name") == name:
                return p
        # type fallback 은 해당 type 이 단 하나일 때만 — 여러 개면 어느 행인지 모호하므로
        # 임의로 첫 행을 고르지 않고 None 을 반환한다(설정에 datasource_id 명시 필요).
        by_type = [p for p in datasources if p.get("type") == name]
        if len(by_type) == 1:
            logger.debug("데이터 소스 type fallback 매칭: name=%s datasource_id=%s",
                         name, by_type[0].get("datasource_id"))
            return by_type[0]
        if len(by_type) > 1:
            logger.error(
                "type '%s' 데이터 소스가 %d개 등록되어 있어 자동 선택할 수 없습니다. "
                "설정에 datasource_id 를 지정하세요: %s",
                name, len(by_type), ", ".join(str(p.get("datasource_id")) for p in by_type),
            )
        else:
            logger.warning("카탈로그에서 데이터 소스를 찾지 못함: name=%s (등록 %d건)",
                           name, len(datasources))
        return None

    # ----- Datasets -----

    def list_datasets(
        self,
        datasource: str | None = None,
        page: int = 1,
        page_size: int = 100,
    ) -> dict:
        """데이터셋 목록 한 페이지(``GET /datasets``). 응답은 ``{items, total, ...}`` dict."""
        params: dict = {"page": page, "page_size": page_size}
        if datasource:
            params["datasource"] = datasource
        res = self.session.get(
            f"{self.base_url}/datasets", params=params, timeout=self.timeout
        )
        res.raise_for_status()
        return res.json()

    # ----- Sync runs (작업 진행 보고) -----

    def report_sync_run(self, run_id: int, payload: dict) -> None:
        """수집 작업 진행·결과를 카탈로그 실행 이력에 반영한다(``PATCH /internal/sync-runs/{id}``). HTTP 오류는 예외."""
        res = self.session.patch(
            f"{self.base_url}/internal/sync-runs/{int(run_id)}", json=payload, timeout=self.timeout,
        )
        res.raise_for_status()

    def get_dataset_by_urn(self, urn: str) -> dict | None:
        """URN 으로 데이터셋을 조회한다. 404 면 None, 그 밖의 HTTP 오류는 예외."""
        res = self.session.get(
            # 테이블명에 ``?``·``#``·``%``·공백이 있어도 경로가 깨지지 않게 인코딩(``/`` 는 {urn:path} 가 수용)
            f"{self.base_url}/datasets/urn/{quote(urn, safe='/')}", timeout=self.timeout
        )
        if res.status_code == 404:
            return None
        res.raise_for_status()
        return res.json()

    def create_dataset(self, payload: dict) -> dict:
        """데이터셋을 생성한다(``POST /datasets``).

        properties·schema_fields 는 카탈로그 컬럼 길이 제약에 맞게 축약한 사본으로 보낸다.
        실패 시 응답 본문 앞 600자를 담은 ``requests.HTTPError`` 를 던진다. 수동 데이터셋에 원천 매핑된
        테이블이라 카탈로그가 거절하면(409 ``MANUAL_MAPPED``) :class:`ManualMappedSkipError`.
        """
        # 수집으로 들어온 데이터셋 표시 — 카탈로그의 수집 범위 밖 판정·탐색 건수가 이 표시를 본다.
        # (이 필드를 모르는 이전 카탈로그는 무시한다)
        payload = {**payload, "is_synced": True}
        if "properties" in payload:
            payload = {**payload, "properties": fit_properties(payload["properties"])}
        if "schema_fields" in payload:
            payload = {**payload, "schema_fields": fit_schema_fields(payload["schema_fields"])}
        res = self.session.post(
            f"{self.base_url}/datasets",
            json=payload,
            timeout=self.timeout,
        )
        if not res.ok:
            skip = _manual_mapped_message(res)
            if skip is not None:
                raise ManualMappedSkipError(skip)
            # 디버그 가능하도록 응답 본문을 그대로 노출
            raise requests.HTTPError(
                f"{res.status_code} {res.reason}: {res.text[:600]}",
                response=res,
            )
        return res.json()

    def update_dataset(self, dataset_id: int, payload: dict) -> dict:
        """데이터셋 메타(설명·status 등)를 부분 갱신한다(``PUT /datasets/{id}``).

        수집 표시(``is_synced``)도 함께 보내 이전 버전이 만든(표시 없는) 데이터셋을 바로잡는다."""
        res = self.session.put(
            f"{self.base_url}/datasets/{dataset_id}",
            json={**payload, "is_synced": True},
            timeout=self.timeout,
        )
        if not res.ok:
            raise requests.HTTPError(
                f"{res.status_code} {res.reason}: {res.text[:600]}", response=res,
            )
        return res.json()

    def update_dataset_properties(self, dataset_id: int, properties: list[dict]) -> list[dict]:
        """데이터셋의 datasource-specific properties 를 전체 교체."""
        res = self.session.put(
            f"{self.base_url}/datasets/{dataset_id}/properties",
            json=fit_properties(properties),
            timeout=self.timeout,
        )
        if not res.ok:
            raise requests.HTTPError(
                f"{res.status_code} {res.reason}: {res.text[:600]}", response=res,
            )
        return res.json()

    def update_schema_fields(self, dataset_id: int, fields: list[dict]) -> list[dict]:
        """데이터셋 스키마 필드를 전체 교체한다(``PUT /datasets/{id}/schema``)."""
        res = self.session.put(
            f"{self.base_url}/datasets/{dataset_id}/schema",
            json=fit_schema_fields(fields),
            timeout=self.timeout,
        )
        if not res.ok:
            raise requests.HTTPError(
                f"{res.status_code} {res.reason}: {res.text[:600]}", response=res,
            )
        return res.json()

    def replace_fk_lineage(self, dataset_id: int, entries: list[dict]) -> dict:
        """target dataset 의 ``lineage_source=FK`` lineage 를 통째 교체.

        ``entries`` 의 각 원소: ``{source_urn, columns:[{local, referenced}], description?}``.
        catalog 가 source_urn → dataset_id lookup 후 멱등 upsert. 부모가 아직 catalog 에
        없으면 skip 카운트로 응답한다.
        """
        res = self.session.put(
            f"{self.base_url}/datasets/{dataset_id}/lineage/fk",
            json={"entries": entries},
            timeout=self.timeout,
        )
        if not res.ok:
            raise requests.HTTPError(
                f"{res.status_code} {res.reason}: {res.text[:600]}", response=res,
            )
        return res.json()
