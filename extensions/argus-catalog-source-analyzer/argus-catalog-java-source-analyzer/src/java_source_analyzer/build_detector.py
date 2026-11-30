# SPDX-License-Identifier: Apache-2.0
"""빌드 파일(pom.xml, build.gradle(.kts))에서 Java 버전·Java EE(JPA) 버전·Hibernate·Spring Boot 사용 여부를 감지한다."""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from java_source_analyzer.models import BuildInfo

logger = logging.getLogger(__name__)

# Gradle patterns — 값은 '식' 그대로 잡아 _resolve_gradle_version 으로 해석한다
# (리터럴·JavaVersion.VERSION_x·JavaVersion.toVersion(..)·"${prop}"·속성 참조).
_RE_SOURCE_COMPAT = re.compile(
    r'\bsourceCompatibility\s*(?:=|\.set\s*\()\s*([^\n;]+)',
)
_RE_TARGET_COMPAT = re.compile(
    r'\btargetCompatibility\s*(?:=|\.set\s*\()\s*([^\n;]+)',
)
_RE_JAVA_VERSION_ENUM = re.compile(
    r'(JavaVersion\.VERSION_\d+(?:_\d+)?)',
)
# toolchain: Groovy ``languageVersion = JavaLanguageVersion.of(17)`` /
#            Kotlin DSL ``languageVersion.set(JavaLanguageVersion.of(17))`` / ``of("17")`` / ``of(javaVersion)``
_RE_JAVA_TOOLCHAIN = re.compile(
    r'languageVersion\s*(?:=|\.set\s*\()\s*(JavaLanguageVersion\.of\([^\n]*)',
)
# Kotlin DSL: jvmToolchain(17)
_RE_JVM_TOOLCHAIN = re.compile(r'\bjvmToolchain\s*\(\s*([^\n]+)')
# Spring Boot 플러그인/의존성(naming 전략 기본값 판단용)
_RE_GRADLE_SPRING_BOOT = re.compile(r'org\.springframework\.boot\b')

# 속성 정의: ext { javaVersion = '17' } / ext.javaVersion = '17' / ext['javaVersion'] = '17' /
#           ext.set('javaVersion', '17') / extra["javaVersion"] = "17" / def|val|var javaVersion = '17'
_RE_GRADLE_PROP_ASSIGN = re.compile(
    r'''(?:\bext\.|\bdef\s+|\bval\s+|\bvar\s+|^[ \t]*)(\w+)\s*(?::\s*\w+\s*)?=\s*(["']?)([\w.]+)\2''',
    re.MULTILINE,
)
_RE_GRADLE_PROP_INDEXED = re.compile(
    r'''\b(?:ext|extra)\s*(?:\[\s*["'](\w+)["']\s*\]\s*=|\.set\s*\(\s*["'](\w+)["']\s*,)\s*(["']?)([\w.]+)\3''',
)
_RE_VERSION_VALUE = re.compile(r'\d+(?:\.\d+)*')
_RE_GRADLE_JAVAX = re.compile(
    r'["\']javax\.persistence[:\']',
)
_RE_GRADLE_JAKARTA = re.compile(
    r'["\']jakarta\.persistence[:\']',
)
_RE_GRADLE_HIBERNATE = re.compile(
    r'["\']org\.hibernate[:\']',
)

# Maven namespace
_NS = {"m": "http://maven.apache.org/POM/4.0.0"}


class BuildDetector:
    """프로젝트 빌드 파일에서 Java 버전과 Java EE 버전을 감지한다."""

    def detect(self, source_directory: str | Path) -> BuildInfo:
        """빌드 파일을 찾아 버전 정보를 추출한다.

        source_directory 부터 상위로 최대 5단계까지 올라가며 pom.xml → build.gradle →
        build.gradle.kts 순으로 본다. Java 버전을 찾은 첫 빌드 파일의 결과를 쓰고, Spring Boot 여부는
        그때까지 본 빌드 파일 중 하나라도 Boot 면 True. 끝까지 못 찾으면 마지막으로 읽은 결과(또는 기본값).
        """
        source_dir = Path(source_directory).resolve()
        build_info = BuildInfo()
        spring_boot = False   # 하위 모듈 빌드 파일에 없어도 상위(부모 pom 등)에서 보이면 Spring Boot

        # 상위 디렉터리로 올라가며 빌드 파일 탐색
        current = source_dir
        for _ in range(6):  # current + 5 parents
            pom = current / "pom.xml"
            if pom.is_file():
                build_info = self._parse_pom(pom)
                spring_boot = spring_boot or build_info.is_spring_boot
                if build_info.java_version != "unknown":
                    build_info.is_spring_boot = spring_boot
                    return build_info

            gradle = current / "build.gradle"
            gradle_kts = current / "build.gradle.kts"
            for gf in (gradle, gradle_kts):
                if gf.is_file():
                    build_info = self._parse_gradle(gf)
                    spring_boot = spring_boot or build_info.is_spring_boot
                    if build_info.java_version != "unknown":
                        build_info.is_spring_boot = spring_boot
                        return build_info

            parent = current.parent
            if parent == current:
                break
            current = parent

        build_info.is_spring_boot = spring_boot
        logger.debug("빌드 파일에서 Java 버전을 찾지 못함: source_dir=%s", source_dir)
        return build_info

    def _parse_pom(self, pom_path: Path) -> BuildInfo:
        """pom.xml 에서 Java/EE 버전·Hibernate·Spring Boot 정보를 읽는다(XML 파싱 실패 시 기본값)."""
        info = BuildInfo()
        try:
            tree = ET.parse(pom_path)
            root = tree.getroot()
        except ET.ParseError:
            logger.warning("Failed to parse pom.xml: %s", pom_path)
            return info

        # Maven 네임스페이스 유무 감지(없는 pom 도 지원)
        ns = _NS if root.tag.startswith("{") else {"m": ""}
        prefix = "m:" if ns["m"] else ""

        # <properties> 의 Java 버전 속성(우선순위: source → target → release → java.version)
        props = root.find(f"{prefix}properties", ns) if ns["m"] else root.find("properties")
        if props is not None:
            for prop_name in (
                "maven.compiler.source",
                "maven.compiler.target",
                "maven.compiler.release",
                "java.version",
            ):
                el = props.find(f"{prefix}{prop_name}", ns) if ns["m"] else props.find(prop_name)
                if el is not None and el.text:
                    info.java_version = self._normalize_java_version(el.text.strip())
                    break

        # 속성에 없으면 maven-compiler-plugin 설정
        if info.java_version == "unknown":
            info.java_version = self._find_compiler_plugin_version(root, ns, prefix)

        # 의존성에서 JPA/Hibernate 감지
        self._detect_dependencies_pom(root, info, ns, prefix)

        # Spring Boot: parent(spring-boot-starter-parent)·의존성·BOM import·플러그인의 groupId
        group_tag = f"{{{ns['m']}}}groupId" if ns["m"] else "groupId"
        info.is_spring_boot = any(
            (el.text or "").strip() == "org.springframework.boot" for el in root.iter(group_tag)
        )

        return info

    def _find_compiler_plugin_version(
        self, root: ET.Element, ns: dict, prefix: str,
    ) -> str:
        """maven-compiler-plugin 의 <configuration> 에서 release → source → target 순으로 버전을 찾는다."""
        for plugin in root.iter(f"{{{ns['m']}}}plugin" if ns["m"] else "plugin"):
            artifact_id = plugin.find(
                f"{prefix}artifactId", ns,
            ) if ns["m"] else plugin.find("artifactId")
            if artifact_id is not None and artifact_id.text == "maven-compiler-plugin":
                config = plugin.find(
                    f"{prefix}configuration", ns,
                ) if ns["m"] else plugin.find("configuration")
                if config is not None:
                    for tag in ("release", "source", "target"):
                        el = config.find(
                            f"{prefix}{tag}", ns,
                        ) if ns["m"] else config.find(tag)
                        if el is not None and el.text:
                            return self._normalize_java_version(el.text.strip())
        return "unknown"

    def _detect_dependencies_pom(
        self, root: ET.Element, info: BuildInfo, ns: dict, prefix: str,
    ) -> None:
        """pom 의존성에서 javax/jakarta persistence 와 Hibernate 를 감지한다(info 를 제자리 수정)."""
        for dep in root.iter(f"{{{ns['m']}}}dependency" if ns["m"] else "dependency"):
            group_el = dep.find(
                f"{prefix}groupId", ns,
            ) if ns["m"] else dep.find("groupId")
            if group_el is None or not group_el.text:
                continue
            group_id = group_el.text.strip()

            if group_id == "javax.persistence" or group_id.startswith("javax.persistence"):
                info.java_ee_version = "Java EE (JPA 2.x)"
            elif group_id == "jakarta.persistence" or group_id.startswith("jakarta.persistence"):
                info.java_ee_version = "Jakarta EE (JPA 3.x+)"

            # artifactId(javax.persistence-api / jakarta.persistence-api)도 확인
            artifact_el = dep.find(
                f"{prefix}artifactId", ns,
            ) if ns["m"] else dep.find("artifactId")
            if artifact_el is not None and artifact_el.text:
                artifact = artifact_el.text.strip()
                if "javax.persistence" in artifact:
                    info.java_ee_version = "Java EE (JPA 2.x)"
                elif "jakarta.persistence" in artifact:
                    info.java_ee_version = "Jakarta EE (JPA 3.x+)"

            # Hibernate 의존성
            if "hibernate" in group_id.lower():
                info.has_hibernate = True
                # hibernate-core 6.x+ 는 Jakarta(버전이 6/7 로 시작하면 Jakarta, 그 외 javax 로 추정)
                if info.java_ee_version == "unknown":
                    artifact_el = dep.find(
                        f"{prefix}artifactId", ns,
                    ) if ns["m"] else dep.find("artifactId")
                    version_el = dep.find(
                        f"{prefix}version", ns,
                    ) if ns["m"] else dep.find("version")
                    if version_el is not None and version_el.text:
                        ver = version_el.text.strip()
                        if ver.startswith("6") or ver.startswith("7"):
                            info.java_ee_version = "Jakarta EE (JPA 3.x+)"
                        else:
                            info.java_ee_version = "Java EE (JPA 2.x)"

            # spring-boot-starter-data-jpa
            if artifact_el is not None and artifact_el.text:
                artifact = artifact_el.text.strip()
                if artifact == "spring-boot-starter-data-jpa":
                    info.has_hibernate = True
                    if info.java_ee_version == "unknown":
                        # Spring Boot 3.x+ 는 Jakarta
                        version_el = dep.find(
                            f"{prefix}version", ns,
                        ) if ns["m"] else dep.find("version")
                        if version_el is not None and version_el.text:
                            ver = version_el.text.strip()
                            if ver.startswith("3") or ver.startswith("4"):
                                info.java_ee_version = "Jakarta EE (JPA 3.x+)"
                            else:
                                info.java_ee_version = "Java EE (JPA 2.x)"

    def _parse_gradle(self, gradle_path: Path) -> BuildInfo:
        """build.gradle(.kts) 에서 Java/EE 버전·Hibernate·Spring Boot 정보를 읽는다(읽기 실패 시 기본값)."""
        info = BuildInfo()
        try:
            content = gradle_path.read_text(encoding="utf-8", errors="replace")  # 비 UTF-8 빌드 파일도 분석
        except OSError:
            logger.warning("Failed to read gradle file: %s", gradle_path)
            return info

        # 주석(// ..., /* ... */)은 먼저 제거 — 주석 처리된 옛 설정(// sourceCompatibility = 1.6)이
        # 실제 설정보다 먼저 잡히지 않도록.
        content = _strip_gradle_comments(content)
        props = _gradle_properties(gradle_path, content)

        # Java version: toolchain(실제 컴파일러 버전) 우선, 그다음 source/targetCompatibility.
        # 값은 _normalize_java_version 으로 Maven 과 같은 형식('17', '8')으로 맞춘다
        # (``JavaVersion.VERSION_17`` → '17', ``VERSION_1_8``/'1.8' → '8', ``toVersion("11")`` → '11').
        # ``"${javaVersion}"`` 같은 속성 참조는 gradle.properties·ext 에서 찾고, 못 찾으면 보고하지 않는다.
        for pattern in (
            _RE_JAVA_TOOLCHAIN, _RE_JVM_TOOLCHAIN,
            _RE_SOURCE_COMPAT, _RE_TARGET_COMPAT, _RE_JAVA_VERSION_ENUM,
        ):
            resolved = None
            for m in pattern.finditer(content):
                resolved = _resolve_gradle_version(m.group(1), props)
                if resolved:
                    break
            if resolved:
                info.java_version = self._normalize_java_version(resolved)
                break

        info.is_spring_boot = bool(_RE_GRADLE_SPRING_BOOT.search(content))

        # 의존성(jakarta 가 함께 있으면 jakarta 우선)
        if _RE_GRADLE_JAVAX.search(content):
            info.java_ee_version = "Java EE (JPA 2.x)"
        if _RE_GRADLE_JAKARTA.search(content):
            info.java_ee_version = "Jakarta EE (JPA 3.x+)"
        if _RE_GRADLE_HIBERNATE.search(content):
            info.has_hibernate = True

        return info

    @staticmethod
    def _normalize_java_version(version: str) -> str:
        """Java 버전 문자열 정규화: '1.8' → '8', '11' → '11'.

        Gradle 표기도 같은 형식으로: ``JavaVersion.VERSION_17`` → '17', ``VERSION_1_8`` → '8',
        ``JavaLanguageVersion.of(17)`` → '17'.
        """
        version = version.strip().strip("\"'")
        # Gradle enum: JavaVersion.VERSION_17 / VERSION_1_8
        if version.startswith("JavaVersion."):
            version = version[len("JavaVersion."):]
        if version.startswith("VERSION_"):
            version = version[len("VERSION_"):].replace("_", ".")
        m = re.fullmatch(r"JavaLanguageVersion\.of\(\s*[\"']?(\d+)[\"']?\s*\)", version)
        if m:
            version = m.group(1)
        if version.startswith("1."):
            return version[2:]
        return version


# ----------------------------------------------------------------------------- Gradle 보조

def _strip_gradle_comments(content: str) -> str:
    """Groovy/Kotlin 빌드 스크립트에서 ``//`` 줄 주석과 ``/* */`` 블록 주석을 지운다.

    문자열('…', "…", '''…''', \"\"\"…\"\"\") 안의 ``//``(저장소 URL 등)는 건드리지 않는다. 줄 수는 보존한다.
    """
    out: list[str] = []
    i, n = 0, len(content)
    quote: str | None = None
    while i < n:
        ch = content[i]
        if quote:
            if ch == "\\" and i + 1 < n:
                out.append(content[i:i + 2])
                i += 2
                continue
            if content.startswith(quote, i):
                out.append(quote)
                i += len(quote)
                quote = None
                continue
            out.append(ch)
            i += 1
            continue
        if content.startswith("//", i):
            j = content.find("\n", i)
            i = n if j < 0 else j
            continue
        if content.startswith("/*", i):
            j = content.find("*/", i + 2)
            block = content[i:] if j < 0 else content[i:j + 2]
            out.append("\n" * block.count("\n"))
            i = n if j < 0 else j + 2
            continue
        for q in ('"""', "'''", '"', "'"):
            if content.startswith(q, i):
                quote = q
                out.append(q)
                i += len(q)
                break
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _gradle_properties(gradle_path: Path, content: str) -> dict[str, str]:
    """빌드 스크립트가 참조할 수 있는 단순 속성 값(gradle.properties + ext/extra/def/val 정의).

    gradle.properties 는 빌드 파일 디렉터리부터 상위(루트 프로젝트)로 최대 5단계까지 읽고,
    가까운 쪽(하위 모듈)이 우선한다. 같은 빌드 파일의 정의가 가장 우선한다.
    """
    props: dict[str, str] = {}
    current = gradle_path.parent
    chain: list[Path] = []
    for _ in range(6):
        chain.append(current / "gradle.properties")
        if current.parent == current:
            break
        current = current.parent
    for pf in reversed(chain):   # 상위 → 하위 순으로 덮어써 하위가 우선
        if not pf.is_file():
            continue
        try:
            text = pf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line[0] in "#!":
                continue
            m = re.match(r"([\w.\-]+)\s*[=:]\s*(.*)$", line)
            if m:
                props[m.group(1)] = m.group(2).strip()
    for m in _RE_GRADLE_PROP_ASSIGN.finditer(content):
        props[m.group(1)] = m.group(3)
    for m in _RE_GRADLE_PROP_INDEXED.finditer(content):
        props[m.group(1) or m.group(2)] = m.group(4)
    return props


# project.property('x') / findProperty("x") / providers.gradleProperty("x").get() 같은 속성 조회 호출
_RE_PROP_CALL = re.compile(
    r'''^(?:\(\s*)?(?:(?:project|rootProject)\.)?(?:findProperty|property|providers\.gradleProperty)'''
    r'''\(\s*["']([\w.\-]+)["']\s*\)(?:\.get\(\))?(?:\s*as\s+\w+\??)?(?:\s*\))?(?:\.toString\(\))?$''',
)




def _leading_expr(text: str) -> str:
    """``= `` 뒤의 나머지 줄에서 첫 식만 떼어낸다(괄호·따옴표 균형, 깊이 0 의 공백/``}``/``,``/``)`` 에서 끝)."""
    depth = 0
    quote: str | None = None
    i = 0
    text = text.strip()
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and (ch.isspace() or ch in "},"):
            break
        i += 1
    return text[:i]


def _resolve_gradle_version(expr: str | None, props: dict[str, str], _depth: int = 0) -> str | None:
    """Gradle 식(``'17'``·``JavaVersion.VERSION_17``·``JavaVersion.toVersion("11")``·
    ``"${javaVersion}"``·``javaVersion``·``project.property('javaVersion')``)을 버전 문자열로.

    해석하지 못하면 None — 원문 템플릿(``${javaVersion}``)을 버전으로 보고하지 않는다.
    """
    if expr is None or _depth > 5:
        return None
    e = _leading_expr(expr)
    m = re.fullmatch(r"JavaVersion\.VERSION_(\d+(?:_\d+)?)", e)
    if m:
        return m.group(1).replace("_", ".")
    m = re.fullmatch(r"(?:JavaVersion\.toVersion|JavaLanguageVersion\.of)\(\s*(.+?)\s*\)", e)
    if m:
        return _resolve_gradle_version(m.group(1), props, _depth + 1)
    if _RE_VERSION_VALUE.fullmatch(e):
        return e
    if len(e) >= 2 and e[0] == e[-1] and e[0] in "\"'":
        body = e[1:-1]
        if e[0] == '"' and "$" in body:   # GString 보간(작은따옴표 문자열은 보간하지 않는다)
            def sub(mm: re.Match) -> str:
                name = mm.group(1) or mm.group(2)
                val = _resolve_gradle_version(name, props, _depth + 1)
                return val if val is not None else "\0"
            body = re.sub(r"\$\{\s*([^}]+?)\s*\}|\$([A-Za-z_][\w.]*)", sub, body)
        return body if _RE_VERSION_VALUE.fullmatch(body) else None
    m = _RE_PROP_CALL.match(e)
    if m:
        return _resolve_gradle_version(props.get(m.group(1)), props, _depth + 1)
    # 속성 참조: javaVersion / project.javaVersion / ext.javaVersion / rootProject.ext.javaVersion / ext['x']
    m = (re.fullmatch(r"(?:(?:project|rootProject)\.)?(?:(?:ext|extra)\.)?([A-Za-z_]\w*)(?:\.toString\(\))?", e)
         or re.fullmatch(r"""(?:(?:project|rootProject)\.)?(?:ext|extra)\[\s*["'](\w+)["']\s*\]""", e))
    if m and m.group(1) in props and props[m.group(1)] != e:
        return _resolve_gradle_version(props[m.group(1)], props, _depth + 1)
    return None
