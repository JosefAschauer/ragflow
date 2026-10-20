"""W2a step 0: the free stub run of answer mode over the recorded TCM cases (no paid call by topology).

Design: docs/develop/audits/vision_critical_path_20261018/w2a_design.md, "Step 0 harness" items 3-6 and 8 (the
stub is item 1/7, harness/answer_stub.py; the container is item 4, docker/compose.w2a-step0.yml). Inputs: w2a/cases.json.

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
           61st HTTP attempt to the chat endpoint of a turn, or 600 s, stop the turn with
           SideEffectDenied("paid_call_cap") / ("turn_deadline"); the deadline is checked on every chat call and every
           httpx request, the gateway reads included), and canonical_query.current() bound per turn.
  The driver also runs the item-4 egress probes (TCP connect only) before the worker starts and after it ends.

  /lab-python/bin/python -B /sidecar/harness/w2a_step0.py run --cases /w2a/cases.json --out /w2a-out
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

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
DIALOG_ID = "7e44d1a33d9411f1b9f73b0066ccd637"
TCM_CHAT_INSTANCE = "1f41ff0e697b11f190e0b17ae5dafc2e"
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
# w2a_design.md "Run order and spend gate" step 3.
CALL_CAP = 40
ATTEMPT_CAP = 60
TURN_SECONDS = 600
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


def turns_of(cases, kbs, non_stream=NON_STREAM_CASES):
    out = [build_turn(case, kbs, True) for case in cases]
    by_id = {case["case_id"]: case for case in cases}
    out += [build_turn(by_id[name], kbs, False) for name in non_stream if name in by_id]
    return out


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
    knowledgebase columns plus fork_dataset_profile.parser_config) and the TCM chat instance's base URL."""
    def select(sql, params):
        statements.append(sql)
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()
    (kb_json,), = select("SELECT kb_ids FROM dialog WHERE id = %s", (DIALOG_ID,))
    kb_ids = sorted(json.loads(kb_json))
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
    return kbs, base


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
        if "ragflow_doc_meta_" in path:
            # The serialized request set W2c pins S26/S27 from (W0 §2.5, §2.6).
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
    """Per-turn counters; the 41st chat call, the 61st HTTP attempt or 600 s stop the turn."""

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
    """The worker's per-turn evidence: chat calls (with stacks), HTTP attempts to the chat endpoint, SQL statements,
    WARNING records, boundary events and reach flags (S31, S33, the vector hydration residual)."""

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
            self.refusals = 0

    def chat_call(self, method, stack):
        with self.lock:
            entry = {"n": len(self.calls) + 1, "method": method, "site": call_site(stack), "stack": stack,
                     "at": time.time()}
            self.calls.append(entry)
            self.caps.call()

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
                    "warnings": self.warnings, "reach": self.reach, "image_refusal_checks": self.refusals}


def endpoint_of(url):
    """(host, port) of an httpx URL, the scheme's default port filled in."""
    return url.host, url.port or DEFAULT_PORTS.get(url.scheme)


def install_recorders(modules, recorder):
    """Wrap, never replace: the chat-call methods of LLMBundle, its image-refusal check, httpx
    Client._send_single_request and AsyncClient._send_single_request (one call per request and per redirect hop,
    whatever the transport; the OpenAI SDK, qdrant_client's REST client and the gateway reads all send through them),
    the reach points."""
    import functools
    import inspect
    import logging
    import httpx

    bundle = modules["llm_service"].LLMBundle
    for name in CHAT_METHODS:
        original = getattr(bundle, name)
        if inspect.isasyncgenfunction(original):
            def wrap_gen(original=original, name=name):
                @functools.wraps(original)
                async def generator(self, *args, **kwargs):
                    stack = vendor_stack(recorder.vendor)
                    recorder.chat_call(name, stack)
                    async for item in original(self, *args, **kwargs):
                        yield item
                return generator
            setattr(bundle, name, wrap_gen())
        elif inspect.iscoroutinefunction(original):
            def wrap_coro(original=original, name=name):
                @functools.wraps(original)
                async def coroutine(self, *args, **kwargs):
                    recorder.chat_call(name, vendor_stack(recorder.vendor))
                    return await original(self, *args, **kwargs)
                return coroutine
            setattr(bundle, name, wrap_coro())
        else:
            def wrap_sync(original=original, name=name):
                @functools.wraps(original)
                def method(self, *args, **kwargs):
                    recorder.chat_call(name, vendor_stack(recorder.vendor))
                    return original(self, *args, **kwargs)
                return method
            setattr(bundle, name, wrap_sync())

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

    def emit(record):
        os.write(out_fd, (json.dumps(record, ensure_ascii=False, default=str) + "\n").encode("utf-8"))

    sys.path.insert(0, str(SIDECAR))
    import logging
    from canonical import SideEffectDenied
    from canonical_bootstrap import allow_database, allow_endpoint, arm_input_deadline, executed, isolate
    arm_input_deadline()
    config = json.loads(sys.stdin.buffer.read())
    isolate("answer")
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for host, port in config["start"]["allow"]:
        allow_endpoint(host, port)
    allow_database(config["start"]["database"]["host"], config["start"]["database"]["port"])
    import canonical_answer as ca
    from lab_imports import VENDOR
    stub = ("127.0.0.1", config["stub_port"])
    recorder = Recorder(VENDOR.resolve(), stub, SideEffectDenied)
    began = time.monotonic()
    worker = ca.AnswerWorker(config["start"], rewrite=ca.stub_rewrite(config["tcm_base"], config["stub_url"]),
                             sql_observer=recorder.statement)
    install_recorders(worker.modules, recorder)
    tenant = config["turns"][0]["tenant_ids"][0]
    loader = recorder.take()
    emit({"type": "ready", "import_seconds": round(time.monotonic() - began, 3), "masked": worker.modules["masked"],
          "provenance": worker.modules["provenance"], "loader_sql": loader["sql"], "executed": executed()})
    recorder.begin("control:rerank_before")
    with ca.bound(config["turns"][0]["token"], config["turns"][0]["tenant_ids"], config["turns"][0]["kbs"]):
        emit({"type": "control", "name": "rerank_before", "result": rerank_control(worker.modules, tenant, DIALOG_ID),
              "record": recorder.take()})
    loop = asyncio.new_event_loop()
    outcomes = []
    for spec in config["turns"]:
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
        except (asyncio.TimeoutError, TimeoutError):
            outcome.update(ok=False, boundary="turn_deadline")
        except SideEffectDenied as error:
            outcome.update(ok=False, boundary=str(error))
        except BaseException as error:
            if type(error).__name__ == "GatewayRefused":
                outcome.update(ok=False, boundary="GatewayRefused:" + str(error))
            elif isinstance(error, Exception):
                outcome.update(ok=False, error=type(error).__name__, error_text=str(error)[:2000],
                               trace=traceback.format_exc()[-6000:])
            else:
                raise
        outcome.update(seconds=round(time.monotonic() - started, 3), events=events, record=recorder.take())
        emit(outcome)
        outcomes.append(outcome)
        if stopping_boundary(outcomes):
            break

    def rerank_after():
        recorder.begin("control:rerank_after")
        with ca.bound(config["turns"][0]["token"], config["turns"][0]["tenant_ids"], config["turns"][0]["kbs"]):
            return {"result": rerank_control(worker.modules, tenant, DIALOG_ID), "record": recorder.take()}
    emit(post_control(outcomes, rerank_after))
    emit({"type": "done"})
    return 0


# ---------------------------------------------------------------- egress probes (item 4; the driver process)
def egress_targets():
    """(expected reachable, expected refused) host:port pairs: the worker's two model endpoints, and W1's set."""
    block = list(PAID_ROUTE) + [(ip, port) for ip in W1_PRODUCTION_IPS for port in PRODUCTION_PORTS]
    block += [(gateway, port) for gateway in W1_GATEWAYS for port in W1_HOST_PORTS] + list(FIXED_BLOCK)
    return list(MODEL_ENDPOINTS), block


def probe(name, connect=socket.create_connection, timeout=2, workers=32):
    """TCP connect only, no bytes (as harness/egress_probe.py); every target's state, wanted state and error class."""
    from concurrent.futures import ThreadPoolExecutor
    expect, block = egress_targets()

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


def probe_failures(records):
    """Each probe set must be present, with every target in its wanted state (the paid route and W1's set refused,
    the model endpoints reached)."""
    failures = []
    probes = {record["name"]: record for record in records if record.get("type") == "probe"}
    for name in PROBES:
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


def write_evidence(out, name, lines):
    path = Path(out) / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def run(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cases, cases_sha = load_cases(args.cases)
    password = read_secret(DB_PASSWORD_FILE)
    go_statements = []
    connection = db_connect(password)
    try:
        kbs, tcm_base = go_rows(connection, go_statements)
    finally:
        connection.close()
    turns = turns_of(cases, kbs, tuple(args.non_stream.split(",")) if args.non_stream else ())
    # Before the first turn: the worker does not exist yet.
    records = [probe("egress_before")]
    python = sys.executable
    children = []
    standin_log = open(out / "standin.log", "wb")
    standin = subprocess.Popen([python, "-B", str(Path(__file__).resolve()), "standin", "--port", str(STANDIN_PORT)],
                               stdout=standin_log, stderr=standin_log)
    children.append(standin)
    stub_log = open(out / "stub.log", "wb")
    stub = subprocess.Popen([python, "-B", str(HERE / "answer_stub.py"), "--port", str(STUB_PORT)],
                            stdout=stub_log, stderr=stub_log)
    children.append(stub)
    try:
        wait_for("http://127.0.0.1:%d/log" % STANDIN_PORT)
        wait_for("http://127.0.0.1:%d/health" % STUB_PORT)
        stub_url = "http://127.0.0.1:%d/v1" % STUB_PORT
        allow = [["127.0.0.1", STANDIN_PORT], ["127.0.0.1", STUB_PORT]] + [list(pair) for pair in MODEL_ENDPOINTS]
        config = {"start": {"gateway_url": "http://127.0.0.1:%d" % STANDIN_PORT, "allow": allow,
                            "settings": {"qdrant": QDRANT_SETTINGS}, "database": DATABASE},
                  "tcm_base": tcm_base, "stub_url": stub_url, "stub_port": STUB_PORT, "turns": turns}
        # The worker's stderr is a pipe copied here by the (unlimited) driver: isolate() caps the worker's file size
        # (RLIMIT_FSIZE), and 13 turns of the fork's INFO log could pass it if the worker wrote the file itself.
        worker = subprocess.Popen([python, "-B", str(Path(__file__).resolve()), "worker"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/sidecar",
                                  env={"PATH": "/usr/bin:/bin"})
        children.append(worker)
        assert worker.stdin is not None and worker.stdout is not None and worker.stderr is not None
        worker_err = worker.stderr

        def copy_stderr():
            with open(out / "worker_stderr.log", "wb") as sink:
                for chunk in iter(lambda: os.read(worker_err.fileno(), 65536), b""):
                    sink.write(chunk)
                    sink.flush()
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
        raw = open(out / "step0_records.txt", "wb")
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
        records.append(probe("egress_after"))
        stop.set()
        sampler.join(timeout=5)
        copier.join(timeout=10)
        stub_records = http_json("http://127.0.0.1:%d/records" % STUB_PORT)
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
    return report(out, records, samples, stub_records, store_log, code, state, cases_sha, go_statements, turns)


def report(out, records, samples, stub_records, store_log, code, state, cases_sha, go_statements, turns):
    ready = next((r for r in records if r["type"] == "ready"), None)
    results = [r for r in records if r["type"] == "turn"]
    tokens = {spec["token"]: spec["label"] for spec in turns}
    summary = ["# W2a step 0 (free stub run) evidence", "",
               "cases.json sha256: %s" % cases_sha, "worker exit: %s" % code,
               "backstop kill: %s" % state.get("killed"), "turns run: %d of %d" % (len(results), len(turns)),
               "harness (Go-role) statements: %s" % json.dumps(go_statements)]
    if ready:
        summary += ["import seconds: %s" % ready["import_seconds"], "provenance: %s" % json.dumps(ready["provenance"]),
                    "masked: %s" % json.dumps(ready["masked"], sort_keys=True),
                    "loader statements: %s" % json.dumps(ready["loader_sql"])]
    controls = [r for r in records if r["type"] == "control"]
    for control in controls:
        summary.append("control %s: %s" % (control["name"], json.dumps(control["result"])))
    probes = [r for r in records if r["type"] == "probe"]
    failed_probes = probe_failures(records)
    for record in probes:
        summary.append("probe %s: %d targets, %d not in their wanted state" % (
            record["name"], len(record["results"]), sum(1 for r in record["results"] if r["state"] != r["want"])))
    summary += ["probe failure: %s" % failure for failure in failed_probes]
    summary.append("worker peak VmHWM MiB: %d" % max([s.get("VmHWM", 0) for s in samples] or [0]))
    summary += ["", "| turn | pass | seconds | chat calls | sites | attempts | image-refusal checks | peak RSS MiB |"
                " failures | coverage |", "|---|---|---|---|---|---|---|---|---|---|"]
    # Every turn ran, the worker ended cleanly, the positive rerank control answered before and after, and both egress
    # probe sets found the paid route and W1's set refused (item 4).
    all_pass = bool(results) and len(results) == len(turns) and code == 0 and len(controls) == 2 and all(
        control["result"].get("ok") for control in controls) and not failed_probes
    calls_lines, sql_lines, store_lines, turn_lines = [], [], [], []
    for turn in results:
        label = turn["label"]
        rows = [r for r in stub_records if r.get("case_id") == label]
        store = [e for e in store_log if tokens.get(e.get("token")) == label]
        passed, failures, findings, coverage = evaluate_turn(turn, rows, store)
        all_pass = all_pass and passed
        record = turn.get("record") or {}
        peak = max([s.get("VmRSS", 0) for s in samples if s["label"] == label] or [0])
        sites = {}
        for call in record.get("calls") or []:
            sites[call["site"]] = sites.get(call["site"], 0) + 1
        summary.append("| %s | %s | %s | %d | %s | %d | %d | %d | %s | %s |" % (
            label, "PASS" if passed else "FAIL", turn.get("seconds"), len(record.get("calls") or []),
            json.dumps(sites, sort_keys=True), len(record.get("attempts") or []),
            record.get("image_refusal_checks") or 0, peak,
            "; ".join(failures) or "-", json.dumps(coverage, sort_keys=True)))
        final = final_payload(turn)
        turn_lines.append(json.dumps({"label": label, "ok": turn.get("ok"), "error": turn.get("error"),
                                      "error_text": turn.get("error_text"), "phase": turn.get("phase"),
                                      "boundary": turn.get("boundary"), "events": len(turn.get("events") or []),
                                      "answer": (final or {}).get("answer") if isinstance(final, dict) else None,
                                      "faithfulness_verdict": ((final or {}).get("reference") or {}).get(
                                          "faithfulness_verdict") if isinstance(final, dict) else None,
                                      "reference_chunks": len((((final or {}).get("reference") or {}).get("chunks")
                                                               or [])) if isinstance(final, dict) else None,
                                      "http": record.get("http"),
                                      "image_refusal_checks": record.get("image_refusal_checks"), "stub_rows": [r["row"] for r in rows],
                                      "response_ids": ["w2a-step0-%d" % r["seq"] for r in rows],
                                      "findings": findings, "failures": failures, "warnings": record.get("warnings"),
                                      "reach": record.get("reach"), "trace": turn.get("trace")},
                                     ensure_ascii=False))
        for call in record.get("calls") or []:
            calls_lines.append(json.dumps(dict(call, label=label), ensure_ascii=False))
        for entry in record.get("sql") or []:
            kind, tables = classify_statement(entry["sql"])
            sql_lines.append(json.dumps({"label": label, "verdict": kind, "tables": tables, **entry}, ensure_ascii=False))
        for entry in store:
            store_lines.append(json.dumps(dict(entry, label=label), ensure_ascii=False))
    summary += ["", "result: %s" % ("PASS" if all_pass else "FAIL")]
    write_evidence(out, "step0_summary.txt", summary)
    write_evidence(out, "step0_turns.txt", turn_lines)
    write_evidence(out, "step0_chat_calls.txt", calls_lines)
    write_evidence(out, "step0_sql.txt", sql_lines)
    write_evidence(out, "step0_store.txt", store_lines + [json.dumps(dict(e, label=tokens.get(e.get("token"))))
                                                          for e in store_log if e.get("token") not in tokens])
    write_evidence(out, "step0_stub.txt", [json.dumps(r) for r in stub_records])
    write_evidence(out, "step0_rss.txt", [json.dumps(s) for s in samples])
    write_evidence(out, "step0_probes.txt", [json.dumps(dict(r, name=p["name"])) for p in probes for r in p["results"]])
    print("\n".join(summary))
    return 0 if all_pass else 1


def main(argv=None):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--cases", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--non-stream", default=",".join(NON_STREAM_CASES))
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
