"""P-RC267 U11: U8's deferred smoke item on the live lab stack (u8_implementation.md "Deploy: deferred to U12").

The item: a dataset settings save with a vision-quantization change, on a dataset whose vision store has points,
with the converge outcome observed. U11b changed the quantization only on 0 points, which takes the bump arm, so the
in-place converge (RC-357, U8) had no live run.

  0. Before: MAX(knowledgebase.vision_generation) is 0; snapshot of every qdrant-go collection's point count.
  1. A throwaway fork-profile vision dataset (stages 2, quantization none) at g0; upload and parse one image page.
     Its g0 collection has points and no int8 quantization; no g1 collection.
  2. PUT vision_quantization none -> int8 with points: code 0 (the route waits for its converge), the row stays at
     g0, no g1 collection, the g0 count is unchanged, and the g0 collection config carries int8.
  3. A retrieval on the dataset returns a chunk with vision_hit (the vision branch still reads g0).
  4. Delete the dataset: g0 dropped, other collections equal to the snapshot, MAX(vision_generation) 0.
The RC-357 log scan runs outside this script (docker logs of api since the run's start).

Usage: python3 -I u8_converge_smoke.py <outdir>
Lab only: API 127.0.0.1:13000 with the tcm-copy token (never printed), qdrant-go by container IP (read-only GETs and
scrolls), lab MySQL read-only. The ingest encodes run on the lab Jina runtime (approved for throwaway lab datasets).
"""
import json
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
TENANT = "18ae692a25c011f0b40b0242ac140007"
PDF = Path("/home/jo/rf/ragflow_go/.runtime/vision/capture/seam-mixed.pdf")
EMBED = "jinaai/jina-embeddings-v4@default@HuggingFace"
QUESTION = "What is shown on this page?"

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
log, fails = [], [0]


def check(name, ok, detail=""):
    fails[0] += 0 if ok else 1
    line = f"{'PASS' if ok else 'FAIL'} {name} {detail}"
    print(line, flush=True)
    log.append(line)


def note(text):
    print("NOTE", text, flush=True)
    log.append("NOTE " + text)


def call(method, path, body=None, timeout=600, raw=None, ctype="application/json"):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as err:
        text, status = err.read().decode("utf-8", "replace"), err.code
    log.append(f"{method} {path} {'<file>' if raw is not None else json.dumps(body)[:600]} -> {status} {text[:1500]}")
    try:
        return status, json.loads(text)
    except ValueError:
        return status, {"raw": text[:500]}


def sql(query):
    res = subprocess.run(["timeout", "60", "docker", "exec", "ragflow-go-stack-mysql-go-1", "sh", "-c",
                          'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" ragflow_go -N -e "$0" 2>/dev/null', query],
                         capture_output=True, text=True, check=True)
    return [line.split("\t") for line in res.stdout.splitlines() if line]


def qdrant_ip():
    res = subprocess.run(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}", "qdrant-go"],
                         capture_output=True, text=True, check=True)
    return res.stdout.split()[0]


QDRANT = "http://%s:6333" % qdrant_ip()


def qget(path, body=None):
    req = urllib.request.Request(QDRANT + path, data=None if body is None else json.dumps(body).encode(),
                                 method="GET" if body is None else "POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, None


def collections():
    st, j = qget("/collections")
    return sorted(c["name"] for c in j["result"]["collections"])


def exact_count(name):
    st, j = qget(f"/collections/{name}/points/count", {"exact": True})
    return None if st != 200 else j["result"]["count"]


def info(name):
    st, j = qget(f"/collections/{name}")
    return None if st != 200 else j["result"]


def g0(ds):
    return f"ragflow_{TENANT}_{ds}_vision"


def g1(ds):
    return f"ragflow_{TENANT}_{ds}_g1_vision"


def snapshot():
    return {name: exact_count(name) for name in collections()}


def kb_row(ds):
    rows = sql(f"SELECT k.vision_generation, p.settings_generation FROM knowledgebase k "
               f"LEFT JOIN fork_dataset_profile p ON p.kb_id = k.id WHERE k.id='{ds}'")
    return rows[0] if rows else None


def parser_config():
    return {"enable_vision_rag": True, "vision_retrieval_id": EMBED, "vision_quantization": "none",
            "vision_sparse_mode": "off", "vision_adaptive_scope": False, "vision_search_stages": 2,
            "vision_use_toolkit": True, "artifact_enrichment_enabled": False, "layout_recognize": "DeepDOC",
            "raptor": {"use_raptor": False}, "graphrag": {"use_graphrag": False}}


def upload_and_parse(label, ds):
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{PDF.name}\"\r\n"
            f"Content-Type: application/pdf\r\n\r\n").encode() + PDF.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    st, j = call("POST", f"/datasets/{ds}/documents", raw=body, ctype=f"multipart/form-data; boundary={boundary}")
    docs = j.get("data") or []
    doc = docs[0]["id"] if docs else None
    check(f"{label} upload", j.get("code") == 0 and bool(doc), f"doc={doc}")
    if not doc:
        return None
    st, j = call("POST", f"/datasets/{ds}/documents/parse", {"document_ids": [doc]})
    check(f"{label} parse started", j.get("code") == 0, j.get("message", ""))
    deadline = time.time() + 1500
    state = None
    while time.time() < deadline:
        st, j = call("GET", f"/datasets/{ds}/documents?id={doc}")
        rows = ((j.get("data") or {}).get("docs") or [])
        state = rows[0] if rows else None
        if state and (state.get("ingestion_status") not in ("UNSTART", "CREATED", "SCHEDULED", "RUNNING", "STOPPING")
                      or float(state.get("progress") or 0) >= 1 or float(state.get("progress") or 0) < 0):
            break
        time.sleep(10)
    run = state and state.get("ingestion_status")
    check(f"{label} parse done", run in ("COMPLETED", "DONE") and int(state.get("chunk_count") or 0) > 0,
          f"run={run} progress={state and state.get('progress')} chunks={state and state.get('chunk_count')} "
          f"msg={(state or {}).get('progress_msg', '')[-200:]}")
    return doc


def quant_of(name):
    return json.dumps((info(name) or {}).get("config", {}))


ds = None
note("start " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
try:
    # 0. Before.
    before_max = sql("SELECT MAX(vision_generation) FROM knowledgebase")[0][0]
    check("0 MAX(vision_generation) before is 0", before_max == "0", f"max={before_max}")
    before = snapshot()
    note(f"{len(before)} collections before")

    # 1. g0 dataset with points.
    st, j = call("POST", "/datasets", {"name": f"u11-converge-{int(time.time())}", "chunk_method": "naive",
                                       "embedding_model": EMBED, "parser_config": parser_config()})
    ds = (j.get("data") or {}).get("id")
    check("1 create", j.get("code") == 0 and bool(ds), f"id={ds} code={j.get('code')} {j.get('message', '')}")
    if not ds:
        raise SystemExit
    doc = upload_and_parse("1", ds)
    c0 = exact_count(g0(ds))
    check("1 g0 collection has points", bool(c0), f"{g0(ds)} count={c0}")
    q_before = quant_of(g0(ds))
    (out / "g0_config_before.json").write_text(q_before)
    check("1 g0 has no int8 quantization", "int8" not in q_before, q_before[:400])
    check("1 no g1 collection", info(g1(ds)) is None)
    if not doc or not c0:
        raise SystemExit

    # 2. The V7 change with points converges in place.
    st, j = call("GET", f"/datasets?id={ds}")
    stored = ((j.get("data") or [{}])[0]).get("fork_parser_config") or {}
    row_before = kb_row(ds)
    t0 = time.time()
    st, j = call("PUT", f"/datasets/{ds}", {"parser_config": dict(stored, vision_quantization="int8")})
    note(f"PUT took {time.time() - t0:.1f}s; message={(j.get('message') or '')[:300]!r}")
    check("2 PUT quantization int8 accepted", j.get("code") == 0, f"code={j.get('code')} {(j.get('message') or '')[:300]}")
    row = kb_row(ds)
    check("2 row stays at g0", row is not None and row[0] == "0", f"before={row_before} after={row}")
    note(f"settings_generation before={row_before and row_before[1]} after={row and row[1]}")
    check("2 no g1 collection", info(g1(ds)) is None)
    c0_after = exact_count(g0(ds))
    check("2 g0 count unchanged", c0_after == c0, f"before={c0} after={c0_after}")
    q_after = quant_of(g0(ds))
    (out / "g0_config_after.json").write_text(q_after)
    check("2 g0 collection carries int8 quantization", "int8" in q_after, q_after[:400])

    # 3. Retrieval still served by the vision branch.
    st, j = call("POST", "/retrieval", {"dataset_ids": [ds], "question": QUESTION, "similarity_threshold": 0,
                                        "top_k": 64, "page_size": 30})
    (out / "retrieval.json").write_text(json.dumps(j, indent=1, ensure_ascii=False)[:200000])
    chunks = (j.get("data") or {}).get("chunks") or []
    vision = [c.get("id") for c in chunks if c.get("vision_hit")]
    check("3 retrieval ok", st == 200 and j.get("code") == 0 and bool(chunks), f"code={j.get('code')} chunks={len(chunks)}")
    check("3 a chunk carries vision_hit", bool(vision), f"vision_hit ids={vision[:5]} of {len(chunks)}")
finally:
    if ds:
        st, j = call("DELETE", "/datasets", {"ids": [ds]})
        check("4 dataset deleted", j.get("code") == 0, j.get("message", ""))
        time.sleep(5)
        check("4 g0 dropped", info(g0(ds)) is None, g0(ds))
        owned = [n for n in collections() if ds in n]
        check("4 no owned collection left", not owned, f"{owned}")
        after = snapshot()
        others = {n: c for n, c in before.items() if ds not in n} if "before" in dir() else {}
        changed = {n: (c, after.get(n)) for n, c in others.items() if after.get(n) != c}
        check("4 other collections untouched after the delete", not changed, f"changed={changed}")
        after_max = sql("SELECT MAX(vision_generation) FROM knowledgebase")[0][0]
        check("4 MAX(vision_generation) after is 0", after_max == "0", f"max={after_max}")
        check("4 kb row gone", kb_row(ds) is None)
    note("end " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    (out / "out.txt").write_text("\n".join(log) + f"\nFAILS {fails[0]}\n")
    print("FAILS", fails[0])
sys.exit(1 if fails[0] else 0)
