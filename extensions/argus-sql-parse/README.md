# argus-sql-parse

[sqlglot](https://github.com/tobymao/sqlglot) 기반 **SQL 파싱 라이브러리**. 쿼리에서
컬럼 lineage와 JOIN 키 관계를 추출한다. DB·설정에 의존하지 않는 **순수 라이브러리**로,
`argus-catalog-metadata-sync`(write-lineage)와 `argus-relationship-analyzer`(관계 추출)가
공유한다.

## 기능
- **컬럼 lineage 추출** — `INSERT/CREATE ... SELECT` 의 source→target 컬럼 매핑.
- **JOIN 키 추출** — 명시적 `JOIN ... ON a.x = b.y` + 암묵 조인 `FROM a, b WHERE a.x = b.y`.
- 다중 dialect — `trino` / `hive` / `starrocks` / `impala`(커스텀 dialect).

## DB 특화 구문 견고성
sqlglot 은 한 토큰만 모르면 statement 전체 파싱이 실패한다. 엔진 고유 구문에서도 JOIN 구조를
최대한 보존하도록 `parse()` 가 dialect 별 전처리 + 폴백을 자동 수행한다:
- **② 전처리**(`preprocess.py`, dialect-aware)
  - **impala**: 팀 패키지 `argus-catalog-sqlglot-impala` 의 검증된 전처리를 **재사용** —
    block/bracket 힌트(`/* +SHUFFLE */`, `[NOSHUFFLE]`), `STRAIGHT_JOIN`, `UPSERT→INSERT`,
    관리문(COMPUTE STATS/INVALIDATE/REFRESH…) skip. (impala 는 hive dialect 로 파싱)
  - **그 외(starrocks 등)**: 비표준 bracket 조인 힌트만 제거(`_HINT_PATTERNS`, 확장 가능).
- **① 에러 허용 폴백** — `지정 dialect → hive → ErrorLevel.IGNORE` 3단. 미지 토큰이 있어도
  최소한 크래시 없이 가능한 만큼 파싱(JOIN 보존 시도).

> impala 의 dialect-특화 처리는 재구현하지 않고 기존 `argus-catalog-sqlglot-impala`(전처리 +
> 테스트 보유)를 재사용한다. 단 JOIN 키 추출(암묵조인 포함)은 이 패키지의 최신 파서를 쓴다.

## 설치
```bash
# 의존성
pip install -r requirements.txt
# 패키지(개발: editable)
pip install -e .
```

## 사용법

### JOIN 키 관계 추출
```python
from argus_sql_parse import extract_join_key_pairs

pairs = extract_join_key_pairs(
    "SELECT * FROM orders o JOIN customers c ON o.customer_id = c.id",
    platform="trino",
)
# [{'a_table': 'orders', 'a_col': 'customer_id',
#   'b_table': 'customers', 'b_col': 'id', 'kind': 'explicit'}]

# 암묵 조인(WHERE 등치)도 추출 — kind='implicit'
extract_join_key_pairs(
    "SELECT * FROM a, b WHERE a.x = b.y", platform="hive",
)
```

### 컬럼 lineage 파싱
```python
from argus_sql_parse import HiveLineageParser

parser = HiveLineageParser()
result = parser.parse(
    "INSERT INTO summary SELECT customer_id, SUM(amount) FROM orders GROUP BY customer_id",
    dialect="hive",
)
for e in result.column_lineages:
    print(e.source.table, e.source.column, "->", e.target.table, e.target.column, e.transform_type)
```

## API
| 심볼 | 설명 |
|---|---|
| `extract_join_key_pairs(sql, platform)` | JOIN 키 컬럼쌍 리스트(`a_table/a_col/b_table/b_col/kind`) |
| `HiveLineageParser().parse(sql, dialect)` | `QueryLineageResult`(joins, column_lineages) |
| `QueryLineageResult` / `ColumnLineageEntry` / `ColumnRef` / `JoinInfo` | 결과 데이터 타입 |

`kind`: `explicit`(JOIN ON) · `implicit`(WHERE 등치).
`transform_type`: `JOIN_KEY`(명시) · `IMPLICIT_JOIN`(암묵) · `DIRECT`/`CAST`/`EXPRESSION` 등.

## 의존성
- `sqlglot>=26.0`
