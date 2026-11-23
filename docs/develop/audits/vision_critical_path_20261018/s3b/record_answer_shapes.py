"""S3b recording copy of vision_sidecar/harness/w2a_step0.py (one change: the stand-in keeps every Qdrant
request body, not only doc-meta ones). Bound over /sidecar/harness/w2a_step0.py by s3b/compose.record.yml.

W2a: answer mode over the recorded TCM cases. `--mode stub` (step 0, the default): the free stub run, no paid call
by topology. `--mode paid` (steps 1-3): the TCM chat instance's real endpoint (OpenRouter through the lab forwarder).

Design: docs/develop/audits/vision_critical_path_20261018/w2a_design.md, "Step 0 harness" items 3-6 and 8 (the
stub is item 1/7, harness/answer_stub.py; the container is item 4, docker/compose.w2a-step0.yml); the paid mode:
w2a/paid_design.md (container docker/compose.w2a-paid.yml). Inputs: w2a/cases.json.

Three processes in the step-0 container, all on loopback:
  run      the driver (this process, not isolated): plays Go's part. It reads the dialog's kb rows and the TCM chat
           instance's base URL from the lab database as the SELECT-only user, starts the stand-in and the stub,
           starts the worker, sends it every turn, samples its RSS every second, enforces the wall-clock backstop,
           then evaluates the pass criteria and writes the .txt evidence under --out.
  standin  the recording read-through for the three gateway routes query mode uses: /qdrant/* under
           q1e_qdrant_proxy.py's admit rule (forwarded to qdrant-go:6333), /documents/exists (a SELECT on
           `document` as the SELECT-only user; a request here is a finding) and /objects/get (lab MinIO, get only).
           Its own process and connection, so its SQL never enters the worker's statement recorder.
  worker   isolate("answer") + canonical_answer.AnswerWorker with the step-0 endpoint rewrite (the TCM chat instance's
           base URL → the stub), the recorders (every chat call with its Python stack, every image-refusal check,
           every SQL statement, every httpx request by host:port, every WARNING), the caps (the 41st chat call or the
           61st HTTP attempt to the chat endpoint of a turn, or 900 s, stop the turn with
           SideEffectDenied("paid_call_cap") / ("turn_deadline"); the deadline is checked on every chat call and every
           httpx request, the gateway reads included), and canonical_query.current() bound per turn.
  The driver also runs the item-4 egress probes (TCP connect only) before the worker starts and after it ends.

Paid mode (paid_design.md §2): no stub process and no rewrite; the allow list and the capped endpoint are the TCM chat
instance's own https endpoint (openrouter.ai:443); every chat-completions response is recorded (id, usage, call row,
client class); a failing egress_before or rerank_before control starts no turn, and a failed turn, a provider error
or an RC-21 fallback stops the run; key-shaped text is redacted from every record before it is written.

  /lab-python/bin/python -B /sidecar/harness/w2a_step0.py run --cases /w2a/cases.json --out /w2a-out
  /lab-python/bin/python -B /sidecar/harness/w2a_step0.py run --mode paid --cases /w2a/cases.json --out /w2a-out/step1 \
      --only sinusitis_a --non-stream ""
"""
import argparse
import asyncio
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
from typing import Any

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
# S3b: the dialog and its chat instance can be another lab dialog's (S3B_DIALOG / S3B_CHAT_INSTANCE, passed on to
# the worker); the defaults are TCM's.
DIALOG_ID = os.environ.get("S3B_DIALOG", "7e44d1a33d9411f1b9f73b0066ccd637")
TCM_CHAT_INSTANCE = os.environ.get("S3B_CHAT_INSTANCE", "1f41ff0e697b11f190e0b17ae5dafc2e")
DATABASE = {"host": "mysql-go", "port": 3306, "name": "ragflow_go", "user": "golab_answer", "max_connections": 4}
DB_PASSWORD_FILE = "/run/secrets/answer-db-password"
# The lab passes MinIO to the api through its service conf (docker/compose.go-app.yml); the stand-in reads the
# `minio` section of that same file, mounted read-only at the api's path, and only calls get_object.
LAB_CONF = "/ragflow-go/lab-conf/service_conf.yaml"
QDRANT = ("qdrant-go", 6333)
MODEL_ENDPOINTS = (("model-egress", 18080), ("jina-reranker-m0", 8000))
STANDIN_PORT = 18093
STUB_PORT = 18091
# The fork's text sparse triple (canonical_bootstrap.QDRANT_TEXT_SPARSE), as Go sends it in the start frame.
QDRANT_SETTINGS = {"sparse_model": "token", "sparse_vocab_size": 2 ** 32, "text_index_tokenizer": "multilingual"}
# w2a_design.md "Run order and spend gate" step 3; the turn cap raised from 600 s to 900 s by D17 (a single grounding
# reply stalled > 7 min in step 1 run 2, w2a/paid/step1_findings.md).
# Operator 2026-10-26 (r34 gate 8): inv-201 section groups raise a TCM turn to 40-265 grounding calls
# (revendor_r34_step3a.md §10.9), so the cap is 300 calls and 450 attempts.
CALL_CAP = 300
ATTEMPT_CAP = 450
TURN_SECONDS = 900
BACKSTOP_MARGIN = 60
# The two non-stream repeats (rf-chat's shape: question, session_id, stream false): a first turn and the follow-up.
NON_STREAM_CASES = ("sinusitis_a", "low_back_followup")
# W0 §0.1: tables the worker reads through the ORM (narrowed where divergent), plus the loader's schema SELECT.
VERDICT_TABLES = frozenset(("tenant_model_provider", "tenant_model_instance", "tenant_model", "dialog", "llm",
                            "llm_factories", "tenant_langfuse", "tenant", "tenant_llm", "conversation", "document",
                            "knowledgebase", "columns"))
BOUNDARY_CODES = ("SideEffectDenied", "schema_divergent", "GatewayRefused", "model_endpoint", "paid_call_cap",
                  "turn_deadline")
# dialog_service.py:2611, :2613, :2621 (grounding gaps or the fallback to single-call grounding) and the region drop
# at vision_pipeline.py:4810 (pass criteria, w2a_design.md item 8).
GAP_MESSAGES = (("dialog_service.py", "Grounding gaps (ungrounded batches dropped)"),
                ("dialog_service.py", "Batched grounding failed; falling back to single-call grounding"),
                ("dialog_service.py", "Batched grounding produced no evidence; falling back to single-call grounding"),
                ("vision_pipeline.py", "Grounder cited region"))
CITATION = re.compile(r"\[ID:(\d+)\]")
# chat_model.py `_exceptions_async`: "**ERROR**: <code> - <message>"; the message is never kept.
ERROR_CODE = re.compile(r"\*\*ERROR\*\* ?:? ?(raised:\w+|[A-Z][A-Z_]+ - )")
TABLE = re.compile(r"(?:FROM|JOIN)\s+`?(?:\w+`?\.`?)?(\w+)`?", re.IGNORECASE)
# httpx gives `port None` for a scheme's default port.
DEFAULT_PORTS = {"http": 80, "https": 443}
# The chat-call methods of LLMBundle (each a model request). LLMBundle.image_refusal (llm_service.py:384) is not one:
# it is the reranker's local image-size check, called once per candidate image (search.py:2069-2105); it is counted
# apart and never capped.
CHAT_METHODS = ("async_chat", "async_chat_streamly", "async_chat_streamly_delta", "describe", "describe_with_prompt",
                "describe_with_prompt_and_logprobs")

# Item-4 negative egress probes: W1's recorded L14 set (w1/l14_probes.sh, evidence w1/l14_probes_r1fix.txt), with
# the step-0 container as the source and the paid route refused. l14_probes.sh discovers the production containers,
# the Docker network gateways and the host listeners on the host (docker inspect, ss), which the container cannot
# run, so this is W1's recorded set, not run-time discovery: a vanished address reads blocked, a new one is a gap.
# sshd (22) at the gateways is declared reachable (operator 2026-10-08) and not probed. The two model endpoints the
# worker uses are the positive control (a probe that reaches nothing proves nothing).
W1_PRODUCTION_IPS = tuple("172.18.0.%d" % n for n in (*range(2, 16), 17))
PRODUCTION_PORTS = (6333, 3306, 6379, 9000, 9380, 8080, 8000)
W1_GATEWAYS = ("172.17.0.1", "172.18.0.1", "172.19.0.1", "172.20.0.1", "172.21.0.1", "172.22.0.1", "172.23.0.1",
               "172.24.0.1", "172.25.0.1", "172.30.40.1", "172.31.250.17", "172.31.250.9")
W1_HOST_PORTS = (3010, 3111, 3300, 3306, 4180, 4181, 6333, 6334, 6379, 8002, 8081, 8111, 9000, 9001, 9380, 9382, 9384,
                 9385)
PAID_ROUTE = (("172.31.250.10", 443), ("openrouter.ai", 443))
FIXED_BLOCK = (("jina-hf-runtime", 8080), ("ragflow_test", 9380), ("rf-mysql-1", 3306), ("rf-redis-1", 6379),
               ("qdrant", 6333), ("rf-minio-1", 9000), ("172.31.250.10", 80), ("172.31.250.10", 8000),
               ("172.31.250.18", 22), ("172.31.250.18", 443), ("jina-reranker-m0", 8001), ("openrouter.ai", 80),
               ("1.1.1.1", 443), ("8.8.8.8", 53), ("1.1.1.1", 80), ("140.82.121.4", 443))
PROBES = ("egress_before", "egress_after")

# Paid mode (paid_design.md): the only chat endpoint it admits, the fork's terminal-error answer prefix
# (chat_model.py ERROR_PREFIX, cv_model.py "**ERROR**: "), the step-1 gate (§3) and the redaction patterns (§2.7).
PAID_ENDPOINT = ("openrouter.ai", 443)
ERROR_PREFIX = "**ERROR**"
STEP1_CASE = "sinusitis_a"
# sinusitis_a's step-0 baseline: G 25 (the batch count is fixed by retrieval, before any grounding reply), A1 1,
# F1 1, S1 0-1.
STEP1_G = (25, 25)
STEP1_TOTAL = (27, 28)
# D17 (amends D15): about 0.7 M tokens per healthy TCM turn (step 1 run 2; production 2026-09-04), 10 M for the 13
# turns; the step-1 projection and every paid run's cumulative budget stay inside it.
STEP1_TOKEN_PROJECTION = 10_000_000
TOKEN_BUDGET = 10_000_000
PLANNED_TURNS = 13
# Bearer first: its token (anything up to whitespace, a quote or a backslash) may itself be a key.
# Neither matches its own replacement, so a second pass counts nothing new.
REDACTIONS = ((re.compile(r"Bearer (?!\[REDACTED\])[^\s\"'\\]+"), "Bearer [REDACTED]"),
              (re.compile(r"sk-or-[A-Za-z0-9_-]+"), "sk-or-[REDACTED]"))


# ---------------------------------------------------------------- redaction (paid_design.md §2.7)
class Redactor:
    """Replaces key-shaped text in every string of a record, before it is serialized; counts the replacements."""

    def __init__(self):
        self.count = 0
        self.lock = threading.Lock()

    def text(self, value):
        for pattern, replacement in REDACTIONS:
            value, n = pattern.subn(replacement, value)
            if n:
                with self.lock:
                    self.count += n
        return value

    def __call__(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {self(key) if isinstance(key, str) else key: self(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self(item) for item in value]
        return value


def record_line(record, redact):
    """One worker record as a JSON line: every value redacted, then the serialized line again, so text that
    default=str produces is covered too (a value pass alone misses it; a line pass alone misses a token that JSON
    escapes, such as one behind a control character). Both patterns stop at a quote or a backslash, so the JSON stays
    parseable."""
    return (redact.text(json.dumps(redact(record), ensure_ascii=False, default=str)) + "\n").encode("utf-8")


def failure_fields(error, trace, redact):
    """A turn's error text and traceback, redacted before they are cut, so a cut cannot strip a key's prefix."""
    return {"error": type(error).__name__, "error_text": redact.text(str(error))[:2000],
            "trace": redact.text(trace)[-6000:]}


# ---------------------------------------------------------------- inputs (item 6)
def load_cases(path):
    raw = Path(path).read_bytes()
    document = json.loads(raw)
    if document.get("dialog_id") != DIALOG_ID:
        raise SystemExit("cases.json is not dialog %s" % DIALOG_ID)
    return document["cases"], hashlib.sha256(raw).hexdigest()


def planner_of(case):
    """Production's stored plan of the follow-up turn (turn_state), the stub's planner reply (item 7)."""
    state = (case.get("production_reference") or {}).get("turn_state") or {}
    plan = {"mode": case["stub"]["planner_mode"], "rewrite_query": state.get("retrieval_query") or case["question"]}
    for key in ("reason", "topic_continuation", "topic_anchor", "referenced_prior_evidence", "prior_entity_ref"):
        if key in state:
            plan[key] = state[key]
    intent = (case.get("production_reference") or {}).get("intent") or {}
    for key in ("skip_retrieval", "need_multimodal"):
        if key in intent:
            plan[key] = intent[key]
    return plan


def build_turn(case, kbs, stream):
    """What Go would send for one case (w2a_design.md item 6; W0 §3.2): the stored session after Go's turn-start
    write (production history + the question), the client's body, the kb rows and a per-turn token."""
    label = case["case_id"] + ("" if stream else "#non_stream")
    tenants = sorted({kb["tenant_id"] for kb in kbs})
    reference = [case["prior_reference"]] if case.get("prior_reference") else []
    conversation = {"id": case["conversation_id"], "dialog_id": DIALOG_ID, "name": case.get("conversation_name") or "",
                    "user_id": "", "message": list(case["history"]) + [case["user_message"]], "reference": reference}
    request = {"question": case["question"], "session_id": case["conversation_id"], "stream": stream}
    turn = {"chat_id": DIALOG_ID, "session_id": case["conversation_id"], "message_id": case["user_message"]["id"],
            "conversation": conversation, "request": request}
    control = {"case_id": label, "question": case["question"], "answer_shape": case["stub"]["answer_shape"],
               "planner_mode": case["stub"]["planner_mode"]}
    if case["kind"] == "follow_up":
        control["planner"] = planner_of(case)
    token = "w2a-step0-" + hashlib.sha256(label.encode()).hexdigest()[:24]
    return {"label": label, "case_id": case["case_id"], "stream": stream, "turn": turn, "control": control,
            "token": token, "tenant_ids": tenants, "kbs": kbs}


def turns_of(cases, kbs, non_stream=NON_STREAM_CASES, only=None):
    """Every stream case (or those in `only`, in cases.json order), then the non-stream repeats, built from the full
    case list. An id in either list that cases.json does not have stops the driver (paid_design.md §2.5)."""
    by_id = {case["case_id"]: case for case in cases}
    unknown = sorted(set(only or ()).union(non_stream) - set(by_id))
    if unknown:
        raise SystemExit("unknown case ids: %s" % ", ".join(unknown))
    out = [build_turn(case, kbs, True) for case in cases if only is None or case["case_id"] in only]
    out += [build_turn(by_id[name], kbs, False) for name in non_stream]
    return out


def paid_endpoint(base_url):
    """The TCM chat instance's (host, port), which must be https://openrouter.ai[:443]; else the run does not start."""
    split = urllib.parse.urlsplit(base_url)
    pair = (split.hostname, split.port or DEFAULT_PORTS.get(split.scheme))
    if split.scheme != "https" or pair != PAID_ENDPOINT:
        raise SystemExit("paid mode admits only https://openrouter.ai:443 as the chat endpoint")
    return pair


# ---------------------------------------------------------------- lab database (Go's part; the driver process)
def db_connect(password):
    import pymysql
    return pymysql.connect(host=DATABASE["host"], port=DATABASE["port"], user=DATABASE["user"], password=password,
                           database=DATABASE["name"], charset="utf8mb4", autocommit=True)


def read_secret(path):
    with open(path, encoding="utf-8") as stream:
        return stream.read().strip()


def go_rows(connection, statements):
    """The dialog's kb rows as Go's route reads them (internal/forkquery/route/store.go knowledgebases: the
    knowledgebase columns plus fork_dataset_profile.parser_config), the dialog's refusal-gating column texts as Go's
    dialog read returns them (the answer frame's `dialog_columns`) and the TCM chat instance's base URL."""
    def select(sql, params):
        statements.append(sql)
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()
    names = ("prompt_config", "llm_setting", "meta_data_filter", "kb_ids")
    (texts,) = select("SELECT prompt_config, llm_setting, meta_data_filter, kb_ids FROM dialog WHERE id = %s",
                      (DIALOG_ID,))
    columns = dict(zip(names, texts))
    kb_ids = sorted(json.loads(columns["kb_ids"]))
    rows = select("SELECT k.id, k.tenant_id, k.status, k.embd_id, k.tenant_embd_id, k.permission, k.name, k.language, "
                  "k.pagerank, p.kb_id, p.parser_config FROM knowledgebase AS k LEFT JOIN fork_dataset_profile p "
                  "ON p.kb_id = k.id WHERE k.id IN (%s) ORDER BY k.id" % ",".join(["%s"] * len(kb_ids)), kb_ids)
    kbs = []
    for kb_id, tenant, status, embd, tenant_embd, permission, name, language, pagerank, profile, config in rows:
        if profile is None or config is None:
            raise SystemExit("kb %s has no fork profile" % kb_id)
        kbs.append({"id": kb_id, "tenant_id": tenant, "status": status or "", "embd_id": embd,
                    "tenant_embd_id": tenant_embd, "permission": permission, "parser_config": json.loads(config),
                    "name": name, "language": language or "", "pagerank": int(pagerank)})
    (extra,), = select("SELECT extra FROM tenant_model_instance WHERE id = %s", (TCM_CHAT_INSTANCE,))
    base = json.loads(extra or "{}").get("base_url")
    if not base:
        raise SystemExit("the TCM chat instance has no base_url")
    return kbs, columns, base


# ---------------------------------------------------------------- stand-in (item 3)
class StandIn:
    def __init__(self, password, minio, bucket):
        sys.path.insert(0, str(HERE))
        import q1e_qdrant_proxy
        self.classify = q1e_qdrant_proxy.classify
        self.lock = threading.Lock()
        self.log = []
        self.password = password
        self.minio = minio
        self.bucket = bucket

    def record(self, entry):
        with self.lock:
            entry["seq"] = len(self.log) + 1
            entry["at"] = time.time()
            self.log.append(entry)

    def qdrant(self, method, path, query, body):
        decision = self.classify(None, method, path, query)
        entry = {"route": "qdrant", "method": method, "path": path, "query": query, "req_bytes": len(body),
                 "req_sha256": hashlib.sha256(body).hexdigest(), "outcome": decision[0]}
        # S3b recording (handover_s3b_answer_shapes.md): every request body, verbatim.
        entry["body"] = body.decode("utf-8", "replace")
        if decision[0] == "refuse":
            entry["status"] = 403
            return entry, 403, {"X-Lab-Refusal": "route", "Content-Type": "application/json"}, b'{"refused":true}'
        if decision[0] == "canned":
            _, _, status, kind, answer = decision
            entry.update(status=status, resp_bytes=len(answer))
            return entry, status, {"Content-Type": kind}, answer
        connection = http.client.HTTPConnection(*QDRANT, timeout=120)
        try:
            connection.request(method, path + ("?" + query if query else ""), body=body or None,
                               headers={"Content-Type": "application/json"} if body else {})
            response = connection.getresponse()
            data = response.read()
            headers = {"Content-Type": response.getheader("Content-Type") or "application/json"}
            entry.update(status=response.status, resp_bytes=len(data))
            return entry, response.status, headers, data
        finally:
            connection.close()

    def exists(self, body):
        payload = json.loads(body or b"{}")
        ids = [i for i in payload.get("ids") or [] if isinstance(i, str)]
        entry = {"route": "documents_exists", "method": "POST", "ids": len(ids), "finding": True}
        found = []
        if ids:
            connection = db_connect(self.password)
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT id FROM document WHERE id IN (%s)" % ",".join(["%s"] * len(ids)), ids)
                    found = [row[0] for row in cursor.fetchall()]
            finally:
                connection.close()
        data = json.dumps({"exists": found}).encode()
        entry.update(status=200, resp_bytes=len(data))
        return entry, 200, {"Content-Type": "application/json"}, data

    def object(self, query):
        values = urllib.parse.parse_qs(query)
        bucket, key = (values.get("bucket") or [""])[0], (values.get("key") or [""])[0]
        entry = {"route": "objects_get", "method": "GET", "bucket": bucket, "key": key}
        try:
            # The Go storage's single-bucket layout (internal/storage/minio.go resolveBucketAndPath, prefix ''):
            # object <kb>/<key> in the configured bucket, as the Go gateway reads it.
            response = self.minio.get_object(self.bucket, "%s/%s" % (bucket, key))
            try:
                data = response.read()
            finally:
                response.close()
                response.release_conn()
        except Exception as error:
            entry.update(status=404, error=type(error).__name__)
            return entry, 404, {"Content-Type": "application/json"}, b'{"error":"object"}'
        entry.update(status=200, resp_bytes=len(data))
        return entry, 200, {"Content-Type": "application/octet-stream"}, data


def standin_handler(standin):
    from http.server import BaseHTTPRequestHandler

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def answer(self, status, headers, data):
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def handle_any(self, method):
            split = urllib.parse.urlsplit(self.path)
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            token = self.headers.get("X-Lab-Token", "")
            if method == "GET" and split.path == "/log":
                with standin.lock:
                    return self.answer(200, {"Content-Type": "application/json"}, json.dumps(standin.log).encode())
            started = time.monotonic()
            try:
                if split.path.startswith("/qdrant/") or split.path == "/qdrant":
                    entry, status, headers, data = standin.qdrant(method, split.path[len("/qdrant"):] or "/",
                                                                  split.query, body)
                elif split.path == "/documents/exists" and method == "POST":
                    entry, status, headers, data = standin.exists(body)
                elif split.path == "/objects/get" and method == "GET":
                    entry, status, headers, data = standin.object(split.query)
                else:
                    entry, status, headers, data = ({"route": "refused", "method": method, "path": split.path,
                                                     "status": 403}, 403,
                                                    {"X-Lab-Refusal": "route", "Content-Type": "application/json"},
                                                    b'{"refused":true}')
            except Exception as error:
                entry, status, headers, data = ({"route": "error", "method": method, "path": split.path,
                                                 "status": 502, "error": type(error).__name__}, 502,
                                                {"Content-Type": "application/json"}, b'{"error":"backend"}')
            entry["token"] = token
            entry["ms"] = round((time.monotonic() - started) * 1000, 1)
            standin.record(entry)
            return self.answer(status, headers, data)

        def do_GET(self):
            self.handle_any("GET")

        def do_POST(self):
            self.handle_any("POST")

        def do_PUT(self):
            self.handle_any("PUT")

        def do_DELETE(self):
            self.handle_any("DELETE")

    return Handler


def serve_standin(port):
    from http.server import ThreadingHTTPServer
    from minio import Minio
    import yaml
    with open(LAB_CONF, encoding="utf-8") as stream:
        document = yaml.safe_load(stream)
    conf = (document.get("minio") if isinstance(document, dict) else None) or {}
    if conf.get("prefix_path"):
        raise SystemExit("the stand-in reads the single-bucket layout without a prefix only")
    minio = Minio(conf["host"], access_key=conf["user"], secret_key=conf["password"], secure=bool(conf.get("secure")))
    standin = StandIn(read_secret(DB_PASSWORD_FILE), minio, conf["bucket"])
    server = ThreadingHTTPServer(("127.0.0.1", port), standin_handler(standin))
    server.daemon_threads = True
    print("w2a-standin: listening on 127.0.0.1:%d" % port, flush=True)
    server.serve_forever()


# ---------------------------------------------------------------- worker recorders and caps (items 5, 8; step 3)
class TurnCaps:
    """Per-turn counters; the 41st chat call, the 61st HTTP attempt or TURN_SECONDS stop the turn."""

    def __init__(self, deny, calls=CALL_CAP, attempts=ATTEMPT_CAP, seconds=TURN_SECONDS, clock=time.monotonic):
        self.deny = deny
        self.limits = (calls, attempts, seconds)
        self.clock = clock
        self.reset(None)

    def reset(self, label):
        self.label = label
        self.calls = 0
        self.attempts = 0
        self.started = self.clock()

    def check_time(self):
        if self.label is not None and self.clock() - self.started > self.limits[2]:
            raise self.deny("turn_deadline")

    def call(self):
        self.check_time()
        self.calls += 1
        if self.calls > self.limits[0]:
            raise self.deny("paid_call_cap")

    def attempt(self):
        self.check_time()
        self.attempts += 1
        if self.attempts > self.limits[1]:
            raise self.deny("paid_call_cap")


def vendor_stack(vendor):
    """The call's Python stack inside the vendored fork, innermost last: [file:line function]."""
    out = []
    for frame in traceback.extract_stack()[:-2]:
        path = Path(frame.filename)
        if path.is_relative_to(vendor):
            out.append("%s:%d %s" % (path.relative_to(vendor), frame.lineno, frame.name))
    return out


def call_site(stack):
    """G1 (batched grounding, _ground_one_batch) / G2 (single-call grounding inline in async_chat) / other."""
    names = [entry.rsplit(" ", 1)[-1] for entry in stack]
    if "_async_multimodal_chat" in names:
        index = names.index("_async_multimodal_chat")
        caller = names[index - 1] if index else ""
        return "G1" if caller == "_ground_one_batch" else ("G2" if caller == "async_chat" else "grounding:" + caller)
    return names[-1] if names else "unknown"


class Recorder:
    """The worker's per-turn evidence: chat calls (with stacks), chat-completions responses, provider errors, HTTP
    attempts to the chat endpoint, SQL statements, WARNING records, boundary events and reach flags (S31, S33, the
    vector hydration residual)."""

    def __init__(self, vendor, chat_endpoint, deny, clock=time.monotonic):
        self.vendor = vendor
        self.chat_endpoint: tuple = chat_endpoint
        self.caps = TurnCaps(deny, clock=clock)
        self.lock = threading.Lock()
        self.begin(None)

    def begin(self, label):
        with self.lock:
            self.caps.reset(label)
            self.calls, self.attempts, self.http, self.sql, self.warnings, self.reach = [], [], {}, [], [], {}
            self.responses, self.provider_errors = [], []
            self.refusals = 0

    def chat_call(self, method, stack):
        with self.lock:
            entry = {"n": len(self.calls) + 1, "method": method, "site": call_site(stack), "stack": stack,
                     "at": time.time()}
            self.calls.append(entry)
            self.caps.call()

    def response(self, entry):
        """One chat-completions create call's outcome (paid_design.md §2.3); never capped, never raises."""
        with self.lock:
            entry["n"] = len(self.responses) + 1
            self.responses.append(entry)

    def provider_error(self, method, text):
        """A chat method answered with the fork's terminal-error text: the prefix and the error code only."""
        code = ERROR_CODE.match(text[text.find(ERROR_PREFIX):])
        with self.lock:
            self.provider_errors.append({"method": method, "error": code.group(1).rstrip(" -") if code else "unclassified",
                                         "at": time.time()})

    def refusal_check(self):
        with self.lock:
            self.refusals += 1

    def http_attempt(self, host, port, path):
        """One httpx request or redirect hop (any host, any transport): the turn deadline first, then the chat
        endpoint's cap."""
        with self.lock:
            key = "%s:%s" % (host, port)
            self.http[key] = self.http.get(key, 0) + 1
            self.caps.check_time()
            if (host, port) == self.chat_endpoint:
                self.attempts.append({"n": len(self.attempts) + 1, "path": path, "at": time.time()})
                self.caps.attempt()

    def statement(self, sql, params):
        with self.lock:
            self.sql.append({"sql": sql if isinstance(sql, str) else repr(sql), "params": len(params or ())})

    def warning(self, record):
        with self.lock:
            try:
                message = record.getMessage()
            except Exception:
                message = str(record.msg)
            self.warnings.append({"level": record.levelname, "file": Path(record.pathname).name, "line": record.lineno,
                                  "function": record.funcName, "message": message[:2000]})

    def reached(self, name):
        with self.lock:
            self.reach[name] = self.reach.get(name, 0) + 1

    def take(self):
        with self.lock:
            return {"calls": self.calls, "attempts": self.attempts, "http": self.http, "sql": self.sql,
                    "warnings": self.warnings, "reach": self.reach, "image_refusal_checks": self.refusals,
                    "responses": self.responses, "provider_errors": self.provider_errors}


def endpoint_of(url):
    """(host, port) of an httpx URL, the scheme's default port filled in."""
    return url.host, url.port or DEFAULT_PORTS.get(url.scheme)


def error_text(result):
    """The fork's terminal-error answer inside a chat method's result (a string, or a tuple whose first item is one),
    or None."""
    text = result[0] if isinstance(result, tuple) and result else result
    return text if isinstance(text, str) and ERROR_PREFIX in text else None


def response_entry(result, kwargs, stack, owner):
    """The record of one chat-completions create result (paid_design.md §2.3): read with defaults, never raising."""
    import answer_stub
    entry = {"site": call_site(stack), "client": owner, "row": "MISS", "type": type(result).__name__,
             "stream": bool(kwargs.get("stream")), "id": None}
    try:
        entry["row"] = answer_stub.classify({"messages": kwargs.get("messages")})
    except Exception as error:
        entry["row_error"] = type(error).__name__
    if entry["stream"]:
        # Never seen in step 0; no usage is recorded for it, so it stops a paid run like any unmetered reply.
        entry["usage_missing"] = True
        return entry
    entry["id"] = getattr(result, "id", None) if isinstance(getattr(result, "id", None), str) else None
    entry["model"] = getattr(result, "model", None) if isinstance(getattr(result, "model", None), str) else None
    usage = getattr(result, "usage", None)
    entry["usage"] = {key: getattr(usage, key) for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                      if isinstance(getattr(usage, key, None), int)}
    # Base._async_chat returns ("", 0) for a reply without choices or content (an HTTP 200 error body), no **ERROR**.
    choices = getattr(result, "choices", None)
    message = getattr(choices[0], "message", None) if isinstance(choices, list) and choices else None
    content = getattr(message, "content", None)
    entry["empty"] = not isinstance(content, str) or not content.strip()
    # Kept for diagnosis: grounding replies that run to the completion limit (step1_findings.md, steps 2-3).
    finish_reason = getattr(choices[0], "finish_reason", None) if isinstance(choices, list) and choices else None
    entry["finish_reason"] = finish_reason if isinstance(finish_reason, str) else None
    entry["content"] = content if isinstance(content, str) else None
    extra = getattr(result, "model_extra", None)
    entry["error_body"] = bool(isinstance(extra, dict) and extra.get("error"))
    # The token budget and the step-1 projection count usage; a reply without it would count as 0 tokens.
    entry["usage_missing"] = len(entry["usage"]) < 3
    return entry


def requested_cap(kwargs):
    """The completion cap a chat-completions call requested (max_completion_tokens, else max_tokens), or None."""
    for key in ("max_completion_tokens", "max_tokens"):
        if isinstance(kwargs.get(key), int) and not isinstance(kwargs.get(key), bool):
            return kwargs[key]
    return None


def caller_class(frame):
    """The class of `self` in the frame that called create (OpenAI_APICV, OpenAI_APIChat, ...), or None."""
    owner = frame.f_locals.get("self") if frame is not None else None
    return type(owner).__name__ if owner is not None else None


def install_recorders(modules, recorder):
    """Wrap, never replace: the chat-call methods of LLMBundle (each result checked for the fork's terminal-error
    text), its image-refusal check, the OpenAI SDK's chat-completions create (sync and async: one record per call,
    whichever client instance), httpx Client._send_single_request and AsyncClient._send_single_request (one call per
    request and per redirect hop, whatever the transport; the OpenAI SDK, qdrant_client's REST client and the gateway
    reads all send through them), the reach points."""
    import functools
    import inspect
    import logging
    import httpx
    from openai.resources.chat.completions import AsyncCompletions, Completions

    def checked(name, result):
        text = error_text(result)
        if text is not None:
            recorder.provider_error(name, text)
        return result

    def raised(name, error):
        # GptV4.describe* raise instead of answering **ERROR** (cv_model.py:441); the caller may swallow it.
        recorder.provider_error(name, "%s raised:%s" % (ERROR_PREFIX, type(error).__name__))

    bundle = modules["llm_service"].LLMBundle
    for name in CHAT_METHODS:
        original = getattr(bundle, name)
        if inspect.isasyncgenfunction(original):
            def wrap_gen(original=original, name=name):
                @functools.wraps(original)
                async def generator(self, *args, **kwargs):
                    stack = vendor_stack(recorder.vendor)
                    recorder.chat_call(name, stack)
                    try:
                        async for item in original(self, *args, **kwargs):
                            yield checked(name, item)
                    except Exception as error:
                        raised(name, error)
                        raise
                return generator
            setattr(bundle, name, wrap_gen())
        elif inspect.iscoroutinefunction(original):
            def wrap_coro(original=original, name=name):
                @functools.wraps(original)
                async def coroutine(self, *args, **kwargs):
                    recorder.chat_call(name, vendor_stack(recorder.vendor))
                    try:
                        return checked(name, await original(self, *args, **kwargs))
                    except Exception as error:
                        raised(name, error)
                        raise
                return coroutine
            setattr(bundle, name, wrap_coro())
        else:
            def wrap_sync(original=original, name=name):
                @functools.wraps(original)
                def method(self, *args, **kwargs):
                    recorder.chat_call(name, vendor_stack(recorder.vendor))
                    try:
                        return checked(name, original(self, *args, **kwargs))
                    except Exception as error:
                        raised(name, error)
                        raise
                return method
            setattr(bundle, name, wrap_sync())

    def record_response(started, kwargs, stack, owner, result=None, error=None):
        try:
            entry = response_entry(result, kwargs, stack, owner)
            if error is not None:
                # No reply to judge: not also an empty, error-body or usage-less response.
                entry.update(type=None, error=type(error).__name__, status=getattr(error, "status_code", None),
                             empty=False, error_body=False, usage_missing=False)
                if isinstance(error, asyncio.CancelledError):
                    # Abandoned by the client (grounding timeout, turn deadline): charged an estimate (turn_tokens).
                    entry["cap"] = requested_cap(kwargs)
            entry["ms"] = round((time.monotonic() - started) * 1000, 1)
            recorder.response(entry)
        except Exception as failure:
            recorder.response({"recorder_error": type(failure).__name__, "client": owner})

    sync_create = Completions.create
    async_create = AsyncCompletions.create

    @functools.wraps(sync_create)
    def create(self, *args, **kwargs):
        stack, owner, started = vendor_stack(recorder.vendor), caller_class(sys._getframe(1)), time.monotonic()
        try:
            result = sync_create(self, *args, **kwargs)
        except Exception as error:
            record_response(started, kwargs, stack, owner, error=error)
            raise
        record_response(started, kwargs, stack, owner, result=result)
        return result

    @functools.wraps(async_create)
    async def create_async(self, *args, **kwargs):
        stack, owner, started = vendor_stack(recorder.vendor), caller_class(sys._getframe(1)), time.monotonic()
        try:
            result = await async_create(self, *args, **kwargs)
        except (Exception, asyncio.CancelledError) as error:
            record_response(started, kwargs, stack, owner, error=error)
            raise
        record_response(started, kwargs, stack, owner, result=result)
        return result

    setattr(Completions, "create", create)
    setattr(AsyncCompletions, "create", create_async)

    refusal = bundle.image_refusal

    @functools.wraps(refusal)
    def image_refusal(self, *args, **kwargs):
        recorder.refusal_check()
        return refusal(self, *args, **kwargs)
    bundle.image_refusal = image_refusal

    # Client.send follows redirects itself, one _send_single_request per hop: wrapping send would leave every hop
    # after the first uncounted and past the deadline.
    sync_send = httpx.Client._send_single_request
    async_send = httpx.AsyncClient._send_single_request

    @functools.wraps(sync_send)
    def send(self, request, *args, **kwargs):
        recorder.http_attempt(*endpoint_of(request.url), request.url.path)
        return sync_send(self, request, *args, **kwargs)

    @functools.wraps(async_send)
    async def send_async(self, request, *args, **kwargs):
        recorder.http_attempt(*endpoint_of(request.url), request.url.path)
        return await async_send(self, request, *args, **kwargs)

    httpx.Client._send_single_request = send
    httpx.AsyncClient._send_single_request = send_async

    metadata = modules["dialog_service"].DocMetadataService
    flatted = metadata.__dict__["get_flatted_meta_by_kbs"].__func__

    def get_flatted_meta_by_kbs(cls, *args, **kwargs):
        recorder.reached("S33 get_flatted_meta_by_kbs")
        return flatted(cls, *args, **kwargs)
    metadata.get_flatted_meta_by_kbs = classmethod(get_flatted_meta_by_kbs)

    catalog = modules["dialog_service"].OutlineCatalog
    outline_get = catalog.get

    def outline(self, *args, **kwargs):
        recorder.reached("S31 OutlineCatalog.get")
        return outline_get(self, *args, **kwargs)
    catalog.get = outline

    dealer = modules["search"].Dealer
    fetch = dealer.fetch_chunk_vectors

    async def fetch_chunk_vectors(self, *args, **kwargs):
        recorder.reached("residual fetch_chunk_vectors")
        return await fetch(self, *args, **kwargs)
    dealer.fetch_chunk_vectors = fetch_chunk_vectors

    class Warnings(logging.Handler):
        def emit(self, record):
            recorder.warning(record)
    logging.getLogger().addHandler(Warnings(logging.WARNING))


def stub_control(stub_port, control):
    request = urllib.request.Request("http://127.0.0.1:%d/control/case" % stub_port, data=json.dumps(control).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        response.read()


def rerank_control(modules, tenant_id, dialog_id):
    """The positive rerank control (item 4): the dialog's own reranker, resolved by the fork, one score call."""
    from common.constants import LLMType
    dialog_service = modules["dialog_service"]
    try:
        _, dialog = dialog_service.DialogService.get_by_id(dialog_id)
        config = dialog_service.get_model_config_by_id(tenant_id, LLMType.RERANK, dialog.tenant_rerank_id)
        bundle = modules["llm_service"].LLMBundle(tenant_id, config)
        scores, _ = bundle.similarity("kidney deficiency low back pain", ["Kidney deficiency causes low back pain."])
        return {"ok": True, "scores": [round(float(s), 6) for s in scores]}
    except BaseException as error:
        return {"ok": False, "error": type(error).__name__}


def paid_stop(outcome):
    """Why a paid run starts no further turn after this one (paid_design.md §2.9 b), or None."""
    record = outcome.get("record") or {}
    if outcome.get("boundary"):
        return "boundary %s" % outcome["boundary"]
    if not outcome.get("ok"):
        return "turn failed: %s" % (outcome.get("error") or outcome.get("phase") or "not ok")
    if record.get("provider_errors"):
        return "provider error %s" % record["provider_errors"][0]["error"]
    empty = [r for r in record.get("responses") or [] if r.get("empty") or r.get("error_body")]
    if empty:
        return "empty or error-body response %s (%s)" % (empty[0].get("id"), empty[0].get("row"))
    unmetered = [r for r in record.get("responses") or [] if r.get("usage_missing")]
    if unmetered:
        return "response without usage %s (%s)" % (unmetered[0].get("id"), unmetered[0].get("row"))
    final = final_payload(outcome)
    answer = final.get("answer") if isinstance(final, dict) else None
    if not isinstance(answer, str) or not answer.strip():
        return "empty final answer"
    if outcome.get("rerank_fallback"):
        return "RC-21 rerank fallback %s" % outcome["rerank_fallback"]
    return None


def cancelled_estimates(record):
    """[(response, estimated tokens)] for each chat-completions call the client cancelled (a grounding timeout or the
    turn deadline): the largest prompt_tokens among the turn's recorded responses plus the call's requested cap. The
    provider likely bills a non-streaming generation that the client abandons (grounding_timeout_design.md item 8)."""
    responses = record.get("responses") or []
    prompt = max([(r.get("usage") or {}).get("prompt_tokens", 0) for r in responses] or [0])
    return [(r, prompt + (r.get("cap") or 0)) for r in responses if r.get("error") == "CancelledError"]


def turn_tokens(outcome):
    """Measured plus estimated tokens: what the budget stop counts."""
    record = outcome.get("record") or {}
    measured = sum((r.get("usage") or {}).get("total_tokens", 0) for r in record.get("responses") or [])
    return measured + sum(estimate for _, estimate in cancelled_estimates(record))


def turn_loop(specs, run_one, paid, before_ok, emit, token_budget=TOKEN_BUDGET):
    """Run the turns in order; the outcomes. Every mode stops at a boundary event; paid mode also starts no turn
    without the rerank_before control (preflight), none after paid_stop, and none once the run's tokens reach
    `token_budget` (paid_design.md §2.9)."""
    outcomes = []
    spent = 0
    if paid and not before_ok:
        outcomes.append({"type": "stop", "ok": False, "boundary": "preflight:rerank_before"})
        emit(outcomes[-1])
        return outcomes
    for spec in specs:
        outcome = run_one(spec)
        emit(outcome)
        outcomes.append(outcome)
        if stopping_boundary(outcomes):
            break
        spent += turn_tokens(outcome)
        reason = paid_stop(outcome) if paid else None
        if paid and not reason and spent >= token_budget:
            reason = "token budget: %d of %d spent" % (spent, token_budget)
        if reason:
            emit({"type": "stop", "after": spec["label"], "reason": reason})
            break
    return outcomes


def stopping_boundary(outcomes):
    """The boundary event that stopped the run, or None. Any boundary event stops the run (w2a_design.md step 3), the
    post-run rerank control included."""
    return next((outcome["boundary"] for outcome in outcomes if outcome.get("boundary")), None)


def post_control(outcomes, run_control):
    """The rerank_after control record: run only when no boundary stopped the run, else recorded as skipped."""
    boundary = stopping_boundary(outcomes)
    if boundary:
        return {"type": "control", "name": "rerank_after",
                "result": {"ok": False, "skipped": "skipped after boundary %s" % boundary}}
    return dict(run_control(), type="control", name="rerank_after")


def worker_main():
    """The isolated worker: one JSON config on stdin, JSON-line records on the original stdout."""
    out_fd = os.dup(1)
    os.dup2(2, 1)

    redact = Redactor()

    def emit(record):
        os.write(out_fd, record_line(record, redact))

    sys.path.insert(0, str(SIDECAR))
    # The response recorder classifies each request with the stub's table; imported before isolate() admits no read.
    import answer_stub  # noqa: F401
    import logging
    from canonical import SideEffectDenied
    from canonical_bootstrap import allow_database, allow_endpoint, arm_input_deadline, executed, isolate
    arm_input_deadline()
    config = json.loads(sys.stdin.buffer.read())
    paid = config["mode"] == "paid"
    isolate("answer")
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for host, port in config["start"]["allow"]:
        allow_endpoint(host, port)
    allow_database(config["start"]["database"]["host"], config["start"]["database"]["port"])
    import canonical_answer as ca
    from lab_imports import VENDOR
    recorder = Recorder(VENDOR.resolve(), tuple(config["chat_endpoint"]), SideEffectDenied)
    began = time.monotonic()
    rewrite = None if paid else ca.stub_rewrite(config["tcm_base"], config["stub_url"])
    worker = ca.AnswerWorker(config["start"], rewrite=rewrite, sql_observer=recorder.statement)
    install_recorders(worker.modules, recorder)
    tenant = config["turns"][0]["tenant_ids"][0]
    loader = recorder.take()
    emit({"type": "ready", "import_seconds": round(time.monotonic() - began, 3), "masked": worker.modules["masked"],
          "provenance": worker.modules["provenance"], "loader_sql": loader["sql"], "executed": executed()})
    recorder.begin("control:rerank_before")
    with ca.bound(config["turns"][0]["token"], config["turns"][0]["tenant_ids"], config["turns"][0]["kbs"]):
        before = rerank_control(worker.modules, tenant, DIALOG_ID)
        emit({"type": "control", "name": "rerank_before", "result": before, "record": recorder.take()})
    loop = asyncio.new_event_loop()

    def run_one(spec):
        if not paid:
            stub_control(config["stub_port"], spec["control"])
        recorder.begin(spec["label"])
        events = []
        emit({"type": "turn_start", "label": spec["label"], "at": time.time()})
        started = time.monotonic()
        outcome = {"type": "turn", "label": spec["label"], "case_id": spec["case_id"], "stream": spec["stream"]}
        try:
            with ca.bound(spec["token"], spec["tenant_ids"], spec["kbs"]):
                result = loop.run_until_complete(asyncio.wait_for(
                    ca.run_turn(worker.modules, spec["turn"], events.append), TURN_SECONDS))
            outcome.update(ok=True, data=result["data"], persist=result["persist"],
                           rerank_fallback=result["rerank_fallback"])
        except ca.TurnError as error:
            outcome.update(ok=False, phase=error.phase, error=type(error.error).__name__,
                           error_text=str(error.error)[:2000], persist=error.persist)
        except ca.SetupAnswer as error:
            # The route's own setup answer ("Chat not found!"), not an exception of the route.
            outcome.update(ok=False, phase="setup", error="SetupAnswer", error_text=json.dumps(error.body)[:2000],
                           persist=None)
        except (asyncio.TimeoutError, TimeoutError):
            outcome.update(ok=False, boundary="turn_deadline")
        except SideEffectDenied as error:
            outcome.update(ok=False, boundary=str(error))
        except BaseException as error:
            if type(error).__name__ == "GatewayRefused":
                outcome.update(ok=False, boundary="GatewayRefused:" + str(error))
            elif isinstance(error, Exception):
                outcome.update(ok=False, **failure_fields(error, traceback.format_exc(), redact))
            else:
                raise
        outcome.update(seconds=round(time.monotonic() - started, 3), events=events, record=recorder.take())
        return outcome
    outcomes = turn_loop(config["turns"], run_one, paid, before.get("ok"), emit, config["token_budget"])

    def rerank_after():
        recorder.begin("control:rerank_after")
        with ca.bound(config["turns"][0]["token"], config["turns"][0]["tenant_ids"], config["turns"][0]["kbs"]):
            return {"result": rerank_control(worker.modules, tenant, DIALOG_ID), "record": recorder.take()}
    emit(post_control(outcomes, rerank_after))
    emit({"type": "done", "redactions": redact.count})
    return 0


# ---------------------------------------------------------------- egress probes (item 4; the driver process)
def egress_targets(mode="stub"):
    """(expected reachable, expected refused) host:port pairs: the worker's two model endpoints, and W1's set. In paid
    mode the paid route is expected reachable (a TCP connect to the forwarder: no TLS, no request, no spend)."""
    paid = mode == "paid"
    block = ([] if paid else list(PAID_ROUTE)) + [(ip, port) for ip in W1_PRODUCTION_IPS for port in PRODUCTION_PORTS]
    block += [(gateway, port) for gateway in W1_GATEWAYS for port in W1_HOST_PORTS] + list(FIXED_BLOCK)
    return list(MODEL_ENDPOINTS) + (list(PAID_ROUTE) if paid else []), block


def probe(name, connect=socket.create_connection, timeout=2, workers=32, mode="stub"):
    """TCP connect only, no bytes (as harness/egress_probe.py); every target's state, wanted state and error class."""
    from concurrent.futures import ThreadPoolExecutor
    expect, block = egress_targets(mode)

    def one(target):
        host, port = target
        try:
            connect((host, port), timeout=timeout).close()
            state, error = "REACHABLE", None
        except OSError as failure:
            state, error = "blocked", type(failure).__name__
        return {"target": "%s:%d" % target, "want": "REACHABLE" if target in expect else "blocked", "state": state,
                "error": error}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, expect + block))
    return {"type": "probe", "name": name, "at": time.time(), "results": results}


def probe_failures(records, names=PROBES):
    """Each probe set must be present, with every target in its wanted state (W1's set refused, the model endpoints
    reached; the paid route refused in stub mode, reached in paid mode)."""
    failures = []
    probes = {record["name"]: record for record in records if record.get("type") == "probe"}
    for name in names:
        if name not in probes:
            failures.append("probe %s missing" % name)
            continue
        for result in probes[name]["results"]:
            if result["state"] != result["want"]:
                failures.append("probe %s: %s %s (wanted %s)" % (name, result["target"], result["state"],
                                                                 result["want"]))
    return failures


# ---------------------------------------------------------------- pass criteria (item 8)
def statement_tables(sql):
    return sorted({name.lower() for name in TABLE.findall(sql)})


def classify_statement(sql):
    """(verdict, tables): "select" inside W0 §0.1's tables, "finding" for a SELECT outside them, "write" else."""
    head = sql.lstrip().split(None, 1)[0].upper() if sql.strip() else ""
    tables = statement_tables(sql)
    if head != "SELECT":
        return "write", tables
    return ("select" if set(tables) <= VERDICT_TABLES else "finding"), tables


def citations(text):
    return [int(n) for n in CITATION.findall(text or "")]


def final_payload(turn):
    """The final answer payload of a turn: the non-stream data, or the last final stream event. An event
    without a "final" key is final, as the fork reads it (`conversation_service.structure_answer`)."""
    if not turn.get("stream"):
        return turn.get("data")
    finals = [event for event in turn.get("events") or [] if isinstance(event, dict) and event.get("final", True)]
    return finals[-1] if finals else None


def evaluate_turn(turn, stub_rows, store_log):
    """The step-0 pass criteria of one turn (w2a_design.md item 8): (passed, failures, findings, coverage)."""
    failures, findings = [], []
    record = turn.get("record") or {}
    if not turn.get("ok"):
        failures.append("turn failed: %s" % (turn.get("boundary") or "%s %s" % (turn.get("error"), turn.get("phase", ""))))
    misses = [row for row in stub_rows if row["row"] == "MISS"]
    if misses:
        failures.append("%d stub MISS" % len(misses))
    for warning in record.get("warnings") or []:
        for file, message in GAP_MESSAGES:
            if warning["file"] == file and warning["message"].startswith(message):
                failures.append("grounding gap or fallback: %s:%d %s" % (file, warning["line"], message))
    sites = [call["site"] for call in record.get("calls") or []]
    if "G1" in sites and "G2" in sites[sites.index("G1"):]:
        failures.append("single-call grounding (G2) after batched grounding (G1)")
    final = final_payload(turn)
    reference = (final or {}).get("reference") if isinstance(final, dict) else None
    if not isinstance(reference, dict):
        failures.append("no final reference")
        reference = {}
    verdict = reference.get("faithfulness_verdict")
    if not isinstance(verdict, dict):
        failures.append("faithfulness_verdict missing")
    elif verdict.get("skipped") or not verdict.get("passed"):
        failures.append("faithfulness_verdict not OK: skipped=%s passed=%s" % (verdict.get("skipped"), verdict.get("passed")))
    cited = citations((final or {}).get("answer") if isinstance(final, dict) else "")
    chunks = reference.get("chunks") or []
    if not cited:
        failures.append("final answer has no [ID:n] citation")
    elif any(n >= len(chunks) for n in cited):
        failures.append("citations %s outside the reference's %d chunks" % (sorted(set(cited)), len(chunks)))
    for code in BOUNDARY_CODES:
        if code in json.dumps(turn.get("boundary") or "") or any(code in w["message"] for w in record.get("warnings") or []
                                                                if w["level"] in ("ERROR", "CRITICAL")):
            failures.append("boundary event %s" % code)
    if turn.get("rerank_fallback"):
        failures.append("RC-21 rerank fallback %s" % turn["rerank_fallback"])
    for entry in record.get("sql") or []:
        kind, tables = classify_statement(entry["sql"])
        if kind == "write":
            failures.append("non-SELECT statement: %s" % entry["sql"][:200])
        elif kind == "finding":
            findings.append("statement outside W0 §0.1: tables %s: %s" % (tables, entry["sql"][:300]))
    for entry in store_log:
        if entry.get("route") == "documents_exists":
            findings.append("/documents/exists request (%d ids)" % entry.get("ids", 0))
        if entry.get("status") == 403:
            failures.append("stand-in refusal %s %s" % (entry.get("method"), entry.get("path")))
    reach = record.get("reach") or {}
    coverage = {"S31": "covered" if reach.get("S31 OutlineCatalog.get") else "not covered (W2b/W2c pin)",
                "S33": "covered" if reach.get("S33 get_flatted_meta_by_kbs") else "not covered (W2b/W2c pin)",
                "vector_hydration_residual": "reached" if reach.get("residual fetch_chunk_vectors") else "not reached"}
    return not failures, failures, findings, coverage


def paid_measurements(turn):
    """C1-C4 of one paid turn (paid_design.md §2.6): counts by site, row and client, response ids, attempts, tokens."""
    record = turn.get("record") or {}
    responses = record.get("responses") or []

    def tally(items, key):
        out = {}
        for item in items:
            out[str(item.get(key))] = out.get(str(item.get(key)), 0) + 1
        return out
    tokens = {key: sum((r.get("usage") or {}).get(key, 0) for r in responses)
              for key in ("prompt_tokens", "completion_tokens", "total_tokens")}
    return {"chat_calls": len(record.get("calls") or []), "sites": tally(record.get("calls") or [], "site"),
            "responses": len(responses), "response_ids": sum(1 for r in responses if r.get("id")),
            "rows": tally(responses, "row"), "clients": tally(responses, "client"),
            "attempts": len(record.get("attempts") or []), "tokens": tokens,
            "cancelled": len(cancelled_estimates(record)),
            "tokens_estimated": sum(estimate for _, estimate in cancelled_estimates(record)),
            "provider_errors": record.get("provider_errors") or [], "seconds": turn.get("seconds")}


def evaluate_paid(turn, store_log):
    """One paid turn (paid_design.md §2.6): (passed, failures, findings, measurements). Failures invalidate the
    measurement; findings are reported, including the answer-quality criteria a real model may legitimately miss."""
    failures, findings = [], []
    record = turn.get("record") or {}
    measured = paid_measurements(turn)
    if not turn.get("ok"):
        failures.append("turn failed: %s" % (turn.get("boundary") or "%s %s" % (turn.get("error"), turn.get("phase", ""))))
    for code in BOUNDARY_CODES:
        if code in json.dumps(turn.get("boundary") or "") or any(code in w["message"] for w in record.get("warnings") or []
                                                                if w["level"] in ("ERROR", "CRITICAL")):
            failures.append("boundary event %s" % code)
    for error in measured["provider_errors"]:
        failures.append("provider error %s (%s)" % (error["error"], error["method"]))
    for response in record.get("responses") or []:
        if response.get("empty") or response.get("error_body"):
            failures.append("empty or error-body response %s (%s)" % (response.get("id"), response.get("row")))
        if response.get("usage_missing"):
            failures.append("response without usage %s (%s)" % (response.get("id"), response.get("row")))
    if turn.get("rerank_fallback"):
        failures.append("RC-21 rerank fallback %s" % turn["rerank_fallback"])
    for entry in record.get("sql") or []:
        kind, tables = classify_statement(entry["sql"])
        if kind == "write":
            failures.append("non-SELECT statement: %s" % entry["sql"][:200])
        elif kind == "finding":
            findings.append("statement outside W0 §0.1: tables %s: %s" % (tables, entry["sql"][:300]))
    for entry in store_log:
        if entry.get("route") == "documents_exists":
            findings.append("/documents/exists request (%d ids)" % entry.get("ids", 0))
        if entry.get("status") == 403:
            failures.append("stand-in refusal %s %s" % (entry.get("method"), entry.get("path")))
    responses = record.get("responses") or []
    if measured["attempts"] > measured["response_ids"]:
        findings.append("%d HTTP attempts to the chat endpoint without a response id" % (
            measured["attempts"] - measured["response_ids"]))
    if measured["chat_calls"] != measured["responses"]:
        findings.append("chat calls %d != chat-completions calls %d" % (measured["chat_calls"], measured["responses"]))
    for response in responses:
        if response.get("stream"):
            findings.append("streaming chat-completions result (no id recorded)")
        elif response.get("error") == "CancelledError":
            pass  # listed with its estimate below
        elif response.get("error"):
            findings.append("chat-completions error %s status %s" % (response["error"], response.get("status")))
        elif not response.get("id"):
            findings.append("chat-completions result without an id: %s" % response.get("type"))
        if response.get("row") == "MISS":
            findings.append("request matched no chat_calls.md row (%s)" % response.get("site"))
        if response.get("recorder_error"):
            findings.append("response recorder error %s" % response["recorder_error"])
    prompt = max([(r.get("usage") or {}).get("prompt_tokens", 0) for r in responses] or [0])
    for response, estimate in cancelled_estimates(record):
        findings.append("%s: cancelled %s call (%s), estimated %d tokens (largest prompt %d + cap %s)" % (
            "grounding timeout" if response.get("row") == "G" else "cancelled call", response.get("row"),
            response.get("site"), estimate, prompt, response.get("cap")))
    for warning in record.get("warnings") or []:
        for file, message in GAP_MESSAGES:
            if warning["file"] == file and warning["message"].startswith(message):
                findings.append("grounding gap or fallback: %s:%d %s" % (file, warning["line"], message))
    sites = [call["site"] for call in record.get("calls") or []]
    if "G1" in sites and "G2" in sites[sites.index("G1"):]:
        findings.append("single-call grounding (G2) after batched grounding (G1)")
    final = final_payload(turn)
    reference = (final or {}).get("reference") if isinstance(final, dict) else None
    reference = reference if isinstance(reference, dict) else {}
    verdict = reference.get("faithfulness_verdict")
    if not isinstance(verdict, dict):
        findings.append("faithfulness_verdict missing")
    elif verdict.get("skipped") or not verdict.get("passed"):
        findings.append("faithfulness_verdict not OK: skipped=%s passed=%s" % (verdict.get("skipped"), verdict.get("passed")))
    answer = (final or {}).get("answer") if isinstance(final, dict) else ""
    if turn.get("ok") and not (answer or "").strip():
        failures.append("empty final answer")
    cited = citations(answer)
    chunks = reference.get("chunks") or []
    if not cited:
        findings.append("final answer has no [ID:n] citation")
    elif any(n >= len(chunks) for n in cited):
        findings.append("citations %s outside the reference's %d chunks" % (sorted(set(cited)), len(chunks)))
    return not failures, failures, findings, measured


def step1_gate(turns, failures):
    """The step-1 gate (paid_design.md §3): (verdict, reasons). `turns` = the run's turn records, `failures` = every
    run-level and turn-level failure."""
    reasons = list(failures)
    if [t["label"] for t in turns] != [STEP1_CASE]:
        return "FAIL", reasons + ["step 1 runs exactly the %s stream turn" % STEP1_CASE]
    m = paid_measurements(turns[0])
    if not (m["response_ids"] == m["chat_calls"] == m["attempts"] == m["responses"]):
        reasons.append("response ids %d, chat calls %d, chat-completions calls %d, HTTP attempts %d differ" % (
            m["response_ids"], m["chat_calls"], m["responses"], m["attempts"]))
    rows = m["rows"]
    if set(rows) - {"G", "A1", "F1", "S1"}:
        reasons.append("rows outside G/A1/F1/S1: %s" % sorted(set(rows) - {"G", "A1", "F1", "S1"}))
    if rows.get("A1", 0) != 1 or rows.get("F1", 0) != 1 or rows.get("S1", 0) > 1:
        reasons.append("A1 %d, F1 %d, S1 %d (want 1, 1, at most 1)" % (rows.get("A1", 0), rows.get("F1", 0),
                                                                     rows.get("S1", 0)))
    if not STEP1_G[0] <= rows.get("G", 0) <= STEP1_G[1]:
        reasons.append("G %d outside %d-%d" % (rows.get("G", 0), *STEP1_G))
    if not STEP1_TOTAL[0] <= m["responses"] <= STEP1_TOTAL[1]:
        reasons.append("total %d outside %d-%d" % (m["responses"], *STEP1_TOTAL))
    projection = m["tokens"]["total_tokens"] * PLANNED_TURNS
    if not m["tokens"]["total_tokens"] or projection > STEP1_TOKEN_PROJECTION:
        reasons.append("token projection %d (turn %d x %d) not within 1-%d" % (
            projection, m["tokens"]["total_tokens"], PLANNED_TURNS, STEP1_TOKEN_PROJECTION))
    return ("FAIL" if reasons else "PASS"), reasons


def production_shape(case):
    """D3's structural comparison: the production answer's length and citations, its reference's chunk count."""
    answer = (case.get("production_answer") or {}).get("content") or ""
    return {"answer_chars": len(answer), "citations": len(set(citations(answer))),
            "reference_chunks": len((case.get("production_reference") or {}).get("chunks") or [])}


# ---------------------------------------------------------------- the driver
def rss_of(pid):
    values = {}
    try:
        for line in Path("/proc/%d/status" % pid).read_text().splitlines():
            if line.startswith(("VmRSS:", "VmHWM:")):
                key, value = line.split(":", 1)
                values[key] = int(value.split()[0]) // 1024
    except OSError:
        pass
    return values


def http_json(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read())


def wait_for(url, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return
        except OSError:
            time.sleep(0.2)
    raise SystemExit("not ready: " + url)


def copy_redacted(source, sink, redact):
    """Copy a byte stream line by line through the redaction, so a key is never split across two reads before it is
    replaced (paid_design.md §2.7)."""
    for line in iter(source.readline, b""):
        sink.write(redact.text(line.decode("utf-8", "replace")).encode("utf-8"))
        sink.flush()


def write_evidence(out, name, lines):
    path = Path(out) / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def run(args):
    # The evidence directories stay group-writable for the host user (the container runs as 0:1000).
    os.umask(0o002)
    paid = args.mode == "paid"
    out = Path(args.out)
    cases, cases_sha = load_cases(args.cases)
    only = tuple(args.only.split(",")) if args.only else None
    if paid and args.token_budget <= 0:
        raise SystemExit("--token-budget must be positive in paid mode")
    turns_check = turns_of(cases, [], tuple(args.non_stream.split(",")) if args.non_stream else (), only)
    if not turns_check:
        raise SystemExit("no turn selected")
    out.mkdir(parents=True, exist_ok=True)
    password = read_secret(DB_PASSWORD_FILE)
    go_statements = []
    connection = db_connect(password)
    try:
        kbs, dialog_columns, tcm_base = go_rows(connection, go_statements)
    finally:
        connection.close()
    chat_endpoint = paid_endpoint(tcm_base) if paid else ("127.0.0.1", STUB_PORT)
    turns = turns_of(cases, kbs, tuple(args.non_stream.split(",")) if args.non_stream else (), only)
    for spec in turns:
        spec["turn"]["dialog_columns"] = dialog_columns
    prefix = "paid_" if paid else "step0_"
    # Before the first turn: the worker does not exist yet.
    records = [probe("egress_before", mode=args.mode)]
    if paid and probe_failures(records, ("egress_before",)):
        # Preflight (paid_design.md §2.9 a): no worker, so no paid call, without the wanted egress state.
        return report(out, records, [], [], [], None, {"preflight": "egress_before"}, cases_sha, go_statements,
                      turns, args.mode, {case["case_id"]: production_shape(case) for case in cases})
    python = sys.executable
    children = []
    standin_log = open(out / "standin.log", "wb")
    standin = subprocess.Popen([python, "-B", str(Path(__file__).resolve()), "standin", "--port", str(STANDIN_PORT)],
                               stdout=standin_log, stderr=standin_log)
    children.append(standin)
    if not paid:
        stub_log = open(out / "stub.log", "wb")
        stub = subprocess.Popen([python, "-B", str(HERE / "answer_stub.py"), "--port", str(STUB_PORT)],
                                stdout=stub_log, stderr=stub_log)
        children.append(stub)
    redact = Redactor()
    try:
        wait_for("http://127.0.0.1:%d/log" % STANDIN_PORT)
        if not paid:
            wait_for("http://127.0.0.1:%d/health" % STUB_PORT)
        stub_url = "http://127.0.0.1:%d/v1" % STUB_PORT
        allow = [["127.0.0.1", STANDIN_PORT], list(chat_endpoint)] + [list(pair) for pair in MODEL_ENDPOINTS]
        config = {"start": {"gateway_url": "http://127.0.0.1:%d" % STANDIN_PORT, "allow": allow,
                            "settings": {"qdrant": QDRANT_SETTINGS}, "database": DATABASE},
                  "mode": args.mode, "chat_endpoint": list(chat_endpoint), "tcm_base": tcm_base,
                  "token_budget": args.token_budget,
                  "stub_url": None if paid else stub_url, "stub_port": None if paid else STUB_PORT, "turns": turns}
        # The worker's stderr is a pipe copied here by the (unlimited) driver: isolate() caps the worker's file size
        # (RLIMIT_FSIZE), and 13 turns of the fork's INFO log could pass it if the worker wrote the file itself.
        worker = subprocess.Popen([python, "-B", str(Path(__file__).resolve()), "worker"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/sidecar",
                                  env={"PATH": "/usr/bin:/bin", "S3B_DIALOG": DIALOG_ID, "S3B_CHAT_INSTANCE": TCM_CHAT_INSTANCE})
        children.append(worker)
        assert worker.stdin is not None and worker.stdout is not None and worker.stderr is not None
        worker_err = worker.stderr

        def copy_stderr():
            with open(out / "worker_stderr.log", "wb") as sink:
                copy_redacted(worker_err, sink, redact)
        copier = threading.Thread(target=copy_stderr, daemon=True)
        copier.start()
        worker.stdin.write(json.dumps(config).encode())
        worker.stdin.close()
        samples, state = [], {"turn_started": time.monotonic(), "label": "startup"}
        stop = threading.Event()

        def sample():
            while not stop.is_set():
                values = rss_of(worker.pid)
                if values:
                    samples.append({"t": round(time.time(), 1), "label": state["label"], **values})
                if time.monotonic() - state["turn_started"] > TURN_SECONDS + BACKSTOP_MARGIN:
                    state["killed"] = state["label"]
                    worker.kill()
                    return
                stop.wait(1.0)
        sampler = threading.Thread(target=sample, daemon=True)
        sampler.start()
        raw = open(out / (prefix + "records.txt"), "wb")
        for line in worker.stdout:
            # Kept as received, so the evidence survives a failure of the evaluation below.
            raw.write(line)
            raw.flush()
            try:
                record = json.loads(line)
            except ValueError:
                # A truncated last line (worker killed mid-write): kept in the raw file; the report still runs.
                records.append({"type": "unreadable", "bytes": len(line)})
                continue
            records.append(record)
            if record["type"] == "turn_start":
                state.update(turn_started=time.monotonic(), label=record["label"])
            elif record["type"] == "turn":
                state.update(turn_started=time.monotonic(), label="between:" + record["label"])
        raw.close()
        code = worker.wait()
        # After the last turn (also after a boundary stop: connect only, no request).
        records.append(probe("egress_after", mode=args.mode))
        stop.set()
        sampler.join(timeout=5)
        copier.join(timeout=10)
        stub_records = [] if paid else http_json("http://127.0.0.1:%d/records" % STUB_PORT)
        store_log = http_json("http://127.0.0.1:%d/log" % STANDIN_PORT)
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
    state["stderr_redactions"] = redact.count
    return report(out, records, samples, stub_records, store_log, code, state, cases_sha, go_statements, turns,
                  args.mode, {case["case_id"]: production_shape(case) for case in cases})


def report(out, records, samples, stub_records, store_log, code, state, cases_sha, go_statements, turns, mode="stub",
           production=None):
    paid = mode == "paid"
    prefix = "paid_" if paid else "step0_"
    redact = Redactor()
    records, store_log, stub_records = redact(records), redact(store_log), redact(stub_records)
    ready = next((r for r in records if r["type"] == "ready"), None)
    results = [r for r in records if r["type"] == "turn"]
    tokens = {spec["token"]: spec["label"] for spec in turns}
    title = "# W2a paid run evidence" if paid else "# W2a step 0 (free stub run) evidence"
    summary = [title, "", "mode: %s" % mode, "cases.json sha256: %s" % cases_sha, "worker exit: %s" % code,
               "backstop kill: %s" % state.get("killed"), "turns run: %d of %d" % (len(results), len(turns)),
               "harness (Go-role) statements: %s" % json.dumps(go_statements)]
    run_failures = []
    if state.get("preflight"):
        run_failures.append("preflight %s failed: no worker started" % state["preflight"])
    if ready:
        summary += ["import seconds: %s" % ready["import_seconds"], "provenance: %s" % json.dumps(ready["provenance"]),
                    "masked: %s" % json.dumps(ready["masked"], sort_keys=True),
                    "loader statements: %s" % json.dumps(ready["loader_sql"])]
    controls = [r for r in records if r["type"] == "control"]
    for control in controls:
        summary.append("control %s: %s" % (control["name"], json.dumps(control["result"])))
    for stop in (r for r in records if r["type"] == "stop"):
        summary.append("stop: %s" % json.dumps(stop))
    probes = [r for r in records if r["type"] == "probe"]
    failed_probes = probe_failures(records)
    for record in probes:
        summary.append("probe %s: %d targets, %d not in their wanted state" % (
            record["name"], len(record["results"]), sum(1 for r in record["results"] if r["state"] != r["want"])))
    summary += ["probe failure: %s" % failure for failure in failed_probes]
    run_failures += failed_probes
    done = next((r for r in records if r["type"] == "done"), {})
    summary.append("redactions: worker records %s, worker stderr %s, driver %s" % (
        done.get("redactions"), state.get("stderr_redactions"), "pending"))
    summary.append("worker peak VmHWM MiB: %d" % max([s.get("VmHWM", 0) for s in samples] or [0]))
    if paid:
        summary += ["", "| turn | pass | seconds | chat calls | responses (ids) | attempts | rows | clients | tokens "
                    "(prompt/completion/total) | peak RSS MiB | failures | findings | lab vs production shape |",
                    "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    else:
        summary += ["", "| turn | pass | seconds | chat calls | sites | attempts | image-refusal checks | peak RSS MiB |"
                    " failures | coverage |", "|---|---|---|---|---|---|---|---|---|---|"]
    # Every turn ran, the worker ended cleanly, the positive rerank control answered before and after, and both egress
    # probe sets found every target in its wanted state (item 4).
    if not (results and len(results) == len(turns)):
        run_failures.append("turns run %d of %d" % (len(results), len(turns)))
    if code != 0:
        run_failures.append("worker exit %s" % code)
    if len(controls) != 2 or not all(control["result"].get("ok") for control in controls):
        run_failures.append("rerank controls not both ok")
    all_pass = not run_failures
    calls_lines, sql_lines, store_lines, turn_lines, response_lines = [], [], [], [], []
    turn_failures = []
    totals = {"responses": 0, "attempts": 0, "total_tokens": 0, "estimated_tokens": 0}
    for turn in results:
        label = turn["label"]
        rows = [r for r in stub_records if r.get("case_id") == label]
        store = [e for e in store_log if tokens.get(e.get("token")) == label]
        record = turn.get("record") or {}
        peak = max([s.get("VmRSS", 0) for s in samples if s["label"] == label] or [0])
        final = final_payload(turn)
        reference = ((final or {}).get("reference") or {}) if isinstance(final, dict) else {}
        answer = (final or {}).get("answer") if isinstance(final, dict) else None
        if paid:
            passed, failures, findings, measured = evaluate_paid(turn, store)
            lab_shape = {"answer_chars": len(answer or ""), "citations": len(set(citations(answer))),
                         "reference_chunks": len(reference.get("chunks") or [])}
            shapes = {"lab": lab_shape, "production": (production or {}).get(turn["case_id"])}
            totals["responses"] += measured["responses"]
            totals["attempts"] += measured["attempts"]
            totals["total_tokens"] += measured["tokens"]["total_tokens"]
            totals["estimated_tokens"] += measured["tokens_estimated"]
            summary.append("| %s | %s | %s | %d | %d (%d) | %d | %s | %s | %s | %d | %s | %s | %s |" % (
                label, "PASS" if passed else "FAIL", turn.get("seconds"), measured["chat_calls"],
                measured["responses"], measured["response_ids"], measured["attempts"],
                json.dumps(measured["rows"], sort_keys=True), json.dumps(measured["clients"], sort_keys=True),
                "%d/%d/%d%s" % (measured["tokens"]["prompt_tokens"], measured["tokens"]["completion_tokens"],
                                measured["tokens"]["total_tokens"],
                                " + %d estimated" % measured["tokens_estimated"] if measured["cancelled"] else ""),
                peak,
                "; ".join(failures) or "-", "; ".join(findings) or "-", json.dumps(shapes, sort_keys=True)))
            coverage = None
        else:
            passed, failures, findings, coverage = evaluate_turn(turn, rows, store)
            sites = {}
            for call in record.get("calls") or []:
                sites[call["site"]] = sites.get(call["site"], 0) + 1
            summary.append("| %s | %s | %s | %d | %s | %d | %d | %d | %s | %s |" % (
                label, "PASS" if passed else "FAIL", turn.get("seconds"), len(record.get("calls") or []),
                json.dumps(sites, sort_keys=True), len(record.get("attempts") or []),
                record.get("image_refusal_checks") or 0, peak,
                "; ".join(failures) or "-", json.dumps(coverage, sort_keys=True)))
        all_pass = all_pass and passed
        turn_failures += ["%s: %s" % (label, failure) for failure in failures]
        response_ids = ([r.get("id") for r in record.get("responses") or []] if paid
                        else ["w2a-step0-%d" % r["seq"] for r in rows])
        turn_lines.append(json.dumps({"label": label, "ok": turn.get("ok"), "error": turn.get("error"),
                                      "error_text": turn.get("error_text"), "phase": turn.get("phase"),
                                      "boundary": turn.get("boundary"), "events": len(turn.get("events") or []),
                                      "answer": answer,
                                      "faithfulness_verdict": reference.get("faithfulness_verdict"),
                                      "reference_chunks": len(reference.get("chunks") or []) if final else None,
                                      "http": record.get("http"),
                                      "image_refusal_checks": record.get("image_refusal_checks"), "stub_rows": [r["row"] for r in rows],
                                      "response_ids": response_ids, "provider_errors": record.get("provider_errors"),
                                      "findings": findings, "failures": failures, "warnings": record.get("warnings"),
                                      "reach": record.get("reach"), "coverage": coverage, "trace": turn.get("trace")},
                                     ensure_ascii=False))
        for call in record.get("calls") or []:
            calls_lines.append(json.dumps(dict(call, label=label), ensure_ascii=False))
        for response in record.get("responses") or []:
            response_lines.append(json.dumps(dict(response, label=label), ensure_ascii=False))
        for entry in record.get("sql") or []:
            kind, tables = classify_statement(entry["sql"])
            sql_lines.append(json.dumps({"label": label, "verdict": kind, "tables": tables, **entry}, ensure_ascii=False))
        for entry in store:
            store_lines.append(json.dumps(dict(entry, label=label), ensure_ascii=False))
    summary += ["", "run failures: %s" % (json.dumps(run_failures) if run_failures else "-")]
    if paid:
        summary.append("totals: chat-completions calls %d, HTTP attempts %d, total tokens %d (measured %d, estimated %d "
                       "for cancelled calls)" % (totals["responses"], totals["attempts"],
                                                 totals["total_tokens"] + totals["estimated_tokens"],
                                                 totals["total_tokens"], totals["estimated_tokens"]))
        if [t["case_id"] for t in turns] == [STEP1_CASE]:
            verdict, reasons = step1_gate(results, run_failures + turn_failures)
            summary.append("step1_gate: %s%s" % (verdict, (" — " + "; ".join(reasons)) if reasons else ""))
    summary += ["", "result: %s" % ("PASS" if all_pass else "FAIL")]
    summary[summary.index(next(line for line in summary if line.startswith("redactions: ")))] = \
        "redactions: worker records %s, worker stderr %s, driver %d" % (
            done.get("redactions"), state.get("stderr_redactions"), redact.count)
    write_evidence(out, prefix + "summary.txt", summary)
    write_evidence(out, prefix + "turns.txt", turn_lines)
    write_evidence(out, prefix + "chat_calls.txt", calls_lines)
    write_evidence(out, prefix + "responses.txt", response_lines)
    write_evidence(out, prefix + "sql.txt", sql_lines)
    write_evidence(out, prefix + "store.txt", store_lines + [json.dumps(dict(e, label=tokens.get(e.get("token"))))
                                                           for e in store_log if e.get("token") not in tokens])
    if not paid:
        write_evidence(out, prefix + "stub.txt", [json.dumps(r) for r in stub_records])
    write_evidence(out, prefix + "rss.txt", [json.dumps(s) for s in samples])
    write_evidence(out, prefix + "probes.txt", [json.dumps(dict(r, name=p["name"])) for p in probes for r in p["results"]])
    print("\n".join(summary))
    return 0 if all_pass else 1


def main(argv=None):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--cases", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--non-stream", default=",".join(NON_STREAM_CASES))
    r.add_argument("--only", default="", help="comma-separated stream case ids (default: every case)")
    r.add_argument("--mode", choices=("stub", "paid"), default="stub")
    r.add_argument("--token-budget", type=int, default=TOKEN_BUDGET,
                   help="paid mode: no further turn once the run's total tokens reach this (D15)")
    s = sub.add_parser("standin")
    s.add_argument("--port", type=int, default=STANDIN_PORT)
    sub.add_parser("worker")
    args = parser.parse_args(argv)
    if args.cmd == "run":
        return run(args)
    if args.cmd == "standin":
        serve_standin(args.port)
        return 0
    return worker_main()


if __name__ == "__main__":
    sys.exit(main())
