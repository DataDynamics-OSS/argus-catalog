# SPDX-License-Identifier: Apache-2.0
"""Python 소스 분석 결과 데이터 모델."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TableMapping:
    """발견한 테이블 매핑 1건(TSV/JSON 출력 한 행)."""

    project_name: str
    source_file: str
    module_path: str  # Python 모듈 경로(예: "myapp.models")
    class_or_function: str
    python_version: str
    framework: str  # "SQLAlchemy", "Django ORM", "DB-API (psycopg2)" 등
    table_name: str
    access_type: str  # "R", "W", "RW"


@dataclass
class RawMapping:
    """프로젝트 정보로 보강(TableMapping 변환)하기 전의 중간 매핑."""

    table_name: str
    class_or_function: str
    access_type: str  # "R", "W", "RW"
    framework: str = ""
    pattern: str = ""  # 이 매핑을 만든 패턴(__tablename__, Table(), cursor.execute() 등 — merger 중복 판단에 쓰임)


@dataclass
class FileAnalysisResult:
    """Python 파일 하나에서 (분석기 하나가) 찾은 매핑 전체."""

    source_file: str
    module_path: str
    imports: list[str] = field(default_factory=list)
    mappings: list[RawMapping] = field(default_factory=list)


@dataclass
class ProjectInfo:
    """pyproject.toml / setup.py / setup.cfg 에서 읽은 Python 버전 정보."""

    python_version: str = "unknown"


@dataclass
class SqlTableRef:
    """SQL 문자열에서 추출한 테이블 참조."""

    table_name: str
    access_type: str  # "R" 또는 "W"
