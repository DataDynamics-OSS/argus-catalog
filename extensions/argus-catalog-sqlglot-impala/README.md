# argus-catalog-sqlglot-impala

[sqlglot](https://github.com/tobymao/sqlglot) 에는 Impala 방언이 없습니다. 이 패키지는 Impala 고유 구문을 Hive 호환 SQL 로 바꿔
sqlglot 의 Hive 방언으로 파싱할 수 있게 하는 **전처리기**입니다. 순수 정규식 · 문자열 처리라 DB 접속이 필요 없습니다.

[`argus-sql-parse`](../argus-sql-parse) 가 Impala 쿼리의 리니지를 뽑을 때 쓰고, Query Service · Metadata Sync 가 이를 통해 씁니다.

## 하는 일

- `preprocess(sql)` — Impala 쿼리를 Hive 호환으로 바꿉니다.
  - 쿼리 힌트 제거(`/* +SHUFFLE */`, `[BROADCAST]` 등)
  - `UPSERT INTO` → `INSERT INTO` (리니지 의미가 같음)
  - `SELECT STRAIGHT_JOIN` 의 `STRAIGHT_JOIN` 제거
  - `INSERT … (cols) PARTITION (…)` → `PARTITION (…) (cols)` (Hive 순서)
- `is_lineage_relevant(sql)` — 데이터 흐름이 없는 관리 문장이면 `False` 를 돌려줘 파싱을 건너뛰게 합니다
  (`COMPUTE [INCREMENTAL] STATS`, `INVALIDATE METADATA`, `REFRESH`, `SHOW`, `DESCRIBE`, `EXPLAIN`, `USE`, `SET`,
  `ALTER TABLE … RECOVER PARTITIONS`).

```python
import sqlglot
from sqlglot_impala.preprocessor import is_lineage_relevant, preprocess

sql = "UPSERT INTO /* +NOCLUSTERED */ dw.orders SELECT * FROM stg.orders"
if is_lineage_relevant(sql):
    tree = sqlglot.parse_one(preprocess(sql), read="hive")
```

## 설치 · 테스트

```bash
pip install -e "extensions/argus-catalog-sqlglot-impala[dev]"
pytest extensions/argus-catalog-sqlglot-impala/tests
```

Python 3.10 이상, `sqlglot>=26.0`.

## 라이선스

Apache License 2.0 — [LICENSE](LICENSE), [NOTICE](NOTICE). Copyright 2026 Data Dynamics Inc.
