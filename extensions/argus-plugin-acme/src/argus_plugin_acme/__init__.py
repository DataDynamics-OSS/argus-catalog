# SPDX-License-Identifier: Apache-2.0
"""ACME 고객사 예시 플러그인.

코어(backend/app/plugins.py)는 entry point "argus.plugins" 의 `acme` →
`argus_plugin_acme:plugin` 을 로드하고, `plugin.router` 를 본체 FastAPI 앱에
``/api/v1`` prefix 로 등록한다. 코어 파일은 전혀 수정하지 않는다.
"""

from types import SimpleNamespace

from .router import router

# 로더가 참조하는 객체. `router` 는 필수, `prefix` 는 선택(미지정 시 /api/v1).
plugin = SimpleNamespace(router=router)

__all__ = ["plugin", "router"]
