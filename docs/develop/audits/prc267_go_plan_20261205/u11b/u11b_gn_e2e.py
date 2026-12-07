"""P-RC267 U11b: the gN e2e on the live lab stack, the first step after U12's start (PLAN §3 U11b row).

  0. Before: MAX(knowledgebase.vision_generation) is 0; snapshot of every qdrant-go collection's point count.
  1. A throwaway fork-profile vision dataset (stages 2, quantization none) at g0; upload and parse one image page.
     Its g0 collection has points; no g1 collection.
  2. Delete the document; the g0 collection reaches 0 points.
  3. PUT a V7 change (vision_quantization none -> int8) on 0 points: the route bumps, the row reads
     vision_generation 1.
  4. Upload and parse again: the points are in ..._g1_vision, the g0 collection got no new writes (still 0), the
     new task rows carry the stamp 1.
  5. A retrieval on the dataset returns a chunk that is in the g1 collection.
  6. Other datasets' collections are untouched (point counts equal to the snapshot, no collection gone).
  7. Delete the dataset: every owned generation (g0, g1) is dropped; the others are untouched; MAX(vision_generation)
     over the remaining rows is 0.

Failure state (PLAN): any check fails -> the dataset is deleted in `finally`, and U12's rollback is then decided.
Usage: python3 -I u11b_gn_e2e.py <outdir>
Uses the tcm-copy API token (never printed). Lab only: API 127.0.0.1:13000, qdrant-go by container IP (read-only
GETs and scrolls), lab MySQL read-only. Ingest encodes run on the lab Jina runtime (approved for throwaway lab
datasets).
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
    # Split on the tab only: strip() would eat the leading tab of a row whose first column is "".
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


def strings_in(obj, acc):
    if isinstance(obj, str):
        acc.add(obj)
    elif isinstance(obj, dict):
        for value in obj.values():
            strings_in(value, acc)
    elif isinstance(obj, list):
        for value in obj:
            strings_in(value, acc)
    return acc


ds = None
try:
    # 0. Before.
    before_max = sql("SELECT MAX(vision_generation) FROM knowledgebase")[0][0]
    check("0 MAX(vision_generation) before is 0", before_max == "0", f"max={before_max}")
    before = snapshot()
    note(f"{len(before)} collections before")

    # 1. g0 dataset, first ingest.
    st, j = call("POST", "/datasets", {"name": f"u11b-gn-{int(time.time())}", "chunk_method": "naive",
                                       "embedding_model": EMBED, "parser_config": parser_config()})
    ds = (j.get("data") or {}).get("id")
    check("1 create", j.get("code") == 0 and bool(ds), f"id={ds} code={j.get('code')} {j.get('message', '')}")
    if not ds:
        raise SystemExit
    row = kb_row(ds)
    check("1 row at g0", row is not None and row[0] == "0", f"row={row}")
    doc = upload_and_parse("1", ds)
    c0 = exact_count(g0(ds))
    check("1 g0 collection has points", bool(c0), f"{g0(ds)} count={c0}")
    check("1 no g1 collection", info(g1(ds)) is None)
    if not doc or not c0:
        raise SystemExit

    # 2. Delete the document: g0 reaches 0 points.
    st, j = call("DELETE", f"/datasets/{ds}/documents", {"ids": [doc]})
    check("2 document deleted", j.get("code") == 0, j.get("message", ""))
    for _ in range(30):
        c0 = exact_count(g0(ds))
        if c0 == 0:
            break
        time.sleep(2)
    check("2 g0 points 0", c0 == 0, f"count={c0} collection_present={info(g0(ds)) is not None}")

    # 3. The V7 change on 0 points bumps.
    st, j = call("GET", f"/datasets?id={ds}")
    stored = ((j.get("data") or [{}])[0]).get("fork_parser_config") or {}
    row_before = kb_row(ds)
    st, j = call("PUT", f"/datasets/{ds}", {"parser_config": dict(stored, vision_quantization="int8")})
    check("3 PUT quantization int8 accepted", j.get("code") == 0, f"code={j.get('code')} {(j.get('message') or '')[:300]}")
    row = kb_row(ds)
    check("3 row bumped to g1", row is not None and row[0] == "1", f"before={row_before} after={row}")
    check("3 settings_generation advanced", row is not None and row_before is not None and int(row[1]) > int(row_before[1]),
          f"before={row_before} after={row}")
    note(f"after bump: g0 present={info(g0(ds)) is not None}, g1 present={info(g1(ds)) is not None}")

    # 4. Second ingest lands in g1.
    doc2 = upload_and_parse("4", ds)
    c1 = exact_count(g1(ds))
    c0 = exact_count(g0(ds))
    check("4 g1 collection has points", bool(c1), f"{g1(ds)} count={c1}")
    check("4 g0 got no new writes", c0 in (0, None), f"{g0(ds)} count={c0}")
    g1info = info(g1(ds)) or {}
    quant = json.dumps(g1info.get("config", {}))
    check("4 g1 collection carries int8 quantization", "int8" in quant, quant[:400])
    stamps = sql(f"SELECT task_type, vision_generation FROM task WHERE doc_id='{doc2}'") if doc2 else []
    check("4 task rows stamped 1", bool(stamps) and all(s[-1] == "1" for s in stamps), f"rows={stamps}")

    # 5. Retrieval hits g1.
    st, j = call("POST", "/retrieval", {"dataset_ids": [ds], "question": QUESTION, "similarity_threshold": 0,
                                        "top_k": 64, "page_size": 30})
    (out / "retrieval.json").write_text(json.dumps(j, indent=1, ensure_ascii=False)[:200000])
    chunks = (j.get("data") or {}).get("chunks") or []
    st, sc = qget(f"/collections/{g1(ds)}/points/scroll", {"limit": 1000, "with_payload": True, "with_vector": False})
    g1_points = (sc or {}).get("result", {}).get("points", [])
    g1_strings = strings_in([p.get("payload") for p in g1_points], set()) | {str(p.get("id")) for p in g1_points}
    hits = [c.get("id") for c in chunks if c.get("id") in g1_strings]
    check("5 retrieval ok", st == 200 and j.get("code") == 0 and bool(chunks), f"code={j.get('code')} chunks={len(chunks)}")
    check("5 retrieval returns a g1 point's chunk", bool(hits), f"hits={hits[:5]} of {len(chunks)}; g1 points={len(g1_points)}")

    # 6. Others untouched while the dataset lives.
    mid = snapshot()
    others = {n: c for n, c in before.items() if ds not in n}
    changed = {n: (c, mid.get(n)) for n, c in others.items() if mid.get(n) != c}
    check("6 other collections untouched", not changed, f"changed={changed}")
finally:
    if ds:
        st, j = call("DELETE", "/datasets", {"ids": [ds]})
        check("7 dataset deleted", j.get("code") == 0, j.get("message", ""))
        time.sleep(5)
        check("7 g0 dropped", info(g0(ds)) is None, g0(ds))
        check("7 g1 dropped", info(g1(ds)) is None, g1(ds))
        owned = [n for n in collections() if ds in n]
        check("7 no owned collection left", not owned, f"{owned}")
        after = snapshot()
        others = {n: c for n, c in before.items() if ds not in n} if "before" in dir() else {}
        changed = {n: (c, after.get(n)) for n, c in others.items() if after.get(n) != c}
        check("7 other collections untouched after the delete", not changed, f"changed={changed}")
        after_max = sql("SELECT MAX(vision_generation) FROM knowledgebase")[0][0]
        check("7 MAX(vision_generation) after is 0", after_max == "0", f"max={after_max}")
        check("7 kb row gone", kb_row(ds) is None)
    (out / "u11b_out.txt").write_text("\n".join(log) + f"\nFAILS {fails[0]}\n")
    print("FAILS", fails[0])
sys.exit(1 if fails[0] else 0)
