# SPDX-License-Identifier: Apache-2.0
"""Gradle 빌드에서 Spring Boot 적용 여부를 간접 참조까지 따라가 판단한다.

빌드 파일에 ``org.springframework.boot`` 가 직접 적히지 않아도 Boot 를 쓰는 경우:

* 버전 카탈로그(``gradle/<name>.versions.toml``) — ``alias(libs.plugins.spring.boot)``,
  ``implementation(libs.boot.jpa)``, ``implementation(libs.bundles.boot)``
* 컨벤션 플러그인(``buildSrc`` 또는 ``includeBuild`` 한 빌드의 사전 컴파일 스크립트 플러그인
  ``src/main/{kotlin,groovy}/<id>.gradle(.kts)``) 이 Boot 플러그인을 적용하고, 모듈이
  ``id("<id>")`` 로 그 컨벤션 플러그인을 적용하는 경우
"""

from __future__ import annotations

import logging
import re
import tomllib
from pathlib import Path

from java_source_analyzer.build_detector import _strip_gradle_comments

logger = logging.getLogger(__name__)

_RE_BOOT = re.compile(r"org\.springframework\.boot\b")
_RE_APPLY_FALSE = re.compile(r"\bapply\s*\(?\s*false\b")
_RE_INCLUDE_BUILD = re.compile(r"""\bincludeBuild\s*\(?\s*["']([^"']+)["']""")
_SETTINGS_FILES = ("settings.gradle", "settings.gradle.kts")
_SCRIPT_SUFFIXES = (".gradle.kts", ".gradle")
# 상위 디렉터리를 몇 단계까지 거슬러 루트 프로젝트(카탈로그·buildSrc)를 찾을지
_MAX_UP = 6


def _alias_accessor(alias: str) -> str:
    """카탈로그 별칭 → 접근자 경로(``spring-boot`` / ``spring_boot`` → ``spring.boot``)."""
    return re.sub(r"[-_.]+", ".", alias.strip())


def catalog_boot_refs(toml_path: Path) -> set[str]:
    """버전 카탈로그 하나에서 Spring Boot 를 가리키는 접근자(``libs.plugins.spring.boot`` 등)."""
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        logger.debug("버전 카탈로그 파싱 실패 %s: %s", toml_path, e)
        return set()
    name = toml_path.name[: -len(".versions.toml")]
    refs: set[str] = set()

    def _is_boot(value: object) -> bool:
        if isinstance(value, str):
            return bool(_RE_BOOT.search(value))
        if isinstance(value, dict):
            return any(
                isinstance(value.get(k), str) and _RE_BOOT.search(value[k])
                for k in ("id", "module", "group")
            )
        return False

    plugins = data.get("plugins")
    if isinstance(plugins, dict):
        for alias, value in plugins.items():
            if _is_boot(value):
                refs.add(f"{name}.plugins.{_alias_accessor(alias)}")
    boot_libs: set[str] = set()
    libraries = data.get("libraries")
    if isinstance(libraries, dict):
        for alias, value in libraries.items():
            if _is_boot(value):
                boot_libs.add(alias)
                refs.add(f"{name}.{_alias_accessor(alias)}")
    bundles = data.get("bundles")
    if isinstance(bundles, dict):
        for alias, members in bundles.items():
            if isinstance(members, list) and any(m in boot_libs for m in members):
                refs.add(f"{name}.bundles.{_alias_accessor(alias)}")
    return refs


def _ref_pattern(ref: str) -> re.Pattern[str]:
    """빌드 스크립트에서 카탈로그 접근자 ``ref`` 사용을 찾는 패턴."""
    # 접근자 뒤에 다른 별칭 구획이 이어지면(libs.boot.jpa.ext) 다른 항목 — 단 .get()/.asProvider() 허용
    return re.compile(
        r"(?<![\w.])" + re.escape(ref) + r"(?![\w-])(?!\.(?!get\b|asProvider\b)\w)"
    )


def _id_pattern(plugin_id: str) -> re.Pattern[str]:
    """컨벤션 플러그인 ID 적용을 찾는 패턴."""
    # id("x") / id 'x' / `x` / apply plugin: 'x' — 인용부호·백틱으로 감싼 플러그인 ID
    return re.compile(r"""["'`]""" + re.escape(plugin_id) + r"""["'`]""")


def script_is_boot(content: str, refs: set[str], conv_ids: set[str]) -> bool:
    """주석을 지운 Gradle 스크립트가 (직접·카탈로그·컨벤션 플러그인으로) Boot 를 적용하는지.

    ``apply false`` 줄(루트에서 버전만 선언)은 하위 모듈에 적용되지 않으므로 제외한다.
    """
    text = "\n".join(
        ln for ln in _strip_gradle_comments(content).splitlines()
        if not _RE_APPLY_FALSE.search(ln)
    )
    if _RE_BOOT.search(text):
        return True
    if any(_ref_pattern(r).search(text) for r in refs):
        return True
    return any(_id_pattern(i).search(text) for i in conv_ids)


class GradleBootContext:
    """루트 프로젝트(상위 디렉터리)의 버전 카탈로그·컨벤션 플러그인 정보를 디렉터리별로 캐시한다."""

    def __init__(self) -> None:
        self._refs_cache: dict[Path, set[str]] = {}
        self._conv_cache: dict[Path, set[str]] = {}

    def _ancestors(self, start: Path) -> list[Path]:
        """``start`` 와 상위 디렉터리(최대 ``_MAX_UP`` 단계)."""
        out: list[Path] = []
        cur = start
        for _ in range(_MAX_UP + 1):
            out.append(cur)
            if cur.parent == cur:
                break
            cur = cur.parent
        return out

    def catalog_refs(self, directory: Path) -> set[str]:
        """``directory`` 및 상위의 ``gradle/*.versions.toml`` 에서 모은 Boot 접근자."""
        if directory in self._refs_cache:
            return self._refs_cache[directory]
        refs: set[str] = set()
        for d in self._ancestors(directory):
            g = d / "gradle"
            if g.is_dir():
                for toml in sorted(g.glob("*.versions.toml")):
                    refs |= catalog_boot_refs(toml)
        self._refs_cache[directory] = refs
        logger.debug("버전 카탈로그 Boot 접근자: dir=%s count=%d", directory, len(refs))
        return refs

    def _convention_dirs(self, directory: Path) -> list[Path]:
        """컨벤션 플러그인이 있을 수 있는 빌드 디렉터리 — 상위의 buildSrc 와 settings 의 includeBuild 대상."""
        dirs: list[Path] = []
        for d in self._ancestors(directory):
            if (d / "buildSrc").is_dir():
                dirs.append(d / "buildSrc")
            for s in _SETTINGS_FILES:
                sf = d / s
                if not sf.is_file():
                    continue
                try:
                    content = _strip_gradle_comments(sf.read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    continue
                for m in _RE_INCLUDE_BUILD.finditer(content):
                    inc = (d / m.group(1)).resolve()
                    if inc.is_dir():
                        dirs.append(inc)
        return dirs

    def convention_ids(self, directory: Path) -> set[str]:
        """Boot 를 (직접 또는 다른 컨벤션 플러그인을 거쳐) 적용하는 사전 컴파일 스크립트 플러그인 ID."""
        if directory in self._conv_cache:
            return self._conv_cache[directory]
        scripts: dict[str, tuple[str, set[str]]] = {}
        for cdir in self._convention_dirs(directory):
            refs = self.catalog_refs(cdir)
            for sub in ("kotlin", "groovy"):
                base = cdir / "src" / "main" / sub
                if not base.is_dir():
                    continue
                for p in sorted(base.rglob("*.gradle*")):
                    suffix = next((s for s in _SCRIPT_SUFFIXES if p.name.endswith(s)), None)
                    if suffix is None or not p.is_file():
                        continue
                    try:
                        content = p.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    plugin_id = p.name[: -len(suffix)]
                    # 패키지 선언이 있으면 ID 는 <package>.<name>
                    pkg = re.search(r"^\s*package\s+([\w.]+)", content, re.M)
                    if pkg:
                        plugin_id = f"{pkg.group(1)}.{plugin_id}"
                    scripts.setdefault(plugin_id, (content, refs))
        boot_ids: set[str] = set()
        changed = True
        while changed:  # 컨벤션 플러그인이 다른 컨벤션 플러그인을 적용하는 경우까지 고정점 반복
            changed = False
            for pid, (content, refs) in scripts.items():
                if pid not in boot_ids and script_is_boot(content, refs, boot_ids):
                    boot_ids.add(pid)
                    changed = True
        self._conv_cache[directory] = boot_ids
        logger.debug("Boot 적용 컨벤션 플러그인: dir=%s scripts=%d boot_ids=%s",
                     directory, len(scripts), sorted(boot_ids))
        return boot_ids

    def build_file_is_boot(self, path: Path) -> bool:
        """Gradle 빌드 파일 하나가 (직접·카탈로그·컨벤션 플러그인으로) Spring Boot 를 적용하는지."""
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            logger.warning("Gradle 빌드 파일 읽기 실패, Boot 아님으로 간주: path=%s error=%s", path, e)
            return False
        d = path.parent
        return script_is_boot(content, self.catalog_refs(d), self.convention_ids(d))
