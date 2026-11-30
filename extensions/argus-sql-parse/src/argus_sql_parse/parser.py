# SPDX-License-Identifier: Apache-2.0
"""SQLGlot 기반 SQL lineage 파서(Hive 계열 기본, trino/starrocks/impala 지원).

한 쿼리에서 다음을 추출한다:
- 소스 테이블(읽는 쪽: FROM/JOIN/MERGE USING)
- 타깃 테이블(쓰는 쪽: INSERT/CTAS/MERGE INTO)
- JOIN 관계(JoinInfo)
- 컬럼 단위 lineage(소스 컬럼 → 타깃 컬럼) 및 JOIN 키 컬럼쌍(JOIN_KEY/IMPLICIT_JOIN)
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel
from sqlglot.optimizer.scope import build_scope, traverse_scope

from argus_sql_parse.preprocess import is_relevant, preprocess
from argus_sql_parse.resolve import (
    branch_scopes,
    qualify_copy,
    stronger_transform,
    trace_column_sources,
    resolve_join_keys,
    resolve_projection_sources,
)

logger = logging.getLogger(__name__)


@dataclass
class ColumnRef:
    """특정 테이블의 컬럼 참조. 테이블을 특정할 수 없으면 ``table`` 은 빈 문자열."""

    table: str
    column: str


@dataclass
class ColumnLineageEntry:
    """소스 컬럼 → 타깃 컬럼 매핑 1건.

    JOIN_KEY/IMPLICIT_JOIN 엔트리는 데이터 흐름이 아니라 조인키 쌍이다(source=한쪽, target=다른 쪽).
    """

    source: ColumnRef
    target: ColumnRef
    transform_type: str  # DIRECT, AGGREGATION, EXPRESSION, JOIN_KEY, IMPLICIT_JOIN


@dataclass
class JoinInfo:
    """테이블 간 JOIN 관계. ``left_table`` 은 ON 절에서 추정하며 못 찾으면 빈 문자열."""

    left_table: str
    right_table: str
    join_type: str  # "<side|kind> JOIN"(예: "LEFT JOIN", "INNER JOIN", "CROSS JOIN") 또는 "JOIN"
    condition: str


@dataclass
class QueryLineageResult:
    """SQL 한 문장에서 추출한 lineage 정보 전체."""

    source_tables: list[str] = field(default_factory=list)
    target_tables: list[str] = field(default_factory=list)
    joins: list[JoinInfo] = field(default_factory=list)
    column_lineages: list[ColumnLineageEntry] = field(default_factory=list)
    # ``db.table`` 이름(source_tables·target_tables 와 같은 표기) → SQL 에 적힌 카탈로그(3단 이름
    # ``catalog.db.table`` 의 첫 부분). 카탈로그 없이 쓴 테이블은 없다. 한 문장에서 같은 이름을 서로 다른
    # 카탈로그로 쓰면 어느 쪽인지 정할 수 없어 뺀다.
    table_catalogs: dict[str, str] = field(default_factory=dict)


class HiveLineageParser:
    """SQLGlot AST 기반 lineage 파서. 인스턴스 상태가 없어 공유해도 된다."""

    WRITE_OPERATIONS = (
        exp.Insert,
        exp.Create,
        exp.Merge,
    )

    AGGREGATE_FUNCTIONS = {
        "SUM", "COUNT", "AVG", "MIN", "MAX",
        "STDDEV", "VARIANCE", "COLLECT_LIST", "COLLECT_SET",
        "PERCENTILE", "PERCENTILE_APPROX", "NTILE",
        "FIRST_VALUE", "LAST_VALUE", "LEAD", "LAG",
        "ROW_NUMBER", "RANK", "DENSE_RANK",
    }

    def parse(
        self, sql: str, dialect: str = "hive",
        target_schema: Mapping[str, Sequence[str]] | None = None,
    ) -> QueryLineageResult | None:
        """SQL 한 문장을 파싱해 lineage/관계 정보를 추출한다(여러 문장이면 첫 문장만).

        ``target_schema`` — 출력 테이블의 실제 컬럼 순서(``{"db.t": ["c1", "c2", …]}``, 파티션 컬럼 제외).
        컬럼 목록 없는 ``INSERT INTO t SELECT …`` 는 SELECT 식이 **위치**로 대상 컬럼에 들어가므로,
        이 값이 있으면 위치로 매핑한다(없으면 SELECT 의 명시 이름으로 추정 — 이름이 다르면 틀릴 수 있다).
        Hive hook 은 WriteEntity 의 테이블 컬럼을 ``outputColumns`` 로 보낸다.

        DB 특화 구문에 견고하도록 적용한다:
          ② 전처리 — dialect 별 고유 구문 정리. impala 는 검증된 sqlglot_impala 전처리 재사용
             (STRAIGHT_JOIN/UPSERT/힌트/관리문), 그 외는 비표준 bracket 힌트 제거.
          ① 에러 허용 — 지정 dialect → hive → ``ErrorLevel.IGNORE`` 3단 폴백(최종 안전망).
        파싱 불가이거나 lineage 무관 문장이면 None 을 반환한다.
        """
        if not is_relevant(sql, dialect):                    # impala 관리문 등 빠른 skip
            logger.debug("lineage 무관 문장 skip(전처리 단계): dialect=%s", dialect)
            return None
        sql = preprocess(sql, dialect)                       # ② dialect-aware 전처리
        # impala 는 hive dialect 로 파싱(전처리가 impala 고유 구문을 hive 호환으로 변환).
        parse_dialect = "hive" if dialect == "impala" else dialect
        statements = self._tolerant_parse(sql, parse_dialect)  # ① 폴백
        if not statements:
            logger.debug("파싱 결과 문장 없음: dialect=%s", parse_dialect)
            return None

        # 첫 문장만 처리한다
        ast = statements[0]
        if ast is None:
            return None

        # lineage 무관 문장(순수 DDL, USE, SET 등) skip
        if not self._is_lineage_relevant(ast):
            logger.debug("lineage 무관 문장 skip(AST 단계): dialect=%s type=%s",
                         parse_dialect, type(ast).__name__)
            return None

        result = QueryLineageResult()
        result.target_tables = self._extract_target_tables(ast)
        result.source_tables = self._extract_source_tables(ast)
        result.table_catalogs = self._table_catalogs(ast)
        result.joins = self._extract_joins(ast)
        result.column_lineages = self._extract_column_lineage(
            ast, result.target_tables, parse_dialect, target_schema,
        )

        # Extract JOIN key columns and add as JOIN_KEY lineage entries.
        # 전처리로 hive 호환이므로 impala 는 hive 로 파싱/해소한다(parse_dialect).
        join_key_entries = self._extract_join_key_columns(ast, parse_dialect)
        result.column_lineages.extend(join_key_entries)

        logger.debug(
            "lineage 파싱 완료: dialect=%s statements=%d sources=%d targets=%d joins=%d "
            "column_lineages=%d join_keys=%d",
            parse_dialect, len(statements), len(result.source_tables), len(result.target_tables),
            len(result.joins), len(result.column_lineages), len(join_key_entries),
        )
        return result

    @staticmethod
    def _tolerant_parse(sql: str, dialect: str):
        """3단 폴백 파싱 — 지정 dialect(커스텀 포함) → hive → ErrorLevel.IGNORE.

        DB 고유 구문으로 한 토큰만 깨져도 statement 전체가 실패하는 sqlglot 특성을 완화한다.
        앞 두 단계가 실패하면 마지막으로 에러를 무시하고 가능한 만큼 파싱(최소한 JOIN 보존 시도).
        """
        for d in (dialect, "hive"):
            try:
                return sqlglot.parse(sql, dialect=d)
            except Exception as e:
                logger.debug("파싱 실패, 다음 폴백 시도: dialect=%s error=%s", d, e)
                continue
        try:  # ① 최종 안전망 — 미지 토큰 무시
            return sqlglot.parse(sql, dialect=dialect, error_level=ErrorLevel.IGNORE)
        except Exception:
            logger.warning("Failed to parse SQL: %.200s", sql)
            return None

    def _is_lineage_relevant(self, ast: exp.Expression) -> bool:
        """lineage 를 만드는 문장인지(SELECT, INSERT, CTAS/CREATE VIEW AS, MERGE, 집합연산)."""
        if isinstance(ast, (exp.Select, exp.Merge)):
            return True
        # UNION/EXCEPT/INTERSECT — 최상위 집합연산도 SELECT 브랜치를 가지므로 lineage 대상.
        if isinstance(ast, exp.SetOperation):
            return ast.find(exp.Select) is not None
        if isinstance(ast, exp.Insert):
            return True
        if isinstance(ast, exp.Create):
            # CREATE TABLE ... AS SELECT
            return ast.find(exp.Select) is not None
        return False

    def _extract_target_tables(self, ast: exp.Expression) -> list[str]:
        """쓰기 대상 테이블 추출(INSERT INTO/OVERWRITE, CREATE TABLE/VIEW, MERGE INTO)."""
        targets: list[str] = []

        if isinstance(ast, exp.Insert):
            # 쓰기 대상은 Insert.this 가 테이블(또는 컬럼목록 Schema(Table))일 때만. ``ast.find`` 로
            # 첫 Table 을 잡으면 ``INSERT OVERWRITE [LOCAL] DIRECTORY '/x' SELECT ... FROM db.src``
            # (this=Directory)에서 소스 db.src 를 타깃으로 오인한다 — 디렉터리/파일 출력은 타깃 없음.
            table = ast.this
            if isinstance(table, exp.Schema):
                table = table.this
            if isinstance(table, exp.Table) and isinstance(table.this, exp.Identifier):
                targets.append(self._table_name(table))
        elif isinstance(ast, exp.Create):
            table = ast.this
            if isinstance(table, exp.Schema):
                table = table.this
            if isinstance(table, exp.Table):
                targets.append(self._table_name(table))
        elif isinstance(ast, exp.Merge):
            table = ast.this
            if isinstance(table, exp.Table):
                targets.append(self._table_name(table))

        return list(dict.fromkeys(targets))

    def _extract_source_tables(self, ast: exp.Expression) -> list[str]:
        """읽기 대상(소스) 테이블 추출(FROM/JOIN 절, MERGE USING). 타깃과 같은 이름은 제외.

        CTE 별칭(``WITH c AS (...)`` 의 ``c``)은 물리 테이블이 아니므로 제외한다 — CTE 본문의
        실제 테이블은 본문 SELECT 순회로 이미 수집된다(별칭을 남기면 ``c → target`` 유령 엣지).
        """
        sources: list[str] = []
        target_set = set(self._extract_target_tables(ast))
        cte_names = self._cte_names(ast)

        def add(table: exp.Table) -> None:
            if self._is_cte_ref(table, cte_names):
                return
            name = self._table_name(table)
            if name and name not in target_set:
                sources.append(name)

        # MERGE INTO t USING s — USING 이 물리 테이블이면 그것이 소스(서브쿼리면 아래 SELECT 순회).
        if isinstance(ast, exp.Merge):
            using = ast.args.get("using")
            if isinstance(using, exp.Table):
                add(using)

        # 모든 SELECT 브랜치를 본다 — UNION/EXCEPT/INTERSECT 는 브랜치가 여러 개라
        # ast.find(Select)(첫 브랜치만) 로는 뒤 브랜치 소스 테이블을 놓친다.
        for select in ast.find_all(exp.Select):
            for table in select.find_all(exp.Table):
                add(table)

        return list(dict.fromkeys(sources))

    @staticmethod
    def _cte_names(ast: exp.Expression) -> set[str]:
        """쿼리에 정의된 CTE 별칭(소문자)."""
        return {cte.alias_or_name.lower() for cte in ast.find_all(exp.CTE) if cte.alias_or_name}

    @staticmethod
    def _is_cte_ref(table: exp.Table, cte_names: set[str]) -> bool:
        """db 한정 없는 테이블 참조가 CTE 별칭이면 True(물리 테이블 아님)."""
        return bool(cte_names) and not table.db and table.name.lower() in cte_names

    def _extract_joins(self, ast: exp.Expression) -> list[JoinInfo]:
        """JOIN 노드마다 JoinInfo 를 만든다(조건은 hive 문법 문자열).

        오른쪽 테이블은 JOIN 노드의 첫 Table, 왼쪽 테이블은 ON 절 컬럼 중 오른쪽과 다른
        첫 테이블로 추정한다(별칭은 평면 alias_map 으로 해소).
        """
        joins: list[JoinInfo] = []
        alias_map = self._build_alias_map(ast)

        for join_node in ast.find_all(exp.Join):
            join_type = self._get_join_type(join_node)
            right_table_node = join_node.find(exp.Table)
            if not right_table_node:
                continue
            right_table = self._table_name(right_table_node)

            # Try to resolve the left side from the ON condition
            left_table = ""
            on_clause = join_node.args.get("on")
            condition_str = ""
            if on_clause:
                condition_str = on_clause.sql(dialect="hive")
                # Find columns in the ON clause to determine the left table
                for col in on_clause.find_all(exp.Column):
                    resolved = self._resolve_table(col, alias_map)
                    if resolved and resolved != right_table:
                        left_table = resolved
                        break

            joins.append(JoinInfo(
                left_table=left_table,
                right_table=right_table,
                join_type=join_type,
                condition=condition_str,
            ))

        return joins

    def _extract_join_key_columns(
        self, ast: exp.Expression, dialect: str = "hive",
    ) -> list[ColumnLineageEntry]:
        """JOIN 키 컬럼쌍을 JOIN_KEY/IMPLICIT_JOIN 엔트리로 추출한다.

        scope/qualify 기반 해소를 먼저 시도한다 — CTE/서브쿼리 별칭을 물리 테이블로 풀고,
        상관 서브쿼리 외부참조를 조인키에서 제외한다(``resolve.resolve_join_keys``).
        qualify 또는 scope 구성이 실패(미해결 컬럼 등)하면 기존 평면 해소로 폴백한다(회귀 없음).
        """
        resolved = resolve_join_keys(ast, dialect)
        if resolved is not None:
            # qualify 가 식별자를 소문자로 정규화하므로 원본 표기로 복원 — source_tables 와 일치.
            t_case, c_case = self._case_map(ast)
            entries: list[ColumnLineageEntry] = []
            for lt, lc, rt, rc, kind in resolved:
                lt, rt = t_case.get(lt.lower(), lt), t_case.get(rt.lower(), rt)
                lc, rc = c_case.get(lc.lower(), lc), c_case.get(rc.lower(), rc)
                # 명시(JOIN ON)=JOIN_KEY, 암묵(WHERE 등치)=IMPLICIT_JOIN — confidence 구분용.
                entries.append(ColumnLineageEntry(
                    source=ColumnRef(table=lt, column=lc),
                    target=ColumnRef(table=rt, column=rc),
                    transform_type="IMPLICIT_JOIN" if kind == "implicit" else "JOIN_KEY",
                ))
            return entries
        return self._extract_join_key_columns_flat(ast)

    def _extract_join_key_columns_flat(self, ast: exp.Expression) -> list[ColumnLineageEntry]:
        """평면 alias_map 기반 JOIN 키 추출 — scope 해소(qualify) 실패 시 폴백.

        두 가지 신호를 본다:
        1. 명시적 ``JOIN ... ON a.id = b.id`` 의 ON 등치.
        2. 암묵 조인 — ``FROM a, b WHERE a.x = b.y`` 처럼 WHERE 절의 서로 다른 테이블
           참조 간 컬럼 등치. (같은 테이블 참조의 등치 ``a.x = a.y`` 는 필터이므로 제외.)

        CTE/서브쿼리 별칭은 물리 테이블로 풀지 못한다(별칭 그대로 기록). 그 한계 때문에
        ``resolve_join_keys`` 를 우선하고, 이건 어디까지나 최후 폴백이다.
        ON/WHERE 에 같은 쌍이 중복돼도 한 번만 담는다(무방향 dedup).
        """
        entries: list[ColumnLineageEntry] = []
        alias_map = self._build_alias_map(ast)
        seen: set = set()

        def add(eq: exp.EQ, from_where: bool) -> None:
            left_expr, right_expr = eq.left, eq.right
            if not isinstance(left_expr, exp.Column) or not isinstance(right_expr, exp.Column):
                return  # 컬럼=리터럴 등은 조인키 아님
            if from_where:
                # 암묵 조인은 서로 다른 테이블 참조(별칭) 간 등치만 — 같은 테이블 필터 제외.
                lq, rq = left_expr.table, right_expr.table
                if not lq or not rq or lq == rq:
                    return
            lt = self._resolve_table(left_expr, alias_map)
            rt = self._resolve_table(right_expr, alias_map)
            left_ref = (lt, left_expr.name)
            right_ref = (rt, right_expr.name)
            if left_ref == right_ref:
                return  # x = x
            key = tuple(sorted([left_ref, right_ref]))  # 무방향 dedup
            if key in seen:
                return
            seen.add(key)
            # 명시(JOIN ON)=JOIN_KEY, 암묵(WHERE 등치)=IMPLICIT_JOIN — confidence 구분용.
            entries.append(ColumnLineageEntry(
                source=ColumnRef(table=lt, column=left_expr.name),
                target=ColumnRef(table=rt, column=right_expr.name),
                transform_type="IMPLICIT_JOIN" if from_where else "JOIN_KEY",
            ))

        # 1) 명시적 JOIN ... ON
        for join_node in ast.find_all(exp.Join):
            on_clause = join_node.args.get("on")
            if on_clause is None:
                continue
            for eq in on_clause.find_all(exp.EQ):
                add(eq, from_where=False)

        # 2) 암묵 조인 — WHERE 절의 cross-table 컬럼 등치
        for where in ast.find_all(exp.Where):
            for eq in where.find_all(exp.EQ):
                add(eq, from_where=True)

        return entries

    def _extract_column_lineage(
        self, ast: exp.Expression, target_tables: list[str], dialect: str = "hive",
        target_schema: Mapping[str, Sequence[str]] | None = None,
    ) -> list[ColumnLineageEntry]:
        """SELECT → INSERT/CREATE(및 MERGE) 매핑에서 컬럼 단위 lineage 를 추출한다.

        - 소스 컬럼은 qualify/scope 로 CTE·서브쿼리를 통과시켜 **물리 테이블**까지 해소한다
          (CTE 별칭을 테이블로 남기지 않음). qualify 실패 시 평면 alias_map 폴백.
        - UNION/EXCEPT/INTERSECT 는 모든 가지를 위치(i번째 컬럼) 기준으로 매핑한다.
        - MERGE 는 WHEN 절(UPDATE SET / INSERT VALUES)에서 매핑한다.
        """
        if isinstance(ast, exp.Merge):
            return self._extract_merge_column_lineage(ast, target_tables, dialect)

        branches = self._select_branches(ast)
        if not branches:
            return []

        target_table = target_tables[0] if target_tables else ""
        alias_map = self._build_alias_map(ast)
        cte_names = self._cte_names(ast)
        t_case, c_case = self._case_map(ast)

        # qualify 사본의 SELECT 가지 스코프 — 원본 가지와 개수·projection 수가 같을 때만 사용.
        q_branches: list = [None] * len(branches)
        q = qualify_copy(ast, dialect)
        if q is not None:
            try:
                scopes = traverse_scope(q)
                root = scopes[-1] if scopes else None
                qb = branch_scopes(root) if root is not None else []
                if len(qb) == len(branches):
                    q_branches = [
                        s if len(s.expression.selects) == len(b.expressions) else None
                        for s, b in zip(qb, branches)
                    ]
            except Exception as e:  # scope 구성 실패 → 평면 폴백
                logger.debug("scope build failed, flat column lineage: %s", e)

        # Get target column names from INSERT INTO ... (col1, col2, ...)
        target_columns = self._get_insert_columns(ast)
        # 컬럼 목록 없는 INSERT — 호출자가 준 대상 테이블 스키마(위치 순서)가 있으면 그것으로 매핑
        if not target_columns and isinstance(ast, exp.Insert) and target_schema:
            target_columns = self._schema_columns(target_schema, target_table)
        # 동적 파티션 키(``PARTITION (dt)`` / ``PARTITION (y='2024', m)`` 의 m) — SELECT 의 마지막
        # 식들이 이 키로 들어간다. 명시 컬럼 목록이 있으면 그 뒤에 이어 붙인다(값 있는 정적 키는 제외).
        dynamic_keys = self._dynamic_partition_keys(ast)
        if target_columns and dynamic_keys:
            target_columns = target_columns + dynamic_keys
        # 출력 컬럼명은 별칭/컬럼 참조로 명시된 것만 — ``count(*)`` 같은 비명시 식은 None.
        # 엔진별 합성명(_c0/_col0 …)을 추측해 저장하면 실제 컬럼과 맞지 않는 가짜 lineage 가 된다.
        first_names = [self._explicit_name(e) for e in branches[0].expressions]
        first_star = self._first_star(branches[0])

        entries: list[ColumnLineageEntry] = []
        seen: set = set()

        def add(entry: ColumnLineageEntry) -> None:
            key = (entry.source.table, entry.source.column, entry.target.table,
                   entry.target.column, entry.transform_type)
            if key not in seen:
                seen.add(key)
                entries.append(entry)

        for select, scope in zip(branches, q_branches):
            branch_star = self._first_star(select)
            for i, select_expr in enumerate(select.expressions):
                # ``*`` / ``t.*`` 프로젝션은 컬럼 매핑이 아니다(스키마 없이는 폭을 모름).
                if self._is_star(select_expr):
                    continue
                # 앞에 ``*`` 가 있으면 위치 기반 이름 대응이 어긋난다.
                # - 명시 타깃 컬럼 목록: 각 가지는 자기 가지의 ``*`` 에만 영향받는다.
                # - 첫 가지 이름을 따르는 집합연산: 첫 가지의 ``*`` 도 이름 위치를 밀어낸다.
                own_star_before = branch_star is not None and branch_star < i
                # Determine the target column name (집합연산은 첫 가지 이름을 따름)
                n_exprs = len(select.expressions)
                dyn_pos = i - (n_exprs - len(dynamic_keys))
                if target_columns and i < len(target_columns):
                    target_col_name = None if own_star_before else target_columns[i]
                elif not target_columns and dynamic_keys and dyn_pos >= 0:
                    # 컬럼 목록 없는 동적 파티션: 마지막 n 개 식 → 파티션 키(뒤에서부터의 위치).
                    # 이 식 뒤에 ``*`` 가 있으면 끝에서의 위치를 알 수 없다.
                    star_after = any(self._is_star(e) for e in select.expressions[i + 1:])
                    target_col_name = None if star_after else dynamic_keys[dyn_pos]
                elif select is branches[0]:
                    target_col_name = first_names[i]
                elif i < len(first_names):
                    first_star_before = first_star is not None and first_star < i
                    target_col_name = (
                        None if own_star_before or first_star_before else first_names[i])
                else:
                    target_col_name = None
                if not target_col_name:
                    continue  # 타깃 컬럼명을 특정할 수 없음(합성명 _colN 저장 금지)

                target_ref = ColumnRef(table=target_table, column=target_col_name)

                # Extract source columns from the expression
                actual_expr = select_expr.this if isinstance(select_expr, exp.Alias) else select_expr
                transform = self._classify_transform(actual_expr)
                if scope is not None:
                    q_expr = scope.expression.selects[i]
                    q_expr = q_expr.this if isinstance(q_expr, exp.Alias) else q_expr
                    # 원본 컬럼마다 CTE·서브쿼리 안에서 한 변환까지 반영(DEF-007)
                    traced = self._resolve_scoped_columns(q_expr, scope, t_case, c_case)
                    sources = [(ref, stronger_transform(transform, t)) for ref, t in traced]
                else:
                    sources = [(ref, transform) for ref in self._extract_source_columns(
                        actual_expr, alias_map, cte_names,
                        default_table=self._sole_from_table(select, cte_names), owner=select)]

                # 상수·``count(*)`` 처럼 소스 컬럼 참조가 없는 식은 컬럼 lineage 가 아니다(저장 안 함).
                for src, src_transform in sources:
                    if src.column and src.column != "*":
                        add(ColumnLineageEntry(source=src, target=target_ref, transform_type=src_transform))

        return entries

    def _extract_merge_column_lineage(
        self, ast: exp.Merge, target_tables: list[str], dialect: str = "hive",
    ) -> list[ColumnLineageEntry]:
        """MERGE INTO t USING s ... WHEN 절 → 컬럼 lineage.

        ``UPDATE SET col = expr`` 와 ``INSERT (cols) VALUES (exprs)`` 를 (expr 의 소스 컬럼 → col) 로
        매핑한다. USING 이 서브쿼리면 qualify/scope 로 물리 테이블까지 해소한다.
        타깃 자기 참조(``SET v = t.v + s.v`` 의 ``t.v``)는 데이터흐름이 아니므로 제외한다.
        """
        target_table = target_tables[0] if target_tables else ""
        target_node = ast.this
        target_aliases: set[str] = set()
        if isinstance(target_node, exp.Table):
            target_aliases = {target_node.alias_or_name.lower(),
                              self._table_name(target_node).lower()}

        using = ast.args.get("using")
        using_alias = using.alias_or_name.lower() if using is not None else ""
        t_case, c_case = self._case_map(ast)

        # USING 서브쿼리 → (qualify 사본의) 스코프. 실패하면 서브쿼리 컬럼은 테이블 미상("").
        using_scope = None
        if isinstance(using, exp.Subquery):
            q = qualify_copy(ast, dialect)
            q_using = q.args.get("using") if q is not None else None
            if isinstance(q_using, exp.Subquery):
                try:
                    using_scope = build_scope(q_using.this)
                except Exception as e:
                    logger.debug("merge using scope failed: %s", e)

        def sources_of(expr: exp.Expression) -> list[ColumnRef]:
            refs: list[ColumnRef] = []
            for col in expr.find_all(exp.Column):
                qual = (col.table or "").lower()
                if qual and qual == using_alias:
                    if isinstance(using, exp.Table):
                        refs.append(ColumnRef(table=self._table_name(using), column=col.name))
                        continue
                    if using_scope is not None:
                        resolved = resolve_projection_sources(using_scope, col.name)
                        if resolved:
                            refs.extend(
                                ColumnRef(table=t_case.get(t.lower(), t),
                                          column=c_case.get(c.lower(), c))
                                for t, c in resolved
                            )
                            continue
                elif qual and qual in target_aliases:
                    continue  # 타깃 자기 참조 — 데이터흐름 아님
                refs.append(ColumnRef(table="", column=col.name))
            return refs

        entries: list[ColumnLineageEntry] = []
        seen: set = set()

        def add(src_expr: exp.Expression, target_col: str) -> None:
            target_ref = ColumnRef(table=target_table, column=target_col)
            transform = self._classify_transform(src_expr)
            if not target_col:
                return  # 타깃 컬럼명 미상(INSERT 컬럼 목록 없음) — 합성명 저장 금지
            # 소스 컬럼이 없으면(상수, 타깃 자기 참조뿐인 SET v = t.v) lineage 아님
            refs = [r for r in sources_of(src_expr) if r.column and r.column != "*"]
            for ref in refs:
                key = (ref.table, ref.column, target_col, transform)
                if key not in seen:
                    seen.add(key)
                    entries.append(ColumnLineageEntry(
                        source=ref, target=target_ref, transform_type=transform,
                    ))

        whens = ast.args.get("whens")
        for when in (whens.expressions if whens is not None else []):
            then = when.args.get("then")
            if isinstance(then, exp.Update):
                for eq in then.expressions:
                    if isinstance(eq, exp.EQ) and isinstance(eq.this, exp.Column):
                        add(eq.expression, eq.this.name)
            elif isinstance(then, exp.Insert):
                cols = then.this.expressions if isinstance(then.this, exp.Tuple) else []
                vals = then.expression.expressions if isinstance(then.expression, exp.Tuple) else []
                for i, val in enumerate(vals):
                    add(val, cols[i].name if i < len(cols) else "")
        return entries

    def _resolve_scoped_columns(
        self, q_expr: exp.Expression, scope, t_case: dict, c_case: dict,
    ) -> list[tuple[ColumnRef, str]]:
        """qualify 된 projection 의 컬럼들을 물리 (table, col) 로 해소(원본 대소문자 복원).

        각 원본 컬럼에 CTE·서브쿼리를 거치며 한 변환 중 가장 강한 유형을 붙인다(바깥 식의 유형은 호출자가 합친다,
        DEF-007). 직접 참조한 물리 테이블 컬럼은 DIRECT.
        """
        refs: dict[tuple[str, str], tuple[ColumnRef, str]] = {}

        def put(ref: ColumnRef, transform: str) -> None:
            key = (ref.table, ref.column)
            prev = refs.get(key)
            refs[key] = (ref, stronger_transform(prev[1], transform) if prev else transform)

        for col in q_expr.find_all(exp.Column):
            traced = trace_column_sources(scope, col.table, col.name, self._classify_transform)
            if traced:
                for (t, c), transform in traced.items():
                    put(ColumnRef(table=t_case.get(t.lower(), t), column=c_case.get(c.lower(), c)), transform)
            else:
                # 미해결(비한정 다중 소스·외부 상관 참조 등) — 테이블 미상("")으로 둔다(별칭/CTE명 금지).
                put(ColumnRef(table="", column=c_case.get(col.name.lower(), col.name)), "DIRECT")
        return list(refs.values())

    @staticmethod
    def _select_branches(ast: exp.Expression) -> list[exp.Select]:
        """타깃에 값을 공급하는 최상위 쿼리의 SELECT 가지 목록(집합연산이면 모든 가지)."""
        if isinstance(ast, (exp.Insert, exp.Create)):
            query = ast.args.get("expression")
        else:
            query = ast

        def walk(node) -> list[exp.Select]:
            if isinstance(node, exp.Subquery):
                return walk(node.this)
            if isinstance(node, exp.Select):
                return [node]
            if isinstance(node, exp.SetOperation):
                return walk(node.left) + walk(node.right)
            return []

        branches = walk(query) if query is not None else []
        if not branches:
            first = ast.find(exp.Select)
            branches = [first] if first is not None else []
        return branches

    @staticmethod
    def _explicit_name(select_expr: exp.Expression) -> str | None:
        """별칭 또는 컬럼 참조로 명시된 출력 컬럼명. 비명시 식(``count(*)``, 상수 등)은 None."""
        if isinstance(select_expr, exp.Alias):
            return select_expr.alias or None
        if isinstance(select_expr, exp.Column) and not isinstance(select_expr.this, exp.Star):
            return select_expr.name or None
        return None

    @staticmethod
    def _is_star(select_expr: exp.Expression) -> bool:
        return isinstance(select_expr, exp.Star) or (
            isinstance(select_expr, exp.Column) and isinstance(select_expr.this, exp.Star))

    @classmethod
    def _first_star(cls, select: exp.Select) -> int | None:
        return next((i for i, e in enumerate(select.expressions) if cls._is_star(e)), None)

    def _case_map(self, ast: exp.Expression) -> tuple[dict[str, str], dict[str, str]]:
        """소문자 → 원본 표기 맵(테이블명, 컬럼명). qualify 정규화(소문자화) 복원용."""
        tables: dict[str, str] = {}
        cols: dict[str, str] = {}
        for t in ast.find_all(exp.Table):
            name = self._table_name(t)
            if name:
                tables.setdefault(name.lower(), name)
        for c in ast.find_all(exp.Column):
            if c.name:
                cols.setdefault(c.name.lower(), c.name)
        return tables, cols

    # -------------------------------------------------------------------------
    # Helper methods
    # -------------------------------------------------------------------------

    def _table_catalogs(self, ast: exp.Expression) -> dict[str, str]:
        """``db.table`` 이름 → SQL 에 적힌 카탈로그. 같은 이름이 서로 다른 카탈로그로 쓰이면 뺀다."""
        found: dict[str, str] = {}
        conflict: set[str] = set()
        for table in ast.find_all(exp.Table):
            catalog = table.catalog
            name = self._table_name(table)
            if not catalog or not name:
                continue
            prev = found.setdefault(name, catalog)
            if prev.lower() != catalog.lower():
                conflict.add(name)
        for name in conflict:
            found.pop(name, None)
        return found

    def _table_name(self, table: exp.Table) -> str:
        """``db.table`` 이름(카탈로그 파트는 버린다; db 없으면 ``table``)."""
        parts = []
        if table.db:
            parts.append(table.db)
        if table.name:
            parts.append(table.name)
        return ".".join(parts)

    def _build_alias_map(self, ast: exp.Expression) -> dict[str, str]:
        """테이블 별칭 → ``db.table`` 맵(``db.table`` 자신도 키로 넣는다). 스코프 무시 평면 맵."""
        alias_map: dict[str, str] = {}
        for table in ast.find_all(exp.Table):
            name = self._table_name(table)
            if table.alias:
                alias_map[table.alias] = name
            if name:
                alias_map[name] = name
        return alias_map

    def _resolve_table(self, col: exp.Column, alias_map: dict[str, str]) -> str:
        """컬럼 한정자(별칭)를 alias_map 으로 테이블명으로 푼다. 한정자 없으면 "", 미지 별칭은 그대로."""
        if col.table:
            return alias_map.get(col.table, col.table)
        return ""

    def _get_join_type(self, join_node: exp.Join) -> str:
        """JOIN 종류 문자열 — side(LEFT/RIGHT/FULL) 우선, 없으면 kind(INNER/CROSS 등), 둘 다 없으면 "JOIN"."""
        if join_node.side:
            return f"{join_node.side} JOIN"
        if join_node.kind:
            return f"{join_node.kind} JOIN"
        return "JOIN"

    @staticmethod
    def _dynamic_partition_keys(ast: exp.Expression) -> list[str]:
        """``INSERT ... PARTITION (k1='v', k2, ...)`` 의 값 없는(동적) 파티션 키 — 선언 순서대로."""
        if not isinstance(ast, exp.Insert):
            return []
        target = ast.this
        if isinstance(target, exp.Schema):
            target = target.this
        part = target.args.get("partition") if isinstance(target, exp.Table) else None
        if not isinstance(part, exp.Partition):
            return []
        keys: list[str] = []
        for e in part.expressions:
            if isinstance(e, (exp.Column, exp.Identifier)) and e.name:
                keys.append(e.name)
        return keys

    @staticmethod
    def _schema_columns(target_schema: Mapping[str, Sequence[str]], target_table: str) -> list[str]:
        """``target_schema`` 에서 대상 테이블의 컬럼 목록(대소문자 무시).

        SQL 이 DB 없이 ``INSERT INTO t`` 라면 ``*.t`` 키가 정확히 하나일 때만 그것을 쓴다.
        """
        if not target_table:
            return []
        want = target_table.lower()
        by_name = {str(k).lower(): v for k, v in target_schema.items() if k}
        cols = by_name.get(want)
        if cols is None and "." not in want:
            hits = [v for k, v in by_name.items() if k.rsplit(".", 1)[-1] == want]
            cols = hits[0] if len(hits) == 1 else None
        if cols is None and "." in want:
            # SQL 에 3단(catalog.db.t) 이름 등 — 마지막 두 부분으로 다시
            cols = by_name.get(".".join(want.split(".")[-2:]))
        return [str(c) for c in cols if c] if cols else []

    def _get_insert_columns(self, ast: exp.Expression) -> list[str]:
        """명시된 타깃 컬럼 목록 — 위치(i번째 SELECT 식 → i번째 이름)로 매핑된다.

        - ``INSERT INTO t (col1, col2, ...) SELECT ...``
        - ``CREATE VIEW v (x, y) AS SELECT ...`` / ``CREATE TABLE t (x, y) AS SELECT ...``
          (뷰/CTAS 의 실제 컬럼명은 SELECT 별칭이 아니라 이 목록이다. 타입이 붙은 컬럼 정의
          ``(x INT, ...)``·``(x COMMENT '..')`` 도 같은 위치 규칙.) AS 쿼리가 없는 순수 DDL 은 대상 아님.
        """
        if isinstance(ast, exp.Insert):
            schema = ast.find(exp.Schema)
        elif isinstance(ast, exp.Create) and isinstance(ast.args.get("expression"), exp.Query):
            schema = ast.this if isinstance(ast.this, exp.Schema) else None
        else:
            return []
        if schema is None:
            return []

        columns: list[str] = []
        for expr in schema.expressions:
            if isinstance(expr, exp.Column):
                columns.append(expr.name)
            elif isinstance(expr, (exp.Identifier, exp.ColumnDef)):
                columns.append(expr.name)
        return columns

    def _sole_from_table(self, select: exp.Expression, cte_names: set[str] | None = None) -> str:
        """SELECT 자신의 FROM/JOIN(WHERE 등의 서브쿼리 제외)에 물리 테이블이 정확히 하나면 그 이름.

        평면 폴백에서 한정자 없는 컬럼(``SELECT x FROM db.a WHERE k IN (SELECT ...)``)을 귀속시키는
        데 쓴다. FROM 이 서브쿼리/CTE 이거나, JOIN·LATERAL VIEW 가 있어 출처가 모호하면 "".
        """
        if not isinstance(select, exp.Select) or select.args.get("laterals"):
            return ""
        frm = select.args.get("from_") or select.args.get("from")
        if frm is None or select.args.get("joins"):
            return ""
        src = frm.this
        if not isinstance(src, exp.Table) or not isinstance(src.this, exp.Identifier):
            return ""                                  # 서브쿼리·UNNEST·테이블 함수 등
        if cte_names and not src.db and src.name.lower() in cte_names:
            return ""
        return self._table_name(src)

    def _extract_source_columns(
        self, expr: exp.Expression, alias_map: dict[str, str],
        cte_names: set[str] | None = None,
        default_table: str = "", owner: exp.Expression | None = None,
    ) -> list[ColumnRef]:
        """식 안의 모든 컬럼 참조를 추출한다(평면 폴백).

        CTE 별칭은 물리 테이블이 아니므로 테이블 미상("")으로 둔다(유령 테이블 방지).
        ``default_table`` 이 주어지면 ``owner`` SELECT 에 직접 속한(스칼라 서브쿼리 내부 제외)
        한정자 없는 컬럼을 그 테이블로 귀속한다 — 소스 엣지가 여럿일 때 pick_edge 가 버리지 않도록.
        """
        refs: list[ColumnRef] = []
        for col in expr.find_all(exp.Column):
            table = self._resolve_table(col, alias_map)
            if cte_names and "." not in table and table.lower() in cte_names:
                table = ""
            elif (not col.table and default_table and owner is not None
                  and col.find_ancestor(exp.Select) is owner):
                table = default_table
            refs.append(ColumnRef(table=table, column=col.name))
        return refs

    def _classify_transform(self, expr: exp.Expression) -> str:
        """SELECT 식의 변환 유형 분류.

        순서: 단일 컬럼 → DIRECT, 집계/윈도우 함수 → AGGREGATION, CASE/IF·기타 함수·산술 →
        EXPRESSION, 그 외(상수 등) → DIRECT.
        """
        if isinstance(expr, exp.Column):
            return "DIRECT"

        # Check for aggregate functions
        for func_node in expr.find_all(exp.Func):
            func_name = type(func_node).__name__.upper()
            # SQLGlot maps SQL functions to class names (Sum, Count, etc.)
            if func_name in self.AGGREGATE_FUNCTIONS:
                return "AGGREGATION"
            # Also check the raw function name for UDFs
            if isinstance(func_node, exp.Anonymous):
                if func_node.name.upper() in self.AGGREGATE_FUNCTIONS:
                    return "AGGREGATION"

        # Check for window functions
        if expr.find(exp.Window):
            return "AGGREGATION"

        # Check for CASE, IF, COALESCE etc.
        if expr.find(exp.Case) or expr.find(exp.If):
            return "EXPRESSION"

        # Any other function or arithmetic
        if expr.find(exp.Func) or expr.find(exp.Binary):
            return "EXPRESSION"

        return "DIRECT"
