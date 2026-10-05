"""Gate D lab driver: bootstrap and scenarios through the real Go API.

Runs inside a container on the internal lab network (ragflow-api:9380), never
from the host. Standard library only. Usage:

    python d6_lab.py bootstrap            # user, embedding provider, dataset
    python d6_lab.py ingest <pdf>         # upload, parse, wait, print the run
    python d6_lab.py state                # dataset documents and counts

The lab user's password is read from /run/secrets/lab-user-password and never
printed. State (dataset id, model id) lives in /work/lab-state.json.
"""
import json
import mimetypes
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = "http://ragflow-api:9380/api/v1"
EMAIL = "ingest-check@ragflow-go.example"
STATE = Path("/work/lab-state.json")
EMBEDDING_PROVIDER = "HuggingFace"  # the fork's factory name for the local Jina runtime
EMBEDDING_MODEL = "jinaai/jina-embeddings-v4"
EMBEDDING_BASE_URL = "http://model-egress:18080"  # single-destination forwarder (L14)
EMBEDDING_MAX_TOKENS = 32768  # the fork's catalog value for jina-embeddings-v4


def password():
    return Path("/run/secrets/lab-user-password").read_text().strip()


def call(method, path, body=None, token=None, raw=None, content_type="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(API + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", content_type)
    if token:
        req.add_header("Authorization", token)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = resp.read()
            return resp.status, json.loads(payload) if payload else {}, resp.headers
    except urllib.error.HTTPError as err:
        payload = err.read()
        try:
            return err.code, json.loads(payload), err.headers
        except ValueError:
            return err.code, {"raw": payload[:300].decode(errors="replace")}, err.headers


def ok(step, status, body):
    if status // 100 != 2 or body.get("code", 0) != 0:
        print(f"{step}: HTTP {status} {json.dumps(body)[:400]}")
        sys.exit(1)
    return body.get("data")


def login():
    status, body, headers = call("POST", "/auth/login", {"email": EMAIL, "password": password()})
    ok("login", status, body)
    token = headers.get("Authorization")
    if not token:
        print("login: no Authorization header")
        sys.exit(1)
    return token


def bootstrap():
    status, body, _ = call("POST", "/users", {"email": EMAIL, "password": password(), "nickname": "ingest-check"})
    print("register", status, body.get("code"), body.get("message", "")[:80])
    token = login()
    status, body, _ = call("PUT", "/providers", {"provider_name": EMBEDDING_PROVIDER}, token)
    print("provider", status, body.get("code"), body.get("message", "")[:80])
    status, body, _ = call("POST", f"/providers/{EMBEDDING_PROVIDER}/instances", {
        "instance_name": "jina-runtime", "api_key": "", "base_url": EMBEDDING_BASE_URL,
        "model_info": [{"model_name": EMBEDDING_MODEL, "model_type": ["embedding"], "max_tokens": EMBEDDING_MAX_TOKENS}],
    }, token)
    print("instance", status, body.get("code"), body.get("message", "")[:80])
    status, body, _ = call("GET", f"/providers/{EMBEDDING_PROVIDER}/instances/jina-runtime/models", token=token)
    models = ok("instance models", status, body)
    print("models", json.dumps(models)[:400])
    if not any(m.get("name") == EMBEDDING_MODEL for m in (models or [])):
        print("model not enrolled:", EMBEDDING_MODEL)
        sys.exit(1)
    model_id = f"{EMBEDDING_MODEL}@jina-runtime@{EMBEDDING_PROVIDER}"  # composite model@instance@provider
    status, body, _ = call("POST", "/datasets", {"name": "fork-profile-" + uuid.uuid4().hex[:8], "embedding_model": model_id,
                                                 "parser_id": "naive"}, token)
    dataset = ok("dataset", status, body)
    STATE.write_text(json.dumps({"dataset_id": dataset["id"], "model_id": model_id}))
    print("dataset", dataset["id"], "embedding", dataset.get("embd_id") or dataset.get("embedding_model"))


def ingest(pdf):
    state = json.loads(STATE.read_text())
    token = login()
    path = Path(pdf)
    boundary = uuid.uuid4().hex
    mime = mimetypes.guess_type(path.name)[0] or "application/pdf"
    form = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n").encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    status, body, _ = call("POST", f"/datasets/{state['dataset_id']}/documents", raw=form, token=token,
                           content_type=f"multipart/form-data; boundary={boundary}")
    docs = ok("upload", status, body)
    doc_id = docs[0]["id"]
    print("uploaded", doc_id, path.name)
    status, body, _ = call("POST", f"/datasets/{state['dataset_id']}/documents/parse", {"document_ids": [doc_id]}, token)
    ok("parse", status, body)
    started = time.time()
    while time.time() - started < 1800:
        time.sleep(5)
        status, body, _ = call("GET", f"/datasets/{state['dataset_id']}/documents?id={doc_id}", token=token)
        data = ok("poll", status, body)
        doc = (data.get("docs") or data.get("documents") or [{}])[0] if isinstance(data, dict) else data[0]
        run = doc.get("run", doc.get("status"))
        progress = doc.get("progress")
        print(f"{time.time() - started:6.1f}s run={run} progress={progress} chunks={doc.get('chunk_count', doc.get('chunk_num'))}")
        # Go's document API reports progress 1 (done) or -1 (failed or stopped);
        # the run label is not part of every response shape.
        if run in ("DONE", "FAIL", "CANCEL", "3", "4", "2") or progress in (1, -1):
            print(json.dumps(doc, ensure_ascii=False)[:2000])
            if not (run in ("DONE", "3") or progress == 1):
                sys.exit(1)
            return
    print("timed out waiting for the run")
    sys.exit(1)


def show_state():
    state = json.loads(STATE.read_text())
    token = login()
    status, body, _ = call("GET", f"/datasets/{state['dataset_id']}/documents", token=token)
    print(json.dumps(ok("documents", status, body), ensure_ascii=False)[:3000])


if __name__ == "__main__":
    {"bootstrap": bootstrap, "ingest": lambda: ingest(sys.argv[2]), "state": show_state}[sys.argv[1]]()
