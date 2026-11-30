# SPDX-License-Identifier: Apache-2.0
"""MyBatis XML 매퍼 분석기.

MyBatis XML 매퍼 파일(스캐너가 이름·경로·내용으로 고른 *.xml)의 <select>, <insert>, <update>,
<delete> 태그에서 SQL 을 꺼내(<include> 조각 치환, 동적 태그 제거) 참조 테이블을 찾는다.
XML 파싱이 실패하면 정규식으로 대체한다.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from java_source_analyzer.java_strings import DYNAMIC_PLACEHOLDER
from java_source_analyzer.jpa.sql_parser import SqlParser
from java_source_analyzer.models import FileAnalysisResult, RawMapping

logger = logging.getLogger(__name__)

FRAMEWORK = "MyBatis"

# SQL 문을 담는 태그
_SQL_TAGS = {"select", "insert", "update", "delete"}

# 태그별 기본 접근 유형
_TAG_ACCESS: dict[str, str] = {
    "select": "R",
    "insert": "W",
    "update": "W",
    "delete": "W",
}

# 텍스트에 남은 MyBatis 동적 SQL 태그 제거용(정규식 폴백 경로에서 주로 쓰임)
_RE_MYBATIS_TAGS = re.compile(
    r"</?(?:if|choose|when|otherwise|where|set|trim|foreach|bind|include|selectKey)"
    r"[^>]*?>",
    re.IGNORECASE | re.DOTALL,
)

# #{...}·${...} 파라미터 자리
_RE_PARAM_HASH = re.compile(r"#\{[^}]*\}")
_RE_PARAM_DOLLAR = re.compile(r"\$\{[^}]*\}")

# <mapper namespace="..."> 의 namespace
_RE_NAMESPACE = re.compile(r'namespace\s*=\s*"([^"]+)"')


def clean_mybatis_sql(sql: str) -> str:
    """MyBatis 파라미터 자리를 일반 SQL 로 — ``#{p}`` → ``?``, ``${p}`` → 동적 자리표시자.

    ``${..}`` 는 테이블 이름 자리(``FROM ${t}``, ``sales_${yyyymm}``)에 자주 쓰이므로 SqlParser 가
    걸러내는 공용 ``DYNAMIC_PLACEHOLDER`` 로 바꿔(앞뒤 공백 없이 — 이름 일부로 남도록) 가짜 테이블
    ``__dynamic_sql__``/``sales___dynamic_sql__`` 이 기록되지 않게 한다.
    """
    sql = _RE_PARAM_HASH.sub("?", sql)
    sql = _RE_PARAM_DOLLAR.sub(DYNAMIC_PLACEHOLDER, sql)
    return " ".join(sql.split()).strip()


class MyBatisXmlAnalyzer:
    """MyBatis XML 매퍼 파일을 파싱해 테이블 매핑을 추출한다."""

    def __init__(self) -> None:
        self._sql_parser = SqlParser()

    def analyze(self, xml_content: str, file_path: str) -> FileAnalysisResult:
        """MyBatis XML 매퍼 파일 하나를 파싱해 테이블 매핑을 추출한다.

        Args:
            xml_content: XML 매퍼 파일 내용.
            file_path: 스캔 디렉터리 기준 상대 경로(namespace 가 없을 때 위치 이름으로도 씀).

        Returns:
            발견한 매핑을 담은 FileAnalysisResult. 위치는 ``<namespace 마지막 부분>.<statement id>``.
        """
        mappings: list[RawMapping] = []
        namespace = ""

        # XML 파싱 우선, 실패하면 정규식
        try:
            root = ET.fromstring(xml_content)
        except ET.ParseError:
            logger.warning("XML 파싱 실패, 정규식으로 대체: file=%s", file_path)
            return self._analyze_with_regex(xml_content, file_path)

        # Extract namespace
        namespace = root.attrib.get("namespace", "")

        # Extract SQL fragments for <include> resolution
        sql_fragments = self._extract_sql_fragments(root)

        # Process SQL statement tags
        for tag_name in _SQL_TAGS:
            for element in root.iter(tag_name):
                stmt_id = element.attrib.get("id", "")
                # <include refid> 는 요소 단위로 <sql> 조각 텍스트로 치환된다
                raw_sql = self._extract_element_text(element, sql_fragments)

                # Clean MyBatis dynamic SQL
                clean_sql = self._clean_mybatis_sql(raw_sql)

                if not clean_sql.strip():
                    continue

                # Determine class/method context
                class_name = namespace.rsplit(".", 1)[-1] if namespace else Path(file_path).stem
                location = f"{class_name}.{stmt_id}" if stmt_id else class_name

                mappings.extend(self._statement_mappings(clean_sql, tag_name, location))

        # Extract package from namespace
        package_name = namespace.rsplit(".", 1)[0] if "." in namespace else ""

        return FileAnalysisResult(
            source_file=file_path,
            package_name=package_name,
            imports=[],
            mappings=mappings,
        )

    def _extract_sql_fragments(self, root: ET.Element) -> dict[str, ET.Element]:
        """<include> 치환용 <sql id="..."> 조각 요소를 모은다.

        ElementTree 는 ``<include refid=".."/>`` 를 텍스트가 아닌 자식 요소로 파싱하므로
        조각을 문자열이 아닌 요소로 보관해 두고 _extract_element_text 에서 요소 단위로 치환한다.
        """
        fragments: dict[str, ET.Element] = {}
        for sql_el in root.iter("sql"):
            frag_id = sql_el.attrib.get("id", "")
            if frag_id:
                fragments[frag_id] = sql_el
        return fragments

    def _extract_element_text(
        self,
        element: ET.Element,
        fragments: dict[str, ET.Element] | None = None,
        _resolving: tuple[str, ...] = (),
    ) -> str:
        """XML 요소의 텍스트 전체(중첩 요소 포함)를 이어 붙여 반환한다.

        ``<include refid="x"/>`` 자식은 ``<sql id="x">`` 조각의 텍스트로 재귀 치환한다
        (중첩 include 지원, 순환 참조는 무시). 해석 못 한 include 는 빈 문자열.
        """
        parts: list[str] = []
        if element.text:
            parts.append(element.text)
        for child in element:
            if child.tag == "include":
                child_text = self._resolve_include(child, fragments or {}, _resolving)
            elif child.tag == "property":
                child_text = ""          # <include> 의 <property> 는 SQL 이 아님
            else:
                # <if>/<where> 등 동적 SQL 태그 안의 텍스트도 포함
                child_text = self._extract_element_text(child, fragments, _resolving)
            if child_text:
                parts.append(child_text)
            if child.tail:
                parts.append(child.tail)
        return " ".join(parts)

    def _resolve_include(
        self,
        include_el: ET.Element,
        fragments: dict[str, ET.Element],
        resolving: tuple[str, ...],
    ) -> str:
        """<include refid="..."/> 하나를 조각 텍스트로 치환한다(없거나 순환이면 빈 문자열)."""
        refid = include_el.attrib.get("refid", "").strip()
        if not refid:
            return ""
        frag_id = refid
        if frag_id not in fragments:
            # namespace 가 붙은 refid(com.x.UserMapper.cols) → 같은 파일 조각 id 로 재시도
            frag_id = refid.rsplit(".", 1)[-1]
        frag = fragments.get(frag_id)
        if frag is None or frag_id in resolving:
            if frag_id in resolving:
                logger.debug("cyclic <include refid=%s> ignored", refid)
            return ""
        return self._extract_element_text(frag, fragments, resolving + (frag_id,))

    def _statement_mappings(self, clean_sql: str, tag_name: str, location: str) -> list[RawMapping]:
        """정제된 문장 하나의 테이블 매핑. 파서 → 정규식 순으로 찾고, ``${..}`` 동적 자리 때문에
        테이블이 하나도 남지 않으면 JDBC/JPA 와 같은 placeholder 행(``[select]`` 등)을 남긴다."""
        refs = [
            (ref.table_name, self._resolve_access(tag_name, ref.access_type))
            for ref in self._sql_parser.parse(clean_sql)
        ]
        if not refs:
            # SqlParser 가 테이블을 못 찾으면 간단한 정규식으로 재시도
            refs = self._extract_tables_regex(clean_sql, tag_name)
        if not refs and DYNAMIC_PLACEHOLDER in clean_sql:
            refs = [(f"[{tag_name}]", _TAG_ACCESS.get(tag_name, "R"))]
        return [
            RawMapping(
                table_name=table_name,
                class_or_method=location,
                access_type=access,
                framework=FRAMEWORK,
                annotation=f"<{tag_name}>",
            )
            for table_name, access in refs
        ]

    def _clean_mybatis_sql(self, raw_sql: str) -> str:
        """MyBatis 동적 SQL 태그와 파라미터 자리를 정리해 일반 SQL 로 만든다."""
        return clean_mybatis_sql(_RE_MYBATIS_TAGS.sub(" ", raw_sql))

    def _resolve_access(self, tag_name: str, parser_access: str) -> str:
        """접근 유형 결정 — 파서가 W 로 봤거나 쓰기 태그면 파서 결과를, 그 외(<select> 의 R)는 태그 기본값을 쓴다."""
        tag_access = _TAG_ACCESS.get(tag_name, "R")
        if parser_access == "W" or tag_access == "W":
            return parser_access  # 쓰기 문장은 파서 판단(대상 W / 소스 R)을 따른다
        return tag_access

    def _extract_tables_regex(
        self, sql: str, tag_name: str,
    ) -> list[tuple[str, str]]:
        """SqlParser 가 테이블을 못 찾았을 때의 정규식 폴백. 반환은 (테이블, 접근 유형) 목록.

        같은 테이블이 읽기·쓰기 패턴에 모두 걸리면 W 가 R 을 덮어쓴다 — ``DELETE FROM t`` 의 t 가
        ``FROM t`` 패턴에 먼저 걸려 R 로 남지 않도록(순서는 처음 발견된 위치 유지).
        """
        tables: dict[str, str] = {}

        def _add(name: str, acc: str) -> None:
            if acc == "W" or name not in tables:
                tables[name] = acc

        # FROM table_name
        for m in re.finditer(r"\bFROM\s+([\w.]+)", sql, re.IGNORECASE):
            name = m.group(1)
            if name.upper() not in _SQL_KEYWORDS:
                _add(name, "R")

        # JOIN table_name
        for m in re.finditer(r"\bJOIN\s+([\w.]+)", sql, re.IGNORECASE):
            name = m.group(1)
            if name.upper() not in _SQL_KEYWORDS:
                _add(name, "R")

        # INSERT INTO table_name
        for m in re.finditer(r"\bINSERT\s+INTO\s+([\w.]+)", sql, re.IGNORECASE):
            _add(m.group(1), "W")

        # UPDATE table_name
        for m in re.finditer(r"\bUPDATE\s+([\w.]+)", sql, re.IGNORECASE):
            name = m.group(1)
            if name.upper() not in _SQL_KEYWORDS:
                _add(name, "W")

        # DELETE FROM table_name
        for m in re.finditer(r"\bDELETE\s+FROM\s+([\w.]+)", sql, re.IGNORECASE):
            _add(m.group(1), "W")

        # ${..} 동적 자리가 들어간 이름은 실제 테이블을 알 수 없다
        return [(n, a) for n, a in tables.items() if DYNAMIC_PLACEHOLDER not in n.lower()]

    def _analyze_with_regex(self, xml_content: str, file_path: str) -> FileAnalysisResult:
        """ElementTree 파싱 실패 시 정규식으로 XML 을 분석한다(<include> 치환 없음)."""
        mappings: list[RawMapping] = []

        # Extract namespace
        ns_match = _RE_NAMESPACE.search(xml_content)
        namespace = ns_match.group(1) if ns_match else ""
        package_name = namespace.rsplit(".", 1)[0] if "." in namespace else ""
        class_name = namespace.rsplit(".", 1)[-1] if namespace else Path(file_path).stem

        # Match SQL statement tags
        for tag_name in _SQL_TAGS:
            pattern = re.compile(
                rf'<{tag_name}\s[^>]*id\s*=\s*"([^"]+)"[^>]*>(.*?)</{tag_name}>',
                re.DOTALL | re.IGNORECASE,
            )
            for m in pattern.finditer(xml_content):
                stmt_id = m.group(1)
                raw_sql = m.group(2)
                clean_sql = self._clean_mybatis_sql(raw_sql)
                location = f"{class_name}.{stmt_id}" if stmt_id else class_name
                if clean_sql.strip():
                    mappings.extend(self._statement_mappings(clean_sql, tag_name, location))

        return FileAnalysisResult(
            source_file=file_path,
            package_name=package_name,
            imports=[],
            mappings=mappings,
        )


_SQL_KEYWORDS = {
    "SELECT", "WHERE", "SET", "VALUES", "INTO", "AS", "ON",
    "AND", "OR", "NOT", "NULL", "IN", "EXISTS", "BETWEEN",
    "LIKE", "ORDER", "GROUP", "HAVING", "LIMIT", "OFFSET",
    "UNION", "EXCEPT", "INTERSECT", "DUAL",
}
