#!/bin/bash
# bench.sh <base_url> <api_key> <out.jsonl> — 시나리오를 차례로 돌려 결과를 JSON 줄로 남긴다.
#   환경변수: D(시나리오당 초, 기본 20) · CPUS(부하기를 묶을 CPU, 예: 62,63 — 서버·DB 와 같은 코어에 두면 2코어 장비 재현)
#            PY(파이썬, aiohttp 필요) · BATCH=1(묶음 수집 시나리오도)
set -u
here=$(cd "$(dirname "$0")" && pwd)
base=$1; key=$2; out=$3; D=${D:-20}; PY=${PY:-python3}
pin() { if [ -n "${CPUS:-}" ]; then taskset -c "$CPUS" "$@"; else "$@"; fi; }
: > "$out"
INV='body={"status":"success","latency_ms":120,"input_tokens":100,"output_tokens":50,"cost":0.01,"consumer":"team-1"}'
HOOK='body={"stage":"pre_exec","decision":"allow","policy_ref":"tool.1","consumer":"team-1"}'
run() { label=$1; shift; r=$(pin "$PY" "$here/load.py" --base "$base" --key "$key" --duration "$D" "$@"); echo "{\"label\":\"$label\",\"result\":$r}" | tee -a "$out"; sleep 2; }
P=/api/v1/ai-agents/lt.policy/policy
for c in 10 50 200; do run "policy c=$c" p:GET:$P:$c; done
for c in 10 50 200; do run "policy-etag c=$c" p:GET:$P:$c:etag; done
for a in n0 n10k n100k n1m; do run "ingest $a c=10" i:POST:/api/v1/ai-agents/lt.$a/invocations:10:"$INV"; done
run "hook c=10" h:POST:/api/v1/ai-agents/lt.hook/hook-events:10:"$HOOK"
run "mixed policy c=10 + ingest n1m c=2" p:GET:$P:10 i:POST:/api/v1/ai-agents/lt.n1m/invocations:2:"$INV"
run "metering n1m c=2" m:GET:/api/v1/ai-agents/lt.n1m/metering:2
if [ "${BATCH:-0}" = 1 ]; then
  B=$("$PY" -c "import json;print(json.dumps({'items':[{'status':'success','latency_ms':100+i,'input_tokens':10,'output_tokens':5,'cost':0.001,'consumer':'team-1'} for i in range(100)]}))")
  run "batch100 n1m c=4" b:POST:/api/v1/ai-agents/lt.n1m/invocations/batch:4:"body=$B"
fi
