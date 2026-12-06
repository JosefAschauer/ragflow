"""Abstain mode `fork-abstain.v1` (wp9_u11_design.md §3.5; pins AX-6, AX-17, AX-18, AX-24, AB-1b, AB-2..AB-6c,
AB-11..AB-15, AG-6, AG-8, AG-8b on the Python side).

The host tier needs no fork: the shared frame file (harness/wp9_abstain_frames.py) against the reader, the
endpoints and the serializer; `AbstainStorage` over a loopback gateway; the slot lookup; the record rebuild; the
mode dispatch. The LAB_RUNTIME tier runs the vendored export chain and eval lane in one isolated process per class:
the export against a recording store stand-in, the A/B against a loopback object gateway and the harness chat stub
in strict mode, keyed on the crop-order member ids (K20).
"""
import asyncio
import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import canonical as c
import canonical_abstain as ca
import canonical_bootstrap as cb
import canonical_index as ci
from test_canonical_enrich import StubServer, chunk_id, fixture_chunks
from test_canonical_index_vision import HERE, LAB_RUNTIME

GENERATOR = Path(HERE) / "harness" / "wp9_abstain_frames.py"
FRAMES = Path(HERE) / "testdata" / "abstain_frames.json"


def frames():
    return json.loads(FRAMES.read_text(encoding="utf-8"))


def with_chat_key(test):
    """Cloud mode reads its key at request time: a mounted key file for the test's duration."""
    def wrapped(self):
        with tempfile.NamedTemporaryFile("w", suffix=".key") as key:
            key.write("sk-test\n")
            key.flush()
            with patch.object(ci, "CHAT_KEY_FILE", key.name):
                test(self)
    return wrapped


# ------------------------------------------------------------------------------------------------------------
# Host tier
# ------------------------------------------------------------------------------------------------------------

class FrameTests(unittest.TestCase):
    def test_the_generator_prints_the_committed_frames(self):
        done = subprocess.run([sys.executable, "-B", str(GENERATOR)], capture_output=True, timeout=60, cwd=HERE)
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-2000:])
        self.assertEqual(done.stdout.decode("utf-8"), FRAMES.read_text(encoding="utf-8"))

    @with_chat_key
    def test_accepted_frames_and_their_endpoints(self):
        # AX-18 (no check_inputs), AB-1b (the endpoint pair Go's guard derives), producers (a) and (c).
        for frame in frames()["accepted"]:
            with self.subTest(frame["name"]):
                request = ca.read_abstain_request(frame["request"].encode())
                self.assertEqual([list(p) for p in ca.endpoints(request)], frame["endpoints"])

    @with_chat_key
    def test_refused_frames_by_code(self):
        # AG-6 (Python half), AB-5b, AB-13: each mutation refused with its boundary code.
        for frame in frames()["refused"]:
            with self.subTest(frame["name"]):
                with self.assertRaises(c.BoundaryError) as caught:
                    ca.read_abstain_request(frame["request"].encode())
                self.assertEqual(str(caught.exception), frame["code"])

    def test_cloud_slot_needs_its_key(self):
        frame = next(f for f in frames()["accepted"] if f["name"] == "ab cloud slot")
        with patch.object(ci, "CHAT_KEY_FILE", "/nonexistent/key"), self.assertRaisesRegex(c.BoundaryError, "^chat_model_key$"):
            ca.read_abstain_request(frame["request"].encode())

    def test_records_carry_nonfinite_values_and_python_floats(self):
        # AG-8/AG-8b: records are not finite-gated; 1.0 stays a float, a big int an int, NaN/±Infinity round-trip.
        frame = next(f for f in frames()["accepted"] if f["name"] == "ab nonfinite record")
        record = ca.read_abstain_request(frame["request"].encode())["records"][0]
        self.assertIs(type(record["score"]), float)
        self.assertEqual(record["big"], 10 ** 20)
        nan, inf, ninf = record["note"]
        self.assertTrue(nan != nan and inf == float("inf") and ninf == float("-inf"))
        self.assertIn('"note": [NaN, Infinity, -Infinity]', frame["request"])

    def test_result_frames_are_the_serializers(self):
        for frame in frames()["results"]:
            with self.subTest(frame["name"]):
                request = json.loads(frame["request"])
                result = ca.serialize_abstain_result(request, json.loads(frame["outcome"]))
                self.assertEqual(result.decode("utf-8"), frame["result"])

    def test_serializer_refusals(self):
        export = json.loads(frames()["results"][0]["request"])
        ab = json.loads(frames()["results"][2]["request"])
        outcome = json.loads(frames()["results"][2]["outcome"])
        for name, request, bad, code in (
                ("extra", ab, dict(outcome, executed=[]), "outcome"),
                ("missing", ab, {k: v for k, v in outcome.items() if k != "all_lane_off"}, "outcome"),
                ("lane flag", ab, dict(outcome, all_lane_off=1), "all_lane_off"),
                ("decision value", ab, dict(outcome, decisions={"k1": None}), "decisions"),
                ("nonfinite", ab, dict(outcome, ab_result={"x": float("nan")}), "json_number"),
                ("export records", export, {"records": [1]}, "records")):
            with self.subTest(name), self.assertRaises(c.BoundaryError) as caught:
                ca.serialize_abstain_result(request, bad)
            self.assertEqual(str(caught.exception), code)


class ObjectGateway(BaseHTTPRequestHandler):
    """/objects/get and /objects/exists on loopback, answered per key: get → (status, bytes), exists → (status,
    payload). Every request is recorded as (path, key)."""
    answers: dict = {}
    seen: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        from urllib.parse import parse_qs, urlsplit
        parts = urlsplit(self.path)
        query = parse_qs(parts.query)
        key = query.get("key", [""])[0]
        ObjectGateway.seen.append((parts.path, query.get("bucket", [""])[0], key))
        status, body = ObjectGateway.answers.get((parts.path, key), (404, b"none"))
        payload = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class StorageTests(unittest.TestCase):
    def setUp(self):
        ObjectGateway.answers, ObjectGateway.seen = {}, []
        self.server = serve(ObjectGateway)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        request = {"gateway_url": "http://127.0.0.1:%d" % self.server.server_port,
                   "object_keys": [["kb", "in"], ["kb", "gone"], ["kb", "denied"], ["kb", "down"]]}
        self.storage = ca.AbstainStorage(request)

    def test_get_status_matrix(self):
        ObjectGateway.answers.update({("/objects/get", "in"): (200, b"PNG"), ("/objects/get", "gone"): (500, b"read failed"),
                                      ("/objects/get", "denied"): (403, b"refused")})
        get = partial(self.storage.get)
        self.assertEqual(get(bucket="kb", fnm="in"), b"PNG")
        self.assertIsNone(get(bucket="kb", fnm="gone"))
        self.assertIsNone(get(bucket="kb", fnm="down"))  # unanswered: 404
        # AB-4a: outside the inventory, None without a request; another bucket too.
        self.assertIsNone(get(bucket="kb", fnm="outside"))
        self.assertIsNone(get(bucket="kb2", fnm="in"))
        self.assertEqual([s[2] for s in ObjectGateway.seen], ["in", "gone", "down"])
        with self.assertRaisesRegex(c.SideEffectDenied, "^gateway_refused$"):
            get(bucket="kb", fnm="denied")

    def test_exists_status_matrix(self):
        ObjectGateway.answers.update({("/objects/exists", "in"): (200, {"exists": True}),
                                      ("/objects/exists", "gone"): (200, {"exists": False}),
                                      ("/objects/exists", "down"): (502, {"error": "backend"}),
                                      ("/objects/exists", "denied"): (403, {"error": "refused"})})
        exists = partial(self.storage.obj_exist)
        self.assertTrue(exists(bucket="kb", filename="in"))
        self.assertFalse(exists(bucket="kb", filename="gone"))
        self.assertFalse(exists(bucket="kb", filename="down"))  # AB-4f: a backend failure is False
        self.assertFalse(exists(bucket="kb", filename="outside"))
        self.assertEqual([s[2] for s in ObjectGateway.seen], ["in", "gone", "down"])
        with self.assertRaisesRegex(c.SideEffectDenied, "^gateway_refused$"):
            exists(bucket="kb", filename="denied")
        ObjectGateway.answers[("/objects/exists", "in")] = (200, {"exists": "yes"})
        with self.assertRaisesRegex(c.SideEffectDenied, "^gateway_refused$"):
            exists(bucket="kb", filename="in")

    def test_transport_failure_is_none_and_false(self):
        storage = ca.AbstainStorage({"gateway_url": "http://127.0.0.1:1", "object_keys": [["kb", "in"]]})
        self.assertIsNone(storage.get(bucket="kb", fnm="in"))
        self.assertFalse(storage.obj_exist(bucket="kb", filename="in"))

    def test_no_write(self):
        for call in (lambda: self.storage.put(bucket="kb", fnm="in", binary=b"x"), lambda: self.storage.delete("kb", "in")):
            with self.assertRaisesRegex(c.SideEffectDenied, "^object_write$"):
                call()


def ab_frame(name):
    return json.loads(next(f for f in frames()["accepted"] if f["name"] == name)["request"])


class LookupTests(unittest.TestCase):
    def test_the_slots_triple_answers_its_config(self):
        request = ab_frame("ab stub slot")
        lookup = ca.abstain_vlm_lookup(request)
        config = lookup("tenant", "image2text", request["model_id"].strip())
        self.assertEqual(config["api_key"], ci.CHAT_KEY_PLACEHOLDER)
        self.assertEqual(config["model_type"], "image2text")
        self.assertNotIn("ref", config)
        self.assertNotIn("mode", config)
        for args, code in ((("other", "image2text", request["model_id"].strip()), "tenant_scope"),
                           (("tenant", "chat", request["model_id"].strip()), "vlm_model_type"),
                           (("tenant", "image2text", request["model_id"]), "vlm_model_ref")):
            with self.assertRaisesRegex(c.SideEffectDenied, "^%s$" % code):
                lookup(*args)

    def test_unresolvable_raises_lookup_error_for_exactly_its_triple(self):
        lookup = ca.abstain_vlm_lookup(ab_frame("ab unresolvable"))
        with self.assertRaises(LookupError):
            lookup("tenant", "image2text", "legacy-id")
        with self.assertRaisesRegex(c.SideEffectDenied, "^vlm_model_ref$"):
            lookup("tenant", "image2text", "other")

    def test_no_slot_denies(self):
        with self.assertRaisesRegex(c.SideEffectDenied, "^vlm_model_ref$"):
            ca.abstain_vlm_lookup(ab_frame("ab empty model"))("tenant", "image2text", "")

    def test_decision_store_is_never_built(self):
        with self.assertRaisesRegex(c.SideEffectDenied, "^decision_store$"):
            ca.DeniedDecisionStore("kb", "doc")


class RecordTests(unittest.TestCase):
    def vendored_record(self):
        return {"candidate_key": "k", "canonical": {"member_ids": ["a", "b"]}, "reason": "r", "page_num": 1,
                "crop_img_ids": ["kb-2", "kb-1"], "ocr_preview": "", "label": None, "labeler": None, "labeled_at": None,
                "generator_version": "p2-4a-1", "exported_at": "t"}

    def test_crop_member_ids_follow_crop_img_ids_and_the_version_is_bumped(self):
        # AX-6 (shape): reading-order ids right after crop_img_ids; p2-4a-2; everything else as built.
        out = ca.export_record(self.vendored_record(), {"member_ids": ["b", "a"]})
        self.assertEqual(list(out), ["candidate_key", "canonical", "reason", "page_num", "crop_img_ids", "crop_member_ids",
                                     "ocr_preview", "label", "labeler", "labeled_at", "generator_version", "exported_at"])
        self.assertEqual(out["crop_member_ids"], ["b", "a"])
        self.assertEqual(out["generator_version"], "p2-4a-2")

    def test_a_moved_vendored_record_is_loud(self):
        for change in ({"generator_version": "p2-4a-3"}, {"crop_img_ids": None}):
            record = self.vendored_record()
            record.update(change)
            if change.get("crop_img_ids", 0) is None:
                del record["crop_img_ids"]
            with self.assertRaisesRegex(c.BoundaryError, "^generator_version$"):
                ca.export_record(record, {"member_ids": ["b", "a"]})


class DispatchTests(unittest.TestCase):
    def test_schema_selects_the_abstain_mode(self):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b
b.isolate = lambda mode="canonical": None
b.allow_endpoint = lambda *a: None
%s
raise SystemExit(canonical.main())
"""
        marker = "canonical.run_abstain_mode = lambda blob: (_ for _ in ()).throw(canonical.BoundaryError('abstain_dispatched'))"
        for prelude, want in ((marker, "canonical: abstain_dispatched"), ("", "canonical: envelope_fields")):
            process = subprocess.run([sys.executable, "-B", "-c", script % prelude, HERE],
                                     input=json.dumps({"schema": "fork-abstain.v1", "op": "ab"}).encode(),
                                     capture_output=True, timeout=30)
            self.assertEqual(process.stderr.decode().strip(), want)

    def test_isolation_mode_and_budget(self):
        self.assertEqual(cb.BUDGETS["abstain"], 3 * 60 * 60)
        recorded = []
        with patch.object(cb, "isolate", lambda mode="canonical": recorded.append(mode)), \
                patch.object(ca, "read_abstain_request", side_effect=c.BoundaryError("stop")), \
                self.assertRaisesRegex(c.BoundaryError, "^stop$"):
            c.run_abstain_mode(b"{}")
        self.assertEqual(recorded, ["abstain"])


# ------------------------------------------------------------------------------------------------------------
# Lab tier: the vendored export chain and eval lane in one isolated process
# ------------------------------------------------------------------------------------------------------------

INNER = r"""
import asyncio, copy, importlib, io, json, logging, sys
ARGS = list(sys.argv)
sys.path.insert(0, ARGS[1])
import canonical as c, canonical_bootstrap as b, canonical_index as ci, canonical_abstain as ca
b.isolate("abstain")
CFG = json.loads(ARGS[2])
modules = b.load_index_modules()
for port in CFG["ports"]:
    b.allow_endpoint("127.0.0.1", port)
from api.db.services.document_service import DocumentService
from api.db.services.knowledgebase_service import KnowledgebaseService
from common import settings
from PIL import Image
ae = importlib.import_module("rag.svr.task_executor_refactor.artifact_enrichment")
gold = importlib.import_module("api.db.services.artifact_gold_service")
ev = importlib.import_module("api.db.services.abstain_eval_service")
llm_service = modules["llm_service"]
REAL_BUNDLE = llm_service.LLMBundle
REAL_ADJUDICATE = ae._adjudicate_candidate
REAL_EVAL = ae.adjudicate_decisions_for_eval
LOG = logging.getLogger()
ERRORS = []
class Capture(logging.Handler):
    def emit(self, record):
        ERRORS.append(record.getMessage())
LOG.addHandler(Capture())


def matches(point, condition):
    for key, value in condition.items():
        if key == "must_not":
            if any(point.get(name) for name in value.get("exists", [])):
                return False
            continue
        if isinstance(value, list):
            if point.get(key) not in value:
                return False
        elif point.get(key) != value:
            return False
    return True


class Conn:
    def __init__(self, spec):
        self.rows = spec["chunks"]
        self.exists = spec.get("collection", True)
        self.probe_fails = spec.get("probe_fails", False)
        self.calls = []

    def index_exist_strict(self, name, kb=None):
        # Invariant 318: the export's loader probes with the raising existence read.
        self.calls.append(["index_exist_strict", name, kb])
        if self.probe_fails:
            raise ConnectionError("probe failed")
        return self.exists and name == "ragflow_tenant"

    def search(self, fields, highlight, condition, match, order_by, offset, limit, index, kbs):
        self.calls.append(["search", index, offset])
        return [r for r in self.rows if matches(r, condition)][offset:offset + limit]

    def get_fields(self, res, fields):
        return {row["id"]: {k: (v if isinstance(v, (str, list)) or k == "available_int" else str(v))
                            for k, v in row.items() if k in fields and v is not None} for row in res}


class StateGateway:
    def __init__(self, base):
        pass

    def state_records(self, name):
        return []


def oracle_records(conn, request):
    # The fork's own chain over the same rows, without the lab's rebuild (AX-6 oracle).
    rows = conn.get_fields(conn.search(ae.ENRICHMENT_SELECT_FIELDS, [], {"doc_id": ["doc"], "available_int": 1,
                           "must_not": {"exists": ["compile_kwd", "artifact_group_kind"]}}, [], None, 0, 10000, "ragflow_tenant", ["kb"]),
                           ae.ENRICHMENT_SELECT_FIELDS)
    ordered = [dict(chunk, id=cid) for cid, chunk in rows.items()]
    out = []
    for cand, preview in ae.abstain_candidates_for_labelling(ordered, "doc"):
        record = gold.build_candidate_record("kb", "doc", request["parse_generation"], "7", cand, preview)
        out.append({"record": record, "walk": list(cand["member_ids"])})
    return out


def denied(fn):
    try:
        fn("x")
    except BaseException as caught:
        return [type(caught).__name__, str(caught)]
    return None


def export_run(spec):
    request = ca.read_abstain_request(json.dumps(spec["request"]).encode())
    conn = Conn(spec)
    ci.qdrant_connection = lambda url: conn
    ci.Gateway = StateGateway
    out = {"name": spec["name"]}
    try:
        outcome = asyncio.run(ca.abstain(request))
        out["result"] = json.loads(ca.serialize_abstain_result(request, outcome))
    except BaseException as caught:
        out["error"] = [type(caught).__name__, str(caught), c.failure_code(caught)]
    out["calls"] = list(conn.calls)
    out["oracle"] = oracle_records(conn, request) if conn.exists else []
    out["engine"] = [settings.DOC_ENGINE_QDRANT, settings.docStoreConn is conn]
    out["denied"] = [denied(DocumentService.get_by_id), denied(KnowledgebaseService.get_by_id)]
    return out


def ab_run(spec):
    request = ca.read_abstain_request(json.dumps(spec["request"]).encode())
    langs = []
    class SpyBundle(REAL_BUNDLE):
        def __init__(self, *args, **kwargs):
            langs.append(kwargs.get("lang"))
            super().__init__(*args, **kwargs)
    llm_service.LLMBundle = SpyBundle
    ae.adjudicate_decisions_for_eval = REAL_EVAL
    if spec.get("drop_one"):
        async def short(**kwargs):
            return (await REAL_EVAL(**kwargs))[:-1]
        ae.adjudicate_decisions_for_eval = short
    del ERRORS[:]
    out = {"name": spec["name"]}
    try:
        outcome = asyncio.run(ca.abstain(request))
        out["result"] = json.loads(ca.serialize_abstain_result(request, outcome))
        labels = ev.labels_from_records(request["records"])
        out["oracle_ab"] = json.loads(json.dumps(ev.run_abstain_ab(labels, outcome["decisions"])))
    except BaseException as caught:
        out["error"] = [type(caught).__name__, str(caught), c.failure_code(caught)]
    llm_service.LLMBundle = REAL_BUNDLE
    out["langs"] = langs
    out["store_class"] = ae._DecisionStore.__name__
    out["adjudicator_is_the_forks"] = ae._adjudicate_candidate is REAL_ADJUDICATE
    out["storage"] = type(settings.STORAGE_IMPL).__name__
    out["unresolvable_logged"] = any("unresolvable" in e for e in ERRORS)
    return out


print("RESULT:" + json.dumps({"runs": [export_run(s) if s["request"]["op"] == "export" else ab_run(s)
                                       for s in CFG["runs"]]}, default=str))
"""


def run_lab(runs, ports, timeout=900):
    config = dict(ports=ports, runs=runs)
    process = subprocess.run([sys.executable, "-B", "-c", INNER, HERE, json.dumps(config)], capture_output=True,
                             timeout=timeout)
    out = process.stdout.decode()
    line = next((l for l in out.splitlines() if l.startswith("RESULT:")), None)
    if line is None:
        raise AssertionError("no result (rc=%s): %s" % (process.returncode, process.stderr.decode()[-4000:]))
    return {run["name"]: run for run in json.loads(line[len("RESULT:"):])["runs"]}


def export_spec(name, rows, **changes):
    request = json.loads(next(f for f in frames()["accepted"] if f["name"] == "export")["request"])
    request["kb_parser_config"] = {"chunk_token_num": 0}
    request.update(changes.pop("request", {}))
    return dict(name=name, request=request, chunks=rows, **changes)


def swapped_rows():
    """fixture_chunks with the first candidate's two ids swapped (rows keep their reading order): its walk order is
    then [id3, id2], not the sorted [id2, id3]."""
    rows = fixture_chunks()
    rows[2]["id"], rows[3]["id"] = chunk_id(3), chunk_id(2)
    return rows


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LabExportTests(unittest.TestCase):
    runs: dict

    @classmethod
    def setUpClass(cls):
        rows = swapped_rows()
        cls.runs = run_lab([
            # AX-6, AX-24: dataset grouping on, the document's own size 512, a PDF → atomic, five candidates.
            export_spec("pdf", rows),
            # AX-24: the same configs on a non-PDF → ungrouped by config: no read, no candidate.
            export_spec("docx", rows, request={"name": "fixture.docx"}),
            # AX-17: the text collection is absent → [] through index_exist_strict, no search.
            export_spec("no_collection", rows, collection=False),
            # Invariant 318: the strict probe raises → the export fails, no search and no records.
            export_spec("probe_failure", rows, probe_fails=True),
        ], ports=[])

    def test_records_are_the_forks_with_the_s11_fix(self):
        run = self.runs["pdf"]
        self.assertNotIn("error", run, run.get("error"))
        records, oracle = run["result"]["records"], run["oracle"]
        self.assertEqual(len(records), 5)
        self.assertEqual(len(oracle), 5)
        for got, want in zip(records, oracle):
            fork = want["record"]
            self.assertEqual(list(got), ["candidate_key", "canonical", "reason", "page_num", "crop_img_ids",
                                         "crop_member_ids", "ocr_preview", "label", "labeler", "labeled_at",
                                         "generator_version", "exported_at"])
            self.assertEqual(got["crop_member_ids"], want["walk"])
            self.assertEqual(got["generator_version"], "p2-4a-2")
            self.assertEqual(got["canonical"]["member_ids"], sorted(want["walk"]))
            for key in fork:
                if key not in ("generator_version", "exported_at"):
                    self.assertEqual(got[key], fork[key], key)
            self.assertRegex(got["exported_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{6})?\+00:00$")
        # The first candidate's reading order differs from its sorted canonical order.
        self.assertEqual(records[0]["crop_member_ids"], [chunk_id(3), chunk_id(2)])
        self.assertEqual(records[0]["canonical"]["member_ids"], [chunk_id(2), chunk_id(3)])
        self.assertEqual(records[0]["canonical"]["parse_generation"], "log-1")
        self.assertEqual(run["result"]["scope"], {"tenant_id": "tenant", "kb_id": "kb", "doc_id": "doc"})

    def test_engine_settings_and_denied_reads(self):
        run = self.runs["pdf"]
        self.assertEqual(run["engine"], [True, True])
        self.assertEqual(run["denied"], [["SideEffectDenied", "document_read"], ["SideEffectDenied", "knowledgebase_read"]])

    def test_ungrouped_config_reads_nothing(self):
        run = self.runs["docx"]
        self.assertNotIn("error", run, run.get("error"))
        self.assertEqual(run["result"]["records"], [])
        self.assertEqual(run["calls"], [])

    def test_missing_collection_is_zero_candidates(self):
        run = self.runs["no_collection"]
        self.assertNotIn("error", run, run.get("error"))
        self.assertEqual(run["result"]["records"], [])
        self.assertEqual(run["calls"], [["index_exist_strict", "ragflow_tenant", "kb"]])

    def test_a_failed_strict_probe_fails_the_export_with_no_records(self):
        run = self.runs["probe_failure"]
        self.assertNotIn("result", run)
        self.assertEqual(run["error"][:2], ["ConnectionError", "probe failed"])
        self.assertTrue(run["error"][2].startswith("runtime_failure:ConnectionError:"), run["error"])
        self.assertEqual(run["calls"], [["index_exist_strict", "ragflow_tenant", "kb"]])


PNG = None


def png():
    global PNG
    if PNG is None:
        from PIL import Image
        buffer = io.BytesIO()
        Image.new("RGB", (32, 24), "white").save(buffer, format="PNG")
        PNG = buffer.getvalue()
    return PNG


def ab_spec(name, records, objects=(), *, adjudications=(), fail=(), **changes):
    """One A/B run: `records` (key, crop order, crops, label); `objects`: the inventory keys with their answers."""
    request = json.loads(next(f for f in frames()["accepted"] if f["name"] == "ab stub slot")["request"])
    request["records"] = [{"candidate_key": key, "canonical": {"dataset_id": "kb", "doc_id": "doc", "member_ids": sorted(order)},
                           "reason": "formula_split", "crop_img_ids": crops, "crop_member_ids": order, "label": label}
                          for key, order, crops, label in records]
    request["object_keys"] = [["kb", key] for key in objects]
    request.update(changes.pop("request", {}))
    stub = dict(mode="strict", fixtures=["none"], adjudications=list(adjudications), fail=list(fail))
    return dict(name=name, request=request, stub=stub, **changes)


def good(*keys):
    return {key: "good" for key in keys}


def two(prefix):
    return ["kb-%s1" % prefix, "kb-%s2" % prefix]


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LabABTests(unittest.TestCase):
    runs: dict
    gateway_seen: list
    transcripts: dict

    @classmethod
    def setUpClass(cls):
        objects = {}
        specs = [
            # AB-5: crop order ["m-b", "m-a"], canonical ["m-a", "m-b"]; the stub answers the crop order only.
            ("s11", [("s11", ["m-b", "m-a"], two("s11-"), "merge")], good(*[k[3:] for k in two("s11-")]),
             dict(adjudications=[dict(member_ids=["m-b", "m-a"], decision="merge")])),
            # AB-2, AB-3, AB-11: five records, every one called (no cap, no store).
            ("five", [("f%d" % n, ["f%da" % n, "f%db" % n], two("f%d-" % n), "merge" if n % 2 else "split") for n in range(5)],
             good(*[k[3:] for n in range(5) for k in two("f%d-" % n)]), dict(adjudications=[dict(decision="split")])),
            # AB-4a..g: the crop paths, no model call.
            ("crops", [("a", ["a1", "a2"], ["kb-outside", "kb-ok1"], "merge"),
                       ("b", ["b1", "b2"], ["kb-missing", "kb-ok1"], "merge"),
                       ("c", ["c1", "c2"], ["kb-junk", "kb-ok1"], "split"),
                       ("d", ["d1", "d2"], ["", "kb-ok1"], "split"),
                       ("e", ["e1", "e2"], ["nohyphen", "kb-ok1"], "merge"),
                       ("f", ["f1", "f2"], ["kb-down", "kb-ok1"], "split"),
                       ("g", ["g1", "g2"], ["kb-ok1", "kb-ok1", "kb-ok1"], "merge")],
             {"ok1": "good", "missing": "missing", "junk": "junk", "down": "down"}, {}),
            # AB-6a: the model strips to empty → lane_off, no lookup, no call.
            ("lane_off_empty", [("x", ["x1", "x2"], two("x-"), "merge")], good("x-1", "x-2"),
             dict(request={"model_id": "  ", "vlm_model_config": None})),
            # AB-6b: model construction raises (no such factory) → lane_off.
            ("lane_off_factory", [("y", ["y1", "y2"], two("y-"), "merge")], good("y-1", "y-2"), dict(factory="NoSuchFactory")),
            # AB-6c: Go refused the model → LookupError in the lookup → lane_off.
            ("lane_off_unresolvable", [("z", ["z1", "z2"], two("z-"), "split")], good("z-1", "z-2"),
             dict(request={"model_id": "legacy-id", "vlm_model_config": None, "vlm_unresolvable": True})),
            # AB-12: a duplicate candidate_key → two calls, one decision (the later).
            ("dup", [("dup", ["p1", "p2"], two("p-"), "merge"), ("dup", ["q1", "q2"], two("q-"), "split")],
             good("p-1", "p-2", "q-1", "q-2"), dict(adjudications=[dict(member_ids=["p1", "p2"], decision="merge"),
                                                                   dict(member_ids=["q1", "q2"], decision="split")])),
            # AB-15: the language reaches the bundle's constructor.
            ("language", [("l", ["l1", "l2"], two("l-"), "merge")], good("l-1", "l-2"),
             dict(adjudications=[dict(decision="merge")], request={"language": "Deutsch"})),
            # The count check: a lane that answers one decision short ends the process.
            ("decision_count", [("n", ["n1", "n2"], two("n-"), "merge")], good("n-1", "n-2"),
             dict(adjudications=[dict(decision="merge")], drop_one=True)),
        ]
        runs = []
        for name, records, objs, extra in specs:
            objects.update(objs)
            factory = extra.pop("factory", None)
            spec = ab_spec(name, records, sorted(objs), **extra)
            if factory and spec["request"]["vlm_model_config"]:
                spec["request"]["vlm_model_config"]["llm_factory"] = factory
            runs.append(spec)
        image = png()
        answers = {}
        for key, kind in objects.items():
            answers[("/objects/get", key)] = {"good": (200, image), "missing": (500, b"read failed"), "junk": (200, b"not an image"),
                                              "down": (500, b"read failed")}[kind]
            answers[("/objects/exists", key)] = {"good": (200, {"exists": True}), "missing": (200, {"exists": False}),
                                                 "junk": (200, {"exists": True}), "down": (502, {"error": "backend"})}[kind]
        ObjectGateway.answers, ObjectGateway.seen = answers, []
        gateway = serve(ObjectGateway)
        try:
            with StubServer() as stub:
                for spec in runs:
                    spec["request"]["gateway_url"] = "http://127.0.0.1:%d" % gateway.server_port
                    if spec["request"]["vlm_model_config"]:
                        spec["request"]["vlm_model_config"]["api_base"] = "http://127.0.0.1:%d/v1" % stub.port
                cls.runs = {}
                cls.transcripts = {}
                cls.gateway_seen = []
                for spec in runs:
                    # One run per stub scope: the stub's run is begun before and ended after the process.
                    stub_put(stub, spec["name"], spec["stub"])
                    del ObjectGateway.seen[:]
                    cls.runs.update(run_lab([spec], ports=[gateway.server_port, stub.port]))
                    cls.gateway_seen.append((spec["name"], list(ObjectGateway.seen)))
                    stub_delete(stub, spec["name"])
                    cls.transcripts[spec["name"]] = stub.transcript(spec["name"])
        finally:
            gateway.shutdown()
            gateway.server_close()
        cls.seen = dict(cls.gateway_seen)

    def ok(self, name):
        run = self.runs[name]
        self.assertNotIn("error", run, run.get("error"))
        return run["result"]

    def test_s11_sends_the_crop_order_ids(self):
        result = self.ok("s11")
        self.assertEqual(result["decisions"], {"s11": "merge"})
        self.assertEqual([t["member_ids"] for t in self.transcripts["s11"]], [["m-b", "m-a"]])

    def test_every_record_is_called_without_a_cap_or_a_store(self):
        result = self.ok("five")
        self.assertEqual(result["decisions"], {"f%d" % n: "split" for n in range(5)})
        self.assertEqual(len(self.transcripts["five"]), 5)
        run = self.runs["five"]
        self.assertEqual((run["store_class"], run["adjudicator_is_the_forks"], run["storage"]),
                         ("DeniedDecisionStore", True, "AbstainStorage"))
        self.assertFalse(result["all_lane_off"])
        # AB-11: the metric is the vendored run_abstain_ab over these decisions.
        self.assertEqual(result["ab_result"], run["oracle_ab"])
        self.assertEqual(result["ab_result"]["p1_vlm"]["n"], 5)

    def test_crop_paths(self):
        result = self.ok("crops")
        self.assertEqual(result["decisions"], {"a": "no_crop", "b": "no_crop", "c": "error", "d": "no_crop", "e": "no_crop",
                                               "f": "no_crop", "g": "no_crop"})
        self.assertEqual(self.transcripts["crops"], [])
        seen = self.seen["crops"]
        # AB-4a/4d/4e/4g: no storage call for an out-of-set key, an empty id, a malformed id, a count mismatch.
        self.assertNotIn("outside", [s[2] for s in seen])
        # AB-4b (missing: get then exists), 4c (junk: exists true → error), 4f (502 on exists → no_crop).
        self.assertEqual(seen, [("/objects/get", "kb", "missing"), ("/objects/exists", "kb", "missing"),
                                ("/objects/get", "kb", "junk"), ("/objects/exists", "kb", "junk"),
                                ("/objects/get", "kb", "down"), ("/objects/exists", "kb", "down")])

    def test_lane_off_producers(self):
        for name in ("lane_off_empty", "lane_off_factory", "lane_off_unresolvable"):
            with self.subTest(name):
                result = self.ok(name)
                self.assertTrue(result["all_lane_off"])
                self.assertEqual(set(result["decisions"].values()), {"lane_off"})
                self.assertEqual(self.transcripts[name], [])
                self.assertEqual(self.seen[name], [])
        self.assertEqual(self.runs["lane_off_empty"]["langs"], [])
        self.assertTrue(self.runs["lane_off_unresolvable"]["unresolvable_logged"])

    def test_duplicate_keys_call_twice_and_keep_the_later_decision(self):
        result = self.ok("dup")
        self.assertEqual(result["decisions"], {"dup": "split"})
        self.assertEqual([t["member_ids"] for t in self.transcripts["dup"]], [["p1", "p2"], ["q1", "q2"]])

    def test_language_reaches_the_bundle(self):
        self.ok("language")
        self.assertEqual(self.runs["language"]["langs"], ["Deutsch"])

    def test_a_short_lane_is_a_boundary_failure(self):
        self.assertEqual(self.runs["decision_count"]["error"][2], "decision_count")


def stub_put(stub, name, payload):
    import urllib.request
    url = "http://127.0.0.1:%d/_run/%s" % (stub.port, name)
    with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(), method="PUT"), timeout=30) as answer:
        return json.loads(answer.read())


def stub_delete(stub, name):
    import urllib.request
    url = "http://127.0.0.1:%d/_run/%s" % (stub.port, name)
    with urllib.request.urlopen(urllib.request.Request(url, method="DELETE"), timeout=30) as answer:
        return json.loads(answer.read())


if __name__ == "__main__":
    unittest.main()
