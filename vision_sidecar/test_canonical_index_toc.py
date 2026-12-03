"""Index mode's TOC step (Gate T slice T-b).

The unit tier drives index() with the stub fork of test_canonical_index_vision (ordering, results,
failure propagation). The LAB_RUNTIME tier runs the real vendored TaskHandler._build_toc, LLMBundle,
generator and PostProcessor.insert_toc_chunk in a fresh isolated process against a fake chat endpoint
served by THIS process (loopback, no network); only the Qdrant connection, the gateway, the embedding
model and the chat HTTP peer are stand-ins.
"""
import ast
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

import canonical as c
import canonical_index as ci
from types import SimpleNamespace
from unittest.mock import patch

from test_canonical_index import encode, request
from test_canonical_index_chat import REF, chat_config, toc_request
from test_canonical_index_vision import HERE, LAB_RUNTIME, PDF, run_index, vision_request

GOLDEN = Path(HERE) / "testdata" / "go_toc_index_request.json"


class FakeChat:
    """An OpenAI-compatible chat endpoint on loopback. Each run of a lab process names its script and
    reaches it through the path prefix /<run>/v1. script(call) -> ("ok", text) | ("status", code)
    | ("sleep", seconds, text); call carries run, kind ("batch" | "levels"), index (within the run),
    system, user, body, path and headers."""

    def __init__(self, scripts=None):
        self.scripts = scripts or {}
        self.calls = []
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                run = self.path.split("/")[1]
                messages = body.get("messages", [])
                system = next((m["content"] for m in messages if m["role"] == "system"), "")
                user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
                kind = "levels" if system.startswith("You are given a JSON array of TOC") else "batch"
                with outer._lock:
                    index = sum(1 for call in outer.calls if call["run"] == run)
                    call = dict(run=run, kind=kind, index=index, system=system, user=user, body=body, path=self.path,
                                headers={k.lower(): v for k, v in self.headers.items()})
                    outer.calls.append(call)
                verdict = outer.scripts.get(run, default_script)(call)
                if verdict[0] == "sleep":
                    time.sleep(verdict[1])
                    verdict = ("ok", verdict[2])
                if verdict[0] == "status":
                    self.send_response(verdict[1])
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                payload = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": body.get("model", "m"),
                                      "choices": [{"index": 0, "finish_reason": "stop",
                                                   "message": {"role": "assistant", "content": verdict[1]}}],
                                      "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def of(self, run):
        return [call for call in self.calls if call["run"] == run]


class CaptureQdrant:
    """Records the bodies the fork's own qdrant client sends for its upserts and answers like Qdrant."""

    def __init__(self):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_PUT(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer.requests.append({"path": self.path, "body": body.decode("utf-8")})
                payload = json.dumps({"result": {"operation_id": 1, "status": "completed"}, "status": "ok", "time": 0.0}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def of(self, run):
        """The upserts recorded after the run's marker and before the next one."""
        current, out = None, []
        for request in self.requests:
            if request["path"].startswith("/marker/"):
                current = request["path"][len("/marker/"):]
            elif current == run:
                out.append(request)
        return out


def batch_lines(call):
    """The chunk texts of a batch call as {index: text}, parsed from the prompt's INPUT lines."""
    found = {}
    for line in call["user"].split("INPUT\n", 1)[1].splitlines():
        line = line.strip()
        if line.startswith("{"):
            found.update({int(k): v for k, v in json.loads(line).items()})
    return found


def headings(call):
    """The headings of a batch: every chunk whose text is a single short line without a sentence."""
    return [{"title": text.strip(), "chunk_id": str(index)} for index, text in sorted(batch_lines(call).items())
            if "." not in text and text.strip()]


def default_script(call):
    if call["kind"] == "levels":
        titles = ast.literal_eval(call["user"])
        return "ok", json.dumps([{"level": "1", "title": title} for title in titles])
    return "ok", json.dumps(headings(call))


# The isolated process: the real fork, with stand-ins for the store, the gateway, the embedding model
# and (in the parent) the chat peer. Several runs share one process (the imports dominate the cost).
INNER = r"""
import asyncio, copy, json, os, sys, threading, time
from types import SimpleNamespace
ARGS = list(sys.argv)  # the fork loader resets sys.argv
sys.path.insert(0, ARGS[1])
import canonical as c, canonical_bootstrap as b, canonical_index as ci
b.isolate("index")
CFG = json.loads(ARGS[2])
os.environ["LLM_BASE_DELAY"] = "0.01"
modules = b.load_index_modules()
from rag.svr.task_executor_refactor import embedding_service
from rag.nlp import rag_tokenizer
b.allow_endpoint("127.0.0.1", CFG["port"])
b.allow_endpoint("127.0.0.1", CFG["capture_port"])
LOADED = b.executed()
from api.db.services.tenant_llm_service import TenantLLMService
MODEL_INSTANCE = TenantLLMService.__dict__["model_instance"]

from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils
from rag.utils.sparse_vector import TokenSparseEmbeddingModel, sparse_source_text

async def embed_chunks(self, chunks, model, parser_config):
    for chunk in chunks:
        seed = int(chunk["id"][:4], 16) / 65535.0
        chunk["q_4_vec"] = [seed, 0.25, 0.125, 0.0625]
    # The real embed_chunks ends with the fork's text sparse attach (invariant 171), under the triple the
    # request carries; only the dense model is a stand-in.
    EmbeddingUtils.attach_sparse_vectors(chunks)
    return 11, 4
embedding_service.EmbeddingService.embed_chunks = embed_chunks
ENCODER = TokenSparseEmbeddingModel(vocab_size=2 ** 32)

def encoded(chunk):
    # The fork's encoder over the row as stored (what --verify recomputes), in the process's language.
    vector = ENCODER.encode([sparse_source_text(chunk)])[0][0]
    return {"indices": list(vector.indices), "values": list(vector.values)}

CACHE = {}
REAL_QDRANT_CONNECTION = ci.qdrant_connection

def one(spec):
    # one index() per process in production; the adapters unwrap the constructor once
    TenantLLMService.model_instance = MODEL_INSTANCE
    request = spec["request"]
    request["chat_model_config"]["api_base"] = "http://127.0.0.1:%d/%s/v1" % (CFG["port"], spec["name"])
    os.environ["LLM_MAX_RETRIES"] = str(spec.get("retries", 1))
    if spec.get("batch_tokens"):
        from common.token_utils import num_tokens_from_string
        from rag.prompts import generator
        overhead = num_tokens_from_string(generator.TOC_FROM_TEXT_USER + generator.TOC_FROM_TEXT_SYSTEM)
        request["chat_model_config"]["max_tokens"] = 2 * (overhead + spec["batch_tokens"])
    parsed, _ = ci.read_index_request(json.dumps(request).encode())
    LOG = {"inserts": [], "events": [], "cache": [], "checkpoint": [], "progress": []}
    if not spec.get("keep_cache"):
        CACHE.clear()

    wire = REAL_QDRANT_CONNECTION("http://127.0.0.1:%d" % CFG["capture_port"])
    if spec.get("capture"):
        import urllib.request
        urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/marker/%s" % (CFG["capture_port"], spec["name"]), method="PUT")).read()

    class Conn:
        def create_idx(self, *args):
            LOG["events"].append("create_idx")
        def insert(self, chunks, index_name, kb_id, refresh="wait_for"):
            LOG["events"].append("insert")
            LOG["inserts"].append(copy.deepcopy(chunks))
            if spec.get("capture"):
                # the fork's own point construction and REST client, against the capture server
                points = [wire._make_point(index_name, doc, kb_id, include_text_lexical=True)[2] for doc in chunks]
                wire.client.upsert(collection_name=index_name, points=points, wait=True)
            if spec.get("insert_fails_for_toc") and any(ck.get("toc_kwd") == "toc" for ck in chunks):
                return ["boom"]
            if spec.get("insert_fails_main") and not any(ck.get("toc_kwd") == "toc" for ck in chunks):
                return ["boom"]
            return []

    class Gw:
        def __init__(self, base):
            self.ids = None
        def document_status(self):
            return "1"
        def chunk_ids(self, task_id):
            return self.ids
        def set_chunk_ids(self, task_id, ids):
            LOG["checkpoint"].append(ids); self.ids = ids
        def llm_cache(self, method, parts):
            key = b"".join(parts[:4])
            LOG["cache"].append(method)
            if method == "GET":
                value = CACHE.get(key, "")
                return {"hit": value != "", "value": value}
            CACHE[key] = parts[4].decode()
            return {"stored": True}
        def __getattr__(self, name):
            def call(*a, **k):
                raise AssertionError("unexpected gateway call " + name)
            return call

    ci.Gateway = Gw
    ci.qdrant_connection = lambda url: Conn()
    ci.model_key = lambda: ""
    original_progress = ci.ProgressRecorder.progress
    def progress(self, task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
        LOG["progress"].append([prog, msg])
        return original_progress(self, task_id, from_page, to_page, prog, msg)
    ci.ProgressRecorder.progress = progress
    executor = modules["executor"]
    if spec.get("vision") is not None:
        # the fork's stamp on every text chunk (task_executor.py:1241), early or late
        from rag.utils.vision_provenance import region_provenance
        pages = {n: {"status": "measured", "glyphs": [((0.0, 0.0, 1000.0, 1000.0), 0)], "images": []} for n in (1, 2, 3)}
        async def run_vision_sidecar(task, binary, chunks, progress_cb, **kwargs):
            LOG["events"].append("vision")
            if spec["vision"] == "late":
                await asyncio.sleep(spec.get("vision_delay", 2.0))
            for chunk in chunks:
                # the fork's own stamp function over measured pages (task_executor.py:1241)
                chunk["source_region_provenance"] = region_provenance(pages, executor._region_position_int(chunk))
            LOG["events"].append("vision-stamped")
            return executor.new_region_skip_report()
        executor.run_vision_sidecar = run_vision_sidecar
        parsed["vision_model_config"] = object()  # decided below by the patched decision
        ci.vision_decision = lambda request, executor, vision_rag: {"vision_retrieval_id": "x"}
        ci.install_vision_adapters = lambda *a: None
    else:
        ci.vision_decision = original_vision_decision
    local = dict(parsed=parsed, LOG=LOG, modules=modules, request=request, ci=ci, c=c, b=b)
    if spec.get("setup"):
        exec(spec["setup"], globals(), local)
    error = None
    outcome = None
    started = time.time()
    try:
        outcome = asyncio.run(ci.index(parsed, None))
    except BaseException as caught:
        error = [type(caught).__name__, str(caught), c.failure_code(caught)]
    serialized = ci.serialize_index_result(parsed, outcome, []).decode() if outcome is not None else None
    LOG["encoded"] = {chunk["id"]: encoded(chunk) for batch in LOG["inserts"] for chunk in batch}
    return {"name": spec["name"], "outcome": outcome, "error": error, "log": LOG, "seconds": time.time() - started,
            "serialized": serialized,
            "executed": b.executed(), "after": local.get("after") and eval(local["after"], globals(), local)}

original_vision_decision = ci.vision_decision
print("RESULT:" + json.dumps({"runs": [one(spec) for spec in CFG["runs"]], "loaded": LOADED}, default=str))
"""


def run_lab(runs, chat, capture, timeout=900):
    """Runs index() once per spec in one isolated process on the real fork against `chat`
    (and `capture` for the runs that ask for the fork's own upsert bodies);
    returns {name: run} plus the process record after loading the fork."""
    config = dict(port=chat.port, capture_port=capture.port, runs=runs)
    process = subprocess.run([sys.executable, "-B", "-c", INNER, HERE, json.dumps(config)], capture_output=True, timeout=timeout)
    line = next((l for l in process.stdout.decode().splitlines() if l.startswith("RESULT:")), None)
    if line is None:
        raise AssertionError("no result (rc=%s): %s" % (process.returncode, process.stderr.decode()[-3000:]))
    decoded = json.loads(line[len("RESULT:"):])
    return {run["name"]: run for run in decoded["runs"]}, decoded["loaded"]


def golden():
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def spec(name, request=None, **changes):
    return dict(name=name, request=request or golden(), **changes)


def toc_of(run):
    """The TOC chunk the run inserted (a one-chunk insert carrying toc_kwd), or None."""
    for batch in run["log"]["inserts"]:
        for chunk in batch:
            if chunk.get("toc_kwd") == "toc":
                return chunk
    return None


def source_rows(run):
    """The text rows as the fork's main insert wrote them (every insert but the TOC's)."""
    return {chunk["id"]: chunk for batch in run["log"]["inserts"] for chunk in batch if chunk.get("toc_kwd") != "toc"}


OVERRIDES = ("id", "toc_kwd", "content_with_weight", "available_int", "page_num_int")
# The TOC row's text sparse vector is re-encoded from its own content (task_handler.py:1341, invariant 171).
SPARSE = "q_sparse_vec"
FIXTURE_IDS = ["c6163a4d964b96cb", "97a93bfefbb78339", "187fe7313bf02aa3", "2da3d5afb38f6e70", "35dcb9ab767ad275",
               "dcfbdb6d1031ea8b"]


TOC_CHUNK = dict(id="0123456789abcdef", doc_id="doc", kb_id="kb", content_with_weight="[]", toc_kwd="toc")


def run_toc(req=None, binary=None, **script):
    """index() on the stub fork with a TOC-requesting task; the sidecar's chat adapters need the
    graphrag utils module, which is a stand-in here."""
    utils = SimpleNamespace(get_llm_cache="orig-get", set_llm_cache="orig-set",
                            _is_llm_error_answer=lambda value: str(value).lstrip().startswith("**ERROR**"))
    modules = {"rag.graphrag": SimpleNamespace(utils=utils), "rag.graphrag.utils": utils}
    with patch.dict(sys.modules, modules):
        return run_index(req or toc_request(), binary, **script)


class TocFlowTests(unittest.TestCase):
    """index() runs the fork's TOC step around the text insert and the vision step."""

    def test_the_toc_step_follows_the_forks_order(self):
        log, _, outcome, error, parsed = run_toc(toc_chunk=TOC_CHUNK, wait_for_toc=True)
        self.assertIsNone(error)
        # started with the insert (task_handler.py:1007-1011), awaited after it (:1070-1073), inserted last
        self.assertEqual([e for e in log.events if e != "toc-start"], ["embed", "create_idx", "insert", "toc-await", "toc-insert"])
        self.assertTrue(log.seen["toc_started_during_insert"])

    def test_the_toc_is_built_from_a_snapshot_of_the_embedded_chunks(self):
        log, _, outcome, error, parsed = run_toc(toc_chunk=TOC_CHUNK)
        ctx, chunks, progress = log.seen["toc_args"]
        inserted = log.seen["inserted"]
        # task_handler.py:1011: a new list of new dicts, one per embedded chunk
        self.assertIsNot(chunks, inserted)
        self.assertEqual(len(chunks), len(inserted))
        self.assertTrue(all(snap is not orig for snap, orig in zip(chunks, inserted)))
        self.assertIsNot(chunks, parsed["chunks"])
        # the insert's in-place change (the stub's q_4_vec) reaches the inserted dicts, not the snapshot
        self.assertTrue(all("q_4_vec" in chunk for chunk in inserted))
        self.assertTrue(all("q_4_vec" not in chunk for chunk in chunks))
        self.assertIs(ctx, log.seen["handler_ctx"])
        self.assertTrue(callable(progress))
        self.assertEqual(ctx.raw_task["llm_id"], REF)

    def test_the_toc_insert_uses_the_same_chunk_service_and_appends_the_checkpoint(self):
        log, _, outcome, error, parsed = run_toc(toc_chunk=TOC_CHUNK)
        self.assertEqual(log.seen["toc_inserted"], [TOC_CHUNK])
        # the handler's one ChunkService: the same instance inserts the text and the TOC chunk
        self.assertIs(log.seen["toc_service"], log.seen["main_service"])

    def test_the_result_carries_the_toc_and_its_credit(self):
        log, _, outcome, error, parsed = run_toc(toc_chunk=TOC_CHUNK)
        self.assertEqual(outcome["toc"], {"id": TOC_CHUNK["id"], "chunk_num": 1, "token_num": 0})
        self.assertEqual(outcome["credit"], {"toc": {"chunk_num": 1, "token_num": 0}})
        # chunk_count is the canonical count and the accounting does not include the TOC chunk
        self.assertEqual(outcome["chunk_count"], 1)
        result = json.loads(ci.serialize_index_result(parsed, outcome, []))
        self.assertEqual(result["toc"], outcome["toc"])
        self.assertEqual((result["chunk_count"], result["accounting"]["chunk_count"]), (1, 1))

    def test_no_toc_chunk_means_no_insert_no_credit_and_no_result_field(self):
        log, _, outcome, error, parsed = run_toc(toc_chunk=None)
        self.assertIsNone(error)
        self.assertNotIn("toc-insert", log.events)
        self.assertEqual(sorted(set(outcome) - {"embedding_events"}), ["cache_errors", "chunk_count", "token_count", "vector_size"])

    def test_a_toc_insert_that_did_not_happen_is_not_reported(self):
        log, _, outcome, error, parsed = run_toc(toc_chunk=TOC_CHUNK, toc_insert_result=False)
        self.assertIsNone(error)
        self.assertNotIn("toc", outcome)
        self.assertNotIn("credit", outcome)

    def test_a_recorded_failure_of_the_toc_insert_fails_the_range(self):
        log, _, outcome, error, parsed = run_toc(toc_chunk=TOC_CHUNK, toc_insert_result=False, toc_insert_progress=-1)
        self.assertIsNone(outcome)
        self.assertEqual(c.failure_code(error), "parser_failure")

    def test_the_forks_predicate_is_case_insensitive_on_the_parser(self):
        # task_handler.py:1003: ctx.parser_id.lower() == "naive"
        req = toc_request()
        req["task"]["parser_id"] = "NAIVE"
        log, _, outcome, error, _ = run_toc(req, toc_chunk=TOC_CHUNK)
        self.assertIsNone(error)
        self.assertEqual(outcome["toc"]["id"], TOC_CHUNK["id"])
        self.assertIn("toc-start", log.events)

    def test_the_toc_builder_is_given_the_requests_chat_model(self):
        log, _, outcome, error, parsed = run_toc(toc_chunk=TOC_CHUNK)
        with patch.object(ci, "CHAT_KEY_FILE", "/nonexistent/chat-key"):
            resolved = log.seen["toc_resolved"]
        self.assertEqual((resolved["llm_name"], resolved["api_base"], resolved["api_key"], resolved["model_type"]),
                         ("gpt-x", "http://chat-stub:8080", ci.CHAT_KEY_PLACEHOLDER, "chat"))
        self.assertNotIn("id", resolved)

    def test_the_toc_resolves_the_documents_effective_id(self):
        # P-PARSERS T2 U9: a document-level parser_config.llm_id is the TOC's model (task_handler.py:995-996); index()
        # gives the fork's context that id, so the lookup of the slot's ref answers.
        req = toc_request()
        req["task"]["parser_config"]["llm_id"] = "doc-chat@default@VLLM"
        req["chat_model_config"]["ref"] = "doc-chat@default@VLLM"
        log, _, outcome, error, parsed = run_toc(req=req, toc_chunk=TOC_CHUNK)
        self.assertIsNone(error)
        self.assertEqual(log.seen["toc_resolved"]["llm_name"], "gpt-x")
        # The fork's raw task holds the effective id from then on (task_handler.py:996, in place).
        self.assertEqual(parsed["task"]["llm_id"], "doc-chat@default@VLLM")

    def test_the_toc_builders_exception_fails_the_range_after_insert_and_vision(self):
        original = RuntimeError("no chat model")
        req = toc_request()
        log, _, outcome, error, _ = run_toc(req, toc_raises=original)
        self.assertIs(error, original)
        self.assertEqual([e for e in log.events if e != "toc-start"], ["embed", "create_idx", "insert", "toc-await"])
        self.assertIsNone(outcome)

    def test_a_denied_side_effect_of_the_toc_step_is_not_swallowed(self):
        denied = c.SideEffectDenied("side_effect_denied")
        log, _, outcome, error, _ = run_toc(toc_raises=denied)
        self.assertIs(error, denied)

    def test_a_failed_insert_does_not_await_or_insert_the_toc(self):
        log, _, outcome, error, _ = run_toc(toc_chunk=TOC_CHUNK, insert_result=False)
        self.assertEqual(str(error), "insert_failed")
        self.assertNotIn("toc-await", log.events)
        self.assertNotIn("toc-insert", log.events)

    def test_the_toc_follows_the_vision_step(self):
        req = toc_request()
        vision = vision_request()
        req.update({k: vision[k] for k in ("source", "object_keys", "vision_model_config")})
        req["task"].update({k: v for k, v in vision["task"].items() if k not in ("parser_config", "llm_id", "kb_parser_config")})
        req["task"]["parser_config"] = dict(vision["task"]["parser_config"], toc_extraction=True)
        req["task"]["kb_parser_config"] = vision["task"].get("kb_parser_config", {})
        log, _, outcome, error, _ = run_toc(req, PDF, toc_chunk=TOC_CHUNK)
        self.assertIsNone(error)
        self.assertEqual([e for e in log.events if e != "toc-start"], ["embed", "create_idx", "insert", "vision", "toc-await", "toc-insert"])
        # the vision step stamps the chunks it was given; the TOC's snapshot is not among them
        toc_chunks, vision_chunks = log.seen["toc_args"][1], log.seen["vision_chunks"]
        self.assertIsNot(toc_chunks, vision_chunks)
        self.assertTrue(all(snap is not orig for snap, orig in zip(toc_chunks, vision_chunks)))

    def test_a_failed_vision_step_does_not_await_or_insert_the_toc(self):
        req = toc_request()
        vision = vision_request()
        req.update({k: vision[k] for k in ("source", "object_keys", "vision_model_config")})
        req["task"].update({k: v for k, v in vision["task"].items() if k not in ("parser_config", "llm_id", "kb_parser_config")})
        req["task"]["parser_config"] = dict(vision["task"]["parser_config"], toc_extraction=True)
        req["task"]["kb_parser_config"] = vision["task"].get("kb_parser_config", {})
        boom = RuntimeError("render failed")
        log, _, outcome, error, _ = run_toc(req, PDF, toc_chunk=TOC_CHUNK, vision_raises=boom)
        self.assertIs(error, boom)
        self.assertNotIn("toc-await", log.events)

    def test_a_range_without_a_chat_model_never_touches_the_toc_step(self):
        log, _, outcome, error, _ = run_index(request(), None)
        self.assertIsNone(error)
        # no thread is started; the fork's handler awaits None
        self.assertEqual(log.events, ["embed", "create_idx", "insert", "toc-await"])
        self.assertNotIn("toc", outcome)
        self.assertNotIn("toc_args", log.seen)

    def test_a_task_the_fork_builds_no_toc_for_gets_no_thread(self):
        # parser general / toc_extraction off with a chat config is already refused at the boundary
        # (toc_inputs); with the config absent the step does not exist
        for parser_id, config in (("general", {"toc_extraction": True}), ("naive", {"toc_extraction": False}), ("naive", {})):
            req = request()
            req["task"].update(parser_id=parser_id, parser_config=config)
            log, _, outcome, error, _ = run_index(req, None)
            self.assertIsNone(error, (parser_id, config))
            self.assertNotIn("toc_args", log.seen)
            self.assertNotIn("toc-start", log.events)


class TocResultTests(unittest.TestCase):
    def serialized(self, req, toc, credit="auto"):
        parsed, _ = ci.read_index_request(encode(req))
        outcome = {"token_count": 1, "vector_size": 4, "chunk_count": 1, "embedding_events": []}
        if toc is not None:
            outcome["toc"] = toc
        if credit == "auto" and toc is not None and isinstance(toc, dict):
            outcome["credit"] = {"toc": {"chunk_num": toc.get("chunk_num"), "token_num": toc.get("token_num")}}
        elif credit != "auto":
            outcome["credit"] = credit
        return ci.serialize_index_result(parsed, outcome, [])

    def test_a_well_formed_toc_is_serialized(self):
        good = {"id": "0123456789abcdef", "chunk_num": 1, "token_num": 0}
        self.assertEqual(json.loads(self.serialized(toc_request(), good))["toc"], good)

    def test_malformed_toc_results_are_refused(self):
        good = {"id": "0123456789abcdef", "chunk_num": 1, "token_num": 0}
        cases = {"extra key": dict(good, extra=1), "missing key": {"id": good["id"], "chunk_num": 1},
                 "empty id": dict(good, id=""), "id not a string": dict(good, id=7), "negative": dict(good, chunk_num=-1),
                 "bool": dict(good, token_num=True), "float": dict(good, chunk_num=1.0), "not a dict": [1],
                 "string chunk_num": dict(good, chunk_num="1")}
        for name, toc in cases.items():
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "^toc$"):
                self.serialized(toc_request(), toc)
        with self.assertRaisesRegex(c.BoundaryError, "^toc$"):
            self.serialized(toc_request(), good, credit={"toc": {"chunk_num": 2, "token_num": 0}})
        with self.assertRaisesRegex(c.BoundaryError, "^toc$"):
            self.serialized(toc_request(), good, credit=None)
        with self.assertRaisesRegex(c.BoundaryError, "^toc$"):
            self.serialized(request(), good)


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LabTocTests(unittest.TestCase):
    runs: dict
    chat: FakeChat
    capture: CaptureQdrant
    loaded: list

    @classmethod
    def setUpClass(cls):
        def mixed_batches(call):
            # one-chunk batches: the one for "Method" fails, the others answer
            if call["kind"] == "batch" and "Method" in call["user"].split("INPUT\n", 1)[1]:
                return "status", 500
            return default_script(call)

        def all_batches_fail(call):
            return ("status", 500) if call["kind"] == "batch" else default_script(call)

        def levels_fail(call):
            return ("status", 500) if call["kind"] == "levels" else default_script(call)

        def noisy_titles(call):
            if call["kind"] == "levels":
                return default_script(call)
            return "ok", json.dumps([
                {"title": "Introduction", "chunk_id": "0"},
                {"title": "-1", "chunk_id": "1"},
                {"title": "2024", "chunk_id": "1"},
                {"title": " ".join(["very"] * 40) + " long title", "chunk_id": "2"},
                {"title": "Results", "chunk_id": "4"}])

        def slow_batch(call):
            return ("sleep", 3.0, default_script(call)[1]) if call["kind"] == "batch" else default_script(call)

        def slow_levels(call):
            return ("sleep", 3.0, default_script(call)[1]) if call["kind"] == "levels" else default_script(call)

        shuffled = golden()
        shuffled["chunks"].reverse()
        empty_page = golden()
        empty_page["chunks"][3]["page_num_int"] = []
        no_keys = golden()
        for chunk in no_keys["chunks"]:
            chunk.pop("page_num_int"), chunk.pop("top_int")
        tie = golden()
        tie["chunks"].reverse()
        for chunk in tie["chunks"]:
            chunk.pop("page_num_int"), chunk.pop("top_int")
        cls.chat = FakeChat({"mixed": mixed_batches, "allfail": all_batches_fail, "levelsfail": levels_fail,
                             "noisy": noisy_titles, "delayedfail": slow_batch, "stamped": slow_levels})
        runs = [
            spec("happy", capture=True),
            spec("shuffled", shuffled),
            spec("tie", tie),
            spec("nokeys", no_keys),
            spec("mixed", batch_tokens=8, retries=0),
            spec("allfail", retries=0),
            spec("levelsfail", retries=0),
            spec("levelsfail_rerun", keep_cache=True),
            spec("noisy", batch_tokens=200),
            spec("emptypage", empty_page),
            spec("unresolvable", setup="parsed['task']['llm_id'] = 'other@default@Factory'"),
            spec("denied", setup="parsed['chat_model_config']['api_base'] = 'http://127.0.0.1:1/denied/v1'"),
            spec("tocinsertfails", insert_fails_for_toc=True),
            spec("delayedfail", insert_fails_main=True),
            spec("rerun1"), spec("rerun2", keep_cache=True),
            spec("stamped", vision="early", capture=True), spec("unstamped", vision="late", vision_delay=3.0, capture=True),
        ]
        cls.capture = CaptureQdrant()
        with cls.chat as chat, cls.capture as capture:
            cls.runs, cls.loaded = run_lab(runs, chat, capture)

    def entries(self, *titles_and_ids):
        return json.dumps([{"level": "1", "title": title, "ids": [FIXTURE_IDS[i] for i in ids]}
                           for title, ids in titles_and_ids], ensure_ascii=False)

    def assert_toc_of(self, run, source_id, content):
        import xxhash
        toc = toc_of(run)
        self.assertIsNotNone(toc)
        self.assertEqual(toc["content_with_weight"], content)
        self.assertEqual(toc["id"], xxhash.xxh64((content + "docling_outline").encode("utf-8", "surrogatepass")).hexdigest())
        self.assertEqual((toc["toc_kwd"], toc["available_int"], toc["page_num_int"]), ("toc", 0, [100000000]))
        source = source_rows(run)[source_id]
        self.assertEqual({k: v for k, v in toc.items() if k not in OVERRIDES + (SPARSE, "source_region_provenance")},
                         {k: v for k, v in source.items() if k not in OVERRIDES + (SPARSE,)})
        self.assertEqual(toc["q_4_vec"], source["q_4_vec"])
        self.assert_sparse_reencoded(run, toc)
        return toc

    def assert_sparse_reencoded(self, run, toc):
        """Every stored row, the TOC's included, carries the encoder's non-empty vector for its own sparse source
        text (the TOC's re-encoded from its content, task_handler.py:1341). It is not compared with the source
        row's: a correct re-encoding may equal it."""
        for chunk in [toc] + list(source_rows(run).values()):
            self.assertTrue(chunk[SPARSE]["indices"], chunk["id"])
            self.assertEqual(chunk[SPARSE], run["log"]["encoded"][chunk["id"]], chunk["id"])

    def test_toc_is_built_by_the_forks_step_and_inserted_after_the_text(self):
        run = self.runs["happy"]
        self.assertIsNone(run["error"])
        # embed -> create_idx -> text insert (two bulks of the request's doc_bulk_size) -> TOC insert
        self.assertEqual(run["log"]["events"], ["create_idx", "insert", "insert", "insert"])
        self.assertEqual([len(batch) for batch in run["log"]["inserts"]], [4, 2, 1])
        content = self.entries(("Introduction", (0, 1, 2)), ("Method", (2, 3, 4)), ("Results", (4,)))
        toc = self.assert_toc_of(run, "dcfbdb6d1031ea8b", content)
        outcome = run["outcome"]
        self.assertEqual(outcome["toc"], {"id": toc["id"], "chunk_num": 1, "token_num": 0})
        self.assertEqual(outcome["credit"], {"toc": {"chunk_num": 1, "token_num": 0}})
        # chunk_count stays the canonical count; the TOC chunk is not in it
        self.assertEqual((outcome["chunk_count"], outcome["cache_errors"]), (6, 0))
        # the TOC id joins the checkpoint after the main ids (invariant 170)
        main = " ".join(FIXTURE_IDS)
        self.assertEqual(run["log"]["checkpoint"], [main, main + " " + toc["id"]])

    def test_the_result_is_what_go_validates(self):
        # The result the real fork step produced, serialized by the sidecar, is the fixture Go's
        # validateIndexResult is pinned against (TestValidateIndexResultAcceptsTheSidecarsTOCResult).
        fixture = Path(HERE) / "testdata" / "go_toc_index_result.json"
        produced = json.loads(self.runs["happy"]["serialized"])
        if not fixture.exists() or json.loads(fixture.read_text(encoding="utf-8")) != produced:
            self.fail("testdata/go_toc_index_result.json is not the happy run's result:\n" + json.dumps(produced, indent=1))
        self.assertEqual(produced["toc"]["id"], toc_of(self.runs["happy"])["id"])

    def test_the_wire_bodies_are_what_go_replays(self):
        # The upsert bodies the fork's own client sends for the text rows and the TOC chunk (the fork's
        # _make_point and qdrant_client against a capture server) are the fixture the Go gateway's
        # admission is replayed against (TestGatewayAdmitsTheForksOwnTOCUpserts).
        produced = {name: self.capture.of(name) for name in ("happy", "stamped", "unstamped")}
        fixture = Path(HERE) / "testdata" / "fork_toc_upserts.json"
        if not fixture.exists() or json.loads(fixture.read_text(encoding="utf-8")) != produced:
            print("FIXTURE:" + json.dumps(produced, indent=1, sort_keys=True))
            self.fail("testdata/fork_toc_upserts.json is not what the fork sends")
        for name, requests in produced.items():
            self.assertEqual(len(requests), 3, name)  # two text bulks and the TOC chunk

    def test_the_chat_model_is_the_requests_stub_model(self):
        calls = self.chat.of("happy")
        self.assertEqual([call["kind"] for call in calls], ["batch", "levels"])
        for call in calls:
            self.assertEqual(call["path"], "/happy/v1/chat/completions")
            self.assertEqual(call["headers"]["authorization"], "Bearer " + ci.CHAT_KEY_PLACEHOLDER)
            self.assertEqual(call["body"]["model"], "chat-model")
            self.assertEqual((call["body"]["temperature"], call["body"]["top_p"]), (0.0, 0.9))
        # each answer went through the cache route: miss, write, miss, write
        self.assertEqual(self.runs["happy"]["log"]["cache"], ["GET", "PUT", "GET", "PUT"])

    def test_the_source_row_is_the_sorted_last_row_not_the_canonical_last(self):
        # reversed canonical order: the sort puts the page 3 / top 72 row (canonical first) last
        shuffled = self.runs["shuffled"]
        content = self.entries(("Introduction", (0, 1, 2)), ("Method", (2, 3, 4)), ("Results", (4,)))
        self.assert_toc_of(shuffled, "dcfbdb6d1031ea8b", content)
        self.assertEqual(toc_of(shuffled)["id"], toc_of(self.runs["happy"])["id"])
        self.assertEqual(shuffled["log"]["inserts"][0][0]["id"], "dcfbdb6d1031ea8b")

    def test_equal_sort_keys_keep_the_canonical_order(self):
        # no page/top: every key is (0, 0), the stable sort keeps canonical order and docs[-1] is the
        # canonical last row (reversed fixture: c6163a4d964b96cb)
        tie = self.runs["tie"]
        toc = toc_of(tie)
        self.assertIsNotNone(toc)
        source = source_rows(tie)["c6163a4d964b96cb"]
        self.assertEqual(toc["q_4_vec"], source["q_4_vec"])
        self.assertEqual({k: v for k, v in toc.items() if k not in OVERRIDES + (SPARSE,)},
                         {k: v for k, v in source.items() if k not in OVERRIDES + (SPARSE,)})
        self.assert_sparse_reencoded(tie, toc)
        # a missing page_num_int/top_int sorts as 0 and the TOC is still built
        self.assertIsNone(self.runs["nokeys"]["error"])
        self.assertEqual(toc_of(self.runs["nokeys"])["q_4_vec"], source_rows(self.runs["nokeys"])["dcfbdb6d1031ea8b"]["q_4_vec"])

    def test_one_failed_batch_gives_a_partial_toc(self):
        run = self.runs["mixed"]
        self.assertIsNone(run["error"])
        calls = self.chat.of("mixed")
        # gen_json retries a failed call once (F-T-3, generator.py gen_json): the failing batch is asked twice
        self.assertEqual([call["kind"] for call in calls], ["batch"] * 7 + ["levels"])
        # the failed batch ("Method", chunk 2) is dropped; the others keep their headings
        content = self.entries(("Introduction", (0, 1, 2)), ("Results", (4,)))
        content = json.dumps([{"level": "1", "title": "Introduction", "ids": [FIXTURE_IDS[0], FIXTURE_IDS[1], FIXTURE_IDS[2], FIXTURE_IDS[3], FIXTURE_IDS[4]]},
                              {"level": "1", "title": "Results", "ids": [FIXTURE_IDS[4]]}])
        self.assert_toc_of(run, "dcfbdb6d1031ea8b", content)
        self.assertEqual(run["outcome"]["toc"]["chunk_num"], 1)

    def test_every_chat_failure_gives_no_toc_and_a_successful_range(self):
        # gen_json retries a failed call once (F-T-3): every failing step is asked twice
        for name, kinds in (("allfail", ["batch", "batch"]), ("levelsfail", ["batch", "levels", "levels"])):
            with self.subTest(name):
                run = self.runs[name]
                self.assertIsNone(run["error"])
                self.assertEqual([call["kind"] for call in self.chat.of(name)], kinds)
                self.assertIsNone(toc_of(run))
                self.assertEqual(run["log"]["events"], ["create_idx", "insert", "insert"])
                # no TOC chunk inserted, none credited, none reported; the text path is complete
                self.assertNotIn("toc", run["outcome"])
                self.assertNotIn("credit", run["outcome"])
                self.assertEqual(run["outcome"]["chunk_count"], 6)
                self.assertEqual(len(run["log"]["checkpoint"]), 1)

    def test_a_chat_failure_is_not_cached_and_the_rerun_calls_the_model(self):
        # Fork F-T-3 (rag/graphrag/utils.py, generator.py gen_json): an error answer is never cached, so the
        # rerun takes the cached batch answer, calls the model for the levels and gets its TOC
        rerun = self.runs["levelsfail_rerun"]
        self.assertIsNone(rerun["error"])
        self.assertEqual([call["kind"] for call in self.chat.of("levelsfail_rerun")], ["levels"])
        self.assertIsNotNone(toc_of(rerun))
        self.assertEqual(rerun["log"]["cache"], ["GET", "GET", "PUT"])

    def test_an_escaping_exception_fails_the_range_after_the_insert(self):
        cases = {"emptypage": ("IndexError", "runtime_failure:IndexError:rag.svr.task_executor_refactor.task_handler", 0),
                 "unresolvable": ("SideEffectDenied", "chat_model_ref", 0),
                 # the HTTP client's task group wraps the BaseException; it still escapes gen_toc_from_text
                 "denied": ("BaseExceptionGroup", "runtime_failure:BaseExceptionGroup:anyio._backends._asyncio", 0)}
        for name, (kind, code, calls) in cases.items():
            with self.subTest(name):
                run = self.runs[name]
                self.assertEqual((run["error"][0], run["error"][2]), (kind, code))
                # the fork's order: the text is inserted (and the vision step would have run) first
                self.assertEqual(run["log"]["events"], ["create_idx", "insert", "insert"])
                self.assertEqual(len(self.chat.of(name)), calls)
                self.assertIsNone(run["outcome"])

    def test_a_failed_toc_insert_fails_the_range(self):
        run = self.runs["tocinsertfails"]
        self.assertEqual(run["error"][0], "Exception")
        self.assertIn("Insert chunk error", run["error"][1])
        self.assertIsNone(run["outcome"])
        self.assertEqual(len(run["log"]["inserts"]), 3)

    def test_the_title_filter_runs_the_forks_tokenizer(self):
        # "-1", numeric-only and over-long titles are dropped by run_toc_from_text (rag_tokenizer under isolate())
        run = self.runs["noisy"]
        self.assertIsNone(run["error"])
        levels = [call for call in self.chat.of("noisy") if call["kind"] == "levels"]
        self.assertEqual(len(levels), 1)
        self.assertEqual(ast.literal_eval(levels[0]["user"]), ["Introduction", "Results"])
        titles = [entry["title"] for entry in json.loads(toc_of(run)["content_with_weight"])]
        self.assertEqual(titles, ["Introduction", "Results"])

    def test_importing_the_toc_modules_runs_no_new_process(self):
        # task_handler and post_processor are imported by load_index_modules; the process record after the
        # fork is loaded is the record after every run (no import-time or TOC-time side effect)
        # (the library probes the fork's earlier imports make; which of them run varies with the image's caches)
        self.assertLessEqual({entry["program"] for entry in self.loaded}, {"/sbin/ldconfig", "fc-list", "uname"})
        for run in self.runs.values():
            self.assertEqual(run["executed"], self.loaded, run["name"])

    def test_a_rerun_within_the_cache_lifetime_reuses_the_answers(self):
        first, second = self.runs["rerun1"], self.runs["rerun2"]
        self.assertEqual(len(self.chat.of("rerun1")), 2)
        self.assertEqual(self.chat.of("rerun2"), [])
        self.assertEqual(second["log"]["cache"], ["GET", "GET"])
        self.assertEqual(toc_of(first)["id"], toc_of(second)["id"])
        self.assertEqual(second["outcome"]["cache_errors"], 0)

    def test_the_toc_never_carries_the_vision_stamp(self):
        # F-T-2 (task_handler.py:1011): the TOC copies the last row with text vectors from the snapshot
        # taken before the vision step, so whether its model calls end before or after the stamp, its
        # payload is the same
        stamped, unstamped = self.runs["stamped"], self.runs["unstamped"]
        for run in (stamped, unstamped):
            self.assertIsNone(run["error"])
            self.assertIn("vision-stamped", run["log"]["events"])
            self.assertEqual(run["log"]["events"][-1], "insert")  # the TOC insert follows the vision step
            self.assertNotIn("source_region_provenance", toc_of(run))
        self.assertEqual(toc_of(stamped), toc_of(unstamped))
        # the text points were inserted before the stamp, so none of them carries it
        for run in (stamped, unstamped):
            self.assertTrue(all("source_region_provenance" not in c for batch in run["log"]["inserts"][:-1] for c in batch))

    def test_a_failed_insert_is_reported_only_after_the_whole_toc_build(self):
        # round-1 finding 18, corrected by the slice T-b review (finding 6): the TOC thread cannot be
        # cancelled and asyncio.run joins the default executor, so the range reports the insert failure only
        # after the whole run_toc_from_text has finished: every batch, then the levels call. Those chat calls
        # (and their cache writes) go out after the insert has already failed.
        run = self.runs["delayedfail"]
        self.assertEqual(run["error"][2], "parser_failure")
        self.assertGreaterEqual(run["seconds"], 2.9)
        self.assertEqual([call["kind"] for call in self.chat.of("delayedfail")], ["batch", "levels"])


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class TocOracleFixtureTests(unittest.TestCase):
    def test_toc_cases_fixture_is_what_the_vendored_fork_computes(self):
        # Go's TOCChunkID is pinned against this file (forkindex toc_test.go).
        process = subprocess.run([sys.executable, "-B", str(Path(HERE) / "harness" / "gen_toc_cases.py")],
                                 capture_output=True, timeout=600)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])
        self.assertEqual(json.loads(process.stdout), json.loads((Path(HERE) / "testdata" / "toc_cases.json").read_bytes()))


if __name__ == "__main__":
    unittest.main()
