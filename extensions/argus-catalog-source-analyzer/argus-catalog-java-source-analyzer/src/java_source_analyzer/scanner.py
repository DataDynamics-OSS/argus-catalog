# SPDX-License-Identifier: Apache-2.0
"""Java 프로젝트 디렉터리를 스캔해 테이블 매핑을 모으는 최상위 오케스트레이터.

.java 파일마다 JPA·MyBatis 어노테이션·JDBC 분석기(AST + 정규식)를 돌리고, MyBatis XML 매퍼를 분석한 뒤
빌드 정보(Java/EE 버전)로 보강해 ``TableMapping`` 목록을 만든다.
"""

from __future__ import annotations

import fnmatch
import logging
import os
from pathlib import Path

from java_source_analyzer.build_detector import BuildDetector
from java_source_analyzer.gradle_boot import GradleBootContext
from java_source_analyzer.jpa.ast_analyzer import JpaAstAnalyzer
from java_source_analyzer.java_strings import collect_simple_constants
from java_source_analyzer.jpa.merger import ResultMerger, resolve_entity_refs
from java_source_analyzer.jpa.regex_analyzer import JpaRegexAnalyzer
from java_source_analyzer.jdbc.ast_analyzer import JdbcAstAnalyzer
from java_source_analyzer.jdbc.merger import JdbcResultMerger
from java_source_analyzer.jdbc.regex_analyzer import JdbcRegexAnalyzer
from java_source_analyzer.mybatis.annotation_analyzer import MyBatisAnnotationAnalyzer
from java_source_analyzer.mybatis.merger import MyBatisResultMerger
from java_source_analyzer.mybatis.xml_analyzer import MyBatisXmlAnalyzer
from java_source_analyzer.models import BuildInfo, FileAnalysisResult, RawMapping, TableMapping
from java_source_analyzer.naming import find_physical_strategy, spring_physical_name, uses_snake_case

logger = logging.getLogger(__name__)

# 위치와 무관하게 항상 건너뛰는 디렉터리(점(.)으로 시작하는 디렉터리 — .git/.svn/.idea/.gradle/
# .settings 등 — 도 항상 건너뛴다).
_ALWAYS_SKIP_DIRS = {"node_modules", "__pycache__"}

# 빌드 산출물 디렉터리 이름. 이름만으로 판단하면 ``com/acme/build`` 같은 실제 패키지까지 빠지므로,
# 프로젝트 루트 바로 아래이거나 빌드 파일(_BUILD_MARKERS)과 같은 디렉터리에 있을 때만 건너뛴다.
_BUILD_OUTPUT_DIRS = {"target", "build", "out", "bin"}

# 물리 명명 전략이 적용되는 JPA 매핑(엔티티 테이블·보조/조인/컬렉션 테이블). 네이티브 SQL 의
# 테이블 이름은 이미 물리 이름이므로 변환하지 않는다.
_NAMING_ANNOTATIONS = {"@Entity", "@Table", "@SecondaryTable", "@JoinTable", "@CollectionTable"}
# 소스에서 Spring Boot 를 알아보는 표시(빌드 파일이 스캔 범위 밖인 경우 대비)
_SPRING_BOOT_MARKERS = ("@SpringBootApplication", "import org.springframework.boot.")

# 모듈 루트를 나타내는 빌드/IDE 파일 — 이 파일 옆의 _BUILD_OUTPUT_DIRS 는 산출물로 본다.
_BUILD_MARKERS = (
    "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts",
    "build.xml", ".project", ".classpath",
)
# Spring 명명 전략을 정하는 단위(모듈)의 루트 표시와, Boot 여부를 읽을 빌드 파일
_MODULE_MARKERS = ("pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
_BOOT_BUILD_FILES = ("pom.xml", "build.gradle", "build.gradle.kts")
_SPRING_CONFIG_PATTERNS = ("application*.properties", "application*.yml", "application*.yaml")


def _build_file_is_boot(path: Path, detector: BuildDetector,
                        gradle_ctx: GradleBootContext | None = None) -> bool:
    """빌드 파일 하나가 Spring Boot 를 쓰는지(pom: groupId org.springframework.boot, gradle: 플러그인/의존성).

    Gradle 은 직접 표기 외에 버전 카탈로그 별칭(``alias(libs.plugins.spring.boot)``, ``libs.boot.*``)과
    buildSrc/includeBuild 컨벤션 플러그인을 거친 적용도 본다(gradle_boot 참고). 루트의
    ``id("org.springframework.boot") version "x" apply false`` 는 하위 모듈에 적용되지 않으므로 제외한다.
    """
    if path.name == "pom.xml":
        return detector._parse_pom(path).is_spring_boot
    return (gradle_ctx or GradleBootContext()).build_file_is_boot(path)


def _is_test_path(path: Path, module: Path) -> bool:
    """모듈 기준 ``src/test/...`` 아래 파일인지."""
    try:
        parts = path.relative_to(module).parts
    except ValueError:
        parts = path.parts
    return any(parts[i] == "src" and parts[i + 1] == "test" for i in range(len(parts) - 1))


class JavaSourceScanner:
    """Java 프로젝트 디렉터리 스캔을 조율한다. ``scan()`` 을 호출해 결과를 얻는다."""

    def __init__(self, project_name: str, source_directory: str | Path) -> None:
        self.project_name = project_name
        self.source_directory = Path(source_directory).resolve()
        self.build_detector = BuildDetector()
        # JPA
        self.jpa_ast_analyzer = JpaAstAnalyzer()
        self.jpa_regex_analyzer = JpaRegexAnalyzer()
        self.jpa_merger = ResultMerger()
        # MyBatis
        self.mybatis_xml_analyzer = MyBatisXmlAnalyzer()
        self.mybatis_anno_analyzer = MyBatisAnnotationAnalyzer()
        self.mybatis_merger = MyBatisResultMerger()
        # JDBC
        self.jdbc_ast_analyzer = JdbcAstAnalyzer()
        self.jdbc_regex_analyzer = JdbcRegexAnalyzer()
        self.jdbc_merger = JdbcResultMerger()
        # 모듈 판단 캐시(디렉터리 → 모듈 루트, 빌드 파일 → Spring Boot 여부) — scan() 마다 초기화
        self._module_cache: dict[Path, Path] = {}
        self._boot_build_cache: dict[Path, bool] = {}
        self._gradle_ctx = GradleBootContext()

    def scan(self) -> list[TableMapping]:
        """모든 .java 와 MyBatis XML 파일을 스캔해 테이블 매핑을 반환한다.

        반환값은 빌드 정보로 보강한 TableMapping 목록. 디렉터리가 없으면 빈 목록.
        """
        if not self.source_directory.is_dir():
            logger.error("Directory not found: %s", self.source_directory)
            return []

        # 빌드 정보 감지
        build_info = self.build_detector.detect(self.source_directory)
        logger.info(
            "Build info: Java %s, %s, Hibernate=%s",
            build_info.java_version,
            build_info.java_ee_version,
            build_info.has_hibernate,
        )

        all_mappings: list[TableMapping] = []

        # --- Java 파일 분석(JPA + MyBatis 어노테이션 + JDBC) ---
        java_files = self._find_files("*.java")
        parse_warnings = 0

        # 1차: 프로젝트 전역 단순 문자열 상수(Type.FIELD) — @Table(name = Tables.ORDERS) 처럼
        #      다른 파일의 상수를 참조하는 경우 해석용
        constants = self._collect_project_constants(java_files)
        logger.debug("프로젝트 전역 문자열 상수 수집: java_files=%d constants=%d",
                     len(java_files), len(constants))
        self.jpa_ast_analyzer.external_constants = constants
        self.jpa_regex_analyzer.external_constants = constants
        self.jdbc_ast_analyzer.external_constants = constants
        self.mybatis_anno_analyzer.external_constants = constants

        # 2차: 파일별 분석. JPQL 의 엔티티 이름은 모든 파일을 본 뒤 테이블 이름으로 바꾸므로
        #      결과를 모았다가 마지막에 보강(enrich)한다.
        file_results: list[FileAnalysisResult] = []
        jpa_results: list[FileAnalysisResult] = []
        # Spring Boot 여부는 모듈(가장 가까운 빌드 파일 디렉터리)별로 판단 — Boot 앱 모듈과 순수
        # Hibernate 레거시 모듈이 한 저장소에 있을 때 레거시 엔티티 이름까지 바꾸지 않도록.
        self._module_cache = {}
        self._boot_build_cache = {}
        self._gradle_ctx = GradleBootContext()
        boot_source_modules: set[Path] = set()
        # Kotlin 소스의 Boot 메인 클래스(@SpringBootApplication / org.springframework.boot import)
        for kt_file in self._find_files("*.kt"):
            kt_source = self._read_file(kt_file)
            if kt_source and any(mk in kt_source for mk in _SPRING_BOOT_MARKERS):
                module = self._module_root(kt_file)
                if not _is_test_path(kt_file, module):
                    boot_source_modules.add(module)

        for java_file in java_files:
            source_code = self._read_file(java_file)
            if source_code is None:
                continue

            relative_path = str(java_file.relative_to(self.source_directory))
            if any(mk in source_code for mk in _SPRING_BOOT_MARKERS):
                module = self._module_root(java_file)
                if not _is_test_path(java_file, module):
                    boot_source_modules.add(module)

            # JPA analysis
            jpa_ast = self.jpa_ast_analyzer.analyze(source_code, relative_path)
            jpa_regex = self.jpa_regex_analyzer.analyze(source_code, relative_path)
            if jpa_ast is None and jpa_regex.mappings:
                parse_warnings += 1
            jpa_merged = self.jpa_merger.merge(jpa_ast, jpa_regex)

            # MyBatis annotation analysis
            mybatis_ast = self.mybatis_anno_analyzer.analyze_ast(source_code, relative_path)
            mybatis_regex = self.mybatis_anno_analyzer.analyze_regex(source_code, relative_path)
            mybatis_merged = self.mybatis_merger.merge(mybatis_ast, mybatis_regex)

            # JDBC analysis
            jdbc_ast = self.jdbc_ast_analyzer.analyze(source_code, relative_path)
            jdbc_regex = self.jdbc_regex_analyzer.analyze(source_code, relative_path)
            jdbc_merged = self.jdbc_merger.merge(jdbc_ast, jdbc_regex)

            jpa_results.append(jpa_merged)
            file_results.extend((jpa_merged, mybatis_merged, jdbc_merged))
            logger.debug("파일 분석: file=%s jpa=%d mybatis=%d jdbc=%d jpa_ast_failed=%s",
                         relative_path, len(jpa_merged.mappings), len(mybatis_merged.mappings),
                         len(jdbc_merged.mappings), jpa_ast is None)

        # Spring Boot 기본 물리 명명 전략(snake_case) — 엔티티/명시 테이블 이름과 JPQL 해석 결과에 적용.
        # 모듈별로 (Boot 여부, application*.properties/yml 의 전략)을 따져 그 모듈 파일에만 적용한다.
        snake_results: list[FileAnalysisResult] = []
        decisions: dict[Path, bool] = {}
        for r in jpa_results:
            module = self._module_root(self.source_directory / r.source_file)
            if module not in decisions:
                boot = (module in boot_source_modules
                        or self._module_build_is_boot(module, build_info.is_spring_boot))
                strategy = find_physical_strategy(self._module_config_files(module))
                decisions[module] = uses_snake_case(boot, strategy)
                logger.info("모듈 %s: Spring Boot=%s, 물리 명명 전략=%s → snake_case=%s",
                            module, boot, strategy, decisions[module])
            if decisions[module]:
                snake_results.append(r)
        self._apply_spring_naming(snake_results)

        # JPQL 엔티티 이름 → 프로젝트에서 발견한 엔티티의 테이블 이름
        resolve_entity_refs(jpa_results)

        # 모든 프레임워크 결과를 TableMapping 으로 보강
        for result in file_results:
            for raw in result.mappings:
                all_mappings.append(self._enrich(raw, result, build_info))

        # --- MyBatis XML 매퍼 파일 분석 ---
        xml_files = self._find_xml_mappers()
        for xml_file in xml_files:
            xml_content = self._read_file(xml_file)
            if xml_content is None:
                continue

            relative_path = str(xml_file.relative_to(self.source_directory))
            result = self.mybatis_xml_analyzer.analyze(xml_content, relative_path)

            for raw in result.mappings:
                all_mappings.append(self._enrich(raw, result, build_info))

        total_files = len(java_files) + len(xml_files)
        logger.info(
            "Analyzed %d files (%d Java, %d XML). Found %d table mappings. "
            "%d files had parse warnings.",
            total_files,
            len(java_files),
            len(xml_files),
            len(all_mappings),
            parse_warnings,
        )

        return all_mappings

    @staticmethod
    def _apply_spring_naming(jpa_results: list[FileAnalysisResult]) -> None:
        """엔티티 테이블(엔티티 맵 포함)·보조/조인/컬렉션 테이블 이름을 snake_case 로 바꾼다.

        엔티티 맵을 먼저 바꾸므로 이후 JPQL 엔티티 이름 해석 결과도 같은 물리 이름이 된다.
        """
        for r in jpa_results:
            r.entities = {k: spring_physical_name(v) for k, v in r.entities.items()}
            for m in r.mappings:
                if not m.entity_ref and m.annotation in _NAMING_ANNOTATIONS:
                    m.table_name = spring_physical_name(m.table_name)

    def _module_root(self, path: Path) -> Path:
        """파일이 속한 모듈 루트 — 가장 가까운 빌드 파일(pom.xml/build.gradle(.kts)/settings.gradle(.kts))
        디렉터리. 스캔 디렉터리 위로는 5단계까지만 찾고(src/main/java 만 스캔하는 경우), 없으면
        스캔 디렉터리를 모듈로 본다."""
        start = path.parent
        if start in self._module_cache:
            return self._module_cache[start]
        visited: list[Path] = []
        current, above = start, 0
        found = self.source_directory
        while True:
            if current in self._module_cache:
                found = self._module_cache[current]
                break
            visited.append(current)
            if any((current / mk).is_file() for mk in _MODULE_MARKERS):
                found = current
                break
            if current == self.source_directory or not current.is_relative_to(self.source_directory):
                above += 1
            if above > 5 or current.parent == current:
                break
            current = current.parent
        for d in visited:
            self._module_cache[d] = found
        return found

    def _module_build_is_boot(self, module: Path, default: bool) -> bool:
        """모듈 또는 상위 디렉터리(부모 pom/루트 build.gradle — 5단계까지)의 빌드 파일이 Spring Boot 인지.

        모듈 루트를 찾지 못해 스캔 디렉터리를 모듈로 쓰는 경우 빌드 파일이 없으면 ``default``
        (BuildDetector 결과)를 따른다.
        """
        current = module
        saw_build = False
        for _ in range(6):
            for name in _BOOT_BUILD_FILES:
                bf = current / name
                if bf.is_file():
                    saw_build = True
                    if bf not in self._boot_build_cache:
                        self._boot_build_cache[bf] = _build_file_is_boot(
                            bf, self.build_detector, self._gradle_ctx)
                    if self._boot_build_cache[bf]:
                        return True
            if current.parent == current:
                break
            current = current.parent
        return False if saw_build else default

    def _module_config_files(self, module: Path) -> list[Path]:
        """모듈의 application*.properties / application*.yml(.yaml) — ``src/main/resources`` 아래만.

        src/test 의 설정(테스트 전용 전략)이나 다른 모듈의 설정은 보지 않는다. 빌드 파일이 없어
        스캔 디렉터리를 모듈로 쓰는 경우에는 스캔 범위의 설정 파일 중 테스트 경로가 아닌 것을 쓴다.
        """
        files: list[Path] = []
        res = module / "src" / "main" / "resources"
        if res.is_dir():
            for pattern in _SPRING_CONFIG_PATTERNS:
                files.extend(p for p in res.rglob(pattern) if p.is_file())
        elif module == self.source_directory and not any(
            (module / mk).is_file() for mk in _MODULE_MARKERS
        ):
            for pattern in _SPRING_CONFIG_PATTERNS:
                files.extend(
                    p for p in self._find_files(pattern)
                    if self._module_root(p) == module and not _is_test_path(p, module)
                )
        return sorted(set(files))

    def _collect_project_constants(self, java_files: list[Path]) -> dict[str, str]:
        """모든 .java 의 ``static final String`` 상수를 ``{Type.FIELD: 값}`` 으로 모은다.

        타입 이름은 파일명(공개 최상위 타입)으로 본다. 같은 키가 다른 값으로 여러 번 나오면
        (다른 패키지의 동명 클래스) 모호하므로 제외한다 — 잘못된 테이블 이름을 지어내지 않기 위함.
        """
        found: dict[str, str] = {}
        ambiguous: set[str] = set()
        for java_file in java_files:
            source = self._read_file(java_file)
            if source is None:
                continue
            for key, val in collect_simple_constants(source, java_file.stem).items():
                if "." not in key:
                    continue  # 한정자 없는 이름은 같은 파일에서만 의미가 있다
                if key in found and found[key] != val:
                    ambiguous.add(key)
                found.setdefault(key, val)
        for key in ambiguous:
            found.pop(key, None)
        return found

    def _find_files(self, pattern: str) -> list[Path]:
        """패턴에 맞는 파일을 재귀로 찾는다(제외 디렉터리는 들어가지 않음). 정렬된 목록."""
        files: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(self.source_directory):
            current = Path(dirpath)
            # 건너뛸 디렉터리는 하위 탐색 자체를 하지 않는다(dirnames 를 제자리 수정).
            dirnames[:] = sorted(d for d in dirnames if not self._is_skipped_dir(current, d))
            files.extend(current / f for f in filenames if fnmatch.fnmatchcase(f, pattern))
        return sorted(files)

    def _is_skipped_dir(self, parent: Path, name: str) -> bool:
        """``parent/name`` 디렉터리를 스캔에서 제외할지 판단한다(제외 시 debug 로그)."""
        if name.startswith(".") or name in _ALWAYS_SKIP_DIRS:
            reason = "VCS/IDE/캐시 디렉터리"
        elif name in _BUILD_OUTPUT_DIRS and (
            parent == self.source_directory
            or any((parent / m).is_file() for m in _BUILD_MARKERS)
        ):
            reason = "빌드 산출물 디렉터리"
        else:
            return False
        logger.debug("Skip dir (%s): %s", reason, parent / name)
        return True

    def _find_xml_mappers(self) -> list[Path]:
        """MyBatis XML 매퍼 후보 파일을 찾는다.

        파일 이름(mapper/dao/sqlmap/mybatis 포함)이나 경로 구성요소(mapper(s)/mybatis/sqlmap/dao)로
        고르고, 나머지 XML 은 앞 500자에 ``mybatis`` 또는 ``<mapper`` 가 있으면 포함한다.
        """
        candidates: list[Path] = []
        for xml_file in self._find_files("*.xml"):
            name_lower = xml_file.name.lower()
            # 흔한 파일 이름 패턴
            if any(p in name_lower for p in ("mapper", "dao", "sqlmap", "mybatis")):
                candidates.append(xml_file)
                continue
            # 흔한 매퍼 디렉터리
            rel_parts = xml_file.relative_to(self.source_directory).parts
            if any(p in ("mapper", "mappers", "mybatis", "sqlmap", "dao") for p in rel_parts):
                candidates.append(xml_file)
                continue

        # 나머지 XML 은 내용 앞부분으로 빠르게 확인
        all_xml = self._find_files("*.xml")
        checked = set(str(c) for c in candidates)
        for xml_file in all_xml:
            if str(xml_file) in checked:
                continue
            # 앞 500자만 읽어 확인
            try:
                with open(xml_file, "r", encoding="utf-8") as f:
                    header = f.read(500)
                if "mybatis" in header.lower() or '<mapper' in header:
                    candidates.append(xml_file)
            except (OSError, UnicodeDecodeError) as e:
                logger.debug("XML 매퍼 후보 확인 실패, 제외: path=%s error=%s", xml_file, e)

        return sorted(set(candidates))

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
        logger.warning("Cannot decode %s, skipping", path)
        return None

    def _enrich(
        self,
        raw: RawMapping,
        file_result: FileAnalysisResult,
        build_info: BuildInfo,
    ) -> TableMapping:
        """RawMapping 에 프로젝트/빌드 정보를 붙여 TableMapping 을 만든다.

        프레임워크가 비어 있으면 import·빌드 정보로 추정하고, Java EE 버전은 import 가 빌드 정보보다 우선한다.
        """
        framework = raw.framework
        if not framework:
            framework = self._detect_framework_from_imports(
                file_result.imports, build_info,
            )

        java_ee_version = self._detect_ee_version_from_imports(
            file_result.imports, build_info,
        )

        return TableMapping(
            project_name=self.project_name,
            source_file=file_result.source_file,
            package_name=file_result.package_name,
            class_or_method=raw.class_or_method,
            java_version=build_info.java_version,
            java_ee_version=java_ee_version,
            framework=framework,
            table_name=raw.table_name,
            access_type=raw.access_type,
        )

    def _detect_framework_from_imports(
        self, imports: list[str], build_info: BuildInfo,
    ) -> str:
        """import 로 프레임워크 이름 추정(Spring JDBC > JDBC > MyBatis > JPA 계열 순)."""
        has_jpa = any(
            i.startswith("javax.persistence") or i.startswith("jakarta.persistence")
            for i in imports
        )
        has_hibernate = any(i.startswith("org.hibernate") for i in imports)
        has_mybatis = any(i.startswith("org.apache.ibatis") for i in imports)
        has_spring_jdbc = any(i.startswith("org.springframework.jdbc") for i in imports)
        has_raw_jdbc = any(i.startswith("java.sql") for i in imports)

        if has_spring_jdbc:
            return "Spring JDBC"
        if has_raw_jdbc:
            return "JDBC"
        if has_mybatis:
            return "MyBatis"
        if has_jpa and has_hibernate:
            return "JPA/Hibernate"
        if has_hibernate:
            return "Hibernate"
        if has_jpa:
            return "JPA"
        if build_info.has_hibernate:
            return "JPA/Hibernate"
        return "JPA"

    def _detect_ee_version_from_imports(
        self, imports: list[str], build_info: BuildInfo,
    ) -> str:
        """첫 persistence import 로 Java EE 버전 결정, 없으면 빌드 정보 값."""
        for imp in imports:
            if imp.startswith("jakarta.persistence"):
                return "Jakarta EE (JPA 3.x+)"
            if imp.startswith("javax.persistence"):
                return "Java EE (JPA 2.x)"
        return build_info.java_ee_version
