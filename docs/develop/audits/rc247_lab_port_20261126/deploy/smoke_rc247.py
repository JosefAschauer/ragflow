"""RC-247 live lab smoke after the deploy (plan "Deploy"): two throwaway vision datasets, one small PDF each.

  A. Stage 2: create, upload, parse; its per-dataset vision collection has no vision_global. A PUT raising
     vision_search_stages to 3 is refused with the stage-step text and nothing is saved (stages stays 2).
  B. Stage 3: create, upload, parse; its collection carries vision_global. A throwaway chat on it with every model
     call on the chat stub runs one non-stream turn; the api's "fork answer turn" log line then admits
     vision_query_S23s (the split stage 1 through the live gateway to qdrant-go).
  C. Cleanup: the chat and both datasets are deleted; their vision collections are gone.

Usage: python3 -I smoke_rc247.py <outdir>
Uses the tcm-copy API token (never printed). Lab only: API 127.0.0.1:13000, qdrant-go by container IP (read-only
GETs), lab MySQL read-only. Ingest encodes run on the lab Jina runtime (approved for throwaway lab datasets).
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
STUB = "lab-chat-stub@chat-stub@OpenAI-API-Compatible"
STUB_CHAT = "966f337eca2d4e2f89ae273e8808daea"
# A page with an image: a born-digital text-only page is no vision unit (the fork's source-provenance rule), so the
# first run with test/benchmark/test_docs/Doc1.pdf created no vision collection (smoke_run1/).
PDF = Path(sys.argv[2] if len(sys.argv) > 2 else "/home/jo/rf/ragflow_go/.runtime/vision/capture/seam-mixed.pdf")
EMBED = "jinaai/jina-embeddings-v4@default@HuggingFace"
QUESTION = "What is the purpose of RAGFlow?"
REFUSAL = "Vision search stages cannot change to 3"

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
log, fails = [], [0]


def check(name, ok, detail=""):
    fails[0] += 0 if ok else 1
    line = f"{'PASS' if ok else 'FAIL'} {name} {detail}"
    print(line, flush=True)
    log.append(line)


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


def qdrant_ip():
    res = subprocess.run(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}", "qdrant-go"],
                         capture_output=True, text=True, check=True)
    return res.stdout.split()[0]


QDRANT = "http://%s:6333" % qdrant_ip()


def collection(ds):
    name = f"ragflow_{TENANT}_{ds}_vision"
    try:
        with urllib.request.urlopen(f"{QDRANT}/collections/{name}", timeout=30) as resp:
            info = json.loads(resp.read())["result"]
    except urllib.error.HTTPError as err:
        return name, None, err.code
    return name, sorted(info["config"]["params"]["vectors"]), info.get("points_count")


def parser_config(stages):
    return {"enable_vision_rag": True, "vision_retrieval_id": EMBED, "vision_quantization": "none",
            "vision_sparse_mode": "off", "vision_adaptive_scope": False, "vision_search_stages": stages,
            "vision_use_toolkit": True, "artifact_enrichment_enabled": False, "layout_recognize": "DeepDOC",
            "raptor": {"use_raptor": False}, "graphrag": {"use_graphrag": False}}


def make_dataset(label, stages):
    name = f"rc247-smoke-{label}-{int(time.time())}"
    st, j = call("POST", "/datasets", {"name": name, "chunk_method": "naive", "embedding_model": EMBED,
                                       "parser_config": parser_config(stages)})
    ds = (j.get("data") or {}).get("id")
    check(f"{label} create (stages {stages})", j.get("code") == 0 and bool(ds), f"id={ds} code={j.get('code')} {j.get('message', '')}")
    return ds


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
        # The Go listing reports ingestion_status (handler/document.go:1233), not the fork's run.
        if state and (state.get("ingestion_status") not in ("UNSTART", "CREATED", "SCHEDULED", "RUNNING", "STOPPING")
                      or float(state.get("progress") or 0) >= 1 or float(state.get("progress") or 0) < 0):
            break
        time.sleep(10)
    run = state and state.get("ingestion_status")
    check(f"{label} parse done", run in ("COMPLETED", "DONE") and int(state.get("chunk_count") or 0) > 0,
          f"run={run} progress={state and state.get('progress')} chunks={state and state.get('chunk_count')} msg={(state or {}).get('progress_msg', '')[-200:]}")
    return doc


def api_log_since(since):
    res = subprocess.run(["docker", "logs", "--since", since, "ragflow-go-app-api-1"], capture_output=True, text=True)
    return [line for line in (res.stdout + res.stderr).splitlines() if "fork answer turn" in line]


created = {}
try:
    # A: stage 2, populated, then a refused raise to 3.
    ds2 = created["ds2"] = make_dataset("A", 2)
    if ds2 and upload_and_parse("A", ds2):
        name, vectors, points = collection(ds2)
        check("A collection lacks vision_global", vectors is not None and "vision_global" not in vectors and points,
              f"{name} vectors={vectors} points={points}")
        st, j = call("GET", f"/datasets?id={ds2}")
        stored = ((j.get("data") or [{}])[0]).get("fork_parser_config") or {}
        raised = dict(stored, vision_search_stages=3)
        st, j = call("PUT", f"/datasets/{ds2}", {"parser_config": raised})
        check("A raise to 3 refused with the stage-step text", j.get("code") != 0 and REFUSAL in (j.get("message") or ""),
              f"code={j.get('code')} message={(j.get('message') or '')[:300]}")
        st, j = call("GET", f"/datasets?id={ds2}")
        after = ((j.get("data") or [{}])[0]).get("fork_parser_config") or {}
        check("A stages stays 2", after.get("vision_search_stages") == 2, f"stages={after.get('vision_search_stages')}")
    # B: stage 3, populated, one stub answer turn through the split stage 1.
    ds3 = created["ds3"] = make_dataset("B", 3)
    if ds3 and upload_and_parse("B", ds3):
        name, vectors, points = collection(ds3)
        check("B collection carries vision_global", vectors is not None and "vision_global" in vectors and points,
              f"{name} vectors={vectors} points={points}")
        st, j = call("GET", f"/chats/{STUB_CHAT}")
        src = j["data"]
        req = {"name": f"rc247-smoke-chat-{int(time.time())}", "dataset_ids": [ds3], "llm_id": STUB,
               "llm_setting": src.get("llm_setting") or {}, "prompt_config": src.get("prompt_config") or {},
               "rerank_id": src.get("rerank_id")}
        for key in ("top_n", "top_k", "similarity_threshold", "vector_similarity_weight"):
            if src.get(key) is not None:
                req[key] = src[key]
        st, j = call("POST", "/chats", req)
        chat = created["chat"] = (j.get("data") or {}).get("id")
        check("B stub chat created", j.get("code") == 0 and bool(chat), f"id={chat} {j.get('message', '')}")
        if chat:
            run = "rc247-smoke-" + uuid.uuid4().hex[:8]
            subprocess.run(["timeout", "30", "docker", "exec", "ragflow-go-chat-stub-chat-stub-1", "/lab-python/bin/python", "-B",
                            "/stub/chat_stub.py", "ctl", "begin", run,
                            json.dumps({"mode": "script", "default": "RAGFlow is an open source RAG engine."})], check=True)
            since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            try:
                st, j = call("POST", "/chat/completions", {"chat_id": chat, "question": QUESTION, "stream": False}, timeout=900)
            finally:
                subprocess.run(["timeout", "30", "docker", "exec", "ragflow-go-chat-stub-chat-stub-1", "/lab-python/bin/python",
                                "-B", "/stub/chat_stub.py", "ctl", "end", run])
            answer = (j.get("data") or {}).get("answer") if isinstance(j.get("data"), dict) else None
            check("B turn answered", st == 200 and j.get("code") == 0 and bool(answer), f"code={j.get('code')} answer={str(answer)[:120]}")
            time.sleep(3)
            lines = api_log_since(since)
            (out / "fork_answer_turn.txt").write_text("\n".join(lines) + "\n")
            check("B turn admitted vision_query_S23s", any("vision_query_S23s" in line for line in lines),
                  f"{len(lines)} turn line(s)")
            check("B turn refused nothing", lines and all('"refusals": []' in line or "refusals\":[]" in line or "refusals=[]" in line
                                                          for line in lines), "see fork_answer_turn.txt")
finally:
    if created.get("chat"):
        call("DELETE", "/chats", {"ids": [created["chat"]]})
    ids = [d for k, d in created.items() if k.startswith("ds") and d]
    if ids:
        st, j = call("DELETE", "/datasets", {"ids": ids})
        check("C datasets deleted", j.get("code") == 0, j.get("message", ""))
        time.sleep(5)
        for ds in ids:
            name, vectors, points = collection(ds)
            check(f"C {ds} vision collection gone", vectors is None, f"{name} {points}")
    (out / "smoke_out.txt").write_text("\n".join(log) + f"\nFAILS {fails[0]}\n")
    print("FAILS", fails[0])
sys.exit(1 if fails[0] else 0)
