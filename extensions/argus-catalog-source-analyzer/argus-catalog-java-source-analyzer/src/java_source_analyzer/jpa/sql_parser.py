# SPDX-License-Identifier: Apache-2.0
"""SQL/JPQL 문자열에서 테이블 이름과 접근 유형(R/W)을 추출하는 파서.

sqlglot 을 우선 쓰고, 파싱하지 못하거나 테이블을 못 찾으면 정규식으로 폴백한다.
``looks_like_sql`` 은 임의 문자열이 SQL 문인지(로그 문구 등 배제) 판별한다.
"""

from __future__ import annotations

import logging
import re

import sqlglot
from sqlglot import exp

from java_source_analyzer.java_strings import DYNAMIC_PLACEHOLDER
from java_source_analyzer.models import SqlTableRef

logger = logging.getLogger(__name__)

# 테이블 이름(따옴표/백틱 식별자, db.t / `db`.`t` 같은 점 구분 이름 포함)
_NAME = r'(?:[`"]?\w+[`"]?)(?:\.[`"]?\w+[`"]?)*'

# SQL 테이블 추출용 정규식(폴백)
# FROM a x, b y, c — 콤마로 나열된 FROM 항목 전체(첫 항목 + 꼬리)
_RE_FROM = re.compile(
    rf'\bFROM\s+({_NAME})((?:\s+(?:AS\s+)?\w+)?(?:\s*,\s*{_NAME}(?:\s+(?:AS\s+)?\w+)?)*)',
    re.IGNORECASE,
)
_RE_FROM_TAIL_ITEM = re.compile(rf',\s*({_NAME})')
_RE_JOIN = re.compile(
    rf'\bJOIN\s+(?:FETCH\s+)?({_NAME})', re.IGNORECASE
)
_RE_INSERT_INTO = re.compile(
    rf'\b(?:INSERT|REPLACE)\s+INTO\s+(?:TABLE\s+)?({_NAME})', re.IGNORECASE
)
_RE_TRUNCATE = re.compile(
    rf'\bTRUNCATE\s+(?:TABLE\s+)?({_NAME})', re.IGNORECASE
)
_RE_UPDATE = re.compile(
    rf'\bUPDATE\s+({_NAME})', re.IGNORECASE
)
_RE_DELETE_FROM = re.compile(
    rf'\bDELETE\s+FROM\s+({_NAME})', re.IGNORECASE
)
_RE_MERGE_INTO = re.compile(
    rf'\bMERGE\s+INTO\s+({_NAME})', re.IGNORECASE
)
# LOAD DATA [LOCAL] {INFILE|INPATH} '...' [OVERWRITE] INTO TABLE t — sqlglot 은 LOCAL INFILE 을
# 잘못 읽어 'INFILE' 을 테이블로 낸다. 적재 대상만 W 로 기록한다.
_RE_LOAD_DATA = re.compile(
    rf'\bLOAD\s+DATA\b.*?\bINTO\s+TABLE\s+({_NAME})', re.IGNORECASE | re.DOTALL
)

# JPQL 생성자 식(SELECT NEW com.x.Dto(a, b) ...) — sqlglot 이 파싱하지 못한다
_RE_JPQL_NEW = re.compile(r'\bNEW\s+[\w.$]+\s*\(', re.IGNORECASE)

# CTE 이름(WITH x AS (...)) — 정규식 폴백에서 테이블로 오인하지 않도록
_RE_CTE_NAME = re.compile(
    r'(?:\bWITH(?:\s+RECURSIVE)?|,)\s*([`"]?\w+[`"]?)\s+AS\s*\(', re.IGNORECASE
)
# JPQL 별칭(FROM Entity e / JOIN Entity AS e) — 경로 탐색 조인(e.orders) 판별용
_RE_JPQL_ALIAS = re.compile(
    r'\b(?:FROM|JOIN)\s+(?:FETCH\s+)?[\w.]+\s+(?:AS\s+)?(\w+)', re.IGNORECASE
)

# SQL 문으로 보이는 문자열(선행 주석·괄호, JDBC 호출 이스케이프 {call ..} 허용)
_RE_SQL_START = re.compile(
    r"^\s*(?:(?:--[^\n]*\n|/\*.*?\*/)\s*)*[({]*\s*\??\s*=?\s*"
    r"(?P<kw>SELECT|INSERT|UPDATE|DELETE|MERGE|WITH|CREATE|ALTER|DROP|TRUNCATE|REPLACE|UPSERT|"
    r"CALL|EXEC|EXECUTE|GRANT|REVOKE|SHOW|DESCRIBE|DESC|EXPLAIN|VALUES|BEGIN|DECLARE|"
    r"COMMIT|ROLLBACK|SAVEPOINT|SET|LOCK|USE|FROM|"
    # 적재·통계·메타데이터·이름변경 등 — 단어 하나만 있는 평문("Refresh")은 SQL 로 보지 않도록
    # 대상 토큰이 뒤따르는 형태만 허용
    r"LOAD\s+DATA|COPY|INVALIDATE\s+METADATA|COMMENT\s+ON|RENAME\s+(?:TABLE|USER)|"
    r"MSCK\s+REPAIR|OPTIMIZE\s+TABLE|COMPUTE\s+(?:INCREMENTAL\s+)?STATS|"
    r"(?:ANALYZE|REFRESH|ATTACH|DETACH|VACUUM|PRAGMA|UNLOAD)(?=\s+\S))(?!\w)",
    re.IGNORECASE | re.DOTALL,
)



# ---- 문장 구문 확인(로그성 문자열 배제) -------------------------------------------------------
# 첫 키워드만으로는 "Delete user cache"·"Update from users …"·"Copy finished" 같은 로그 문구를
# SQL 로 오인한다. 대표 DML 은 키워드 뒤의 최소 구문(DELETE FROM / UPDATE x SET / INSERT INTO …)
# 까지 확인한다. 그 밖의 문(DDL·TRUNCATE·CALL·SET 등)은 첫 키워드로만 판단한다.
_WS = r"(?:\s|/\*.*?\*/|--[^\n]*(?:\n|$))+"            # 공백·주석(힌트 /*+ … */ 포함)
_OWS = r"(?:\s|/\*.*?\*/|--[^\n]*(?:\n|$))*"
# 대상 이름 — 따옴표/백틱/대괄호 식별자, 점 구분, 동적 자리(%s·{x}·${x}·:x·?) 포함. SQL 키워드 제외.
_TGT = (r"(?!(?:SET|FROM|WHERE|INTO|VALUES|SELECT|USING|TO|ON|AS|JOIN)\b)"
        r"(?:[\w$#.`\"\[\]]|%s|%\(\w+\)s|\$?\{[^{}\s]*\}|:\w+|\?)+")
_ALIAS = rf"(?:{_WS}(?:AS{_WS})?(?!(?:SET|FROM|WHERE|USING|JOIN|INNER|LEFT|RIGHT|CROSS|FULL|NATURAL)\b)[A-Za-z_]\w*)?"
_COLS = r"(?:\s*\([^()]*\))?"
_STATEMENT_RULES = {
    "INSERT": re.compile(
        rf"INSERT{_WS}(?:(?:LOW_PRIORITY|DELAYED|HIGH_PRIORITY|IGNORE|OR{_WS}\w+){_WS})*"
        rf"(?:INTO\b|OVERWRITE\b|(?:ALL|FIRST){_WS}(?:INTO|WHEN)\b|{_TGT}{_COLS}{_OWS}(?:\(|VALUES\b|SELECT\b|SET\b))",
        re.IGNORECASE | re.DOTALL),
    "REPLACE": re.compile(
        rf"REPLACE{_WS}(?:(?:LOW_PRIORITY|DELAYED){_WS})?"
        rf"(?:INTO\b|{_TGT}{_COLS}{_OWS}(?:\(|VALUES\b|SELECT\b|SET\b))",
        re.IGNORECASE | re.DOTALL),
    "UPSERT": re.compile(rf"UPSERT{_WS}INTO\b", re.IGNORECASE | re.DOTALL),
    "UPDATE": re.compile(
        rf"UPDATE(?:{_OWS}\(|{_WS}(?:(?:LOW_PRIORITY|IGNORE|ONLY){_WS})*{_TGT}{_ALIAS}{_OWS}"
        rf"(?:SET\b|,|(?:(?:INNER|LEFT|RIGHT|CROSS|FULL|OUTER|NATURAL){_WS})*(?:STRAIGHT_)?JOIN\b))",
        re.IGNORECASE | re.DOTALL),
    "DELETE": re.compile(
        rf"DELETE{_WS}(?:(?:LOW_PRIORITY|QUICK|IGNORE){_WS}|TOP{_OWS}\(?{_OWS}\w+{_OWS}\)?{_OWS}(?:PERCENT{_WS})?)*"
        rf"(?:FROM\b|{_TGT}(?:{_OWS},{_OWS}{_TGT})*{_WS}FROM\b|{_TGT}{_ALIAS}{_WS}WHERE\b)",
        re.IGNORECASE | re.DOTALL),
    "MERGE": re.compile(
        rf"MERGE{_WS}(?:TOP{_OWS}\([^)]*\){_OWS})?(?:INTO\b|{_TGT}{_ALIAS}{_WS}USING\b)",
        re.IGNORECASE | re.DOTALL),
    # COPY t [(cols)] FROM|TO 'file'|STDIN|STDOUT|PROGRAM … / COPY (SELECT …) TO / COPY INTO t (Snowflake)
    "COPY": re.compile(
        rf"COPY(?:{_OWS}\(|{_WS}INTO\b|{_WS}{_TGT}{_COLS}{_WS}(?:FROM|TO){_WS}"
        r"(?:E?'|\"|STDIN\b|STDOUT\b|PROGRAM\b|\$|%|\?|:\w|\{|@|__dynamic_sql__))",
        re.IGNORECASE | re.DOTALL),
    "WITH": re.compile(
        rf"WITH{_WS}(?:RECURSIVE{_WS})?{_TGT}{_COLS}{_WS}AS{_OWS}(?:(?:NOT{_WS})?MATERIALIZED{_OWS})?\(",
        re.IGNORECASE | re.DOTALL),
    "VALUES": re.compile(rf"VALUES{_OWS}\(", re.IGNORECASE | re.DOTALL),
    "FROM": re.compile(  # HQL 축약형 FROM Entity [e] [WHERE …]
        rf"FROM{_WS}{_TGT}{_ALIAS}{_OWS}(?:$|;|WHERE\b|ORDER\b|GROUP\b|JOIN\b|INNER\b|LEFT\b|RIGHT\b|"
        r"CROSS\b|FULL\b|OUTER\b|FETCH\b|HAVING\b|LIMIT\b|UNION\b)",
        re.IGNORECASE | re.DOTALL),
}
# SELECT 목록에 나와도 연속 단어로 세지 않는 키워드
_SELECT_KEYWORDS = frozenset("""
ALL ANY AND AS ASC AT BETWEEN BY CASE COLLATE CURRENT DATE DESC DISTINCT DISTINCTROW DUAL ELSE END
ESCAPE EXISTS FALSE FILTER FIRST FOLLOWING FOR HIGH_PRIORITY ILIKE IN INTERVAL INTO IS LAST LIKE
LOCAL NEW NOT NULL NULLS OBJECT ON OR ORDER OVER PARTITION PERCENT PRECEDING RANGE ROW ROWS SOME
SQL_CALC_FOUND_ROWS SQL_NO_CACHE STRAIGHT_JOIN THEN TIES TIME TIMESTAMP TOP TRUE UNBOUNDED UNKNOWN
VALUE WHEN WITH WITHIN ZONE
""".split())
_RE_SELECT_TOKEN = re.compile(r"[A-Za-z_][\w$#]*|\S")
_RE_SQL_LITERAL = re.compile(r"'(?:[^'\\]|\\.|'')*'|\"[^\"]*\"|`[^`]*`|/\*.*?\*/|--[^\n]*", re.DOTALL)


def _max_bare_word_run(text: str) -> int:
    """키워드가 아닌 맨 단어가 공백만 사이에 두고 몇 개까지 연달아 나오는지(문자열·주석·인용 식별자 제외)."""
    best = run = 0
    for tok in _RE_SELECT_TOKEN.findall(_RE_SQL_LITERAL.sub(" 0 ", text)):
        if tok[0].isalpha() or tok[0] == "_":
            if tok.upper() in _SELECT_KEYWORDS:
                run = 0
            else:
                run += 1
                best = max(best, run)
        else:
            run = 0
    return best


def _select_ok(body: str) -> bool:
    """SELECT 문 — ``SELECT <목록> FROM x`` 이거나 FROM 없는 식 목록(``SELECT 1``·``SELECT now()``).

    "Select a file to upload" 처럼 키워드 아닌 단어가 연달아 나오는 평문은 거른다(별칭은 1개까지).
    """
    rest = body[len("SELECT"):]
    m = re.search(r"\bFROM\b", rest, re.IGNORECASE)
    if m:
        select_list = rest[:m.start()]
        return (bool(select_list.strip()) and bool(re.match(r"\s*\S", rest[m.end():]))
                and _max_bare_word_run(select_list) <= 2)
    return bool(rest.strip()) and _max_bare_word_run(rest) <= 1


def _statement_ok(body: str) -> bool:
    """``body`` (첫 키워드부터의 문자열)가 그 키워드 문의 최소 구문을 갖추었는지."""
    kw = re.match(r"[A-Za-z]+", body)
    if not kw:
        return True
    word = kw.group(0).upper()
    if word == "SELECT":
        return _select_ok(body)
    rule = _STATEMENT_RULES.get(word)
    return rule is None or bool(rule.match(body))


def looks_like_sql(text: str | None) -> bool:
    """문자열이 SQL/JPQL 문으로 시작하는지 — ``md.update("x".getBytes())``·``list.remove("a")`` 같은
    무관한 호출을 DB 접근(placeholder 행)으로 기록하지 않기 위한 판별. HQL 축약형 ``FROM Entity`` 허용."""
    if not text:
        return False
    text = text.lstrip("\ufeff")
    m = _RE_SQL_START.match(text)
    return bool(m) and _statement_ok(text[m.start("kw"):])


def _is_dynamic(name: str) -> bool:
    """동적 SQL 자리표시자가 포함된(정적으로 알 수 없는) 이름인지."""
    return DYNAMIC_PLACEHOLDER in name.lower()


def _is_valid_name(name: str) -> bool:
    """영숫자가 하나도 없는 이름(백틱 오파싱 결과 '`' 등)은 테이블이 아니다."""
    return any(c.isalnum() for c in name)


def _backticks_to_double_quotes(sql: str) -> str:
    """MySQL 백틱 식별자(`t`, `db`.`t`)를 표준 큰따옴표 식별자로 — 문자열 리터럴 안은 그대로.

    sqlglot 기본 방언은 백틱을 식별자로 읽지 못해 테이블 이름이 '`' 가 된다.
    """
    if "`" not in sql:
        return sql
    out: list[str] = []
    in_str = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if in_str:
            if ch == "\\" and i + 1 < n:      # MySQL 식 \' 이스케이프
                out.append(sql[i:i + 2])
                i += 2
                continue
            if ch == "'":
                in_str = False                 # '' 이스케이프는 닫고 곧바로 다시 연다
        elif sql.startswith("--", i) or sql.startswith("/*", i):
            # 주석은 그대로 보존 — 주석 안의 ' (예: -- it's) 를 문자열 시작으로 읽지 않는다
            end = sql.find("\n", i) if sql[i + 1] == "-" else sql.find("*/", i + 2)
            end = n if end < 0 else (end if sql[i + 1] == "-" else end + 2)
            out.append(sql[i:end])
            i = end
            continue
        elif ch == "'":
            in_str = True
        elif ch == "`":
            ch = '"'
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_jpql_constructors(sql: str) -> str:
    """``SELECT NEW com.x.Dto(o.id, u.name) FROM ...`` → ``SELECT o.id, u.name FROM ...``."""
    out: list[str] = []
    pos = 0
    while True:
        m = _RE_JPQL_NEW.search(sql, pos)
        if not m:
            break
        out.append(sql[pos:m.start()])
        depth, j = 1, m.end()
        while j < len(sql) and depth:
            if sql[j] == "(":
                depth += 1
            elif sql[j] == ")":
                depth -= 1
            j += 1
        out.append(sql[m.end():j - 1] if depth == 0 else sql[m.end():])
        pos = j
    out.append(sql[pos:])
    return "".join(out)


def _is_keyword(name: str, is_jpql: bool) -> bool:
    """FROM/JOIN 뒤에 온 이름이 SQL 키워드인지. JPQL 에서 대문자로 시작하는 혼합형 이름
    (``Order``·``Group``)은 엔티티 이름이므로 키워드로 보지 않는다."""
    if is_jpql and name[:1].isupper() and not name.isupper():
        return False
    return name.upper() in _SQL_KEYWORDS


# 대상 테이블을 바꾸는 문 — TRUNCATE/DROP/ALTER 도 쓰기(W)로 기록한다(읽기로 오인 방지).
WRITE_STATEMENT_TYPES = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create,
                         exp.TruncateTable, exp.Drop, exp.Alter)
_DDL_TABLE_KINDS = {"TABLE", "VIEW", "MATERIALIZED VIEW", ""}
READ_STATEMENT_TYPES = (exp.Select,)


def _clean_table_name(name: str) -> str:
    """테이블 이름에서 따옴표·백틱 제거(``"db"."t"`` → ``db.t``)."""
    return re.sub(r'[`"\']', "", name)


def _table_fqn(table: exp.Table) -> str:
    """sqlglot Table 노드의 ``catalog.db.name`` 이름(없는 부분 생략)."""
    parts = []
    if table.catalog:
        parts.append(table.catalog)
    if table.db:
        parts.append(table.db)
    if table.name:
        parts.append(table.name)
    return ".".join(parts)


class SqlParser:
    """SQL/JPQL 문자열에서 테이블 참조와 접근 유형을 추출한다."""

    def parse(self, sql: str, is_jpql: bool = False) -> list[SqlTableRef]:
        """SQL 또는 JPQL 문자열에서 테이블 참조를 추출한다.

        Args:
            sql: 파싱할 SQL/JPQL 문자열.
            is_jpql: True 면 JPQL 로 취급한다 — 생성자 식(SELECT NEW ..)을 벗기고 경로 탐색 조인을 제외한다.
                결과 이름은 엔티티 이름이며, 호출자가 ``entity_ref`` 로 표시해 나중에 테이블 이름으로 바꾼다.

        Returns:
            SqlTableRef 목록(쓰기 대상은 W, 그 외 참조 테이블은 R). 동적 이름·무효 이름은 제외.
        """
        if not sql or not sql.strip():
            return []

        sql = _backticks_to_double_quotes(sql)
        if is_jpql:
            sql = _strip_jpql_constructors(sql)

        load = _RE_LOAD_DATA.search(sql)
        if load:
            refs = [SqlTableRef(table_name=_clean_table_name(load.group(1)), access_type="W")]
        else:
            # sqlglot 우선, 실패(또는 테이블 없음)하면 정규식 폴백
            refs = self._parse_with_sqlglot(sql, is_jpql)
            if refs is None:
                refs = self._parse_with_regex(sql, is_jpql)
        # 동적 자리(문자열 연결의 변수 등)의 테이블은 이름을 알 수 없으므로 내보내지 않는다.
        # 영숫자가 없는 이름(따옴표 조각 등)도 테이블이 아니다.
        return [r for r in refs if not _is_dynamic(r.table_name) and _is_valid_name(r.table_name)]

    def _parse_with_sqlglot(self, sql: str, is_jpql: bool = False) -> list[SqlTableRef] | None:
        """sqlglot 으로 첫 문장을 파싱한다. 파싱 실패이거나 테이블이 하나도 없으면 None(정규식 폴백 신호)."""
        try:
            statements = sqlglot.parse(sql, error_level=sqlglot.ErrorLevel.IGNORE)
        except Exception:
            logger.debug("sqlglot parse failed for: %.100s", sql)
            return None

        if not statements or statements[0] is None:
            return None

        ast = statements[0]
        refs: list[SqlTableRef] = []
        seen: set[tuple[str, str]] = set()

        # 쓰기 대상 테이블 추출
        target_names: set[str] = set()
        if isinstance(ast, exp.Insert):
            table = ast.find(exp.Table)
            if table:
                name = _table_fqn(table)
                target_names.add(name)
        elif isinstance(ast, (exp.Update, exp.Delete)):
            table = ast.find(exp.Table)
            if table:
                name = _table_fqn(table)
                target_names.add(name)
        elif isinstance(ast, exp.Merge):
            if isinstance(ast.this, exp.Table):
                name = _table_fqn(ast.this)
                target_names.add(name)
        elif isinstance(ast, exp.Create):
            schema = ast.this
            if isinstance(schema, exp.Schema):
                table = schema.this
            else:
                table = schema
            if isinstance(table, exp.Table):
                target_names.add(_table_fqn(table))
        elif isinstance(ast, exp.Copy) and ast.args.get("kind"):
            # COPY t FROM ... 는 t 에 적재(쓰기), COPY t TO ... 는 읽기
            if isinstance(ast.this, exp.Table):
                target_names.add(_table_fqn(ast.this))
        elif isinstance(ast, exp.TruncateTable):
            target_names.update(_table_fqn(t) for t in ast.expressions if isinstance(t, exp.Table))
        elif isinstance(ast, (exp.Drop, exp.Alter)):
            kind = (ast.args.get("kind") or "").upper()
            if kind in _DDL_TABLE_KINDS:
                # sqlglot 버전에 따라 DROP 대상이 this·tables·expressions(복수 대상) 중 하나에 있다
                for t in [ast.this, *(ast.args.get("tables") or []), *(ast.expressions or [])]:
                    if isinstance(t, exp.Table):
                        target_names.add(_table_fqn(t))

        # 쓰기 대상은 W
        for name in target_names:
            if name and (name, "W") not in seen:
                refs.append(SqlTableRef(table_name=name, access_type="W"))
                seen.add((name, "W"))

        # CTE 별칭은 실제 테이블이 아니다(WITH r AS (...) SELECT * FROM r → r 제외)
        cte_names = {c.alias.lower() for c in ast.find_all(exp.CTE) if c.alias}
        # JPQL: FROM/JOIN 별칭 — ``JOIN u.orders o`` 같은 경로 탐색은 엔티티가 아니다
        aliases = (
            {t.alias.lower() for t in ast.find_all(exp.Table) if t.alias} if is_jpql else set()
        )

        # 나머지 모든 테이블은 소스(R)
        for table in ast.find_all(exp.Table):
            name = _table_fqn(table)
            if not name:
                continue
            if not table.db and not table.catalog and table.name.lower() in cte_names:
                continue
            if is_jpql and table.db and not table.catalog and table.db.lower() in aliases:
                continue
            if name in target_names:
                continue  # already added as W
            if (name, "R") not in seen:
                refs.append(SqlTableRef(table_name=name, access_type="R"))
                seen.add((name, "R"))

        return refs if refs else None

    def _parse_with_regex(self, sql: str, is_jpql: bool = False) -> list[SqlTableRef]:
        """정규식 기반 테이블 추출(폴백). INSERT/UPDATE/DELETE/MERGE/TRUNCATE 대상은 W, FROM/JOIN 은 R."""
        refs: list[SqlTableRef] = []
        seen: set[tuple[str, str]] = set()
        cte_names = {_clean_table_name(m.group(1)).lower() for m in _RE_CTE_NAME.finditer(sql)}
        aliases = {m.group(1).lower() for m in _RE_JPQL_ALIAS.finditer(sql)} if is_jpql else set()

        # Write targets
        for pattern in (_RE_INSERT_INTO, _RE_UPDATE, _RE_DELETE_FROM, _RE_MERGE_INTO, _RE_TRUNCATE):
            for match in pattern.finditer(sql):
                name = _clean_table_name(match.group(1))
                if name and (name, "W") not in seen:
                    refs.append(SqlTableRef(table_name=name, access_type="W"))
                    seen.add((name, "W"))

        # Read sources
        write_tables = {r.table_name for r in refs}
        for name in _read_candidates(sql):
            if not name or _is_keyword(name, is_jpql):
                continue
            if name in write_tables or name.lower() in cte_names:
                continue
            if is_jpql and "." in name and name.split(".", 1)[0].lower() in aliases:
                continue  # JPQL 경로 탐색 조인(u.orders)
            if (name, "R") not in seen:
                refs.append(SqlTableRef(table_name=name, access_type="R"))
                seen.add((name, "R"))

        return refs


def _read_candidates(sql: str) -> list[str]:
    """FROM(콤마로 나열된 항목 포함)·JOIN 뒤의 이름들(따옴표 제거)."""
    names: list[str] = []
    for match in _RE_FROM.finditer(sql):
        names.append(_clean_table_name(match.group(1)))
        names.extend(
            _clean_table_name(t.group(1)) for t in _RE_FROM_TAIL_ITEM.finditer(match.group(2))
        )
    names.extend(_clean_table_name(m.group(1)) for m in _RE_JOIN.finditer(sql))
    return names


# FROM/JOIN 뒤에 올 수 있지만 테이블 이름이 아닌 SQL 키워드
_SQL_KEYWORDS = {
    "SELECT", "WHERE", "SET", "VALUES", "INTO", "AS", "ON",
    "AND", "OR", "NOT", "NULL", "IN", "EXISTS", "BETWEEN",
    "LIKE", "ORDER", "GROUP", "HAVING", "LIMIT", "OFFSET",
    "UNION", "EXCEPT", "INTERSECT", "DUAL",
}
