#!/usr/bin/env python3
"""RC-357 (prod step 2 design) Qdrant probe, lab qdrant-go only (container IP, never localhost:6333 = prod).

Q1  Does GET /collections/<c> show the new quantization_config and on_disk of both multivectors immediately after
    the update_collection call (PATCH) returns? Shape and diff mirror prod set_vision_quantization
    (rag/utils/qdrant_conn.py:1207-1229 @ ragflow_p1 242c7e876): both named multivectors get
    VectorParamsDiff(quantization_config=<cfg>|Disabled, on_disk=mode != "none").
Q2  What does the server do with SearchParams.quantization {rescore: true, oversampling: 2.0} on an UNQUANTIZED
    collection (prod _query_points_multivector :719-729)? Error, or ignored (same ids and scores as without params)?

Collection shape mirrors prod _vision_vectors_config (:296-326): two MAX_SIM multivectors with hnsw m=0, COSINE, plus
a global single vector (hnsw m=16). Sizes are small (dense 8, late 4, global 4); the server path does not depend on
them. The name has no `_vision` suffix so no lab code treats it as a vision collection. Deleted at the end.
Usage: probe.py <out-dir>
"""
import json, random, sys, time, uuid
import urllib.error, urllib.request
from pathlib import Path

BASE = "http://172.20.0.2:6333"
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
NAME = "rc357probe_" + uuid.uuid4().hex[:12]
log, fails = [], [0]
random.seed(357)
REPEATS = 10
N_POINTS = 300


def call(method, path, body=None, timeout=60):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, text = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read().decode()
    log.append(f"{method} {path} {json.dumps(body)[:200] if body is not None else ''} -> {status} {text[:600]}")
    try:
        return status, json.loads(text)
    except ValueError:
        return status, {}


def say(s):
    print(s, flush=True); log.append(s)


def check(name, ok, detail=""):
    fails[0] += 0 if ok else 1
    say(f"{'PASS' if ok else 'FAIL'} {name} {detail}")


def quant(mode):
    if mode == "int8":
        return {"scalar": {"type": "int8", "always_ram": True}}
    if mode == "binary":
        return {"binary": {"always_ram": True}}
    return None


def mv(n, dim):
    return [[random.uniform(-1, 1) for _ in range(dim)] for _ in range(n)]


def vec_params(name_info):
    v = name_info["result"]["config"]["params"]["vectors"]
    return {k: (v[k].get("quantization_config"), v[k].get("on_disk")) for k in ("dense", "late")}


def expected(mode):
    q = quant(mode)
    return (q, True if mode != "none" else False)


def matches(got, mode):
    q, on_disk = expected(mode)
    for k in ("dense", "late"):
        gq, gd = got[k]
        if q is None:
            if gq is not None:
                return False
        elif gq is None or list(gq.keys()) != list(q.keys()):
            return False
        if bool(gd) != on_disk:  # on_disk None counted as false (prod D1 strict reader)
            return False
    return True


def wait_green(limit=120):
    t0 = time.time()
    while time.time() - t0 < limit:
        _, r = call("GET", f"/collections/{NAME}")
        st = (r.get("result") or {}).get("status")
        if st == "green":
            return st, time.time() - t0
        time.sleep(0.5)
    return st, time.time() - t0


def query(params):
    body = {
        "prefetch": [{"query": mv(3, 8), "using": "dense", "limit": 50}],
        "query": mv(3, 4), "using": "late", "limit": 10, "with_payload": False,
    }
    if params is not None:
        body["params"] = params
    return body


RESCORE = {"quantization": {"rescore": True, "oversampling": 2.0}}

try:
    s, r = call("PUT", f"/collections/{NAME}", {
        "vectors": {
            "dense": {"size": 8, "distance": "Cosine", "multivector_config": {"comparator": "max_sim"}, "hnsw_config": {"m": 0}},
            "late": {"size": 4, "distance": "Cosine", "multivector_config": {"comparator": "max_sim"}, "hnsw_config": {"m": 0}},
            "global": {"size": 4, "distance": "Cosine", "hnsw_config": {"m": 16}},
        },
        "on_disk_payload": True,
    })
    check("collection created (mode none, prod legacy shape)", s == 200 and r.get("result") is True, str(s))
    pts = [{"id": i, "vector": {"dense": mv(random.randint(2, 6), 8), "late": mv(random.randint(2, 6), 4),
                                "global": [random.uniform(-1, 1) for _ in range(4)]}} for i in range(N_POINTS)]
    s, r = call("PUT", f"/collections/{NAME}/points?wait=true", {"points": pts}, timeout=120)
    check("points upserted", s == 200, f"{N_POINTS} points")
    _, info = call("GET", f"/collections/{NAME}")
    check("initial config is none", matches(vec_params(info), "none"), json.dumps(vec_params(info)))

    # ---- Q2 first, on the unquantized collection ----
    say("Q2: rescore/oversampling on an unquantized collection")
    random.seed(1); qa = query(None)
    random.seed(1); qb = query(RESCORE)
    sa, ra = call("POST", f"/collections/{NAME}/points/query", qa)
    sb, rb = call("POST", f"/collections/{NAME}/points/query", qb)
    pa = [(p["id"], p["score"]) for p in (ra.get("result") or {}).get("points", [])]
    pb = [(p["id"], p["score"]) for p in (rb.get("result") or {}).get("points", [])]
    say(f"Q2 without params: http {sa}, {len(pa)} hits; with rescore params: http {sb}, {len(pb)} hits")
    check("Q2 rescore on unquantized: accepted (no error)", sb == 200, str(sb))
    check("Q2 rescore on unquantized: same ids and scores as without params", pa == pb and len(pa) > 0,
          f"first {pb[:3]}")
    # the global-prefetch shape too (3-stage cascade)
    random.seed(2)
    q3 = {"prefetch": [{"prefetch": [{"query": [random.uniform(-1, 1) for _ in range(4)], "using": "global", "limit": 100}],
                        "query": mv(3, 8), "using": "dense", "limit": 50}],
          "query": mv(3, 4), "using": "late", "limit": 10}
    s3a, r3a = call("POST", f"/collections/{NAME}/points/query", q3)
    s3b, r3b = call("POST", f"/collections/{NAME}/points/query", dict(q3, params=RESCORE))
    p3a = [(p["id"], p["score"]) for p in (r3a.get("result") or {}).get("points", [])]
    p3b = [(p["id"], p["score"]) for p in (r3b.get("result") or {}).get("points", [])]
    check("Q2 3-stage shape: accepted and identical", s3b == 200 and p3a == p3b and len(p3a) > 0, f"http {s3a}/{s3b}")

    # ---- Q1: read-after-update visibility, prod's diff, every transition, REPEATS times ----
    say("Q1: GET right after PATCH returns")
    seq = ["int8", "binary", "none", "binary", "int8", "none"]
    immediate_ok, total = 0, 0
    for rep in range(REPEATS):
        for mode in seq:
            q = quant(mode)
            diff = {"quantization_config": q if q is not None else "Disabled", "on_disk": mode != "none"}
            t0 = time.time()
            s, r = call("PATCH", f"/collections/{NAME}", {"vectors": {"dense": diff, "late": diff}})
            t_patch = time.time() - t0
            _, info = call("GET", f"/collections/{NAME}")
            got = vec_params(info)
            ok = s == 200 and matches(got, mode)
            total += 1
            immediate_ok += ok
            st = info["result"].get("status")
            if rep == 0 or not ok:
                say(f"  rep {rep} -> {mode}: patch http {s} {t_patch*1000:.0f} ms; immediate GET status {st} "
                    f"config {json.dumps(got)} {'MATCH' if ok else 'MISMATCH'}")
            if rep == 0:
                # a search with rescore right after the switch, before green (prod's transient)
                random.seed(3)
                sq, rq = call("POST", f"/collections/{NAME}/points/query", query(RESCORE))
                say(f"  rep 0 -> {mode}: rescore query right after PATCH http {sq}, "
                    f"{len((rq.get('result') or {}).get('points', []))} hits")
                stg, waited = wait_green()
                _, info2 = call("GET", f"/collections/{NAME}")
                say(f"  rep 0 -> {mode}: status {stg} after {waited:.1f}s; config {json.dumps(vec_params(info2))}")
    check(f"Q1 immediate GET shows the new config ({immediate_ok}/{total})", immediate_ok == total)
finally:
    s, r = call("DELETE", f"/collections/{NAME}")
    check("probe collection deleted", s == 200, str(s))
    s, r = call("GET", "/collections")
    left = [c["name"] for c in (r.get("result") or {}).get("collections", []) if c["name"].startswith("rc357probe_")]
    check("no rc357probe_ leftovers", not left, str(left))

log.append(f"FAILS {fails[0]}")
(out / "probe_log.txt").write_text("\n".join(log) + "\n")
(out / "result.txt").write_text("\n".join(x for x in log if x.startswith(("PASS", "FAIL", "Q", "  rep"))) + f"\nFAILS {fails[0]}\n")
print("FAILS", fails[0])
