"""The LLM chunk extras in parse mode (P-PARSERS T2 design sections 5.1, 7 and 9): the chat slot's adapters, the
effective chat id, no LLM cache, and the error layers, in the lab runtime.

The A pins call the adapters in a child that loads the fork as parse mode does. The other pins run the real
`canonical.main()` in a child on a real fork-canonical.v2 request from stdin (LAUNCHER) with stand-ins outside the code
under test: the layout parser's output (`rag.app.naive.Pdf`, one section per entry of SPEC["sections"]) and the
provider (a local OpenAI-compatible server in this process). The child exits by itself; the parent bounds it with a
hard kill.
"""
import http.server
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import canonical as c
from test_canonical import CHAT_REF, DOC_CHAT_REF, IMAGE_REF, LAB_RUNTIME, chat_slot, fixture

HERE = str(Path(c.__file__).resolve().parent)
BOUND = 180
KEYWORDS = "Extract the most important keywords/phrases"
QUESTIONS = "questions about a given piece of text content"
# One section per chunk (chunk_token_num 8 keeps each section its own chunk); each holds one marker.
SECTIONS = ["MARKER%d explains the meridian chart of section %d in plain words for the reader, with one more clause." % (i, i)
            for i in range(4)]


class Provider:
    """An OpenAI-compatible /v1/chat/completions server on loopback. `answer(index, text)` returns (status, reply)
    for the index-th request and its message text; it may block. A status of 307 redirects to the reply (a URL).
    Records each request's text, model and Authorization header."""

    def __init__(self, answer):
        self.answer = answer
        self.requests = []
        self.lock = threading.Lock()
        self.closed = threading.Event()
        provider = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                texts = []
                for message in body.get("messages", []):
                    content = message.get("content")
                    parts = content if isinstance(content, list) else [{"type": "text", "text": content}]
                    texts.extend(part.get("text", "") for part in parts if isinstance(part, dict) and part.get("type") == "text")
                text = "\n".join(t for t in texts if isinstance(t, str))
                with provider.lock:
                    index = len(provider.requests)
                    provider.requests.append({"text": text, "model": body.get("model"),
                                              "authorization": self.headers.get("Authorization")})
                status, reply = provider.answer(index, text)
                if status == 307:
                    self.send_response(307)
                    self.send_header("Location", reply)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if status == "close":
                    # L2d: the connection ends without a response (no JSON body in the client's error).
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                if status is None:
                    # Hold the request open until the peer closes it (L4's pending sibling).
                    try:
                        self.rfile.read(1)  # blocks until the peer closes the connection
                    except OSError:
                        pass
                    provider.closed.set()
                    return
                payload = (json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": body.get("model", ""),
                                       "choices": [{"index": 0, "message": {"role": "assistant", "content": reply},
                                                    "finish_reason": "stop"}],
                                       "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
                           if status == 200 else json.dumps({"error": {"message": reply, "type": "stub"}})).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                self.wfile.flush()

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}/v1"

    def texts(self, *needles):
        return [r for r in self.requests if all(n in r["text"] for n in needles)]


def by_marker(keywords=lambda i: (200, "kw-%d-a, kw-%d-b" % (i, i)), questions=lambda i: (200, "Q-%d-1?\nQ-%d-2?" % (i, i))):
    """A reply by content, never by arrival order (D7): the extra from its template phrase, the chunk from its marker."""
    def answer(index, text):
        markers = [i for i in range(len(SECTIONS)) if "MARKER%d " % i in text]
        if len(markers) != 1:
            return 400, "not exactly one marker"
        i = markers[0]
        if KEYWORDS in text:
            return keywords(i)
        if QUESTIONS in text:
            return questions(i)
        return 400, "unknown extra"
    return answer


def ok(text):
    return 200, text


def extras_request(base, parser_config=None, llm_id=CHAT_REF, slot=None, image=None):
    """A DeepDOC parse request running the given extras, with the tenant's llm_id and Go's chat slot for the
    effective id (the stand-in Pdf supplies the layout)."""
    request = fixture()
    task = request["task"]
    task["type"] = "pdf"
    task["llm_id"] = llm_id
    task["parser_config"] = dict({"layout_recognize": "DeepDOC", "chunk_token_num": 8}, **(parser_config or {}))
    ref = c.chat_llm_id(task["parser_config"], llm_id)
    request["chat_model_config"] = dict(chat_slot(ref, api_base=base, llm_name="chat-x"), **(slot or {}))
    if image is not None:
        task["img2txt_id"] = IMAGE_REF
        request["image_model_config"] = image
    return request


LAUNCHER = r"""
import json, os, sys
ARGS = list(sys.argv)  # the fork's loader rewrites sys.argv
sys.path.insert(0, ARGS[1])
SPEC = json.loads(ARGS[2])
import canonical, canonical_bootstrap as bootstrap, canonical_index as ci

def note(record):
    with open(SPEC["log"], "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")

real_isolate = bootstrap.isolate
def isolate(*args, **kwargs):
    # The test process's retry bounds (L2a), set after the mode clears the environment.
    result = real_isolate(*args, **kwargs)
    os.environ.update(SPEC.get("env", {}))
    return result
bootstrap.isolate = isolate
if SPEC.get("key_file"):
    # S5: a real-looking key file at the chat key path; stub mode must never open it.
    ci.CHAT_KEY_FILE = SPEC["key_file"]
if SPEC.get("no_endpoint"):
    # A3: the chat endpoint is not admitted.
    ci.chat_endpoint = lambda request: None
real_tenant_row = bootstrap.TenantRow
class RecordedTenantRow(real_tenant_row):
    def __init__(self, task):
        super().__init__(task)
        note({"tenant_row_llm_id": task.get("llm_id")})
bootstrap.TenantRow = RecordedTenantRow

load = bootstrap.load_chunk_service

def with_stand_ins(request, capture, metadata, progress):
    note({"request_task_llm_id": request["task"].get("llm_id")})
    build, provenance = load(request, capture, metadata, progress)
    from rag.app import naive

    class StandInPdf:
        # rag.app.naive.Pdf for by_deepdoc: one text block per section, one per page.
        def __call__(self, filename, binary=None, from_page=0, to_page=100000, zoomin=3, callback=None,
                     separate_tables_figures=False):
            return [(text, "@@%d\t10.0\t190.0\t20.0\t80.0##" % (i + 1)) for i, text in enumerate(SPEC["sections"])], []

        def crop(self, text, ZM=3, need_position=False):
            return (None, []) if need_position else None

        @staticmethod
        def remove_tag(txt):
            import re
            return re.sub(r"@@[\t0-9.-]+?##", "", txt)

    if SPEC.get("outlines"):
        # M3: the PDF outline naive.chunk reads from the parser (rag/app/naive.py:1686-1687).
        StandInPdf.outlines = [tuple(o) for o in SPEC["outlines"]]
    naive.Pdf = StandInPdf
    if SPEC.get("record_metadata_answers"):
        # L2c: each raw metadata answer and what the vendored enforce_metadata_schema permits of it.
        from rag.svr.task_executor_refactor import chunk_post_processor as cpp
        from common.metadata_utils import enforce_metadata_schema
        real_gen = cpp.gen_metadata
        async def recorded_gen(chat_mdl, schema, content):
            answer = await real_gen(chat_mdl, schema, content)
            note({"metadata_answer": answer, "permitted": enforce_metadata_schema(answer, schema)[0]})
            return answer
        cpp.gen_metadata = recorded_gen
    if SPEC.get("tokenize_raises"):
        # L5: an ordinary Exception inside a chunk task (the keywords path tokenizes the reply).
        from rag.svr.task_executor_refactor import chunk_post_processor as cpp
        class Raising:
            def tokenize(self, text):
                raise RuntimeError("tokenize stand-in")
        cpp.rag_tokenizer = Raising()
    return build, provenance

bootstrap.load_chunk_service = with_stand_ins
raise SystemExit(canonical.main())
"""


def launch(request, spec, bound=BOUND):
    """Run LAUNCHER on request; returns (exit code, stdout, stderr, seconds, log records)."""
    log = tempfile.mktemp(prefix="extras-", dir="/tmp")
    spec = dict({"sections": SECTIONS}, **spec, log=log)
    started = time.monotonic()
    try:
        process = subprocess.run([sys.executable, "-B", "-c", LAUNCHER, HERE, json.dumps(spec)],
                                 input=json.dumps(request).encode(), capture_output=True, timeout=bound)
    except subprocess.TimeoutExpired:
        raise AssertionError("the parse hung: the child was killed at the %d s bound" % bound)
    records = []
    if os.path.exists(log):
        with open(log, encoding="utf-8") as stream:
            records = [json.loads(line) for line in stream if line.strip()]
    return process.returncode, process.stdout, process.stderr, time.monotonic() - started, records


def chunks_by_marker(stdout):
    out = {}
    for chunk in json.loads(stdout)["chunks"]:
        markers = [i for i in range(len(SECTIONS)) if "MARKER%d " % i in chunk["content_with_weight"]]
        if len(markers) == 1:
            out[markers[0]] = chunk
    return out


A_SCRIPT = r"""
import io, json, sys
ARGS = list(sys.argv)
sys.path.insert(0, ARGS[1])
REQUEST = json.loads(ARGS[2])
MODE = ARGS[3]
import canonical as c, canonical_bootstrap as b, canonical_index as ci
b.isolate()
request, binary = c.read_request(io.BytesIO(json.dumps(REQUEST).encode()))
for endpoint in (ci.image_endpoint(request), ci.chat_endpoint(request)):
    if endpoint is not None:
        b.allow_endpoint(*endpoint)
if MODE == "foreign_cpp":
    # A5: chunk_post_processor as a stand-in from outside the vendor tree.
    import lab_imports
    real_activate = lab_imports.activate
    def activate(*args, **kwargs):
        result = real_activate(*args, **kwargs)
        from rag.svr.task_executor_refactor import chunk_post_processor
        chunk_post_processor.__file__ = "/tmp/elsewhere/chunk_post_processor.py"
        return result
    lab_imports.activate = activate
out = {}
try:
    build, _ = b.load_chunk_service(request, c.Closed(), c.Closed(), c.progress)
    out["loaded"] = True
except BaseException as error:
    out["loaded"] = type(error).__name__ + ":" + str(error)
    print("RESULT:" + json.dumps(out))
    raise SystemExit(0)
from rag.svr.task_executor_refactor import chunk_post_processor as cpp
from common.constants import LLMType

def outcome(fn, *args, **kwargs):
    try:
        value = fn(*args, **kwargs)
    except BaseException as error:
        return [type(error).__name__, str(error)]
    return ["value", value if isinstance(value, dict) else repr(value)]

tenant, ref = request["scope"]["tenant_id"], request["chat_model_config"]["ref"]
out["lookups"] = {name: outcome(cpp.resolve_model_config, *args) for name, args in {
    "exact": (tenant, LLMType.CHAT, ref), "another tenant": ("other", LLMType.CHAT, ref),
    "another type": (tenant, LLMType.IMAGE2TEXT, ref), "another ref": (tenant, LLMType.CHAT, "other@default@P")}.items()}
out["cache"] = [outcome(cpp.get_llm_cache, "m", "text", "keywords", {"topn": 3}),
                outcome(cpp.set_llm_cache, "m", "text", "answer", "keywords", {"topn": 3})]
out["cache_replaced"] = cpp.get_llm_cache is b.no_llm_cache and cpp.set_llm_cache is b.no_llm_cache
config = cpp.resolve_model_config(tenant, LLMType.CHAT, ref)
bundle = outcome(lambda: type(cpp.LLMBundle(tenant, config, lang="English").mdl).__name__)
out["chat_model"] = bundle
if request["image_model_config"] is not None:
    from deepdoc.parser import figure_parser
    image = figure_parser.get_tenant_default_model_by_type(tenant, LLMType.VISION)
    out["image_model"] = outcome(lambda: type(figure_parser.LLMBundle(tenant, image, lang="English").mdl).__name__)
print("RESULT:" + json.dumps(out, default=str))
"""


def run_a(request, mode="plain"):
    process = subprocess.run([sys.executable, "-B", "-c", A_SCRIPT, HERE, json.dumps(request), mode],
                             capture_output=True, timeout=600)
    result = [line for line in process.stdout.decode().splitlines() if line.startswith("RESULT:")]
    if process.returncode != 0 or not result:
        raise AssertionError(process.stderr.decode()[-3000:])
    return json.loads(result[-1][len("RESULT:"):])


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class AdapterTests(unittest.TestCase):
    """A1, A4, A5: the adapters of the chat slot, called directly in a child that loads parse mode."""

    def test_a1_lookup_answers_exactly_the_slot(self):
        out = run_a(extras_request("http://127.0.0.1:9/v1", {"auto_keywords": 3}))
        self.assertIs(out["loaded"], True)
        exact = out["lookups"]["exact"]
        self.assertEqual(exact[0], "value")
        self.assertEqual({k: exact[1][k] for k in ("llm_factory", "llm_name", "model_type", "api_key", "max_tokens")},
                         {"llm_factory": "OpenAI-API-Compatible", "llm_name": "chat-x", "model_type": "chat",
                          "api_key": "lab-chat-stub-no-key", "max_tokens": 8192})
        self.assertNotIn("ref", exact[1])
        self.assertNotIn("mode", exact[1])
        for name in ("another tenant", "another type", "another ref"):
            with self.subTest(name):
                self.assertEqual(out["lookups"][name][0], "SideEffectDenied")
        # C1's adapter half: no cache, a miss and a write that does nothing.
        self.assertEqual(out["cache"], [["value", "None"], ["value", "None"]])
        self.assertIs(out["cache_replaced"], True)

    def test_a4_both_slots_build(self):
        # A4: a task with figures and extras carries both slots; model construction is installed once and both build.
        from test_canonical_figure import image_slot
        out = run_a(extras_request("http://127.0.0.1:9/v1", {"auto_keywords": 3}, image=image_slot("http://127.0.0.1:9/v1")))
        self.assertIs(out["loaded"], True)
        self.assertEqual(out["chat_model"][0], "value")
        self.assertEqual(out["image_model"], ["value", "'OpenAI_APICV'"])

    def test_a5_chunk_post_processor_origin(self):
        out = run_a(extras_request("http://127.0.0.1:9/v1", {"auto_keywords": 3}), "foreign_cpp")
        self.assertEqual(out["loaded"], "BoundaryError:executor_origin")


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class ExtrasParseTests(unittest.TestCase):
    """S5, A2, A3, B1, C1, C2, E1, L1b, L3a through the real main."""

    def provider(self, answer):
        provider = Provider(answer)
        self.addCleanup(provider.close)
        return provider

    def test_a3_c1_e1_s5_keywords_and_questions_per_chunk(self):
        # A3 (first cell), C1, E1, S5: a keywords-and-questions parse against the local stub completes under parse
        # isolation with no Redis; each chunk holds its own reply; stub mode sends the placeholder and never opens the
        # key file at the chat key path.
        provider = self.provider(by_marker())
        with tempfile.NamedTemporaryFile("w", suffix="-key", dir="/tmp", delete=False) as key:
            key.write("real-key-never-sent\n")
        request = extras_request(provider.base, {"auto_keywords": 2, "auto_questions": 2})
        code, stdout, stderr, _, _ = launch(request, {"key_file": key.name})
        self.assertEqual((code, stderr), (0, b""), stderr)
        chunks = chunks_by_marker(stdout)
        self.assertEqual(sorted(chunks), [0, 1, 2, 3])
        for i, chunk in chunks.items():
            with self.subTest(chunk=i):
                self.assertEqual(chunk["important_kwd"], ["kw-%d-a" % i, "kw-%d-b" % i])
                self.assertEqual(chunk["question_kwd"], ["Q-%d-1?" % i, "Q-%d-2?" % i])
                self.assertTrue(chunk["important_tks"].startswith("kw "), chunk["important_tks"])
                self.assertIn(str(i), chunk["question_tks"])
        self.assertEqual(len(provider.requests), 8)
        # U12, no call failed.
        self.assertEqual(json.loads(stdout)["extras_failures"], {"keywords": 0, "questions": 0, "metadata": 0})
        self.assertEqual({r["authorization"] for r in provider.requests}, {"Bearer lab-chat-stub-no-key"})
        self.assertEqual({r["model"] for r in provider.requests}, {"chat-x"})

    def test_a3_endpoint_not_admitted(self):
        provider = self.provider(by_marker())
        code, stdout, stderr, _, _ = launch(extras_request(provider.base, {"auto_keywords": 2}), {"no_endpoint": True})
        # The audit hook's denial of the connect, inside the async client's exception group (as L4).
        self.assertEqual(code, 1)
        self.assertTrue(stderr.startswith(b"canonical: runtime_failure:BaseExceptionGroup:"), stderr)
        self.assertEqual(provider.requests, [])

    def test_a2_l1b_no_chat_class(self):
        # A2, L1b: a resolved model the sidecar cannot build fails the document by name.
        code, stdout, stderr, _, _ = launch(extras_request("http://127.0.0.1:9/v1", {"auto_keywords": 2},
                                                           slot={"llm_factory": "NoSuchFactory"}), {})
        self.assertEqual((code, stderr), (1, b"canonical: chat_model_construction\n"), stderr)

    def test_b1_document_llm_id(self):
        # B1: the document's llm_id names the model the extras call; the request's task and the tenant row keep the
        # tenant's id.
        provider = self.provider(by_marker())
        request = extras_request(provider.base, {"auto_keywords": 2, "llm_id": DOC_CHAT_REF}, slot={"llm_name": "doc-chat"})
        self.assertEqual(request["chat_model_config"]["ref"], DOC_CHAT_REF)
        code, stdout, stderr, _, records = launch(request, {})
        self.assertEqual((code, stderr), (0, b""), stderr)
        self.assertEqual({r["model"] for r in provider.requests}, {"doc-chat"})
        self.assertIn({"request_task_llm_id": CHAT_REF}, records)
        self.assertIn({"tenant_row_llm_id": CHAT_REF}, records)

    def test_c2_identical_chunks_each_ask(self):
        # C2: two chunks with identical text in one range: two requests, the same text.
        provider = self.provider(by_marker())
        sections = [SECTIONS[0], SECTIONS[0], SECTIONS[1]]
        code, stdout, stderr, _, _ = launch(extras_request(provider.base, {"auto_keywords": 2}), {"sections": sections})
        self.assertEqual((code, stderr), (0, b""), stderr)
        same = provider.texts("MARKER0 ", KEYWORDS)
        self.assertEqual(len(same), 2)
        self.assertEqual(same[0]["text"], same[1]["text"])

    def test_l3a_empty_replies_leave_no_field(self):
        # L3a: an empty keywords or questions reply leaves that chunk without the field.
        provider = self.provider(by_marker(keywords=lambda i: ok("" if i == 1 else "kw-%d" % i),
                                           questions=lambda i: ok("" if i == 2 else "Q-%d?" % i)))
        code, stdout, stderr, _, _ = launch(extras_request(provider.base, {"auto_keywords": 2, "auto_questions": 2}), {})
        self.assertEqual((code, stderr), (0, b""), stderr)
        chunks = chunks_by_marker(stdout)
        self.assertNotIn("important_kwd", chunks[1])
        self.assertNotIn("important_tks", chunks[1])
        self.assertNotIn("question_kwd", chunks[2])
        self.assertNotIn("question_tks", chunks[2])
        self.assertEqual((chunks[0]["important_kwd"], chunks[2]["important_kwd"], chunks[1]["question_kwd"]),
                         (["kw-0"], ["kw-2"], ["Q-1?"]))


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class ExtrasFailureTests(unittest.TestCase):
    """L2a, L4, L5: provider errors, a denial inside a chunk task, an ordinary exception."""

    def provider(self, answer):
        provider = Provider(answer)
        self.addCleanup(provider.close)
        return provider

    def test_l2a_provider_error_skips_the_chunk(self):
        # L2a: the stub answers 500 for one chunk's keywords, always; with one retry the stub sees 2 requests for it,
        # that chunk gets no field, the others have theirs, and the parse succeeds.
        provider = self.provider(by_marker(keywords=lambda i: (500, "stub exploded") if i == 2 else ok("kw-%d" % i)))
        code, stdout, stderr, _, _ = launch(extras_request(provider.base, {"auto_keywords": 2}),
                                            {"env": {"LLM_MAX_RETRIES": "1", "LLM_BASE_DELAY": "0.01"}})
        self.assertEqual((code, stderr), (0, b""), stderr)
        chunks = chunks_by_marker(stdout)
        self.assertNotIn("important_kwd", chunks[2])
        self.assertEqual([chunks[i]["important_kwd"] for i in (0, 1, 3)], [["kw-0"], ["kw-1"], ["kw-3"]])
        self.assertEqual(len(provider.texts("MARKER2 ", KEYWORDS)), 2)
        # U12, some failed: the one chunk is counted; the chunks are the fork's.
        self.assertEqual(json.loads(stdout)["extras_failures"], {"keywords": 1, "questions": 0, "metadata": 0})

    def test_u12_every_call_failed_is_counted_and_the_parse_succeeds(self):
        # U12, all failed: every keywords call ends in the provider error; no chunk has keywords, the document
        # parses (as in the fork), and the count is every chunk.
        provider = self.provider(by_marker(keywords=lambda i: (500, "stub exploded")))
        code, stdout, stderr, _, _ = launch(extras_request(provider.base, {"auto_keywords": 2}),
                                            {"env": {"LLM_MAX_RETRIES": "1", "LLM_BASE_DELAY": "0.01"}})
        self.assertEqual((code, stderr), (0, b""), stderr)
        chunks = chunks_by_marker(stdout)
        self.assertFalse(any("important_kwd" in chunk for chunk in chunks.values()))
        self.assertEqual(json.loads(stdout)["extras_failures"], {"keywords": len(SECTIONS), "questions": 0, "metadata": 0})

    def test_l4_denial_in_a_chunk_task_with_a_pending_sibling(self):
        # L4: one chunk's request is redirected to a host that is not admitted while a sibling's request is held open;
        # the child ends non-zero by itself, well inside the bound, and closes the held connection.
        arrived = threading.Event()

        def answer(index, text):
            if "MARKER1 " in text:
                arrived.set()
                return None, ""
            if "MARKER0 " in text:
                arrived.wait(30)
                return 307, "http://192.0.2.1:9/v1/chat/completions"
            return 200, "kw"
        provider = self.provider(answer)
        code, stdout, stderr, seconds, _ = launch(extras_request(provider.base, {"auto_keywords": 2}), {}, bound=60)
        self.assertTrue(arrived.is_set(), "the sibling's request never arrived")
        self.assertNotEqual(code, 0)
        # The async client's connect wraps the audit hook's denial in an exception group (design 9.5 L4, INFERRED
        # there, observed here): failure_code names the group. failure_code is shared by every mode and stays
        # unchanged; the document fails either way (reported as an open item).
        self.assertTrue(stderr.startswith(b"canonical: runtime_failure:BaseExceptionGroup:"), stderr)
        self.assertTrue(provider.closed.wait(10), "the held connection was not closed")
        print("L4: exit %d after %.1f s" % (code, seconds), file=sys.stderr)

    def test_l5_ordinary_exception_in_a_chunk_task(self):
        # L5: an ordinary Exception inside a chunk task fails the parse as runtime_failure; nothing is asked after.
        provider = self.provider(by_marker(keywords=lambda i: ok("kw-%d" % i)))
        code, stdout, stderr, _, _ = launch(extras_request(provider.base, {"auto_keywords": 2}), {"tokenize_raises": True})
        self.assertEqual(code, 1)
        self.assertTrue(stderr.startswith(b"canonical: runtime_failure:RuntimeError:"), stderr)
        count = len(provider.requests)
        time.sleep(2)
        self.assertEqual(len(provider.requests), count)
        self.assertLessEqual(count, len(SECTIONS))


METADATA = "Metadata extraction expert"
FIELDS = [{"key": "author", "description": "the author"}]
BUILT_IN = [{"key": "file_name", "description": ""}, {"key": "update_time", "description": ""}]


def writes_of(stdout):
    return json.loads(stdout).get("document_metadata_writes")


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class MetadataWriteTests(unittest.TestCase):
    """M3 and the metadata error layers L2b, L2c, L2d, L3b (P-PARSERS T2 9.4, 9.5) through the real main."""

    def provider(self, answer):
        provider = Provider(answer)
        self.addCleanup(provider.close)
        return provider

    def metadata_answer(self, per_chunk):
        def answer(index, text):
            markers = [i for i in range(len(SECTIONS)) if "MARKER%d " % i in text]
            if METADATA not in text or len(markers) != 1:
                return 400, "not a metadata request for one chunk"
            return per_chunk(markers[0])
        return answer

    def test_m3_three_writers_in_fork_order(self):
        # M3: the fork's real build_chunks with a stub model calls the outline, extracted and built-in writers once
        # each, in that order, on one capture.
        provider = self.provider(self.metadata_answer(lambda i: ok(json.dumps({"author": "A%d" % i}))))
        request = extras_request(provider.base, {"enable_metadata": True, "metadata": FIELDS, "built_in_metadata": BUILT_IN})
        code, stdout, stderr, _, _ = launch(request, {"outlines": [["Intro", 0, 1], ["Part", 1, 2]]})
        self.assertEqual((code, stderr), (0, b""), stderr)
        writes = writes_of(stdout)
        self.assertEqual([w["writer"] for w in writes], ["outline", "extracted", "built_in"])
        self.assertEqual(writes[0]["meta"], {"outline": [{"ord": 0, "title": "Intro", "depth": 0, "page": 1},
                                                         {"ord": 1, "title": "Part", "depth": 1, "page": 2}]})
        self.assertIn(writes[1]["meta"]["author"], {"A%d" % i for i in range(len(SECTIONS))})
        self.assertEqual(set(writes[1]["schema"]["properties"]), {"author", "file_name", "update_time"})
        self.assertEqual(writes[2]["meta"]["file_name"], "unit.pdf")
        self.assertRegex(writes[2]["meta"]["update_time"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        self.assertEqual(len(provider.requests), len(SECTIONS))

    def test_l2b_closed_schema_provider_error(self):
        # L2b: a closed schema (a metadata list) and the stub's 500 with a JSON body on every chunk: the body's key
        # `error` is undeclared and refused, so there is no extracted write; the built-in write is there.
        provider = self.provider(self.metadata_answer(lambda i: (500, "stub exploded")))
        request = extras_request(provider.base, {"enable_metadata": True, "metadata": FIELDS,
                                                 "built_in_metadata": [{"key": "file_name", "description": ""}]})
        code, stdout, stderr, _, _ = launch(request, {"env": {"LLM_MAX_RETRIES": "1", "LLM_BASE_DELAY": "0.01"}})
        self.assertEqual((code, stderr), (0, b""), stderr)
        self.assertEqual(writes_of(stdout), [{"writer": "built_in", "meta": {"file_name": "unit.pdf"}}])
        self.assertEqual(json.loads(stdout)["extras_failures"], {"keywords": 0, "questions": 0, "metadata": len(SECTIONS)})

    def test_l2c_open_schema_provider_error_is_metadata(self):
        # L2c: an open schema (a JSON schema object without additionalProperties false) and the same 500: the error
        # text's JSON body is what the vendored enforce_metadata_schema permits, and it is the extracted write.
        provider = self.provider(self.metadata_answer(lambda i: (500, "stub exploded")))
        schema = {"type": "object", "properties": {"author": {"type": "string", "description": "the author"}}}
        request = extras_request(provider.base, {"enable_metadata": True, "metadata": schema})
        code, stdout, stderr, _, records = launch(request, {"env": {"LLM_MAX_RETRIES": "1", "LLM_BASE_DELAY": "0.01"},
                                                            "record_metadata_answers": True})
        self.assertEqual((code, stderr), (0, b""), stderr)
        permitted = [r["permitted"] for r in records if "permitted" in r]
        self.assertEqual(len(permitted), len(SECTIONS))
        self.assertTrue(all("**ERROR**" in r["metadata_answer"] for r in records if "metadata_answer" in r))
        writes = writes_of(stdout)
        self.assertEqual([w["writer"] for w in writes], ["extracted"])
        self.assertTrue(permitted[0])
        self.assertIn("error", permitted[0])
        self.assertEqual(writes[0]["meta"], permitted[0])

    def test_l2d_open_schema_error_without_json(self):
        # L2d: the provider closes the connection: the error text holds no JSON body, so nothing is extracted.
        provider = self.provider(self.metadata_answer(lambda i: ("close", "")))
        schema = {"type": "object", "properties": {"author": {"type": "string", "description": "the author"}}}
        request = extras_request(provider.base, {"enable_metadata": True, "metadata": schema})
        code, stdout, stderr, _, _ = launch(request, {"env": {"LLM_MAX_RETRIES": "1", "LLM_BASE_DELAY": "0.01"}})
        self.assertEqual((code, stderr), (0, b""), stderr)
        self.assertIsNone(writes_of(stdout))

    def test_l3b_unreadable_empty_and_refused_answers(self):
        # L3b: "not json" and {} contribute nothing; an undeclared key and an enum violation are refused; the
        # permitted value is the extracted write.
        replies = {0: "not json", 1: "{}", 2: json.dumps({"domain": "TCM", "junk": "x"}), 3: json.dumps({"domain": "Bad"})}
        provider = self.provider(self.metadata_answer(lambda i: ok(replies[i])))
        fields = [{"key": "domain", "description": "the domain", "enum": ["TCM", "Law"]}]
        request = extras_request(provider.base, {"enable_metadata": True, "metadata": fields})
        code, stdout, stderr, _, _ = launch(request, {})
        self.assertEqual((code, stderr), (0, b""), stderr)
        writes = writes_of(stdout)
        self.assertEqual([w["writer"] for w in writes], ["extracted"])
        self.assertEqual(writes[0]["meta"], {"domain": "TCM"})


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class MergeGoldenTests(unittest.TestCase):
    """M7, M14 (P-PARSERS T2 4.4): the merge golden Go's replay is pinned against is what the vendored functions and
    the named limit transformations give now."""

    def test_metadata_writes_cases_are_current(self):
        process = subprocess.run([sys.executable, "-B", str(Path(HERE) / "harness" / "gen_metadata_writes.py")],
                                 capture_output=True, timeout=600)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])
        stored = json.loads((Path(HERE) / "testdata" / "metadata_writes_cases.json").read_bytes())
        self.assertEqual(json.loads(process.stdout), stored)


class OracleCompareTests(unittest.TestCase):
    """F-O3b (P-PARSERS T2 10.6): a dotted ignore path drops one nested payload key on both sides; a plain name keeps
    its meaning. Host and lab (no fork import)."""

    def test_nested_ignore(self):
        sys.path.insert(0, str(Path(HERE) / "harness"))
        import oracle_compare
        def meta(author, update_time):
            return {"id": "doc", "kb_id": "kb", "meta_fields": {"author": author, "update_time": update_time}}
        ignore = {"meta_fields.update_time"}
        self.assertEqual(oracle_compare.compare_payloads(meta("Ann", "T1"), meta("Ann", "T2"), ignore), [])
        self.assertNotEqual(oracle_compare.compare_payloads(meta("Ann", "T1"), meta("Ann", "T2"), set()), [])
        self.assertNotEqual(oracle_compare.compare_payloads(meta("Ann", "T1"), meta("Bob", "T1"), ignore), [])
        self.assertNotEqual(oracle_compare.compare_payloads(meta("Ann", "T1"), meta("Bob", "T1"), set()), [])
        self.assertEqual(oracle_compare.compare_payloads({"a": 1, "b": 2}, {"a": 1, "b": 3}, {"b"}), [])


class OracleFitnessTests(unittest.TestCase):
    """F-FIX and F-O3a (P-PARSERS T2 10.3, 10.6), each with its bite: two markers on one page fail F-FIX; an export
    made with the old filter (no doc-meta collection) fails F-O3a. Host and lab (no fork import)."""

    WINDOWS = [{"task_id": "t0", "from_page": 0, "to_page": 2}, {"task_id": "t1", "from_page": 2, "to_page": 4}]

    def export(self, pages, fork_chunks=None, meta_ids=("doc",), scope=None):
        """A synthetic export: one text point per entry of pages (page number, content)."""
        import tempfile as tf
        d = Path(tf.mkdtemp(prefix="fitness-", dir="/tmp"))
        scope = scope or {"tenant_id": "ten", "kb_id": "kb", "doc_id": "doc"}
        ranges = [dict(w, chunks=(fork_chunks[i] if fork_chunks else [])) for i, w in enumerate(self.WINDOWS)]
        (d / "recording.json").write_text(json.dumps({"scope": scope, "ranges": ranges}))
        text = {"p%d" % i: {"payload": {"id": "c%d" % i, "page_num_int": [page], "content_with_weight": content}}
                for i, (page, content) in enumerate(pages)}
        (d / "text_points.json").write_text(json.dumps(text))
        points = {}
        if meta_ids is not None:
            points["ragflow_doc_meta_" + scope["tenant_id"]] = {"m%d" % i: {"payload": {"id": doc}} for i, doc in enumerate(meta_ids)}
        (d / "vision_points.json").write_text(json.dumps({"collections": {}, "points": points}))
        return str(d)

    def fitness(self):
        sys.path.insert(0, str(Path(HERE) / "harness"))
        import oracle_fitness
        return oracle_fitness

    PAGES = [(1, "Page one text. MARKER-P1-A."), (2, "Page two text. MARKER-P2-A."), (3, "Page three. MARKER-P3-B."),
             (4, "Page four. MARKER-P4-B.")]

    def test_fix_passes_a_fit_fixture_and_the_self_check(self):
        f = self.fitness()
        lab = self.export(self.PAGES)
        fork = self.export(self.PAGES, fork_chunks=[[{"id": "c0"}, {"id": "c1"}], [{"id": "c2"}, {"id": "c3"}]])
        self.assertEqual(f.fix(lab, self_check=fork), [])
        self.assertEqual(f.fix(fork), [])

    def test_fix_bites_on_two_markers_on_one_page(self):
        f = self.fitness()
        pages = [(1, "MARKER-P1-A. MARKER-P2-A."), (1, "Filler. MARKER-P1-A."), (3, "MARKER-P3-B."), (4, "MARKER-P4-B.")]
        failures = f.fix(self.export(pages))
        self.assertTrue(any("2 markers" in x for x in failures), failures)
        self.assertTrue(any("in chunks" in x for x in failures), failures)

    def test_fix_bites_on_a_window_of_one_chunk_and_a_wrong_assignment(self):
        f = self.fitness()
        self.assertTrue(f.fix(self.export(self.PAGES[:3])))
        fork = self.export(self.PAGES, fork_chunks=[[{"id": "c0"}], [{"id": "c1"}, {"id": "c2"}, {"id": "c3"}]])
        failures = f.fix(self.export(self.PAGES), self_check=fork)
        self.assertTrue(failures and "does not reproduce" in failures[0], failures)

    def test_fix_fails_a_chunk_in_no_window(self):
        f = self.fitness()
        failures = f.fix(self.export(self.PAGES + [(9, "MARKER-P9-B")]))
        self.assertTrue(failures and "in no window" in failures[0], failures)

    def test_o3a_and_its_bite(self):
        f = self.fitness()
        self.assertEqual(f.o3a(self.export(self.PAGES)), [])
        # The old filter (before c3a3214e6) left the doc-meta collection out of the lab export altogether.
        self.assertTrue(any("not in the export" in x for x in f.o3a(self.export(self.PAGES, meta_ids=None))))
        self.assertTrue(f.o3a(self.export(self.PAGES, meta_ids=("doc", "other"))))
        self.assertTrue(any("ignore-collections" in x for x in f.o3a(self.export(self.PAGES), ["ragflow_doc_meta_ten"])))


if __name__ == "__main__":
    unittest.main()
