"""Enrichment mode `fork-enrich.v1` (design artifact_enrichment/design.md Q2, Q6, Q7; pins P38-P48, P51-P53,
P57, P59).

The host tier needs no fork: the request reader, the gateway client over a loopback server, the adapters with
stand-in gateways, the bounded adjudicator with a fake original, the serializer and the mode dispatch. The
LAB_RUNTIME tier runs the real vendored `TaskHandler._run_artifact_enrichment` once per spec in one isolated
process, against a recording store stand-in, a recording gateway stand-in, a fake TEI embedding endpoint and the
TOC tests' fake OpenAI-compatible chat endpoint as the VLM; `LabStubLaneTests` runs the lane against the harness
chat stub (harness/chat_stub.py) in strict mode instead, answered by its `adjudication` rule (design Q6).
"""
import asyncio
import contextvars
import json
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import canonical as c
import canonical_bootstrap as cb
import canonical_enrich as ce
import canonical_index as ci
from test_canonical_index_toc import FakeChat
from test_canonical_index_vision import HERE, LAB_RUNTIME, REF, vision_config

# The dataset picker as the fork stores it: the tenant_model id the lane resolves (design Q6).
VLM_REF = "62812a38b00c11f1b27127838a5dd4f4"
GENERATION = "log-1"
# The verdict's vision generation on the task (P-RC267 U4): N != 0, so a dropped or defaulted value cannot pass as 0.
VISION_GENERATION = 17


def vlm_config(**changes) -> dict[str, Any]:
    config: dict[str, Any] = dict(ref=VLM_REF, llm_factory="OpenAI-API-Compatible", llm_name="vlm-model", model_type="image2text",
                  api_base="http://127.0.0.1:1/run/v1", max_tokens=4096, mode="stub", runtime_model_name="vlm-model")
    config.update(changes)
    return config


def chunk_id(n):
    return "%016x" % (0x1000 + n)


def fixture_chunks(*, ordinals=True, stale_stamp=True, heading_marker=False, pairs=5) -> list[dict[str, Any]]:
    """A text-only document the discovery turns into one deterministic paragraph group (chunks 0,1: the first ends
    in a comma) and `pairs` (five) `formula_split` abstain candidates (adjacent image pairs with crops, separated by
    sentence-final text so no pair touches the next), plus a stale group point and a stale member stamp for the
    GC. Every content is unique (the skip filter drops stems repeated across pages)."""
    rows: list[dict[str, Any]] = []

    def row(n, content, **extra):
        r: dict[str, Any] = dict(id=chunk_id(n), doc_id="doc", kb_id="kb", content_with_weight=content, page_num_int=[1],
                 available_int=1, docnm_kwd="fixture.pdf")
        if ordinals:
            r.update(chunk_order_int=n, chunk_sub_ord_int=0)
        r.update(extra)
        rows.append(r)

    row(0, "Alpha opens the paragraph,")
    row(1, "Beta closes the paragraph.")
    words = ["gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa", "lambda", "mu"]
    n = 2
    for pair in range(pairs):
        for side in range(2):
            word = words[pair * 2 + side]
            row(n, f"Panel {word} crop.", doc_type_kwd="image", img_id=f"kb-crop-{n}",
                position_int=[[1, 10, 90, 10 + 20 * n, 30 + 20 * n]])
            n += 1
        row(n, f"Separator {pair} ends here.")
        n += 1
    if stale_stamp:
        rows[-1].update(artifact_group_id="feedfacefeedface", artifact_group_ord=0)
    if heading_marker:
        rows[1]["heading_prefix_kwd"] = "Chapter one"
    return rows


def stale_group_point() -> dict[str, Any]:
    return dict(id="feedfacefeedface", doc_id="doc", kb_id="kb", vision_scope_kwd="group", artifact_group_id="feedfacefeedface",
                artifact_group_kind="paragraph", content_with_weight="stale group", available_int=1)


def crop_keys(rows):
    return [["kb", r["img_id"].split("-", 1)[1]] for r in rows if r.get("img_id")]


def enrich_request(*, vlm=True, vision=False, dry_run=False, cap=10, chunks=None, unresolvable=False) -> dict[str, Any]:
    """`unresolvable`: the lane is on (the picker is set) but Go refused its model (review r1 F1): no slot, cap 0."""
    rows = chunks if chunks is not None else fixture_chunks()
    kb_parser_config: dict[str, Any] = dict(chunk_token_num=0, artifact_enrichment_enabled=True)
    parser_config: dict[str, Any] = dict(chunk_token_num=0)
    if vlm or unresolvable:
        kb_parser_config["artifact_enrichment_vlm_model"] = VLM_REF
    vlm = vlm and not unresolvable
    if vision:
        parser_config.update(enable_vision_rag=True, vision_retrieval_id=REF)
        kb_parser_config.update(enable_vision_rag=True, vision_retrieval_id=REF)
    task: dict[str, Any] = dict(id="enrich-task", tenant_id="tenant", kb_id="kb", doc_id="doc", generation=GENERATION, name="fixture.pdf",
                type="pdf", size=12, location="", parser_id="naive", from_page=0, to_page=100000000, language="English",
                pagerank=0, llm_id="", embd_id="m@lab@HuggingFace", tenant_embd_id="", tenant_llm_id="", img2txt_id="",
                asr_id="", parser_config=parser_config, kb_parser_config=kb_parser_config, vision_generation=VISION_GENERATION)
    return dict(schema=ce.SCHEMA, request_id="enrich-1", profile=ce.PROFILE,
                scope=dict(tenant_id="tenant", kb_id="kb", doc_id="doc", generation=GENERATION), task=task,
                collection="ragflow_tenant",
                model_config=dict(llm_factory="HuggingFace", llm_name="m", model_type="embedding",
                                  api_base="http://127.0.0.1:1", max_tokens=4096),
                gateway_url="http://forkindex:18090", settings={"qdrant": dict(cb.QDRANT_TEXT_SPARSE)},
                object_keys=crop_keys(rows), embedding_batch_size=16, doc_bulk_size=4,
                vision_model_config=vision_config() if vision else None,
                vlm_model_config=vlm_config() if vlm else None, vlm_call_cap=cap if vlm else 0, vlm_unresolvable=unresolvable,
                vlm_dry_run=dry_run, parse_generation=GENERATION)


def encode(value):
    return json.dumps(value).encode()


# ------------------------------------------------------------------------------------------------------------
# Host tier
# ------------------------------------------------------------------------------------------------------------

class RequestTests(unittest.TestCase):
    def test_admitted_shapes(self):
        for req in (enrich_request(), enrich_request(vlm=False), enrich_request(vision=True),
                    enrich_request(dry_run=True), enrich_request(vlm=False, chunks=[]), enrich_request(unresolvable=True)):
            parsed = ce.read_enrich_request(encode(req))
            self.assertEqual(parsed["scope"]["doc_id"], "doc")

    def test_object_keys_have_no_count_bound(self):
        # The allow-list is the document's whole inventory (TCM documents hold up to about 19k objects); the request's
        # byte bound (input_limit) is its only size bound, as in parse and index mode's per-range count bound it is not.
        req = enrich_request()
        req["object_keys"] = req["object_keys"] + [["kb", "extra-%d" % i] for i in range(c.MAX_OBJECTS + 1)]
        parsed = ce.read_enrich_request(encode(req))
        self.assertEqual(len(parsed["object_keys"]), len(req["object_keys"]))

    def test_rejections_by_name(self):
        def mutations():
            return {
                "envelope_fields": [lambda r: r.pop("object_keys"), lambda r: r.pop("embedding_batch_size"),
                                    lambda r: r.pop("doc_bulk_size"), lambda r: r.pop("vlm_call_cap"),
                                    lambda r: r.pop("vlm_unresolvable"),
                                    lambda r: r.pop("parse_generation"), lambda r: r.update(chunks=[]),
                                    lambda r: r.update(source=None)],
                "schema_profile": [lambda r: r.update(schema="fork-index.v1"), lambda r: r.update(profile="x")],
                "task_scope": [lambda r: r["task"].update(doc_id="other"), lambda r: r["task"].update(generation="g2")],
                "task_config": [lambda r: r["task"].update(kb_parser_config=None)],
                "task_language": [lambda r: r["task"].update(language="")],
                "task_source": [lambda r: r["task"].pop("name")],
                # P-RC267 U4 (Q4): the task's stamp, absent or bad, refused by name before any side effect.
                "task_vision_generation": [lambda r: r["task"].pop("vision_generation"),
                                           lambda r: r["task"].update(vision_generation=None),
                                           lambda r: r["task"].update(vision_generation=True),
                                           lambda r: r["task"].update(vision_generation="17"),
                                           lambda r: r["task"].update(vision_generation=17.0),
                                           lambda r: r["task"].update(vision_generation=-1),
                                           lambda r: r["task"].update(vision_generation=2 ** 31)],
                "collection": [lambda r: r.update(collection="ragflow_other")],
                "model_config": [lambda r: r["model_config"].pop("api_base"), lambda r: r["model_config"].update(extra=1)],
                "embedding_batch_size": [lambda r: r.update(embedding_batch_size=0)],
                "doc_bulk_size": [lambda r: r.update(doc_bulk_size="4")],
                "gateway_url": [lambda r: r.update(gateway_url="https://forkindex:18090")],
                "qdrant_settings": [lambda r: r["settings"]["qdrant"].update(sparse_model="bm25")],
                "object_keys": [lambda r: r.update(object_keys=None), lambda r: r.update(object_keys=[["other", "k"]]),
                                lambda r: r.update(object_keys=[["kb", "a"], ["kb", "a"]]), lambda r: r.update(object_keys=[["kb"]])],
                "identifier": [lambda r: r.update(object_keys=[["kb", "a/b"]]), lambda r: r.update(request_id="")],
                "vision_model_type": [lambda r: r.update(vision_model_config=vision_config(model_type="embedding"))],
                "vision_model_config": [lambda r: r.update(vision_model_config={})],
                # P38: a cap without a lane; a non-integer or negative cap.
                "vlm_call_cap": [lambda r: r.update(vlm_model_config=None, vlm_call_cap=1), lambda r: r.update(vlm_call_cap=-1),
                                 lambda r: r.update(vlm_call_cap="3"), lambda r: r.update(vlm_call_cap=True)],
                "vlm_model_ref": [lambda r: r["task"]["kb_parser_config"].update(artifact_enrichment_vlm_model="other@x@y"),
                                  lambda r: r["task"]["kb_parser_config"].pop("artifact_enrichment_vlm_model")],
                "vlm_model_type": [lambda r: r["vlm_model_config"].update(model_type="chat")],
                "vlm_model_mode": [lambda r: r["vlm_model_config"].update(mode="live")],
                "vlm_model_credential": [lambda r: r["vlm_model_config"].update(api_key="k")],
                "vlm_model_payload": [lambda r: r["vlm_model_config"].update(api_key_payload="k")],
                "vlm_model_id": [lambda r: r["vlm_model_config"].update(id=7)],
                "vlm_model_config": [lambda r: r["vlm_model_config"].pop("mode"), lambda r: r["vlm_model_config"].update(extra=1),
                                     lambda r: r["vlm_model_config"].update(max_tokens=-1), lambda r: r.update(vlm_model_config=[])],
                "model_endpoint": [lambda r: r["vlm_model_config"].update(api_base="file:///etc/passwd")],
                "vlm_dry_run": [lambda r: r.update(vlm_dry_run=1), lambda r: r.update(vlm_dry_run="false")],
                # Review r1 F1: the marker is a bool, and only without a slot and a cap.
                "vlm_unresolvable": [lambda r: r.update(vlm_unresolvable=1), lambda r: r.update(vlm_unresolvable=None),
                                     lambda r: r.update(vlm_unresolvable=True),
                                     lambda r: r.update(vlm_unresolvable=True, vlm_model_config=None),
                                     lambda r: r.update(vlm_unresolvable=True, vlm_model_config=None, vlm_call_cap=1)],
                "input_limit": [None],
            }
        for code, cases in mutations().items():
            for number, mutate in enumerate(cases):
                req = enrich_request()
                if mutate is None:
                    body = encode(req) + b" " * (c.MAX_INPUT + 1 - len(encode(req)))
                else:
                    mutate(req)
                    body = encode(req)
                with self.subTest(code=code, case=number), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                    ce.read_enrich_request(body)

    def test_parse_generation_is_an_identifier(self):
        for value in ("", "a/b", 7, None):
            req = enrich_request()
            req["parse_generation"] = value
            with self.subTest(value=value), self.assertRaisesRegex(c.BoundaryError, "^identifier$"):
                ce.read_enrich_request(encode(req))

    def test_cloud_vlm_requires_its_key_before_any_work(self):
        req = enrich_request()
        req["vlm_model_config"].update(mode="cloud", api_base="https://api.example.com/v1")
        with patch.object(ci, "_secret", return_value=None), self.assertRaisesRegex(c.BoundaryError, "^chat_model_key$"):
            ce.read_enrich_request(encode(req))
        with patch.object(ci, "_secret", return_value="k"):
            ce.read_enrich_request(encode(req))

    def test_request_fields_are_index_minus_chunks_and_source_plus_the_lane(self):
        self.assertEqual(set(ce.REQUEST_FIELDS),
                         set(ci.REQUEST_FIELDS) - {"chunks", "source", "chat_model_config"}
                         | {"vlm_model_config", "vlm_call_cap", "vlm_unresolvable", "vlm_dry_run", "parse_generation"})

    def test_lane_unresolvable_golden(self):
        """Review r1 F1: the shared golden of Go's request with the lane's model refused (also read by
        internal/visioncanonical/enrich_test.go) is this builder's request and is admitted."""
        golden = json.loads((Path(HERE) / "testdata" / "go_enrich_request_lane_unresolvable.json").read_text(encoding="utf-8"))
        self.assertEqual(golden, enrich_request(unresolvable=True))
        parsed = ce.read_enrich_request(encode(golden))
        self.assertEqual((parsed["vlm_unresolvable"], parsed["vlm_model_config"], parsed["vlm_call_cap"]), (True, None, 0))
        ce.check_inputs(parsed, *stub_fork(picker=VLM_REF))


def stub_fork(*, vision_on=False, picker="", enabled=True, effective=None, sparse="off", sparse_model=None):
    """The fork predicates check_inputs calls, as stand-ins (the lab tier runs the real ones)."""
    vision_rag = SimpleNamespace(
        is_vision_enabled_for_doc=lambda pc, kb: vision_on,
        artifact_enrichment_vlm_model_for_doc=lambda pc, kb: picker,
        is_artifact_enrichment_enabled_for_doc=lambda pc, kb: enabled,
        vision_sparse_mode=lambda config: sparse,
        vision_sparse_model_id=lambda config: sparse_model)
    config = {"vision_retrieval_id": REF} if effective is None else effective
    executor = SimpleNamespace(_effective_vision_parser_config=lambda task: dict(config))
    return executor, vision_rag


class CheckInputsTests(unittest.TestCase):
    def test_vision_slot_must_match_the_handlers_branch(self):
        # P38: a vision config while the document's vision is off; no config while it is on.
        with self.assertRaisesRegex(c.BoundaryError, "^vision_inputs$"):
            ce.check_inputs(enrich_request(vision=True), *stub_fork(vision_on=False, picker=VLM_REF))
        with self.assertRaisesRegex(c.BoundaryError, "^vision_inputs$"):
            ce.check_inputs(enrich_request(vision=False), *stub_fork(vision_on=True, picker=VLM_REF))
        ce.check_inputs(enrich_request(vision=True), *stub_fork(vision_on=True, picker=VLM_REF))

    def test_vision_ref_and_sparse_mode(self):
        req = enrich_request(vision=True)
        with self.assertRaisesRegex(c.BoundaryError, "^vision_model_ref$"):
            ce.check_inputs(req, *stub_fork(vision_on=True, picker=VLM_REF, effective={"vision_retrieval_id": "other@a@b"}))
        with self.assertRaisesRegex(c.BoundaryError, "^vision_model_ref$"):
            ce.check_inputs(req, *stub_fork(vision_on=True, picker=VLM_REF, effective={}))
        with self.assertRaisesRegex(c.BoundaryError, "^vision_legacy_model$"):
            ce.check_inputs(req, *stub_fork(vision_on=True, picker=VLM_REF, effective={"tenant_vision_retrieval_id": 7}))
        with self.assertRaisesRegex(c.BoundaryError, "^vision_sparse_refused$"):
            ce.check_inputs(req, *stub_fork(vision_on=True, picker=VLM_REF, sparse="bm25"))
        ce.check_inputs(req, *stub_fork(vision_on=True, picker=VLM_REF, sparse="sentence_transformers", sparse_model=ci.SPLADE_MODEL))

    def test_vlm_slot_must_match_the_lane_gate(self):
        with self.assertRaisesRegex(c.BoundaryError, "^vlm_inputs$"):
            ce.check_inputs(enrich_request(vlm=True), *stub_fork(picker=""))
        with self.assertRaisesRegex(c.BoundaryError, "^vlm_inputs$"):
            ce.check_inputs(enrich_request(vlm=True), *stub_fork(picker=VLM_REF, enabled=False))
        req = enrich_request(vlm=False)
        req["task"]["kb_parser_config"]["artifact_enrichment_vlm_model"] = VLM_REF
        with self.assertRaisesRegex(c.BoundaryError, "^vlm_inputs$"):
            ce.check_inputs(req, *stub_fork(picker=VLM_REF))
        ce.check_inputs(enrich_request(vlm=False), *stub_fork(picker=""))
        ce.check_inputs(enrich_request(vlm=True), *stub_fork(picker=VLM_REF))
        # Review r1 F1: an unresolvable lane stands in for the slot, only while the gate is open.
        ce.check_inputs(enrich_request(unresolvable=True), *stub_fork(picker=VLM_REF))
        with self.assertRaisesRegex(c.BoundaryError, "^vlm_inputs$"):
            ce.check_inputs(enrich_request(unresolvable=True), *stub_fork(picker=VLM_REF, enabled=False))


class EndpointTests(unittest.TestCase):
    def test_vlm_pair_only_with_the_slot(self):
        # P48
        with_vlm = enrich_request()
        with_vlm["vlm_model_config"]["api_base"] = "https://vlm.example.com/v1"
        self.assertEqual(ce.endpoints(with_vlm), [("forkindex", 18090), ("127.0.0.1", 1), ("vlm.example.com", 443)])
        self.assertEqual(ce.endpoints(enrich_request(vlm=False)), [("forkindex", 18090), ("127.0.0.1", 1)])

    def test_vision_pair_and_dedup(self):
        req = enrich_request(vision=True, vlm=False)
        self.assertEqual(ce.endpoints(req), [("forkindex", 18090), ("127.0.0.1", 1), ("model-egress", 18080)])
        req["vision_model_config"]["api_base"] = "http://127.0.0.1:1"
        self.assertEqual(ce.endpoints(req), [("forkindex", 18090), ("127.0.0.1", 1)])

    def test_dry_run_reaches_the_gateway_only(self):
        self.assertEqual(ce.endpoints(enrich_request(dry_run=True, vision=True)), [("forkindex", 18090)])


class FakeGateway:
    """An enrichment gateway client stand-in recording every call."""

    def __init__(self, alive=(True,), document=None, updated=1, decisions=None, exists=True, fail=None):
        self.calls = []
        self.alive = list(alive)
        self.document = document or {"run": "3", "process_begin_at": GENERATION, "artifact_enrichment_version": None}
        self.updated = updated
        self.decisions = decisions if decisions is not None else {}
        self.exists = exists
        self.fail = fail

    def _maybe_fail(self, name):
        if self.fail and self.fail[0] == name:
            raise self.fail[1]

    def lease_alive(self):
        self.calls.append(("lease",))
        return self.alive.pop(0) if len(self.alive) > 1 else self.alive[0]

    def enrich_document(self):
        self.calls.append(("document",))
        return dict(self.document)

    def write_version(self, version):
        self.calls.append(("version", version))
        self._maybe_fail("version")
        return self.updated

    def decision_get(self, field):
        self.calls.append(("decision_get", field))
        self._maybe_fail("decision_get")
        stored = self.decisions.get(field)
        return {"found": False} if stored is None else {"found": True, "decision": stored[0], "ids": stored[1]}

    def decision_put(self, field, decision, ids):
        self.calls.append(("decision_put", field, decision, ids))
        self._maybe_fail("decision_put")
        self.decisions[field] = (decision, ids)

    def object_exists(self, bucket, key):
        self.calls.append(("exists", bucket, key))
        return self.exists

    def get_object(self, bucket, key):
        self.calls.append(("get", bucket, key))
        return b"crop-bytes"

    def put_object(self, bucket, key, data):
        self.calls.append(("put", bucket, key, data))


class LeaseTests(unittest.TestCase):
    def test_factory_has_the_forks_signature_and_records_on_the_holder(self):
        gateway = FakeGateway(alive=(True, True, False, False))
        holder = ce.LeaseHolder()
        construct = ce.make_gateway_lease(gateway, enrich_request(), holder, lambda kb, doc: f"artifact_enrichment::{kb}::{doc}")
        lock = construct("artifact_enrichment::kb::doc", timeout=1800, blocking_timeout=0)
        self.assertTrue(lock.acquire())
        self.assertTrue(lock.renew())
        self.assertTrue(lock.renew())
        self.assertFalse(holder.lost)
        self.assertFalse(lock.renew())
        self.assertTrue(lock.lost)
        self.assertTrue(holder.lost)
        self.assertIsNone(lock.release())
        self.assertEqual(holder.instances, [lock])
        self.assertEqual(lock.renewals, 3)

    def test_foreign_lock_key_is_denied(self):
        construct = ce.make_gateway_lease(FakeGateway(), enrich_request(), ce.LeaseHolder(), lambda kb, doc: "k")
        with self.assertRaisesRegex(BaseException, "^lock_scope$"):
            construct("other")

    def test_empty_holder_is_not_lost(self):
        self.assertFalse(ce.LeaseHolder().lost)


class Loopback(BaseHTTPRequestHandler):
    """A gateway on loopback whose answers are scripted per (method, path): (status, payload) sends the payload as
    JSON (bytes as they are); (status, bytes, content type) sends a raw body, e.g. Go's text/plain http.Error."""
    answers: dict = {}
    seen: list = []

    def log_message(self, *args):
        pass

    def _serve(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b""
        Loopback.seen.append((self.command, self.path, body.decode() if body else None))
        status, payload, *content_type = Loopback.answers.get((self.command, self.path.split("?")[0]), (404, {"error": "none"}))
        encoded = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type[0] if content_type else "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    do_GET = do_PUT = do_POST = _serve


class GatewayRouteTests(unittest.TestCase):
    def setUp(self):
        Loopback.answers, Loopback.seen = {}, []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Loopback)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.gateway = ce.EnrichGateway("http://127.0.0.1:%d" % self.server.server_port)

    def test_lease_200_true_409_false_else_refused(self):
        Loopback.answers[("GET", "/enrichment/lease")] = (200, {"held": True})
        self.assertTrue(self.gateway.lease_alive())
        Loopback.answers[("GET", "/enrichment/lease")] = (409, {"held": False})
        self.assertFalse(self.gateway.lease_alive())
        Loopback.answers[("GET", "/enrichment/lease")] = (403, {"error": "x"})
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.lease_alive()
        self.assertEqual([s[:2] for s in Loopback.seen], [("GET", "/enrichment/lease")] * 3)

    def test_document_body_shape(self):
        Loopback.answers[("GET", "/enrichment/document")] = (200, {"run": "3", "process_begin_at": "g", "artifact_enrichment_version": "7"})
        self.assertEqual(self.gateway.enrich_document()["artifact_enrichment_version"], "7")
        Loopback.answers[("GET", "/enrichment/document")] = (200, {"run": "1", "process_begin_at": "g", "artifact_enrichment_version": None})
        self.assertEqual(self.gateway.enrich_document()["run"], "1")
        for bad in ({"run": "2", "process_begin_at": "g", "artifact_enrichment_version": None}, {"run": "3"}, [], {"run": "3", "process_begin_at": 1, "artifact_enrichment_version": None}):
            Loopback.answers[("GET", "/enrichment/document")] = (200, bad)
            with self.subTest(bad=bad), self.assertRaisesRegex(BaseException, "^gateway_refused$"):
                self.gateway.enrich_document()
        Loopback.answers[("GET", "/enrichment/document")] = (502, {"error": "read failed"})
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.enrich_document()

    def test_version_rows_changed_stale_and_refused(self):
        Loopback.answers[("PUT", "/enrichment/version")] = (200, {"updated": 0})
        self.assertEqual(self.gateway.write_version("7"), 0)
        self.assertEqual((Loopback.seen[-1][:2], json.loads(Loopback.seen[-1][2])), (("PUT", "/enrichment/version"), {"version": "7"}))
        # Go's two 409 answers, byte for byte (enrichment.go serveEnrichmentVersion): the stale JSON signal and
        # the http.Error text of a cancelled attempt, which must stay a (retryable) refusal.
        Loopback.answers[("PUT", "/enrichment/version")] = (409, b'{"stale":true}\n', "application/json")
        with self.assertRaisesRegex(BaseException, "^document_stale$"):
            self.gateway.write_version("7")
        Loopback.answers[("PUT", "/enrichment/version")] = (
            409, b"forkindex: attempt cancelled or stopping\n", "text/plain; charset=utf-8")
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.write_version("7")
        for other in ({"stale": False}, {"stale": "true"}, {"held": False}, [True]):
            Loopback.answers[("PUT", "/enrichment/version")] = (409, other)
            with self.subTest(other=other), self.assertRaisesRegex(BaseException, "^gateway_refused$"):
                self.gateway.write_version("7")
        Loopback.answers[("PUT", "/enrichment/version")] = (403, {"updated": 0})
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.write_version("7")
        Loopback.answers[("PUT", "/enrichment/version")] = (403, {"error": "version differs"})
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.write_version("7")
        Loopback.answers[("PUT", "/enrichment/version")] = (200, {"updated": "1"})
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.write_version("7")

    def test_decisions_found_miss_backend_failure_refusal(self):
        path = "/enrichment/decisions/0123456789abcdef"
        Loopback.answers[("GET", path)] = (200, {"found": True, "decision": "merge", "ids": ["a", "b"]})
        self.assertEqual(self.gateway.decision_get("0123456789abcdef"), {"found": True, "decision": "merge", "ids": ["a", "b"]})
        Loopback.answers[("GET", path)] = (200, {"found": False})
        self.assertEqual(self.gateway.decision_get("0123456789abcdef"), {"found": False})
        Loopback.answers[("GET", path)] = (502, {"error": "read failed"})
        with self.assertRaises(ci.GatewayError):
            self.gateway.decision_get("0123456789abcdef")
        Loopback.answers[("GET", path)] = (403, {"error": "no VLM lane"})
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.decision_get("0123456789abcdef")
        Loopback.answers[("PUT", path)] = (200, {"stored": True})
        self.gateway.decision_put("0123456789abcdef", "abstain", None)
        self.assertEqual((Loopback.seen[-1][:2], json.loads(Loopback.seen[-1][2])), (("PUT", path), {"decision": "abstain", "ids": None}))
        Loopback.answers[("PUT", path)] = (502, {"error": "write failed"})
        with self.assertRaises(ci.GatewayError):
            self.gateway.decision_put("0123456789abcdef", "merge", ["a"])
        Loopback.answers[("PUT", path)] = (403, {"error": "refused"})
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.decision_put("0123456789abcdef", "merge", ["a"])
        # A GatewayError is an Exception (the store swallows it); a refusal is not.
        self.assertTrue(issubclass(ci.GatewayError, Exception))
        self.assertFalse(issubclass(c.SideEffectDenied, Exception))

    def test_object_exists(self):
        Loopback.answers[("GET", "/objects/exists")] = (200, {"exists": False})
        self.assertFalse(self.gateway.object_exists("kb", "crop-2"))
        self.assertEqual(Loopback.seen[-1][1], "/objects/exists?bucket=kb&key=crop-2")
        Loopback.answers[("GET", "/objects/exists")] = (403, {"error": "outside"})
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            self.gateway.object_exists("kb", "foo")


class DocumentAdapterTests(unittest.TestCase):
    def test_served_runs_decide_abandoned(self):
        adapter = ce.DocumentAdapter(FakeGateway(), enrich_request())
        ok, doc = adapter.get_by_id("doc")
        self.assertTrue(ok)
        self.assertEqual((doc.id, doc.kb_id, doc.run, doc.process_begin_at, doc.artifact_enrichment_version), ("doc", "kb", "3", GENERATION, None))
        self.assertFalse(adapter.abandoned)
        adapter.gateway.document["run"] = "1"
        adapter.get_by_id("doc")
        self.assertTrue(adapter.abandoned)

    def test_scope_and_generation(self):
        adapter = ce.DocumentAdapter(FakeGateway(), enrich_request())
        with self.assertRaisesRegex(BaseException, "^document_scope$"):
            adapter.get_by_id("other")
        adapter.gateway.document["process_begin_at"] = "log-2"
        with self.assertRaisesRegex(BaseException, "^generation_scope$"):
            adapter.get_by_id("doc")
        self.assertEqual(adapter.served, [])

    def test_update_writes_the_version_only(self):
        adapter = ce.DocumentAdapter(FakeGateway(updated=0), enrich_request())
        self.assertEqual(adapter.update_by_id("doc", {"artifact_enrichment_version": "3"}), 0)
        self.assertEqual((adapter.stamp_version, adapter.updated), ("3", 0))
        self.assertEqual(adapter.gateway.calls, [("version", "3")])
        for bad in ({"run": "3"}, {"artifact_enrichment_version": "3", "progress": 1}, {"artifact_enrichment_version": 3}, "x"):
            with self.subTest(bad=bad), self.assertRaisesRegex(BaseException, "^document_write$"):
                adapter.update_by_id("doc", bad)
        with self.assertRaisesRegex(BaseException, "^document_scope$"):
            adapter.update_by_id("other", {"artifact_enrichment_version": "3"})
        stale = ce.DocumentAdapter(FakeGateway(fail=("version", c.SideEffectDenied("document_stale"))), enrich_request())
        with self.assertRaisesRegex(BaseException, "^document_stale$"):
            stale.update_by_id("doc", {"artifact_enrichment_version": "3"})
        self.assertIsNone(stale.stamp_version)


class LookupTests(unittest.TestCase):
    def test_embedding_resolvers_answer_the_datasets_model(self):
        req = enrich_request()
        req["task"]["tenant_embd_id"] = "abc123"
        by_id, resolve, default = ce.embedding_lookup(req)
        with patch.object(ci, "model_key", return_value="key"):
            config = by_id("tenant", SimpleNamespace(value="embedding"), "abc123")
            self.assertEqual(config, dict(req["model_config"], api_key="key", model_type="embedding"))
            self.assertEqual(resolve("tenant", "embedding", "m@lab@HuggingFace")["llm_name"], "m")
        for call, code in ((lambda: by_id("other", "embedding", "abc123"), "tenant_scope"),
                           (lambda: by_id("tenant", "chat", "abc123"), "embedding_model_type"),
                           (lambda: by_id("tenant", "embedding", "zzz"), "embedding_model_ref"),
                           (lambda: resolve("tenant", "embedding", "other"), "embedding_model_ref"),
                           (lambda: default("tenant", "embedding"), "tenant_default_model")):
            with self.subTest(code=code), self.assertRaisesRegex(BaseException, f"^{code}$"):
                call()
        # Without a tenant_embd_id the by-id resolver answers nothing (the fork never calls it then).
        _by_id, _resolve, _default = ce.embedding_lookup(enrich_request())
        with self.assertRaisesRegex(BaseException, "^embedding_model_ref$"):
            _by_id("tenant", "embedding", "")

    def test_generation_lookup_answers_the_tasks_generation_for_its_dataset_only(self):
        # P-RC267 U4 (Q4): vision_generation_check's strict read answers the task's N (the verdict's), for the scope's
        # dataset only.
        get = ce.generation_lookup(enrich_request())
        self.assertEqual(get("kb"), VISION_GENERATION)
        with self.assertRaisesRegex(c.SideEffectDenied, "^kb_scope$"):
            get("other")

    def test_vlm_lookup(self):
        by_id = ce.vlm_lookup(enrich_request())
        config = by_id("tenant", SimpleNamespace(value="image2text"), VLM_REF)
        self.assertEqual(config, dict(llm_factory="OpenAI-API-Compatible", llm_name="vlm-model", model_type="image2text",
                                      api_base="http://127.0.0.1:1/run/v1", max_tokens=4096, runtime_model_name="vlm-model",
                                      api_key=ci.CHAT_KEY_PLACEHOLDER))
        for call, code in ((lambda: by_id("other", "image2text", VLM_REF), "tenant_scope"),
                           (lambda: by_id("tenant", "chat", VLM_REF), "vlm_model_type"),
                           (lambda: by_id("tenant", "image2text", "other"), "vlm_model_ref")):
            with self.subTest(code=code), self.assertRaisesRegex(BaseException, f"^{code}$"):
                call()
        with self.assertRaisesRegex(BaseException, "^vlm_model_ref$"):
            ce.vlm_lookup(enrich_request(vlm=False))("tenant", "image2text", VLM_REF)
        # Review r1 F1: the lane's model unresolvable in Go: the exact lookup raises an ordinary exception (the
        # fork's `except Exception` in _resolve_adjudication_bundle catches it); any other lookup is still denied.
        unresolvable = ce.vlm_lookup(enrich_request(unresolvable=True))
        with self.assertRaises(Exception) as raised:
            unresolvable("tenant", SimpleNamespace(value="image2text"), VLM_REF)
        self.assertIs(type(raised.exception), LookupError)
        for call, code in ((lambda: unresolvable("other", "image2text", VLM_REF), "tenant_scope"),
                           (lambda: unresolvable("tenant", "chat", VLM_REF), "vlm_model_type"),
                           (lambda: unresolvable("tenant", "image2text", "other"), "vlm_model_ref")):
            with self.subTest(code=code), self.assertRaisesRegex(c.SideEffectDenied, f"^{code}$"):
                call()


class DecisionStoreTests(unittest.TestCase):
    def test_hits_count_as_reused_and_misses_as_none(self):
        stats = ce.VLMStats(cap=3)
        gateway = FakeGateway(decisions={"f1": ("abstain", None)})
        store = ce.decision_store_class(gateway, enrich_request(), stats)("kb", "doc")
        self.assertEqual(store.get("f1"), ("abstain", None))
        self.assertIsNone(store.get("f2"))
        self.assertEqual(stats.reused, 1)
        store.put("f2", "merge", ["a", "b"])
        self.assertEqual(gateway.decisions["f2"], ("merge", ["a", "b"]))

    def test_backend_failures_cost_a_re_ask_refusals_end_the_process(self):
        stats = ce.VLMStats(cap=3)
        gateway = FakeGateway(fail=("decision_get", ci.GatewayError(502)))
        store = ce.decision_store_class(gateway, enrich_request(), stats)("kb", "doc")
        with self.assertLogs("ragflow.canonical_enrich", level="WARNING"):
            self.assertIsNone(store.get("f1"))
        self.assertEqual(stats.reused, 0)
        gateway.fail = ("decision_put", ci.GatewayError(502))
        with self.assertLogs("ragflow.canonical_enrich", level="WARNING"):
            store.put("f1", "split", None)
        gateway.fail = ("decision_get", c.SideEffectDenied("gateway_refused"))
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            store.get("f1")
        gateway.fail = ("decision_put", c.SideEffectDenied("gateway_refused"))
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            store.put("f1", "split", None)

    def test_scope(self):
        cls = ce.decision_store_class(FakeGateway(), enrich_request(), ce.VLMStats(cap=1))
        with self.assertRaisesRegex(BaseException, "^decision_scope$"):
            cls("kb", "other")


PRE_CALL = ("abstain", "no_crop")


class FakeBundle:
    """The lane's model: every call is recorded and answered `**ERROR**` when `fail` says so."""

    def __init__(self, fail=()):
        self.calls = 0
        self.fail = set(fail)

    async def async_chat(self, system_prompt, history, gen_conf, images=None):
        self.calls += 1
        return "**ERROR**: down" if self.calls in self.fail else "{}"


def fake_original(answers):
    """A `_adjudicate_candidate` stand-in in the fork's shape (inv-212, six arguments): a scripted
    `abstain`/`no_crop` is decided before the chat call, a scripted `unreadable` is the pre-call `error`; any other
    candidate asks `take_call` (False: `error` without a call), then calls `bundle.async_chat`, an `**ERROR**` reply
    is `error`, else the scripted decision. `calls` records the candidates the stand-in saw."""
    calls = []

    async def original(cand, bundle, system_prompt, storage_get, crop_exists=None, take_call=None):
        calls.append(cand["member_ids"])
        decision = answers[len(calls) - 1]
        if decision[0] == "unreadable":
            return "error", None  # an existing crop that cannot be read: an error before the call
        if decision[0] in PRE_CALL:
            return decision
        if take_call is not None and not take_call():
            return "error", None
        raw = await bundle.async_chat(system_prompt, [], {}, images=[])
        if raw.startswith("**ERROR**"):
            return "error", None
        return decision

    return original, calls


class RecordedCalls:
    """ce.ResourceCalls' surface, recording the events instead of posting them."""

    def __init__(self):
        self.events = []

    def event(self, resource, event):
        self.events.append((resource, event))


TEST_NOTES = contextvars.ContextVar("test_chat_error_notes", default=None)
# The error-fact counters of a lane whose errors (if any) carry no fact: a scripted "**ERROR**" text answer is a
# returned call whose reply the fork reads as a failed call, neither a noted exception nor an unparsable reply.
NO_FACTS = {"errors_unavailable": 0, "errors_rejected": 0, "errors_unusable": 0}


def adjudicator(original, stats, calls=None):
    return ce.bounded_adjudicator(original, stats, calls or RecordedCalls(), TEST_NOTES)


def candidates(n):
    return [{"member_ids": [f"m{i}a", f"m{i}b"], "crop_img_ids": [f"kb-{i}a", f"kb-{i}b"], "reason": "formula_split"} for i in range(n)]


def run_wrapper(cap, answers, count, fail=()):
    """The wrapper driven as the fork's `adjudicate_abstain_candidates` loop drives `_adjudicate_candidate`: its
    `_take_call` (cap unset: unbounded, counts) as the sixth argument, no further call after the first `error`."""
    stats = ce.VLMStats(cap=cap)
    original, _ = fake_original(answers)
    wrapped = adjudicator(original, stats)
    bundle = FakeBundle(fail)
    fork_calls = []

    def fork_take_call():
        fork_calls.append(1)
        return True

    async def drive():
        out, stopped = [], False
        for cand in candidates(count):
            if stopped:
                out.append(("error", None))
                continue
            decision = await wrapped(cand, bundle, "prompt", None, None, fork_take_call)
            stopped = decision[0] == "error"
            out.append(decision)
        return out

    decisions = asyncio.run(drive())
    if len(fork_calls) != bundle.calls:
        raise AssertionError("the fork's take_call was asked %d times for %d calls" % (len(fork_calls), bundle.calls))
    return decisions, bundle, stats


class BoundedAdjudicatorTests(unittest.TestCase):
    def test_cap_stops_real_calls_and_returns_error_without_a_call(self):
        # P41 (wrapper half); C2's wrapper half: the blocked candidate is no error.
        decisions, bundle, stats = run_wrapper(3, [("merge", ["a", "b"])] * 5, 5)
        self.assertEqual(bundle.calls, 3)
        self.assertEqual([d[0] for d in decisions], ["merge", "merge", "merge", "error", "error"])
        self.assertEqual((stats.calls, stats.errors, stats.stopped_at_cap), (3, 0, True))

    def test_first_error_stops_the_lane(self):
        # P42 (wrapper half), C3's wrapper half.
        decisions, bundle, stats = run_wrapper(10, [("merge", ["a", "b"])] * 3, 3, fail=(2,))
        self.assertEqual(bundle.calls, 2)
        self.assertEqual([d[0] for d in decisions], ["merge", "error", "error"])
        self.assertEqual((stats.calls, stats.errors, stats.stopped_at_cap), (2, 1, False))

    def test_cap_zero_makes_no_call_and_no_crop_is_not_an_error(self):
        decisions, bundle, stats = run_wrapper(0, [("split", None)] * 2, 2)
        self.assertEqual((bundle.calls, [d[0] for d in decisions], stats.stopped_at_cap, stats.errors), (0, ["error", "error"], True, 0))
        decisions, bundle, stats = run_wrapper(5, [("no_crop", None), ("split", None), ("abstain", None)], 3)
        self.assertEqual((bundle.calls, stats.calls, [d[0] for d in decisions], stats.errors), (1, 1, ["no_crop", "split", "abstain"], 0))

    def test_decisions_before_the_call_spend_no_cap(self):
        # C1 (wrapper half): cap 1, two pre-call decisions, then the one answered candidate.
        decisions, bundle, stats = run_wrapper(1, [("abstain", None), ("no_crop", None), ("merge", ["a", "b"])], 3)
        self.assertEqual([d[0] for d in decisions], ["abstain", "no_crop", "merge"])
        self.assertEqual((bundle.calls, stats.calls, stats.errors, stats.stopped_at_cap), (1, 1, 0, False))

    def test_an_error_before_the_call_stops_without_spending_the_cap(self):
        # C1d (wrapper half): an unreadable crop is an error before the call.
        decisions, bundle, stats = run_wrapper(1, [("unreadable", None), ("merge", ["a", "b"])], 2)
        self.assertEqual([d[0] for d in decisions], ["error", "error"])
        self.assertEqual((bundle.calls, stats.calls, stats.errors, stats.stopped_at_cap), (0, 0, 1, False))

    def test_wrapper_keeps_the_forks_signature(self):
        # RC-46/47 (r36): the fork calls `_adjudicate_candidate` with six positional arguments (take_call last).
        import inspect
        wrapped = adjudicator(fake_original([])[0], ce.VLMStats(cap=1))
        self.assertEqual(list(inspect.signature(wrapped).parameters),
                         ["cand", "bundle", "system_prompt", "storage_get", "crop_exists", "take_call"])
        self.assertTrue(inspect.iscoroutinefunction(wrapped))

    def test_the_forks_own_bound_refuses_without_a_lab_error(self):
        # A fork bound that refuses (ARTIFACT_ENRICHMENT_VLM_CALL_CAP set) is no error and no lab call.
        stats = ce.VLMStats(cap=5)
        original, _ = fake_original([("merge", ["a", "b"])])
        bundle = FakeBundle()
        decision = asyncio.run(adjudicator(original, stats)(candidates(1)[0], bundle, "p", None, None, lambda: False))
        self.assertEqual((decision[0], bundle.calls, stats.calls, stats.errors, stats.stopped_at_cap),
                         ("error", 0, 0, 0, False))


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.gateway = FakeGateway(exists=True)
        self.store = ce.EnrichStorage(self.gateway, enrich_request())

    def test_obj_exist_answers_the_inventory_and_false_outside_it(self):
        # P47: img_id_exists calls obj_exist(bucket=, filename=).
        self.assertTrue(self.store.obj_exist(bucket="kb", filename="crop-2"))
        self.assertFalse(self.store.obj_exist(bucket="kb", filename="not-stored"))
        self.assertFalse(self.store.obj_exist(bucket="other", filename="crop-2"))
        self.assertEqual(self.gateway.calls, [("exists", "kb", "crop-2")])
        from functools import partial
        probe = partial(self.store.obj_exist)
        self.assertTrue(probe(bucket="kb", filename="crop-3"))
        self.assertFalse(probe(bucket="kb", filename="foo"))

    def test_get_serves_the_inventory_only(self):
        self.assertEqual(self.store.get("kb", "crop-2"), b"crop-bytes")
        self.assertEqual(self.store.get(bucket="kb", fnm="crop-3"), b"crop-bytes")
        with self.assertRaisesRegex(BaseException, "^object_read$"):
            self.store.get(bucket="kb", fnm="outside")

    def test_put_admits_the_groups_display_panel_only(self):
        self.assertTrue(self.store.put(bucket="kb", fnm="0123456789abcdef.display.v3", binary=b"\xff\xd8", tenant_id="tenant"))
        self.assertEqual(self.gateway.calls[-1], ("put", "kb", "0123456789abcdef.display.v3", b"\xff\xd8"))
        self.assertEqual(self.store.puts, [("kb", "0123456789abcdef.display.v3")])
        for kwargs, code in ((dict(bucket="kb", fnm="0123456789abcdef.display.v3", binary=b"x", tenant_id="other"), "object_scope"),
                             (dict(bucket="other", fnm="0123456789abcdef.display.v3", binary=b"x", tenant_id="tenant"), "object_scope"),
                             (dict(bucket="kb", fnm="foo.jpg", binary=b"x", tenant_id="tenant"), "object_key"),
                             (dict(bucket="kb", fnm="0123456789abcdef.display.v2", binary=b"x", tenant_id="tenant"), "object_key"),
                             (dict(bucket="kb", fnm="0123456789abcdef.display.v3", binary="x", tenant_id="tenant"), "object_bytes")):
            with self.subTest(code=code), self.assertRaisesRegex(BaseException, f"^{code}$"):
                self.store.put(**kwargs)
        with patch.object(ce, "MAX_OBJECT_BYTES", 1), self.assertRaisesRegex(BaseException, "^object_limit$"):
            self.store.put(bucket="kb", fnm="0123456789abcdef.display.v3", binary=b"xx", tenant_id="tenant")

    def test_delete_is_denied(self):
        with self.assertRaisesRegex(BaseException, "^object_write$"):
            self.store.delete("kb", "k")


class RecorderTests(unittest.TestCase):
    def test_records_every_call_and_never_raises(self):
        recorder = ce.EnrichRecorder()
        recorder.progress("task", 0, 10, prog=-1, msg="Artifact enrichment: lost the document lock")
        recorder.progress("task", 0, 10, 1.0, "done")
        self.assertEqual(recorder.events, [(-1, "Artifact enrichment: lost the document lock"), (1.0, "done")])
        self.assertEqual(recorder.last, (1.0, "done"))
        self.assertEqual(ce.EnrichRecorder().last, (None, ""))


def run_with(*, lost=False, served=("3",), stamp=None, prog=None, vlm=True):
    run = ce.EnrichRun(enrich_request(vlm=vlm), FakeGateway())
    if lost:
        lease = ce.GatewayLease(run.gateway)
        lease.lost = True
        run.holder.instances.append(lease)
    run.document.served = list(served)
    run.document.stamp_version = stamp
    if prog is not None:
        run.recorder.progress("t", prog=prog, msg="final")
    return run


class OutcomeTests(unittest.TestCase):
    def test_precedence(self):
        self.assertEqual(run_with(lost=True, served=("1",), stamp="3", prog=1.0).outcome()["outcome"], "lease_lost")
        self.assertEqual(run_with(served=("3", "1"), prog=-1).outcome()["outcome"], "abandoned")
        done = run_with(stamp="3.vlm1.abc", prog=1.0).outcome()
        self.assertEqual((done["outcome"], done["stamp_version"], done["progress_msg"]), ("done", "3.vlm1.abc", "final"))
        self.assertEqual(run_with(prog=-1).outcome()["outcome"], "lane_failed")
        self.assertIsNone(run_with(prog=-1).outcome()["stamp_version"])

    def test_unclassifiable_end_is_loud(self):
        # Lane off, no stamp, nothing abandoned or lost: no fork path ends here.
        with self.assertRaisesRegex(c.BoundaryError, "^outcome$"):
            run_with(vlm=False, prog=-1).outcome()
        # A stamp without the fork's 1.0 (the fork raised after the write): not done.
        with self.assertRaisesRegex(c.BoundaryError, "^outcome$"):
            run_with(vlm=False, stamp="3", prog=-1).outcome()

    def test_stats_shape(self):
        stats = run_with(stamp="3", prog=1.0).outcome()["stats"]
        self.assertEqual(set(stats), set(ce.STAT_KEYS) | {"vlm"})
        self.assertEqual(stats["vlm"], {"calls": 0, "reused": 0, "errors": 0, "stopped_at_cap": False, "candidates": 0,
                                        "errors_unavailable": 0, "errors_rejected": 0, "errors_unusable": 0})


def outcome(**changes) -> dict[str, Any]:
    value: dict[str, Any] = {"outcome": "done", "progress_msg": "ok", "stamp_version": "3",
             "stats": dict({k: 0 for k in ce.STAT_KEYS}, vlm={"calls": 0, "reused": 0, "errors": 0, "stopped_at_cap": False,
                                                            "candidates": 0, "errors_unavailable": 0, "errors_rejected": 0,
                                                            "errors_unusable": 0})}
    value.update(changes)
    return value


def http_error(status, text="failed"):
    import requests
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(text, response=response)


class CallFactsTests(unittest.TestCase):
    """Pins 3-5, 7: the class of a failed resource call from the chain's status facts only."""

    def test_statuses(self):
        import requests
        for status in (503, 500, 429, 408):
            with self.subTest(status=status):
                self.assertEqual(ce.call_facts(http_error(status)), ce.UNAVAILABLE)
        for status in (400, 401, 403, 404):
            with self.subTest(status=status):
                self.assertEqual(ce.call_facts(http_error(status)), ce.REJECTED)
        self.assertEqual(ce.call_facts(requests.Timeout("read timed out")), ce.UNAVAILABLE)

    def test_no_status_is_unavailable(self):
        self.assertEqual(ce.call_facts(Exception("boom")), ce.UNAVAILABLE)
        self.assertEqual(ce.call_facts(KeyError("x")), ce.UNAVAILABLE)

    def test_the_message_is_never_read(self):
        import requests
        self.assertEqual(ce.call_facts(requests.Timeout("401 Unauthorized: status 401")), ce.UNAVAILABLE)
        self.assertEqual(ce.call_facts(http_error(503, "HTTP 401 forbidden quota")), ce.UNAVAILABLE)

    def test_the_status_is_found_through_the_chain(self):
        try:
            try:
                raise http_error(401)
            except Exception as inner:
                raise RuntimeError("wrapped") from inner
        except RuntimeError as outer:
            self.assertEqual(ce.call_facts(outer), ce.REJECTED)


class FakeEvents:
    def __init__(self):
        self.events = []

    def resource_event(self, resource, event, bind):
        self.events.append((resource, event, bind))


class ResourceCallsTests(unittest.TestCase):
    def test_ok_then_end(self):
        gateway = FakeEvents()
        self.assertEqual(ce.ResourceCalls(gateway).call("embedding", lambda x: x * 2, 21), 42)
        self.assertEqual(gateway.events, [("embedding", "begin", False), ("embedding", "ok", False), ("embedding", "end", False)])

    def test_a_failure_records_its_code_and_still_ends_the_call(self):
        gateway = FakeEvents()
        calls = ce.ResourceCalls(gateway)

        def fail():
            raise http_error(503)
        with self.assertRaises(ce.ResourceCallFailed) as caught:
            calls.call("vision", fail)
        self.assertEqual(caught.exception.code, "resource_unavailable_vision")
        # Code review r1 F1: an Exception, so a fork thread wrapper catching Exception hands it back.
        self.assertNotIsInstance(caught.exception, c.SideEffectDenied)
        self.assertEqual(gateway.events, [("vision", "begin", False), ("vision", "end", False)])
        with self.assertRaises(ce.ResourceCallFailed) as rejected:
            calls.call("embedding", lambda: (_ for _ in ()).throw(http_error(401)))
        self.assertEqual(rejected.exception.code, "resource_rejected_embedding")
        self.assertEqual(c.failure_code(ce.ResourceFailure(caught.exception.code)), "resource_unavailable_vision")

    def test_the_raised_chain_names_the_failed_call(self):
        # Code review r1 F1: `enrich` reads the failure from the exception the handler raised: the call's own
        # exception, or a fork exception chained over it; a failure a retry cleared is not in a later error's chain.
        failed = ce.ResourceCallFailed("resource_unavailable_embedding")
        self.assertIs(ce.resource_call_failure(failed), failed)
        try:
            try:
                raise failed
            except ce.ResourceCallFailed as inner:
                raise RuntimeError("Fail to bind embedding model") from inner
        except RuntimeError as outer:
            self.assertIs(ce.resource_call_failure(outer), failed)
        self.assertIsNone(ce.resource_call_failure(RuntimeError("failed to stamp analysis version")))

    def test_a_boundary_denial_passes_unchanged(self):
        gateway = FakeEvents()

        def denied():
            raise c.SideEffectDenied("tenant_scope")
        with self.assertRaisesRegex(c.SideEffectDenied, "^tenant_scope$"):
            ce.ResourceCalls(gateway).call("embedding", denied)
        self.assertEqual(gateway.events[-1], ("embedding", "end", False))


class FakeLLMBundle:
    def __init__(self, tenant_id, model_config, lang="English"):
        self.model_config = model_config

    def encode(self, texts):
        if texts == ["boom"]:
            raise http_error(500)
        return [[0.1]] * len(texts), 1

    def encode_visual_pages(self, images):
        return [[0.2]], 1

    def pool_multivector(self, multivector):
        raise KeyError("pooling is local")


class ResourceBundleTests(unittest.TestCase):
    """Pin 2 (the class boundary, the vision bundle) and pin 6 (local computation is not a resource call)."""

    def setUp(self):
        self.gateway = FakeEvents()
        self.cls = ce.resource_bundle_class(FakeLLMBundle, ce.ResourceCalls(self.gateway))

    def test_embedding_and_vision_bundles_are_observed(self):
        self.cls("t", {"model_type": "embedding"}).encode(["ok"])
        self.cls("t", {"model_type": "vision_retrieval"}).encode_visual_pages([b""])
        self.assertEqual([e[:2] for e in self.gateway.events], [("embedding", "begin"), ("embedding", "ok"), ("embedding", "end"),
                                                                 ("vision", "begin"), ("vision", "ok"), ("vision", "end")])
        with self.assertRaisesRegex(ce.ResourceCallFailed, "^resource_unavailable_embedding$"):
            self.cls("t", {"model_type": "embedding"}).encode(["boom"])

    def test_local_methods_and_other_models_are_not_resource_calls(self):
        with self.assertRaises(KeyError):
            self.cls("t", {"model_type": "embedding"}).pool_multivector([])
        self.cls("t", {"model_type": "chat"}).encode(["x"])
        self.assertEqual(self.gateway.events, [])

    def test_the_bind_marks_its_calls(self):
        cls = self.cls

        class Handler:
            async def _bind_embedding_model(self):
                return cls("t", {"model_type": "embedding"}).encode(["ok"])

        ce.mark_bind(Handler)
        asyncio.run(Handler()._bind_embedding_model())
        cls("t", {"model_type": "embedding"}).encode(["later"])
        self.assertEqual([e[2] for e in self.gateway.events], [True, True, True, False, False, False])


class ResourceWireGoldenTests(unittest.TestCase):
    """Pin 14 (unit 4 G0): the resource wire as testdata/enrich_resource_wire.json fixes it, which the Go tests
    TestEnrichResourceWireGolden read too."""

    def setUp(self):
        self.golden = json.loads((Path(__file__).resolve().parent / "testdata" / "enrich_resource_wire.json").read_text())

    def test_key_sets_and_resources(self):
        self.assertEqual(list(ce.VLM_STAT_KEYS), self.golden["vlm_stat_keys"])
        self.assertEqual(list(ce.RESOURCES), self.golden["resources"])
        self.assertEqual(list(ce.ROUTE_RESOURCES), self.golden["route_resources"])
        self.assertEqual(list(ce.RESOURCE_EVENTS), self.golden["events"])
        self.assertEqual(set(ce.VLMStats(0).report()), set(self.golden["vlm_stat_keys"]))

    def test_codes(self):
        codes = [ce.resource_code(kind, r) for kind in (ce.UNAVAILABLE, ce.REJECTED) for r in ce.RESOURCES]
        self.assertEqual(codes, self.golden["codes"])
        for code in codes:
            self.assertEqual(c.failure_code(c.SideEffectDenied(code)), code)
        with self.assertRaisesRegex(c.BoundaryError, "^resource_code$"):
            ce.resource_code("lost", "embedding")

    def test_route_bodies(self):
        Loopback.answers, Loopback.seen = {("POST", "/enrichment/resource"): (200, {"recorded": True})}, []
        server = ThreadingHTTPServer(("127.0.0.1", 0), Loopback)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        gateway = ce.EnrichGateway("http://127.0.0.1:%d" % server.server_port)
        route = self.golden["route"]
        for body in self.golden["bodies"]:
            gateway.resource_event(body["resource"], body["event"], body["bind"])
            method, path, sent = Loopback.seen[-1]
            self.assertEqual((method, path, json.loads(sent)), (route["method"], route["path"], body))
            self.assertEqual(list(json.loads(sent)), route["keys"])
        for body in self.golden["refused_bodies"]:
            if set(body) != set(route["keys"]):
                continue  # a shape the child's builder cannot produce; Go refuses it (forkindex golden test)
            with self.subTest(body=body), self.assertRaisesRegex(c.BoundaryError, "^resource_event$"):
                gateway.resource_event(body["resource"], body["event"], body["bind"])
        Loopback.answers[("POST", "/enrichment/resource")] = (403, {"error": "dry run"})
        with self.assertRaisesRegex(BaseException, "^gateway_refused$"):
            gateway.resource_event("vlm", "begin", False)


class SerializeTests(unittest.TestCase):
    def test_result_carries_identity_outcome_and_stats(self):
        result = json.loads(ce.serialize_enrich_result(enrich_request(), outcome(), [{"program": "x", "count": 1}]))
        self.assertEqual((result["schema"], result["request_id"], result["outcome"], result["stamp_version"]), (ce.SCHEMA, "enrich-1", "done", "3"))
        self.assertEqual(result["scope"]["generation"], GENERATION)
        self.assertEqual(result["executed"], [{"program": "x", "count": 1}])
        for value in ("abandoned", "lane_failed", "lease_lost", "dry_run"):
            ce.serialize_enrich_result(enrich_request(), outcome(outcome=value, stamp_version=None), [])

    def test_refusals(self):
        bad_stats = outcome()["stats"]
        bad_stats.pop("groups")
        bad_vlm = outcome()["stats"]
        bad_vlm["vlm"]["stopped_at_cap"] = 0
        for changes, code in ((dict(outcome="done", stamp_version=None), "stamp_version"),
                              (dict(outcome="abandoned"), "stamp_version"),
                              (dict(stamp_version="bad version!"), "stamp_version"),
                              (dict(outcome="finished", stamp_version=None), "outcome"),
                              (dict(extra=1), "outcome"),
                              (dict(progress_msg=5), "progress_msg"),
                              (dict(progress_msg="x" * 4097), "progress_msg"),
                              (dict(stats=bad_stats), "stats"),
                              (dict(stats=bad_vlm), "stats"),
                              (dict(stats=dict(outcome()["stats"], vlm=dict(outcome()["stats"]["vlm"], errors_unusable=1))),
                               "stats"),
                              (dict(stats=dict(outcome()["stats"], chunks=-1)), "stats")):
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                ce.serialize_enrich_result(enrich_request(), outcome(**changes), [])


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

    def test_schema_selects_the_enrich_mode(self):
        marker = "canonical.run_enrich_mode = lambda blob: (_ for _ in ()).throw(canonical.BoundaryError('enrich_dispatched'))"
        self.assertEqual(self.run_main(encode({"schema": "fork-enrich.v1"}), marker), "canonical: enrich_dispatched")
        # Without the marker the mode's own reader answers: the envelope is incomplete.
        self.assertEqual(self.run_main(encode({"schema": "fork-enrich.v1"})), "canonical: envelope_fields")
        # Plan mode's reader refuses its missing vision_generation by name first (P-RC267 U4, D-U4-6).
        self.assertEqual(self.run_main(encode({"schema": "fork-plan.v1"}), marker), "canonical: vision_generation")

    def test_isolation_mode_and_budget(self):
        self.assertEqual(cb.BUDGETS["enrich"], cb.BUDGETS["index"])
        self.assertEqual(cb.BUDGETS["enrich"], 3 * 60 * 60)
        recorded = []
        with patch.object(cb, "isolate", lambda mode="canonical": recorded.append(mode)), \
                patch.object(ce, "read_enrich_request", side_effect=c.BoundaryError("stop")), \
                self.assertRaisesRegex(c.BoundaryError, "^stop$"):
            c.run_enrich_mode(b"{}")
        self.assertEqual(recorded, ["enrich"])


# ------------------------------------------------------------------------------------------------------------
# Lab tier: the real fork in one isolated process
# ------------------------------------------------------------------------------------------------------------

class FakeEmbed:
    """A TEI-shaped embedding endpoint (HuggingFaceEmbed posts {"inputs": [...]} to /embed)."""

    def __init__(self):
        self.calls = []
        self.by_rule: dict[str, int] = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                inputs = body["inputs"] if isinstance(body["inputs"], list) else [body["inputs"]]
                # A path prefix scripts a failure (unit 4 pins 1-2): /fail<S>/embed answers S to every call,
                # /after<N>_<S>/embed answers S once N calls on that prefix were served.
                rule = self.path.strip("/").split("/")[0] if self.path.count("/") > 1 else ""
                outer.by_rule[rule] = outer.by_rule.get(rule, 0) + 1
                status = 200
                if rule.startswith("fail"):
                    status = int(rule[len("fail"):])
                elif rule.startswith("after"):
                    served, failed = rule[len("after"):].split("_")
                    status = int(failed) if outer.by_rule[rule] > int(served) else 200
                if status != 200:
                    self.send_response(status)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                outer.calls.append(len(inputs))
                vectors = [[(sum(map(ord, text)) % 97) / 97.0, 0.5, 0.25, 0.125] for text in inputs]
                payload = json.dumps(vectors).encode()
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


def locator_of(call):
    """The adjudication locator JSON ({member_ids, reason}) of a VLM call: the text part of the user message."""
    user = call["user"]
    text = user if isinstance(user, str) else next(part["text"] for part in user if part.get("type") == "text")
    return json.loads(text)


def merge_all(call):
    return "ok", json.dumps({"decision": "merge", "member_ids": locator_of(call)["member_ids"]})


def error_on_second(call):
    if call["index"] == 1:
        return "ok", "**ERROR**: the model is unreachable"
    return merge_all(call)


INNER = r"""
import asyncio, copy, importlib, io, json, logging, os, sys, time
ARGS = list(sys.argv)
sys.path.insert(0, ARGS[1])
import canonical as c, canonical_bootstrap as b, canonical_index as ci, canonical_enrich as ce
print("MARKER:" + ce.__file__)
b.isolate("enrich")
CFG = json.loads(ARGS[2])
os.environ["LLM_BASE_DELAY"] = "0.01"
os.environ["LLM_MAX_RETRIES"] = "0"
modules = b.load_index_modules()
b.allow_endpoint("127.0.0.1", CFG["chat_port"])
b.allow_endpoint("127.0.0.1", CFG["embed_port"])
from api.db.services.tenant_llm_service import TenantLLMService
from api.db.services.document_service import DocumentService
from common import settings
from rag.utils import vision_rag
from PIL import Image
import xxhash
MODEL_INSTANCE = TenantLLMService.__dict__["model_instance"]
# get_by_id/update_by_id are inherited from CommonService: absent from the class dict means "restore by deleting".
DOC_METHODS = {name: DocumentService.__dict__.get(name) for name in ("get_by_id", "update_by_id")}
task_handler = modules["task_handler"]
executor = modules["executor"]
ae = importlib.import_module("rag.svr.task_executor_refactor.artifact_enrichment")
tms = importlib.import_module("api.db.joint_services.tenant_model_service")
PATCHED = {task_handler: ["RedisDistributedLock", "get_model_config_by_id", "resolve_model_config", "get_tenant_default_model_by_type",
                          "load_ordered_chunks_for_enrichment", "discover_artifact_groups", "discover_abstain_candidates",
                          "build_groups_from_merges", "merge_vlm_groups", "build_and_index_ordinary_groups",
                          "build_and_index_vision_groups", "gc_stale_group_points", "gc_stale_member_stamps"],
           ae: ["_DecisionStore", "_adjudicate_candidate", "_parse_adjudication"], tms: ["get_model_config_by_id"],
           executor: ["LLMBundle"], task_handler.TaskHandler: ["_bind_embedding_model"],
           task_handler.KnowledgebaseService: ["get_vision_generation"]}
PATCHED[task_handler].append("LLMBundle")
ORIGINALS = {(id(m), n): getattr(m, n) for m, names in PATCHED.items() for n in names}
MODULE_BY_ID = {id(m): m for m in PATCHED}
TEXT_INDEX = "ragflow_tenant"
VISION_INDEX = vision_rag.vision_index_name("tenant", "kb", generation=CFG["vision_generation"])

buffer = io.BytesIO()
image = Image.new("RGB", (64, 48), "white")
for x in range(8, 56):
    for y in range(8, 40):
        image.putpixel((x, y), (20, 20, 20))
image.save(buffer, format="PNG")
CROP = buffer.getvalue()

WARNINGS = []
class Capture(logging.Handler):
    def emit(self, record):
        WARNINGS.append(record.getMessage())
logging.getLogger().addHandler(Capture())
logging.getLogger().setLevel(logging.WARNING)

ENTERED = []
real_run = task_handler.TaskHandler._run_artifact_enrichment
async def spied_run(self):
    ENTERED.append(True)
    return await real_run(self)
task_handler.TaskHandler._run_artifact_enrichment = spied_run

INSTALL_SEEN = []
real_install = ci.install_adapters
def spied_install(request, gateway):
    credits = real_install(request, gateway)
    INSTALL_SEEN.append({"batch": settings.EMBEDDING_BATCH_SIZE, "bulk": settings.DOC_BULK_SIZE,
                         "allowed": sorted(list(pair) for pair in settings.STORAGE_IMPL.allowed),
                         "storage": type(settings.STORAGE_IMPL).__name__})
    return credits
ci.install_adapters = spied_install
REAL_QDRANT_CONNECTION = ci.qdrant_connection
ci.model_key = lambda: ""


def region_id(cid):
    return xxhash.xxh64(("vision::doc::region::" + cid).encode("utf-8", "surrogatepass")).hexdigest()


def matches(point, condition):
    for key, value in condition.items():
        if key == "must_not":
            for name in value.get("exists", []):
                if point.get(name):
                    return False
            continue
        if isinstance(value, list):
            if point.get(key) not in value:
                return False
        elif point.get(key) != value:
            return False
    return True


class Conn:
    def __init__(self, spec, log):
        self.text = {row["id"]: dict(row) for row in spec["chunks"]}
        for extra in spec.get("extra_points", []):
            self.text[extra["id"]] = dict(extra)
        self.vision = {pid: dict(p) for pid, p in spec.get("vision_points", {}).items()}
        self.vision_exists = spec.get("vision_collection", False)
        self.refuse_canonical = spec.get("refuse_canonical_insert", False)
        self.first_read_fails = spec.get("first_read_fails")
        self.canonical_ids = {row["id"] for row in spec["chunks"]}
        self.log = log

    def _store(self, index):
        return self.vision if index == VISION_INDEX else self.text

    def _read_fails(self, name):
        # A transient store failure: the first existence read of `first_read_fails`, by either probe, fails;
        # every later read answers.
        if name == self.first_read_fails:
            self.first_read_fails = None
            return True
        return False

    def index_exist(self, name, kb=None):
        # A failed read answers False, as the store's non-raising probe does.
        self.log["index_exist"].append(name)
        if self._read_fails(name):
            return False
        return True if name == TEXT_INDEX else (self.vision_exists if name == VISION_INDEX else False)

    def index_exist_strict(self, name, kb=None):
        # Invariant 318: the loader and the GC probe with the raising existence read; journaled under its own
        # name with the collection it is asked, so a cell can tell which probe ran on which name.
        self.log["index_exist_strict"].append(name)
        if self._read_fails(name):
            raise ConnectionError("probe failed")
        return True if name == TEXT_INDEX else (self.vision_exists if name == VISION_INDEX else False)

    def search(self, fields, highlight, condition, match, order_by, offset, limit, index, kbs):
        self.log["searches"].append({"index": index, "condition": condition, "offset": offset, "engine": settings.DOC_ENGINE_QDRANT,
                                     "store_set": settings.docStoreConn is self})
        rows = [p for p in self._store(index).values() if matches(p, condition)]
        return rows[offset:offset + limit]

    def get_fields(self, res, fields):
        out = {}
        for row in res:
            mapped = {}
            for name in fields:
                value = row.get(name)
                if value is None:
                    continue
                if isinstance(value, list) or (name == "available_int" and isinstance(value, (int, float))):
                    mapped[name] = value
                else:
                    mapped[name] = value if isinstance(value, str) else str(value)
            out[row["id"]] = mapped
        return out

    def insert(self, docs, index, kb, refresh="wait_for"):
        for doc in docs:
            self.log["inserts"].append({"index": index, "id": doc["id"], "keys": sorted(doc)})
            if self.refuse_canonical and doc["id"] in self.canonical_ids:
                raise c.SideEffectDenied("gateway_refused")
            self._store(index)[doc["id"]] = copy.deepcopy(doc)
        return []

    def set_payload_fields(self, index, kb, point_id, fields, expect_doc_id):
        self.log["set_payload"].append({"index": index, "id": point_id, "fields": fields})
        point = self._store(index).get(point_id)
        if point is None or point.get("kb_id") != kb or point.get("doc_id") != expect_doc_id:
            return None
        prior = {"present": {k: point[k] for k in fields if k in point}, "missing": [k for k in fields if k not in point]}
        point.update(fields)
        return prior

    def delete_payload_fields(self, index, kb, point_id, keys, expect_doc_id):
        self.log["delete_payload"].append({"index": index, "id": point_id, "keys": list(keys)})
        point = self._store(index).get(point_id)
        if point is None or point.get("doc_id") != expect_doc_id:
            return False
        for key in keys:
            point.pop(key, None)
        return True

    def delete(self, condition, index, kb):
        self.log["deletes"].append({"index": index, "condition": condition})
        store = self._store(index)
        gone = [pid for pid, p in store.items() if matches(p, condition)]
        for pid in gone:
            del store[pid]
        return len(gone)

    def retrieve_vision_vectors(self, point_ids, index):
        self.log["retrieves"].append(list(point_ids))
        return {pid: {"vision_late": self.vision[pid]["vision_late"]} for pid in point_ids if pid in self.vision and "vision_late" in self.vision[pid]}

    def get_points_payloads(self, point_ids, indexes):
        return {pid: {k: v for k, v in self.vision[pid].items() if k != "vision_late"} for pid in point_ids if pid in self.vision}

    def get(self, data_id, index, kbs):
        self.log["gets"].append(data_id)
        point = self._store(index).get(data_id)
        return copy.deepcopy(point) if point is not None else None


DECISIONS = {}


class Gw:
    def __init__(self, base, spec=None, log=None):
        self.spec = spec
        self.log = log
        self.renewals = 0
        self.lost = False

    def enrich_document(self):
        runs = self.spec.get("runs", ["3"])
        run = runs[min(len(self.log["doc_served"]), len(runs) - 1)]
        self.log["doc_served"].append(run)
        return {"run": run, "process_begin_at": self.spec.get("served_generation", "log-1"),
                "artifact_enrichment_version": self.spec.get("stored_version")}

    def lease_alive(self):
        self.renewals += 1
        self.log["renewals"] = self.renewals
        if self.spec.get("lose_lease_at") and self.renewals >= self.spec["lose_lease_at"]:
            return False
        return True

    def write_version(self, version):
        self.log["version"].append(version)
        if self.spec.get("version_status") == 409:
            raise c.SideEffectDenied("document_stale")
        return self.spec.get("updated", 1)

    def decision_get(self, field):
        self.log["decision_get"].append(field)
        stored = DECISIONS.get(field)
        return {"found": False} if stored is None else {"found": True, "decision": stored[0], "ids": stored[1]}

    def decision_put(self, field, decision, ids):
        self.log["decision_put"].append([field, decision, ids])
        DECISIONS[field] = (decision, ids)

    def object_exists(self, bucket, key):
        self.log["exists"].append([bucket, key])
        return [bucket, key] in self.spec["request"]["object_keys"]

    def get_object(self, bucket, key):
        self.log["object_get"].append([bucket, key])
        return CROP

    def put_object(self, bucket, key, data):
        self.log["object_put"].append([bucket, key, len(data)])

    def resource_event(self, resource, event, bind):
        self.log["resources"].append([resource, event, bind])

    def __getattr__(self, name):
        def call(*a, **k):
            raise AssertionError("unexpected gateway call " + name)
        return call


def restore():
    for (module_id, name), value in ORIGINALS.items():
        setattr(MODULE_BY_ID[module_id], name, value)
    for name, value in DOC_METHODS.items():
        if value is None:
            if name in DocumentService.__dict__:
                delattr(DocumentService, name)
        else:
            setattr(DocumentService, name, value)
    TenantLLMService.model_instance = MODEL_INSTANCE
    settings.docStoreConn = None
    settings.STORAGE_IMPL = None
    settings.DOC_ENGINE_QDRANT = False
    settings.QDRANT = {}
    del ENTERED[:]
    del INSTALL_SEEN[:]
    del WARNINGS[:]


def loaded_rows(conn, request):
    rows = conn.get_fields(conn.search(ae.ENRICHMENT_SELECT_FIELDS, [], {"doc_id": ["doc"], "available_int": 1,
                                       "must_not": {"exists": ["compile_kwd", "artifact_group_kind"]}}, [], None, 0, 500, TEXT_INDEX, ["kb"]),
                           ae.ENRICHMENT_SELECT_FIELDS)
    ordered = []
    for cid, chunk in rows.items():
        chunk.setdefault("id", cid)
        ordered.append(chunk)
    return ordered


def seed_decisions(spec, conn, request):
    ordered = loaded_rows(conn, request)
    groups, _ = ae.discover_artifact_groups(ordered, "doc")
    grouped = {m for g in groups for m in g["member_ids"]}
    cands = ae.discover_abstain_candidates(ordered, "doc", grouped)
    for index, (decision, ids) in spec["seed_decisions"].items():
        cand = cands[int(index)]
        field = ae._decision_field(spec["request"]["task"]["kb_parser_config"]["artifact_enrichment_vlm_model"], cand, request["parse_generation"])
        DECISIONS[field] = (decision, cand["member_ids"] if ids == "members" else ids)
    return len(cands)


def stub_control(method, name, payload=None):
    # The harness chat stub scopes a run by its control route, not by path: begin before the spec, end after it.
    import urllib.request
    data = json.dumps(payload).encode() if payload is not None else None
    url = "http://127.0.0.1:%d/_run/%s" % (CFG["chat_port"], name)
    with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method), timeout=30) as answer:
        return json.loads(answer.read())


def one(spec):
    restore()
    if not spec.get("keep_decisions"):
        DECISIONS.clear()
    request = copy.deepcopy(spec["request"])
    if request["vlm_model_config"] is not None and spec.get("stub"):
        request["vlm_model_config"]["api_base"] = "http://127.0.0.1:%d/v1" % CFG["chat_port"]
    elif request["vlm_model_config"] is not None:
        request["vlm_model_config"]["api_base"] = "http://127.0.0.1:%d/%s/v1" % (CFG["chat_port"], spec["name"])
    request["model_config"]["api_base"] = "http://127.0.0.1:%d%s" % (CFG["embed_port"], spec.get("embed_path", ""))
    parsed = ce.read_enrich_request(json.dumps(request).encode())
    if spec.get("stamped_before"):
        # P57: the column already holds the fork's expected version (a crash after the UPDATE, redelivered).
        spec["stored_version"] = vision_rag.expected_artifact_enrichment_version(parsed["task"]["parser_config"], parsed["task"]["kb_parser_config"])
    LOG = {k: [] for k in ("index_exist", "index_exist_strict", "searches", "inserts", "set_payload", "delete_payload", "deletes", "retrieves", "gets",
                           "doc_served", "version", "decision_get", "decision_put", "exists", "object_get", "object_put",
                           "resources")}
    LOG["renewals"] = 0
    conn = Conn(spec, LOG)
    ci.qdrant_connection = lambda url: conn
    ce.EnrichGateway = lambda url: Gw(url, spec, LOG)
    extra = {}
    if spec.get("seed_decisions"):
        extra["seeded_candidates"] = seed_decisions(spec, conn, parsed)
    error = None
    outcome = None
    started = time.time()
    if spec.get("stub"):
        stub_control("PUT", spec["name"], spec["stub"])
    try:
        outcome = asyncio.run(ce.enrich(parsed))
    except BaseException as caught:
        error = [type(caught).__name__, str(caught), c.failure_code(caught)]
    if spec.get("stub"):
        extra["stub_summary"] = stub_control("DELETE", spec["name"])
    serialized = ce.serialize_enrich_result(parsed, outcome, b.executed()).decode() if outcome is not None else None
    expected = vision_rag.expected_artifact_enrichment_version(parsed["task"]["parser_config"], parsed["task"]["kb_parser_config"])
    return {"name": spec["name"], "outcome": outcome, "error": error, "log": LOG, "seconds": time.time() - started,
            "serialized": serialized, "expected_version": expected, "entered": len(ENTERED), "installed": list(INSTALL_SEEN),
            "storage_after": type(settings.STORAGE_IMPL).__name__, "engine_after": settings.DOC_ENGINE_QDRANT,
            "warnings": [w for w in WARNINGS if "reading-order" in w], "decisions": {k: list(v) for k, v in DECISIONS.items()},
            **extra}


print("RESULT:" + json.dumps({"runs": [one(spec) for spec in CFG["runs"]]}, default=str))
"""


def run_lab(runs, chat, embed, timeout=900):
    config = dict(chat_port=chat.port, embed_port=embed.port, runs=runs, vision_generation=VISION_GENERATION)
    process = subprocess.run([sys.executable, "-B", "-c", INNER, HERE, json.dumps(config)], capture_output=True, timeout=timeout)
    out = process.stdout.decode()
    marker = next((l for l in out.splitlines() if l.startswith("MARKER:")), "")
    line = next((l for l in out.splitlines() if l.startswith("RESULT:")), None)
    if line is None:
        raise AssertionError("no result (rc=%s): %s" % (process.returncode, process.stderr.decode()[-4000:]))
    print(marker, file=sys.stderr)
    return {run["name"]: run for run in json.loads(line[len("RESULT:"):])["runs"]}


def spec(name, request, **changes):
    return dict(name=name, request=request, chunks=request.pop("_chunks"), **changes)


def with_chunks(req, rows, extra_points=None):
    req["_chunks"] = rows
    return req


def vision_points(rows) -> dict[str, Any]:
    """Stored region points with lates for every image/table chunk of the fixture (the mint's decision)."""
    import xxhash
    points: dict[str, Any] = {}
    for row in rows:
        if row.get("img_id"):
            rid = xxhash.xxh64(("vision::doc::region::" + row["id"]).encode("utf-8", "surrogatepass")).hexdigest()
            points[rid] = {"id": rid, "doc_id": "doc", "kb_id": "kb", "vision_late": [[0.1, 0.2, 0.3, 0.4], [0.4, 0.3, 0.2, 0.1]]}
    return points


def table_rows() -> list[dict[str, Any]]:
    rows = fixture_chunks()[:2]
    for n, row in enumerate(rows):
        row.update(doc_type_kwd="table", img_id=f"kb-crop-{n}", position_int=[[1, 10, 90, 10 + 20 * n, 30 + 20 * n]],
                   content_with_weight=f"<table><tr><td>row {n}</td></tr></table>")
    return rows


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LabEnrichTests(unittest.TestCase):
    runs: dict
    chat: FakeChat

    @classmethod
    def setUpClass(cls):
        rows = fixture_chunks()
        stale = [stale_group_point()]
        no_ordinals = fixture_chunks(ordinals=False, stale_stamp=False)
        marker_rows = fixture_chunks(heading_marker=True)
        tables = table_rows()
        no_pairs = fixture_chunks(pairs=0)
        vision_req = enrich_request(vlm=False, vision=True, chunks=tables)
        off_slot = enrich_request(vlm=False, vision=True)
        off_slot["task"]["parser_config"].pop("enable_vision_rag")
        off_slot["task"]["kb_parser_config"].pop("enable_vision_rag")
        lane_missing = enrich_request(vlm=False)
        lane_missing["task"]["kb_parser_config"]["artifact_enrichment_vlm_model"] = VLM_REF
        scripts = {name: merge_all for name in ("happy", "lease_lost", "abandon_before_gc", "cap3", "reuse", "stamped0", "vision_lane",
                                                "unresolvable", "unresolvable_none", "cap0")}
        scripts["error2"] = error_on_second
        cls.chat = FakeChat(scripts)
        runs = [
            spec("happy", with_chunks(enrich_request(), rows), extra_points=stale),
            spec("lease_lost", with_chunks(enrich_request(), rows), lose_lease_at=2),
            spec("abandon_first", with_chunks(enrich_request(), rows), runs=["1"]),
            spec("abandon_before_gc", with_chunks(enrich_request(), rows), runs=["3", "3", "1"], extra_points=stale),
            spec("cap3", with_chunks(enrich_request(cap=3), rows)),
            spec("error2", with_chunks(enrich_request(), rows)),
            spec("reuse", with_chunks(enrich_request(), rows), seed_decisions={"0": ["merge", "members"], "1": ["split", None]}),
            spec("dry_run", with_chunks(enrich_request(dry_run=True), rows), extra_points=stale),
            spec("epub", with_chunks(enrich_request(vlm=False, chunks=no_ordinals), no_ordinals), extra_points=stale),
            spec("vision", with_chunks(vision_req, tables), vision_collection=True, vision_points=vision_points(tables)),
            spec("stamped0", with_chunks(enrich_request(), rows), updated=0, stamped_before=True),
            spec("hp_rollback", with_chunks(enrich_request(vlm=False, chunks=marker_rows), marker_rows), refuse_canonical_insert=True),
            spec("off_slot", with_chunks(off_slot, rows)),
            spec("lane_missing", with_chunks(lane_missing, rows)),
            spec("wrong_generation", with_chunks(enrich_request(), rows), served_generation="log-2"),
            spec("version_stale", with_chunks(enrich_request(vlm=False), rows), version_status=409),
            # Review r1 F1: Go refused the lane's model; with candidates / without; and a resolvable lane under cap 0.
            spec("unresolvable", with_chunks(enrich_request(unresolvable=True), rows), extra_points=stale),
            spec("unresolvable_none", with_chunks(enrich_request(unresolvable=True, chunks=no_pairs), no_pairs)),
            spec("cap0", with_chunks(enrich_request(cap=0), rows)),
            # Unit 4 pins 1-2: the embedding endpoint fails in the bind's encode(["ok"]), or after it in the GROUP writer.
            spec("embed_bind_down", with_chunks(enrich_request(vlm=False), rows), embed_path="/fail503"),
            spec("embed_group_down", with_chunks(enrich_request(vlm=False), rows), embed_path="/after1_503"),
        ]
        with FakeEmbed() as embed, cls.chat as chat:
            cls.runs = run_lab(runs, chat, embed)
            cls.embed_calls = list(embed.calls)

    def run_(self, name):
        run = self.runs[name]
        return run, run["log"]

    def test_a_failed_bind_ends_the_run_on_the_embedding_resource(self):
        # Pin 2: the bind's own `try` cannot swallow the boundary's failure; Go reads the code and the journal.
        run, log = self.run_("embed_bind_down")
        self.assertIsNone(run["outcome"])
        self.assertEqual(run["error"][2], "resource_unavailable_embedding")
        self.assertEqual(log["resources"], [["embedding", "begin", True], ["embedding", "end", True]])
        self.assertEqual(log["version"], [])

    def test_a_failed_group_write_ends_the_run_on_the_embedding_resource(self):
        # Pin 1: the bind answered (bind ok), the writer's encode fails: the work call is no bind.
        run, log = self.run_("embed_group_down")
        self.assertEqual(run["error"][2], "resource_unavailable_embedding")
        self.assertEqual(log["resources"][:3], [["embedding", "begin", True], ["embedding", "ok", True], ["embedding", "end", True]])
        self.assertEqual(log["resources"][-2:], [["embedding", "begin", False], ["embedding", "end", False]])
        self.assertEqual(log["version"], [])

    def test_every_resource_call_is_journaled_and_ended(self):
        # R2-6: every begin is followed by its end; the happy run's writer calls are work calls.
        _run, log = self.run_("happy")
        events = log["resources"]
        embedding = [e for e in events if e[0] == "embedding"]
        self.assertEqual(embedding[:3], [["embedding", "begin", True], ["embedding", "ok", True], ["embedding", "end", True]])
        self.assertIn(["embedding", "ok", False], embedding)
        self.assertIn(["vlm", "ok", False], events)
        for begin, ok, end in zip(events[0::3], events[1::3], events[2::3]):
            self.assertEqual(([begin[1], ok[1], end[1]], begin[0], ok[0]), (["begin", "ok", "end"], end[0], end[0]))

    def test_happy_path_writes_groups_panels_stamps_and_the_version(self):
        run, log = self.run_("happy")
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(out["outcome"], "done")
        self.assertEqual(out["stamp_version"], run["expected_version"])
        self.assertEqual(log["version"], [run["expected_version"]])
        self.assertEqual(out["stats"], {"chunks": 17, "unplaced": 0, "groups": 6, "vlm_groups": 5, "vision_written": 0, "ordinary_written": 6,
                                        "gc_removed": 1, "stamps_cleared": 1,
                                        "vlm": {"calls": 5, "reused": 0, "errors": 0, "stopped_at_cap": False, "candidates": 5, **NO_FACTS}})
        self.assertEqual(len(self.chat.of("happy")), 5)
        inserts = [i for i in log["inserts"] if i["index"] == "ragflow_tenant"]
        self.assertEqual(len(inserts), 6)
        for insert in inserts:
            self.assertIn("q_4_vec", insert["keys"])
            self.assertIn("display_img_id", insert["keys"])
        # One panel per VLM group (its members carry crops); the paragraph group has text members only.
        self.assertEqual(len(log["object_put"]), 5)
        for bucket, key, size in log["object_put"]:
            self.assertEqual(bucket, "kb")
            self.assertRegex(key, r"^[0-9a-f]{16}\.display\.v3$")
            self.assertGreater(size, 0)
        self.assertEqual(len(log["set_payload"]), 12)
        self.assertEqual(sorted(set(s["fields"]["artifact_group_id"] for s in log["set_payload"])), sorted(i["id"] for i in inserts))
        self.assertEqual([d["condition"] for d in log["deletes"] if d["index"] == "ragflow_tenant"], [{"id": ["feedfacefeedface"], "doc_id": ["doc"]}])
        self.assertEqual(log["delete_payload"], [{"index": "ragflow_tenant", "id": chunk_id(16), "keys": ["artifact_group_id", "artifact_group_ord"]}])
        self.assertIn("6 groups (5 VLM-formed)", out["progress_msg"])
        self.assertEqual(sorted(d[1] for d in log["decision_put"]), ["merge"] * 5)
        self.assertEqual(len(log["decision_get"]), 5)
        self.assertGreaterEqual(log["renewals"], 5)
        self.assertEqual(log["doc_served"], ["3", "3", "3", "3"])
        json.loads(run["serialized"])

    def test_install_order_engine_settings_and_storage_replacement(self):
        # P52: install_adapters received the three index-mode fields and built index Storage before the replacement.
        run, log = self.run_("happy")
        self.assertEqual(run["installed"], [{"batch": 16, "bulk": 4, "allowed": sorted(crop_keys(fixture_chunks())), "storage": "Storage"}])
        self.assertEqual(run["storage_after"], "EnrichStorage")
        # P51/P53: the engine flag and the store were set before the loader's first read.
        first = log["searches"][0]
        self.assertEqual((first["engine"], first["store_set"], first["index"]), (True, True, "ragflow_tenant"))
        self.assertEqual(first["condition"], {"doc_id": ["doc"], "available_int": 1, "must_not": {"exists": ["compile_kwd", "artifact_group_kind"]}})

    def test_lease_lost_on_the_second_renew(self):
        # P39: the lost flag is read through the holder; the fork's -1 text is carried, not classified.
        run, log = self.run_("lease_lost")
        self.assertIsNone(run["error"], run["error"])
        self.assertEqual(run["outcome"]["outcome"], "lease_lost")
        self.assertIn("lost the document lock", run["outcome"]["progress_msg"])
        self.assertEqual(log["version"], [])
        self.assertEqual(log["renewals"], 2)
        self.assertLessEqual(len(self.chat.of("lease_lost")), 2)
        self.assertEqual(log["deletes"], [])

    def test_handler_returning_before_the_lock_is_abandoned_not_lease_lost(self):
        # P39 second case: run "1" at the first get_by_id (:691) — no lease was ever constructed.
        run, log = self.run_("abandon_first")
        self.assertIsNone(run["error"], run["error"])
        self.assertEqual(run["outcome"]["outcome"], "abandoned")
        self.assertEqual((log["renewals"], log["version"], log["searches"], log["doc_served"]), (0, [], [], ["1"]))
        self.assertIn("no longer DONE", run["outcome"]["progress_msg"])

    def test_reparse_before_gc_abandons_without_delete_or_stamp(self):
        # P40
        run, log = self.run_("abandon_before_gc")
        self.assertIsNone(run["error"], run["error"])
        self.assertEqual(run["outcome"]["outcome"], "abandoned")
        self.assertEqual(log["doc_served"], ["3", "3", "1"])
        self.assertEqual(len([i for i in log["inserts"] if i["index"] == "ragflow_tenant"]), 6)
        self.assertEqual((log["deletes"], log["delete_payload"], log["version"]), ([], [], []))
        self.assertEqual(run["outcome"]["stats"]["gc_removed"], 0)

    def test_cap_stops_the_lane_and_the_version_is_not_stamped(self):
        # P41
        run, log = self.run_("cap3")
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(out["outcome"], "lane_failed")
        self.assertEqual(out["stats"]["vlm"], {"calls": 3, "reused": 0, "errors": 0, "stopped_at_cap": True, "candidates": 5, **NO_FACTS})
        self.assertEqual(len(self.chat.of("cap3")), 3)
        self.assertEqual((out["stats"]["groups"], out["stats"]["vlm_groups"], out["stats"]["ordinary_written"]), (4, 3, 4))
        self.assertEqual(log["version"], [])
        self.assertIn("'error': 2", out["progress_msg"])
        self.assertIn("Version not stamped", out["progress_msg"])
        self.assertEqual(len(log["decision_put"]), 3)

    def test_model_error_stops_the_lane_after_the_failed_call(self):
        # P42
        run, log = self.run_("error2")
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(out["outcome"], "lane_failed")
        self.assertEqual(out["stats"]["vlm"], {"calls": 2, "reused": 0, "errors": 1, "stopped_at_cap": False, "candidates": 5, **NO_FACTS})
        self.assertEqual(len(self.chat.of("error2")), 2)
        self.assertEqual(len(log["decision_put"]), 1)
        self.assertEqual(log["version"], [])

    def test_settled_decisions_are_reused_not_called(self):
        # P43
        run, log = self.run_("reuse")
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(run["seeded_candidates"], 5)
        self.assertEqual(out["outcome"], "done")
        self.assertEqual(out["stats"]["vlm"], {"calls": 3, "reused": 2, "errors": 0, "stopped_at_cap": False, "candidates": 5, **NO_FACTS})
        self.assertEqual(len(self.chat.of("reuse")), 3)
        # The seeded split is not a merge: four VLM groups, five groups in all.
        self.assertEqual((out["stats"]["vlm_groups"], out["stats"]["groups"]), (4, 5))
        self.assertEqual(len(log["decision_put"]), 3)

    def test_dry_run_discovers_without_the_handler_a_model_or_a_write(self):
        # P45, P53
        run, log = self.run_("dry_run")
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual((out["outcome"], out["stamp_version"], out["progress_msg"]), ("dry_run", None, ""))
        self.assertEqual(out["stats"], {"chunks": 17, "unplaced": 0, "groups": 1, "vlm_groups": 0, "vision_written": 0, "ordinary_written": 0,
                                        "gc_removed": 0, "stamps_cleared": 0,
                                        "vlm": {"calls": 0, "reused": 0, "errors": 0, "stopped_at_cap": False, "candidates": 5, **NO_FACTS}})
        self.assertEqual(run["entered"], 0)
        self.assertEqual(len(self.chat.of("dry_run")), 0)
        for key in ("inserts", "set_payload", "delete_payload", "deletes", "version", "decision_get", "decision_put", "object_put", "doc_served"):
            self.assertEqual(log[key], [], key)
        self.assertEqual(log["renewals"], 0)
        self.assertTrue(log["searches"])
        self.assertTrue(all(s["engine"] and s["store_set"] for s in log["searches"]))

    def test_document_without_ordinals_stamps_zero_groups(self):
        # P46 (Q9): every chunk unplaced, no group, the stale group GC'd, the version stamped, the warning logged.
        run, log = self.run_("epub")
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(out["outcome"], "done")
        self.assertEqual((out["stats"]["chunks"], out["stats"]["unplaced"], out["stats"]["groups"], out["stats"]["gc_removed"]), (17, 17, 0, 1))
        self.assertIn("17 chunks (17 unplaced", out["progress_msg"])
        self.assertEqual(log["version"], [run["expected_version"]])
        self.assertTrue(any("17/17 chunks without reading-order ordinals" in w for w in run["warnings"]), run["warnings"])
        self.assertEqual(self.chat.of("epub"), [])

    def test_vision_document_writes_the_vision_group_and_deletes_the_text_twin(self):
        # P51: the engine flag was set before the loader, so resolve_vision_runtime resolved and the vision writer ran.
        run, log = self.run_("vision")
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(out["outcome"], "done")
        self.assertEqual((out["stats"]["groups"], out["stats"]["vision_written"], out["stats"]["ordinary_written"]), (1, 1, 0))
        self.assertTrue(log["searches"][0]["engine"])
        vision_inserts = [i for i in log["inserts"] if i["index"] != "ragflow_tenant"]
        self.assertEqual(len(vision_inserts), 1)
        # P-RC267 U4 (Q4): the vision GROUP write and every other vision-store call of the run name the task's
        # generation's collection (the run passed vision_generation_check against the task's N).
        named = f"ragflow_tenant_kb_g{VISION_GENERATION}_vision"
        self.assertEqual(vision_inserts[0]["index"], named)
        touched = {e["index"] for key in ("inserts", "deletes", "set_payload", "delete_payload", "searches") for e in log[key]}
        self.assertEqual(touched - {"ragflow_tenant"}, {named})
        # The GC's strict probe (invariant 318) names the same collection; a GC handed another generation would
        # probe that name, read "absent" and skip the vision GC without an error.
        self.assertIn(named, log["index_exist_strict"])
        self.assertEqual(set(log["index_exist_strict"]) - {"ragflow_tenant"}, {named})
        self.assertTrue({"vision_dense_vec", "vision_late_vec", "artifact_group_region_ids", "source_chunk_ids_kwd"} <= set(vision_inserts[0]["keys"]), vision_inserts[0]["keys"])
        gid = vision_inserts[0]["id"]
        self.assertIn({"index": "ragflow_tenant", "condition": {"id": gid}}, log["deletes"])
        self.assertEqual(len(log["retrieves"]), 1)
        self.assertEqual(len(log["object_put"]), 1)
        self.assertEqual(len(log["set_payload"]), 2)
        self.assertEqual(log["version"], [run["expected_version"]])

    def test_rows_changed_zero_with_the_version_served_is_done(self):
        # P57
        run, log = self.run_("stamped0")
        self.assertIsNone(run["error"], run["error"])
        self.assertEqual(run["outcome"]["outcome"], "done")
        self.assertEqual(run["outcome"]["stamp_version"], run["expected_version"])
        self.assertEqual(log["version"], [run["expected_version"]])

    def test_heading_prefix_rollback_reaches_the_store_and_a_refusal_ends_the_run(self):
        # P59 (sidecar half): a marker on a loaded chunk with the flag off enters the rollback; the canonical-id
        # upsert is the write the gateway refuses, and the refusal ends the process without a stamp.
        run, log = self.run_("hp_rollback")
        self.assertIsNone(run["outcome"])
        self.assertEqual(run["error"][0], "SideEffectDenied")
        self.assertEqual(run["error"][2], "gateway_refused")
        self.assertIn(chunk_id(1), log["gets"])
        self.assertIn(chunk_id(1), [i["id"] for i in log["inserts"]])
        self.assertEqual(log["version"], [])

    def test_slots_disagreeing_with_the_forks_predicates_are_refused_before_any_installer(self):
        # P38 on the real predicates.
        for name, code in (("off_slot", "vision_inputs"), ("lane_missing", "vlm_inputs")):
            run, log = self.run_(name)
            self.assertEqual(run["error"][:1] + run["error"][2:], ["BoundaryError", code], run["error"])
            self.assertEqual(run["installed"], [])
            self.assertEqual(run["entered"], 0)

    def test_generation_disagreement_and_stale_stamp_end_the_process_by_name(self):
        run, log = self.run_("wrong_generation")
        self.assertEqual(run["error"][2], "generation_scope")
        self.assertEqual(log["searches"], [])
        run, log = self.run_("version_stale")
        self.assertEqual(run["error"][2], "document_stale")
        self.assertEqual(log["version"], [run["expected_version"]])

    def test_a_lane_model_refused_in_go_still_writes_the_deterministic_groups(self):
        # Review r1 F1: the fork's lookup fails inside the fork (`_resolve_adjudication_bundle` → None), its lane
        # raises ResidualVlmLaneError(unresolvable_model) only because candidates exist: the paragraph group is
        # written and the stale group collected, no model call, no stamp.
        run, log = self.run_("unresolvable")
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(out["outcome"], "lane_failed")
        self.assertEqual(out["stats"]["vlm"], {"calls": 0, "reused": 0, "errors": 0, "stopped_at_cap": False, "candidates": 5, **NO_FACTS})
        self.assertEqual((out["stats"]["groups"], out["stats"]["vlm_groups"], out["stats"]["ordinary_written"], out["stats"]["gc_removed"]),
                         (1, 0, 1, 1))
        self.assertEqual((len(self.chat.of("unresolvable")), log["version"], log["decision_get"], log["decision_put"]), (0, [], [], []))
        self.assertIn("unresolvable_model", out["progress_msg"])

    def test_a_lane_model_refused_in_go_without_candidates_stamps(self):
        # Review r1 F1: no candidates, so the fork never resolves the model and stamps, as it does.
        run, log = self.run_("unresolvable_none")
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(out["outcome"], "done")
        self.assertEqual(out["stamp_version"], run["expected_version"])
        self.assertEqual(log["version"], [run["expected_version"]])
        self.assertEqual(out["stats"]["vlm"], {"calls": 0, "reused": 0, "errors": 0, "stopped_at_cap": False, "candidates": 0, **NO_FACTS})
        self.assertEqual(len(self.chat.of("unresolvable_none")), 0)

    def test_cap_zero_makes_no_call(self):
        run, log = self.run_("cap0")
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(out["outcome"], "lane_failed")
        self.assertEqual(out["stats"]["vlm"], {"calls": 0, "reused": 0, "errors": 0, "stopped_at_cap": True, "candidates": 5, **NO_FACTS})
        self.assertEqual((len(self.chat.of("cap0")), log["version"]), (0, []))

    def test_embedding_endpoint_served_the_probe_and_the_writers(self):
        # `_bind_embedding_model` probes with ["ok"] before every ordinary writer call; no run encoded without it.
        self.assertIn(1, self.embed_calls)
        self.assertGreater(len(self.embed_calls), 10)


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LabBatchFailureTests(unittest.TestCase):
    """Code review r1 F1: the embedding endpoint answers the bind and the GROUP's title encode, then fails the
    content batch, which the fork runs in its `@timeout(60) batch_encode` raw thread (catching Exception only) behind
    a three-attempt retry. The run ends with the resource's code in bounded time; it never blocks until Go kills it."""
    runs: dict

    @classmethod
    def setUpClass(cls):
        rows = fixture_chunks()
        cls.chat = FakeChat({})
        with FakeEmbed() as embed, cls.chat as chat:
            started = time.time()
            cls.runs = run_lab([spec("embed_batch_down", with_chunks(enrich_request(vlm=False), rows), embed_path="/after2_503")],
                               chat, embed, timeout=240)
            cls.seconds = time.time() - started

    def test_a_failed_content_batch_ends_the_run_with_its_code(self):
        run = self.runs["embed_batch_down"]
        log = run["log"]
        self.assertIsNone(run["outcome"])
        self.assertEqual(run["error"][2], "resource_unavailable_embedding")
        # bind and title answered (bind true, then a work call), then the batch's failed attempts, each ended.
        self.assertEqual(log["resources"][:3], [["embedding", "begin", True], ["embedding", "ok", True], ["embedding", "end", True]])
        self.assertIn(["embedding", "ok", False], log["resources"])
        self.assertEqual(log["resources"][-2:], [["embedding", "begin", False], ["embedding", "end", False]])
        self.assertEqual(log["version"], [])


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LabProbeFailureTests(unittest.TestCase):
    """RC-489 (invariant 318): the loader's first read of the text index fails (transient). Read as "no index",
    the failure would ungroup the document, and the GC, whose own probe then answers, would delete every GROUP
    point. The strict probe raises instead. A stale GROUP point waits for the GC."""
    runs: dict

    @classmethod
    def setUpClass(cls):
        rows = fixture_chunks()
        cls.chat = FakeChat({})
        with FakeEmbed() as embed, cls.chat as chat:
            cls.runs = run_lab([spec("text_probe_fails", with_chunks(enrich_request(), rows), extra_points=[stale_group_point()],
                                     first_read_fails="ragflow_tenant")], chat, embed, timeout=240)

    def test_a_failed_text_probe_fails_the_run_before_any_delete_or_stamp(self):
        run = self.runs["text_probe_fails"]
        log = run["log"]
        self.assertIsNone(run["outcome"])
        self.assertEqual(run["error"][:2], ["ConnectionError", "probe failed"])
        self.assertTrue(run["error"][2].startswith("runtime_failure:ConnectionError:"), run["error"])
        self.assertEqual(log["index_exist_strict"], ["ragflow_tenant"])
        self.assertEqual((log["deletes"], log["inserts"], log["set_payload"], log["delete_payload"], log["version"]), ([], [], [], [], []))


class StubServer:
    """The harness chat stub (harness/chat_stub.py) on loopback, its fixtures and transcripts in a temporary
    directory (restored on exit). Strict runs only: every lane request must be answered by an adjudication rule."""

    def __init__(self):
        import tempfile
        sys.path.insert(0, str(Path(HERE) / "harness"))
        import chat_stub
        self.stub = chat_stub
        self.saved = (chat_stub.FIXTURES, chat_stub.TRANSCRIPTS, chat_stub.STATE["shape"])
        self.dir = Path(tempfile.mkdtemp())
        chat_stub.FIXTURES, chat_stub.TRANSCRIPTS = self.dir / "fixtures", self.dir / "transcripts"
        chat_stub.FIXTURES.mkdir()
        chat_stub.STATE["shape"] = chat_stub.Shape([])
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), chat_stub.Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.stub.FIXTURES, self.stub.TRANSCRIPTS, self.stub.STATE["shape"] = self.saved

    def transcript(self, run):
        return [json.loads(line) for line in (self.stub.TRANSCRIPTS / (run + ".jsonl")).read_text().splitlines()]


def candidate_members(pair):
    """The member ids of fixture_chunks' abstain candidate `pair` (its two image chunks, in reading order)."""
    return [chunk_id(2 + 3 * pair), chunk_id(3 + 3 * pair)]


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LabStubLaneTests(unittest.TestCase):
    """P43, P41 and P42 with the lane's model calls served by the harness chat stub in strict mode (not FakeChat):
    the stub answers by the locator's member ids before its hash lookup; a request no rule answers is a miss
    (HTTP 500), which the fork reports as an `**ERROR**` call."""
    runs: dict
    stub: StubServer

    @classmethod
    def setUpClass(cls):
        three = fixture_chunks(pairs=3)
        rows = fixture_chunks()
        strict = dict(mode="strict", fixtures=["none"])
        runs = [
            # P43: candidates 0 and 1 are settled in the store; the stub answers candidate 2 only.
            spec("stub_reuse", with_chunks(enrich_request(chunks=three), three),
                 seed_decisions={"0": ["merge", "members"], "1": ["split", None]},
                 stub=dict(strict, adjudications=[dict(member_ids=candidate_members(2), decision="merge")])),
            # P41: five candidates under cap 3, every request answered merge.
            spec("stub_cap3", with_chunks(enrich_request(cap=3), rows), stub=dict(strict, adjudications=[dict(decision="merge")])),
            # P42: the second candidate's call answers `**ERROR**`.
            spec("stub_error2", with_chunks(enrich_request(), rows),
                 stub=dict(strict, adjudications=[dict(decision="merge")],
                           fail=[dict(kind="adjudication", member_ids=candidate_members(1), action="error_text")])),
        ]
        with FakeEmbed() as embed, StubServer() as stub:
            cls.runs = run_lab(runs, stub, embed)
            cls.transcripts = {name: stub.transcript(name) for name in cls.runs}

    def test_settled_decisions_are_reused_and_the_one_unsettled_candidate_reaches_the_stub(self):
        # P43: 3 candidates, 2 settled → 1 call, reused 2, through the stub in strict mode.
        run = self.runs["stub_reuse"]
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(run["seeded_candidates"], 3)
        self.assertEqual(out["outcome"], "done")
        self.assertEqual(out["stats"]["vlm"], {"calls": 1, "reused": 2, "errors": 0, "stopped_at_cap": False, "candidates": 3, **NO_FACTS})
        summary = run["stub_summary"]
        self.assertEqual((summary["mode"], summary["requests"], summary["hits"], summary["misses"], summary["kinds"]),
                         ("strict", 1, 1, 0, {"adjudication": 1}))
        self.assertEqual([(t["member_ids"], t["status"]) for t in self.transcripts["stub_reuse"]], [(candidate_members(2), 200)])
        # The seeded merge and the stub's merge form two VLM groups beside the paragraph group; the split forms none.
        self.assertEqual((out["stats"]["vlm_groups"], out["stats"]["groups"]), (2, 3))
        self.assertEqual(len(run["log"]["decision_put"]), 1)

    def test_cap_stops_the_lane_through_the_stub(self):
        # P41 through the stub: three calls reach it, the other two candidates are errors without a call.
        run = self.runs["stub_cap3"]
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(out["outcome"], "lane_failed")
        self.assertEqual(out["stats"]["vlm"], {"calls": 3, "reused": 0, "errors": 0, "stopped_at_cap": True, "candidates": 5, **NO_FACTS})
        self.assertEqual([t["member_ids"] for t in self.transcripts["stub_cap3"]], [candidate_members(n) for n in range(3)])
        self.assertEqual(run["log"]["version"], [])

    def test_an_error_text_answer_stops_the_lane_through_the_stub(self):
        # P42 through the stub: the second call answers `**ERROR**`; no third call; no stamp.
        run = self.runs["stub_error2"]
        self.assertIsNone(run["error"], run["error"])
        out = run["outcome"]
        self.assertEqual(out["outcome"], "lane_failed")
        self.assertEqual(out["stats"]["vlm"], {"calls": 2, "reused": 0, "errors": 1, "stopped_at_cap": False, "candidates": 5, **NO_FACTS})
        self.assertEqual([(t["member_ids"], t["action"]) for t in self.transcripts["stub_error2"]],
                         [(candidate_members(0), None), (candidate_members(1), "error_text")])
        self.assertEqual(len(run["log"]["decision_put"]), 1)
        self.assertEqual(run["log"]["version"], [])


ADJ_INNER = r"""
import asyncio, importlib, io, json, sys
ARGS = list(sys.argv)
sys.path.insert(0, ARGS[1])
import canonical_bootstrap as b, canonical_enrich as ce
print("MARKER:" + ce.__file__)
b.isolate("enrich")
b.load_index_modules()
from common import settings
from PIL import Image
ae = importlib.import_module("rag.svr.task_executor_refactor.artifact_enrichment")
ERROR_PREFIX = importlib.import_module("rag.llm.chat_model").ERROR_PREFIX
ORIGINAL = ae._adjudicate_candidate
buffer = io.BytesIO()
Image.new("RGB", (32, 24), "white").save(buffer, format="PNG")
CROP = buffer.getvalue()


class Storage:
    def __init__(self, readable, existing):
        self.readable, self.existing = readable, existing

    def get(self, bucket, fnm, *args, **kwargs):
        return CROP if (bucket, fnm) in self.readable else None

    def obj_exist(self, bucket, filename):
        return (bucket, filename) in self.existing


class Bundle:
    def __init__(self, fail, unusable=(), hop=()):
        self.calls, self.fail, self.unusable, self.hop = [], fail, unusable, hop

    async def async_chat(self, system_prompt, history, gen_conf, images=None):
        members = json.loads(history[0]["content"])["member_ids"]
        self.calls.append(members)
        if members[0] in self.hop:
            # Pin 11: the handler notes its exception from another thread, in a copy of the caller's context.
            await asyncio.to_thread(cv.note_chat_error, openai.APIConnectionError(request=REQUEST))
            return ERROR_PREFIX + ": the model is unreachable"
        if members[0] in self.fail:
            return ERROR_PREFIX + ": the model is unreachable"
        if members[0] in self.unusable:
            return "the model answered prose without a decision"
        return json.dumps({"decision": "merge", "member_ids": members})


class FakeCompletions:
    # The OpenAI SDK client of the real OpenRouterCV, answering one scripted fault.
    def __init__(self, fault, calls):
        self.fault, self.calls = fault, calls

    async def create(self, **kwargs):
        content = kwargs["messages"][-1]["content"]
        text = content if isinstance(content, str) else next(part["text"] for part in content if part.get("type") == "text")
        self.calls.append(json.loads(text)["member_ids"])
        if self.fault.startswith("status"):
            status = int(self.fault[len("status"):])
            raise openai.APIStatusError("provider failed", response=httpx.Response(status, request=REQUEST), body=None)
        if self.fault == "connection":
            raise openai.APIConnectionError(request=REQUEST)
        if self.fault.startswith("inbody"):
            return SimpleNamespace(choices=[], model_extra={"error": {"code": int(self.fault[len("inbody"):]), "message": "upstream"}})
        raise AssertionError("unknown fault " + self.fault)


def openrouter(fault, calls):
    model = cv.OpenRouterCV("key", "vlm-model", base_url="http://127.0.0.1:9/v1", max_retries=0)
    model.async_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions(fault, calls)))
    return model


def zhipu(fault, calls):
    # Code review r1 F6: Zhipu4V's async_chat has no handler; its exception reaches the fork's adjudicator.
    model = cv.Zhipu4V("key", "glm-4v", max_retries=0)
    model.async_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions(fault, calls)))
    return model


class Calls:
    # The run's resource calls (ce.ResourceCalls' surface), recorded instead of posted.
    def __init__(self):
        self.events = []

    def event(self, resource, event):
        self.events.append([resource, event])


import httpx, openai
from types import SimpleNamespace
cv = importlib.import_module("rag.llm.cv_model")
REQUEST = httpx.Request("POST", "http://127.0.0.1:9/v1/chat/completions")
ae._parse_adjudication = ce.recording_parser(ae._parse_adjudication)
results = {}
for case in json.loads(ARGS[2]):
    stats = ce.VLMStats(case["cap"])
    calls, model_calls = Calls(), []
    if case.get("fault"):
        bundle = (zhipu if case.get("model") == "zhipu" else openrouter)(case["fault"], model_calls)
    else:
        bundle = Bundle(set(case.get("fail", [])), set(case.get("unusable", [])), set(case.get("hop", [])))
    readable = {tuple(p) for p in case["readable"]}
    settings.STORAGE_IMPL = Storage(readable, readable | {tuple(p) for p in case.get("existing", [])})
    ae._resolve_adjudication_bundle = lambda tenant_id, model_id, language, _bundle=bundle: (_bundle, "prompt")
    ae._adjudicate_candidate = ce.bounded_adjudicator(ORIGINAL, stats, calls, cv.CHAT_ERROR_NOTES)
    raised, merges = None, set()
    try:
        merges = asyncio.run(ae.adjudicate_abstain_candidates(candidates=case["candidates"], tenant_id="tenant", kb_id="kb", model_id="vlm-1"))
    except ae.ResidualVlmLaneError as exc:
        raised, merges = type(exc).__name__, exc.merges
    results[case["name"]] = dict(report=stats.report(), bundle_calls=model_calls if case.get("fault") else bundle.calls, raised=raised,
                                 merges=sorted(sorted(m) for m in merges), events=calls.events)
# Pin 13: with no list armed (every other caller and mode) the handler's note does nothing and the reply is unchanged.
unarmed_calls = []
reply = asyncio.run(openrouter("status500", unarmed_calls).async_chat(
    "p", [{"role": "user", "content": json.dumps({"member_ids": ["a", "b"]})}], {}, images=[]))
results["unarmed"] = dict(reply=reply[0], armed=cv.CHAT_ERROR_NOTES.get() is not None, calls=len(unarmed_calls))
print("RESULT:" + json.dumps(results))
"""


def adj_candidate(name, members=2, crops=None):
    """An abstain candidate `name` with `members` member ids and crop ids kb-<name>-<i> (crops of them)."""
    ids = [f"{name}-{i}" for i in range(members)]
    crop_ids = [f"kb-{name}-{i}" for i in range(members if crops is None else crops)]
    return {"member_ids": ids, "crop_img_ids": crop_ids, "reason": "formula_split"}


def readable(*names, members=2):
    return [["kb", f"{name}-{i}"] for name in names for i in range(members)]


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LabCallCapTests(unittest.TestCase):
    """C1a-d, C2, C3 (design S6 §4/§5): the bounded adjudicator over the real vendored `_adjudicate_candidate`,
    driven by the real `adjudicate_abstain_candidates` loop (the bundle resolution and the storage are the
    stand-ins; no decision store)."""
    results: dict

    @classmethod
    def setUpClass(cls):
        cases = [
            # C1a: cap 2, two candidates of fewer than two members, then one the model answers.
            dict(name="c1a", cap=2, candidates=[adj_candidate("s1", members=1), adj_candidate("s2", members=1), adj_candidate("ok")],
                 readable=readable("ok")),
            # C1b: cap 2, two candidates whose crop count differs from the member count.
            dict(name="c1b", cap=2, candidates=[adj_candidate("m1", crops=1), adj_candidate("m2", crops=1), adj_candidate("ok")],
                 readable=readable("ok")),
            # C1c: cap 2, two candidates whose crops are not stored.
            dict(name="c1c", cap=2, candidates=[adj_candidate("x1"), adj_candidate("x2"), adj_candidate("ok")],
                 readable=readable("ok")),
            # C1d: an existing crop that cannot be read, then one the model would answer.
            dict(name="c1d", cap=2, candidates=[adj_candidate("u1"), adj_candidate("ok")], readable=readable("ok"),
                 existing=readable("u1")),
            # C2: cap 2 reached on real calls, two more candidates.
            dict(name="c2", cap=2, candidates=[adj_candidate(f"r{i}") for i in range(4)], readable=readable("r0", "r1", "r2", "r3")),
            # C0 (RC-46/47, r36): the lab's cap 0 makes no call (the fork's 0 would be unbounded).
            dict(name="c0", cap=0, candidates=[adj_candidate(f"z{i}") for i in range(2)], readable=readable("z0", "z1")),
            # C3: the first real call fails.
            dict(name="c3", cap=10, candidates=[adj_candidate(f"e{i}") for i in range(3)], readable=readable("e0", "e1", "e2"),
                 fail=["e0-0"]),
            # Unit 4 pins 8-12: the real OpenRouterCV handler (its SDK client scripted), the real fork adjudicator.
            dict(name="or500", cap=10, candidates=[adj_candidate("v")], readable=readable("v"), fault="status500"),
            dict(name="or_conn", cap=10, candidates=[adj_candidate("v")], readable=readable("v"), fault="connection"),
            dict(name="or_inbody502", cap=10, candidates=[adj_candidate("v")], readable=readable("v"), fault="inbody502"),
            dict(name="or401", cap=10, candidates=[adj_candidate("v")], readable=readable("v"), fault="status401"),
            dict(name="or_inbody401", cap=10, candidates=[adj_candidate("v")], readable=readable("v"), fault="inbody401"),
            dict(name="unusable", cap=10, candidates=[adj_candidate("p"), adj_candidate("q")], readable=readable("p", "q"),
                 unusable=["q-0"]),
            dict(name="hop", cap=10, candidates=[adj_candidate("h")], readable=readable("h"), hop=["h-0"]),
            dict(name="zhipu_conn", cap=10, candidates=[adj_candidate("z")], readable=readable("z"), fault="connection", model="zhipu"),
            dict(name="zhipu401", cap=10, candidates=[adj_candidate("z")], readable=readable("z"), fault="status401", model="zhipu"),
        ]
        process = subprocess.run([sys.executable, "-B", "-c", ADJ_INNER, HERE, json.dumps(cases)], capture_output=True, timeout=300)
        out = process.stdout.decode()
        line = next((l for l in out.splitlines() if l.startswith("RESULT:")), None)
        if line is None:
            raise AssertionError("no result (rc=%s): %s" % (process.returncode, process.stderr.decode()[-4000:]))
        print(next((l for l in out.splitlines() if l.startswith("MARKER:")), ""), file=sys.stderr)
        cls.results = json.loads(line[len("RESULT:"):])

    def test_decisions_before_the_call_spend_no_cap(self):
        # C1a-c: the answered candidate is asked behind cap-many pre-call decisions; no error, no cap stop.
        for name in ("c1a", "c1b", "c1c"):
            with self.subTest(name):
                run = self.results[name]
                self.assertEqual(run["bundle_calls"], [["ok-0", "ok-1"]])
                self.assertEqual((run["report"]["calls"], run["report"]["errors"], run["report"]["stopped_at_cap"]), (1, 0, False))
                self.assertEqual((run["raised"], run["merges"]), (None, [["ok-0", "ok-1"]]))

    def test_an_unreadable_crop_is_an_error_without_a_call(self):
        # C1d: calls 0, errors 1, the later candidate is not asked, the lane fails (Go: lane error).
        run = self.results["c1d"]
        self.assertEqual(run["bundle_calls"], [])
        self.assertEqual((run["report"]["calls"], run["report"]["errors"], run["report"]["stopped_at_cap"]), (0, 1, False))
        self.assertEqual(run["raised"], "ResidualVlmLaneError")

    def test_the_cap_on_real_calls_is_no_error(self):
        # C2: two real calls, the rest blocked without a call; errors 0 and stopped_at_cap (Go: lane capped).
        run = self.results["c2"]
        self.assertEqual(run["bundle_calls"], [["r0-0", "r0-1"], ["r1-0", "r1-1"]])
        self.assertEqual((run["report"]["calls"], run["report"]["errors"], run["report"]["stopped_at_cap"]), (2, 0, True))
        self.assertEqual((run["raised"], run["merges"]), ("ResidualVlmLaneError", [["r0-0", "r0-1"], ["r1-0", "r1-1"]]))

    def test_cap_zero_makes_no_call(self):
        # C0: no call, no error, stopped_at_cap; the lane fails and is not stamped (Go: lane capped).
        run = self.results["c0"]
        self.assertEqual(run["bundle_calls"], [])
        self.assertEqual((run["report"]["calls"], run["report"]["errors"], run["report"]["stopped_at_cap"]), (0, 0, True))
        self.assertEqual((run["raised"], run["merges"]), ("ResidualVlmLaneError", []))

    def test_the_first_real_error_stops_the_lane(self):
        # C3: one failed call, nothing more is asked (Go: lane error).
        run = self.results["c3"]
        self.assertEqual(run["bundle_calls"], [["e0-0", "e0-1"]])
        self.assertEqual((run["report"]["calls"], run["report"]["errors"], run["report"]["stopped_at_cap"]), (1, 1, False))
        self.assertEqual(run["raised"], "ResidualVlmLaneError")

    def facts(self, name):
        report = self.results[name]["report"]
        return report["errors"], report["errors_unavailable"], report["errors_rejected"], report["errors_unusable"]

    def test_an_unavailable_model_is_counted_by_its_facts(self):
        # Pin 8: an SDK 500, a connection error, an in-body 502 behind HTTP 200: the reply stays **ERROR** (the
        # lane fails), the noted exception counts as unavailable; begin and end are posted, no ok.
        for name in ("or500", "or_conn", "or_inbody502"):
            with self.subTest(name):
                run = self.results[name]
                self.assertEqual(run["bundle_calls"], [["v-0", "v-1"]])
                self.assertEqual(self.facts(name), (1, 1, 0, 0))
                self.assertEqual(run["raised"], "ResidualVlmLaneError")
                self.assertEqual(run["events"], [["vlm", "begin"], ["vlm", "end"]])

    def test_a_rejected_request_is_counted_rejected(self):
        # Pin 9: HTTP 401 from the SDK and an in-body 401.
        for name in ("or401", "or_inbody401"):
            with self.subTest(name):
                self.assertEqual(self.facts(name), (1, 0, 1, 0))
                self.assertEqual(self.results[name]["events"], [["vlm", "begin"], ["vlm", "end"]])

    def test_an_unusable_reply_is_counted_unusable_and_the_model_answered(self):
        # Pin 10: the reply had no decision; the call returned, so vlm posts ok before end.
        run = self.results["unusable"]
        self.assertEqual(self.facts("unusable"), (1, 0, 0, 1))
        self.assertEqual(run["events"], [["vlm", "begin"], ["vlm", "ok"], ["vlm", "end"]] * 2)

    def test_a_raising_model_handler_is_noted_at_the_bundle(self):
        # Code review r1 F6: the real Zhipu4V raises; the lab wrapper notes it before the fork's adjudicator
        # turns it into `error`: unavailable / rejected by its facts, never a local error.
        self.assertEqual(self.results["zhipu_conn"]["bundle_calls"], [["z-0", "z-1"]])
        self.assertEqual(self.facts("zhipu_conn"), (1, 1, 0, 0))
        self.assertEqual(self.facts("zhipu401"), (1, 0, 1, 0))
        self.assertEqual(self.results["zhipu_conn"]["events"], [["vlm", "begin"], ["vlm", "end"]])

    def test_a_note_from_another_thread_reaches_the_callers_list(self):
        # Pin 11: the handler notes from a worker thread in a copied context; the caller's own list receives it.
        self.assertEqual(self.facts("hop"), (1, 1, 0, 0))

    def test_a_refused_call_counts_nothing_and_posts_nothing(self):
        # Pin 12: the cap refuses every call: no error counter, no begin.
        for name in ("c0", "c2"):
            with self.subTest(name):
                report = self.results[name]["report"]
                self.assertEqual((report["errors_unavailable"], report["errors_rejected"], report["errors_unusable"]), (0, 0, 0))
        self.assertEqual(self.results["c0"]["events"], [])
        self.assertEqual(self.results["c2"]["events"], [["vlm", "begin"], ["vlm", "ok"], ["vlm", "end"]] * 2)

    def test_an_error_before_the_call_is_local(self):
        # An unreadable crop (C1d) is an error without a call: no fact counter, no event (Go reads the objects record).
        self.assertEqual(self.facts("c1d"), (1, 0, 0, 0))
        self.assertEqual(self.results["c1d"]["events"], [])

    def test_unarmed_handlers_change_nothing(self):
        # Pin 13: no list armed, the handler still answers **ERROR** and nothing is raised.
        run = self.results["unarmed"]
        self.assertTrue(run["reply"].startswith("**ERROR**"))
        self.assertEqual((run["armed"], run["calls"]), (False, 1))


class CvModelNoteTests(unittest.TestCase):
    """Pin 8b: every async_chat definition in the vendored cv_model.py that turns an exception into its
    "**ERROR**" reply notes the exception first (enumerated from the module's source, not listed by hand)."""

    def test_every_error_reply_handler_notes_its_exception(self):
        import ast
        tree = ast.parse((Path(HERE) / "vendor" / "rag" / "llm" / "cv_model.py").read_text())
        handlers = 0
        for cls in (node for node in tree.body if isinstance(node, ast.ClassDef)):
            for fn in (node for node in cls.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "async_chat"):
                for handler in (node for node in ast.walk(fn) if isinstance(node, ast.ExceptHandler)):
                    returns_error = any(isinstance(node, ast.Constant) and isinstance(node.value, str) and "**ERROR**" in node.value
                                        for node in ast.walk(handler))
                    if not returns_error:
                        continue
                    handlers += 1
                    calls = [stmt.value for stmt in handler.body if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)]
                    noted = False
                    for call in calls:
                        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "note_chat_error" \
                                and len(call.args) == 1 and isinstance(call.args[0], ast.Name) and call.args[0].id == handler.name:
                            noted = True
                    with self.subTest(cls=cls.name, line=handler.lineno):
                        self.assertTrue(noted, "%s.async_chat handler at line %d returns **ERROR** without noting" % (cls.name, handler.lineno))
        self.assertGreaterEqual(handlers, 6)


if __name__ == "__main__":
    unittest.main()
