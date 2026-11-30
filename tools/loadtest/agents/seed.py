# SPDX-License-Identifier: Apache-2.0
"""seed.py <base_url> <out_key_file> [admin_password] — 관리자 로그인, API 키 발급, 부하 테스트용 에이전트 등록."""
import json, sys
import httpx

base, out = sys.argv[1], sys.argv[2]
FIRST = sys.argv[3] if len(sys.argv) > 3 else "admin"
c = httpx.Client(base_url=base, timeout=60)
NEW = "LoadTest!2026pw"
r = c.post("/api/v1/auth/login", json={"username": "admin", "password": FIRST})
if r.status_code != 200:
    r = c.post("/api/v1/auth/login", json={"username": "admin", "password": NEW})
r.raise_for_status()
tok = r.json()["access_token"]
h = {"Authorization": f"Bearer {tok}"}
r = c.post("/api/v1/auth/change-password", headers=h, json={"current_password": FIRST, "new_password": NEW})
if r.status_code == 200:
    tok = r.json()["access_token"]; h = {"Authorization": f"Bearer {tok}"}
scopes = [s["code"] for s in c.get("/api/v1/api-keys/scopes", headers=h).json()]
r = c.post("/api/v1/api-keys", headers=h, json={"name": "loadtest", "role": "argus-admin", "scopes": scopes, "expires_in_days": 0})
if r.status_code >= 300:
    r = c.post("/api/v1/api-keys", headers=h, json={"name": "loadtest", "role": "argus-admin", "scopes": scopes})
r.raise_for_status()
key = r.json()["api_key"]
open(out, "w").write(key)

def doc(name):
    return {"apiVersion": "argus.catalog/v1", "kind": "Agent",
            "metadata": {"name": name, "displayName": name, "owner": "admin", "department": "LT", "category": "customer-service"},
            "spec": {"description": "부하 테스트", "version": "1.0.0", "status": "active",
                     "model": {"name": "gpt-4o", "provider": "openai"},
                     "runtime": {"framework": "langgraph", "maxSteps": 12},
                     "interface": {"endpoint": "https://agents.example/" + name},
                     "governance": {"piiHandling": "masked", "hitlRequired": True, "budgetLimit": 300},
                     "capabilities": ["a", "b"],
                     "tools": [{"name": f"tool.{i}", "risk": "low" if i % 3 else "high",
                                "requiresApproval": i % 3 == 0} for i in range(8)]}}

import yaml
names = ["lt.policy", "lt.n0", "lt.n10k", "lt.n100k", "lt.n1m", "lt.hook"]
body = yaml.safe_dump_all([doc(n) for n in names], allow_unicode=True)
r = c.post("/api/v1/ai-agents/apply", headers={"X-API-Key": key, "Content-Type": "application/yaml"}, content=body.encode())
print(r.status_code, json.dumps(r.json().get("summary")))
print("policy:", c.get("/api/v1/ai-agents/lt.policy/policy", headers={"X-API-Key": key}).status_code)
