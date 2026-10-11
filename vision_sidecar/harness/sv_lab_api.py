"""Gate SV acceptance: throwaway datasets through the lab's public HTTP API (record:
docs/develop/audits/go_sparse_revendor_20261008/sv_acceptance_report.md).

Runs in a container on the lab API's network (`--network container:ragflow-go-app-api-1`, API at 127.0.0.1:9380),
as the ingest-check lab user (owner of the jina-runtime and chat-stub model instances). The password arrives on stdin
and is never printed; login as in f_h_acceptance.py (RSA, /conf/public.pem). State (dataset and document ids per
label) lives in /work/sv-state.json. Standard library plus `cryptography` from the lab's vision site-packages.

    create <label> <language> <parser_config.json>   POST /datasets (chunk_method naive, the jina-runtime embedding)
    upload <label> <path> <name>                      upload under the exact file name
    parse-wait <label>                                POST /documents/ingest, poll until terminal (2 h bound)
    wait <label>                                      poll only (a login replaces the session token: one caller at a time)
    get <label>                                       the dataset (GET) and the document list entry
    retrieve <out.json> <question> <kb_id>...         POST /retrieval (fork route); chunk ids and scores
    delete <label>                                    DELETE /datasets {"ids": [...]}
"""
import base64
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = "http://127.0.0.1:9380/api/v1"
USER = "ingest-check@ragflow-go.example"
MODEL_REF = "jinaai/jina-embeddings-v4@jina-runtime@HuggingFace"
STATE = Path("/work/sv-state.json")
TERMINAL = ("COMPLETED", "FAILED", "STOPPED")


def call(method, path, body=None, auth=None, raw=None, ctype="application/json", timeout=300):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(API + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", ctype)
    if auth:
        req.add_header("Authorization", auth)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}"), r.headers
    except urllib.error.HTTPError as e:
        payload = e.read()
        try:
            return e.code, json.loads(payload or b"{}"), e.headers
        except ValueError:
            return e.code, {"raw": payload[:300].decode(errors="replace")}, e.headers


def login():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    key = serialization.load_pem_public_key(open("/conf/public.pem", "rb").read())
    pw = sys.stdin.read().strip()
    for plain in (pw.encode(), base64.b64encode(pw.encode())):
        enc = base64.b64encode(key.encrypt(plain, padding.PKCS1v15())).decode()
        st, body, headers = call("POST", "/auth/login", {"email": USER, "password": enc})
        if st == 200 and body.get("code") == 0 and headers.get("Authorization"):
            return headers["Authorization"]
    sys.exit("login failed")


def state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save(s):
    STATE.write_text(json.dumps(s, indent=1, sort_keys=True))


def answer(st, body):
    return {"http": st, "code": body.get("code"), "message": body.get("message")}


def ok(what, st, body):
    if st != 200 or body.get("code") != 0:
        sys.exit("%s: %s" % (what, json.dumps(answer(st, body), ensure_ascii=False)))
    return body.get("data")


def document(auth, kb, doc):
    st, out, _ = call("GET", "/datasets/%s/documents?id=%s" % (kb, doc), auth=auth)
    data = ok("document", st, out) or {}
    docs = data.get("docs") if isinstance(data, dict) else data
    return next((d for d in docs or [] if d.get("id") == doc), None)


def cmd_create(auth, label, language, config_path):
    config = json.loads(Path(config_path).read_text())
    body = {"name": "sv-%s-%s" % (label, uuid.uuid4().hex[:8]), "chunk_method": "naive", "language": language,
            "embedding_model": MODEL_REF, "parser_config": config}
    data = ok("create", *call("POST", "/datasets", body, auth=auth)[:2])
    s = state()
    s[label] = {"kb": data["id"], "name": data.get("name"), "tenant_id": data.get("tenant_id"), "language": language}
    save(s)
    print("created", label, data["id"], data.get("name"), "language", data.get("language"))


def cmd_upload(auth, label, path, name):
    s = state()
    boundary = uuid.uuid4().hex
    raw = (('--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\nContent-Type: application/pdf\r\n\r\n'
            % (boundary, name)).encode() + Path(path).read_bytes() + ("\r\n--%s--\r\n" % boundary).encode())
    st, out, _ = call("POST", "/datasets/%s/documents" % s[label]["kb"], raw=raw,
                      ctype="multipart/form-data; boundary=" + boundary, auth=auth)
    doc = ok("upload", st, out)[0]
    s[label].update(doc=doc["id"], doc_name=doc.get("name"))
    save(s)
    print("uploaded", label, doc["id"], json.dumps(doc.get("name"), ensure_ascii=False))


def cmd_parse_wait(auth, label):
    s = state()
    ok("ingest", *call("POST", "/documents/ingest", {"doc_ids": [s[label]["doc"]], "run": 1}, auth=auth)[:2])
    cmd_wait(auth, label)


def cmd_wait(auth, label):
    """Poll until terminal. Every login replaces the user's session token: run nothing else as this user meanwhile."""
    s = state()
    kb, doc = s[label]["kb"], s[label]["doc"]
    start, last = time.time(), None
    while time.time() - start < 7200:
        d = document(auth, kb, doc) or {}
        now = (d.get("ingestion_status"), d.get("progress"))
        if now != last:
            print("%7.1fs" % (time.time() - start), now, flush=True)
            last = now
        if d.get("ingestion_status") in TERMINAL:
            keep = ("id", "ingestion_status", "progress", "chunk_count", "token_count", "progress_msg")
            print(json.dumps({k: d.get(k) for k in keep}, ensure_ascii=False)[-2500:])
            s[label]["result"] = {k: d.get(k) for k in keep if k != "progress_msg"}
            s[label]["seconds"] = round(time.time() - start, 1)
            save(s)
            return
        time.sleep(5)
    sys.exit("timed out")


def cmd_get(auth, label):
    s = state()
    kb = s[label]["kb"]
    st, out, _ = call("GET", "/datasets/" + kb, auth=auth)
    print(json.dumps({"dataset": answer(st, out), "language": (out.get("data") or {}).get("language"),
                      "document": document(auth, kb, s[label]["doc"]) if s[label].get("doc") else None},
                     ensure_ascii=False)[:4000])


def cmd_retrieve(auth, out, question, *kb_ids):
    """POST /retrieval (the fork route) on the given datasets; the chunks' ids, documents and scores to <out>."""
    body = {"question": question, "dataset_ids": list(kb_ids)}
    start = time.time()
    st, data, _ = call("POST", "/retrieval", body, auth=auth, timeout=600)
    d = data.get("data") or {}
    chunks = (d.get("chunks") or []) if isinstance(d, dict) else []
    brief = [{"id": c.get("id"), "dataset_id": c.get("dataset_id") or c.get("kb_id"),
              "document_id": c.get("document_id") or c.get("doc_id"), "similarity": c.get("similarity"),
              "vector_similarity": c.get("vector_similarity"), "term_similarity": c.get("term_similarity"),
              "content": (c.get("content") or "")[:160]} for c in chunks]
    result = {"request": body, "answer": answer(st, data), "total": d.get("total") if isinstance(d, dict) else None,
              "seconds": round(time.time() - start, 1), "chunks": brief}
    Path(out).write_text(json.dumps(result, indent=1, ensure_ascii=False))
    print(json.dumps({k: result[k] for k in ("answer", "total", "seconds")}), len(brief), "chunks")


def cmd_delete(auth, label):
    s = state()
    st, out, _ = call("DELETE", "/datasets", {"ids": [s[label]["kb"]]}, auth=auth)
    print("delete", label, s[label]["kb"], json.dumps(answer(st, out)), json.dumps(out.get("data"))[:300])


if __name__ == "__main__":
    command, args = sys.argv[1], sys.argv[2:]
    handler = {"create": cmd_create, "upload": cmd_upload, "parse-wait": cmd_parse_wait, "wait": cmd_wait, "get": cmd_get,
               "retrieve": cmd_retrieve, "delete": cmd_delete}[command]
    handler(login(), *args)
