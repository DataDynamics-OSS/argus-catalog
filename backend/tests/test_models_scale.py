# SPDX-License-Identifier: Apache-2.0
# ruff: noqa: F811, N803 — 픽스처를 가져와 같은 이름 인자로 받는다 · 가짜 S3 는 boto3 인자 이름을 그대로 쓴다
"""MLflow 모델 · OCI 허브 성능 결함 회귀 테스트 (DEF-MDL-001 ~ 004).

- 다운로드 수: 모델 행의 ``download_count`` 를 원자적으로 올리고 ``updated_at`` 은 그대로 둔다. pull 은 버전당 1회.
- 모델 목록: 필터 · 정렬 · 페이징을 SQL 에서, 모델 수와 무관한 쿼리 수.
- 업로드 · 매니페스트: 스트리밍 해시 · 동시 확인, S3 클라이언트 · 버킷 확인 재사용.
- 가져오기: 진행 표시가 살아 있는 importing 은 정리하지 않음, HF 가져오기 동시 실행 제한.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import io
from contextlib import asynccontextmanager
from unittest import mock

import pytest
from sqlalchemy import event, func, select, update

import app.models.models as mm
import app.oci_hub.models as om
from app.core import s3 as s3mod
from app.models import model_store
from app.models.download_log import log_download
from app.oci_hub import service as oci_service
from app.oci_hub.download_log import log_oci_download
from tests.test_mlflow_models import (  # noqa: F401 — 픽스처 재사용
    ADMIN,
    _create,
    _new_version,
    _no_real_storage_delete,
    api,
    data_dir,
)

OLD = dt.datetime(2020, 1, 1, tzinfo=dt.timezone.utc)


def _naive(ts):
    return ts.replace(tzinfo=None) if ts and ts.tzinfo else ts


async def _backdate_model(api, name: str) -> None:
    async with api.factory() as db:
        await db.execute(update(mm.RegisteredModel).where(mm.RegisteredModel.name == name).values(updated_at=OLD))
        await db.commit()


# ---------------------------------------------------------------------------
# DEF-MDL-001 · 003 — 다운로드 수
# ---------------------------------------------------------------------------


async def test_mlflow_download_counter_keeps_updated_at(api, monkeypatch):
    from app.models import download_log

    # SQLite 의 date_trunc 대용은 문자열을 돌려줘 시간별 차트를 만들 수 없다 — 차트는 검증 대상이 아니다
    monkeypatch.setattr(download_log, "get_hourly_download", mock.AsyncMock(return_value=[]))
    await _create(api, "argus.it.dl")
    await _backdate_model(api, "argus.it.dl")
    async with api.factory() as db:
        for _ in range(3):
            await log_download(db, "argus.it.dl", 1, "load")
        await log_download(db, "argus.it.none", 1, "load")  # 없는 모델 — 로그만, 오류 없음
    async with api.factory() as db:
        m = (await db.execute(select(mm.RegisteredModel).where(mm.RegisteredModel.name == "argus.it.dl"))).scalar_one()
        assert m.download_count == 3
        assert _naive(m.updated_at) == _naive(OLD)  # 다운로드는 수정 시각을 바꾸지 않는다

    api.as_(ADMIN)
    assert (await api.req("GET", "/models/argus.it.dl/detail")).json()["download_count"] == 3
    items = (await api.req("GET", "/models")).json()["items"]
    assert [(i["name"], i["download_count"]) for i in items] == [("argus.it.dl", 3)]
    stats = (await api.req("GET", "/models/stats")).json()
    assert stats["total_download"] == 3 and stats["download_by_model"] == {"argus.it.dl": 3}
    assert (await api.req("GET", "/models/argus.it.dl/download")).json()["total_download"] == 3


async def test_pull_counts_once_per_version_and_single_file_not_counted(api, monkeypatch):
    await _create(api, "argus.it.pull")

    async def urls(name, version, bucket=None):
        return {f"f{i}.bin": f"http://s3/{name}/v{version}/f{i}.bin" for i in range(5)}

    async def one(name, version, filename, bucket=None):
        return {"url": f"http://s3/{filename}", "key": filename, "expires_in": 60}

    monkeypatch.setattr(model_store, "generate_download_urls", urls)
    monkeypatch.setattr(model_store, "generate_download_url", one)
    api.as_(ADMIN)
    r = await api.req("GET", "/model-store/argus.it.pull/versions/1/download-urls")
    assert r.status_code == 200 and len(r.json()["files"]) == 5
    r = await api.req("GET", "/model-store/argus.it.pull/versions/1/download-url", params={"filename": "f0.bin"})
    assert r.status_code == 200
    async with api.factory() as db:
        logs = (await db.execute(select(mm.ModelDownloadLog.download_type))).scalars().all()
        oci_logs = (await db.execute(select(func.count()).select_from(om.OciModelDownloadLog))).scalar()
    assert logs == ["pull"] and oci_logs == 0
    assert (await api.req("GET", "/models/argus.it.pull/detail")).json()["download_count"] == 1


async def test_oci_download_counter_keeps_updated_at(api):
    async with api.factory() as db:
        db.add(om.OciModel(name="oci-m", updated_at=OLD))
        await db.commit()
    async with api.factory() as db:
        assert await log_oci_download(db, "oci-m", 1, "pull") is True
        assert await log_oci_download(db, "oci-m", 1, "pull") is True
        assert await log_oci_download(db, "not-oci", 1, "pull") is False
    async with api.factory() as db:
        m = (await db.execute(select(om.OciModel).where(om.OciModel.name == "oci-m"))).scalar_one()
        n_logs = (await db.execute(select(func.count()).select_from(om.OciModelDownloadLog))).scalar()
    assert m.download_count == 2 and n_logs == 2
    assert _naive(m.updated_at) == _naive(OLD)


# ---------------------------------------------------------------------------
# DEF-MDL-001 — 목록을 SQL 에서 거르고 자르기
# ---------------------------------------------------------------------------


async def _seed_models(api, n: int) -> None:
    """모델 n개 — 짝수는 sklearn/py3.12(최신 버전 READY), 홀수는 pytorch/py3.11(최신 버전 PENDING)."""
    async with api.factory() as db:
        for i in range(n):
            m = mm.RegisteredModel(name=f"argus.it.m{i:03d}", urn=f"argus.it.m{i:03d}.PROD.model",
                                   max_version_number=2, status="active",
                                   updated_at=OLD + dt.timedelta(minutes=i), download_count=i)
            db.add(m)
            await db.flush()
            even = i % 2 == 0
            v1 = mm.ModelVersion(model_id=m.id, version=1, status="READY", artifact_size=10)
            v2 = mm.ModelVersion(model_id=m.id, version=2, status="READY" if even else "PENDING_REGISTRATION",
                                 artifact_size=20 + i, stage="PRODUCTION" if i == 2 else "NONE")
            db.add_all([v1, v2])
            await db.flush()
            # 옛 버전 메타는 반대 flavor — 최신(v2) 기준으로 걸러야 한다
            db.add(mm.CatalogModel(model_version_id=v1.id, model_name=m.name, version=1,
                                   flavor="pytorch" if even else "sklearn", python_version="3.10"))
            db.add(mm.CatalogModel(model_version_id=v2.id, model_name=m.name, version=2,
                                   flavor=None if even else "pytorch", sklearn_version="1.5.2" if even else None,
                                   python_version="3.12" if even else "3.11"))
        await db.commit()


async def test_list_filters_and_pages_in_sql(api):
    await _seed_models(api, 9)
    api.as_(ADMIN)
    body = (await api.req("GET", "/models", params={"flavor": "sklearn", "page_size": 2, "page": 2})).json()
    assert body["total"] == 5  # m000 m002 m004 m006 m008 (sklearn_version 으로 본 sklearn)
    assert [i["name"] for i in body["items"]] == ["argus.it.m004", "argus.it.m002"]  # 수정순(최근 먼저)
    item = body["items"][1]
    assert item["latest_version_status"] == "READY" and item["python_version"] == "3.12"
    assert item["framework"] == "sklearn 1.5.2" and item["download_count"] == 2 and item["production_version"] == 2
    assert item["model_size_bytes"] == 22  # MLmodel 크기가 없으면 최신 버전 아티팩트 크기

    body = (await api.req("GET", "/models", params={"status": "PENDING_REGISTRATION"})).json()
    assert body["total"] == 4 and all(i["flavor"] == "pytorch" for i in body["items"])
    body = (await api.req("GET", "/models", params={"python_version": "3.10"})).json()
    assert body["total"] == 0  # 옛 버전 메타는 보지 않는다
    body = (await api.req("GET", "/models", params={"search": "m00", "page_size": 3})).json()
    assert body["total"] == 9 and [i["name"] for i in body["items"]] == [
        "argus.it.m008", "argus.it.m007", "argus.it.m006"]


async def test_list_query_count_is_independent_of_model_count(api):
    await _seed_models(api, 30)
    engine = None
    async with api.factory() as db:
        engine = db.bind
    statements: list[str] = []

    def _count(_conn, _cursor, statement, *_a):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _count)
    try:
        api.as_(ADMIN)
        r = await api.req("GET", "/models", params={"flavor": "pytorch", "page_size": 5})
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _count)
    assert r.status_code == 200 and r.json()["total"] == 15 and len(r.json()["items"]) == 5
    # 개수 · 페이지 · 운영 버전 — 모델 수와 무관(예전에는 모델마다 2개)
    assert len(statements) <= 4, statements
    assert not any("catalog_model_download_log" in s for s in statements)


# ---------------------------------------------------------------------------
# DEF-MDL-002 — 스트리밍 업로드 · 매니페스트 · S3 클라이언트 재사용
# ---------------------------------------------------------------------------


async def test_upload_fileobj_streams_and_hashes(monkeypatch):
    data = b"abc" * 1_000_000  # 3 MB
    uploaded = {}

    class _S3:
        async def upload_fileobj(self, reader, bucket, key, ExtraArgs=None, Config=None):
            chunks = []
            while chunk := await reader.read(1024 * 1024):  # 비동기 read(스레드) 로 조각씩
                chunks.append(chunk)
            uploaded.update(key=key, body=b"".join(chunks), meta=ExtraArgs["Metadata"], chunks=len(chunks))

    @asynccontextmanager
    async def client():
        yield _S3()

    async def no_bucket(*_a, **_kw):
        return None

    monkeypatch.setattr(model_store, "get_s3_client", client)
    monkeypatch.setattr(model_store, "ensure_bucket", no_bucket)
    res = await model_store.upload_fileobj("m", 1, "w/model.bin", io.BytesIO(data), bucket="b")
    sha = hashlib.sha256(data).hexdigest()
    assert res == {"key": "m/v1/w/model.bin", "size": len(data), "sha256": sha}
    assert uploaded["body"] == data and uploaded["meta"] == {"sha256": sha} and uploaded["chunks"] == 3
    with pytest.raises(ValueError):
        await model_store.upload_fileobj("m", 1, "../x", io.BytesIO(b"x"), bucket="b")


async def test_generate_manifest_heads_concurrently_and_hashes_missing(monkeypatch):
    blobs = {f"m/v1/f{i}.bin": bytes([i]) * 1000 for i in range(6)}
    blobs["m/v1/config.json"] = b"{}"
    state = {"active": 0, "peak": 0, "puts": []}

    class _Body:
        def __init__(self, data):
            self.data = data

        async def iter_chunks(self, size):
            for i in range(0, len(self.data), 300):
                yield self.data[i:i + 300]

    class _S3:
        async def list_objects_v2(self, **kw):
            return {"Contents": [{"Key": k, "Size": len(v)} for k, v in blobs.items()] + [{"Key": "m/v1/manifest.json"}]}

        async def head_object(self, Bucket, Key):
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            await asyncio.sleep(0.01)
            state["active"] -= 1
            # 짝수 파일만 업로드 때 해시를 남겼다(presigned 업로드는 메타데이터 없음)
            n = Key.rsplit("f", 1)[-1].split(".")[0]
            if n.isdigit() and int(n) % 2 == 0:
                return {"Metadata": {"sha256": hashlib.sha256(blobs[Key]).hexdigest()}}
            return {"Metadata": {}}

        async def get_object(self, Bucket, Key):
            return {"Body": _Body(blobs[Key])}

        async def put_object(self, **kw):
            state["puts"].append(kw["Key"])

    @asynccontextmanager
    async def client():
        yield _S3()

    monkeypatch.setattr(model_store, "get_s3_client", client)
    manifest = await model_store.generate_manifest("m", 1, bucket="b")
    titles = [layer["annotations"]["org.opencontainers.image.title"] for layer in manifest["layers"]]
    assert titles == [k[len("m/v1/"):] for k in blobs]  # 목록 순서 유지, manifest.json 제외
    for layer in manifest["layers"]:
        key = "m/v1/" + layer["annotations"]["org.opencontainers.image.title"]
        assert layer["digest"] == "sha256:" + hashlib.sha256(blobs[key]).hexdigest()
    assert manifest["config"]["digest"] == "sha256:" + hashlib.sha256(b"{}").hexdigest()
    assert state["peak"] > 1  # 객체 확인을 동시에
    assert state["puts"] == ["m/v1/manifest.json"]


class _FakeClient:
    def __init__(self, log):
        self.log = log

    async def generate_presigned_url(self, method, Params, ExpiresIn):
        return f"http://s3/{Params['Bucket']}/{Params['Key']}"

    async def head_bucket(self, Bucket):
        self.log.append(("head", Bucket))


class _FakeSession:
    def __init__(self):
        self.created: list[str] = []
        self.closed = 0
        self.log: list = []

    def client(self, _svc, endpoint_url=None, **_kw):
        sess = self

        class _Cm:
            async def __aenter__(self):
                sess.created.append(endpoint_url)
                return _FakeClient(sess.log)

            async def __aexit__(self, *_a):
                sess.closed += 1

        return _Cm()


@pytest.fixture
def fake_s3_session(monkeypatch):
    fake = _FakeSession()
    monkeypatch.setattr(s3mod, "_get_session", lambda: fake)
    monkeypatch.setattr(s3mod, "_clients", {})
    monkeypatch.setattr(s3mod, "_client_locks", {})
    monkeypatch.setattr(s3mod, "_known_buckets", set())
    return fake


async def test_s3_clients_are_reused(fake_s3_session, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "os_endpoint", "http://minio:9000")
    monkeypatch.setattr(settings, "os_public_endpoint", "")
    urls = await asyncio.gather(*(s3mod.presigned_url("get_object", "b", f"k{i}", 60) for i in range(20)))
    assert len(set(urls)) == 20
    async with s3mod.get_s3_client():
        pass
    assert fake_s3_session.created == ["http://minio:9000"]  # 서명 · 일반 호출 모두 같은 주소 → 하나

    # 외부용 주소가 따로 있으면 서명용 클라이언트가 하나 더, 접속 설정이 바뀌면 예전 것을 닫고 새로
    monkeypatch.setattr(settings, "os_public_endpoint", "https://models.example.com")
    await s3mod.presigned_url("get_object", "b", "k", 60)
    await s3mod.presigned_url("get_object", "b", "k", 60)
    assert fake_s3_session.created == ["http://minio:9000", "https://models.example.com"]
    monkeypatch.setattr(settings, "os_secret_key", "rotated")
    async with s3mod.get_s3_client():
        pass
    assert len(fake_s3_session.created) == 3 and fake_s3_session.closed == 1
    await s3mod.close_s3_clients()
    assert fake_s3_session.closed == 3 and s3mod._clients == {}


async def test_ensure_bucket_is_cached_except_strict(fake_s3_session):
    await s3mod.ensure_bucket("b")
    await s3mod.ensure_bucket("b")
    assert fake_s3_session.log == [("head", "b")]
    await s3mod.ensure_bucket("b", strict=True)  # 업로드 URL 발급은 매번 저장소에 닿는지 확인
    assert fake_s3_session.log == [("head", "b"), ("head", "b")]
    await s3mod.close_s3_clients()


# ---------------------------------------------------------------------------
# DEF-MDL-004 — 끊긴 가져오기만 정리 · 동시 가져오기 제한
# ---------------------------------------------------------------------------


async def test_stale_import_cleanup_spares_live_imports(api, monkeypatch):
    monkeypatch.setattr(oci_service, "_check_hf_repo", mock.AsyncMock())
    monkeypatch.setattr(oci_service, "_run_hf_import", mock.AsyncMock())
    async with api.factory() as db:
        await oci_service.start_hf_import(db, hf_model_id="org/m", created_by="admin")
        # 다른 프로세스가 진행 중(진행 표시 살아 있음) — 기동 정리 · 새 가져오기 모두 건드리지 않음
        assert await oci_service.fail_stale_imports(db) == 0
        with pytest.raises(oci_service.OciConflictError):
            await oci_service.start_hf_import(db, hf_model_id="org/m", created_by="admin")
    await asyncio.sleep(0)
    async with api.factory() as db:
        # 진행 표시가 멈춘(프로세스가 죽은) 가져오기 → 새 가져오기가 먼저 정리하고 진행
        await db.execute(update(om.OciModelVersion).values(updated_at=OLD, created_at=OLD))
        await db.commit()
        r = await oci_service.start_hf_import(db, hf_model_id="org/m", created_by="admin")
        assert r.version == 2
        rows = (await db.execute(select(om.OciModelVersion.version, om.OciModelVersion.status)
                                 .order_by(om.OciModelVersion.version))).all()
    assert [tuple(x) for x in rows] == [(1, "failed"), (2, "importing")]
    await asyncio.sleep(0)


async def test_import_heartbeat_touches_updated_at(api, monkeypatch):
    from app.core import database

    monkeypatch.setattr(database, "async_session", api.factory)
    monkeypatch.setattr(oci_service, "IMPORT_HEARTBEAT_SECONDS", 0.01)
    async with api.factory() as db:
        m = om.OciModel(name="hb")
        db.add(m)
        await db.flush()
        db.add(om.OciModelVersion(model_id=m.id, version=1, status="importing", updated_at=OLD, created_at=OLD))
        await db.commit()
        mid = m.id
    task = asyncio.create_task(oci_service._import_heartbeat(mid, 1))
    await asyncio.sleep(0.2)
    task.cancel()
    async with api.factory() as db:
        assert await oci_service.fail_stale_imports(db) == 0  # 갱신됐으므로 끊긴 것으로 보지 않는다
        v = (await db.execute(select(om.OciModelVersion))).scalar_one()
    assert _naive(v.updated_at) > _naive(OLD)


async def test_hf_imports_are_bounded(monkeypatch):
    state = {"active": 0, "peak": 0}

    async def fake_import(*_a, **_kw):
        state["active"] += 1
        state["peak"] = max(state["peak"], state["active"])
        await asyncio.sleep(0.02)
        state["active"] -= 1
        return {}

    monkeypatch.setattr(model_store, "_hf_import_slots", asyncio.Semaphore(model_store.HF_IMPORT_CONCURRENCY))
    monkeypatch.setattr(model_store, "_import_from_huggingface", fake_import)
    await asyncio.gather(*(model_store.import_from_huggingface(f"o/m{i}", f"m{i}", 1) for i in range(6)))
    assert state["peak"] == model_store.HF_IMPORT_CONCURRENCY == 2


async def test_mlflow_hf_import_releases_session_before_download(api, monkeypatch):
    """요청 안의 HF 반입은 모델 · 버전 행을 커밋한 뒤 세션을 닫고 내려받는다(연결을 붙잡지 않음)."""
    from app.oci_hub import service as oci

    monkeypatch.setattr(oci, "_check_hf_repo", mock.AsyncMock())
    seen = {}

    async def fake_import(**kw):
        # 내려받는 동안 다른 세션에서 PENDING 버전이 보인다(커밋됨)
        async with api.factory() as db:
            seen["status"] = (await db.execute(select(mm.ModelVersion.status))).scalar_one()
        return {"file_count": 1, "total_size": 3, "manifest": {"layers": []}}

    monkeypatch.setattr(model_store, "import_from_huggingface", fake_import)
    from sqlalchemy.ext.asyncio import AsyncSession

    closes = []
    orig_close = AsyncSession.close

    async def spy_close(self):
        closes.append(seen.get("status"))
        return await orig_close(self)

    monkeypatch.setattr(AsyncSession, "close", spy_close)
    r = await api.as_(ADMIN).req("POST", "/model-store/import/huggingface",
                                 json={"hf_model_id": "org/m", "model_name": "argus.it.hf"})
    assert r.status_code == 200, r.text
    assert seen["status"] == "PENDING_REGISTRATION"
    assert closes and closes[0] is None  # 내려받기 전에 세션을 닫았다
    async with api.factory() as db:
        assert (await db.execute(select(mm.ModelVersion.status))).scalar_one() == "READY"


async def test_upload_endpoint_streams_request_file(api, monkeypatch):
    """``POST .../upload`` 는 받은 임시 파일을 그대로 스트리밍한다(내용을 bytes 로 읽던 예전 경로를 쓰지 않음)."""
    got = {}

    class _S3:
        async def upload_fileobj(self, reader, bucket, key, ExtraArgs=None, Config=None):
            buf = bytearray()
            while chunk := await reader.read(65536):
                buf += chunk
            got.update(key=key, size=len(buf), sha=ExtraArgs["Metadata"]["sha256"])

    @asynccontextmanager
    async def client():
        yield _S3()

    async def no_bucket(*_a, **_kw):
        return None

    monkeypatch.setattr(model_store, "get_s3_client", client)
    monkeypatch.setattr(model_store, "ensure_bucket", no_bucket)
    monkeypatch.setattr(model_store, "upload_file", None)
    await _create(api, "argus.it.up")
    data = b"\x01" * 3_000_000
    r = await api.as_(ADMIN).req("POST", "/model-store/argus.it.up/versions/1/upload",
                                 files={"file": ("weights/model.bin", data)})
    assert r.status_code == 200, r.text
    assert r.json() == {"key": "argus.it.up/v1/weights/model.bin", "size": len(data),
                        "sha256": hashlib.sha256(data).hexdigest()}
    assert got["size"] == len(data) and got["key"] == "argus.it.up/v1/weights/model.bin"
