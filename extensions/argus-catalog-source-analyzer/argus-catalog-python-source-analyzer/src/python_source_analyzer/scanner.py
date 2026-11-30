# SPDX-License-Identifier: Apache-2.0
"""Python 소스 분석 최상위 오케스트레이터.

.py 파일마다 SQLAlchemy·Django·DB-API 분석기(AST + 정규식)를 돌려 병합하고, 프로젝트 정보(Python 버전)로
보강해 ``TableMapping`` 목록을 만든다.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from python_source_analyzer.dbapi_analyzer.ast_analyzer import DbApiAstAnalyzer
from python_source_analyzer.dbapi_analyzer.regex_analyzer import DbApiRegexAnalyzer
from python_source_analyzer.django_analyzer.ast_analyzer import DjangoAstAnalyzer
from python_source_analyzer.django_analyzer.regex_analyzer import DjangoRegexAnalyzer
from python_source_analyzer.merger import ResultMerger
from python_source_analyzer.models import FileAnalysisResult, ProjectInfo, RawMapping, TableMapping
from python_source_analyzer.project_detector import ProjectDetector
from python_source_analyzer.sqlalchemy_analyzer.ast_analyzer import SqlAlchemyAstAnalyzer
from python_source_analyzer.sqlalchemy_analyzer.regex_analyzer import SqlAlchemyRegexAnalyzer

logger = logging.getLogger(__name__)

# 위치와 무관하게 항상 건너뛰는 디렉터리. 점(.)으로 시작하는 디렉터리(.git/.svn/.tox/.venv/
# .mypy_cache/.pytest_cache/.eggs 등)와 ``*.egg-info`` 도 항상 건너뛴다.
_ALWAYS_SKIP_DIRS = {"__pycache__", "node_modules", "site-packages"}

# 빌드 산출물 디렉터리 이름. 이름만으로 판단하면 ``app/build`` 같은 실제 패키지까지 빠지므로,
# 프로젝트 루트 바로 아래이거나 빌드 파일(_BUILD_MARKERS)과 같은 디렉터리에 있을 때만 건너뛴다.
_BUILD_OUTPUT_DIRS = {"build", "dist"}
_BUILD_MARKERS = ("setup.py", "setup.cfg", "pyproject.toml")

# 가상환경 표식 — 이름(venv/env 등)이 아니라 내용으로 판별해 ``env`` 같은 실제 패키지를 보존한다.
#   pyvenv.cfg(venv·virtualenv 20+), bin/activate·Scripts/activate(구 virtualenv), conda-meta(conda)
_VENV_MARKERS = ("pyvenv.cfg", "bin/activate", "Scripts/activate", "conda-meta")


class PythonSourceScanner:
    """Python 프로젝트 디렉터리 스캔을 조율한다. ``scan()`` 을 호출해 결과를 얻는다."""

    def __init__(self, project_name: str, source_directory: str | Path) -> None:
        self.project_name = project_name
        self.source_directory = Path(source_directory).resolve()
        self.project_detector = ProjectDetector()
        self.merger = ResultMerger()
        # SQLAlchemy
        self.sa_ast = SqlAlchemyAstAnalyzer()
        self.sa_regex = SqlAlchemyRegexAnalyzer()
        # Django
        self.dj_ast = DjangoAstAnalyzer()
        self.dj_regex = DjangoRegexAnalyzer()
        # DB-API
        self.dbapi_ast = DbApiAstAnalyzer()
        self.dbapi_regex = DbApiRegexAnalyzer()

    def scan(self) -> list[TableMapping]:
        """모든 .py 파일을 분석해 TableMapping 목록을 반환한다(디렉터리가 없거나 .py 가 없으면 빈 목록)."""
        if not self.source_directory.is_dir():
            logger.error("Directory not found: %s", self.source_directory)
            return []

        project_info = self.project_detector.detect(self.source_directory)
        logger.info("Project info: Python %s", project_info.python_version)

        py_files = self._find_python_files()
        if not py_files:
            logger.info("No Python files found in %s", self.source_directory)
            return []

        all_mappings: list[TableMapping] = []
        parse_warnings = 0

        for py_file in py_files:
            source_code = self._read_file(py_file)
            if source_code is None:
                continue

            relative_path = str(py_file.relative_to(self.source_directory))
            module_path = self._to_module_path(py_file)

            # 모든 프레임워크 분석기 실행(AST + 정규식 → 병합)
            results: list[FileAnalysisResult] = []

            for ast_analyzer, regex_analyzer in [
                (self.sa_ast, self.sa_regex),
                (self.dj_ast, self.dj_regex),
                (self.dbapi_ast, self.dbapi_regex),
            ]:
                ast_result = ast_analyzer.analyze(source_code, relative_path)
                regex_result = regex_analyzer.analyze(source_code, relative_path)
                if ast_result is None and regex_result.mappings:
                    parse_warnings += 1
                merged = self.merger.merge(ast_result, regex_result)
                if merged.mappings:
                    results.append(merged)

            logger.debug("파일 분석: file=%s frameworks=%d mappings=%d",
                         relative_path, len(results), sum(len(r.mappings) for r in results))

            # 보강 후 수집
            for result in results:
                result.module_path = result.module_path or module_path
                for raw in result.mappings:
                    all_mappings.append(self._enrich(raw, result, project_info))

        logger.info(
            "Analyzed %d Python files. Found %d table mappings. %d parse warnings.",
            len(py_files), len(all_mappings), parse_warnings,
        )
        return all_mappings

    def _find_python_files(self) -> list[Path]:
        """스캔 디렉터리의 .py 파일을 재귀로 찾는다(제외 디렉터리는 들어가지 않음). 정렬된 목록."""
        files: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(self.source_directory):
            current = Path(dirpath)
            # 건너뛸 디렉터리는 하위 탐색 자체를 하지 않는다(dirnames 를 제자리 수정).
            dirnames[:] = sorted(d for d in dirnames if not self._is_skipped_dir(current, d))
            files.extend(current / f for f in filenames if f.endswith(".py"))
        return sorted(files)

    def _is_skipped_dir(self, parent: Path, name: str) -> bool:
        """``parent/name`` 디렉터리를 스캔에서 제외할지 판단한다(제외 시 debug 로그)."""
        path = parent / name
        if name.startswith(".") or name in _ALWAYS_SKIP_DIRS or name.endswith(".egg-info"):
            reason = "VCS/캐시/메타데이터 디렉터리"
        elif any((path / m).exists() for m in _VENV_MARKERS):
            reason = "가상환경"
        elif name in _BUILD_OUTPUT_DIRS and (
            parent == self.source_directory
            or any((parent / m).is_file() for m in _BUILD_MARKERS)
        ):
            reason = "빌드 산출물 디렉터리"
        else:
            return False
        logger.debug("Skip dir (%s): %s", reason, path)
        return True

    def _read_file(self, path: Path) -> str | None:
        """파일을 읽는다(utf-8 → latin-1 순 인코딩 폴백). 읽기 실패 시 None(경고 로그)."""
        for encoding in ("utf-8", "latin-1"):
            try:
                return path.read_text(encoding=encoding)
            except UnicodeDecodeError:
                continue
            except OSError as e:
                logger.warning("Cannot read %s: %s", path, e)
                return None
        return None

    def _to_module_path(self, py_file: Path) -> str:
        """파일 경로 → Python 모듈 경로(``pkg/mod.py`` → ``pkg.mod``, ``pkg/__init__.py`` → ``pkg``)."""
        relative = py_file.relative_to(self.source_directory)
        parts = list(relative.parts)
        if parts and parts[-1] == "__init__.py":
            parts = parts[:-1]
        elif parts:
            parts[-1] = parts[-1].removesuffix(".py")
        return ".".join(parts)

    def _enrich(
        self, raw: RawMapping, result: FileAnalysisResult, info: ProjectInfo,
    ) -> TableMapping:
        """RawMapping 에 프로젝트 정보를 붙여 TableMapping 을 만든다."""
        return TableMapping(
            project_name=self.project_name,
            source_file=result.source_file,
            module_path=result.module_path,
            class_or_function=raw.class_or_function,
            python_version=info.python_version,
            framework=raw.framework,
            table_name=raw.table_name,
            access_type=raw.access_type,
        )
