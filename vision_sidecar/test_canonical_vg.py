"""Visual-graph mode `fork-vg.v1` (unit plan U9; design p5/vg_followup_design.md V3, V8, V9, R2-4).

The host tier needs no fork: the request reader, the build-lease stand-in over a loopback gateway, the adapters,
the outcome mapping, the serializer, the budget and the dispatch. The LAB_RUNTIME tier captures the per-family
point field sets from the vendored `_build_rows` → `QdrantConnection._make_point` in a fresh process and compares
them with the cross-boundary golden `internal/ingestion/forkindex/testdata/vg_point_fields.json` (the Go half reads
the same file). Regenerate it in the lab image with `python -B test_canonical_vg.py --regenerate` (the testdata
directory mounted read-write at `/internal/ingestion/forkindex/testdata`).
"""
import asyncio
import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import canonical as c
import canonical_bootstrap as cb
import canonical_vg as cv

HERE = str(Path(c.__file__).parent)
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
GOLDEN = Path(HERE).resolve().parent / "internal/ingestion/forkindex/testdata/vg_point_fields.json"
GOLDEN_SCHEMA = "vg-point-fields.v1"
TENANT, KB = "tenant", "kb"
# The build's vision generation (P-RC267 U4): N != 0, so a dropped or defaulted value cannot pass as 0.
VISION_GENERATION = 17
REF = "jina-v4@lab@HuggingFace"


def model_config():
    return dict(llm_factory="Jina", llm_name="jina-embeddings-v3", model_type="embedding",
                api_base="http://127.0.0.1:8080/v1", max_tokens=8192)


def vision_config(**changes):
    config: dict[str, Any] = dict(ref=REF, llm_factory="HuggingFace", llm_name="jina-v4", model_type="vision_retrieval",
                                  api_base="http://127.0.0.1:8081/v1", max_tokens=8192, profile=None,
                                  runtime_model_name=None)
    config.update(changes)
    return config


def vg_request(parser_config=None, vision=None, **changes):
    request: dict[str, Any] = dict(
        schema=cv.SCHEMA, request_id="req", scope=dict(tenant_id=TENANT, kb_id=KB, vision_generation=VISION_GENERATION),
        profile=cv.PROFILE,
        task=dict(id="buildrow", tenant_id=TENANT, kb_id=KB, task_type="visual_graph", language="English",
                  kb_parser_config=dict(parser_config or {})),
        collection=f"ragflow_{TENANT}", model_config=model_config(), vision_model_config=vision,
        gateway_url="http://127.0.0.1:9000", settings=dict(qdrant=dict(cb.QDRANT_TEXT_SPARSE)))
    request.update(changes)
    return request


def encode(value):
    return json.dumps(value).encode()


# ------------------------------------------------------------------------------------------------------------
# Request
# ------------------------------------------------------------------------------------------------------------

class RequestTests(unittest.TestCase):
    def test_valid_request_round_trips(self):
        request = cv.read_vg_request(encode(vg_request()))
        self.assertEqual(request["scope"], {"tenant_id": TENANT, "kb_id": KB, "vision_generation": VISION_GENERATION})

    def test_envelope_scope_task_and_collection_refusals(self):
        task = vg_request()["task"]
        for changes, code in ((dict(extra=1), "envelope_fields"),
                              (dict(schema="fork-enrich.v1"), "schema_profile"),
                              # The key present and valid, another key wrong: the closed-set check (O4).
                              (dict(scope=dict(tenant_id=TENANT, kb_id=KB, vision_generation=VISION_GENERATION,
                                               doc_id="d")), "envelope_fields"),
                              # A bad value with a wrong key set: the set first (D-U4-6, sol r1 F1).
                              (dict(scope=dict(tenant_id=TENANT, kb_id=KB, vision_generation=-1, doc_id="d")),
                               "envelope_fields"),
                              # P-RC267 U4 (Q10): absent is refused by name before the closed-set check.
                              (dict(scope=dict(tenant_id=TENANT, kb_id=KB)), "vision_generation"),
                              (dict(scope=dict(tenant_id=TENANT, kb_id=KB, doc_id="d")), "vision_generation"),
                              (dict(scope=dict(tenant_id=TENANT, kb_id=KB, vision_generation=True)), "vision_generation"),
                              (dict(scope=dict(tenant_id=TENANT, kb_id=KB, vision_generation=-1)), "vision_generation"),
                              (dict(scope=dict(tenant_id=TENANT, kb_id=KB, vision_generation=2 ** 31)),
                               "vision_generation"),
                              (dict(scope=dict(tenant_id=TENANT, kb_id=KB, vision_generation="17")), "vision_generation"),
                              (dict(scope=dict(tenant_id=TENANT, kb_id=KB, vision_generation=None)), "vision_generation"),
                              (dict(task=dict(task, kb_id="other")), "task_scope"),
                              (dict(task=dict(task, task_type="graphrag")), "task_scope"),
                              (dict(task=dict(task, doc_id="d")), "envelope_fields"),
                              (dict(task=dict(task, language="")), "task_language"),
                              (dict(task=dict(task, kb_parser_config=[])), "task_config"),
                              (dict(collection="ragflow_other"), "collection"),
                              (dict(model_config=dict(model_config(), api_key="k")), "model_config"),
                              (dict(gateway_url="https://127.0.0.1:9000"), "gateway_url"),
                              (dict(settings=dict(qdrant={})), "qdrant_settings")):
            with self.subTest(code=code, changes=list(changes)), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                cv.read_vg_request(encode(vg_request(**changes)))

    def test_vision_slot_present_exactly_when_the_handler_resolves_one(self):
        # Cells: align_k > 0, text_vision_budget > 0, both 0, unparsable (the fork's 0), vision slot present/absent.
        on_align = dict(visual_graph_align_k=4, vision_retrieval_id=REF)
        on_budget = dict(visual_graph_text_vision_budget="2000", vision_retrieval_id=REF)
        off = dict(visual_graph_align_k=0, visual_graph_text_vision_budget="x", vision_retrieval_id=REF)
        cv.read_vg_request(encode(vg_request(on_align, vision_config())))
        cv.read_vg_request(encode(vg_request(on_budget, vision_config())))
        cv.read_vg_request(encode(vg_request(off, None)))
        for config, vision, code in ((on_align, None, "vision_inputs"), (on_budget, None, "vision_inputs"),
                                     (off, vision_config(), "vision_inputs"),
                                     (dict(on_align, vision_retrieval_id="other@lab@HuggingFace"), vision_config(),
                                      "vision_model_ref"),
                                     (dict(visual_graph_align_k=1, tenant_vision_retrieval_id="7"), vision_config(),
                                      "vision_legacy_model"),
                                     (dict(visual_graph_align_k=1), vision_config(), "vision_model_ref"),
                                     (on_align, vision_config(api_key="k"), "vision_model_credential")):
            with self.subTest(code=code, config=config), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                cv.read_vg_request(encode(vg_request(config, vision)))

    def test_endpoints(self):
        self.assertEqual(cv.endpoints(vg_request()), [("127.0.0.1", 9000), ("127.0.0.1", 8080)])
        self.assertEqual(cv.endpoints(vg_request(dict(visual_graph_align_k=1, vision_retrieval_id=REF), vision_config())),
                         [("127.0.0.1", 9000), ("127.0.0.1", 8080), ("127.0.0.1", 8081)])


# ------------------------------------------------------------------------------------------------------------
# The build-lease stand-in over a loopback gateway
# ------------------------------------------------------------------------------------------------------------

class Loopback(BaseHTTPRequestHandler):
    answers: dict = {}
    seen: list = []

    def log_message(self, *args):
        pass

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        Loopback.seen.append((self.command, self.path))
        status, payload = Loopback.answers.get((self.command, self.path), (404, {"error": "none"}))
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _answer


class LeaseTests(unittest.TestCase):
    def setUp(self):
        Loopback.answers, Loopback.seen = {}, []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Loopback)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.gateway = cv.VGGateway(f"http://127.0.0.1:{self.server.server_address[1]}")
        self.holder = cv.LeaseHolder()
        self.construct = cv.make_build_lease(self.gateway, vg_request(), self.holder)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def answer(self, method, route, status, body):
        Loopback.answers[(method, "/vg-lease/" + route)] = (status, body)

    def test_only_the_requests_own_build_key_is_admitted(self):
        lease = self.construct("visual_graph_build:" + KB, timeout=300, blocking_timeout=0)
        self.assertEqual((lease.lock_key, lease.timeout, lease.blocking_timeout), ("visual_graph_build:kb", 300, 0))
        for key in ("visual_graph_build:other", "artifact_enrichment:kb:doc", "visual_graph_build:" + KB + ":x"):
            with self.subTest(key=key), self.assertRaisesRegex(c.SideEffectDenied, "^lock_scope$"):
                self.construct(key, timeout=300, blocking_timeout=0)
        self.assertEqual(len(self.holder.instances), 1)
        self.assertEqual(Loopback.seen, [])

    def test_the_lease_client_outlives_the_index_budget(self):
        self.assertEqual(cv.LEASE_TIMEOUT, (3 * 60 + 1 + 5) * 60)
        self.assertEqual(self.gateway.lease_client.timeout.read, cv.LEASE_TIMEOUT)
        self.assertEqual(self.gateway.client.timeout.read, 60)

    def test_acquire_200_true_409_false_else_refused(self):
        lease = self.construct("visual_graph_build:kb", timeout=300, blocking_timeout=0)
        self.answer("POST", "acquire", 200, {"acquired": True})
        self.assertIs(lease.acquire(), True)
        for reason in ("contended", "settings"):
            self.answer("POST", "acquire", 409, {"reason": reason})
            self.assertIs(lease.acquire(), False)
            self.assertEqual(lease.refusal, reason)
        for status, body in ((403, {"error": "x"}), (502, {"error": "x"}), (409, {"reason": "other"}),
                             (200, {"acquired": False}), (200, b"not json")):
            self.answer("POST", "acquire", status, body)
            with self.subTest(status=status, body=body), self.assertRaisesRegex(c.SideEffectDenied, "^gateway_refused$"):
                lease.acquire()
        self.assertEqual(set(Loopback.seen), {("POST", "/vg-lease/acquire")})

    def test_extend_409_raises_an_ordinary_exception_and_owned_is_false_after(self):
        lease = self.construct("visual_graph_build:kb", timeout=300, blocking_timeout=0)
        self.answer("POST", "acquire", 200, {"acquired": True})
        self.answer("POST", "extend", 200, {})
        self.answer("GET", "owned", 200, {"owned": True})
        self.assertTrue(lease.acquire())
        self.assertIs(lease.lock.extend(300, replace_ttl=True), True)
        self.assertIs(lease.lock.owned(), True)
        self.assertFalse(self.holder.lost)
        self.answer("POST", "extend", 409, {})
        with self.assertRaises(cv.LeaseLost) as raised:
            lease.lock.extend(300, replace_ttl=True)
        self.assertIsInstance(raised.exception, Exception)
        self.assertTrue(self.holder.lost)
        # Go still answering owned=true cannot revive a lost lease.
        seen = len(Loopback.seen)
        self.assertIs(lease.lock.owned(), False)
        self.assertEqual(len(Loopback.seen), seen)
        with self.assertRaises(cv.LeaseLost):
            lease.lock.extend(300, replace_ttl=True)

    def test_owned_false_from_go_marks_an_acquired_lease_lost(self):
        lease = self.construct("visual_graph_build:kb", timeout=300, blocking_timeout=0)
        self.answer("GET", "owned", 200, {"owned": False})
        self.assertIs(lease.lock.owned(), False)
        self.assertFalse(self.holder.lost)
        self.answer("POST", "acquire", 200, {"acquired": True})
        lease.acquire()
        self.assertIs(lease.lock.owned(), False)
        self.assertTrue(self.holder.lost)
        for body in ({"owned": "no"}, {}):
            self.answer("GET", "owned", 200, body)
            fresh = self.construct("visual_graph_build:kb", timeout=300, blocking_timeout=0)
            with self.subTest(body=body), self.assertRaisesRegex(c.SideEffectDenied, "^gateway_refused$"):
                fresh.lock.owned()

    def test_release_200_else_refused(self):
        lease = self.construct("visual_graph_build:kb", timeout=300, blocking_timeout=0)
        self.answer("POST", "release", 200, {})
        lease.release()
        lease.release()
        self.answer("POST", "release", 409, {})
        with self.assertRaisesRegex(c.SideEffectDenied, "^gateway_refused$"):
            lease.release()


# ------------------------------------------------------------------------------------------------------------
# Adapters, outcome and result
# ------------------------------------------------------------------------------------------------------------

class AdapterTests(unittest.TestCase):
    def test_dataset_lookup_answers_only_the_requests_dataset(self):
        config = dict(visual_graph_knn_k=6)
        get = cv.dataset_lookup(vg_request(config))
        ok, kb = get(KB)
        self.assertTrue(ok)
        self.assertEqual((kb.id, kb.tenant_id, kb.parser_config), (KB, TENANT, config))
        kb.parser_config["visual_graph_knn_k"] = 1
        self.assertEqual(get(KB)[1].parser_config, config)
        with self.assertRaisesRegex(c.SideEffectDenied, "^dataset_scope$"):
            get("other")

    def test_generation_lookup_answers_only_the_requests_dataset(self):
        # P-RC267 U4 (Q10): _load_vision_points' strict read answers the scope's generation, for its dataset only.
        get = cv.generation_lookup(vg_request())
        self.assertEqual(get(KB), VISION_GENERATION)
        with self.assertRaisesRegex(c.SideEffectDenied, "^dataset_scope$"):
            get("other")

    def test_harvest_is_denied(self):
        with self.assertRaisesRegex(c.SideEffectDenied, "^visual_graph_harvest$"):
            cv.deny_harvest("kb")

    def test_point_family(self):
        for row, family in (({"knowledge_graph_kwd": "entity", "entity_type_kwd": "figure"}, "entity:figure"),
                            ({"knowledge_graph_kwd": "entity", "entity_type_kwd": "text_chunk",
                              "important_kwd": ["txt:x"]}, "entity:text_chunk"),
                            ({"knowledge_graph_kwd": "relation", "important_kwd": ["adjacent"]}, "relation:adjacent"),
                            ({"knowledge_graph_kwd": "relation"}, "relation:")):
            self.assertEqual(cv.point_family(row), family)

    def test_row_counter_counts_accepted_inserts_by_family(self):
        class Conn:
            def __init__(self):
                self.answers = [[], ["boom"], []]

            def insert(self, documents, index_name, knowledgebase_id=None):
                return self.answers.pop(0)

        conn, counter = Conn(), cv.RowCounter()
        counter.install(conn)
        entity = {"knowledge_graph_kwd": "entity", "entity_type_kwd": "figure"}
        relation = {"knowledge_graph_kwd": "relation", "important_kwd": ["adjacent"]}
        self.assertEqual(conn.insert([entity, relation], "ix", "kb"), [])
        self.assertEqual(conn.insert([entity], "ix", "kb"), ["boom"])
        self.assertEqual(conn.insert([relation], "ix", knowledgebase_id="kb"), [])
        self.assertEqual(counter.by_family, {"entity:figure": 1, "relation:adjacent": 2})

    def test_image_encodes_count_images_at_the_bundle_class(self):
        class Bundle:
            def encode_visual_pages(self, images):
                return [[0.0]] * len(images), 0

        counter = cv.ImageEncodes()
        counter.install(Bundle)
        self.assertEqual(Bundle().encode_visual_pages(["a", "b"]), ([[0.0], [0.0]], 0))
        Bundle().encode_visual_pages(["c"])
        self.assertEqual(counter.count, 3)


class InstallTests(unittest.TestCase):
    """VGRun.install over stand-in modules: every replacement lands on the name the fork reads."""

    def test_every_side_effect_is_replaced_by_name(self):
        class TenantLLMService:
            @classmethod
            def model_instance(cls):
                return "wrapped"

            @staticmethod
            def increase_usage_by_id(*args):
                return None

        TenantLLMService.__dict__["model_instance"].__func__.__wrapped__ = lambda cls: "constructor"

        class Langfuse:
            pass

        class Store:
            pass

        class Knowledgebase:
            pass

        class Bundle:
            def encode_visual_pages(self, images):
                return [], 0

        class Dealer:
            def __init__(self, conn):
                self.conn = conn

        class Conn:
            def insert(self, documents, *args):
                return []

        modules = {"task_handler": SimpleNamespace(KnowledgebaseService=Knowledgebase),
                   "text_lexical_migration": SimpleNamespace(SqlMigrationStateStore=Store),
                   "llm_service": SimpleNamespace(LLMBundle=Bundle)}
        settings, redis_conn = SimpleNamespace(), SimpleNamespace(RedisDistributedLock=None, REDIS_CONN=None)
        harvest, tenant_models = SimpleNamespace(), SimpleNamespace()
        conn = Conn()
        request = vg_request(dict(visual_graph_align_k=2, vision_retrieval_id=REF), vision_config())
        run = cv.VGRun(request, cv.VGGateway("http://127.0.0.1:9"))
        with patch.object(cv.ci, "qdrant_connection", lambda url: conn):
            run.install(modules, settings, SimpleNamespace(Dealer=Dealer), redis_conn, harvest, tenant_models,
                        TenantLLMService, Langfuse)
        self.assertIs(settings.docStoreConn, conn)
        self.assertIsInstance(settings.retriever, Dealer)
        self.assertIs(settings.retriever.conn, conn)
        self.assertIsInstance(settings.STORAGE_IMPL, c.Closed)
        self.assertIs(settings.DOC_ENGINE_QDRANT, True)
        self.assertEqual(settings.QDRANT, cb.QDRANT_TEXT_SPARSE)
        self.assertIsInstance(redis_conn.REDIS_CONN, c.Closed)
        with self.assertRaisesRegex(c.SideEffectDenied, "^lock_scope$"):
            redis_conn.RedisDistributedLock("visual_graph_build:other")
        self.assertIsInstance(redis_conn.RedisDistributedLock("visual_graph_build:kb"), cv.GatewayBuildLease)
        for name in ("read_harvest", "clear_harvest"):
            with self.subTest(name=name), self.assertRaisesRegex(c.SideEffectDenied, "^visual_graph_harvest$"):
                getattr(harvest, name)("kb")
        self.assertEqual(getattr(Knowledgebase, "get_by_id")("kb")[1].parser_config["visual_graph_align_k"], 2)
        self.assertEqual(getattr(Knowledgebase, "get_vision_generation")("kb"), VISION_GENERATION)
        with self.assertRaisesRegex(c.SideEffectDenied, "^dataset_scope$"):
            getattr(Knowledgebase, "get_vision_generation")("other")
        with self.assertRaisesRegex(c.SideEffectDenied, "^side_effect_denied$"):
            TenantLLMService.increase_usage_by_id("id", 1)
        self.assertEqual(TenantLLMService.model_instance(), "constructor")
        self.assertEqual(tenant_models.get_vision_model_config_by_name(TENANT, "vision_retrieval", REF)["llm_name"],
                         "jina-v4")
        with self.assertRaisesRegex(c.SideEffectDenied, "^vision_legacy_model$"):
            tenant_models.get_model_config_by_id(TENANT, "vision_retrieval", "7")
        for name in ("_database_records", "_database_insert", "_database_update", "_database_delete"):
            self.assertTrue(callable(getattr(Store, name)), name)
        conn.insert([{"knowledge_graph_kwd": "entity", "entity_type_kwd": "figure"}], "ix", "kb")
        self.assertEqual(run.rows.by_family, {"entity:figure": 1})
        Bundle().encode_visual_pages(["img"])
        self.assertEqual(run.images.count, 1)

    def test_without_the_vision_slot_both_lookups_deny(self):
        tenant_models = SimpleNamespace()
        run = cv.VGRun(vg_request(), cv.VGGateway("http://127.0.0.1:9"))

        class TenantLLMService:
            @classmethod
            def model_instance(cls):
                return None

        TenantLLMService.__dict__["model_instance"].__func__.__wrapped__ = lambda cls: None
        modules = {"task_handler": SimpleNamespace(KnowledgebaseService=type("K", (), {})),
                   "text_lexical_migration": SimpleNamespace(SqlMigrationStateStore=type("S", (), {})),
                   "llm_service": SimpleNamespace(LLMBundle=type("B", (), {"encode_visual_pages": lambda self, i: i}))}
        with patch.object(cv.ci, "qdrant_connection", lambda url: SimpleNamespace(insert=lambda *a: [])):
            run.install(modules, SimpleNamespace(), SimpleNamespace(Dealer=lambda conn: conn), SimpleNamespace(),
                        SimpleNamespace(), tenant_models, TenantLLMService, type("L", (), {}))
        for name in ("get_vision_model_config_by_name", "get_model_config_by_id"):
            with self.subTest(name=name), self.assertRaisesRegex(c.SideEffectDenied, "^side_effect_denied$"):
                getattr(tenant_models, name)(TENANT, "vision_retrieval", REF)


class OutcomeTests(unittest.TestCase):
    def run_of(self, events=(), lost=False, rows=None, images=0):
        run = cv.VGRun(vg_request(), gateway=None)
        for prog, msg in events:
            run.recorder.progress(None, prog=prog, msg=msg)
        if lost:
            lease = cv.GatewayBuildLease(None, "visual_graph_build:kb", 300, 0)
            lease.acquired = lease.lost = True
            run.holder.instances.append(lease)
        run.rows.by_family = dict(rows or {})
        run.images.count = images
        return run

    def test_ok_only_after_the_final_progress_without_failure(self):
        run = self.run_of([(0.05, "scrolling"), (1.0, "visual graph built"), (1.0, "Visual graph done (1.00s)")],
                          rows={"entity:figure": 3})
        self.assertEqual(run.result(), {"status": "ok", "rows_by_family": {"entity:figure": 3}, "lease_lost": False,
                                        "image_encodes": 0})

    def test_negative_progress_without_exception_is_an_error(self):
        run = self.run_of([(-1.0, "Cannot find a valid dataset for the visual_graph task")])
        self.assertEqual(run.result()["status"], "error")
        self.assertEqual(run.result()["error"], "Cannot find a valid dataset for the visual_graph task")

    def test_return_without_completion_is_an_error(self):
        self.assertEqual(self.run_of([(0.2, "x")]).result()["status"], "error")
        self.assertEqual(self.run_of().result()["status"], "error")

    def test_exception_text_wins_and_is_bounded(self):
        run = self.run_of([(0.8, "writing graph rows")], lost=True, rows={"relation:adjacent": 64}, images=2)
        result = run.result(cv.error_text(RuntimeError("visual_graph: lost the build lease " + "x" * 5000)))
        self.assertEqual(result["status"], "error")
        self.assertTrue(result["error"].startswith("RuntimeError: visual_graph: lost the build lease"))
        self.assertEqual(len(result["error"]), cv.MAX_ERROR)
        self.assertEqual((result["lease_lost"], result["rows_by_family"], result["image_encodes"]),
                         (True, {"relation:adjacent": 64}, 2))

    def test_serializer_accepts_exactly_the_wire_shape(self):
        ok = {"status": "ok", "rows_by_family": {"entity:figure": 1}, "lease_lost": False, "image_encodes": 0}
        self.assertEqual(json.loads(cv.serialize_vg_result(ok)), dict(ok, schema="fork-vg.v1"))
        error = dict(ok, status="error", error="RuntimeError: x")
        self.assertEqual(json.loads(cv.serialize_vg_result(error))["error"], "RuntimeError: x")
        for changes, code in ((dict(status="done"), "vg_result"), (dict(extra=1), "vg_result"),
                              (dict(error="x"), "vg_error"), (dict(status="error"), "vg_error"),
                              (dict(status="error", error="x" * 4097), "vg_error"),
                              (dict(rows_by_family={"entity:figure": -1}), "rows_by_family"),
                              (dict(rows_by_family={"": 1}), "rows_by_family"),
                              (dict(rows_by_family={"entity:figure": True}), "rows_by_family"),
                              (dict(lease_lost=0), "lease_lost"), (dict(image_encodes=-1), "image_encodes")):
            with self.subTest(code=code, changes=changes), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                cv.serialize_vg_result(dict(ok, **changes))
        missing = dict(ok)
        del missing["lease_lost"]
        with self.assertRaisesRegex(c.BoundaryError, "^vg_result$"):
            cv.serialize_vg_result(missing)


class DispatchTests(unittest.TestCase):
    def run_main(self, blob, prelude=""):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b
b.isolate = lambda mode="canonical": None
b.allow_endpoint = lambda *a: None
%s
raise SystemExit(canonical.main())
""" % prelude
        process = subprocess.run([sys.executable, "-B", "-c", script, HERE], input=blob, capture_output=True, timeout=30)
        return process.stderr.decode().strip()

    def test_schema_selects_the_vg_mode(self):
        marker = "canonical.run_vg_mode = lambda blob: (_ for _ in ()).throw(canonical.BoundaryError('vg_dispatched'))"
        self.assertEqual(self.run_main(encode({"schema": "fork-vg.v1"}), marker), "canonical: vg_dispatched")
        self.assertEqual(self.run_main(encode({"schema": "fork-vg.v1"})), "canonical: envelope_fields")
        self.assertEqual(self.run_main(encode({"schema": "fork-enrich.v1"}), marker), "canonical: envelope_fields")

    def test_isolation_mode_and_budget(self):
        self.assertEqual(cb.BUDGETS["visual_graph"], 24 * 60 * 60)
        self.assertNotIn("visual_graph", cb.LONG_LIVED_MODES)
        recorded = []
        with patch.object(cb, "isolate", lambda mode="canonical": recorded.append(mode)), \
                patch.object(cv, "read_vg_request", side_effect=c.BoundaryError("stop")), \
                self.assertRaisesRegex(c.BoundaryError, "^stop$"):
            c.run_vg_mode(b"{}")
        self.assertEqual(recorded, ["visual_graph"])


# ------------------------------------------------------------------------------------------------------------
# Lab tier: the golden point field sets, and the real fork lease
# ------------------------------------------------------------------------------------------------------------

def _lab_activate():
    """The fork's imports in this fresh process, as the modes load them: inert config, the ORM denied."""
    import peewee
    peewee.Database.connect = c.deny
    peewee.Database.execute_sql = c.deny
    cb.write_inert_config()
    from lab_imports import activate
    activate(resource_base="/lab-assets")


def capture_point_fields():
    """Every family `_build_rows` writes, through `QdrantConnection._make_point` as `insert` calls it (text-lexical
    collection, include_text_lexical=True), from one synthetic graph that reaches every row builder: figure, text and
    cluster entities; adjacent (figure-figure and the structural figure-text variant), visually_similar, depicted_in
    (shared-space and grounding), in_visual_cluster, textually_similar and cross_modal_similar relations. Returns the
    golden document; refuses a family whose variants differ in their field sets."""
    _lab_activate()
    import rag.visual_graph as vg
    from rag.utils.qdrant_conn import QdrantConnection

    figures = {}
    for n, (doc, page) in enumerate((("doc1", 1), ("doc1", 2), ("doc2", 5))):
        pid = f"vp{n}"
        figures[pid] = {"id": pid, "doc_id": doc, "page_num_int": [page], "docnm_kwd": f"{doc}.pdf",
                        "doc_type_kwd": "figure", "img_id": f"kb-img{n}", "content_with_weight": f"figure {n}",
                        vg.VISION_SOURCE_CHUNK_IDS_FIELD: [f"c{n}"]}
    names = {pid: vg.figure_node_name(f["doc_id"], vg._first_page(f), pid) for pid, f in figures.items()}
    text_nodes = {f"c{n}": {"id": f"c{n}", "doc_id": "doc1", "page_num_int": [n + 1], "docnm_kwd": "doc1.pdf",
                            "content_with_weight": f"text chunk {n}"} for n in range(2)}

    class Encoder:
        def encode(self, texts):
            return [[0.5] * 8 for _ in texts], 0

    rows = asyncio.run(vg._build_rows(
        KB, Encoder(), figures, names, [("vp0", "vp1", 1)], [("vp0", "vp2", 1)], radius=1, knn_k=6,
        depicted=[("entity a", "vp0", 1, vg.ALIGN_SOURCE_SHARED_SPACE), ("entity b", "vp1", 1, vg.ALIGN_SOURCE_GROUNDING)],
        align_k=4, clusters={0: {"comm0": ["vp0", "vp1"]}}, text_nodes=text_nodes, text_edges=[("c0", "c1", 1)],
        structural_pairs=[("vp0", "c0")], text_k=4, cross_edges=[("c1", "vp2", 1)], tv_k=4))
    conn = object.__new__(QdrantConnection)
    families: dict[str, dict] = {}
    for row in rows:
        _point_id, _field, point = conn._make_point(f"ragflow_{TENANT}", row, KB, include_text_lexical=True)
        payload: dict[str, Any] = dict(point.payload or {})
        vectors: dict[str, Any] = dict(point.vector) if isinstance(point.vector, dict) else {}
        entry: dict[str, Any] = {"payload_fields": sorted(payload), "vector_names": sorted(vectors),
                 "discriminators": {key: payload[key] for key in
                                    ("knowledge_graph_kwd", vg.VISUAL_GRAPH_MARKER_FIELD, "available_int")}}
        if payload["knowledge_graph_kwd"] == "entity":
            entry["discriminators"]["entity_type_kwd"] = payload["entity_type_kwd"]
        else:
            entry["discriminators"]["important_kwd"] = payload["important_kwd"]
        family = cv.point_family(row)
        if family in families and families[family] != entry:
            raise AssertionError(f"family {family} has variants with different field sets")
        families[family] = entry
    return {"schema": GOLDEN_SCHEMA,
            "source": "vision_sidecar/test_canonical_vg.py capture_point_fields: rag/visual_graph.py _build_rows -> "
                      "rag/utils/qdrant_conn.py QdrantConnection._make_point (include_text_lexical=True)",
            "families": dict(sorted(families.items()))}


def golden_bytes(document):
    return (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()


def capture_in_fresh_process():
    process = subprocess.run([sys.executable, "-B", str(Path(HERE) / "test_canonical_vg.py"), "--capture"],
                             capture_output=True, timeout=600, cwd=HERE)
    if process.returncode != 0:
        raise AssertionError(process.stderr.decode()[-4000:])
    return json.loads(process.stdout.decode().splitlines()[-1])


EXPECTED_FAMILIES = ["entity:figure", "entity:figure_cluster", "entity:text_chunk", "relation:adjacent",
                     "relation:cross_modal_similar", "relation:depicted_in", "relation:in_visual_cluster",
                     "relation:textually_similar", "relation:visually_similar"]


class GoldenFileTests(unittest.TestCase):
    """Host and lab: the golden file's own shape, as the Go half (unit U8) reads it."""

    def test_golden_shape(self):
        document = json.loads(GOLDEN.read_text())
        self.assertEqual(document["schema"], GOLDEN_SCHEMA)
        self.assertEqual(sorted(document["families"]), EXPECTED_FAMILIES)
        for family, entry in document["families"].items():
            with self.subTest(family=family):
                self.assertEqual(entry["discriminators"]["visual_graph_kwd"], "vg1")
                self.assertEqual(entry["discriminators"]["available_int"], 0)
                self.assertNotIn("doc_id", entry["payload_fields"])
                for field in ("id", "kb_id", "source_id", "visual_graph_kwd", "knowledge_graph_kwd"):
                    self.assertIn(field, entry["payload_fields"])
                self.assertFalse(any(f.startswith("q_") and f.endswith("_vec") for f in entry["payload_fields"]))
        self.assertEqual(GOLDEN.read_bytes(), golden_bytes(document))


@unittest.skipUnless(LAB_RUNTIME, "requires the isolated lab runtime")
class LabGoldenTests(unittest.TestCase):
    def test_capture_equals_the_golden(self):
        self.assertEqual(golden_bytes(capture_in_fresh_process()), GOLDEN.read_bytes())


def fork_lease_cells():
    """The real `_kb_build_lock` (rag/visual_graph.py:1760) over the stand-in, in a fresh lab process: a foreign key,
    an acquire 409 per reason, and a 409 extend with the fork's renewer (lease shortened to 0.6 s in this process:
    one renewal at 0.2 s, the ownership check at 0.4 s, inside the lease window)."""
    _lab_activate()
    import rag.visual_graph as vg
    from rag.utils import redis_conn

    class Gateway(cv.VGGateway):
        def __init__(self, answers):
            self.answers, self.calls = answers, []

        def _lease(self, method, route):
            self.calls.append(route)
            return self.answers[route]

    def install(answers):
        gateway, holder = Gateway(answers), cv.LeaseHolder()
        redis_conn.RedisDistributedLock = cv.make_build_lease(gateway, vg_request(), holder)
        return gateway, holder

    async def enter(kb, body=None):
        try:
            async with vg._kb_build_lock(kb) as lease:
                if body is not None:
                    await body(lease)
        except BaseException as error:
            return type(error).__name__, str(error)
        return "returned", ""

    cells = {}
    install({})
    cells["foreign_key"] = asyncio.run(enter("other"))
    for reason in cv.ACQUIRE_REFUSALS:
        gateway, _holder = install({"acquire": (409, {"reason": reason})})
        cells["acquire_" + reason] = list(asyncio.run(enter(KB))) + [gateway.calls]
    vg.VISUAL_GRAPH_BUILD_LEASE_SECONDS = 0.6
    gateway, holder = install({"acquire": (200, {"acquired": True}), "extend": (409, {}),
                               "owned": (200, {"owned": True}), "release": (200, {})})

    async def after_renewal(lease):
        await asyncio.sleep(0.4)
        cells["owned_after_409_extend"] = lease.owned()
        vg._assert_still_owned(lease, KB, "inserting the new graph")

    cells["extend_409"] = list(asyncio.run(enter(KB, after_renewal))) + [sorted(set(gateway.calls)), holder.lost]
    return cells


@unittest.skipUnless(LAB_RUNTIME, "requires the isolated lab runtime")
class LabForkLeaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        process = subprocess.run([sys.executable, "-B", str(Path(HERE) / "test_canonical_vg.py"), "--fork-lease"],
                                 capture_output=True, timeout=600, cwd=HERE)
        if process.returncode != 0:
            raise AssertionError(process.stderr.decode()[-4000:])
        cls.cells = json.loads(process.stdout.decode().splitlines()[-1])

    def test_a_foreign_key_is_refused_before_any_route(self):
        self.assertEqual(self.cells["foreign_key"], ["SideEffectDenied", "lock_scope"])

    def test_acquire_409_is_the_forks_own_refusal(self):
        for reason in cv.ACQUIRE_REFUSALS:
            name, text, calls = self.cells["acquire_" + reason]
            self.assertEqual(name, "RuntimeError")
            self.assertEqual(text, "visual_graph: another build already holds the lease for KB kb — refusing to run a "
                                   "second one")
            # No release for a lease never acquired.
            self.assertEqual(calls, ["acquire"])

    def test_a_409_extend_ends_in_the_forks_own_abort(self):
        name, text, calls, lost = self.cells["extend_409"]
        self.assertIs(self.cells["owned_after_409_extend"], False)
        self.assertEqual(name, "RuntimeError")
        self.assertIn("lost the build lease for KB kb before inserting the new graph", text)
        self.assertEqual(calls, ["acquire", "extend", "release"])
        self.assertIs(lost, True)


class QdrantLoopback(BaseHTTPRequestHandler):
    """The gateway for the build smoke: no vision collection exists; every other route is not served."""
    seen: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        QdrantLoopback.seen.append(("GET", self.path))
        if self.path.startswith("/qdrant/collections/") and self.path.endswith("/exists"):
            status, body = 200, {"result": {"exists": False}, "status": "ok", "time": 0}
        else:
            status, body = 404, {"status": {"error": "not served"}}
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def build_smoke():
    """`build` end to end on the real handler (load, every installer, LLMBundle, `_run_visual_graph`), against a
    gateway with no vision collection: the fork's own fail-closed RuntimeError becomes `status: error`."""
    _lab_activate()
    server = ThreadingHTTPServer(("127.0.0.1", 0), QdrantLoopback)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    request = vg_request(gateway_url=f"http://127.0.0.1:{server.server_address[1]}")
    outcome = asyncio.run(cv.build(request))
    return {"outcome": outcome, "seen": QdrantLoopback.seen}


@unittest.skipUnless(LAB_RUNTIME, "requires the isolated lab runtime")
class LabBuildTests(unittest.TestCase):
    def test_a_fork_exception_is_status_error_with_its_text(self):
        process = subprocess.run([sys.executable, "-B", str(Path(HERE) / "test_canonical_vg.py"), "--build-smoke"],
                                 capture_output=True, timeout=600, cwd=HERE)
        if process.returncode != 0:
            raise AssertionError(process.stderr.decode()[-4000:])
        cell = json.loads(process.stdout.decode().splitlines()[-1])
        self.assertEqual(cell["outcome"], {
            "status": "error", "rows_by_family": {}, "lease_lost": False, "image_encodes": 0,
            "error": "RuntimeError: visual_graph: no vision collection found for KB kb — is Vision RAG enabled and "
                     "ingested?"})
        # The per-KB collection of the scope's generation first (P-RC267 U4, Q10), then the legacy tenant-wide one
        # (rag/visual_graph.py:1921-1930).
        per_kb = f"ragflow_{TENANT}_{KB}_g{VISION_GENERATION}_vision"
        self.assertEqual(cell["seen"], [["GET", f"/qdrant/collections/{per_kb}/exists"],
                                        ["GET", f"/qdrant/collections/ragflow_{TENANT}_vision/exists"]])


def _main():
    if "--build-smoke" in sys.argv:
        print(json.dumps(build_smoke()))
        return 0
    if "--fork-lease" in sys.argv:
        print(json.dumps(fork_lease_cells()))
        return 0
    if "--capture" in sys.argv:
        print(json.dumps(capture_point_fields()))
        return 0
    if "--regenerate" in sys.argv:
        GOLDEN.write_bytes(golden_bytes(capture_in_fresh_process()))
        return 0
    unittest.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
