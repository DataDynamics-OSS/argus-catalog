# SPDX-License-Identifier: Apache-2.0
"""회귀 테스트 — 실제 패키지 env/build/dist 는 스캔하고, 산출물·가상환경만 건너뛴다."""

from pathlib import Path

from python_source_analyzer.scanner import PythonSourceScanner


def _module(root: Path, rel: str, table: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'import sqlite3\n\n\ndef read(conn):\n    conn.execute("SELECT * FROM {table}")\n')


def _tables(root: Path) -> set[str]:
    return {m.table_name for m in PythonSourceScanner("p", root).scan()}


def test_real_packages_named_env_build_dist_are_scanned(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'app'\n")
    _module(tmp_path, "app/env/settings_repo.py", "env_settings")
    _module(tmp_path, "app/build/job_repo.py", "build_job")
    _module(tmp_path, "app/dist/route_repo.py", "dist_route")
    _module(tmp_path, "app/venv/x_repo.py", "venv_named_pkg")   # 이름만 venv(표식 없음) → 패키지
    assert {"env_settings", "build_job", "dist_route", "venv_named_pkg"} <= _tables(tmp_path)


def test_output_dirs_and_virtualenvs_are_skipped(tmp_path):
    (tmp_path / "setup.py").write_text("")
    _module(tmp_path, "app/repo.py", "real_table")
    # 루트/빌드 파일 옆 산출물
    _module(tmp_path, "build/lib/app/repo.py", "gen_build")
    _module(tmp_path, "dist/app/repo.py", "gen_dist")
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "pyproject.toml").write_text("")
    _module(tmp_path, "svc/build/lib/repo.py", "gen_svc_build")
    # 이름과 무관한 가상환경(pyvenv.cfg / 구 virtualenv bin/activate / conda)
    (tmp_path / "myenv").mkdir()
    (tmp_path / "myenv" / "pyvenv.cfg").write_text("home = /usr/bin\n")
    _module(tmp_path, "myenv/lib/python3.12/site-packages/pkg/repo.py", "gen_venv")
    _module(tmp_path, "oldenv/bin/activate", "x")
    _module(tmp_path, "oldenv/lib/pkg/repo.py", "gen_oldenv")
    (tmp_path / "condaenv" / "conda-meta").mkdir(parents=True)
    _module(tmp_path, "condaenv/lib/pkg/repo.py", "gen_conda")
    # 항상 건너뛰는 디렉터리
    _module(tmp_path, ".venv/lib/repo.py", "gen_dotvenv")
    _module(tmp_path, ".tox/py312/repo.py", "gen_tox")
    _module(tmp_path, "app.egg-info/repo.py", "gen_egg")
    _module(tmp_path, "node_modules/x/repo.py", "gen_node")
    assert _tables(tmp_path) == {"real_table"}
