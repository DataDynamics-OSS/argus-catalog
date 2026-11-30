# SPDX-License-Identifier: Apache-2.0
"""파일 시스템 관리자 성능 결함 회귀 테스트 (DEF-DSRC-002, 임시 data_dir).

- 업로드는 조각씩 디스크에 쓰고(임시 파일 → 이름 바꾸기), 덮어쓰면 기존 권한 유지
- parquet 미리보기는 앞쪽 행만 읽고 total_rows 는 메타데이터 값
- docx·pptx 미리보기 크기 상한 → 413
- 디렉터리 목록·삭제는 스레드에서 같은 결과

실행:
    cd backend
    pytest tests/test_filesystem_scale.py
"""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.core.auth import TokenUser, get_current_user
from app.core.config import settings
from app.core.database import get_session
from app.filesystemmgr import service
from app.filesystemmgr.router import router as fs_router

ADMIN = TokenUser(sub="1", username="admin", roles=[settings.auth_keycloak_admin_role])


@pytest.fixture
def data_dir(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    monkeypatch.setattr(settings, "data_dir", d)
    return d


@pytest.fixture
async def client(data_dir):
    app = FastAPI()
    app.include_router(fs_router, prefix="/api/v1")

    async def _user():
        return ADMIN

    async def _session():
        yield None  # 관리자는 조회 범위 검사에서 DB 를 쓰지 않는다

    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_session] = _session
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_upload_streams_in_chunks(client, data_dir, monkeypatch):
    monkeypatch.setattr(service, "UPLOAD_CHUNK_BYTES", 1000)
    payload = os.urandom(10_500)
    r = await client.post("/api/v1/filesystem/upload", params={"path": "/"}, files={"file": ("big.bin", payload)})
    assert r.status_code == 200, r.text
    assert r.json() == {"path": "/big.bin", "size": len(payload)}
    assert (data_dir / "big.bin").read_bytes() == payload
    assert not [p for p in data_dir.iterdir() if p.name.startswith(".upload-")]  # 임시 파일 남지 않음


async def test_upload_overwrite_keeps_mode(client, data_dir):
    target = data_dir / "a.txt"
    target.write_bytes(b"old")
    target.chmod(0o640)
    r = await client.post("/api/v1/filesystem/upload", params={"path": "/"}, files={"file": ("a.txt", b"new")})
    assert r.status_code == 200, r.text
    assert target.read_bytes() == b"new"
    assert (target.stat().st_mode & 0o777) == 0o640


async def test_upload_failure_leaves_no_partial_file(data_dir):
    class Broken:
        def __init__(self):
            self.n = 0

        async def read(self, size):
            self.n += 1
            if self.n > 2:
                raise OSError("연결 끊김")
            return b"x" * 10

    with pytest.raises(OSError):
        await service.save_uploaded_stream("/", "p.bin", Broken())
    assert list(data_dir.iterdir()) == []


async def test_parquet_preview_reads_first_rows(client, data_dir):
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = pa.table({"i": list(range(5000)), "s": [f"v{i}" for i in range(5000)]})
    pq.write_table(table, data_dir / "t.parquet", row_group_size=700)
    r = await client.get("/api/v1/filesystem/preview", params={"path": "/t.parquet", "max_rows": 1500})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 5000 and body["columns"] == ["i", "s"]
    assert len(body["rows"]) == 1500
    assert body["rows"][0] == [0, "v0"] and body["rows"][-1] == [1499, "v1499"]

    r = await client.get("/api/v1/filesystem/preview", params={"path": "/none.parquet"})
    assert r.status_code == 404


async def test_document_preview_size_cap(client, data_dir, monkeypatch):
    monkeypatch.setattr(service, "MAX_DOCUMENT_PREVIEW_BYTES", 100)
    (data_dir / "big.docx").write_bytes(b"x" * 200)
    (data_dir / "big.pptx").write_bytes(b"x" * 200)
    for name in ("big.docx", "big.pptx"):
        r = await client.get("/api/v1/filesystem/preview", params={"path": f"/{name}"})
        assert r.status_code == 413, r.text
        assert "너무 커서" in r.json()["detail"]


async def test_list_and_delete_in_thread(client, data_dir):
    (data_dir / "d").mkdir()
    (data_dir / "d" / "x.txt").write_text("x")
    (data_dir / "f.txt").write_text("f")
    r = await client.get("/api/v1/filesystem/list", params={"path": "/"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [f["name"] for f in body["folders"]] == ["d"]
    assert [f["name"] for f in body["files"]] == ["f.txt"]
    assert body["files"][0]["owner"]

    res = await service.delete_paths(["/d", "/f.txt", "/none"])
    assert res.deleted == ["/d", "/f.txt"] and len(res.errors) == 1
    assert list(data_dir.iterdir()) == []
