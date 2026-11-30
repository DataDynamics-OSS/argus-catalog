# SPDX-License-Identifier: Apache-2.0
"""에이전트 연동 API 폐루프 부하기 — 시나리오 여러 개를 동시에 돌리고 시나리오별 처리량·지연을 JSON 으로 출력.

load.py --base URL --key KEY --duration S  scenario...
scenario = name:method:path:concurrency[:flag,flag,...|:body=JSON]
  flag: etag(받은 ETag 로 If-None-Match) · tok(--token 을 X-Argus-Ingest-Token 으로, API 키 대신) ·
        audit=N(요청마다 새 MCP 감사 이벤트 N건 생성, 1/4 은 위반) · body=JSON(맨 끝)
"""
import argparse, asyncio, itertools, json, time, uuid
import aiohttp

_seq = itertools.count()

def audit_body(n):
    """MCP 감사 이벤트 n 건 — 해시가 겹치지 않게 매번 새 값, 4건 중 1건은 승인 범위 밖(위반)."""
    now = time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime())
    ev = []
    for _ in range(n):
        i = next(_seq)
        topic = "payments" if i % 4 == 0 else "app-orders"
        ev.append({"ts": now, "session": f"lt-{i // 50}", "tool": "create_topic", "user": f"agent-{i % 7}",
                   "args": {"topic": topic, "partitions": 3, "nonce": uuid.uuid4().hex}, "ok": True})
    return json.dumps({"events": ev}).encode()

def pct(xs, p):
    if not xs: return None
    xs = sorted(xs); k = max(0, min(len(xs) - 1, int(round(p / 100 * len(xs) + 0.5)) - 1)); return xs[k]

async def worker(sess, sc, base, hdr, stop_at, out):
    etag = None
    while time.monotonic() < stop_at:
        h = dict(sc["hdr"] or hdr)
        if sc["etag"] and etag: h["If-None-Match"] = etag
        body = audit_body(sc["audit"]) if sc["audit"] else sc["body"]
        t = time.monotonic()
        try:
            async with sess.request(sc["method"], base + sc["path"], headers=h, data=body) as r:
                await r.read()
                st = r.status
                if sc["etag"] and r.headers.get("ETag"): etag = r.headers["ETag"]
        except Exception as e:
            st = f"exc:{type(e).__name__}"
        out["lat"].append(time.monotonic() - t); out["status"][str(st)] = out["status"].get(str(st), 0) + 1

async def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--base"); ap.add_argument("--key"); ap.add_argument("--duration", type=float, default=20)
    ap.add_argument("--timeout", type=float, default=60); ap.add_argument("--token", default="")
    ap.add_argument("scenarios", nargs="+"); a = ap.parse_args()
    scs = []
    for s in a.scenarios:
        parts = s.split(":", 4)
        name, method, path, conc = parts[:4]; extra = parts[4] if len(parts) > 4 else ""
        body = extra[5:].encode() if extra.startswith("body=") else None
        flags = {} if body else dict((f.split("=", 1) + [""])[:2] for f in extra.split(",") if f)
        tok_hdr = {"X-Argus-Ingest-Token": a.token, "Content-Type": "application/json"} if "tok" in flags else None
        scs.append({"name": name, "method": method, "path": path, "conc": int(conc), "etag": "etag" in flags,
                    "body": body, "hdr": tok_hdr, "audit": int(flags["audit"]) if flags.get("audit") else 0})
    hdr = {"X-API-Key": a.key, "Content-Type": "application/json"}
    conn = aiohttp.TCPConnector(limit=0)
    async with aiohttp.ClientSession(connector=conn, timeout=aiohttp.ClientTimeout(total=a.timeout)) as sess:
        start = time.monotonic(); stop_at = start + a.duration; outs = {}
        tasks = []
        for sc in scs:
            outs[sc["name"]] = {"lat": [], "status": {}}
            tasks += [asyncio.create_task(worker(sess, sc, a.base, hdr, stop_at, outs[sc["name"]])) for _ in range(sc["conc"])]
        await asyncio.gather(*tasks)
        elapsed = time.monotonic() - start
    res = {}
    for sc in scs:
        o = outs[sc["name"]]; n = len(o["lat"])
        res[sc["name"]] = {"conc": sc["conc"], "n": n, "rps": round(n / elapsed, 1), "p50": round(pct(o["lat"], 50) or 0, 3),
                           "p95": round(pct(o["lat"], 95) or 0, 3), "max": round(max(o["lat"] or [0]), 3), "status": o["status"]}
    print(json.dumps(res, ensure_ascii=False))

asyncio.run(main())
