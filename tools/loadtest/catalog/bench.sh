#!/bin/bash
# bench.sh <base_url> <api_key> <mcp_token> <out.jsonl> — AI · API 카탈로그 시나리오를 차례로 돌려 결과를 JSON 줄로 남긴다.
#   환경변수: D(시나리오당 초, 기본 20) · CPUS(부하기 CPU) · PY(aiohttp 있는 파이썬)
set -u
here=$(cd "$(dirname "$0")" && pwd); L=$here/../agents/load.py
base=$1; key=$2; tok=$3; out=$4; D=${D:-20}; PY=${PY:-python3}
pin() { if [ -n "${CPUS:-}" ]; then taskset -c "$CPUS" "$@"; else "$@"; fi; }
: > "$out"
run() { label=$1; shift; r=$(pin "$PY" "$L" --base "$base" --key "$key" --token "$tok" --duration "${RD:-$D}" "$@"); echo "{\"label\":\"$label\",\"result\":$r}" | tee -a "$out"; sleep 2; }
BUNDLE=/api/v1/mcp-deployments/lt-kafka/policy-bundle
AUDIT=/api/v1/mcp-deployments/lt-kafka/audit-events
AP=/api/v1/ai-agents/lt.a000/policy        # lt-kafka 에 연결된 에이전트
AP2=/api/v1/ai-agents/lt.a200/policy       # 연결 없는 에이전트
run "mcp bundle pull etag c=20"                 b:GET:$BUNDLE:20:tok,etag
# 정책 캐시 안전 TTL(60초)을 넘겨야 배포 updated_at 변경이 에이전트 ETag 에 드러난다
RD=150 run "agent policy etag c=10 + mcp pull c=5 (150s)" a:GET:$AP:10:etag b:GET:$BUNDLE:5:tok,etag
run "mcp audit ingest 200ev c=4"                i:POST:$AUDIT:4:tok,audit=200
run "agent policy c=10 + audit ingest c=2"      p:GET:$AP2:10 i:POST:$AUDIT:2:tok,audit=200
run "mcp control-overview c=2"                  o:GET:/api/v1/mcp-servers/control-overview:2
run "mcp audit list c=2"                        l:GET:/api/v1/mcp-servers/audit-events?page=1\&page_size=20:2
run "models list c=10"                          m:GET:/api/v1/models?page=1\&page_size=20:10
run "models stats c=2"                          s:GET:/api/v1/models/stats:2
run "api detail(2.4MB spec) c=4"                d:GET:/api/v1/apis/lt-big:4
run "api lint c=2"                              t:GET:/api/v1/apis/lt-big/lint:2
run "agent policy c=10 + api detail c=2"        p:GET:$AP2:10 d:GET:/api/v1/apis/lt-big:2
run "agents list c=10"                          g:GET:/api/v1/ai-agents?page=1\&page_size=20:10
run "agents stats c=4"                          s:GET:/api/v1/ai-agents/stats:4
