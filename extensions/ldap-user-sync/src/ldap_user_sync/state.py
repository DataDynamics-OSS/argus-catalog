# SPDX-License-Identifier: Apache-2.0
"""동기화 상태파일 — 이 도구가 LDAP 에서 본 적 있는 username 집합(JSON).

비활성화 안전장치의 근거다. '과거 LDAP 에 있었으나 지금 사라진' 사용자만 비활성화하므로,
LDAP 과 무관하게 만든 순수 local 계정(admin 등)은 상태집합에 없어 절대 비활성화되지 않는다.
파일이 없으면 빈 집합으로 시작한다(첫 실행은 추가만, 비활성화 0건 → 안전).
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)


def _read(path: str | Path) -> dict | None:
    """상태파일 JSON 을 읽는다. 없으면 None, 있는데 깨졌으면 예외(조용히 초기화하지 않음).

    깨진 파일을 빈 집합으로 취급하면 '과거 LDAP-관리' 이력이 사라져, 그 뒤 LDAP 에서 빠진 사용자를
    영영 비활성화하지 못하게 된다. 운영자가 확인하도록 실패시킨다.
    """
    p = Path(path)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        raise RuntimeError(f"상태파일을 읽을 수 없습니다({p}): {e}. 백업에서 복구하거나 확인 후 삭제하세요.") from e


def load_state(path: str | Path) -> set[str]:
    """상태파일에서 LDAP-관리 username 집합을 읽는다(없으면 빈 집합)."""
    data = _read(path)
    if data is None:
        logger.info("상태파일 없음(%s) — 빈 집합으로 시작", path)
        return set()
    managed = set(data.get("managed_usernames", []))
    logger.debug("상태파일 로드: path=%s managed=%d", path, len(managed))
    return managed


def load_sync_deactivated(path: str | Path) -> set[str] | None:
    """이 도구가 비활성화한 username 집합. 구 상태파일(키 없음)·파일 없음이면 None."""
    data = _read(path)
    if data is None or "deactivated_usernames" not in data:
        return None
    return set(data.get("deactivated_usernames") or [])


def save_state(path: str | Path, managed: set[str], deactivated: set[str] | None = None) -> None:
    """상태를 원자적으로 저장한다(임시파일 작성 후 rename — 중간 크래시에도 파일이 깨지지 않음)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data: dict = {"managed_usernames": sorted(managed)}
    if deactivated is not None:
        data["deactivated_usernames"] = sorted(deactivated)
    fd, tmp = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    logger.info("상태파일 저장: %s (관리 %d명, 도구 비활성화 %d명)", p, len(managed),
                len(deactivated) if deactivated is not None else 0)
