# SPDX-License-Identifier: Apache-2.0
"""어시스턴트 도구 — 카탈로그 API 를 LLM function calling 도구로 노출.

각 도구는 (OpenAI tools 스키마, 실행 함수) 쌍으로 정의된다. 실행은
**사용자의 토큰**으로 카탈로그 API 를 호출하므로 사용자가 볼 수 없는
데이터는 도구로도 볼 수 없다 (권한 위임 없음).

결과는 LLM 컨텍스트에 들어가므로 토큰 낭비를 막기 위해 필요한 필드만
추려서 반환한다.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)


class ToolContext:
    """도구 실행 컨텍스트 — 카탈로그 API 주소와 사용자 토큰."""

    def __init__(self, api_url: str, user_token: str) -> None:
        self.base = api_url.rstrip("/") + "/api/v1"
        self.token = user_token

    def get(self, path: str):
        """사용자 토큰으로 GET 후 JSON 을 반환한다.

        실패는 예외로 던지며, :func:`run_tool` 이 잡아 도구 결과(오류 메시지)로 바꾼다.
        """
        logger.debug("카탈로그 API 호출: GET %s", path)
        req = urllib.request.Request(
            self.base + path,
            headers={"Authorization": f"Bearer {self.token}"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())

    def post(self, path: str, payload: dict):
        """사용자 토큰으로 JSON POST 후 JSON 을 반환한다 — 조회성 API(SQL 참조 대조)에만 쓴다."""
        logger.debug("카탈로그 API 호출: POST %s", path)
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())


# ---------------------------------------------------------------------------
# 도구 구현 — 반환 dict 는 그대로 LLM 에 들어간다 (간결하게 유지)
# ---------------------------------------------------------------------------

def search_datasets(ctx: ToolContext, query: str, limit: int = 5) -> dict:
    """시맨틱 통합 검색 — 데이터셋·용어집·Agent·API 를 한 번에 찾는다."""
    data = ctx.get(f"/catalog/search/unified?q={urllib.parse.quote(query)}&limit={limit}")
    # 응답 구조: datasets = [{"dataset": {...}, "score": ...}], glossary_terms = [{...}]
    datasets = []
    for hit in (data.get("datasets") or [])[:limit]:
        d = hit.get("dataset") or hit  # 래핑 유무 양쪽 수용
        datasets.append({
            "id": d.get("id"), "name": d.get("name"), "urn": d.get("urn"),
            "description": (d.get("summary") or d.get("description") or "")[:200],
        })
    glossary = [
        {"name": g.get("name"), "description": (g.get("description") or "")[:150]}
        for g in (data.get("glossary_terms") or [])[:3]
    ]
    return {"datasets": datasets, "glossary_terms": glossary}


def get_dataset_detail(ctx: ToolContext, dataset_id: int) -> dict:
    """데이터셋 상세 — 스키마(컬럼·타입·PK·PII)·설명·태그·행 수."""
    d = ctx.get(f"/catalog/datasets/{dataset_id}")
    return {
        "id": d.get("id"), "name": d.get("name"), "urn": d.get("urn"),
        "description": (d.get("description") or "")[:600],
        "row_count": d.get("row_count"),
        "quality_status": d.get("quality_status"),
        "tags": [t.get("name") for t in (d.get("tags") or [])],
        "columns": [
            {"name": f.get("field_path"),
             "type": f.get("native_type") or f.get("field_type"),
             "nullable": f.get("nullable") == "true",
             "pk": f.get("is_primary_key") == "true",
             "pii": f.get("pii_type"),  # 백엔드 SchemaFieldResponse.pii_type (DEF-AST-001)
             "description": (f.get("description") or "")[:80]}
            for f in (d.get("schema_fields") or [])
        ],
    }


def get_erd(ctx: ToolContext, dataset_id: int) -> dict:
    """ER 관계 — FK 조인 경로 (SQL 작성 시 조인 근거로 사용)."""
    d = ctx.get(f"/catalog/datasets/{dataset_id}/erd")
    names = {t["dataset_id"]: t["name"] for t in d.get("tables", [])}
    return {
        "tables": [{"dataset_id": t["dataset_id"], "name": t["name"]} for t in d.get("tables", [])],
        "relations": [
            {"from_table": names.get(r["source_dataset_id"]),
             "from_columns": r.get("source_columns"),
             "to_table": names.get(r["target_dataset_id"]),
             "to_columns": r.get("target_columns"),
             "cardinality": r.get("cardinality")}
            for r in d.get("relations", [])
        ],
    }


def get_quality(ctx: ToolContext, dataset_id: int) -> dict:
    """품질 상태 — 점수·실패 규칙·위반 샘플 (왜 나쁜지 설명용)."""
    try:
        score = ctx.get(f"/quality/datasets/{dataset_id}/score")
    except Exception:  # noqa: BLE001 — 점수 미산출은 정상
        score = None
    results = ctx.get(f"/quality/datasets/{dataset_id}/results")
    failed = [
        {"rule": r.get("rule_name"), "type": r.get("check_type"),
         "column": r.get("column_name"), "severity": r.get("severity"),
         "detail": r.get("detail"),
         # 위반 샘플은 2행만 — 컨텍스트 절약
         "samples": (r.get("failed_samples") or [])[:2] or None}
        for r in results if r.get("passed") == "false"
    ]
    return {
        "score": score.get("score") if score else None,
        "passed": score.get("passed_rules") if score else None,
        "total": score.get("total_rules") if score else None,
        "failed_rules": failed,
    }


#: 리니지 단계 상한과 한 번에 따라가는 데이터셋 수 상한 — 호출 수 · 컨텍스트를 묶어 둔다(TODO-039).
LINEAGE_MAX_DEPTH = 3
LINEAGE_MAX_NODES = 30
LINEAGE_MAX_CALLS = 12
_LINEAGE_DIRECTIONS = ("both", "upstream", "downstream")


def get_lineage(ctx: ToolContext, dataset_id: int, depth: int = 1, direction: str = "both") -> dict:
    """리니지 — 업스트림(원천)/다운스트림(영향 범위) 관계. ``id`` 는 화면이 미니 그래프·링크에 쓴다.

    ``depth`` 단계(1~3)까지 ``direction``(both · upstream · downstream) 쪽으로 따라간다. 리니지 API 는 한 단계씩만
    주므로 단계마다 이웃 데이터셋의 리니지를 다시 읽는다(호출 수 · 데이터셋 수 상한, 넘으면 ``truncated``).
    각 항목의 ``hop`` 은 대상에서 몇 단계인지, ``via`` 는 대상 쪽으로 한 단계 가까운 데이터셋 id 다.
    """
    dataset_id = int(dataset_id)
    depth = max(1, min(int(depth or 1), LINEAGE_MAX_DEPTH))
    direction = (direction or "both").lower()
    if direction not in _LINEAGE_DIRECTIONS:
        return {"error": f"direction 은 {', '.join(_LINEAGE_DIRECTIONS)} 중 하나입니다."}

    cache: dict[int, dict] = {}
    truncated = False

    def graph(ds: int) -> dict | None:
        nonlocal truncated
        if ds not in cache:
            if len(cache) >= LINEAGE_MAX_CALLS:
                truncated = True
                return None
            cache[ds] = ctx.get(f"/catalog/datasets/{ds}/lineage?depth=1")
        return cache[ds]

    names: dict[int, str] = {}
    statuses: dict[int, str] = {}

    def remember(d: dict) -> None:
        for n in d.get("nodes", []):
            names.setdefault(n.get("id"), n.get("name"))
            if n.get("qualityStatus"):
                statuses.setdefault(n.get("id"), n.get("qualityStatus"))

    remember(graph(dataset_id) or {})

    def walk(upstream: bool) -> list[dict]:
        nonlocal truncated
        found: dict[int, dict] = {}
        frontier = [dataset_id]
        for hop in range(1, depth + 1):
            nxt: list[int] = []
            for node in frontier:
                d = graph(node)
                if d is None:
                    break
                remember(d)
                for e in d.get("edges", []):
                    near, far = (e.get("target"), e.get("source")) if upstream else (e.get("source"), e.get("target"))
                    if near != node or far == dataset_id or far in found:
                        continue
                    if len(found) >= LINEAGE_MAX_NODES:
                        truncated = True
                        break
                    found[far] = {"id": far, "name": names.get(far), "relation": e.get("relationType") or "",
                                  "hop": hop, "via": node}
                    nxt.append(far)
            frontier = nxt
            if not frontier:
                break
        for item in found.values():
            item["name"] = item["name"] or names.get(item["id"])
        return list(found.values())

    upstream = walk(True) if direction in ("both", "upstream") else []
    downstream = walk(False) if direction in ("both", "downstream") else []
    shown = {dataset_id} | {d["id"] for d in upstream + downstream}
    quality_warn = [
        {"name": names.get(i), "status": statuses[i]}
        for i in statuses if i in shown and statuses[i] in ("WARN", "BAD")
    ]
    out = {"dataset": {"id": dataset_id, "name": names.get(dataset_id)},
           "depth": depth, "direction": direction,
           "upstream": upstream, "downstream": downstream,
           "quality_warnings": quality_warn}
    if truncated:
        out["truncated"] = True
    return out


def get_glossary_term(ctx: ToolContext, term_name: str) -> dict:
    """용어집(글로서리)에서 비즈니스 용어의 정의를 찾는다.

    사용자가 "X 가 무슨 뜻이야?"·"우리 회사에서 Y 는 어떻게 정의돼 있어?"
    처럼 용어의 의미를 물으면 사용한다. 전체 목록을 받지 않고 통합 검색 API(키워드 · 의미 검색)로
    용어를 찾아 이름이 같은 것 → 이름에 들어간 것 → 나머지(검색 순) 순으로 상위 3건만 돌려준다(TODO-039).
    분류(CATEGORY)는 뺀다. 검색 API 가 실패하면(임베딩 장애 등) 예전처럼 전체 목록에서 이름 부분 일치로 찾는다.
    """
    needle = term_name.strip().lower()
    try:
        data = ctx.get(f"/catalog/search/unified?q={urllib.parse.quote(term_name.strip())}&limit=1&entity_limit=10")
        found = [g for g in (data.get("glossary_terms") or [])
                 if ((g.get("extra") or {}).get("term_type") or "TERM") == "TERM"]
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise
        logger.warning("용어 검색 실패(HTTP %s) — 전체 목록에서 찾음: %s", e.code, term_name)
        found = None
    except (urllib.error.URLError, OSError, ValueError) as e:
        logger.warning("용어 검색 실패 — 전체 목록에서 찾음: %s (%s)", term_name, e)
        found = None
    if found is None:
        found = [g for g in (ctx.get("/catalog/glossary") or [])
                 if (g.get("term_type") or "TERM") == "TERM" and needle in (g.get("name") or "").lower()]

    def rank(g: dict) -> int:
        name = (g.get("name") or "").lower()
        return 0 if name == needle else 1 if needle and needle in name else 2

    hits = sorted(found, key=rank)[:3]  # sorted 는 안정 정렬 — 같은 순위는 검색 순서 유지
    if not hits:
        # 용어 부재는 정상 — 모델이 "정의 없음"을 답하도록 note 로 알린다
        logger.info("글로서리 용어 없음: %s", term_name)
        return {"terms": [], "note": f"'{term_name}' 에 해당하는 용어가 글로서리에 없습니다."}
    # id 는 어시스턴트 카드가 용어집 화면(`/console/glossary?term=<id>`)으로 잇는 데 쓴다(TODO-080)
    return {"terms": [
        {"id": g.get("id"), "name": g.get("name"), "description": (g.get("description") or "")[:300]}
        for g in hits
    ]}


def get_standard_compliance(ctx: ToolContext, dataset_id: int) -> dict:
    """데이터셋의 표준 용어 준수 현황 — 준수율 + 표준에 어긋난 컬럼 목록.

    "이 테이블이 표준 용어 규칙을 잘 따르나?"·"표준에 안 맞는 컬럼이 뭐야?"
    같은 거버넌스 질문에 사용한다. 데이터셋에 지정된 기본 표준사전을 쓰고,
    없으면 첫 번째 사전으로 폴백한다.

    주의: 매핑 현황은 표준 용어 화면에서 자동 매핑을 한 번 수행한 결과를
    반영하므로, 매핑을 돌린 적이 없으면 모든 컬럼이 UNMAPPED 로 나온다 —
    이 경우 "아직 표준 매핑이 수행되지 않았다"고 답한다.
    """
    # 1) 데이터셋의 기본 표준사전 — 없으면 첫 사전으로 폴백
    meta = ctx.get(f"/standards/datasets/{dataset_id}/dictionary") or {}
    dict_id = meta.get("dictionary_id")
    if not dict_id:
        dicts = ctx.get("/standards/dictionaries") or []
        if not dicts:
            logger.warning("표준사전 미등록 — 준수율 계산 불가 (dataset=%s)", dataset_id)
            return {"error": "등록된 표준 사전이 없습니다 — 표준 용어 관리에서 사전을 먼저 생성하세요."}
        dict_id = dicts[0]["id"]

    # 2) 컬럼별 매핑 현황 + 준수율
    m = ctx.get(f"/standards/mappings/dataset?dictionary_id={dict_id}&dataset_id={dataset_id}")
    comp = m.get("compliance") or {}
    # MATCHED(준수) 컬럼은 설명이 불필요하므로 비준수 컬럼만 추려 컨텍스트 절약
    issues = [
        {"column": c.get("column_name"),
         "status": c.get("mapping_type") or "UNMAPPED",
         "mapped_term": c.get("term_name"),
         "standard_physical_name": c.get("term_physical_name")}
        for c in (m.get("columns") or [])
        if (c.get("mapping_type") or "UNMAPPED") != "MATCHED"
    ]
    return {
        "dictionary_id": dict_id,
        "compliance_rate": comp.get("compliance_rate"),
        "matched": comp.get("matched"),
        "violation": comp.get("violation"),
        "unmapped": comp.get("unmapped"),
        "total_columns": comp.get("total_columns"),
        # 비준수 컬럼이 많은 데이터셋도 있으므로 상한을 둔다
        "non_compliant_columns": issues[:20],
    }


def get_quality_rule_recommendations(ctx: ToolContext, dataset_id: int) -> dict:
    """프로파일 기반 품질 규칙 추천 후보 — "이 테이블에 어떤 품질 규칙을 걸면 좋아?".

    백엔드가 최신 프로파일 통계(NULL 비율·고유율·최빈값·범위·행 수)를 분석해
    NOT_NULL·UNIQUE·ACCEPTED_VALUES·MIN_VALUE·ROW_COUNT 등 후보를 산출한다
    (규칙을 생성하지는 않는다 — 제안만). 각 후보의 `reason` 에 근거가 담겨 있어
    LLM 이 그대로 설명·우선순위화하기 좋다. 프로파일이 없으면 빈 목록이 오므로
    "프로파일링을 먼저 수행하라"고 안내한다.
    """
    recs = ctx.get(f"/quality/datasets/{dataset_id}/rules/recommendations") or []
    if not recs:
        logger.info("품질 규칙 추천 없음 (프로파일 부재 가능): dataset=%s", dataset_id)
        return {
            "recommendations": [],
            "note": "추천 후보가 없습니다 — 데이터셋 프로파일링을 먼저 수행하면 통계 기반 규칙을 추천할 수 있습니다.",
        }
    return {"recommendations": [
        {"rule_name": r.get("rule_name"), "check_type": r.get("check_type"),
         "column": r.get("column_name"), "severity": r.get("severity"),
         "reason": (r.get("reason") or "")[:150]}
        for r in recs[:20]
    ]}


def get_dataset_owners(ctx: ToolContext, dataset_id: int) -> dict:
    """데이터셋의 소유자 · 담당자 — "이 테이블 누구한테 물어봐?"(TODO-039).

    데이터셋 상세의 소유자 목록(이름 · 유형)과 스튜어드 · 연락 이메일 · 등록자를 추린다.
    """
    d = ctx.get(f"/catalog/datasets/{dataset_id}")
    owners = [{"name": o.get("owner_name"), "type": o.get("owner_type")} for o in (d.get("owners") or [])]
    out = {"id": d.get("id"), "name": d.get("name"), "owners": owners,
           "steward": d.get("steward"), "contact_email": d.get("contact_email"), "created_by": d.get("created_by")}
    if not owners and not d.get("steward"):
        out["note"] = "지정된 소유자 · 스튜어드가 없습니다 — 등록자(created_by)를 참고하세요."
    return out


#: 아직 끝나지 않은 변경 요청 상태 — 반려 · 적용 · 롤백 · 취소 · 종료는 닫힌 것으로 본다.
OPEN_CR_STATUSES = ("DRAFT", "SUBMITTED", "APPROVING", "APPROVED", "SCHEDULED")


def get_change_requests(ctx: ToolContext, dataset_id: int | None = None, limit: int = 10) -> dict:
    """열린 변경 요청(CR) — 데이터셋을 주면 그 데이터셋 것만, 최근 생성 순 ``limit`` 건(TODO-039).

    "이 테이블에 진행 중인 변경 있어?"·"결재 중인 변경 요청 보여 줘" 같은 질문에 쓴다.
    """
    limit = max(1, min(int(limit or 10), 20))
    path = "/changes" + (f"?dataset_id={int(dataset_id)}" if dataset_id is not None else "")
    rows = [c for c in (ctx.get(path) or []) if c.get("status") in OPEN_CR_STATUSES]
    rows.sort(key=lambda c: c.get("created_at") or "", reverse=True)
    items = [
        {"id": c.get("id"), "code": c.get("cr_code"), "title": c.get("title"), "status": c.get("status"),
         "change_type": c.get("change_type"), "priority": c.get("priority"),
         "dataset_id": c.get("dataset_id"), "dataset_name": c.get("dataset_name"),
         "requested_by": c.get("requested_by"), "created_at": c.get("created_at"),
         "scheduled_at": c.get("scheduled_at")}
        for c in rows[:limit]
    ]
    out = {"open_count": len(rows), "change_requests": items}
    if not rows:
        out["note"] = "열린 변경 요청이 없습니다."
    return out


_ALERT_STATUSES = ("OPEN", "ACKNOWLEDGED", "RESOLVED", "DISMISSED")


def get_recent_alerts(ctx: ToolContext, dataset_id: int | None = None, status: str | None = None,
                      limit: int = 10) -> dict:
    """최근 알림 — 스키마 변경 · 품질 실패 등. 데이터셋 · 상태(OPEN 등)로 거를 수 있다(TODO-039).

    "요즘 이 테이블에 무슨 알림 떴어?"·"안 닫힌 알림 있어?" 같은 질문에 쓴다. 최신 순 ``limit`` 건.
    """
    limit = max(1, min(int(limit or 10), 20))
    q = {"page": 1, "page_size": limit}
    if dataset_id is not None:
        q["dataset_id"] = int(dataset_id)
    if status:
        status = status.upper()
        if status not in _ALERT_STATUSES:
            return {"error": f"status 는 {', '.join(_ALERT_STATUSES)} 중 하나입니다."}
        q["status"] = status
    data = ctx.get("/alerts?" + urllib.parse.urlencode(q)) or {}
    items = [
        {"id": a.get("id"), "type": a.get("alert_type"), "severity": a.get("severity"), "status": a.get("status"),
         "summary": (a.get("change_summary") or "")[:200],
         "dataset_id": a.get("source_dataset_id"), "dataset_name": a.get("source_dataset_name"),
         "affected_dataset_name": a.get("affected_dataset_name"), "rule_name": a.get("rule_name"),
         "created_at": a.get("created_at")}
        for a in (data.get("items") or [])[:limit]
    ]
    out = {"total": data.get("total", len(items)), "alerts": items}
    if not items:
        out["note"] = "조건에 맞는 알림이 없습니다."
    return out


# SQL 검증 — quality 배치의 SELECT-only 가드와 동일한 2차 방어선
_FORBIDDEN_SQL = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|merge|call|exec|execute)\b",
    re.IGNORECASE,
)


# 작은따옴표 문자열('' 이스케이프 포함)·큰따옴표/백틱 인용 식별자·주석(-- , /* */)
_SQL_LITERAL_OR_COMMENT = re.compile(
    r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|`[^`]*`|--[^\n]*|/\*.*?\*/", re.S)


def _check_safety(sql: str) -> str | None:
    """조회 전용 단일 문장인지 — 어긋나면 사유, 통과하면 None."""
    # 주석·문자열 값·인용 식별자를 한 번에 지운다 — 값 속 'delete'·';' 를 문장으로 오인하지 않게 (DEF-039).
    # 문자열은 빈 값('')으로 남겨 문장 구조는 유지한다.
    stripped = _SQL_LITERAL_OR_COMMENT.sub(
        lambda m: "''" if m.group(0)[0] in "'\"`" else " ", sql)
    stripped = stripped.strip().rstrip(";").strip()
    if not stripped:
        return "SQL 이 비어 있습니다"
    if ";" in stripped:
        return "다중 문장(;)은 허용되지 않습니다"
    head = stripped.split(None, 1)[0].lower()
    if head not in ("select", "with"):
        return "SELECT/WITH 조회 쿼리만 허용됩니다"
    m = _FORBIDDEN_SQL.search(stripped)
    if m:
        return f"허용되지 않는 키워드: {m.group(1)}"
    return None


def _missing_reason(missing_tables: list[str], missing_columns: list[dict]) -> str:
    parts = []
    if missing_tables:
        parts.append("카탈로그에 없는 테이블: " + ", ".join(missing_tables))
    if missing_columns:
        cols = [f"{c['table']}.{c['column']}" if c.get("table") else str(c.get("column")) for c in missing_columns]
        parts.append("스키마에 없는 컬럼: " + ", ".join(cols))
    return " · ".join(parts) + " — search_datasets · get_dataset_detail 로 실제 이름을 확인해 고치세요"


def validate_sql(ctx: ToolContext | None, sql: str) -> dict:
    """생성한 SQL 자가 점검 — ① 조회 전용 단일 문장(SELECT/WITH)인지 ② 쓰인 테이블 · 컬럼이 카탈로그에 있는지.

    ①은 주석·문자열 값·인용 식별자를 지운 뒤 다중 문장·선두 키워드·변경 키워드를 차례로 검사한다.
    ②는 백엔드 ``POST /ai/sql/references``(sqlglot 파싱)로 대조한다(TODO-038) — 없는 테이블 · 컬럼이 있으면
    ``valid=false`` 와 ``missing_tables`` · ``missing_columns`` 를 돌려준다. 대조를 못 하면(옛 백엔드 · 연결 실패)
    ①의 결과만 내고 ``catalog_checked=false`` 로 알린다.

    어시스턴트가 SQL 을 사용자에게 제시하기 전에 스스로 호출하도록
    시스템 프롬프트에서 유도한다 (실행 기능은 없음 — 검증만).
    """
    reason = _check_safety(sql)
    if reason:
        return {"valid": False, "reason": reason}
    if ctx is None:
        return {"valid": True, "reason": "통과"}
    try:
        ref = ctx.post("/ai/sql/references", {"sql": sql}) or {}
    except urllib.error.HTTPError as e:
        logger.warning("SQL 카탈로그 대조 실패: HTTP %s", e.code)
        return {"valid": True, "reason": "통과", "catalog_checked": False,
                "note": f"카탈로그 대조를 하지 못했습니다(HTTP {e.code}) — 테이블 · 컬럼 이름은 확인되지 않았습니다."}
    except (urllib.error.URLError, OSError, ValueError) as e:
        logger.warning("SQL 카탈로그 대조 실패: %s", e)
        return {"valid": True, "reason": "통과", "catalog_checked": False,
                "note": "카탈로그 대조를 하지 못했습니다 — 테이블 · 컬럼 이름은 확인되지 않았습니다."}
    missing_tables = [str(t) for t in ref.get("missing_tables") or []]
    missing_columns = [c for c in ref.get("missing_columns") or [] if isinstance(c, dict) and c.get("column")]
    # 화면 카드가 데이터셋 링크를 그리도록 찾은 테이블의 첫 데이터셋 id 를 함께 준다
    tables = [{"name": t.get("name"), "dataset_id": ((t.get("datasets") or [{}])[0]).get("id")}
              for t in ref.get("tables") or [] if t.get("found")]
    out = {"valid": not (missing_tables or missing_columns), "reason": "통과",
           "catalog_checked": True, "columns_checked": bool(ref.get("columns_checked")), "tables": tables}
    if missing_tables or missing_columns:
        out.update(reason=_missing_reason(missing_tables, missing_columns),
                   missing_tables=missing_tables, missing_columns=missing_columns)
    if ref.get("note"):
        out["note"] = ref["note"]
    return out


# ---------------------------------------------------------------------------
# 도구 레지스트리 — OpenAI tools 스키마 + 실행 함수
# ---------------------------------------------------------------------------

TOOLS: dict[str, dict] = {
    "search_datasets": {
        "fn": search_datasets,
        "schema": {
            "type": "function",
            "function": {
                "name": "search_datasets",
                "description": "데이터 카탈로그를 시맨틱 검색한다. 사용자가 어떤 데이터/테이블을 찾거나 언급하면 먼저 이 도구로 찾는다.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "검색어 (한국어 가능)"},
                        "limit": {"type": "integer", "description": "결과 수 (기본 5)"},
                    },
                    "required": ["query"],
                },
            },
        },
    },
    "get_dataset_detail": {
        "fn": get_dataset_detail,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_dataset_detail",
                "description": "데이터셋의 스키마(컬럼·타입·PK·PII)·설명·태그·행 수를 조회한다. SQL 작성이나 테이블 설명에 필수.",
                "parameters": {
                    "type": "object",
                    "properties": {"dataset_id": {"type": "integer", "description": "search_datasets 결과의 id"}},
                    "required": ["dataset_id"],
                },
            },
        },
    },
    "get_erd": {
        "fn": get_erd,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_erd",
                "description": "테이블의 FK 관계(조인 경로)를 조회한다. 여러 테이블을 조인하는 SQL 을 작성할 때 반드시 사용.",
                "parameters": {
                    "type": "object",
                    "properties": {"dataset_id": {"type": "integer"}},
                    "required": ["dataset_id"],
                },
            },
        },
    },
    "get_quality": {
        "fn": get_quality,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_quality",
                "description": "데이터셋의 품질 점수·실패 규칙·위반 샘플을 조회한다. 품질이 왜 나쁜지 질문받으면 사용.",
                "parameters": {
                    "type": "object",
                    "properties": {"dataset_id": {"type": "integer"}},
                    "required": ["dataset_id"],
                },
            },
        },
    },
    "get_lineage": {
        "fn": get_lineage,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_lineage",
                "description": "데이터셋의 리니지(원천/영향 범위)와 품질 경고를 조회한다. 데이터 출처나 변경 영향 질문에 사용. "
                               "여러 단계 떨어진 원천·영향까지 보려면 depth 를, 한쪽만 보려면 direction 을 준다.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "dataset_id": {"type": "integer"},
                        "depth": {"type": "integer", "description": "따라갈 단계 수 1~3 (기본 1)"},
                        "direction": {"type": "string", "enum": ["both", "upstream", "downstream"],
                                      "description": "upstream=원천만, downstream=영향 범위만, both=양쪽(기본)"},
                    },
                    "required": ["dataset_id"],
                },
            },
        },
    },
    "get_glossary_term": {
        "fn": get_glossary_term,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_glossary_term",
                "description": "용어집(글로서리)에서 비즈니스 용어의 정의를 찾는다. 사용자가 용어의 뜻이나 사내 정의를 물으면 사용.",
                "parameters": {
                    "type": "object",
                    "properties": {"term_name": {"type": "string", "description": "찾을 용어 이름 (한국어 가능)"}},
                    "required": ["term_name"],
                },
            },
        },
    },
    "get_standard_compliance": {
        "fn": get_standard_compliance,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_standard_compliance",
                "description": "데이터셋의 표준 용어 준수율과 표준에 어긋난 컬럼을 조회한다. 표준 용어/명명 규칙 준수 여부를 물으면 사용.",
                "parameters": {
                    "type": "object",
                    "properties": {"dataset_id": {"type": "integer", "description": "search_datasets 결과의 id"}},
                    "required": ["dataset_id"],
                },
            },
        },
    },
    "get_quality_rule_recommendations": {
        "fn": get_quality_rule_recommendations,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_quality_rule_recommendations",
                "description": "데이터셋에 걸면 좋을 품질 규칙 후보를 프로파일 통계 기반으로 추천한다. 어떤 품질 규칙/검증을 추가할지 물으면 사용.",
                "parameters": {
                    "type": "object",
                    "properties": {"dataset_id": {"type": "integer", "description": "search_datasets 결과의 id"}},
                    "required": ["dataset_id"],
                },
            },
        },
    },
    "get_dataset_owners": {
        "fn": get_dataset_owners,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_dataset_owners",
                "description": "데이터셋의 소유자·스튜어드·연락처·등록자를 조회한다. 누가 담당하는지·누구에게 물어볼지 질문에 사용.",
                "parameters": {
                    "type": "object",
                    "properties": {"dataset_id": {"type": "integer", "description": "search_datasets 결과의 id"}},
                    "required": ["dataset_id"],
                },
            },
        },
    },
    "get_change_requests": {
        "fn": get_change_requests,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_change_requests",
                "description": "아직 끝나지 않은 변경 요청(작성 중·결재 중·승인·예약)을 최근 순으로 조회한다. "
                               "dataset_id 를 주면 그 데이터셋 것만. 진행 중인 변경·결재 질문에 사용.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "dataset_id": {"type": "integer", "description": "search_datasets 결과의 id (생략하면 전체)"},
                        "limit": {"type": "integer", "description": "결과 수 (기본 10, 최대 20)"},
                    },
                },
            },
        },
    },
    "get_recent_alerts": {
        "fn": get_recent_alerts,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_recent_alerts",
                "description": "최근 알림(스키마 변경·품질 실패 등)을 최신 순으로 조회한다. dataset_id·status 로 거를 수 있다. "
                               "최근 무슨 일이 있었는지·안 닫힌 알림 질문에 사용.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "dataset_id": {"type": "integer", "description": "search_datasets 결과의 id (생략하면 전체)"},
                        "status": {"type": "string", "enum": ["OPEN", "ACKNOWLEDGED", "RESOLVED", "DISMISSED"],
                                   "description": "알림 상태 (생략하면 전체)"},
                        "limit": {"type": "integer", "description": "결과 수 (기본 10, 최대 20)"},
                    },
                },
            },
        },
    },
    "validate_sql": {
        "fn": validate_sql,
        "schema": {
            "type": "function",
            "function": {
                "name": "validate_sql",
                "description": "작성한 SQL 이 안전한 조회(SELECT 단일 문장)인지, 쓴 테이블·컬럼이 카탈로그에 실제로 있는지 검증한다. "
                               "사용자에게 SQL 을 제시하기 전에 호출하고, 없는 테이블·컬럼이 나오면 고쳐서 다시 검증할 것.",
                "parameters": {
                    "type": "object",
                    "properties": {"sql": {"type": "string"}},
                    "required": ["sql"],
                },
            },
        },
    },
}


def tool_schemas() -> list[dict]:
    """LLM 요청에 넣을 OpenAI tools 스키마 목록."""
    return [t["schema"] for t in TOOLS.values()]


def _http_error_message(code: int, args: dict) -> str:
    """카탈로그 API 오류를 모델 · 사용자가 다음 행동을 알 수 있는 문구로 — "HTTP Error 404: Not Found" 원문 대신.
    모델이 검색 결과에 없는 id 를 지어내 부르면 404 가 나므로, 그때는 검색부터 다시 하도록 알린다."""
    ds = args.get("dataset_id")
    if code == 404:
        if ds is not None:
            return (f"데이터셋 id {ds} 는 카탈로그에 없습니다(404). id 를 추측하지 말고 "
                    "search_datasets 로 다시 찾아 결과의 id 를 쓰세요.")
        return "카탈로그에서 찾을 수 없습니다(404). 검색으로 대상을 다시 확인하세요."
    if code in (401, 403):
        return f"이 사용자 권한으로는 볼 수 없습니다({code}). 볼 수 있는 자료로만 답하세요."
    return f"카탈로그 API 오류({code}) — 잠시 뒤 다시 시도하거나 다른 도구로 확인하세요."


def run_tool(ctx: ToolContext, name: str, args: dict) -> dict:
    """도구 실행 — 모든 예외를 결과(오류)로 변환해 루프가 끊기지 않게 한다."""
    tool = TOOLS.get(name)
    if not tool:
        logger.warning("알 수 없는 도구 호출 무시: name=%s", name)
        return {"error": f"알 수 없는 도구: {name}"}
    logger.debug("도구 실행: name=%s args=%s", name, sorted(args))
    try:
        return tool["fn"](ctx, **args)
    except urllib.error.HTTPError as e:
        logger.warning("도구 실행 실패: %s(%s) — HTTP %s", name, args, e.code)
        return {"error": _http_error_message(e.code, args)}
    except TypeError as e:
        logger.warning("도구 인자 오류: name=%s error=%s", name, e)
        return {"error": f"잘못된 인자: {e}"}
    except Exception as e:  # noqa: BLE001 — 도구 실패를 LLM 에게 알려 재시도/우회 유도
        logger.warning("도구 실행 실패: %s(%s) — %s", name, args, e)
        return {"error": f"도구 실행 실패: {e}"}
