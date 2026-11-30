# SPDX-License-Identifier: Apache-2.0
"""Java 소스 분석 결과 데이터 모델."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class AccessType(Enum):
    """DB 접근 유형(R=읽기, W=쓰기, RW=읽기·쓰기)."""

    R = "R"
    W = "W"
    RW = "RW"


@dataclass
class TableMapping:
    """발견한 테이블 매핑 1건(TSV/JSON 출력 한 행).

    Java 소스 또는 MyBatis XML 한 곳의 테이블 참조 하나를 빌드 정보와 함께 나타낸다.
    """

    project_name: str
    source_file: str
    package_name: str
    class_or_method: str
    java_version: str
    java_ee_version: str
    framework: str
    table_name: str
    access_type: str  # "R", "W", "RW"


@dataclass
class RawMapping:
    """빌드/프로젝트 정보로 보강(TableMapping 변환)하기 전의 중간 매핑."""

    table_name: str
    class_or_method: str
    access_type: str  # "R", "W", "RW"
    framework: str = ""
    annotation: str = ""  # 이 매핑을 만든 어노테이션/패턴(@Table, createQuery, <select> 등)
    # JPQL/HQL 에서 나온 이름 — 테이블이 아니라 엔티티 이름이다. 스캐너가 프로젝트 전체에서 발견한
    # 엔티티(FileAnalysisResult.entities)로 실제 테이블 이름으로 바꾼다(jpa.merger.resolve_entity_refs).
    entity_ref: bool = False


@dataclass
class FileAnalysisResult:
    """파일 하나(Java 또는 MyBatis XML)에서 찾은 매핑 전체."""

    source_file: str
    package_name: str
    imports: list[str] = field(default_factory=list)
    mappings: list[RawMapping] = field(default_factory=list)
    # 이 파일에서 선언된 JPA 엔티티: 엔티티 이름(@Entity(name) 또는 클래스명) → 테이블 이름
    entities: dict[str, str] = field(default_factory=dict)


@dataclass
class BuildInfo:
    """빌드 파일(pom.xml/build.gradle)에서 감지한 Java·Java EE 버전 정보."""

    java_version: str = "unknown"
    java_ee_version: str = "unknown"
    has_hibernate: bool = False
    # Spring Boot 프로젝트 여부(parent/플러그인/의존성 org.springframework.boot) — 기본 물리 명명 전략
    # (CamelCaseToUnderscoresNamingStrategy)으로 엔티티 테이블 이름을 snake_case 로 보고할지 판단
    is_spring_boot: bool = False


@dataclass
class SqlTableRef:
    """SQL 문자열에서 추출한 테이블 참조."""

    table_name: str
    access_type: str  # "R" 또는 "W"
