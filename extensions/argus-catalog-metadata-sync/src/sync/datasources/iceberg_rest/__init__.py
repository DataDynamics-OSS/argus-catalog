# SPDX-License-Identifier: Apache-2.0
"""Iceberg REST Catalog 메타데이터 동기화 어댑터.

Apache Polaris, Project Nessie, Lakekeeper, Tabular, Snowflake Open Catalog 등
Iceberg REST Catalog 스펙(/v1/namespaces, /v1/tables)을 구현한 모든 카탈로그를
동일한 클라이언트(``pyiceberg``)로 동기화한다.
"""
