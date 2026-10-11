"""Gate F-h acceptance driver: a fork dataset through the lab's public HTTP API (Docling + vision + TOC with the chat
stub), parses with no SQL, the ocr_override PATCH during and after a run, a vision quantization change between
documents. Record: docs/develop/audits/go_fork_settings_20261008/f_h_report.md.

Every step asserts its expected outcome, logs `STEP <name>: PASS` or `STEP <name>: FAIL <reasons>`, writes its answers
and checks to <evidence>/<step>.json and exits non-zero on FAIL.

Two halves, one file:

API steps (writes only through the public API) run in a container sharing the lab API's network namespace
(127.0.0.1:9380; qdrant-go:6333 resolves there), as the ingest-check lab user (owner of the chat-stub and
jina-runtime model instances and of gv-toc-c). The user's password arrives on stdin; the driver logs in (RSA,
/conf/public.pem) and keeps the session token in memory only. `cryptography` and `xxhash` come from the lab's vision
site-packages. Invocation (R=/home/jo/rf/ragflow_go, F=a scratch directory with run/ for /work):
    docker run --rm -i --network container:ragflow-go-app-api-1 --user 0:1000 --read-only --cap-drop ALL \\
      -v $R/.runtime/vision/python:/lab-python:ro \\
      -v $R/.runtime/vision/site-packages:/lab-python/lib/python3.13/site-packages:ro \\
      -v $R/conf/public.pem:/conf/public.pem:ro -v $R/vision_sidecar/harness/f_h_acceptance.py:/s.py:ro \\
      -v $R/docs/develop/audits/go_toc_20261007/acceptance_t_evidence/run-c:/run-c:ro \\
      -v $F/run:/work -v $R/docs/develop/audits/go_fork_settings_20261008/f_h_evidence:/evidence \\
      --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -I -u /s.py <subcommand> \\
      < /home/jo/rf/config_go/secrets/lab-user-password
  (/work and /evidence must be writable by gid 1000.)

    create            fetch O1 from gv-toc-c (download route), create the dataset with run (c)'s configuration
    upload            upload O1 twice (documents A and B)
    parse <A|B>       POST /documents/ingest for one document
    during-run        wait for A's task to be active, then the ocr_override PATCH and the quantization PUT (refused)
    wait <A|B>        poll until the run is terminal; COMPLETED with run (c)'s counts and points
    quant             PUT vision_quantization binary while A is indexed (in place)
    retrieve          one retrieval on the dataset restricted to B (no LLM options)
    reset             the ocr_override PATCH on terminal A (F-g's reset observables)
    cleanup           DELETE the dataset; count what Qdrant still holds of it (nothing expected)

Host checks (read-only SQL and MinIO listings through `docker exec`, the stub's control port, the forkllm:* flush)
run with the host's python, FH_WORK=<F>/run and FH_EVIDENCE=<the evidence directory>:
    python3 -I f_h_acceptance.py host <check> [args]
    preflight-parse <A|B> <run>   no active task lab-wide, stub idle, forkllm:* flushed, the document's config against
                                  run (c) (stop rule below), SQL snapshot, strict stub run <run> begun
    during-run                    SQL unchanged by the refused calls; A's task still active, same id
    stub-mark <tag>               the stub's open-run request count (around the retrieval)
    run-done <A|B> <run>          stub run ended: run (c)'s 11 hits, 0 misses, multiset; no request between the marks;
                                  ledger one range 0-12, digest = the digest recomputed from the stored row;
                                  vision_settings = the dataset's keys; generation and configs unchanged by the run
    pre-quant / quant             settings_generation +1, vision_settings and the propagation to B
    reset                         A's task, ledger and inventory rows gone, override stored, B untouched; MinIO
                                  listing = B's inventory + the two sources
    cleanup                       no row of the dataset left except the expected ingestion_task survivor; MinIO prefix gone
    digest <meta> <row> <from> <to> <expected>   (lab python, --network none) the fork's queue_tasks digest
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:9380/api/v1"
QDRANT = "http://qdrant-go:6333"
USER = "ingest-check@ragflow-go.example"

# Gate T run (c): gv-toc-c and its O1 document (acceptance_t_evidence/run-c/oracle_seed.json).
GV_TOC_C = "422e48731cfb4148ba85978176e21bd7"
O1_DOC = "8ee35094f66a4defb95e2373c22e28ab"
O1_NAME = "Dividing the Sky -- Rudiger Plantiko -- d4c9a21d66f6b5843b19fa943e483da3 -- Anna\u2019s Archive.pdf"
O1_SIZE = 412076
O1_XXH128 = "006dc5bf75e176919cafe55e5aa26dbf"  # gv-toc-c document row's content_hash (xxh128, contentHashHex)
O1_SHA256 = "7486eb7efedd07de3f18cb147053502d60f102310dc0dfc68b26361feea2e7c1"  # the D6 O1 (d6_evidence)
MODEL_REF = "jinaai/jina-embeddings-v4@jina-runtime@HuggingFace"
SPLADE = "naver/splade-v3-distilbert"
OCR_OVERRIDE = {"parser_config": {"ocr_override": {"scan_policy": "force"}}}
# Not ParserConfig fields (the validator forbids unknown keys); absent in run (c)'s dataset config as well.
NOT_REQUEST_KEYS = ("entity_types",)
ACTIVE = ("CREATED", "SCHEDULED", "RUNNING", "STOPPING")
TERMINAL = ("COMPLETED", "FAILED", "STOPPED")
# Run (c) / run-name-b on pages 1-13: counts, points and the TOC request multiset of the o1-toc-vision fixtures.
EXPECTED_RUN = {"chunk_count": 16, "token_count": 4624, "text": 16, "text_toc": 1, "vision": 21}
EXPECTED_STUB = {"requests": 11, "hits": 11, "misses": 0,
                 "multiset_sha256": "ccc2edc5c95ae45f4d7f5d7cde796082233bc6bfad897f300eb1e21e54b9bfe9"}
STUB_FIXTURES = ["o1-toc-vision"]
VISION_SETTING_KEYS = ("vision_quantization", "vision_retrieval_id", "vision_sparse_mode", "vision_sparse_model_id")
# Brief M3 stop rule: a chunking key that differs from run (c) stops the run before parsing, except these values,
# which the validator dumps as defaults and which resolve like an absent key (rag/utils/ocr_config.py
# resolve_ocr_config: an ocr_override that is not a dict is ignored, an auto/auto ocr is the default; an empty
# tag_kb_ids tags nothing).
CHUNKING_KEYS = {"chunk_token_num", "delimiter", "layout_recognize", "pages", "task_page_size", "image_context_size",
                 "table_context_size", "image_table_context_window", "toc_extraction", "html4excel", "parent_child",
                 "enable_children", "children_delimiter", "auto_keywords", "auto_questions", "overlapped_percent", "ocr",
                 "ocr_override", "mineru_parse_method", "mineru_formula_enable", "mineru_table_enable", "mineru_lang",
                 "artifact_enrichment_enabled", "enable_metadata", "metadata", "built_in_metadata", "topn_tags",
                 "tag_kb_ids"}
DEFAULT_EQUIVALENT = {"ocr": {"mode": "auto", "languages": [], "scan_policy": "auto"}, "ocr_override": None,
                      "tag_kb_ids": []}


def log(*parts):
    print(*parts, flush=True)


class Step:
    """Collects a step's checks; `finish` writes the evidence, logs PASS/FAIL and exits non-zero on FAIL."""

    def __init__(self, name, evidence_dir):
        self.name, self.dir, self.checks, self.record = name, Path(evidence_dir), [], {}

    def check(self, label, ok, detail=None):
        self.checks.append({"check": label, "ok": bool(ok), "detail": detail})
        if not ok:
            log("  check failed:", label, json.dumps(detail, ensure_ascii=False, default=str)[:400])
        return ok

    def finish(self):
        failed = [c["check"] for c in self.checks if not c["ok"]]
        verdict = "FAIL" if failed else "PASS"
        self.record.update(step=self.name, checks=self.checks, verdict=verdict)
        (self.dir / (self.name + ".json")).write_text(json.dumps(self.record, indent=1, sort_keys=True,
                                                                 ensure_ascii=False, default=str))
        log("STEP %s: %s%s" % (self.name, verdict, (" " + "; ".join(failed)) if failed else ""))
        if failed:
            sys.exit(1)


def load_json(path):
    return json.loads(Path(path).read_text()) if Path(path).exists() else {}


# ---------------------------------------------------------------------------------------------------------- API half

WORK = Path("/work")
EVIDENCE = Path("/evidence")


def call(method, path, body=None, auth=None, raw=None, ctype="application/json", timeout=180, binary=False):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(API + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", ctype)
    if auth:
        req.add_header("Authorization", auth)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read()
            if binary:
                return r.status, payload, r.headers
            return r.status, json.loads(payload or b"{}"), r.headers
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
    # The server stores the hash of what DecryptPassword yields. d6_lab.py registered this user with the plain
    # password (no RSA), so the plain text is encrypted first; the web client's form, RSA(base64(password)), second.
    pw = sys.stdin.read().strip()
    for form, plain in (("rsa(plain)", pw.encode()), ("rsa(base64)", base64.b64encode(pw.encode()))):
        enc = base64.b64encode(key.encrypt(plain, padding.PKCS1v15())).decode()
        st, body, headers = call("POST", "/auth/login", {"email": USER, "password": enc})
        auth = headers.get("Authorization") if headers else None
        if st == 200 and body.get("code") == 0 and auth:
            log("login", USER, "succeeded with the", form, "form")
            return auth
        log("login", USER, "with the", form, "form: http", st, "code", body.get("code"))
    sys.exit("login failed")


def state():
    return load_json(WORK / "state.json")


def save_state(s):
    (WORK / "state.json").write_text(json.dumps(s, indent=1, sort_keys=True))


def answer(st, body):
    return {"http": st, "code": body.get("code"), "message": body.get("message")}


def qdrant(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(QDRANT + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def count(collection, must):
    st, out = qdrant("POST", "/collections/%s/points/count" % collection, {"exact": True, "filter": {"must": must}})
    if st == 404:
        return 0  # no collection: nothing of the filter is stored
    return out["result"]["count"] if st == 200 else {"http": st, "status": out.get("status")}


def match(field, value):
    return {"key": field, "match": {"value": value}}


def collections(s):
    text = "ragflow_" + s["tenant_id"]
    return text, "%s_%s_vision" % (text, s["kb"])


def doc_points(s, doc):
    text, vision = collections(s)
    return {"text": count(text, [match("doc_id", doc)]),
            "text_toc": count(text, [match("doc_id", doc), match("toc_kwd", "toc")]),
            "vision": count(vision, [match("doc_id", doc)])}


def vision_collection(s):
    st, info = qdrant("GET", "/collections/" + collections(s)[1])
    result = info.get("result") or {}
    vectors = ((result.get("config") or {}).get("params") or {}).get("vectors") or {}
    quant = {k: (v or {}).get("quantization_config") for k, v in vectors.items()} if isinstance(vectors, dict) else None
    return {"http": st, "points_count": result.get("points_count"), "vector_quantization": quant,
            "collection_quantization": (result.get("config") or {}).get("quantization_config")}


def get_dataset(auth, kb):
    st, out, _ = call("GET", "/datasets/" + kb, auth=auth)
    return {"answer": answer(st, out), "data": out.get("data")}


def fork_config(dataset):
    return (dataset.get("data") or {}).get("fork_parser_config") or {}


def get_document(auth, kb, doc):
    st, out, _ = call("GET", "/datasets/%s/documents?id=%s" % (kb, doc), auth=auth)
    data = out.get("data") or {}
    docs = data.get("docs") if isinstance(data, dict) else data
    found = [d for d in (docs or []) if d.get("id") == doc]
    return found[0] if found else None


def tasks(auth, kb, doc):
    """The document's ingestion tasks, newest first (create_time, then update_time)."""
    st, out, _ = call("GET", "/datasets/ingestion/tasks", {"dataset_id": kb}, auth=auth)
    if st != 200 or out.get("code") != 0:  # an error must not read as "no task"
        sys.exit("task list failed: %s" % json.dumps(answer(st, out), ensure_ascii=False))
    rows = out.get("data") or []
    if isinstance(rows, dict):
        rows = rows.get("tasks") or rows.get("items") or []
    mine = [{"id": t.get("id"), "status": t.get("status"), "create_time": t.get("create_time"),
             "update_time": t.get("update_time")} for t in rows if t.get("document_id") == doc]
    mine.sort(key=lambda t: (t.get("create_time") or 0, t.get("update_time") or 0), reverse=True)
    return mine


def latest_status(task_rows):
    return task_rows[0]["status"] if task_rows else None


def doc_brief(d):
    """The list response's run state is `ingestion_status` (upstream's name for the fork's `run`)."""
    if not d:
        return None
    keep = ("id", "name", "run", "ingestion_status", "latest_ingestion_event", "progress", "progress_msg",
            "chunk_count", "token_count", "parser_config", "status", "size")
    return {k: d.get(k) for k in keep if k in d}


def vision_run_keys(pc):
    return {k: pc.get(k, "<absent>") for k in ("enable_vision_rag", "vision_quantization", "vision_sparse_mode",
                                              "vision_adaptive_scope", "vision_sparse_model_id", "vision_retrieval_id")}


def cmd_create(auth):
    import xxhash

    step = Step("01-create", EVIDENCE)
    st, pdf, _ = call("GET", "/datasets/%s/documents/%s" % (GV_TOC_C, O1_DOC), auth=auth, binary=True, timeout=300)
    pdf = pdf if isinstance(pdf, (bytes, bytearray)) else b""
    fetch = {"http": st, "bytes": len(pdf), "sha256": hashlib.sha256(pdf).hexdigest(), "xxh128": xxhash.xxh128(pdf).hexdigest()}
    step.record["fetch"] = fetch
    step.check("source is gv-toc-c's O1 (size, sha256, xxh128 = content_hash)",
               st == 200 and fetch["bytes"] == O1_SIZE and fetch["sha256"] == O1_SHA256 and fetch["xxh128"] == O1_XXH128, fetch)
    if step.checks[-1]["ok"]:
        (WORK / "o1.pdf").write_bytes(pdf)
        seed = json.loads(Path("/run-c/oracle_seed.json").read_text())
        config = {k: v for k, v in seed["doc_parser_config"].items() if k not in NOT_REQUEST_KEYS}
        config["vision_adaptive_scope"] = False  # absent in run (c); explicit so every vision run key is set (F-f)
        body = {"name": "f-h-acceptance-%d" % int(time.time()), "chunk_method": "naive", "language": "English",
                "embedding_model": MODEL_REF, "parser_config": config}
        st, out, _ = call("POST", "/datasets", body, auth=auth)
        data = out.get("data") or {}
        step.record.update(request=body, answer=answer(st, out), data=data)
        if step.check("create answers code 0 with an id", st == 200 and out.get("code") == 0 and data.get("id"), answer(st, out)):
            save_state({"kb": data["id"], "kb_name": data.get("name"), "tenant_id": data.get("tenant_id")})
            got = get_dataset(auth, data["id"])
            step.record["get"] = got
            keys = vision_run_keys(fork_config(got))
            want = {"enable_vision_rag": True, "vision_quantization": "int8", "vision_sparse_mode": "sentence_transformers",
                    "vision_adaptive_scope": False, "vision_sparse_model_id": SPLADE, "vision_retrieval_id": MODEL_REF}
            step.check("GET carries every vision run key as created", keys == want, keys)
            log("dataset", data["id"], "tenant", data.get("tenant_id"))
    step.finish()


def multipart(name, content):
    boundary = "----fh%d" % int(time.time() * 1000)
    head = ("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\nContent-Type: application/pdf\r\n\r\n"
            % (boundary, name)).encode("utf-8")
    return head + content + ("\r\n--%s--\r\n" % boundary).encode(), "multipart/form-data; boundary=" + boundary


def cmd_upload(auth):
    step = Step("02-upload", EVIDENCE)
    s = state()
    pdf = (WORK / "o1.pdf").read_bytes()
    for label in ("A", "B"):
        raw, ctype = multipart(O1_NAME, pdf)
        st, out, _ = call("POST", "/datasets/%s/documents" % s["kb"], raw=raw, ctype=ctype, auth=auth, timeout=300)
        docs = out.get("data") or []
        doc = docs[0] if isinstance(docs, list) and docs else {}
        step.record[label] = {"answer": answer(st, out), "data": docs}
        if step.check("upload %s answers code 0 with an id" % label, st == 200 and out.get("code") == 0 and doc.get("id"),
                      answer(st, out)):
            s[label], s[label + "_name"] = doc["id"], doc.get("name")
            log("upload", label, doc["id"], doc.get("name"))
    save_state(s)
    step.check("A keeps run (c)'s exact name", s.get("A_name") == O1_NAME, s.get("A_name"))
    for label in ("A", "B"):
        if s.get(label):
            step.record[label]["get"] = doc_brief(get_document(auth, s["kb"], s[label]))
    step.finish()


def cmd_parse(auth, label):
    step = Step("parse-" + label, EVIDENCE)
    s = state()
    body = {"doc_ids": [s[label]], "run": 1}
    st, out, _ = call("POST", "/documents/ingest", body, auth=auth)
    step.record.update(request=body, answer=answer(st, out), data=out.get("data"), t=time.time())
    step.check("ingest answers code 0", st == 200 and out.get("code") == 0, answer(st, out))
    step.finish()


def snapshot(auth, s, doc):
    d = get_document(auth, s["kb"], doc)
    return {"tasks": tasks(auth, s["kb"], doc), "doc": doc_brief(d), "dataset": get_dataset(auth, s["kb"]),
            "points": doc_points(s, doc)}


def cmd_during_run(auth):
    step = Step("03-during-run", EVIDENCE)
    s = state()
    kb, doc = s["kb"], s["A"]
    deadline, seen = time.time() + 600, []
    while True:
        status = latest_status(tasks(auth, kb, doc))
        if not seen or seen[-1][1] != status:
            seen.append((round(time.time(), 1), status))
            log("task status", status)
        if status in ACTIVE or status in TERMINAL or time.time() > deadline:
            break
        time.sleep(0.5)
    step.record["seen"] = seen
    if not step.check("A's task seen active", seen[-1][1] in ACTIVE, seen):
        step.finish()
    before = snapshot(auth, s, doc)
    phase = latest_status(before["tasks"])
    st, out, _ = call("PATCH", "/datasets/%s/documents/%s" % (kb, doc), OCR_OVERRIDE, auth=auth)
    patch = {"phase": phase, "request": OCR_OVERRIDE, "answer": answer(st, out), "data": out.get("data"),
             "tasks_after": tasks(auth, kb, doc)}
    message = str(out.get("message") or "")
    # fork_document_update.go CheckReset: the run lease first (RUNNING/STOPPING hold it: lease busy); before the
    # ingestor takes it (CREATED/SCHEDULED) the prior-parse refusal (errForkPriorParse) answers.
    busy = "is busy (a parse run or a purge holds it)" in message
    prior = "prior parse is still active" in message
    phase_ok = busy if phase in ("RUNNING", "STOPPING") else (busy or prior)
    step.check("PATCH ocr_override refused with code 102 and the %s-phase message" % phase,
               st == 200 and out.get("code") == 102 and phase_ok, patch["answer"])
    log("PATCH ocr_override during the run (phase %s):" % phase, json.dumps(patch["answer"], ensure_ascii=False))
    put_body = {"parser_config": {"vision_quantization": "binary"}}
    st, out, _ = call("PUT", "/datasets/" + kb, put_body, auth=auth)
    put = {"request": put_body, "answer": answer(st, out), "data": out.get("data"), "tasks_after": tasks(auth, kb, doc)}
    step.check("PUT vision_quantization refused with code 102 fork_vision_settings_running",
               st == 200 and out.get("code") == 102 and "fork_vision_settings_running" in str(out.get("message")), put["answer"])
    log("PUT vision_quantization during the run:", json.dumps(put["answer"], ensure_ascii=False))
    after = snapshot(auth, s, doc)
    step.record.update(before=before, patch=patch, put=put, after=after)
    # L2: task id and active status, the document (config, counters) and points, the dataset config.
    tb, ta = before["tasks"][0], after["tasks"][0] if after["tasks"] else {}
    step.check("same task id, still active", tb["id"] == ta.get("id") and ta.get("status") in ACTIVE, [tb, ta])
    keys = ("parser_config", "progress", "chunk_count", "token_count")
    step.check("document config and counters unchanged",
               before["doc"] is not None and after["doc"] is not None
               and {k: before["doc"].get(k) for k in keys} == {k: after["doc"].get(k) for k in keys})
    step.check("points unchanged", before["points"] == after["points"], [before["points"], after["points"]])
    step.check("dataset fork config unchanged (int8)",
               fork_config(before["dataset"]) == fork_config(after["dataset"])
               and fork_config(after["dataset"]).get("vision_quantization") == "int8")
    s["A_task"] = tb["id"]
    save_state(s)
    step.finish()


def cmd_wait(auth, label):
    step = Step("wait-" + label, EVIDENCE)
    s = state()
    kb, doc = s["kb"], s[label]
    deadline, last, start = time.time() + 3600, None, time.time()
    while True:
        d = get_document(auth, kb, doc) or {}
        status = latest_status(tasks(auth, kb, doc))
        now = (status, d.get("progress"), str(d.get("progress_msg") or "")[-160:])
        if now != last:
            log("%6.1fs" % (time.time() - start), now[0], now[1], now[2].replace("\n", " | "))
            last = now
        if status in TERMINAL or time.time() > deadline:
            break
        time.sleep(5)
    brief, points = doc_brief(d), doc_points(s, doc)
    step.record.update(doc=brief, tasks=tasks(auth, kb, doc), points=points, elapsed=time.time() - start)
    step.check("run COMPLETED", status == "COMPLETED", status)
    got = {"chunk_count": brief.get("chunk_count"), "token_count": brief.get("token_count"), **points}
    step.check("run (c)'s counts and points", got == EXPECTED_RUN, {"got": got, "want": EXPECTED_RUN})
    step.finish()


def cmd_quant(auth):
    step = Step("05-quant", EVIDENCE)
    s = state()
    before = {"dataset": get_dataset(auth, s["kb"]), "collection": vision_collection(s), "A": doc_points(s, s["A"])}
    body = {"parser_config": {"vision_quantization": "binary"}}
    st, out, _ = call("PUT", "/datasets/" + s["kb"], body, auth=auth)
    after = {"dataset": get_dataset(auth, s["kb"]), "collection": vision_collection(s), "A": doc_points(s, s["A"])}
    step.record.update(request=body, answer=answer(st, out), data=out.get("data"), before=before, after=after,
                       B_doc=doc_brief(get_document(auth, s["kb"], s["B"])))
    step.check("PUT answers code 0", st == 200 and out.get("code") == 0, answer(st, out))
    kb_before, kb_after = vision_run_keys(fork_config(before["dataset"])), vision_run_keys(fork_config(after["dataset"]))
    step.check("dataset quantization int8 -> binary, other run keys unchanged",
               kb_before["vision_quantization"] == "int8" and kb_after == {**kb_before, "vision_quantization": "binary"},
               [kb_before, kb_after])
    cb, ca = before["collection"], after["collection"]
    step.check("collection kept (same point count, > 0)",
               cb["http"] == ca["http"] == 200 and cb["points_count"] == ca["points_count"] and (ca["points_count"] or 0) > 0,
               [cb["points_count"], ca["points_count"]])
    vq_b, vq_a = cb["vector_quantization"] or {}, ca["vector_quantization"] or {}
    step.check("same named vectors before and after", set(vq_b) == set(vq_a) and vq_b, [sorted(vq_b), sorted(vq_a)])
    step.check("every vector int8 before, binary after",
               vq_b and all((q or {}).get("scalar", {}).get("type") == "int8" for q in vq_b.values())
               and vq_a and all("binary" in (q or {}) for q in vq_a.values()), [vq_b, vq_a])
    step.check("A's point counts unchanged", before["A"] == after["A"], [before["A"], after["A"]])
    step.finish()


def cmd_retrieve(auth):
    step = Step("06-retrieve", EVIDENCE)
    s = state()
    body = {"question": "Dividing the sky houses", "dataset_ids": [s["kb"]], "document_ids": [s["B"]]}
    start = time.time()
    st, out, _ = call("POST", "/retrieval", body, auth=auth, timeout=600)
    data = out.get("data") or {}
    chunks = (data.get("chunks") or []) if isinstance(data, dict) else []
    brief = [{"document_id": c.get("document_id") or c.get("doc_id"), "id": c.get("id"), "similarity": c.get("similarity"),
              "vision_hit": c.get("vision_hit"), "modality": c.get("modality"), "source_branch": c.get("source_branch"),
              "vision_scope": c.get("vision_scope"), "content": (c.get("content") or "")[:120]} for c in chunks]
    step.record.update(request=body, answer=answer(st, out), total=data.get("total") if isinstance(data, dict) else None,
                       chunks=brief, chunk_keys=sorted(chunks[0].keys()) if chunks else [], seconds=time.time() - start)
    step.check("retrieval answers code 0 with chunks", st == 200 and out.get("code") == 0 and chunks, answer(st, out))
    step.check("every chunk is B's", all(b["document_id"] == s["B"] for b in brief), sorted({b["document_id"] for b in brief}))
    vision = sum(1 for b in brief if b["modality"] == "vision" or b["vision_hit"])
    step.check("vision branch contributes", vision > 0, vision)
    log("retrieval", len(chunks), "chunks,", vision, "from the vision branch, %.1fs" % (time.time() - start))
    step.finish()


def cmd_reset(auth):
    step = Step("07-reset", EVIDENCE)
    s = state()
    kb, doc = s["kb"], s["A"]
    before = {"doc": doc_brief(get_document(auth, kb, doc)), "tasks": tasks(auth, kb, doc), "points_A": doc_points(s, doc),
              "points_B": doc_points(s, s["B"]), "dataset": get_dataset(auth, kb)}
    st, out, _ = call("PATCH", "/datasets/%s/documents/%s" % (kb, doc), OCR_OVERRIDE, auth=auth)
    after = {"doc": doc_brief(get_document(auth, kb, doc)), "tasks": tasks(auth, kb, doc), "points_A": doc_points(s, doc),
             "points_B": doc_points(s, s["B"]), "dataset": get_dataset(auth, kb)}
    step.record.update(request=OCR_OVERRIDE, answer=answer(st, out), data=out.get("data"), before=before, after=after)
    step.check("PATCH answers code 0", st == 200 and out.get("code") == 0, answer(st, out))
    a = after["doc"] or {}
    step.check("A: progress 0, progress_msg empty, counters 0",
               a.get("progress") == 0 and (a.get("progress_msg") or "") == "" and a.get("chunk_count") == 0
               and a.get("token_count") == 0, a)
    step.check("A: ingestion_status UNSTART", a.get("ingestion_status") == "UNSTART", a.get("ingestion_status"))
    step.check("A: no ingestion task", after["tasks"] == [], after["tasks"])
    step.check("A: no point left", after["points_A"] == {"text": 0, "text_toc": 0, "vision": 0}, after["points_A"])
    step.check("B: points untouched", before["points_B"] == after["points_B"] and after["points_B"]["text"] > 0,
               [before["points_B"], after["points_B"]])
    db, da, ab = (before["dataset"]["data"] or {}), (after["dataset"]["data"] or {}), (before["doc"] or {})
    step.check("dataset totals lowered by exactly A's",
               da.get("chunk_count") == db.get("chunk_count", 0) - ab.get("chunk_count", 0)
               and da.get("token_num") == db.get("token_num", 0) - ab.get("token_count", 0),
               {"before": [db.get("chunk_count"), db.get("token_num")], "A": [ab.get("chunk_count"), ab.get("token_count")],
                "after": [da.get("chunk_count"), da.get("token_num")]})
    step.finish()


def cmd_cleanup(auth):
    step = Step("08-cleanup", EVIDENCE)
    s = state()
    body = {"ids": [s["kb"]]}
    st, out, _ = call("DELETE", "/datasets", body, auth=auth)
    text, vision = collections(s)
    vst, _ = qdrant("GET", "/collections/" + vision)
    left = {"text_points_of_dataset": count(text, [match("kb_id", s["kb"])]),
            "text_points_A": count(text, [match("doc_id", s["A"])]), "text_points_B": count(text, [match("doc_id", s["B"])]),
            "vision_collection_http": vst, "dataset_get": get_dataset(auth, s["kb"])["answer"]}
    step.record.update(request=body, answer=answer(st, out), data=out.get("data"), leftovers=left)
    step.check("DELETE answers code 0, one dataset deleted",
               st == 200 and out.get("code") == 0 and (out.get("data") or {}).get("success_count") == 1, out.get("data"))
    step.check("no text point of the dataset, A or B",
               left["text_points_of_dataset"] == left["text_points_A"] == left["text_points_B"] == 0, left)
    step.check("vision collection dropped (404)", vst == 404, vst)
    step.check("dataset no longer readable (code 102)", left["dataset_get"].get("code") == 102, left["dataset_get"])
    step.finish()


# --------------------------------------------------------------------------------------------------------- host half

REPO = Path(__file__).resolve().parents[2] if not str(Path(__file__)).startswith("/s.py") else None
MYSQL = "ragflow-go-stack-mysql-go-1"
STUB = "ragflow-go-chat-stub-chat-stub-1"
KVROCKS = "ragflow-go-stack-kvrocks-go-1"
MINIO = "ragflow-go-stack-minio-go-1"
MINIO_ROOT = "/data/ragflow-go"


def host_load(work):
    """The container's state.json (ids; written by uid 0) merged with the host's own host-state.json."""
    return {**load_json(work / "state.json"), **load_json(work / "host-state.json")}


def host_save(work, s):
    (work / "host-state.json").write_text(json.dumps(s, indent=1, sort_keys=True))


def sh(args, stdin=None, timeout=120):
    r = subprocess.run(args, input=stdin, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise SystemExit("command failed (%s): %s" % (args[:3], r.stderr.strip()[-300:]))
    return r.stdout


def sql(statement):
    """Read-only SELECT on the lab MySQL; rows as lists of strings (raw, no header)."""
    out = sh(["docker", "exec", "-i", MYSQL, "sh", "-c",
              'exec mysql -uroot -p"$(cat "$MYSQL_ROOT_PASSWORD_FILE")" -B -r -N ragflow_go 2>/dev/null'], stdin=statement)
    return [line.split("\t") for line in out.splitlines() if line]


def sql_one(statement):
    rows = sql(statement)
    return rows[0][0] if rows else None


def stub(*args):
    return json.loads(sh(["docker", "exec", STUB, "/lab-python/bin/python", "-B", "/stub/chat_stub.py", "ctl", *args]))


def flush_llm_cache():
    """lab_llm_cache.py flush, inside the Kvrocks container (the lab python runs only as uid 0 and cannot read the
    0600 secret with --cap-drop ALL); the password stays in the container (REDISCLI_AUTH)."""
    script = ('export REDISCLI_AUTH="$(cat /run/secrets/kvrocks-password)"; '
              'keys() { redis-cli --scan --pattern "forkllm:*" --count 500; }; '
              'b=$(keys | wc -l); keys | while read -r k; do redis-cli del "$k" >/dev/null; done; a=$(keys | wc -l); '
              'echo "{\\"before\\": $b, \\"after\\": $a}"')
    return json.loads(sh(["docker", "exec", KVROCKS, "sh", "-c", script]))


def minio_listing(kb):
    r = subprocess.run(["docker", "exec", MINIO, "ls", "-1", "%s/%s" % (MINIO_ROOT, kb)], capture_output=True, text=True, timeout=60)
    return {"exit": r.returncode, "names": sorted(r.stdout.splitlines()), "stderr": r.stderr.strip()}


def doc_config(doc):
    row = sql_one("SELECT parser_config FROM fork_document_config WHERE doc_id='%s';" % doc)
    return json.loads(row) if row else None


def sql_snapshot(s):
    kb = s["kb"]
    configs = {r[0]: {"update_time": r[1], "md5": r[2]} for r in
               sql("SELECT doc_id, update_time, MD5(parser_config) FROM fork_document_config WHERE kb_id='%s';" % kb)}
    prof = sql("SELECT update_time, settings_generation, MD5(parser_config), IFNULL(vision_settings,'null'), parser_config "
               "FROM fork_dataset_profile WHERE kb_id='%s';" % kb)[0]
    counters = sql("SELECT chunk_num, token_num, doc_num FROM knowledgebase WHERE id='%s';" % kb)[0]
    docs = {r[0]: {"progress": r[1], "chunk_num": r[2], "token_num": r[3]} for r in
            sql("SELECT id, progress, chunk_num, token_num FROM document WHERE kb_id='%s';" % kb)}
    task_rows = [{"id": r[0], "document_id": r[1], "status": r[2]} for r in
                 sql("SELECT id, document_id, status FROM ingestion_task WHERE dataset_id='%s';" % kb)]
    ledger = [{"doc_id": r[0], "from_page": int(r[1]), "to_page": int(r[2]), "progress": float(r[3]), "digest": r[4]}
              for r in sql("SELECT doc_id, from_page, to_page, progress, digest FROM task WHERE doc_id IN "
                           "(SELECT id FROM document WHERE kb_id='%s') ORDER BY doc_id, from_page;" % kb)]
    inventory = {r[0]: int(r[1]) for r in
                 sql("SELECT doc_id, COUNT(*) FROM fork_object_inventory WHERE kb_id='%s' GROUP BY doc_id;" % kb)}
    return {"configs": configs, "profile": {"update_time": prof[0], "generation": int(prof[1]), "md5": prof[2],
                                            "vision_settings": json.loads(prof[3]), "parser_config": json.loads(prof[4])},
            "kb": {"chunk_num": int(counters[0]), "token_num": int(counters[1]), "doc_num": int(counters[2])},
            "docs": docs, "ingestion_tasks": task_rows, "ledger": ledger, "inventory": inventory}


def config_vs_run_c(config, seed):
    diff = {}
    for k in sorted(set(seed) | set(config)):
        a, b = seed.get(k, "<absent>"), config.get(k, "<absent>")
        if json.dumps(a, sort_keys=True) != json.dumps(b, sort_keys=True):
            diff[k] = {"run_c": a, "lab": b}
    chunking = {k: v for k, v in diff.items() if k in CHUNKING_KEYS}
    unexplained = {k: v for k, v in chunking.items()
                   if not (k in DEFAULT_EQUIVALENT and v["lab"] == DEFAULT_EQUIVALENT[k] and v["run_c"] == "<absent>")}
    return diff, sorted(chunking), unexplained


def host_preflight_parse(work, ev, label, run):
    step = Step("preflight-" + label, ev)
    s = host_load(work)
    active = sql_one("SELECT COUNT(*) FROM ingestion_task WHERE status IN ('CREATED','SCHEDULED','RUNNING','STOPPING');")
    step.check("no active ingestion task lab-wide", active == "0", active)
    st = stub("state")
    step.check("stub idle", st.get("active") is None, st)
    seed = json.loads((REPO / "docs/develop/audits/go_toc_20261007/acceptance_t_evidence/run-c/oracle_seed.json").read_text())
    diff, chunking, unexplained = config_vs_run_c(doc_config(s[label]), seed["doc_parser_config"])
    step.record.update(config_diff=diff, chunking_keys_differing=chunking, unexplained_chunking_diff=unexplained)
    step.check("M3: no chunking key differs from run (c) beyond the default-equivalent ocr/ocr_override/tag_kb_ids",
               not unexplained, unexplained)
    if "file_ids" not in s:
        s["file_ids"] = sorted(r[0] for r in sql("SELECT file_id FROM file2document WHERE document_id IN ('%s','%s');"
                                                 % (s["A"], s["B"])))
        step.check("two file rows behind A and B", len(s["file_ids"]) == 2, s["file_ids"])
    step.record["sql_before"] = snap = sql_snapshot(s)
    s["sql_pre_" + label] = snap
    if not [c for c in step.checks if not c["ok"]]:
        step.record["flush"] = flush = flush_llm_cache()
        step.check("forkllm:* flushed", flush["after"] == 0, flush)
        step.record["stub_begin"] = begun = stub("begin", run, json.dumps({"mode": "strict", "fixtures": STUB_FIXTURES}))
        step.check("strict stub run begun with the o1-toc-vision fixtures", begun.get("run") == run and begun.get("mode") == "strict"
                   and begun.get("fixtures") == 11, begun)
        s["stub_run_" + label] = run
        s["stub_begun_" + label] = time.time()
    host_save(work, s)
    step.finish()


def host_during_run(work, ev):
    step = Step("03-during-run-sql", ev)
    s = host_load(work)
    pre, now = s["sql_pre_A"], sql_snapshot(s)
    step.record.update(before=pre, after=now)
    step.check("document configs unchanged (MD5, update_time)", pre["configs"] == now["configs"], [pre["configs"], now["configs"]])
    step.check("profile config and generation unchanged",
               (pre["profile"]["md5"], pre["profile"]["generation"]) == (now["profile"]["md5"], now["profile"]["generation"]))
    step.check("counters unchanged", (pre["kb"], pre["docs"]) == (now["kb"], now["docs"]))
    rows = [t for t in now["ingestion_tasks"] if t["document_id"] == s["A"]]
    step.check("A's task: same id, still active", len(rows) == 1 and rows[0]["id"] == s.get("A_task") and rows[0]["status"] in ACTIVE, rows)
    step.finish()


def host_stub_mark(work, ev, tag):
    s = host_load(work)
    st = stub("state")
    s.setdefault("stub_marks", {})[tag] = st
    host_save(work, s)
    (Path(ev) / ("stub-mark-%s.json" % tag)).write_text(json.dumps(st))
    log("stub mark", tag, json.dumps(st))


def recompute_digest(work, doc):
    meta = sql_one("SELECT JSON_OBJECT('id', d.id, 'kb_id', d.kb_id, 'size', d.size, 'content_hash', d.content_hash, "
                   "'language', k.language, 'embd_id', k.embd_id, 'tenant_id', t.id, 'img2txt_id', t.img2txt_id, "
                   "'asr_id', t.asr_id, 'llm_id', t.llm_id) FROM document d JOIN knowledgebase k ON k.id=d.kb_id "
                   "JOIN tenant t ON t.id=k.tenant_id WHERE d.id='%s';" % doc)
    row = sql_one("SELECT parser_config FROM fork_document_config WHERE doc_id='%s';" % doc)
    ledger = sql("SELECT from_page, to_page, digest FROM task WHERE doc_id='%s';" % doc)
    (work / ("digest-%s-meta.json" % doc)).write_text(meta)
    (work / ("digest-%s-row.json" % doc)).write_text(row)
    r = REPO
    out = sh(["timeout", "120", "docker", "run", "--rm", "--network", "none", "--user", "0:1000", "--read-only", "--cap-drop", "ALL",
              "-v", "%s/.runtime/vision/python:/lab-python:ro" % r,
              "-v", "%s/.runtime/vision/site-packages:/lab-python/lib/python3.13/site-packages:ro" % r,
              "-v", "%s/vision_sidecar/harness/f_h_acceptance.py:/s.py:ro" % r, "-v", "%s:/in:ro" % work,
              "--entrypoint", "/lab-python/bin/python", "ragflow-go-lab-app:local", "-I", "/s.py", "digest",
              "/in/digest-%s-meta.json" % doc, "/in/digest-%s-row.json" % doc, ledger[0][0], ledger[0][1], ledger[0][2]])
    return json.loads(out)


def host_run_done(work, ev, label, run):
    step = Step("run-done-" + label, ev)
    s = host_load(work)
    marks = s.get("stub_marks", {})
    transcripts = REPO / ".runtime/chat-stub/transcripts"
    if stub("state").get("active") == run:
        summary = stub("end", run)
    else:  # ended by an earlier, interrupted run-done: the stub wrote the summary when it ended
        path = transcripts / (run + ".summary.json")
        summary = json.loads(path.read_text())
        step.record["note"] = "stub run already ended; summary read from its summary file"
        begun = s.get("stub_begun_" + label)
        step.check("the summary file is this run's (name, written after the run began)",
                   summary.get("run") == run and begun is not None and path.stat().st_mtime >= begun,
                   {"run": summary.get("run"), "mtime": path.stat().st_mtime, "begun": begun})
    step.record["stub_summary"] = summary
    got = {k: summary.get(k) for k in EXPECTED_STUB}
    step.check("stub: run (c)'s 11 hits, 0 misses, multiset", got == EXPECTED_STUB, got)
    if label == "B":
        b, a = marks.get("before-retrieve"), marks.get("after-retrieve")
        step.check("stub marks around the retrieval recorded", b is not None and a is not None, sorted(marks))
        b, a = b or {}, a or {}
        step.check("retrieval made no chat call (requests and unscoped unchanged)",
                   (b.get("requests"), b.get("unscoped")) == (a.get("requests"), a.get("unscoped")) and b.get("active") == run, [b, a])
    (Path(ev) / ("stub-%s.jsonl" % run)).write_text((transcripts / (run + ".jsonl")).read_text())
    (Path(ev) / ("stub-%s.summary.json" % run)).write_text(json.dumps(summary, indent=1, sort_keys=True))
    pre, now = s["sql_pre_" + label], sql_snapshot(s)
    step.record.update(sql_before=pre, sql_after=now)
    doc = s[label]
    ledger = [r for r in now["ledger"] if r["doc_id"] == doc]
    step.check("ledger: one range 0-12, progress 1",
               [(r["from_page"], r["to_page"], r["progress"]) for r in ledger] == [(0, 12, 1.0)], ledger)
    digest = recompute_digest(work, doc)
    step.record["digest"] = digest
    step.check("ledger digest = the digest recomputed from the stored row", digest.get("equal") is True, digest)
    step.check("vision_settings = the dataset's four vision keys",
               now["profile"]["vision_settings"] == {k: now["profile"]["parser_config"].get(k) for k in VISION_SETTING_KEYS},
               now["profile"]["vision_settings"])
    step.check("settings_generation unchanged by the run", now["profile"]["generation"] == pre["profile"]["generation"],
               [pre["profile"]["generation"], now["profile"]["generation"]])
    step.check("profile parser_config unchanged", now["profile"]["md5"] == pre["profile"]["md5"])
    step.check("document configs unchanged by the run", now["configs"] == pre["configs"])
    step.check("object inventory of the document present", now["inventory"].get(doc, 0) > 0, now["inventory"])
    s["sql_done_" + label] = now
    host_save(work, s)
    step.finish()


def host_pre_quant(work, ev):
    s = host_load(work)
    s["sql_pre_quant"] = snap = sql_snapshot(s)
    host_save(work, s)
    (Path(ev) / "pre-quant-sql.json").write_text(json.dumps(snap, indent=1, sort_keys=True))
    log("pre-quant generation", snap["profile"]["generation"], "vision_settings", json.dumps(snap["profile"]["vision_settings"]))


def host_quant(work, ev):
    step = Step("05-quant-sql", ev)
    s = host_load(work)
    pre, now = s["sql_pre_quant"], sql_snapshot(s)
    step.record.update(before=pre, after=now)
    step.check("settings_generation +1", now["profile"]["generation"] == pre["profile"]["generation"] + 1,
               [pre["profile"]["generation"], now["profile"]["generation"]])
    step.check("vision_settings reconciled to binary, other keys unchanged",
               now["profile"]["vision_settings"] == {**pre["profile"]["vision_settings"], "vision_quantization": "binary"},
               now["profile"]["vision_settings"])
    step.check("profile parser_config binary", now["profile"]["parser_config"].get("vision_quantization") == "binary")
    b = doc_config(s["B"])
    step.check("propagated to unparsed B (binary)", b.get("vision_quantization") == "binary")
    step.check("parsed A's row unchanged", now["configs"][s["A"]] == pre["configs"][s["A"]])
    step.check("counters unchanged", now["kb"] == pre["kb"])
    step.finish()


def host_reset(work, ev):
    step = Step("07-reset-sql", ev)
    s = host_load(work)
    a, b = s["A"], s["B"]
    pre, now = s["sql_done_B"], sql_snapshot(s)
    step.record.update(before=pre, after=now)
    step.check("A: no ingestion_task row", not [t for t in now["ingestion_tasks"] if t["document_id"] == a], now["ingestion_tasks"])
    step.check("A: no ledger row", not [r for r in now["ledger"] if r["doc_id"] == a], now["ledger"])
    step.check("A: no inventory row", a not in now["inventory"], now["inventory"])
    step.check("A: progress 0, counters 0",
               now["docs"][a] == {"progress": "0", "chunk_num": "0", "token_num": "0"}, now["docs"][a])
    step.check("A: override stored", (doc_config(a) or {}).get("ocr_override") == {"scan_policy": "force"})
    step.check("B: config, ledger, inventory, task untouched",
               now["configs"][b] == pre["configs"][b] and [r for r in now["ledger"] if r["doc_id"] == b] == [r for r in pre["ledger"] if r["doc_id"] == b]
               and now["inventory"].get(b) == pre["inventory"].get(b)
               and [t for t in now["ingestion_tasks"] if t["document_id"] == b] == [t for t in pre["ingestion_tasks"] if t["document_id"] == b])
    step.check("settings_generation and vision_settings unchanged",
               (now["profile"]["generation"], now["profile"]["vision_settings"]) == (pre["profile"]["generation"], pre["profile"]["vision_settings"]))
    listing = minio_listing(s["kb"])
    inventory_b = sorted(r[0] for r in sql("SELECT object_key FROM fork_object_inventory WHERE doc_id='%s';" % b))
    sources = sorted([s["A_name"], s["B_name"]])
    (Path(ev) / "07-minio-listing-after-reset.txt").write_text("\n".join(listing["names"]) + "\n")
    (Path(ev) / "07-inventory-B.txt").write_text("\n".join(inventory_b) + "\n")
    step.record.update(minio=listing, inventory_B=inventory_b)
    step.check("MinIO: exactly B's inventoried objects plus the two source PDFs",
               listing["exit"] == 0 and listing["names"] == sorted(inventory_b + sources),
               {"extra": sorted(set(listing["names"]) - set(inventory_b + sources)),
                "missing": sorted(set(inventory_b + sources) - set(listing["names"]))})
    step.finish()


def host_cleanup(work, ev):
    step = Step("08-cleanup-sql", ev)
    s = host_load(work)
    kb, a, b = s["kb"], s["A"], s["B"]
    ids = "('%s','%s')" % (a, b)
    counts = {r[0]: int(r[1]) for r in sql(
        "SELECT 'knowledgebase', COUNT(*) FROM knowledgebase WHERE id='{kb}' UNION ALL "
        "SELECT 'document', COUNT(*) FROM document WHERE kb_id='{kb}' OR id IN {ids} UNION ALL "
        "SELECT 'file2document', COUNT(*) FROM file2document WHERE document_id IN {ids} UNION ALL "
        "SELECT 'file', COUNT(*) FROM file WHERE id IN {fids} UNION ALL "
        "SELECT 'fork_dataset_profile', COUNT(*) FROM fork_dataset_profile WHERE kb_id='{kb}' UNION ALL "
        "SELECT 'fork_document_config', COUNT(*) FROM fork_document_config WHERE kb_id='{kb}' OR doc_id IN {ids} UNION ALL "
        "SELECT 'fork_object_inventory', COUNT(*) FROM fork_object_inventory WHERE kb_id='{kb}' OR doc_id IN {ids} UNION ALL "
        "SELECT 'task (ledger)', COUNT(*) FROM task WHERE doc_id IN {ids};".format(
            kb=kb, ids=ids, fids="('%s')" % "','".join(s["file_ids"])))}
    survivors = [{"id": r[0], "document_id": r[1], "status": r[2]} for r in
                 sql("SELECT id, document_id, status FROM ingestion_task WHERE dataset_id='%s' OR document_id IN %s;" % (kb, ids))]
    listing = minio_listing(kb)
    (Path(ev) / "08-minio-listing-after-cleanup.txt").write_text(json.dumps(listing, ensure_ascii=False) + "\n")
    step.record.update(counts=counts, ingestion_task_survivors=survivors, minio=listing)
    step.check("no row of the dataset in the eight tables", all(v == 0 for v in counts.values()), counts)
    step.check("expected survivor only: B's COMPLETED ingestion_task (M2)",
               [(t["document_id"], t["status"]) for t in survivors] == [(b, "COMPLETED")], survivors)
    step.check("MinIO: the dataset prefix is gone (ls: No such file or directory)",
               listing["exit"] != 0 and not listing["names"] and "No such file or directory" in listing["stderr"], listing)
    step.finish()


def digest_main(meta_path, row_path, from_page, to_page, expected):
    """The fork's queue_tasks digest (task_service.py:673-684) of the chunking record Go's planRecords sends
    (runner.go:620-631), as the sidecar sees it: Go reads the row into a map (float64) and json.Marshal sorts keys and
    spells integral floats as integers; Python parses that JSON."""
    import xxhash

    meta = json.loads(Path(meta_path).read_text())

    def go_roundtrip(v):
        if isinstance(v, dict):
            return {k: go_roundtrip(v[k]) for k in sorted(v)}
        if isinstance(v, list):
            return [go_roundtrip(x) for x in v]
        if isinstance(v, float) and v.is_integer():
            return int(v)
        return v

    chunking = {"id": meta["id"], "kb_id": meta["kb_id"], "parser_id": "naive",
                "parser_config": go_roundtrip(json.loads(Path(row_path).read_text())), "size": meta["size"],
                "content_hash": meta["content_hash"], "language": meta["language"], "embd_id": meta["embd_id"],
                "tenant_id": meta["tenant_id"], "img2txt_id": meta["img2txt_id"], "asr_id": meta["asr_id"],
                "llm_id": meta["llm_id"]}
    chunking = json.loads(json.dumps(chunking, sort_keys=True))
    h = xxhash.xxh64()
    for field in sorted(chunking):
        if field == "parser_config":
            for k in ("raptor", "graphrag"):
                chunking[field].pop(k, None)
        h.update(str(chunking[field]).encode("utf-8"))
    for v in (meta["id"], int(from_page), int(to_page)):
        h.update(str(v).encode("utf-8"))
    print(json.dumps({"recomputed": h.hexdigest(), "ledger": expected, "equal": h.hexdigest() == expected}))


def host_main(args):
    work, ev = Path(os.environ["FH_WORK"]), Path(os.environ["FH_EVIDENCE"])
    check, rest = args[0], args[1:]
    table = {"preflight-parse": lambda: host_preflight_parse(work, ev, rest[0], rest[1]),
             "during-run": lambda: host_during_run(work, ev),
             "stub-mark": lambda: host_stub_mark(work, ev, rest[0]),
             "run-done": lambda: host_run_done(work, ev, rest[0], rest[1]),
             "pre-quant": lambda: host_pre_quant(work, ev),
             "quant": lambda: host_quant(work, ev),
             "reset": lambda: host_reset(work, ev),
             "cleanup": lambda: host_cleanup(work, ev)}
    if check not in table:
        sys.exit(__doc__)
    table[check]()


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "host":
        host_main(args)
        return
    if cmd == "digest":
        digest_main(*args)
        return
    auth = login()
    table = {"create": cmd_create, "upload": cmd_upload, "during-run": cmd_during_run, "quant": cmd_quant,
             "retrieve": cmd_retrieve, "reset": cmd_reset, "cleanup": cmd_cleanup}
    if cmd in table:
        table[cmd](auth)
    elif cmd in ("parse", "wait") and args and args[0] in ("A", "B"):
        {"parse": cmd_parse, "wait": cmd_wait}[cmd](auth, args[0])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
