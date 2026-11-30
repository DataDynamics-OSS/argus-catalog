# SPDX-License-Identifier: Apache-2.0
"""seed.py <base_url> <key_file> <out_dir> — AI · API 카탈로그 부하 테스트 데이터 등록(HTTP).

먼저 ../agents/seed.py 로 API 키를 만든 뒤 실행한다. 등록하는 것:
- MCP: Forge 서버 시드, 배포 lt-kafka(enforce, 수집 토큰 → <out_dir>/mcp-token), 에이전트 300개 중 30개 연결
- API: 큰 OpenAPI 명세(경로 1500개, 약 3MB YAML) 5개 버전을 가진 API lt-big
대량 행(감사 이벤트 · 다운로드 로그 · 모델)은 bulk.sql 로 넣는다.
"""
import json, sys
import httpx, yaml

base, keyfile, out = sys.argv[1], sys.argv[2], sys.argv[3]
key = open(keyfile).read().strip()
H = {"X-API-Key": key}
c = httpx.Client(base_url=base, timeout=300, headers=H)

def ok(r):
    if r.status_code >= 300:
        raise SystemExit(f"{r.request.method} {r.request.url} → {r.status_code} {r.text[:300]}")
    return r

MANIFEST = {
    "server": {"name": "kafka-mcp", "version": "2.1.0", "instance_id": "lt-1"},
    "target": {"platform": "kafka", "endpoint": "kafka-1.example.com:9093", "principal": "svc-mcp", "auth": "SASL_SSL"},
    "groups": [{"key": "peek", "enabled": True}, {"key": "topics", "enabled": True},
               {"key": "offsets", "enabled": False}, {"key": "destructive", "enabled": False}],
    "tools": [
        {"name": "list_topics", "group": "read", "mutating": False, "exposed": True, "description": "토픽 목록"},
        {"name": "peek_messages", "group": "peek", "mutating": False, "exposed": True, "description": "메시지 조회"},
        {"name": "create_topic", "group": "topics", "mutating": True, "exposed": True, "description": "토픽 생성",
         "resource_types": ["topic"]},
        {"name": "reset_offsets", "group": "offsets", "mutating": True, "exposed": False},
        {"name": "delete_topic", "group": "destructive", "mutating": True, "exposed": False},
    ],
    "resource_scopes": [{"config_key": "kafka.policy.mutable_topics", "resource_type": "topic", "action": "write",
                         "effect": "allow", "patterns": ["app-*"]}],
}

# --- MCP ---
ok(c.post("/api/v1/mcp-servers/seed-forge"))
ok(c.post("/api/v1/mcp-deployments", json={"name": "lt-kafka", "server_name": "kafka-mcp", "environment": "PROD",
                                            "status": "active", "endpoint": "http://lt-kafka.invalid:8794/mcp"}))
ok(c.post("/api/v1/mcp-deployments/lt-kafka/manifest-import", json={"content": MANIFEST}))
tok = ok(c.post("/api/v1/mcp-deployments/lt-kafka/ingest-token")).json()["token"]
open(f"{out}/mcp-token", "w").write(tok)
ok(c.put("/api/v1/mcp-deployments/lt-kafka/policy", json={
    "groups": {"topics": True, "peek": True}, "tools": {"delete_topic": {"blocked": True}},
    "scopes": [{"resource_type": "topic", "action": "write", "effect": "allow", "patterns": ["app-*"]}],
    "policy_mode": "enforce", "note": "부하 테스트"}))

# --- 에이전트 300개 (30개는 lt-kafka 연결) ---
def doc(name):
    return {"apiVersion": "argus.catalog/v1", "kind": "Agent",
            "metadata": {"name": name, "displayName": name, "owner": "admin", "department": f"D{hash(name) % 7}",
                         "category": "customer-service"},
            "spec": {"description": "부하 테스트", "version": "1.0.0", "status": "active",
                     "model": {"name": "gpt-4o", "provider": "openai"}, "runtime": {"framework": "langgraph"},
                     "interface": {"endpoint": "https://agents.example/" + name},
                     "governance": {"piiHandling": "masked", "hitlRequired": True},
                     "tools": [{"name": f"tool.{i}", "risk": "low" if i % 3 else "high"} for i in range(6)]}}
names = [f"lt.a{i:03d}" for i in range(300)]
for i in range(0, 300, 100):
    body = yaml.safe_dump_all([doc(n) for n in names[i:i + 100]], allow_unicode=True)
    ok(c.post("/api/v1/ai-agents/apply", headers={"Content-Type": "application/yaml"}, content=body.encode()))
for n in names[:30]:
    ok(c.post(f"/api/v1/ai-agents/{n}/mcp-servers", json={"mcp_deployment_name": "lt-kafka",
                                                         "allowed_groups": ["read", "topics"]}))

# --- 큰 OpenAPI 명세 ---
def spec(v):
    paths = {}
    for i in range(1500):
        paths[f"/res{i}/{{id}}/items"] = {"get": {
            "operationId": f"get{i}", "summary": f"자원 {i} 조회", "tags": [f"t{i % 20}"],
            "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                           {"name": "limit", "in": "query", "schema": {"type": "integer", "maximum": 1000}}],
            "responses": {"200": {"description": "ok", "content": {"application/json": {"schema": {
                "type": "object", "properties": {f"f{k}": {"type": "string", "description": "필드 설명 " * 3}
                                                 for k in range(8)}}}}}}}}
    return yaml.safe_dump({"openapi": "3.0.3", "info": {"title": "LT Big API", "version": f"1.{v}.0"},
                           "tags": [{"name": f"t{k}", "description": f"태그 {k}"} for k in range(20)],
                           "servers": [{"url": "https://api.example"}], "paths": paths}, allow_unicode=True)
s0 = spec(0)
print("spec bytes", len(s0.encode()))
ok(c.post("/api/v1/apis", json={"name": "lt-big", "spec_text": s0, "status": "published"}))
for v in range(1, 5):
    ok(c.post("/api/v1/apis/lt-big/specs", json={"spec_text": spec(v)}))
print("seed done")
