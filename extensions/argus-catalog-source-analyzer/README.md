# argus-catalog-source-analyzer

애플리케이션 소스 코드를 정적 분석해 **어떤 코드가 어떤 DB 테이블을 읽고 쓰는지** 찾아 주는 CLI 모음입니다.
쿼리 엔진 수집기가 잡지 못하는 "애플리케이션 ↔ 테이블" 사용 관계를 파악하거나, 테이블을 바꿀 때 영향 범위를 볼 때 씁니다.
코드를 실행하지 않으므로 DB 접속이 필요 없습니다.

| 도구 | 대상 | 인식하는 프레임워크 |
|---|---|---|
| [`java-source-analyzer`](argus-catalog-java-source-analyzer) | Java 소스 · MyBatis XML | JPA / Hibernate, MyBatis(XML · 어노테이션), Spring `JdbcTemplate`, 순수 JDBC |
| [`python-source-analyzer`](argus-catalog-python-source-analyzer) | Python 소스 | SQLAlchemy(ORM · Core), Django ORM, DB-API(psycopg2 · sqlite3 · pymysql · oracledb · pyodbc · asyncpg 등) |

두 도구 모두 파일마다 **AST 분석 + 정규식 분석**을 함께 돌려 결과를 합치고, 뽑아낸 SQL 문자열은 sqlglot 으로 파싱해
테이블 이름과 읽기 · 쓰기를 판별합니다.

## 설치

```bash
cd extensions/argus-catalog-source-analyzer
pip install -e ./argus-catalog-java-source-analyzer      # javalang · sqlglot
pip install -e ./argus-catalog-python-source-analyzer    # sqlglot
```

## 사용법

```bash
java-source-analyzer analyze /path/to/project -p MyProject                     # TSV 를 표준 출력으로
java-source-analyzer analyze /path/to/project -p MyProject -f both -o result   # result.tsv + result.json
java-source-analyzer show result.tsv                                           # TSV 를 표로 보기
python-source-analyzer analyze /path/to/project -p MyProject -f json -o result.json
```

결과 예시는 각 도구의 `sample-result.tsv`, 프레임워크별 인식 패턴과 출력 칸은 각 도구의 README 와
매뉴얼 *확장 → Source Analyzer* (`docs/modules/ROOT/pages/extensions/source-analyzer.adoc`)에 있습니다.

## 테스트

```bash
cd argus-catalog-java-source-analyzer && pytest
cd argus-catalog-python-source-analyzer && pytest
```

`argus-catalog-java-source-analyzer/tests/fixtures/` 의 Java 파일은 분석기 입력용 예제 코드입니다.

## 라이선스

Apache License 2.0 — [LICENSE](LICENSE), [NOTICE](NOTICE). Copyright 2026 Data Dynamics Inc.
