"""Index mode's vision step: request boundary, adapters and call order.

The unit tier uses stubs for the fork (no fork imports, loopback only). The
LAB_RUNTIME tier runs the real fork in a fresh process, because the loader
patches process-wide state.
"""
import asyncio
import base64
import contextlib
import copy
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import canonical as c
import canonical_bootstrap as bootstrap
import canonical_index as ci
from test_canonical import EPUB_PARSE, epub_bytes, epub_fixture
from test_canonical_index import encode, request

# The approved runtime, as test_canonical decides it.
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
REF = "jina-v4@lab@HuggingFace"
PDF = b"%PDF-1.4 unit"
HERE = str(Path(c.__file__).parent)


def vision_config(**changes):
    config = dict(ref=REF, llm_factory="HuggingFace", llm_name="jinaai/jina-embeddings-v4",
                  model_type="vision_retrieval", api_base="http://model-egress:18080", max_tokens=32768,
                  profile="jina_v4_retrieval", runtime_model_name="jinaai/jina-embeddings-v4")
    config.update(changes)
    return config


def vision_request():
    req = request()
    req["task"].update(name="doc.pdf", size=len(PDF), type="pdf", from_page=0, to_page=10, language="English",
                       parser_config=dict(enable_vision_rag=True, vision_retrieval_id=REF),
                       kb_parser_config={})
    req["source"] = dict(name="doc.pdf", sha256=c.sha256(PDF), bytes_b64=base64.b64encode(PDF).decode())
    req["object_keys"] = [["kb", "region-1"]]
    req["vision_model_config"] = vision_config()
    return req


EPUB = epub_bytes()


def epub_vision_request(flag=True) -> dict[str, Any]:
    """An EPUB range with region-only vision: upload type doc, the fork's sentinel task, the adaptive-scope flag."""
    req: dict[str, Any] = vision_request()
    req["task"].update(name="unit.epub", size=len(EPUB), type="doc", from_page=0, to_page=100000000,
                       parser_config=dict(enable_vision_rag=True, vision_retrieval_id=REF, vision_adaptive_scope=flag))
    req["source"] = dict(name="unit.epub", sha256=c.sha256(EPUB), bytes_b64=base64.b64encode(EPUB).decode())
    req["object_keys"] = [["kb", "c1"], ["kb", "c2"]]
    return req


class RequestTests(unittest.TestCase):
    def test_vision_request_decodes_the_source(self):
        parsed, binary = ci.read_index_request(encode(vision_request()))
        self.assertEqual(binary, PDF)
        self.assertIsNone(parsed["source"])  # one resident copy
        self.assertEqual(parsed["object_keys"], [["kb", "region-1"]])

    def test_go_runner_request_is_admitted(self):
        # The vision index request Go's runner sends, pinned byte for byte on the
        # Go side (TestVisionIndexRequestIsWhatTheSidecarReads): this reader must
        # admit it and decode the same source. A drift on either side fails one.
        blob = (Path(HERE) / "testdata" / "go_vision_index_request.json").read_bytes()
        source = json.loads(blob)["source"]
        parsed, binary = ci.read_index_request(blob)
        self.assertEqual(binary, base64.b64decode(source["bytes_b64"]))
        self.assertEqual(c.sha256(binary), source["sha256"])
        self.assertIsNotNone(parsed["vision_model_config"])

    def test_text_only_request_has_no_source(self):
        parsed, binary = ci.read_index_request(encode(request()))
        self.assertIsNone(binary)

    def test_vision_rejections(self):
        def bad_source(r):
            r["source"]["bytes_b64"] = "!!!"
        mutations = {
            "vision_fields": [lambda r: r.update(vision_model_config=None),
                              lambda r: r.update(object_keys=None),
                              lambda r: r.update(source=None),
                              lambda r: (r.update(source=None, object_keys=None))],
            "vision_model_credential": [lambda r: r["vision_model_config"].update(api_key="k")],
            "api_key_payload": [lambda r: r["vision_model_config"].update(api_key_payload="k")],
            "vision_legacy_model": [lambda r: r["vision_model_config"].update(id=7),
                                    lambda r: r["vision_model_config"].update(ref="legacy@HuggingFace")],
            "vision_model_type": [lambda r: r["vision_model_config"].update(model_type="embedding")],
            "vision_model_config": [lambda r: r["vision_model_config"].update(extra=1),
                                    lambda r: r["vision_model_config"].pop("profile"),
                                    lambda r: r["vision_model_config"].pop("runtime_model_name"),
                                    lambda r: r["vision_model_config"].update(max_tokens="1"),
                                    lambda r: r["vision_model_config"].update(llm_name=""),
                                    lambda r: r.update(vision_model_config=[])],
            "model_endpoint": [lambda r: r["vision_model_config"].update(api_base="file:///etc/passwd")],
            "object_keys": [lambda r: r.update(object_keys={"kb": "x"}),
                            lambda r: r.update(object_keys=[["kb"]]),
                            lambda r: r.update(object_keys=[["other", "region-1"]]),
                            lambda r: r.update(object_keys=[["kb", "a"], ["kb", "a"]]),
                            lambda r: r.update(object_keys=[["kb", "k%d" % i] for i in range(c.MAX_OBJECTS + 1)])],
            "identifier": [lambda r: r.update(object_keys=[["kb", "a/b"]]),
                           lambda r: r.update(object_keys=[["kb", 7]])],
            "source_base64": [bad_source],
            "source_digest": [lambda r: r["source"].update(sha256="0" * 64)],
            "envelope_fields": [lambda r: r["source"].update(extra=1)],
            "task_source": [lambda r: r["task"].update(name="other.pdf"), lambda r: r["task"].update(size=1),
                            lambda r: r["task"].update(size=True)],
            "unsupported_type": [lambda r: r["task"].update(type="docx"),
                                 lambda r: (r["task"].update(name="doc.txt"), r["source"].update(name="doc.txt"))],
            "task_config": [lambda r: r["task"].update(parser_config=None),
                            lambda r: r["task"].update(kb_parser_config=[])],
            "task_pages": [lambda r: r["task"].update(to_page=0), lambda r: r["task"].update(from_page=-1),
                           lambda r: r["task"].update(to_page=100001)],
            "task_language": [lambda r: r["task"].update(language=""), lambda r: r["task"].update(language=5)],
        }
        for code, cases in mutations.items():
            for number, mutate in enumerate(cases):
                req = vision_request()
                mutate(req)
                with self.subTest(code=code, case=number), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                    ci.read_index_request(encode(req))

    def test_epub_vision_request_is_admitted_on_the_forks_one_task(self):
        # I1 (reader half): an EPUB's vision inputs with the sentinel range; either naive id, any name case.
        parsed, binary = ci.read_index_request(encode(epub_vision_request()))
        self.assertEqual(binary, EPUB)
        self.assertEqual((parsed["task"]["from_page"], parsed["task"]["to_page"]), (0, 100000000))
        req = epub_vision_request()
        req["task"].update(parser_id="general", name="UNIT.EPUB")
        req["source"]["name"] = "UNIT.EPUB"
        ci.read_index_request(encode(req))
        # The page rule is the EPUB's exact pair, the type rule the one EPUB predicate (I4 for the PDF is
        # test_vision_rejections' to_page 100001).
        def renamed(name):
            return lambda r: (r["task"].update(name=name), r["source"].update(name=name))
        mutations = {
            "task_pages": [lambda r: r["task"].update(to_page=10), lambda r: r["task"].update(from_page=1),
                           lambda r: r["task"].update(to_page=100000001)],
            "unsupported_type": [lambda r: r["task"].update(type="pdf"), lambda r: r["task"].update(type="visual"),
                                 lambda r: r["task"].update(parser_id="book"), renamed("unit.docx")],
        }
        for code, cases in mutations.items():
            for number, mutate in enumerate(cases):
                req = epub_vision_request()
                mutate(req)
                with self.subTest(code=code, case=number), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                    ci.read_index_request(encode(req))

    def test_named_reasons_come_before_the_generic_field_check(self):
        req = vision_request()
        req["vision_model_config"].update(api_key="k", id=3, extra=1)
        with self.assertRaisesRegex(c.BoundaryError, "^vision_model_credential$"):
            ci.read_index_request(encode(req))

    def test_endpoints_admit_the_vision_model_when_it_differs(self):
        req, _ = ci.read_index_request(encode(vision_request()))
        self.assertEqual(ci.endpoints(req), [("forkindex", 18090), ("model-egress", 18080)])
        req["vision_model_config"]["api_base"] = "http://vision-egress:18081"
        self.assertEqual(ci.endpoints(req), [("forkindex", 18090), ("model-egress", 18080), ("vision-egress", 18081)])
        text, _ = ci.read_index_request(encode(request()))
        self.assertEqual(ci.endpoints(text), [("forkindex", 18090), ("model-egress", 18080)])


class InputCapTests(unittest.TestCase):
    def test_cap_is_paired_with_go(self):
        # base64(MAX_SOURCE) + MAX_OUTPUT (64 MiB) + 8 MiB envelope; the Go constant must equal it.
        self.assertEqual(ci.INDEX_MAX_INPUT, 715827884 + 67108864 + 8388608)
        self.assertEqual(ci.INDEX_MAX_INPUT, 791325356)
        # The source bound, as Go's maxSource.
        self.assertEqual(c.MAX_SOURCE, 536870912)
        self.assertEqual(c.MAX_INPUT, 724216492)
        self.assertGreater(ci.INDEX_MAX_INPUT, c.MAX_INPUT)

    def test_boundary_admitted_at_cap_refused_one_byte_more(self):
        body = encode(request())
        with patch.object(ci, "INDEX_MAX_INPUT", len(body) + 40):
            ci.read_index_request(body + b" " * 40)
            with self.assertRaisesRegex(c.BoundaryError, "^input_limit$"):
                ci.read_index_request(body + b" " * 41)

    def run_main(self, blob, canonical_cap, index_cap):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b, canonical_index as ci
canonical.MAX_INPUT = %d
ci.INDEX_MAX_INPUT = %d
b.isolate = lambda mode="canonical": None
b.allow_endpoint = lambda *a: None
raise SystemExit(canonical.main())
""" % (canonical_cap, index_cap)
        process = subprocess.run([sys.executable, "-B", "-c", script, HERE], input=blob, capture_output=True, timeout=20)
        return process.stderr.decode().strip()

    def test_main_reads_up_to_the_largest_cap_and_each_mode_enforces_its_own(self):
        def pad(schema, size):
            head = json.dumps({"schema": schema}).encode()
            return head + b" " * (size - len(head))
        # The index request is larger than the canonical cap: it must not be truncated.
        self.assertEqual(self.run_main(pad("fork-index.v1", 250), 100, 300), "canonical: envelope_fields")
        self.assertEqual(self.run_main(pad("fork-index.v1", 300), 100, 300), "canonical: envelope_fields")
        self.assertEqual(self.run_main(pad("fork-index.v1", 301), 100, 300), "canonical: input_limit")
        # Canonical mode keeps its own cap even though the read reached the index cap.
        self.assertEqual(self.run_main(pad("fork-canonical.v2", 100), 100, 300), "canonical: envelope_fields")
        self.assertEqual(self.run_main(pad("fork-canonical.v2", 101), 100, 300), "canonical: input_limit")
        self.assertEqual(self.run_main(pad("fork-canonical.v2", 250), 100, 300), "canonical: input_limit")


class FakeGateway:
    def __init__(self):
        self.calls = []

    def get_object(self, bucket, key):
        self.calls.append(("get", bucket, key))
        return b"object-bytes"

    def put_object(self, bucket, key, data):
        self.calls.append(("put", bucket, key, data))

    def delete_object(self, bucket, key):
        self.calls.append(("delete", bucket, key))


def storage(vision=True):
    req = vision_request() if vision else request()
    return ci.Storage(gw := FakeGateway(), req), gw


class StorageTests(unittest.TestCase):
    def test_get_serves_only_the_ranges_object_keys(self):
        store, gateway = storage()
        self.assertEqual(store.get(bucket="kb", fnm="region-1"), b"object-bytes")
        self.assertEqual(store.get("kb", "region-1"), b"object-bytes")
        for bucket, key in (("kb", "other"), ("other", "region-1")):
            # BaseException: id2image's `except Exception` cannot swallow it.
            with self.assertRaisesRegex(BaseException, "^object_read$"):
                store.get(bucket=bucket, fnm=key)
        self.assertEqual([call[0] for call in gateway.calls], ["get", "get"])
        self.assertFalse(issubclass(c.SideEffectDenied, Exception))

    def test_get_in_a_text_only_request_serves_nothing(self):
        store, gateway = storage(vision=False)
        with self.assertRaisesRegex(BaseException, "^object_read$"):
            store.get(bucket="kb", fnm="region-1")
        self.assertEqual(gateway.calls, [])

    def test_put_returns_a_value_like_the_real_store(self):
        store, gateway = storage()
        result = store.put(bucket="kb", fnm="unit-1", binary=b"\xff\xd8jpeg", tenant_id="tenant")
        self.assertIsNotNone(result)  # image2id treats None as an upload failure
        self.assertEqual(gateway.calls, [("put", "kb", "unit-1", b"\xff\xd8jpeg")])

    def test_put_refusals(self):
        cases = {
            "object_scope": [dict(bucket="other", fnm="u", binary=b"x", tenant_id="tenant"),
                             dict(bucket="kb", fnm="u", binary=b"x", tenant_id="other"),
                             dict(bucket="kb", fnm="u", binary=b"x", tenant_id=None)],
            "object_key": [dict(bucket="kb", fnm="a/b", binary=b"x", tenant_id="tenant"),
                           dict(bucket="kb", fnm="", binary=b"x", tenant_id="tenant"),
                           dict(bucket="kb", fnm=None, binary=b"x", tenant_id="tenant")],
            "object_bytes": [dict(bucket="kb", fnm="u", binary="text", tenant_id="tenant")],
        }
        store, gateway = storage()
        for code, calls in cases.items():
            for kwargs in calls:
                with self.subTest(code=code, kwargs=kwargs), self.assertRaisesRegex(BaseException, f"^{code}$"):
                    store.put(**kwargs)
        with patch.object(ci, "MAX_OBJECT_BYTES", 3), self.assertRaisesRegex(BaseException, "^object_limit$"):
            store.put(bucket="kb", fnm="u", binary=b"1234", tenant_id="tenant")
        self.assertEqual(gateway.calls, [])

    def test_put_is_refused_outside_a_vision_range(self):
        store, gateway = storage(vision=False)
        with self.assertRaisesRegex(BaseException, "^object_write$"):
            store.put(bucket="kb", fnm="u", binary=b"x", tenant_id="tenant")
        self.assertEqual(gateway.calls, [])

    def test_delete_is_unchanged(self):
        store, gateway = storage(vision=False)
        store.delete("kb", "k", "extra", tenant_id="tenant")
        self.assertEqual(gateway.calls, [("delete", "kb", "k")])


class Loopback(BaseHTTPRequestHandler):
    seen = []
    status = 200
    reply = b"payload"

    def do_GET(self):
        Loopback.seen.append((self.command, self.path, None, None))
        self.send_response(Loopback.status)
        self.send_header("Content-Length", str(len(Loopback.reply)))
        self.end_headers()
        self.wfile.write(Loopback.reply)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        Loopback.seen.append((self.command, self.path, self.headers.get("Content-Type"), body))
        self.send_response(Loopback.status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


class GatewayObjectRouteTests(unittest.TestCase):
    def setUp(self):
        Loopback.seen, Loopback.status, Loopback.reply = [], 200, b"payload"
        self.server = HTTPServer(("127.0.0.1", 0), Loopback)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.gateway = ci.Gateway("http://127.0.0.1:%d" % self.server.server_port)

    def test_get_object_reads_bytes_by_bucket_and_key(self):
        self.assertEqual(self.gateway.get_object("kb", "region-1"), b"payload")
        self.assertEqual(Loopback.seen, [("GET", "/objects/get?bucket=kb&key=region-1", None, None)])

    def test_get_object_refuses_error_and_oversize(self):
        Loopback.status = 403
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.get_object("kb", "k")
        Loopback.status = 200
        with patch.object(ci, "MAX_OBJECT_BYTES", 3), self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.get_object("kb", "k")

    def test_put_object_posts_the_jpeg(self):
        self.gateway.put_object("kb", "unit-1", b"\xff\xd8jpeg")
        self.assertEqual(Loopback.seen, [("POST", "/objects/put?bucket=kb&key=unit-1", "image/jpeg", b"\xff\xd8jpeg")])

    def test_put_object_refusal_is_not_swallowed(self):
        Loopback.status = 409
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.put_object("kb", "unit-1", b"x")


class ProgressTests(unittest.TestCase):
    def test_negative_progress_is_recorded_not_raised(self):
        recorder = ci.ProgressRecorder()
        recorder.progress("task", 0, 10, 0.5, "working")
        recorder.progress("task", 0, 10, msg="no number")
        recorder.progress("task", 0, 10, None, "x")
        recorder.check()
        recorder.progress("task", 0, 10, -1, msg="private document text")  # must not raise
        with self.assertRaisesRegex(BaseException, "^parser_failure$"):
            recorder.check()

    def test_signature_matches_every_vision_call_shape(self):
        recorder = ci.ProgressRecorder()
        import functools
        bound = functools.partial(recorder.progress, "task", 0, 10)
        bound(msg="Loading vision model...")
        bound(-1, msg="positional")
        self.assertTrue(recorder.failed)


def stub_fork():
    """Stub fork modules for index(): records the order and identities of calls."""
    log = SimpleNamespace(events=[], seen={}, script=SimpleNamespace(
        insert_progress=None, insert_result=True, insert_raises=None, vision_raises=None,
        vision_progress=None, vision_enabled=True, embed_raises=None, insert_hook=None,
        toc_chunk=None, toc_raises=None, toc_insert_result=True, toc_insert_progress=None,
        wait_for_toc=False, region_skips={"candidates": 0, "skipped": 0, "skipped_without_text": 0}),
        toc_started=threading.Event())

    class Ctx:
        def __init__(self, task, limiters, callbacks, recording_context):
            self.raw_task = task
            self.tenant_id, self.kb_id, self.doc_id = task["tenant_id"], task["kb_id"], task["doc_id"]
            self.parser_id = task.get("parser_id", "")
            self.parser_config = task.get("parser_config") or {}
            self.language = task.get("language", "Chinese")  # TaskContext.language
            import functools
            self.progress_cb = functools.partial(callbacks.progress, task["id"], task.get("from_page", 0),
                                                 task.get("to_page", -1))

    class Chunks:
        def __init__(self, ctx):
            self.ctx = ctx

        async def insert_chunks(self, task_id, tenant, kb, chunks, append_task_chunk_ids=False):
            if append_task_chunk_ids:
                log.events.append("toc-insert")
                log.seen["engine_at_toc_insert"] = (settings.DOC_ENGINE_QDRANT, settings.QDRANT)
                log.seen["toc_inserted"] = chunks
                log.seen["toc_service"] = self
                if log.script.toc_insert_progress is not None:
                    self.ctx.progress_cb(log.script.toc_insert_progress, msg="toc insert trouble")
                return log.script.toc_insert_result
            log.events.append("insert")
            log.seen["main_service"] = self
            if log.script.wait_for_toc:
                # a TOC thread created before the insert returns starts while it is in progress; wait
                # for that event (bounded), not for a fixed delay a loaded host could outlast
                log.seen["toc_started_during_insert"] = await asyncio.to_thread(log.toc_started.wait, 30)
            if log.script.insert_hook is not None:
                log.script.insert_hook(log)
            log.seen["inserted"] = chunks
            for chunk in chunks:
                chunk["q_4_vec"] = [0.0]
            if log.script.insert_progress is not None:
                self.ctx.progress_cb(log.script.insert_progress, msg="insert trouble")
            if log.script.insert_raises:
                raise log.script.insert_raises
            return log.script.insert_result

    class Handler:
        def __init__(self, ctx):
            log.seen["handler_ctx"] = ctx

        def _build_toc(self, ctx, chunks, progress_cb):
            log.events.append("toc-start")
            log.toc_started.set()
            log.seen["toc_args"] = (ctx, chunks, progress_cb)
            log.seen["toc_resolved"] = task_handler.resolve_model_config(ctx.tenant_id, "chat", ctx.raw_task["llm_id"])
            if log.script.toc_raises:
                raise log.script.toc_raises
            return log.script.toc_chunk

        async def _process_toc_thread(self, toc_thread):
            log.events.append("toc-await")
            try:
                return await toc_thread if toc_thread else None
            finally:
                if toc_thread is not None and not toc_thread.done():
                    toc_thread.cancel()

    class PostProcessor:
        def __init__(self, ctx):
            self.ctx = ctx

        async def insert_toc_chunk(self, toc_chunk, chunk_service):
            inserted = await chunk_service.insert_chunks(self.ctx.raw_task["id"], "t", "k", [toc_chunk], append_task_chunk_ids=True)
            if inserted:
                log.ledger.credit("task", "doc", "kb", "toc", 1, 0)
            return inserted

    class Embedding:
        def __init__(self, ctx):
            pass

        async def embed_chunks(self, chunks, model, parser_config):
            log.events.append("embed")
            log.seen["engine_at_embed"] = (settings.DOC_ENGINE_QDRANT, settings.QDRANT)
            if log.script.embed_raises:
                raise log.script.embed_raises
            return 11, 4

    class Bundle:
        def __init__(self, tenant, config, lang=None):
            self.encode = lambda texts: ([], 0)

    async def run_vision(task, binary, chunks, progress, *, task_tenant_id, task_dataset_id, task_doc_id,
                         inserted_text_chunks):
        log.events.append("vision")
        log.seen.update(vision_task=task, vision_binary=binary, vision_chunks=chunks, vision_progress=progress,
                        vision_ids=(task_tenant_id, task_dataset_id, task_doc_id), inserted_flag=inserted_text_chunks,
                        engine_during=(settings.DOC_ENGINE_QDRANT, settings.QDRANT), chunks_had_vectors=all("q_4_vec" in k for k in chunks))
        if log.script.vision_progress is not None:
            progress(log.script.vision_progress, msg="vision trouble")
        if log.script.vision_raises:
            raise log.script.vision_raises
        # run_vision_sidecar returns its region-image skip report (the result's vision_region_skips).
        return log.script.region_skips

    settings = SimpleNamespace(DOC_ENGINE_QDRANT=False, QDRANT={}, docStoreConn=None)
    executor = SimpleNamespace(
        chat_limiter=1, minio_limiter=2, chunk_limiter=3, embed_limiter=4, kg_limiter=5,
        has_canceled=lambda *a: False, run_vision_sidecar=run_vision,
        _effective_vision_parser_config=lambda task: dict(task.get("parser_config") or {}),
        # task_executor.vision_sidecar_required on the stub's effective config (:1077-1079 for the backend).
        vision_sidecar_required=lambda task: bool((task.get("parser_config") or {}).get("enable_vision_rag")) and (
            task.get("type") in {"pdf", "visual"} or bool((task.get("parser_config") or {}).get("vision_adaptive_scope"))),
        get_vision_sparse_model=lambda mode, name=None: "sparse", get_vision_model_config_by_name=None,
        get_model_config_by_id=None, cleanup_partial_document_index=None)
    task_handler = SimpleNamespace(TaskHandler=Handler, resolve_model_config=None, LLMBundle=Bundle)
    modules = dict(
        executor=executor, task_handler=task_handler, post_processor=SimpleNamespace(PostProcessor=PostProcessor),
        task_context=SimpleNamespace(TaskContext=Ctx, TaskLimiters=lambda **kw: kw, TaskCallbacks=lambda **kw: SimpleNamespace(**kw)),
        recording_context=SimpleNamespace(get_recording_context=lambda: None),
        chunk_service=SimpleNamespace(ChunkService=Chunks), embedding_service=SimpleNamespace(EmbeddingService=Embedding),
        llm_service=SimpleNamespace(LLMBundle=Bundle),
        rag_tokenizer=SimpleNamespace(tokenizer=SimpleNamespace(
            set_language=lambda language: log.seen.setdefault("languages", []).append((language, list(log.events))))))
    vision_rag = SimpleNamespace(
        is_vision_enabled=lambda pc: bool(pc.get("enable_vision_rag")),
        vision_sparse_mode=lambda pc: str(pc.get("vision_sparse_mode") or "off").strip().lower(),
        vision_sparse_model_id=lambda pc: pc.get("vision_sparse_model_id"))
    llm = SimpleNamespace(TenantLLMService=SimpleNamespace(increase_usage_by_id=None))
    return log, modules, settings, vision_rag, llm


@contextlib.contextmanager
def stubbed_index(log, modules, settings, vision_rag, llm):
    fake = {"common": SimpleNamespace(settings=settings), "common.settings": settings,
            "rag": SimpleNamespace(utils=SimpleNamespace(vision_rag=vision_rag)),
            "rag.utils": SimpleNamespace(vision_rag=vision_rag), "rag.utils.vision_rag": vision_rag,
            "api": SimpleNamespace(), "api.db": SimpleNamespace(), "api.db.services": SimpleNamespace(),
            "api.db.services.tenant_llm_service": llm}
    conn = SimpleNamespace(create_idx=lambda *a: log.events.append("create_idx"))
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.dict(sys.modules, fake))
        stack.enter_context(patch.object(bootstrap, "load_index_modules", lambda: modules))
        stack.enter_context(patch.object(bootstrap, "build_recording_context", contextlib.nullcontext))
        stack.enter_context(patch.object(ci, "Gateway", lambda url: FakeGateway()))
        stack.enter_context(patch.object(ci, "install_adapters", lambda req, gw: setattr(log, "ledger", ci.CreditLedger(req)) or log.ledger))
        stack.enter_context(patch.object(ci, "qdrant_connection", lambda url: conn))
        stack.enter_context(patch.object(ci, "model_key", lambda: "key"))
        yield


def run_index(req, binary, script=None, **script_values):
    fork = stub_fork()
    log = fork[0]
    for key, value in script_values.items():
        setattr(log.script, key, value)
    parsed, _ = ci.read_index_request(encode(req))
    with stubbed_index(*fork):
        try:
            outcome = asyncio.run(ci.index(parsed, binary))
            error = None
        except BaseException as caught:
            outcome, error = None, caught
    return log, fork[2], outcome, error, parsed


class IndexFlowTests(unittest.TestCase):
    def test_vision_step_runs_after_the_text_insert_with_the_same_objects(self):
        log, settings, outcome, error, parsed = run_index(vision_request(), PDF)
        self.assertIsNone(error)
        # the fork's handler awaits its (absent) TOC thread after the vision step
        self.assertEqual(log.events, ["embed", "create_idx", "insert", "vision", "toc-await"])
        # R3-10: the chunks object the text insert mutated, not request["chunks"] and not a copy.
        self.assertIs(log.seen["vision_chunks"], log.seen["inserted"])
        self.assertIsNot(log.seen["vision_chunks"], parsed["chunks"])
        self.assertTrue(log.seen["chunks_had_vectors"])
        # The same task dict the context holds.
        self.assertIs(log.seen["vision_task"], parsed["task"])
        self.assertEqual(log.seen["vision_binary"], PDF)
        self.assertEqual(log.seen["vision_ids"], ("tenant", "kb", "doc"))
        self.assertIs(log.seen["inserted_flag"], True)
        self.assertEqual(outcome["chunk_count"], 1)

    def test_engine_settings_hold_for_the_whole_call(self):
        # Gate SV-c (L25): DOC_ENGINE_QDRANT and the request's text sparse triple are set once, before the
        # embedding step, and hold through the insert, the vision step and the TOC insert (no per-step flip).
        triple = {"sparse_model": "token", "sparse_vocab_size": 2 ** 32, "text_index_tokenizer": "multilingual"}
        log, settings, outcome, error, parsed = run_index(vision_request(), PDF)
        self.assertIsNone(error)
        self.assertEqual(log.seen["engine_at_embed"], (True, triple))
        self.assertEqual(log.seen["engine_during"], (True, triple))
        self.assertEqual((settings.DOC_ENGINE_QDRANT, settings.QDRANT), (True, triple))
        # a copy: the fork's settings never alias the request
        self.assertIsNot(settings.QDRANT, parsed["settings"]["qdrant"])
        log, settings, _, error, _ = run_index(vision_request(), PDF, vision_raises=RuntimeError("boom"))
        self.assertIsNotNone(error)
        self.assertEqual(log.seen["engine_at_embed"], (True, triple))

    def test_credit_recorded_by_the_fork_reaches_the_result(self):
        log, _, outcome, error, _ = run_index(request(), None)
        self.assertIsNone(error)
        self.assertNotIn("credit", outcome)
        log, _, outcome, error, _ = run_index(
            request(), None, insert_hook=lambda log: log.ledger.credit("task", "doc", "kb", "toc", 1, 0))
        self.assertIsNone(error)
        self.assertEqual({"toc": {"chunk_num": 1, "token_num": 0}}, outcome["credit"])
        self.assertEqual(1, outcome["chunk_count"])

    def test_text_only_range_never_calls_vision(self):
        log, settings, outcome, error, _ = run_index(request(), None)
        self.assertIsNone(error)
        self.assertNotIn("vision", log.events)

    def test_empty_chunks_skip_vision_like_the_fork(self):
        req = vision_request()
        req["chunks"] = []
        log, settings, outcome, error, _ = run_index(req, PDF)
        self.assertIsNone(error)
        self.assertEqual(log.events, [])
        self.assertEqual(outcome["chunk_count"], 0)

    def test_failed_insert_does_not_reach_vision(self):
        log, settings, outcome, error, _ = run_index(vision_request(), PDF, insert_result=False)
        self.assertEqual(str(error), "insert_failed")
        self.assertNotIn("vision", log.events)

    def test_vision_failure_reports_progress_and_the_original_error_wins(self):
        calls = []
        original = RuntimeError("render failed")
        log, settings, outcome, error, _ = run_index(vision_request(), PDF, vision_raises=original)
        self.assertIs(error, original)
        self.assertNotIsInstance(error, c.SideEffectDenied)
        # The recorded failure does not replace the real error.
        self.assertEqual(c.failure_code(error), "runtime_failure:RuntimeError:test_canonical_index_vision")

    def test_handler_progress_message_names_the_error(self):
        messages = []
        fork = stub_fork()
        fork[0].script.vision_raises = RuntimeError("render failed")
        parsed, _ = ci.read_index_request(encode(vision_request()))
        original = ci.ProgressRecorder.progress

        def spy(self, task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
            messages.append((task_id, from_page, to_page, prog, msg))
            return original(self, task_id, from_page, to_page, prog, msg)
        with stubbed_index(*fork), patch.object(ci.ProgressRecorder, "progress", spy):
            with self.assertRaises(RuntimeError):
                asyncio.run(ci.index(parsed, PDF))
        self.assertEqual(messages, [("task", 0, 10, -1, "Vision indexing failed: render failed")])

    def test_negative_progress_without_an_exception_still_fails_the_range(self):
        log, settings, outcome, error, _ = run_index(vision_request(), PDF, vision_progress=-1)
        self.assertIsNone(outcome)
        self.assertEqual(c.failure_code(error), "parser_failure")
        self.assertIn("vision", log.events)

    def test_text_path_keeps_parser_failure_code(self):
        # progress(-1) then return False (cancel / unknown task), as before.
        log, _, outcome, error, _ = run_index(vision_request(), PDF, insert_progress=-1, insert_result=False)
        self.assertEqual(c.failure_code(error), "parser_failure")
        self.assertNotIn("vision", log.events)
        # progress(-1) then a raised Exception ("Insert chunk error"): still parser_failure.
        log, _, outcome, error, _ = run_index(request(), None, insert_progress=-1, insert_raises=Exception("x"))
        self.assertEqual(c.failure_code(error), "parser_failure")
        # A negative progress that returned truthy still fails the range before vision.
        log, _, outcome, error, _ = run_index(vision_request(), PDF, insert_progress=-1)
        self.assertEqual(c.failure_code(error), "parser_failure")
        self.assertNotIn("vision", log.events)
        # Without a negative progress the real error keeps its own code.
        log, _, outcome, error, _ = run_index(request(), None, embed_raises=ValueError("bad"))
        self.assertEqual(c.failure_code(error), "runtime_failure:ValueError:test_canonical_index_vision")
        log, _, outcome, error, _ = run_index(request(), None, insert_result=False)
        self.assertEqual(c.failure_code(error), "insert_failed")

    def test_vision_inputs_must_match_the_forks_decision(self):
        # The task asks for vision but the request carries none: no silent text-only index.
        req = request()
        req["task"].update(type="pdf", parser_config=dict(enable_vision_rag=True, vision_retrieval_id=REF))
        log, _, _, error, _ = run_index(req, None)
        self.assertEqual(str(error), "vision_inputs")
        self.assertEqual(log.events, [])
        # A reflowable document with the dataset toggle on is the fork's text-only case.
        req["task"]["type"] = "doc"
        log, _, _, error, _ = run_index(req, None)
        self.assertIsNone(error)
        req["task"]["type"] = "pdf"
        log, _, _, error, _ = run_index(req, None)
        self.assertEqual(str(error), "vision_inputs")
        self.assertEqual(log.events, [])
        # The request carries vision but the fork would not run it.
        req = vision_request()
        req["task"]["parser_config"] = dict(enable_vision_rag=False)
        log, _, _, error, _ = run_index(req, PDF)
        self.assertEqual(str(error), "vision_inputs")
        self.assertEqual(log.events, [])

    def test_epub_vision_follows_the_adaptive_scope_flag(self):
        # I1 (flow half): with the flag the fork's decision runs the vision step on the EPUB's own bytes.
        log, _, outcome, error, parsed = run_index(epub_vision_request(), EPUB)
        self.assertIsNone(error)
        self.assertEqual(log.events, ["embed", "create_idx", "insert", "vision", "toc-await"])
        self.assertIs(log.seen["vision_task"], parsed["task"])
        # I2: without the flag the fork runs the EPUB text-only, so vision inputs are a disagreement.
        log, _, _, error, _ = run_index(epub_vision_request(flag=False), EPUB)
        self.assertEqual(str(error), "vision_inputs")
        self.assertEqual(log.events, [])
        # ... and a text-only EPUB range without the flag indexes.
        req: dict[str, Any] = request()
        req["task"].update(type="doc", name="unit.epub", parser_config=dict(enable_vision_rag=True, vision_retrieval_id=REF))
        log, _, _, error, _ = run_index(req, None)
        self.assertIsNone(error)
        self.assertNotIn("vision", log.events)
        # With the flag the same text-only range would drop the fork's vision step: refused before any work.
        req["task"]["parser_config"]["vision_adaptive_scope"] = True
        log, _, _, error, _ = run_index(req, None)
        self.assertEqual(str(error), "vision_inputs")
        self.assertEqual(log.events, [])


class RegionSkipResultTests(unittest.TestCase):
    """P2b: the vision step's region-image skip report travels as the result's vision_region_skips, present
    exactly when the vision step ran (a vision model config and at least one chunk), zeros included."""

    def test_a_vision_range_carries_the_report_the_fork_returned(self):
        skips = {"candidates": 3, "skipped": 1, "skipped_without_text": 1}
        log, _, outcome, error, parsed = run_index(vision_request(), PDF, region_skips=dict(skips))
        self.assertIsNone(error)
        self.assertEqual(outcome["vision_region_skips"], skips)
        self.assertEqual(json.loads(ci.serialize_index_result(parsed, outcome, []))["vision_region_skips"], skips)
        log, _, outcome, error, parsed = run_index(vision_request(), PDF)
        self.assertEqual(json.loads(ci.serialize_index_result(parsed, outcome, []))["vision_region_skips"],
                         {"candidates": 0, "skipped": 0, "skipped_without_text": 0})

    def test_p10c_empty_an_empty_vision_range_has_no_field(self):
        req = vision_request()
        req["chunks"] = []
        log, _, outcome, error, parsed = run_index(req, PDF)
        self.assertIsNone(error)
        self.assertNotIn("vision_region_skips", outcome)
        self.assertNotIn("vision_region_skips", json.loads(ci.serialize_index_result(parsed, outcome, [])))
        outcome["vision_region_skips"] = {"candidates": 0, "skipped": 0, "skipped_without_text": 0}
        with self.assertRaisesRegex(BaseException, "^vision_region_skips$"):
            ci.serialize_index_result(parsed, outcome, [])

    def test_a_missing_or_malformed_report_is_refused(self):
        log, _, outcome, error, parsed = run_index(vision_request(), PDF, region_skips=None)
        self.assertIsNone(error)
        self.assertIsNone(outcome["vision_region_skips"])
        bad = [None, {}, [0, 0, 0], {"candidates": 1, "skipped": 0},
               {"candidates": 1, "skipped": 0, "skipped_without_text": 0, "extra": 0},
               {"candidates": 1, "skipped": 2, "skipped_without_text": 0},
               {"candidates": 2, "skipped": 1, "skipped_without_text": 2},
               {"candidates": -1, "skipped": 0, "skipped_without_text": 0},
               {"candidates": 1, "skipped": 0, "skipped_without_text": -1},
               {"candidates": 1.0, "skipped": 0, "skipped_without_text": 0},
               {"candidates": True, "skipped": 0, "skipped_without_text": 0}]
        for value in bad:
            with self.subTest(value=value), self.assertRaisesRegex(BaseException, "^vision_region_skips$"):
                ci.serialize_index_result(parsed, dict(outcome, vision_region_skips=value), [])
        del outcome["vision_region_skips"]
        with self.assertRaisesRegex(BaseException, "^vision_region_skips$"):
            ci.serialize_index_result(parsed, outcome, [])

    def test_a_text_only_range_has_no_field(self):
        log, _, outcome, error, parsed = run_index(request(), None)
        self.assertIsNone(error)
        self.assertNotIn("vision_region_skips", outcome)
        with self.assertRaisesRegex(BaseException, "^vision_region_skips$"):
            ci.serialize_index_result(parsed, dict(outcome, vision_region_skips={"candidates": 0, "skipped": 0,
                                                                                  "skipped_without_text": 0}), [])


def decision(parser_config, **config):
    req, _ = ci.read_index_request(encode(vision_request()))
    req["task"]["parser_config"] = parser_config
    req["vision_model_config"] = vision_config(**config)
    log, modules, settings, vision_rag, llm = stub_fork()
    return ci.vision_decision(req, modules["executor"], vision_rag)


class FailureMessageTests(unittest.TestCase):
    """Index mode records the fork's latest negative-progress text for the failure document; the code is
    failure_code's as before (P1 design P5-P8)."""

    def setUp(self):
        c.FAILURE_MESSAGE = None
        self.addCleanup(setattr, c, "FAILURE_MESSAGE", None)

    def test_insert_reports_then_raises(self):
        # P5
        _, _, outcome, error, _ = run_index(request(), None, insert_progress=-1, insert_raises=Exception("x"))
        self.assertIsNone(outcome)
        self.assertEqual((c.failure_code(error), c.FAILURE_MESSAGE), ("parser_failure", "insert trouble"))

    def test_insert_reports_then_returns(self):
        # P6: recorder.check() fails the range.
        _, _, outcome, error, _ = run_index(vision_request(), PDF, insert_progress=-1)
        self.assertIsNone(outcome)
        self.assertEqual((c.failure_code(error), c.FAILURE_MESSAGE), ("parser_failure", "insert trouble"))

    def test_vision_failure_keeps_its_code_and_carries_the_message(self):
        # P7
        _, _, _, error, _ = run_index(vision_request(), PDF, vision_raises=RuntimeError("render failed"))
        self.assertEqual(c.failure_code(error), "runtime_failure:RuntimeError:test_canonical_index_vision")
        self.assertEqual(c.FAILURE_MESSAGE, "Vision indexing failed: render failed")

    def test_the_vision_steps_own_negative_message_is_kept(self):
        # P8, amended by P2b review r1 F1: when the vision step reported progress(-1) before raising (the fork's
        # handler does on every Exception, its text carrying the region-skip count), the wrap does not overwrite it;
        # it names the raise only when the step reported nothing (test_vision_failure_keeps_its_code_…).
        _, _, _, error, _ = run_index(vision_request(), PDF, vision_progress=-1, vision_raises=RuntimeError("late"))
        self.assertEqual(c.failure_code(error), "runtime_failure:RuntimeError:test_canonical_index_vision")
        self.assertEqual(c.FAILURE_MESSAGE, "vision trouble")

    def test_the_last_negative_message_wins(self):
        # P8 (record_failure_message keeps the last text), pinned on the recorder itself.
        recorder = ci.ProgressRecorder()
        recorder.progress("task", 0, 10, -1, msg="first trouble")
        recorder.progress("task", 0, 10, 0.5, msg="not a failure")
        recorder.progress("task", 0, 10, -1, msg="later trouble")
        self.assertEqual(c.FAILURE_MESSAGE, "later trouble")

    def test_success_records_nothing(self):
        _, _, outcome, error, _ = run_index(vision_request(), PDF)
        self.assertIsNone(error)
        self.assertIsNone(c.FAILURE_MESSAGE)


class DecisionTests(unittest.TestCase):
    def test_admitted_configurations(self):
        base = dict(enable_vision_rag=True, vision_retrieval_id=REF)
        self.assertEqual(decision(dict(base))["vision_retrieval_id"], REF)
        self.assertIsNotNone(decision(dict(base, vision_sparse_mode="off")))
        self.assertIsNotNone(decision(dict(base, vision_sparse_mode=" OFF ")))
        self.assertIsNotNone(decision(dict(base, vision_sparse_mode="sentence_transformers",
                                           vision_sparse_model_id=ci.SPLADE_MODEL)))

    def test_refusals_by_name_before_any_work(self):
        base = dict(enable_vision_rag=True, vision_retrieval_id=REF)
        cases = {
            "vision_sparse_refused": [dict(base, vision_sparse_mode="bm25"),
                                      dict(base, vision_sparse_mode="fastembed"),
                                      dict(base, vision_sparse_mode="minicoil"),
                                      dict(base, vision_sparse_mode="none"),
                                      dict(base, vision_sparse_mode="sentence_transformers"),
                                      dict(base, vision_sparse_mode="sentence_transformers",
                                           vision_sparse_model_id="other/model")],
            "vision_legacy_model": [dict(enable_vision_rag=True, tenant_vision_retrieval_id=7),
                                    dict(enable_vision_rag=True, vision_retrieval_id="legacy@HuggingFace")],
            "vision_model_ref": [dict(enable_vision_rag=True),
                                 dict(enable_vision_rag=True, vision_retrieval_id="other@lab@HuggingFace")],
        }
        for code, configs in cases.items():
            for number, config in enumerate(configs):
                with self.subTest(code=code, case=number), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                    decision(config)

    def test_kb_setting_overrides_the_document_snapshot(self):
        # The fork's own resolution decides: the KB's selection wins over the doc's.
        req, _ = ci.read_index_request(encode(vision_request()))
        req["task"]["parser_config"] = dict(enable_vision_rag=True, vision_retrieval_id="old@lab@HuggingFace")
        req["task"]["kb_parser_config"] = {"vision_retrieval_id": REF}
        log, modules, settings, vision_rag, llm = stub_fork()
        modules["executor"]._effective_vision_parser_config = lambda task: {
            **task["parser_config"], **task["kb_parser_config"]}
        self.assertEqual(ci.vision_decision(req, modules["executor"], vision_rag)["vision_retrieval_id"], REF)


class AdapterTests(unittest.TestCase):
    def lookup(self):
        req, _ = ci.read_index_request(encode(vision_request()))
        with patch.object(ci, "model_key", lambda: "secret"):
            by_name, by_id = ci.vision_model_lookup(req)
        return by_name, by_id

    def test_model_lookup_returns_the_credentialed_config_without_an_id(self):
        by_name, _ = self.lookup()
        with patch.object(ci, "model_key", lambda: "secret"):
            config = by_name("tenant", SimpleNamespace(value="vision_retrieval"), REF)
            plain = by_name("tenant", "vision_retrieval", REF)
        self.assertEqual(config, plain)
        self.assertEqual(config["api_key"], "secret")
        self.assertEqual(config["model_type"], "vision_retrieval")
        self.assertNotIn("id", config)
        self.assertNotIn("ref", config)
        self.assertNotIn("api_key_payload", config)
        self.assertEqual(config["profile"], "jina_v4_retrieval")
        self.assertEqual(config["runtime_model_name"], "jinaai/jina-embeddings-v4")

    def test_model_lookup_refusals(self):
        by_name, by_id = self.lookup()
        cases = {
            "tenant_scope": ("other", "vision_retrieval", REF),
            "vision_model_type": ("tenant", "embedding", REF),
            "vision_model_ref": ("tenant", "vision_retrieval", "other@lab@HuggingFace"),
        }
        for code, args in cases.items():
            with self.subTest(code=code), self.assertRaisesRegex(BaseException, f"^{code}$"):
                by_name(*args)
        with self.assertRaisesRegex(BaseException, "^vision_legacy_model$"):
            by_id("tenant", "vision_retrieval", "7")

    def test_sparse_lookup_admits_only_the_provisioned_model(self):
        calls = []
        get = ci.sparse_lookup(lambda mode, name=None: calls.append((mode, name)) or "model")
        self.assertIsNone(get("off"))
        self.assertIsNone(get(None))
        self.assertEqual(get(" Sentence_Transformers ", ci.SPLADE_MODEL), "model")
        for mode, name in (("bm25", None), ("fastembed", "x"), ("minicoil", None), ("none", None),
                           ("sentence_transformers", None), ("sentence_transformers", "other")):
            with self.subTest(mode=mode, name=name), self.assertRaisesRegex(BaseException, "^vision_sparse_refused$"):
                get(mode, name)
        self.assertEqual(calls, [("sentence_transformers", ci.SPLADE_MODEL)])

    def test_cleanup_adapter_does_nothing_and_the_forks_raise_propagates(self):
        async def fork_handler():
            try:
                raise RuntimeError("original")
            except Exception:
                self.assertIsNone(await ci.keep_partial_index("tenant", "kb", "doc"))
                raise
        with self.assertRaisesRegex(RuntimeError, "^original$"):
            asyncio.run(fork_handler())

    def test_install_replaces_every_lookup_and_denies_usage_accounting(self):
        req, _ = ci.read_index_request(encode(vision_request()))
        log, modules, settings, vision_rag, llm = stub_fork()
        executor = modules["executor"]
        original_sparse = executor.get_vision_sparse_model
        ci.install_vision_adapters(req, executor, llm.TenantLLMService)
        self.assertIs(executor.cleanup_partial_document_index, ci.keep_partial_index)
        self.assertEqual(executor.get_vision_sparse_model("off"), None)
        with self.assertRaisesRegex(BaseException, "^vision_sparse_refused$"):
            executor.get_vision_sparse_model("bm25")
        with self.assertRaisesRegex(BaseException, "^vision_legacy_model$"):
            executor.get_model_config_by_id("tenant", "vision_retrieval", "7")
        with patch.object(ci, "model_key", lambda: ""):
            self.assertEqual(executor.get_vision_model_config_by_name("tenant", "vision_retrieval", REF)["api_key"], "")
        with self.assertRaisesRegex(BaseException, "^vision_usage_accounting$"):
            llm.TenantLLMService.increase_usage_by_id(7, 100)
        self.assertNotEqual(original_sparse, executor.get_vision_sparse_model)

    def test_engine_settings_set_the_flag_and_a_copy_of_the_triple(self):
        settings = SimpleNamespace(DOC_ENGINE_QDRANT=False, QDRANT={})
        triple = {"sparse_model": "token", "sparse_vocab_size": 2 ** 32, "text_index_tokenizer": "multilingual"}
        ci.set_engine_settings(settings, triple)
        self.assertIs(settings.DOC_ENGINE_QDRANT, True)
        self.assertEqual(settings.QDRANT, triple)
        self.assertIsNot(settings.QDRANT, triple)
        self.assertFalse(hasattr(ci, "vision_engine"))


LAB_PREAMBLE = """
import asyncio, json, sys
sys.path.insert(0, sys.argv[1])
import canonical as c, canonical_bootstrap as b, canonical_index as ci
request = json.loads(sys.argv[2])
b.isolate("index")
modules = b.load_index_modules()
executor = modules["executor"]
from common import settings
from rag.utils import vision_rag
from api.db.services.tenant_llm_service import TenantLLMService
class Gateway:
    def __getattr__(self, name):
        def call(*a, **k):
            raise AssertionError("unexpected gateway call " + name)
        return call
req, _ = ci.read_index_request(json.dumps(request).encode())
"""


def lab(script, request_value, timeout=600):
    process = subprocess.run([sys.executable, "-B", "-c", LAB_PREAMBLE + script, HERE, json.dumps(request_value)],
                             capture_output=True, timeout=timeout)
    return process


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LabRuntimeTests(unittest.TestCase):
    def test_adapters_on_the_real_fork(self):
        script = """
ci.install_adapters(req, Gateway())
assert ci.vision_decision(req, executor, vision_rag)["vision_retrieval_id"] == request["vision_model_config"]["ref"]
# Settings: index mode sets the engine flag and the text sparse triple for the whole call (Gate SV-c).
from rag.utils.sparse_vector import TokenSparseEmbeddingModel, get_sparse_embedding_model
from qdrant_client import models as qmodels
assert settings.QDRANT == {} and settings.DOC_ENGINE_QDRANT is False
assert get_sparse_embedding_model() is None
ci.set_engine_settings(settings, req["settings"]["qdrant"])
text_sparse = get_sparse_embedding_model()
assert isinstance(text_sparse, TokenSparseEmbeddingModel) and text_sparse.vocab_size == 2 ** 32, text_sparse
# create_idx's text index keeps the tokenizer it had with no settings (the default, multilingual).
assert ci.qdrant_connection("http://127.0.0.1:1")._text_index_tokenizer() == qmodels.TokenizerType.MULTILINGUAL
ci.install_vision_adapters(req, executor, TenantLLMService)
model, sparse = asyncio.run(executor.resolve_vision_runtime(req["task"]))
assert settings.DOC_ENGINE_QDRANT is True
assert sparse is None
assert model.mdl.remote_runtime is not None, "vision model fell to the local hub-download branch"
assert model.model_config["model_type"] == "vision_retrieval" and "id" not in model.model_config
assert "api_key_payload" not in model.model_config
# Usage accounting never reaches SQL: no id means no call, and a call is denied.
model.mdl.encode_visual_pages = lambda images: ([], 5)
assert model.encode_visual_pages([]) == ([], 5)
model.model_config["id"] = 7
try:
    model.encode_visual_pages([])
    raise SystemExit("usage accounting reached")
except c.SideEffectDenied as denied:
    assert str(denied) == "vision_usage_accounting", denied
# Lookups: legacy, foreign and other types are refused by name.
try:
    executor.get_model_config_by_id("tenant", "vision_retrieval", "7"); raise SystemExit("legacy by id served")
except c.SideEffectDenied as denied:
    assert str(denied) == "vision_legacy_model"
from common.constants import LLMType
try:
    executor.get_vision_model_config_by_name("tenant", LLMType.EMBEDDING, request["vision_model_config"]["ref"]); raise SystemExit("embedding served")
except c.SideEffectDenied as denied:
    assert str(denied) == "vision_model_type"
for mode in ("bm25", "fastembed", "minicoil"):
    try:
        executor.get_vision_sparse_model(mode, None); raise SystemExit(mode + " served")
    except c.SideEffectDenied as denied:
        assert str(denied) == "vision_sparse_refused"
"""
        # An unknown model name selects the remote runtime only through the profile.
        custom = vision_request()
        custom["vision_model_config"].update(llm_name="lab-custom/vision", runtime_model_name="lab-custom/vision")
        process = lab(script, custom)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    def test_checkpoint_append_and_credit_on_the_real_fork(self):
        # The fork's own ChunkService.insert_chunks and PostProcessor.insert_toc_chunk (inv 170)
        # through the adapters: the main insert replaces the checkpoint with a de-duplicated
        # string, a TOC insert appends to what the gateway holds, a redelivered TOC appends
        # nothing new and credits nothing new, and only the attempt's task is readable.
        script = """
import importlib
class Gw:
    def __init__(self):
        self.ids, self.puts = None, []
    def set_chunk_ids(self, task_id, ids):
        self.puts.append(ids); self.ids = ids
    def chunk_ids(self, task_id):
        return self.ids
    def document_status(self):
        return "1"
    def __getattr__(self, name):
        def call(*a, **k):
            raise AssertionError("unexpected gateway call " + name)
        return call
gw = Gw()
credits = ci.install_adapters(req, gw)
task_context = modules["task_context"]
recorder = ci.ProgressRecorder()
inserted = []
class Store:
    def insert(self, chunks, index, kb, refresh):
        inserted.extend(c["id"] for c in chunks)
        return []
settings.docStoreConn = Store()
with b.build_recording_context():
    ctx = task_context.TaskContext(
        task=req["task"],
        limiters=task_context.TaskLimiters(chat=executor.chat_limiter, minio=executor.minio_limiter,
                                           chunk=executor.chunk_limiter, embed=executor.embed_limiter, kg=executor.kg_limiter),
        callbacks=task_context.TaskCallbacks(progress=recorder.progress, has_canceled=executor.has_canceled),
        recording_context=modules["recording_context"].get_recording_context())
    chunk_service = modules["chunk_service"].ChunkService(ctx)
    post = importlib.import_module("rag.svr.task_executor_refactor.post_processor").PostProcessor(ctx)
    def row(i):
        return dict(id=i, doc_id="doc", kb_id="kb", content_with_weight="t " + i)
    # Duplicate ids (equal content hashes): the checkpoint holds each id once, in first-seen order.
    assert asyncio.run(chunk_service.insert_chunks("task", "tenant", "kb", [row("a"), row("b"), row("a")]))
    assert gw.puts == ["a b"], gw.puts
    # The TOC chunk joins the recorded ids and is credited once.
    assert asyncio.run(post.insert_toc_chunk(row("toc"), chunk_service))
    assert gw.puts == ["a b", "a b toc"], gw.puts
    assert credits.totals == {"toc": (1, 0)}
    # Redelivered TOC work: the id is not listed twice, the credit does not grow.
    assert asyncio.run(post.insert_toc_chunk(row("toc"), chunk_service))
    assert gw.puts[-1] == "a b toc" and credits.totals == {"toc": (1, 0)}, (gw.puts, credits.totals)
    assert credits.report() == {"toc": {"chunk_num": 1, "token_num": 0}}
    # A NULL checkpoint appends to nothing.
    gw.ids = None
    assert asyncio.run(chunk_service.insert_chunks("task", "tenant", "kb", [row("t2")], append_task_chunk_ids=True))
    assert gw.puts[-1] == "t2"
from api.db.services.task_service import TaskService
from api.db.services.document_service import DocumentService
assert TaskService.get_by_id("task")[1].chunk_ids == "t2"
for call in (lambda: TaskService.get_by_id("other"),
             lambda: DocumentService.credit_task_chunks("other", "doc", "kb", "toc", 1, 0),
             lambda: DocumentService.credit_task_chunks("task", "doc", "kb", "chunking", 5, 40),
             lambda: DocumentService.credit_task_chunks("task", "doc", "kb", "raptor", 1, 0)):
    try:
        call(); raise SystemExit("admitted")
    except c.SideEffectDenied:
        pass
"""
        process = lab(script, request())
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    def test_real_vision_step_failure_reaches_the_caller_untouched(self):
        # A source that is not a PDF fails the fork's render step (fail-closed
        # RuntimeError). The fork reports progress(-1) first; the recorder keeps
        # the real error, the cleanup adapter does nothing (the fork's own would
        # hit the DB guard and replace the error), and the spawned renderer ran
        # under isolate().
        script = """
ci.install_adapters(req, Gateway())
ci.install_vision_adapters(req, executor, TenantLLMService)
recorder = ci.ProgressRecorder()
chunks = [dict(id="c1", doc_id="doc", kb_id="kb", content_with_weight="t", page_num_int=[1])]
ci.set_engine_settings(settings, req["settings"]["qdrant"])
try:
    asyncio.run(executor.run_vision_sidecar(req["task"], b"not a pdf", chunks,
        lambda *a, **k: recorder.progress("task", 0, 10, *a, **k), task_tenant_id="tenant",
        task_dataset_id="kb", task_doc_id="doc", inserted_text_chunks=True))
    raise SystemExit("no error")
except c.SideEffectDenied as denied:
    raise SystemExit("error replaced by %s" % denied)
except Exception as error:
    assert type(error).__name__ == "RuntimeError", repr(error)
assert recorder.failed
programs = [e["program"] for e in b.executed()]
assert programs, "the spawned renderer was not recorded"
"""
        process = lab(script, vision_request())
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    def test_pdf_renderer_child_runs_under_isolate(self):
        # The fork's own spawn child, unreplaced. multiprocessing's spawn goes
        # through _posixsubprocess.fork_exec, which raises no audit event;
        # isolate() records it, so the process inventory shows the child.
        # Rlimits are inherited.
        script = """
import io, multiprocessing, concurrent.futures, resource
from reportlab.pdfgen import canvas
buffer = io.BytesIO()
page = canvas.Canvas(buffer)
for number in (1, 2, 3):
    page.drawString(72, 720, "page %d" % number)
    page.showPage()
page.save()
from rag.utils.pdf_render_isolated import render_pdf_pages_isolated
pages, attempted, failures = render_pdf_pages_isolated(buffer.getvalue(), from_page=0, to_page=2, dpi=50)
assert attempted == 2 and not failures, (attempted, failures)
assert [p[0] for p in pages] == [1, 2] and all(p[1][:8] == b"\\x89PNG\\r\\n\\x1a\\n" for p in pages)
# Invariant 208's writer call (task_executor.py: with_geometry, sideways_dpi = DEEPDOC_RASTER_DPI): the child
# also measures each page's frame geometry; an upright uncropped portrait page gets the sideways probe.
pages, attempted, failures, geometry = render_pdf_pages_isolated(
    buffer.getvalue(), from_page=0, to_page=2, dpi=50, sideways_dpi=216, with_geometry=True)
assert attempted == 2 and not failures and [p[0] for p in pages] == [1, 2], (attempted, failures)
assert sorted(geometry) == [1, 2], geometry
for record in geometry.values():
    assert record["mediabox"] == [0.0, 0.0, 595.2756, 841.8898] and record["rotate"] == 0, record
    assert record["sideways"] is False, record
programs = [e["program"] for e in b.executed()]
assert any(p.startswith("/lab-python/bin/python") for p in programs), programs
with concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
    for limit in (resource.RLIMIT_CPU, resource.RLIMIT_FSIZE, resource.RLIMIT_CORE):
        assert pool.submit(resource.getrlimit, limit).result() == resource.getrlimit(limit), limit
assert resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)
"""
        process = lab(script, vision_request())
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    EPUB_VISION = """
import base64, io
import numpy
from PIL import Image
binary = base64.b64decode(request["source"]["bytes_b64"])
class Gw(Gateway):
    image = None
    def get_object(self, bucket, key):
        if self.image is None:
            buffer = io.BytesIO()
            Image.new("RGB", (64, 48), (200, 30, 30)).save(buffer, "JPEG")
            return buffer.getvalue()
        return self.image
gw = Gw()
ci.install_adapters(req, gw)
ci.install_vision_adapters(req, executor, TenantLLMService)
ci.set_engine_settings(settings, req["settings"]["qdrant"])
assert ci.vision_decision(req, executor, vision_rag) is not None
def epub_chunks(images):
    # The EPUB branch's rows: pseudo-page index + 1 (add_positions([[ii] * 5])), img_id {kb}-{chunk id}.
    rows = [dict(id="c%d" % i, doc_id="doc", kb_id="kb", content_with_weight="text %d" % i,
                 page_num_int=[i + 1], position_int=[[i + 1, i, i, i, i]], top_int=[i]) for i in range(3)]
    for i in images:
        rows[i]["img_id"] = "kb-c%d" % i
    return rows
messages = []
recorder = ci.ProgressRecorder()
def progress(*a, **k):
    messages.append(k.get("msg"))
    return recorder.progress("task", 0, 100000000, *a, **k)
def run(chunks):
    return asyncio.run(executor.run_vision_sidecar(req["task"], binary, chunks, progress, task_tenant_id="tenant",
                                                   task_dataset_id="kb", task_doc_id="doc", inserted_text_chunks=True))
"""

    def test_epub_region_points_carry_the_chunk_pseudo_page(self):
        # I1: the fork's own build_vision_points on EPUB rows (stub encoder): region units only, no page render,
        # page_num_int = [index + 1], the chunk's own image.
        script = self.EPUB_VISION + """
class Model:
    def encode_visual_pages(self, images):
        return [numpy.ones((2, 4), dtype="float32") for _ in images], 0
    def pool_multivector_toolkit(self, late, **kwargs):
        return numpy.ones(4, dtype="float32")
    def pool_multivector(self, late):
        return [1.0] * 4
settings.docStoreConn = None
points = asyncio.run(executor.build_vision_points(req["task"], binary, epub_chunks([1, 2]), Model(), None, None))
got = [(p["vision_scope_kwd"], p["page_num_int"], p.get("img_id"), p["vision_region_chunk_id_kwd"]) for p in points]
assert sorted(got) == [("region", [2], "kb-c1", "c1"), ("region", [3], "kb-c2", "c2")], got
"""
        process = lab(script, epub_vision_request())
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    def test_epub_region_units_from_the_real_parse_one_per_image_chunk(self):
        # C15 (RC-49): the fork's naive EPUB parse (parse mode, three images) feeds the fork's build_vision_points
        # (stub encoder, the parse's own objects): one region unit per image chunk, with its pseudo-page.
        request_value = epub_fixture(epub_bytes(3))
        request_value["task"]["parser_config"]["chunk_token_num"] = 8
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "result.json")
            process = subprocess.run([sys.executable, "-B", "-c", EPUB_PARSE, HERE, json.dumps(request_value), "{}", out],
                                     capture_output=True, timeout=600)
            self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])
            parsed = json.loads(Path(out).read_text())
        self.assertNotIn("failure", parsed)
        self.assertEqual(sum(chunk.get("doc_type_kwd") == "image" for chunk in parsed["chunks"]), 3)
        script = self.EPUB_VISION + """
import json
parsed = json.loads(%r)
objects = {o["key"]: base64.b64decode(o["bytes_b64"]) for o in parsed["objects"]}
gw.get_object = lambda bucket, key: objects[key]
class Model:
    def encode_visual_pages(self, images):
        return [numpy.ones((2, 4), dtype="float32") for _ in images], 0
    def pool_multivector_toolkit(self, late, **kwargs):
        return numpy.ones(4, dtype="float32")
    def pool_multivector(self, late):
        return [1.0] * 4
settings.docStoreConn = None
chunks = parsed["chunks"]
points = asyncio.run(executor.build_vision_points(req["task"], binary, chunks, Model(), None, None))
got = sorted((p["vision_scope_kwd"], p["page_num_int"], p.get("img_id"), p["vision_region_chunk_id_kwd"]) for p in points)
want = sorted(("region", chunk["page_num_int"], chunk["img_id"], chunk["id"]) for chunk in chunks
              if chunk.get("doc_type_kwd") == "image")
assert len(want) == 3 and got == want, (got, want)
""" % json.dumps(parsed)
        index_request = epub_vision_request()
        index_request["object_keys"] = [["kb", o["key"]] for o in parsed["objects"]]
        process = lab(script, index_request)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    def test_epub_without_images_succeeds_with_no_points(self):
        # I3: no region candidate under the flag is the fork's success (task_executor.py:1690-1694), before any
        # insert; candidates whose images all fail to load raise instead (:1695-1697).
        script = self.EPUB_VISION + """
assert run(epub_chunks([])) == {"candidates": 0, "skipped": 0, "skipped_without_text": 0}
assert not recorder.failed
assert "Adaptive vision scope: reflowable document has no embedded visual regions." in messages, messages
gw.image = b""
try:
    run(epub_chunks([1]))
    raise SystemExit("no error")
except c.SideEffectDenied as denied:
    raise SystemExit("error replaced by %s" % denied)
except RuntimeError as error:
    assert "no vision points were generated" in str(error), error
"""
        process = lab(script, epub_vision_request())
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    def test_splade_loads_under_the_audit_hook(self):
        script = """
ci.install_adapters(req, Gateway())
ci.install_vision_adapters(req, executor, TenantLLMService)
import os
assert os.environ["HF_HOME"] == "/lab-hf" and os.environ["HF_HUB_OFFLINE"] == "1"
model = executor.get_vision_sparse_model("sentence_transformers", ci.SPLADE_MODEL)
vectors, _ = model.encode(["a page about thermodynamics"])
assert vectors and len(vectors[0].indices) > 0
"""
        process = lab(script, vision_request(), timeout=900)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])



# ---- P2b (p2b_crowding_design.md section 4): captionless EPUB images where vision indexes, and the skip report ----

P2B_KB_ON = {"enable_vision_rag": True, "vision_adaptive_scope": True}


def p2b_parse(kb_parser_config, parser_config=None, binary=None):
    """Parse mode on the fork's naive EPUB branch (P7a): two images, the second captionless."""
    request_value = epub_fixture(binary or epub_bytes(2, captionless={1}))
    request_value["task"]["parser_config"]["chunk_token_num"] = 8
    request_value["task"]["parser_config"].update(parser_config or {})
    request_value["task"]["kb_parser_config"] = kb_parser_config
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "result.json")
        process = subprocess.run([sys.executable, "-B", "-c", EPUB_PARSE, HERE, json.dumps(request_value), "{}", out],
                                 capture_output=True, timeout=600)
        if process.returncode != 0:
            raise AssertionError(process.stderr.decode()[-3000:])
        return json.loads(Path(out).read_text())


def p2b_images(parsed):
    return sorted((chunk["content_with_weight"], chunk["img_id"]) for chunk in parsed["chunks"] if chunk.get("doc_type_kwd") == "image")


# The real fork's index(): its vision decision, run_vision_sidecar, build_vision_points and region loader, the
# real Storage and Gateway (HTTP) against a loopback gateway double serving the parse's objects. Stand-ins: the
# text embedding (as test_canonical_index_toc), the Qdrant connection, the vision encoder (as C15).
P2B_INDEX = r"""
import asyncio, json, sys
ARGS = list(sys.argv)
sys.path.insert(0, ARGS[1])
import canonical as c, canonical_bootstrap as b, canonical_index as ci
b.isolate("index")
CFG = json.loads(ARGS[2])
modules = b.load_index_modules()
b.allow_endpoint("127.0.0.1", CFG["port"])
executor = modules["executor"]
import numpy
from rag.svr.task_executor_refactor import embedding_service
from api.db.services.tenant_llm_service import TenantLLMService
MODEL_INSTANCE = TenantLLMService.__dict__["model_instance"]

async def embed_chunks(self, chunks, model, parser_config):
    for chunk in chunks:
        if chunk.get("content_with_weight"):
            chunk["q_4_vec"] = [0.5, 0.25, 0.125, 0.0625]
    return 11, 4
embedding_service.EmbeddingService.embed_chunks = embed_chunks

ENCODE_FAILS = []

class Model:
    def encode_visual_pages(self, images):
        if ENCODE_FAILS:
            raise RuntimeError("encoder down")
        return [numpy.ones((2, 4), dtype="float32") for _ in images], 0
    def pool_multivector_toolkit(self, late, **kwargs):
        return numpy.ones(4, dtype="float32")
    def pool_multivector(self, late):
        return [1.0] * 4

async def resolve_vision_runtime(task):
    return Model(), None
executor.resolve_vision_runtime = resolve_vision_runtime
ci.model_key = lambda: ""

def one(spec):
    # one index() per process in production; the adapters unwrap the constructor once
    TenantLLMService.model_instance = MODEL_INSTANCE
    c.FAILURE_MESSAGE = None
    ENCODE_FAILS[:] = [True] if spec.get("encode_fails") else []
    INSERTS = []
    class Conn:
        def create_idx(self, *args):
            pass
        def insert(self, chunks, index_name, kb_id, refresh="wait_for"):
            INSERTS.append([index_name, [{k: ch.get(k) for k in ("id", "content_with_weight", "vision_scope_kwd",
                                                                 "vision_region_chunk_id_kwd")} for ch in chunks]])
            return []
    ci.qdrant_connection = lambda url: Conn()
    request = spec["request"]
    request["gateway_url"] = "http://127.0.0.1:%d" % CFG["port"]
    parsed, binary = ci.read_index_request(json.dumps(request).encode())
    # The run's own objects behind the one loopback double (read_index_request admits no path).
    parsed["gateway_url"] += "/" + spec["name"]
    error, outcome, serialized = None, None, None
    try:
        outcome = asyncio.run(ci.index(parsed, binary))
        serialized = ci.serialize_index_result(parsed, outcome, []).decode()
    except BaseException as caught:
        error = [type(caught).__name__, str(caught), c.failure_code(caught), c.FAILURE_MESSAGE]
    return {"name": spec["name"], "error": error, "outcome": outcome, "serialized": serialized, "inserts": INSERTS}

print("RESULT:" + json.dumps([one(spec) for spec in CFG["runs"]], default=str))
"""


class P2bGateway:
    """The Go gateway's routes the fork's index step calls, on loopback in THIS process; each run reaches its own
    objects through the path prefix /<run> (a missing key answers 404, as the gateway refuses it)."""

    def __init__(self, served):
        self.served = served
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body=b"", kind="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                from urllib.parse import parse_qs, urlparse
                url = urlparse(self.path)
                run, _, route = url.path.lstrip("/").partition("/")
                if route == "objects/get":
                    objects = outer.served.get(run, {})
                    key = parse_qs(url.query)["key"][0]
                    return self.reply(200, objects[key], "application/octet-stream") if key in objects else self.reply(404)
                if route == "document/status":
                    return self.reply(200, b'{"status": "1"}')
                if route == "task/chunk_ids":
                    return self.reply(200, b'{"chunk_ids": null}')
                if route.startswith("state/"):
                    return self.reply(200, b'{"records": []}')
                return self.reply(500)

            def do_PUT(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                return self.reply(200, b"{}")

            do_POST = do_PUT

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def p2b_index_request(parsed, binary):
    req = epub_vision_request()
    req["source"] = dict(name="unit.epub", sha256=c.sha256(binary), bytes_b64=base64.b64encode(binary).decode())
    req["task"].update(size=len(binary), kb_parser_config=dict(P2B_KB_ON))
    req["chunks"] = parsed["chunks"]
    req["object_keys"] = [["kb", o["key"]] for o in parsed["objects"]]
    return req


def p2b_run_index(runs):
    served = {run["name"]: {k: base64.b64decode(v) for k, v in run.pop("served").items()} for run in runs}
    with P2bGateway(served) as gateway:
        process = subprocess.run([sys.executable, "-B", "-c", P2B_INDEX, HERE, json.dumps({"runs": runs, "port": gateway.port})],
                                 capture_output=True, timeout=900)
    line = next((l for l in process.stdout.decode().splitlines() if l.startswith("RESULT:")), None)
    if line is None:
        raise AssertionError("no result (rc=%s): %s" % (process.returncode, process.stderr.decode()[-3000:]))
    return {run["name"]: run for run in json.loads(line[len("RESULT:"):])}


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class P2bLabTests(unittest.TestCase):
    """P7a-P7d and P10c, P10c-miss, P10e on the real fork."""

    @classmethod
    def setUpClass(cls):
        cls.binary = epub_bytes(2, captionless={1})
        cls.on = p2b_parse(dict(P2B_KB_ON))
        # The second image in reading order is the captionless one (fig1), whatever text the parse gave it; the
        # index runs need it (a parse that lost it leaves them absent and P7a reports why).
        images = sorted((chunk for chunk in cls.on.get("chunks", []) if chunk.get("doc_type_kwd") == "image"),
                        key=lambda chunk: chunk["page_num_int"][0])
        cls.runs, cls.captionless_id = {}, None
        if len(images) != 2:
            return
        captionless = images[1]
        objects = {o["key"]: o["bytes_b64"] for o in cls.on["objects"]}
        empty_key = captionless["img_id"].split("-", 1)[1]
        request_value = p2b_index_request(cls.on, cls.binary)
        no_images = epub_bytes(0)
        cls.no_images = p2b_parse(dict(P2B_KB_ON), binary=no_images)
        cls.captionless_id = captionless["id"]
        cls.runs = p2b_run_index([
            dict(name="valid", request=copy.deepcopy(request_value), served=objects),
            dict(name="skip", request=copy.deepcopy(request_value), served=dict(objects, **{empty_key: ""})),
            dict(name="undecodable", request=copy.deepcopy(request_value),
                 served=dict(objects, **{empty_key: base64.b64encode(b"not an image").decode()})),
            dict(name="miss", request=copy.deepcopy(request_value),
                 served={k: v for k, v in objects.items() if k != empty_key}),
            dict(name="noregion", request=p2b_index_request(cls.no_images, no_images), served={}),
            dict(name="skipthenencode", request=copy.deepcopy(request_value), served=dict(objects, **{empty_key: ""}),
                 encode_fails=True),
            dict(name="allskipped", request=copy.deepcopy(request_value), served={k: "" for k in objects}),
        ])

    def test_p7a_the_captionless_image_has_empty_text_where_the_dataset_flag_is_on(self):
        self.assertNotIn("failure", self.on)
        images = p2b_images(self.on)
        self.assertEqual([text for text, _ in images], ["", "figure 0"])
        self.assertEqual({img_id for _, img_id in images}, {"kb-" + o["key"] for o in self.on["objects"]})

    def test_p7a_twin_the_document_flag_with_an_unset_dataset_key_is_on(self):
        twin = p2b_parse({}, parser_config=dict(enable_vision_rag=True, vision_retrieval_id=REF, vision_adaptive_scope=True))
        self.assertEqual([text for text, _ in p2b_images(twin)], ["", "figure 0"])

    def test_p7a_off_without_the_flag_the_fallback_text_stays(self):
        off = p2b_parse({})
        texts = {text for text, _ in p2b_images(off)}
        self.assertIn("figure 0", texts)
        [fallback] = texts - {"figure 0"}
        # the nearest preceding section of the parse (chunk_token_num 8 splits the paragraph)
        self.assertTrue(fallback and fallback in "Paragraph 1 explains the meridian chart in plain words, part 1.", fallback)

    def test_p7b_the_empty_text_chunk_is_stored_without_text_vectors(self):
        script = """
import numpy
from types import SimpleNamespace
from rag.svr.task_executor_refactor.embedding_service import EmbeddingService
chunks = json.loads(%r)
class Model:
    max_length = 512
    def encode(self, texts):
        return numpy.ones((len(texts), 4)), len(texts)
ctx = SimpleNamespace(embed_limiter=asyncio.Semaphore(1), progress_cb=None)
asyncio.run(EmbeddingService(ctx).embed_chunks(chunks, Model(), {}))
empty = [ck for ck in chunks if not ck["content_with_weight"]]
assert len(empty) == 1 and "q_4_vec" not in empty[0], empty
assert all("q_4_vec" in ck for ck in chunks if ck["content_with_weight"]), chunks
""" % json.dumps(self.on["chunks"])
        process = lab(script, epub_vision_request())
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    def test_p7c_the_empty_text_chunk_gets_its_region_unit(self):
        script = self.__class__.P7C % json.dumps(self.on)
        index_request = epub_vision_request()
        index_request["object_keys"] = [["kb", o["key"]] for o in self.on["objects"]]
        process = lab(LabRuntimeTests.EPUB_VISION + script, index_request)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    P7C = """
import json
parsed = json.loads(%r)
objects = {o["key"]: base64.b64decode(o["bytes_b64"]) for o in parsed["objects"]}
gw.get_object = lambda bucket, key: objects[key]
class Model:
    def encode_visual_pages(self, images):
        return [numpy.ones((2, 4), dtype="float32") for _ in images], 0
    def pool_multivector_toolkit(self, late, **kwargs):
        return numpy.ones(4, dtype="float32")
    def pool_multivector(self, late):
        return [1.0] * 4
settings.docStoreConn = None
chunks = parsed["chunks"]
points = asyncio.run(executor.build_vision_points(req["task"], binary, chunks, Model(), None, None))
empty = [ck for ck in chunks if ck.get("doc_type_kwd") == "image" and not ck["content_with_weight"]]
units = [p for p in points if p["vision_region_chunk_id_kwd"] == empty[0]["id"]]
assert len(empty) == 1 and len(units) == 1 and units[0]["content_with_weight"] == "", (empty, units)
"""

    def vision_inserts(self, run):
        return [point for index, batch in run["inserts"] if index.endswith("_vision") for point in batch]

    def test_p7d_the_index_decision_admits_the_flagged_epub_and_builds_the_region_unit(self):
        run = self.runs["valid"]
        self.assertIsNone(run["error"])
        regions = sorted(p["vision_region_chunk_id_kwd"] for p in self.vision_inserts(run))
        self.assertIn(self.captionless_id, regions)
        self.assertEqual(len(regions), 2)

    def test_u4_the_vision_inserts_name_the_tasks_generation(self):
        # P-RC267 U4 (Q3): the fork's own vision step (run_vision_sidecar, through task_vision_generation) writes the
        # collection of the task's stamp, 17 (test_canonical_index.VISION_GENERATION), not generation 0's name.
        names = {index for index, _ in self.runs["valid"]["inserts"] if index.endswith("_vision")}
        self.assertEqual(names, {"ragflow_tenant_kb_g17_vision"})

    def test_p10c_the_result_counts_the_skipped_region_images(self):
        for name, want in (("valid", {"candidates": 2, "skipped": 0, "skipped_without_text": 0}),
                           ("skip", {"candidates": 2, "skipped": 1, "skipped_without_text": 1}),
                           ("undecodable", {"candidates": 2, "skipped": 1, "skipped_without_text": 1}),
                           ("noregion", {"candidates": 0, "skipped": 0, "skipped_without_text": 0})):
            run = self.runs[name]
            self.assertIsNone(run["error"], name)
            self.assertEqual(json.loads(run["serialized"])["vision_region_skips"], want, name)
        self.assertNotIn(self.captionless_id, [p["vision_region_chunk_id_kwd"] for p in self.vision_inserts(self.runs["skip"])])

    def test_p10c_miss_a_missing_object_fails_the_range(self):
        run = self.runs["miss"]
        self.assertIsNone(run["serialized"])
        self.assertEqual(run["error"][2], "gateway_refused", run["error"])

    def test_p10f_lab_the_failure_text_keeps_the_skip_count_after_a_later_failure(self):
        # Review r1 F1: the index wrapper does not overwrite the fork's count-bearing -1 text (the failure document
        # keeps the last negative message).
        run = self.runs["skipthenencode"]
        self.assertIsNone(run["serialized"])
        self.assertEqual(run["error"][:2], ["RuntimeError", "encoder down"], run["error"])
        self.assertEqual(run["error"][3], "Vision indexing failed: 1 of 2 region images skipped: image unavailable "
                                          "(1 without text, unretrievable); encoder down")

    def test_p10f_lab_the_all_skipped_failure_text(self):
        run = self.runs["allskipped"]
        self.assertEqual(run["error"][3], "Vision indexing failed: 2 of 2 region images skipped: image unavailable "
                                          "(1 without text, unretrievable); Vision RAG is enabled but no vision points "
                                          "were generated.", run["error"])

    def test_p10e_the_result_is_what_go_validates(self):
        # The skip run's result, serialized by the sidecar, is the fixture Go's validateIndexResult is pinned
        # against (TestValidateIndexResultAcceptsTheSidecarsVisionResult).
        fixture = Path(HERE) / "testdata" / "go_vision_index_result.json"
        produced = self.runs["skip"]["serialized"]
        self.assertIn('"vision_region_skips":{"candidates":2,"skipped":1,"skipped_without_text":1}', produced)
        if not fixture.exists() or json.loads(fixture.read_text(encoding="utf-8")) != json.loads(produced):
            self.fail("testdata/go_vision_index_result.json is not the skip run's result:\n" + produced)


if __name__ == "__main__":
    unittest.main()
