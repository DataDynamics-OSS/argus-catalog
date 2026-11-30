# SPDX-License-Identifier: Apache-2.0
"""Hive Metastore 메타데이터에서 테이블 포맷·파일 포맷·저장 위치를 판별한다.

- 테이블 포맷(Iceberg/Hudi/Delta/Hive): TABLE_PARAMS
- 파일 포맷(ORC/Parquet/...): SDS.INPUT_FORMAT 또는 TABLE_PARAMS(Iceberg)
- 저장 위치: SDS.LOCATION 또는 TABLE_PARAMS(Iceberg metadata_location)
"""

# Hive 저장 포맷: Java InputFormat 클래스 → 읽기 쉬운 이름(목록에 없으면 None)
INPUT_FORMAT_MAP = {
    "org.apache.hadoop.hive.ql.io.orc.OrcInputFormat": "ORC",
    "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat": "PARQUET",
    "org.apache.hadoop.mapred.TextInputFormat": "TEXTFILE",
    "org.apache.hadoop.mapred.SequenceFileInputFormat": "SEQUENCEFILE",
    "org.apache.hadoop.hive.ql.io.avro.AvroContainerInputFormat": "AVRO",
    "org.apache.hadoop.hive.ql.io.RCFileInputFormat": "RCFILE",
    "org.apache.hive.hcatalog.data.JsonSerDe": "JSONFILE",
}

# Hive tableType → 정규화 테이블 타입(INDEX_TABLE 은 MANAGED_TABLE 로 취급)
TABLE_TYPE_MAP = {
    "MANAGED_TABLE": "MANAGED_TABLE",
    "EXTERNAL_TABLE": "EXTERNAL_TABLE",
    "VIRTUAL_VIEW": "VIRTUAL_VIEW",
    "MATERIALIZED_VIEW": "MATERIALIZED_VIEW",
    "INDEX_TABLE": "MANAGED_TABLE",
}


def detect_table_format(parameters: dict[str, str]) -> str:
    """TABLE_PARAMS 로 테이블 포맷을 판별한다.

    Returns: "ICEBERG", "HUDI", "DELTA", "HIVE" 중 하나.
    """
    # Iceberg: table_type=ICEBERG
    if parameters.get("table_type", "").upper() == "ICEBERG":
        return "ICEBERG"

    # Hudi / Delta: spark.sql.sources.provider
    provider = parameters.get("spark.sql.sources.provider", "").lower()
    if provider == "hudi":
        return "HUDI"
    if provider == "delta":
        return "DELTA"

    # Storage handler check (alternative Iceberg detection)
    handler = parameters.get("storage_handler", "")
    if "iceberg" in handler.lower():
        return "ICEBERG"

    return "HIVE"


def detect_file_format(
    input_format: str | None,
    parameters: dict[str, str],
    table_format: str,
) -> str | None:
    """물리 파일 포맷을 판별한다.

    Iceberg 는 ``write.format.default`` 파라미터(기본 PARQUET), 그 외는 SDS.INPUT_FORMAT
    Java 클래스를 이름으로 매핑한다(모르는 클래스·값 없음이면 None).
    """
    if table_format == "ICEBERG":
        return parameters.get("write.format.default", "PARQUET").upper()

    if input_format:
        return INPUT_FORMAT_MAP.get(input_format)

    return None


def detect_storage_location(
    sd_location: str | None,
    parameters: dict[str, str],
    table_format: str,
) -> str | None:
    """저장 위치를 판별한다.

    Iceberg 는 TABLE_PARAMS 의 ``metadata_location`` 우선(없으면 SDS.LOCATION), 그 외는 SDS.LOCATION.
    """
    if table_format == "ICEBERG":
        return parameters.get("metadata_location") or sd_location
    return sd_location


def detect_table_type(raw_type: str) -> str:
    """Hive tableType 을 정규화 타입으로 매핑(모르는 값은 MANAGED_TABLE)."""
    return TABLE_TYPE_MAP.get(raw_type, "MANAGED_TABLE")
