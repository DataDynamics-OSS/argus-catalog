# SPDX-License-Identifier: Apache-2.0
"""5차 리뷰 Low 회귀 — 기본 경로 설정 YAML 부재는 DEBUG(C54), Greenplum foreign/파티션 부모 스토리지 None(C55)."""

import logging

from sync.core.config_loader import load_config
from sync.datasources.greenplum.sync import GreenplumMetadataSync


def test_missing_default_config_logs_debug_not_warning(tmp_path, caplog):
    with caplog.at_level(logging.DEBUG, logger="sync.core.config_loader"):
        assert load_config(config_dir=tmp_path / "nope") == {}
    levels = {r.levelno for r in caplog.records if "설정 YAML" in r.getMessage()}
    assert levels == {logging.DEBUG}


def test_missing_explicit_config_still_warns(tmp_path, caplog):
    with caplog.at_level(logging.DEBUG, logger="sync.core.config_loader"):
        load_config(yaml_path=tmp_path / "missing.yml")
    assert any(r.levelno == logging.WARNING and "설정 YAML" in r.getMessage() for r in caplog.records)


def test_greenplum_storage_type_none_for_foreign_and_partitioned_parent():
    detect = GreenplumMetadataSync._detect_storage_type
    assert detect(None, "f", None) is None
    assert detect(None, "p", None) is None
    assert detect(None, "r", None) == "HEAP"
    assert detect(None, "r", ["appendoptimized=true", "orientation=column"]) == "AOCO"
