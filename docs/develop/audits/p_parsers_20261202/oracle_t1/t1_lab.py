"""P-PARSERS T1 oracle, lab side: a throwaway lab user and tenant through the real Go API (after
docs/develop/audits/go_applier_20261003/d6_lab.py). Runs in a container on the internal lab network
(ragflow-api:9380). Standard library only. The password is read from /run/secrets/t1-password and never printed;
state lives in /work/t1-state.json.

    python t1_lab.py bootstrap                     register the user; HuggingFace/jina-runtime embedding instance;
                                                   OpenRouter instance vlm-o1 (model t1-vlm, chat + image2text) and
                                                   OpenAI-API-Compatible instance vlm-o2 (model t1-vlm2, image2text),
                                                   both with the chat stub URL as base_url
    python t1_lab.py dataset <label>               a fork-profile dataset (naive, the jina-runtime embedding)
    python t1_lab.py upload <label> <path> <name>  upload under the exact file name
    python t1_lab.py parse-wait <label> <doc_id>   parse, poll until terminal (30 min bound)
    python t1_lab.py delete-datasets               DELETE every dataset this user created
    python t1_lab.py teardown                      drop the user's model instances and providers
"""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = "http://ragflow-api:9380/api/v1"
EMAIL = "t1-oracle@lab.invalid"
STATE = Path("/work/t1-state.json")
STUB = "http://chat-stub:18090/v1"
EMBEDDING = ("HuggingFace", "jina-runtime", "jinaai/jina-embeddings-v4", "http://model-egress:18080", 32768)
IMAGE_MODELS = [("OpenRouter", "vlm-o1", "t1-vlm", ["chat", "image2text"]),
                ("OpenAI-API-Compatible", "vlm-o2", "t1-vlm2", ["image2text"])]


def password():
    return Path("/run/secrets/t1-password").read_text().strip()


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
    return headers.get("Authorization")


def state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save(value):
    STATE.write_text(json.dumps(value, indent=1))


def bootstrap():
    status, body, _ = call("POST", "/users", {"email": EMAIL, "password": password(), "nickname": "t1-oracle"})
    print("register", status, body.get("code"), str(body.get("message", ""))[:80])
    token = login()
    provider, instance, model, base, tokens = EMBEDDING
    for name in {provider} | {p for p, _, _, _ in IMAGE_MODELS}:
        status, body, _ = call("PUT", "/providers", {"provider_name": name}, token)
        print("provider", name, status, body.get("code"), str(body.get("message", ""))[:80])
    status, body, _ = call("POST", f"/providers/{provider}/instances", {"instance_name": instance, "api_key": "", "base_url": base,
                           "model_info": [{"model_name": model, "model_type": ["embedding"], "max_tokens": tokens}]}, token)
    print("instance", instance, status, body.get("code"), str(body.get("message", ""))[:120])
    for name, inst, mdl, types in IMAGE_MODELS:
        status, body, _ = call("POST", f"/providers/{name}/instances", {"instance_name": inst, "api_key": "", "base_url": STUB,
                               "model_info": [{"model_name": mdl, "model_type": types, "max_tokens": 8192}]}, token)
        print("instance", inst, status, body.get("code"), str(body.get("message", ""))[:120])
        status, body, _ = call("GET", f"/providers/{name}/instances/{inst}/models", token=token)
        print("models", inst, json.dumps(ok("models", status, body))[:400])
    current = state()
    current["embedding"] = f"{model}@{instance}@{provider}"
    save(current)


def dataset(label):
    token = login()
    current = state()
    status, body, _ = call("POST", "/datasets", {"name": f"t1-{label}-{uuid.uuid4().hex[:8]}", "embedding_model": current["embedding"]},
                         token)
    data = ok("dataset", status, body)
    current.setdefault("datasets", {})[label] = data["id"]
    save(current)
    print("dataset", label, data["id"], json.dumps(data.get("fork_parser_config"))[:600])


def upload(label, path, name):
    dataset_id = state()["datasets"][label]
    boundary = uuid.uuid4().hex
    form = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
            f"Content-Type: application/pdf\r\n\r\n").encode() + Path(path).read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    status, body, _ = call("POST", f"/datasets/{dataset_id}/documents", raw=form, token=login(),
                           content_type=f"multipart/form-data; boundary={boundary}")
    doc = ok("upload", status, body)[0]
    current = state()
    current.setdefault("documents", {})[label] = doc["id"]
    save(current)
    print("uploaded", label, doc["id"])


def parse_wait(label, doc_id):
    dataset_id = state()["datasets"][label]
    token = login()
    ok("parse", *call("POST", f"/datasets/{dataset_id}/documents/parse", {"document_ids": [doc_id]}, token)[:2])
    started = time.time()
    while time.time() - started < 1800:
        time.sleep(10)
        status, body, _ = call("GET", f"/datasets/{dataset_id}/documents?id={doc_id}", token=token)
        data = ok("poll", status, body)
        doc = (data.get("docs") or data.get("documents") or [{}])[0] if isinstance(data, dict) else data[0]
        if doc.get("ingestion_status") in ("COMPLETED", "FAILED", "STOPPED"):
            print(f"{time.time() - started:7.1f}s", json.dumps({k: doc.get(k) for k in ("id", "ingestion_status", "progress",
                  "chunk_count", "token_count", "progress_msg")}, ensure_ascii=False)[:3000])
            return
    print("timed out waiting for the run")
    sys.exit(1)


def chunks(label, doc_id):
    dataset_id = state()["datasets"][label]
    status, body, _ = call("GET", f"/datasets/{dataset_id}/documents/{doc_id}/chunks?page_size=100", token=login())
    data = ok("chunks", status, body)
    for chunk in (data.get("chunks") if isinstance(data, dict) else data) or []:
        print(json.dumps({k: chunk.get(k) for k in ("id", "content", "positions", "image_id", "doc_type_kwd")}, ensure_ascii=False)[:900])


def teardown():
    """Drop the user's model instances and providers (the user and its tenant need the admin API: left, see README)."""
    token = login()
    instances = {EMBEDDING[0]: [EMBEDDING[1]]}
    for name, inst, _, _ in IMAGE_MODELS:
        instances.setdefault(name, []).append(inst)
    for name, names in instances.items():
        status, body, _ = call("DELETE", f"/providers/{name}/instances", {"instances": names}, token)
        print("drop instances", name, names, status, body.get("code"), str(body.get("message", ""))[:120])
        status, body, _ = call("DELETE", f"/providers/{name}", None, token)
        print("delete provider", name, status, body.get("code"), str(body.get("message", ""))[:120])


def delete_datasets():
    ids = list(state().get("datasets", {}).values())
    status, body, _ = call("DELETE", "/datasets", {"ids": ids}, login())
    print("delete", ids, status, json.dumps(body)[:300])


if __name__ == "__main__":
    command, args = sys.argv[1], sys.argv[2:]
    {"bootstrap": bootstrap, "dataset": dataset, "upload": upload, "parse-wait": parse_wait,
     "delete-datasets": delete_datasets, "chunks": chunks, "teardown": teardown}[command](*args)
